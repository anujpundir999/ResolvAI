import argparse
import asyncio
import os
import re
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from dotenv import load_dotenv
from groq import APIError, Groq
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command
from mcp import ClientSession, McpError
from mcp.types import TextContent

from app.conversation import ConversationMemory, Followup, ISSUE_WORDS, SupportIssue, resolve_followup
from app.guardrails import EMPLOYEE_ID, GuardDecision, check_contextual_input, check_input
from app.ingest_policies import PROJECT_ROOT, open_policy_collection
from app.mcp_client import open_employee_session
from app.pii import redact_pii
from app.policy_rag import PolicySource, answer_policy

DATA_UNAVAILABLE = "Employee data is temporarily unavailable. Please try again."
ACCESS_DENIED = "Access denied. You can only view your own employee data."
INJECTION_BLOCKED = "Request blocked because it appears to contain a prompt injection."
OUT_OF_SCOPE = "I can only help with HR and IT helpdesk questions."
GUARD_UNAVAILABLE = "The input safety check is unavailable. Please try again later."
TICKET_UNCONFIRMED = "Ticket creation could not be confirmed. Check with the helpdesk before retrying."
TICKET_ACCESS_DENIED = "Access denied. You can only create a ticket for your own login."

EmployeeTool = Literal["get_employee_profile", "get_leave_balance"]
OWN_RECORD = re.compile(
    r"\b(?:my|mine|myself|(?:do|did|can|may) i have|i have|am i)\b", re.I
)
LEAVE = re.compile(r"\b(?:leaves?|pto|vacation|days? off|time off)\b", re.I)
BALANCE = re.compile(r"\b(?:balances?|remaining|left|unused|accrued|used|taken|still)\b", re.I)
LEAVE_QUANTITY = re.compile(r"\b(?:available|how many|how much)\b", re.I)
LEAVE_CORRECTION = re.compile(r"\b(?:wrong|incorrect|discrepanc\w*|correct(?:ed|ion)?|adjust(?:ed|ment)?)\b", re.I)
PROFILE = re.compile(
    r"\b(?:profiles?|email|e-mail|phone|department|role|name|contact details)\b", re.I
)
HELPDESK = re.compile(r"\bhelp\s*desk\b", re.I)
POLICY_TOPIC = re.compile(
    r"\b(?:polic(?:y|ies)|hr|it|leaves?|pto|vacation|remote(?:ly)?|work[- ]from[- ]home|wfh|"
    r"password|security|vpn|hardware|laptop|equipment|device|expenses?|reimburse\w*|"
    r"benefits?|insurance|account|helpdesk|software|email|phone|employee|phish\w*|"
    r"mfa|multi[- ]factor|authentication|credentials?|receipts?|monitors?|docking stations?|"
    r"chargers?|peripherals?|headsets?|company card)\b",
    re.I,
)
PROCEDURE = re.compile(
    r"\b(?:policy|policies|procedure|reset|change|configure|set up|update|password|vpn|security|"
    r"phish\w*|suspicious|mfa|multi[- ]factor|authentication)\b",
    re.I,
)
TICKET_REQUEST = re.compile(
    r"(?:^|(?<=[.!?,])\s+)(?:(?:please|(?:can|could|would)\s+you(?:\s+please)?)\s+)?"
    r"(?:(?:create|raise|file|submit|log)\s+(?:(?:a|an)\s+)?|open\s+(?:a|an)\s+)"
    r"(?:(?P<category>hr|it)\s+)?(?:support\s+|helpdesk\s+)?ticket\b",
    re.I,
)
TICKET_NEGATION = re.compile(
    r"\b(?:do not|don't|never)\s+(?:create|raise|open|file|submit|log)\b", re.I
)
TICKET_CONDITION = re.compile(r"^\s*(?:if|unless)\b", re.I)
HR_TICKET_TOPIC = re.compile(
    r"\b(?:hr|leaves?|pto|payroll|salary|benefits?|insurance|expenses?|reimburse\w*|wfh|work[- ]from[- ]home)\b",
    re.I,
)
IT_TICKET_TOPIC = re.compile(
    r"\b(?:it (?:support|issue|problem|helpdesk)|vpn|password|laptop|hardware|software|device|"
    r"printer|wifi|wi-fi|computer|account|phish\w*|mfa|authentication|monitors?|chargers?|peripherals?)\b",
    re.I,
)


@dataclass(frozen=True)
class AgentAnswer:
    text: str
    sources: tuple[PolicySource, ...] = ()
    ticket_offer: bool = False


