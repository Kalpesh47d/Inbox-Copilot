"""The shared 'whiteboard' for ONE email. Every agent reads it and writes its result back to it.

Agents never call each other directly. They post an AgentMessage ("here is a fact for the reply
agent", "your draft was rejected because...") and the orchestrator delivers it.
"""
from dataclasses import dataclass, field

from agents.reviewer import Review
from agents.triage import Triage


@dataclass
class AgentMessage:
    sender: str    # "actions"
    to: str        # "reply"
    kind: str      # "context" | "feedback" | "request"
    content: str


@dataclass
class Step:
    n: int
    agent: str
    ok: bool
    seconds: float
    detail: str


@dataclass
class EmailState:
    email: dict                                # id, sender, subject, date, ...
    body: str = ""                             # read lazily from Gmail
    triage: Triage | None = None
    actions: list | None = None                # None = the actions agent has not run yet
    draft: str | None = None
    review: Review | None = None               # reset to None whenever a new draft is written
    rounds: int = 0                            # how many drafts have been written
    has_reply: bool = False                    # a reply row already exists (maybe discarded by the user)
    draft_in_gmail: bool = False
    messages: list[AgentMessage] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    failed: set[str] = field(default_factory=set)   # agents that failed for this email
    notes: list[str] = field(default_factory=list)
