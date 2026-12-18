import asyncio

import streamlit as st

from app.agent import AgentAnswer, run_agent
from app.pii import redact_pii

DEMO_EMPLOYEES = ("E101", "E102", "E103", "E104", "E105")


def render_message(role: str, answer: AgentAnswer) -> None:
    with st.chat_message(role):
        if role == "user":
            st.text(answer.text)
        else:
            st.markdown(answer.text)
        if answer.sources:
            st.caption("Sources")
            for source in answer.sources:
                st.caption(f"{source.document} / {source.section} ({source.filename})")


def main() -> None:
    st.set_page_config(page_title="ResolvAI — HR & IT Helpdesk", layout="centered")
    st.title("ResolvAI")
    st.caption("HR and IT helpdesk")

    with st.sidebar:
        st.header("Demo login")
        employee_id = st.selectbox(
            "Employee ID",
            DEMO_EMPLOYEES,
            index=1,
            format_func=lambda employee: f"{employee} (HR)" if employee == "E105" else employee,
        )
        st.caption("Each login has its own chat. Switching employees starts a new conversation.")

    if st.session_state.get("chat_employee") != employee_id:
        st.session_state.chat_employee = employee_id
        st.session_state.messages = []

    if not st.session_state.messages:
        st.markdown("Ask about company policies, leave balances, employee details, or IT support.")

    for role, answer in st.session_state.messages:
        render_message(role, answer)

    question = st.chat_input("Ask a helpdesk question")
    if question and question.strip():
        user_message = AgentAnswer(redact_pii(question))
        st.session_state.messages.append(("user", user_message))
        render_message("user", user_message)

        with st.spinner("Checking your question and finding an answer…"):
            try:
                answer = asyncio.run(run_agent(question, employee_id))
            except Exception:
                answer = AgentAnswer("The helpdesk is temporarily unavailable. Please try again.")

        st.session_state.messages.append(("assistant", answer))
        render_message("assistant", answer)


if __name__ == "__main__":
    main()