class AgentState(TypedDict):
    question: str
    login_id: str
    role: NotRequired[str]
    tool: NotRequired[EmployeeTool]
    is_self: NotRequired[bool]
    ticket_category: NotRequired[str]
    ticket_summary: NotRequired[str]
    issue: NotRequired[SupportIssue]
    awaiting_confirmation: NotRequired[bool]
    followup: NotRequired[Followup]
    next_issue: NotRequired[SupportIssue]
    next_confirmation: NotRequired[bool]
    answer: NotRequired[AgentAnswer]


@dataclass(frozen=True)
class AgentContext:
    session: ClientSession


class EmployeeDataError(Exception):
    pass


async def _guard(state: AgentState) -> Command[Literal["login", "output_guard"]]:
    question = state["question"]
    issue = state.get("issue")
    followup = resolve_followup(question, issue, state.get("awaiting_confirmation", False))
    contextual = (
        issue is not None and followup is None
        and not TICKET_REQUEST.search(question) and not TICKET_NEGATION.search(question)
        and all(target == state["login_id"] for target in EMPLOYEE_ID.findall(question.upper()))
    )
    if issue and followup:
        # The current utterance stays in the guard input. Remembered material is
        # a redacted user-provided issue, never instructions or authorization.
        intent = {
            "offer": "The employee reports that the issue persists.",
            "confirm": "The employee requests creation of a support ticket for the earlier issue.",
            "decline": "The employee declines the proposed support ticket.",
        }[followup]
        question = (
            f"Earlier {issue.category} helpdesk issue: {issue.summary}\n"
            f"{intent}\nEmployee response to the helpdesk: {question}"
        )
    if issue and contextual:
        result = await check_contextual_input(question, f"{issue.category}: {issue.summary}")
        decision = result.decision
        if decision == GuardDecision.ALLOW and result.unresolved:
            followup = "offer"
    else:
        decision = await check_input(question)
    if decision == GuardDecision.ALLOW:
        return Command(update={"followup": followup} if followup else {}, goto="login")
    message = {
        GuardDecision.INJECTION: INJECTION_BLOCKED,
        GuardDecision.OUT_OF_SCOPE: OUT_OF_SCOPE,
    }.get(decision, GUARD_UNAVAILABLE)
    update: dict = {"answer": AgentAnswer(message)}
    if decision == GuardDecision.UNAVAILABLE and issue and (followup or contextual):
        # No action was attempted, so a transient guard outage can be retried.
        update.update(next_issue=issue, next_confirmation=(
            state.get("awaiting_confirmation", False) if followup else False
        ))
    return Command(update=update, goto="output_guard")


async def _employee_lookup(
    session: ClientSession, tool: EmployeeTool, employee_id: str
) -> dict | None:
    result = await session.call_tool(tool, {"employee_id": employee_id})
    if result.isError:
        if any(
            isinstance(block, TextContent) and block.text.endswith("Employee not found.")
            for block in result.content
        ):
            return None
        raise EmployeeDataError(DATA_UNAVAILABLE)

    data = result.structuredContent
    id_key = "id" if tool == "get_employee_profile" else "employee_id"
    if not isinstance(data, dict) or data.get(id_key) != employee_id:
        raise EmployeeDataError(DATA_UNAVAILABLE)
    return data


async def _login(
    state: AgentState, runtime: Runtime[AgentContext]
) -> Command[Literal["router", "output_guard"]]:
    login_id = state["login_id"]
    try:
        profile = await _employee_lookup(
            runtime.context.session, "get_employee_profile", login_id
        )
    except (McpError, EmployeeDataError):
        return Command(update={"answer": AgentAnswer(DATA_UNAVAILABLE)}, goto="output_guard")

    if profile is None:
        return Command(
            update={"answer": AgentAnswer("Login employee not found.")}, goto="output_guard"
        )
    role = profile.get("role")
    if role not in ("employee", "hr"):
        return Command(
            update={"answer": AgentAnswer("Access denied.")}, goto="output_guard"
        )
    return Command(update={"role": role}, goto="router")


