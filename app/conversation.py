"""Short-lived, server-owned context for unresolved helpdesk issues."""

import asyncio
import re
import time
import unicodedata
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator, Literal
from uuid import UUID

Followup = Literal["offer", "confirm", "decline"]

ISSUE_WORDS = re.compile(
    r"\b(?:issues?|problems?|errors?|faulty|broken|crash\w*|disconnect\w*|"
    r"fail\w*|wrong|incorrect|missing|unable|cannot|can't|fix|troubleshoot\w*|"
    r"not working|doesn't work|not connect\w*|does not work|not solved|not resolved)\b",
    re.I,
)
UNRESOLVED = re.compile(
    r"(?:no[ ,.-]+)?(?:i tried (?:that|it) (?:and|but) )?"
    r"(?:(?:my|the|this|same) (?:issue|problem) (?:is )?(?:still )?"
    r"(?:not (?:solved|resolved|fixed|working)|unresolved|persists)|"
    r"(?:(?:it|that|this)(?: |'s )(?:is |was )?)?(?:still )?(?:not working|"
    r"doesn't work|does not work|didn't work|did not work|isn't working|"
    r"didn't help|did not help|not solved|not resolved|not fixed)|"
    r"i(?: am|'m) still having (?:the same |the |this |my |same )?(?:issue|problem)|"
    r"i still (?:can't|cannot|am unable to) (?:connect|log in|sign in|access it)|"
    r"(?:the |this )?same (?:issue|problem)|still (?:having (?:the )?(?:issue|problem)|"
    r"facing (?:the )?(?:issue|problem)))(?: yet)?"
)
CONFIRM = re.compile(r"(?:yes(?:[, ]+please)?|sure|ok(?:ay)?|please do|go ahead|do it|(?:please )?create it)")
DECLINE = re.compile(r"(?:no(?:[, ]+(?:thanks|thank you))?|not now|no need|(?:please )?don't create it)")
TICKET_FOR_ISSUE = re.compile(
    r"(?:yes[, ]+)?(?:please )?(?:create|raise|file|submit|log|open) "
    r"(?:(?:a|an) )?(?:(?P<category>hr|it) )?(?:support )?ticket"
    r"(?: (?:for|about) (?:it|(?:this|that|my|the) "
    r"(?:(?P<topic>vpn|laptop|password|wifi|wi-fi|leave|salary|payroll) )?"
    r"(?:issue|problem)))?(?: please)?"
)


@dataclass(frozen=True)
class SupportIssue:
    category: Literal["HR", "IT"]
    summary: str


@dataclass
class ConversationMemory:
    employee_id: str
    issue: SupportIssue | None = None
    awaiting_confirmation: bool = False


def resolve_followup(
    question: str, issue: SupportIssue | None, awaiting_confirmation: bool
) -> Followup | None:
    if issue is None:
        return None
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().replace("’", "'").split())
    text = text.rstrip(" .!?")
    if UNRESOLVED.fullmatch(text):
        return "offer"
    if awaiting_confirmation and CONFIRM.fullmatch(text):
        return "confirm"
    if awaiting_confirmation and DECLINE.fullmatch(text):
        return "decline"
    request = TICKET_FOR_ISSUE.fullmatch(text)
    if request and (request.group("category") or issue.category).upper() == issue.category:
        topic = request.group("topic")
        if not topic or re.search(rf"\b{re.escape(topic)}\b", issue.summary, re.I):
            return "confirm"
    return None


@dataclass
class _ConversationEntry:
    memory: ConversationMemory
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_used: float = field(default_factory=time.monotonic)
    active: int = 0


class ConversationStore:
    def __init__(self, *, max_sessions: int = 512, idle_seconds: int = 3600):
        self.max_sessions = max_sessions
        self.idle_seconds = idle_seconds
        self.entries: OrderedDict[tuple[str, UUID], _ConversationEntry] = OrderedDict()

    @asynccontextmanager
    async def session(
        self, employee_id: str, conversation_id: UUID | None
    ) -> AsyncIterator[ConversationMemory | None]:
        if conversation_id is None:
            yield None
            return
        now = time.monotonic()
        for key, entry in list(self.entries.items()):
            if not entry.active and now - entry.last_used >= self.idle_seconds:
                del self.entries[key]
        key = (employee_id, conversation_id)
        entry = self.entries.get(key)
        if entry is None:
            if len(self.entries) >= self.max_sessions:
                oldest_idle = next((k for k, item in self.entries.items() if not item.active), None)
                if oldest_idle is None:
                    raise RuntimeError("All conversation slots are busy.")
                del self.entries[oldest_idle]
            entry = _ConversationEntry(ConversationMemory(employee_id))
            self.entries[key] = entry
        entry.active += 1
        self.entries.move_to_end(key)
        try:
            async with entry.lock:
                yield entry.memory
        finally:
            entry.active -= 1
            entry.last_used = time.monotonic()
