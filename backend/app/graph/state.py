from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

RESET = {"type": "_reset"}


def trace_reducer(old: list[dict] | None, new: list[dict] | None) -> list[dict]:
    """Append trace events; a leading RESET marker starts a fresh trace (new turn on a persisted thread)."""
    new = new or []
    if new and new[0].get("type") == "_reset":
        return new[1:]
    return (old or []) + new


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]  # short-term (thread) memory
    user_id: str
    profile: dict  # long-term memory facts for this user
    guard: dict  # {input_ok, flags, reason, escalate}
    query: str  # standalone retrieval query (follow-ups resolved from history)
    route: dict  # RouteDecision
    retrieved: list[dict]  # gated retrieval hits for this turn
    evidence: list[dict]  # everything the answer may cite: retrieved + tool results
    evidence_ok: bool
    tool_iters: int  # agent<->tools rounds this turn (bounded)
    tool_calls_total: int  # tool executions this turn (bounded)
    started_at: float  # wall-clock budget start
    pending_action: dict | None  # drafted work order awaiting human approval
    work_order: dict | None
    outcome: str | None  # approval result: approved | rejected | failed
    draft: dict | None  # raw agent text kept across an approval pause
    answer: dict | None  # FinalAnswer
    trace: Annotated[list[dict], trace_reducer]  # events for the UI "why this answer" panel