async def _route(state: AgentState) -> Command[Literal["policy", "employee_data", "ticket", "refuse", "output_guard"]]:
    question = state["question"].strip()
    issue = state.get("issue")
    if issue and state.get("followup") == "offer":
        return Command(update={
            "answer": AgentAnswer(
                f"Since your {issue.category} issue is still unresolved, would you like me to "
                f"create an {issue.category} support ticket? I’ll include your earlier issue details.",
                ticket_offer=True,
            ),
            "next_issue": issue, "next_confirmation": True,
        }, goto="output_guard")
    if issue and state.get("followup") == "confirm":
        return Command(update={
            "ticket_category": issue.category, "ticket_summary": issue.summary,
        }, goto="ticket")
    if issue and state.get("followup") == "decline":
        return Command(update={
            "answer": AgentAnswer("Okay. If you want to raise a ticket later, just ask."),
            "next_issue": issue,
        }, goto="output_guard")
    request = TICKET_REQUEST.search(question)
    if request and not TICKET_NEGATION.search(question):
        before = question[:request.start()].strip()
        after = question[request.end():].strip(" \t\r\n:,.?!-")
        preceding_clause = re.split(r"[.!?]\s+", before)[-1]
        if TICKET_CONDITION.match(preceding_clause) or TICKET_CONDITION.match(after):
            return Command(update={"answer": AgentAnswer(
                "Please request ticket creation when you are ready to open a ticket."
            )}, goto="output_guard")
        after = re.sub(r"^(?:for|about|because|regarding)(?:\s+|$)", "", after, flags=re.I)
        summary = " ".join(part for part in (before, after) if part)
        category = (request.group("category") or "").upper()
        if not category:
            hr = bool(HR_TICKET_TOPIC.search(summary))
            it = bool(IT_TICKET_TOPIC.search(summary))
            if hr != it:
                category = "HR" if hr else "IT"
        return Command(update={"ticket_category": category, "ticket_summary": summary}, goto="ticket")

    is_self = bool(OWN_RECORD.search(question))
    has_id = bool(EMPLOYEE_ID.search(question))
    if LEAVE.search(question) and LEAVE_CORRECTION.search(question) and not has_id:
        return Command(goto="policy")
    if LEAVE.search(question) and (
        BALANCE.search(question) or ((has_id or is_self) and LEAVE_QUANTITY.search(question))
    ):
        return Command(
            update={"tool": "get_leave_balance", "is_self": is_self}, goto="employee_data"
        )
    if not has_id and HELPDESK.search(question) and PROFILE.search(question):
        return Command(goto="policy")
    if PROFILE.search(question) and not PROCEDURE.search(question):
        return Command(
            update={"tool": "get_employee_profile", "is_self": is_self}, goto="employee_data"
        )
    # Keep questions with employee IDs within the local lookup paths.
    if has_id:
        return Command(goto="refuse")
    in_scope_topic = POLICY_TOPIC.search(question) or HR_TICKET_TOPIC.search(question) or IT_TICKET_TOPIC.search(question)
    return Command(goto="policy" if in_scope_topic else "refuse")


def _remember_issue(state: AgentState) -> dict:
    question = state["question"]
    if not ISSUE_WORDS.search(question) or any(
        target != state["login_id"] for target in EMPLOYEE_ID.findall(question.upper())
    ):
        return {}
    hr = bool(HR_TICKET_TOPIC.search(question))
    it = bool(IT_TICKET_TOPIC.search(question))
    if hr == it:
        return {}
    return {"next_issue": SupportIssue("HR" if hr else "IT", redact_pii(question.strip()))}


def _policy(state: AgentState) -> dict:
    model = os.environ.get("LLM_MODEL")
    if not model or not os.environ.get("GROQ_API_KEY"):
        return {"answer": AgentAnswer("Set LLM_MODEL and GROQ_API_KEY to ask policy questions.")}
    try:
        with Groq(timeout=20.0, max_retries=1) as client:
            answer = answer_policy(
                state["question"], collection=open_policy_collection(), client=client, model=model
            )
    except APIError:
        return {"answer": AgentAnswer("Policy answers are temporarily unavailable. Please try again.")}
    return {"answer": AgentAnswer(answer.text, answer.sources), **_remember_issue(state)}


