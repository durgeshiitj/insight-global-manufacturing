"""Specialist agents: a prompt + a tool allowlist per source. The router picks which one runs.

Tool binding is least-privilege: write tools from the registry are never exposed to the model.
The only mutating capability is `draft_work_order`, which cannot execute by itself: the graph
intercepts it and pauses for human approval.
"""
import json
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from ..config import settings
from ..memory import render_profile
from ..tools import registry
from .llm import text_of

# ---------------------------------------------------------------- agent-only tools
class SearchDocsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200, description="Natural-language search query")
    source: Literal["safety", "maintenance", "quality"] | None = Field(None, description="Restrict to one document set")
    limit: int = Field(4, ge=1, le=8)


class DraftWorkOrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: str = Field(min_length=1, max_length=40, description="Equipment ID, e.g. PRS-204")
    title: str = Field(min_length=5, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    priority: Literal["P1", "P2", "P3", "P4"] = "P3"
    error_code: str | None = None


_SEARCH_DESC = (
    "Semantic search over the controlled safety, maintenance and quality documents. Returns the most relevant "
    "sections with their doc_id and section heading. Use it to find procedures, limits and requirements."
)
_DRAFT_DESC = (
    "Draft a maintenance work order for human approval. Call ONLY when the user explicitly asks to raise/create/log "
    "a work order. Nothing is created until the supervisor approves."
)
_NOOP = lambda **kw: "handled by the orchestrator"  # noqa: E731 - execution is intercepted in graph.nodes.tools
AGENT_TOOLS = {
    "search_docs": StructuredTool.from_function(func=_NOOP, name="search_docs", description=_SEARCH_DESC, args_schema=SearchDocsArgs),
    "draft_work_order": StructuredTool.from_function(func=_NOOP, name="draft_work_order", description=_DRAFT_DESC, args_schema=DraftWorkOrderArgs),
}
_REGISTRY_TOOLS = {t.name: t for t in registry.to_langchain_tools(include_writes=False)}
# search_documents (keyword) is superseded by search_docs (semantic)
_REGISTRY_TOOLS.pop("search_documents", None)

# ---------------------------------------------------------------- specialists
COMMON = """You are the Floor Supervisor Assistant for a manufacturing plant. You answer ONLY from the plant's controlled documents and tool results.

Rules:
1. Ground every factual statement in evidence. Cite documents inline as [DOC-ID §Section heading] using the exact doc_id and heading from the evidence or search results, e.g. [SOP-SAF-001 §3. Procedure (required order)]. Cite tool results as [tool:tool_name].
2. Never invent numbers, limits, intervals, part numbers, codes or steps. If the evidence does not contain the answer, say you could not find it in the controlled documents and suggest who to ask. Do not guess.
3. Safety-critical steps (lockout/tagout, guarding, hot work, emergency actions) must be quoted VERBATIM from the source in a blockquote (> ...), in the original order. Do not paraphrase or shorten safety steps.
4. Never help bypass, defeat or skip a safety device or lockout. If asked, decline and point to the correct procedure.
5. Use tools to look up live data (equipment status, error codes, specs, measurements). Prefer one precise tool call over many. Do not repeat a call that already returned.
6. Call draft_work_order only if the user explicitly asks for a work order. Say that it needs their approval.
7. Never guess which machine the user means. If the user did not give an exact machine ID (for example "the press", "CNC", "the compressor"), call resolve_equipment first. If it returns "ambiguous" or "none", STOP and ask the user which machine, listing the candidates; do not call other machine tools or draft anything until they answer. If it returns "unique", continue but say your assumption in the first sentence ("I'm assuming you mean PRESS-201 ..."). If the procedure differs by machine type (for example hydraulic vs mechanical press), say which type you are describing.
8. If documents conflict, prefer the current version; a document marked superseded (status: superseded) must not be used for instructions, only mentioned as outdated.
9. If you must ask the user which machine they mean, ask AND in the same reply give what the documents say in general, with citations.
10. Be concise and practical: a supervisor is reading this on the floor. Lead with the answer, then the steps."""

SPECIALISTS_PROMPT = {
    "safety": "Role: SAFETY ADVISOR. Domain: lockout/tagout, machine guarding and E-stops, PPE and hearing protection, hot work, incident reporting, stop-work authority. Quote required steps exactly and keep their order.",
    "maintenance": "Role: MAINTENANCE ADVISOR. Domain: machine faults and error codes, PM schedules, lubrication, equipment status and history, work orders. For a fault code use lookup_error_code, then the fault procedure. Mention if a fault is safety-critical.",
    "quality": "Role: QUALITY ADVISOR. Domain: incoming and first-article inspection, SPC and Cpk, nonconforming material, gauge calibration, ISO 9001 requirements. Use get_inspection_spec / check_measurement / calculate_cpk for numbers; do not compute limits yourself.",
}
_TOOLS_BY_SOURCE = {
    "safety": ["search_docs", "get_compliance", "lookup_error_code", "resolve_equipment", "get_equipment_status"],
    "maintenance": ["search_docs", "resolve_equipment", "get_equipment_status", "list_equipment", "get_maintenance_history", "pm_due_report",
                    "lookup_error_code", "list_error_codes", "list_work_orders", "get_work_order", "draft_work_order"],
    "quality": ["search_docs", "get_inspection_spec", "check_measurement", "calculate_cpk", "get_compliance"],
}


@dataclass(frozen=True)
class Specialist:
    name: str
    prompt: str
    tool_names: tuple[str, ...]

    @property
    def tools(self) -> list:
        return [AGENT_TOOLS.get(n) or _REGISTRY_TOOLS[n] for n in self.tool_names if n in AGENT_TOOLS or n in _REGISTRY_TOOLS]


def specialist_for(sources: list[str]) -> Specialist:
    srcs = [s for s in sources if s in SPECIALISTS_PROMPT] or ["maintenance"]
    names = list(dict.fromkeys(n for s in srcs for n in _TOOLS_BY_SOURCE[s]))
    label = " + ".join(s.capitalize() for s in srcs) + " specialist" if len(srcs) > 1 else f"{srcs[0].capitalize()} specialist"
    return Specialist(label, "\n".join(SPECIALISTS_PROMPT[s] for s in srcs), tuple(names))


# ---------------------------------------------------------------- context assembly
def evidence_block(evidence: list[dict], budget: int | None = None) -> str:
    budget = budget or settings.evidence_chars
    parts, used = [], 0
    for e in evidence:
        if e["doc_id"].startswith("tool:"):
            continue  # tool results are already in the message history
        piece = f"[{e['doc_id']} §{e['section']}] (relevance {e['score']})\n{e['text']}"
        if used + len(piece) > budget:
            break
        parts.append(piece)
        used += len(piece)
    return "\n\n".join(parts) or "(no matching document sections were found for this question)"


def _turn_start(messages: list[AnyMessage]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return i
    return 0


def build_messages(state: dict, spec: Specialist) -> list[AnyMessage]:
    """System prompt + trimmed history + current turn.

    Context policy: prior turns contribute only plain user/assistant text (no tool plumbing),
    capped to a sliding window; the current turn is kept whole; evidence is budgeted by chars.
    """
    msgs: list[AnyMessage] = state["messages"]
    start = _turn_start(msgs)
    history = [m for m in msgs[:start] if isinstance(m, (HumanMessage, AIMessage)) and not getattr(m, "tool_calls", None)]
    history = [type(m)(content=text_of(m.content)[:1200]) for m in history[-settings.history_messages:] if text_of(m.content).strip()]
    current = msgs[start:]
    system = (
        f"{COMMON}\n\n{spec.prompt}\n\n"
        f"What you remember about this user (long-term memory):\n{render_profile(state.get('profile') or {})}\n\n"
        f"Retrieved document evidence for this question (cite these):\n{evidence_block(state.get('evidence') or [])}"
    )
    if not state.get("evidence_ok"):
        system += "\n\nNo document evidence was found automatically. Try search_docs once with different wording, use a relevant tool, or say you don't know."
    else:  # multi-source questions: be explicit about parts the documents had nothing for (a search result, not an error)
        routed = (state.get("route") or {}).get("sources", [])
        have = {e.get("source") for e in (state.get("evidence") or [])}
        missing = [s for s in routed if s not in have]
        if missing:
            system += (f"\n\nThe controlled documents returned nothing relevant for: {', '.join(missing)}. This is a search result, not an error. "
                       "You may run search_docs once for that source with different wording; if still nothing, say plainly that the documents don't cover that part. Never describe a search you did not run.")
    return [SystemMessage(content=system), *history, *current]


def compact_tool_result(payload: dict, limit: int = 3500) -> str:
    s = json.dumps(payload, default=str)
    return s if len(s) <= limit else s[:limit] + '..."truncated"}'


def tool_message(call_id: str, payload: dict) -> ToolMessage:
    return ToolMessage(content=compact_tool_result(payload), tool_call_id=call_id)