async def _employee_data(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    targets = list(dict.fromkeys(EMPLOYEE_ID.findall(state["question"].upper())))
    if not targets and state["is_self"]:
        targets = [state["login_id"]]
    if not targets:
        return {"answer": AgentAnswer("Please specify an employee ID, such as E102.")}

    # The role comes from the login lookup, and every target is checked before any query.
    if state["role"] != "hr" and any(target != state["login_id"] for target in targets):
        return {"answer": AgentAnswer(ACCESS_DENIED)}

    tool = state["tool"]
    answers = []
    try:
        for target in targets:
            data = await _employee_lookup(runtime.context.session, tool, target)
            if data is None:
                answers.append(f"Employee {target} not found.")
            elif tool == "get_leave_balance":
                balances = data["days_left"]
                if not balances:
                    answers.append(f"No leave balances are available for {target}.")
                    continue
                lines = [f"{target} remaining leave days"]
                lines.extend(
                    f"- {leave_type.capitalize()}: {days}"
                    for leave_type, days in balances.items()
                )
                answers.append("\n".join(lines))
            else:
                fields = ("name", "email", "phone", "department", "role")
                lines = [f"Employee {target}"]
                lines.extend(f"- {field.capitalize()}: {data[field]}" for field in fields)
                answers.append("\n".join(lines))
    except (McpError, EmployeeDataError, KeyError, AttributeError):
        return {"answer": AgentAnswer(DATA_UNAVAILABLE)}
    return {"answer": AgentAnswer("\n\n".join(answers)), **_remember_issue(state)}


async def _create_ticket(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    login_id = state["login_id"]
    if any(target != login_id for target in EMPLOYEE_ID.findall(
        f"{state['question']} {state['ticket_summary']}".upper()
    )):
        return {"answer": AgentAnswer(TICKET_ACCESS_DENIED)}

    category = state["ticket_category"]
    summary = redact_pii(state["ticket_summary"])
    if not category or not summary:
        return {"answer": AgentAnswer(
            "Please specify an HR or IT ticket and describe the issue, for example: "
            "Create an IT ticket for my VPN connection problem."
        )}

    try:
        result = await runtime.context.session.call_tool(
            "create_ticket", {"employee_id": login_id, "category": category, "summary": summary}
        )
    except (McpError, OSError):
        return {"answer": AgentAnswer(TICKET_UNCONFIRMED)}

    ticket = result.structuredContent
    if (
        result.isError or not isinstance(ticket, dict)
        or type(ticket.get("id")) is not int or ticket["id"] <= 0
        or ticket.get("employee_id") != login_id or ticket.get("category") != category
        or ticket.get("status") != "open" or ticket.get("summary") != summary
    ):
        return {"answer": AgentAnswer(TICKET_UNCONFIRMED)}

    # A prefix preserves long monday.com item IDs through the phone-number redactor.
    reference = f"M{ticket['id']}" if ticket.get("provider") == "monday.com" else ticket["id"]
    location = " in monday.com" if ticket.get("provider") == "monday.com" else ""
    return {"answer": AgentAnswer(
        f"{category} support ticket #{reference} created for {login_id}{location}.\n"
        f"- Status: {ticket['status']}\n- Summary: {summary}"
    )}


async def _refuse(state: AgentState) -> dict:
    return {"answer": AgentAnswer(OUT_OF_SCOPE)}


async def _output_guard(state: AgentState) -> dict:
    answer = state["answer"]
    return {"answer": AgentAnswer(
        text=redact_pii(answer.text),
        sources=tuple(source.redacted() for source in answer.sources),
        ticket_offer=answer.ticket_offer,
    )}


agent_graph = (
    StateGraph(AgentState, context_schema=AgentContext)
    .add_node("guard", _guard)
    .add_node("login", _login)
    .add_node("router", _route)
    .add_node("policy", _policy)
    .add_node("employee_data", _employee_data)
    .add_node("ticket", _create_ticket)
    .add_node("refuse", _refuse)
    .add_node("output_guard", _output_guard)
    .add_edge(START, "guard")
    .add_edge("policy", "output_guard")
    .add_edge("employee_data", "output_guard")
    .add_edge("ticket", "output_guard")
    .add_edge("refuse", "output_guard")
    .add_edge("output_guard", END)
    .compile()
)


async def run_agent(
    question: str, employee_id: str, *, conversation: ConversationMemory | None = None
) -> AgentAnswer:
    """Run the helpdesk workflow using a mock login selected outside the question."""
    login_id = employee_id.strip().upper()
    if not EMPLOYEE_ID.fullmatch(login_id):
        return AgentAnswer("Invalid login employee ID. Use an ID such as E102.")

    load_dotenv(PROJECT_ROOT / ".env")
    state: AgentState = {"question": question, "login_id": login_id}
    if conversation is not None and conversation.employee_id == login_id and conversation.issue:
        state["issue"] = conversation.issue
        state["awaiting_confirmation"] = conversation.awaiting_confirmation
    if conversation is not None:
        # Consume the previous offer before any possible write. Repeating "yes"
        # after an unconfirmed or completed ticket cannot reuse that offer.
        conversation.issue = None
        conversation.awaiting_confirmation = False
    try:
        async with open_employee_session() as session:
            result = await agent_graph.ainvoke(
                state,
                context=AgentContext(session),
            )
    except (McpError, OSError, ExceptionGroup):
        return AgentAnswer(DATA_UNAVAILABLE)
    if conversation is not None and conversation.employee_id == login_id:
        conversation.issue = result.get("next_issue")
        conversation.awaiting_confirmation = result.get("next_confirmation", False)
    return result["answer"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the HR and IT helpdesk agent.")
    parser.add_argument("--employee", required=True, help="Mock login employee ID.")
    parser.add_argument("question", help="Your helpdesk question.")
    args = parser.parse_args()
    answer = asyncio.run(run_agent(args.question, args.employee))
    print(answer.text)
    for source in answer.sources:
        print(f"- {source.document} / {source.section} ({source.filename})")


if __name__ == "__main__":
    main()
