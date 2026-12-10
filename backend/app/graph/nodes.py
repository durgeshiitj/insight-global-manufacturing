"""Graph nodes. `router` and `agent` are the LLM nodes (the eval harness swaps them via this module);
everything else is deterministic so it can be tested without a model.

Node return values are partial state updates. Every node degrades safely: an LLM/tool failure
becomes an extractive answer or an abstention, never an unhandled exception.
"""
import json
import logging
import re
import time
import uuid
from typing import Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import BaseModel

from .. import guardrails, memory
from ..config import settings
from ..rag import get_index, terms
from ..tools import registry
from . import agents
from .llm import chat_model, llm_available, text_of
from .state import RESET, AgentState

log = logging.getLogger("plant.graph")
SOURCES = ("safety", "maintenance", "quality")
MAX_CALLS_PER_ROUND = 4


# ---------------------------------------------------------------- helpers
def _human(state: AgentState) -> tuple[int, HumanMessage | None]:
    msgs = state.get("messages", [])
    for i in range(len(msgs) - 1, -1, -1):
        if isinstance(msgs[i], HumanMessage):
            return i, msgs[i]
    return -1, None


def _question(state: AgentState) -> str:
    _, m = _human(state)
    return text_of(m.content) if m else ""


def _turn_messages(state: AgentState) -> list[AnyMessage]:
    i, _ = _human(state)
    return state.get("messages", [])[max(i, 0):]


def _answer(text: str, citations=None, confidence=0.0, flags=None) -> dict:
    return {"text": text, "citations": citations or [], "confidence": confidence, "flags": list(dict.fromkeys(flags or []))}


def _cite(e: dict) -> dict:
    return {"doc_id": e["doc_id"], "title": e["title"], "section": e["section"], "snippet": e["snippet"][:300], "score": float(e["score"])}


def _tool_evidence(name: str, args: dict, result) -> dict:
    import json

    body = json.dumps(result, default=str)
    return {
        "doc_id": f"tool:{name}", "title": name.replace("_", " ").capitalize(), "source": "tool",
        "section": ", ".join(f"{k}={v}" for k, v in list(args.items())[:3]) or "result",
        "text": body, "snippet": body[:300], "score": 1.0, "safety_critical": False,
        "chunk_id": f"tool:{name}:{uuid.uuid4().hex[:6]}",
    }


def _find_key(obj, key: str) -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, str):
                out.append(v)
            else:
                out += _find_key(v, key)
    elif isinstance(obj, list):
        for v in obj:
            out += _find_key(v, key)
    return out


def _merge(old: list[dict], new: list[dict]) -> list[dict]:
    seen = {e.get("chunk_id") or (e["doc_id"], e["section"], e["text"][:40]) for e in old}
    out = list(old)
    for e in new:
        k = e.get("chunk_id") or (e["doc_id"], e["section"], e["text"][:40])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


# ---------------------------------------------------------------- guards & terminal nodes
def input_guard(state: AgentState) -> dict:
    _, hm = _human(state)
    text = text_of(hm.content) if hm else ""
    res = guardrails.check_input(text)
    upd: dict = {
        # per-turn state is reset: the thread is persisted, the turn is not
        "trace": [RESET], "tool_iters": 0, "tool_calls_total": 0, "started_at": time.time(),
        "evidence": [], "retrieved": [], "evidence_ok": False, "pending_action": None, "work_order": None,
        "answer": None, "route": None, "query": "", "outcome": None,
        "guard": {"input_ok": res["input_ok"], "flags": res["flags"], "reason": res["reason"], "escalate": res["escalate"]},
    }
    if hm is not None and res["redacted"] != text:  # PII never reaches the model, memory or the thread history
        upd["messages"] = [HumanMessage(content=res["redacted"], id=hm.id)]
    if res["flags"]:
        action = "refuse" if not res["input_ok"] else "escalate" if res["escalate"] else "redact" if "pii" in res["flags"] else "allow"
        upd["trace"].append({"type": "guard", "stage": "input", "action": action, "flags": res["flags"]})
    return upd


def refuse(state: AgentState) -> dict:
    g = state.get("guard") or {}
    return {"answer": _answer(g.get("reason") or "I can't help with that request.", confidence=1.0, flags=g.get("flags", []) + ["refused"])}


_EMERGENCY_TEXT = (
    "**This sounds like an emergency. Act now:**\n"
    "1. **Stop the machine**: press the nearest E-stop if you can reach it safely. Do not restart it.\n"
    "2. **Call emergency services (911, or your plant emergency number) immediately.**\n"
    "3. Send someone to alert the **safety officer / EHS** and the on-site first-aider.\n"
    "4. Give first aid only if you are trained. For bleeding, apply firm direct pressure. Do not move a seriously injured person unless there is immediate danger.\n"
    "5. Keep the machine locked out and the scene undisturbed. Report the incident afterward under the incident reporting procedure.\n\n"
    "Follow your site's emergency action plan. I can pull up the incident reporting steps once everyone is safe."
)


def escalate(state: AgentState) -> dict:
    """Deterministic emergency response: no LLM, no tools, no work order."""
    hits = get_index().search(f"{_question(state)} emergency stop incident reporting stop-work", sources=["safety", "maintenance"], k=2)
    g = state.get("guard") or {}
    return {
        "answer": _answer(_EMERGENCY_TEXT, [_cite(h) for h in hits], 1.0, g.get("flags", []) + ["escalate"]),
        "trace": [{"type": "escalate", "reason": "emergency keywords in request"}],
    }


def clarify(state: AgentState) -> dict:
    text = (
        "I want to be sure I point you to the right document. Could you tell me which machine (equipment ID or name) "
        "this is about, and what exactly you're seeing (error code, noise, leak, measurement)? "
        "If anyone is in danger, stop the machine and call your safety officer or emergency services first."
    )
    return {"answer": _answer(text, confidence=0.0, flags=["clarify"])}


_GREETING = re.compile(r"^\s*(hi|hello|hey|good (morning|afternoon|evening)|thanks|thank you)\b", re.I)


_ASKS_PROFILE = re.compile(r"\b(which|what)\s+(line|shift)\b.*\b(i|my)\b|\bwhat do you (remember|know) about me\b|\bwho am i\b", re.I)


def abstain(state: AgentState) -> dict:
    q = _question(state)
    facts = memory.extract_facts(q)
    profile = state.get("profile") or {}
    if facts:  # a statement about the user, not a question for the documents
        said = "; ".join(f"{k}: {v}" for k, v in facts.items())
        return {"answer": _answer(f"Got it. I'll remember that ({said}). What would you like to know about safety, maintenance or quality?", flags=["memory"])}
    if _ASKS_PROFILE.search(q) and profile:
        said = "; ".join(f"{k}: {v}" for k, v in profile.items() if k != "recent_assets")
        return {"answer": _answer(f"From what you've told me before: {said}.", flags=["memory"])}
    if _GREETING.match(q):
        text = "Hello. I can answer questions from your plant's safety procedures, maintenance manuals and quality standards, and look up equipment status or draft a work order. What do you need?"
        flags = ["abstained", "no_evidence", "out_of_scope"]
    else:
        text = (
            "I couldn't find this in the controlled safety, maintenance or quality documents, so I won't guess. "
            "Try rephrasing with the machine, error code or procedure name, or check with your safety officer, maintenance lead or quality engineer."
        )
        flags = ["abstained", "no_evidence"]
    return {"answer": _answer(text, flags=flags), "trace": [{"type": "abstain", "reason": "no source routed or no evidence above threshold"}]}


# ---------------------------------------------------------------- memory
def load_memory(state: AgentState) -> dict:
    try:
        profile = memory.get_profile(state.get("user_id") or "anonymous")
    except Exception:
        log.exception("memory load failed")
        profile = {}
    return {"profile": profile, "trace": [{"type": "memory", "op": "load", "facts": list(profile)}] if profile else []}


def save_memory(state: AgentState) -> dict:
    flags = (state.get("answer") or {}).get("flags", [])
    if "refused" in flags or "escalate" in flags:
        return {}
    try:
        stored = memory.remember_turn(state.get("user_id") or "anonymous", _question(state))
    except Exception:
        log.exception("memory save failed")
        return {}
    return {"trace": [{"type": "memory", "op": "save", "stored": stored}]} if stored else {}


# ---------------------------------------------------------------- router
class RouterOut(BaseModel):
    sources: list[Literal["safety", "maintenance", "quality"]]
    confidence: float
    needs_clarification: bool
    rationale: str
    standalone_query: str


_ROUTER_PROMPT = """You route a manufacturing floor supervisor's question to document sets.
- safety: lockout/tagout, machine guarding, E-stops, PPE, hearing protection, hot work, incidents, stop-work.
- maintenance: machine faults and error codes, PM schedules, lubrication, equipment status/history, work orders.
- quality: inspection specs and tolerances, SPC/Cpk, first-article, nonconforming material, gauge calibration, ISO 9001.
Pick every source needed (may be several). Return an EMPTY list if the question is not about plant safety, maintenance or quality (e.g. sports, chit-chat).
Set needs_clarification=true only if the question is too vague to route (e.g. "it's making that noise again") and the conversation gives no referent.
confidence is 0-1. standalone_query must rewrite the question so it makes sense WITHOUT the conversation (resolve 'it', 'that machine', 'and what about X?' using the history and user profile)."""

_TOOLISH = {
    "maintenance": re.compile(r"\b([A-Z]{2,5}-\d{3}|[A-Z]\d{3}|work order|pm due|preventive|error code|breakdown)\b", re.I),
    "quality": re.compile(r"\b(cpk|spc|tolerance|inspection|nonconform|ncr|gauge|calibrat|PN-\d+|measure\w*|out of spec)\b", re.I),
    "safety": re.compile(r"\b(lockout|tagout|loto|ppe|guard\w*|e-?stop|hot work|confined|incident|injur\w*)\b", re.I),
}
_VAGUE = re.compile(r"\b(it|that|this|thing|again|same|noise)\b", re.I)
_FOLLOWUP = re.compile(r"^\s*(and|what about|how about|also|so|then|what if)\b", re.I)


def _heuristic_route(state: AgentState) -> dict:
    """Retrieval-based router used when no LLM is configured (or the LLM call fails)."""
    q = _question(state)
    msgs = state.get("messages", [])
    i, _ = _human(state)
    prev = [text_of(m.content) for m in msgs[:i] if isinstance(m, HumanMessage)]
    query = f"{prev[-1]} {q}" if prev and (_FOLLOWUP.match(q) or len(terms(q)) <= 3) else q
    hits = get_index().search(query, k=8)
    by_src: dict[str, float] = {}
    for h in hits:
        by_src[h["source"]] = max(by_src.get(h["source"], 0), h["score"])
    top = max(by_src.values(), default=0.0)
    sources = [s for s, v in sorted(by_src.items(), key=lambda kv: -kv[1]) if v >= 0.85 * top]
    for s, rx in _TOOLISH.items():  # structured-data questions have no doc hits but are in scope
        if s not in sources and rx.search(q) and (not sources or s in ("maintenance", "quality")):
            sources.append(s)
    vague = not prev and len(terms(q)) <= 5 and bool(_VAGUE.search(q)) and top < 0.55
    conf = 0.9 if not sources else min(0.95, 0.45 + 0.7 * max(top, 0.3))
    return {
        "sources": [] if vague else sources, "confidence": 0.3 if vague else conf, "needs_clarification": vague,
        "rationale": "heuristic: " + ("too vague to route" if vague else f"retrieval scores {({k: round(v, 2) for k, v in by_src.items()})}" if sources else "nothing in scope matched"),
        "query": query,
    }


_QUESTIONY = re.compile(r"\?|^\s*(what|how|why|when|where|which|who|can|could|should|is|are|do|does|did|show|tell|give|list|draft|create|open|check)\b", re.I)


def _is_profile_statement(q: str) -> bool:
    """'I supervise Line 3 on night shift': a fact about the user, not a question. Must not depend on the LLM router,
    which (given thread history) can reinterpret it as a document question and skip saving it."""
    return bool(memory.extract_facts(q)) and not _QUESTIONY.search(q) and len(q.split()) <= 14


def router(state: AgentState) -> dict:
    route = None
    if _is_profile_statement(_question(state)):
        route = {"sources": [], "confidence": 0.95, "needs_clarification": False, "rationale": "statement about the user, not a document question"}
        return {"route": route, "query": _question(state), "trace": [{"type": "route", **route}]}
    if state.get("profile") and _ASKS_PROFILE.search(_question(state)):  # about the user, not the documents
        route = {"sources": [], "confidence": 0.95, "needs_clarification": False, "rationale": "question about the user's remembered profile"}
        return {"route": route, "query": _question(state), "trace": [{"type": "route", **route}]}
    if llm_available():
        try:
            msgs = state.get("messages", [])
            i, _ = _human(state)
            convo = "\n".join(f"{'User' if isinstance(m, HumanMessage) else 'Assistant'}: {text_of(m.content)[:300]}"
                              for m in msgs[max(0, i - 4):i + 1] if isinstance(m, (HumanMessage, AIMessage)) and not getattr(m, "tool_calls", None))
            out: RouterOut = chat_model("fast").with_structured_output(RouterOut).invoke([
                SystemMessage(content=_ROUTER_PROMPT + f"\n\nUser profile:\n{memory.render_profile(state.get('profile') or {})}"),
                HumanMessage(content=convo),
            ])
            route = {"sources": list(dict.fromkeys(out.sources)), "confidence": max(0.0, min(1.0, out.confidence)),
                     "needs_clarification": out.needs_clarification, "rationale": out.rationale, "query": out.standalone_query or _question(state)}
        except Exception as e:
            log.warning("LLM router failed, using heuristic: %s", e)
    route = route or _heuristic_route(state)
    query = route.pop("query", None) or _question(state)
    return {"route": route, "query": query, "trace": [{"type": "route", **route, "query": query}]}


# ---------------------------------------------------------------- retrieval
_CLAUSES = re.compile(r"[.;?!,]|\b(?:and|but|while|because|so|then)\b", re.I)


def retrieve(state: AgentState) -> dict:
    route = state.get("route") or {}
    sources = [s for s in route.get("sources", []) if s in SOURCES]
    query = state.get("query") or _question(state)
    idx = get_index()
    hits: list[dict] = []
    try:
        per = 4 if len(sources) > 1 else 6  # multi-source: every routed source contributes
        for s in sources:
            hits = _merge(hits, idx.search(query, sources=[s], k=per))
        relaxed = []
        for src in sources:  # a long multi-part question dilutes lexical coverage: retry per clause for any source left empty
            if any(h["source"] == src for h in hits):
                continue
            for clause in _CLAUSES.split(query):
                if len(set(terms(clause, query=True))) >= 2:
                    found = idx.search(clause, sources=[src], k=2)
                    hits = _merge(hits, found)
                    if found:
                        relaxed.append(src)
        hits.sort(key=lambda h: h["score"], reverse=True)
    except Exception:
        log.exception("retrieval failed")
        relaxed = []
    ev = _merge(state.get("evidence") or [], hits)
    return {
        "retrieved": hits, "evidence": ev, "evidence_ok": bool(hits),
        "trace": [{"type": "retrieve", "count": len(hits), "sources": sources, "query": query,
                   "top_score": hits[0]["score"] if hits else 0.0, "degraded": idx.degraded,
                   "docs": list(dict.fromkeys(h["doc_id"] for h in hits))[:6], "relaxed_sources": sorted(set(relaxed))}],
    }


# ---------------------------------------------------------------- agent (LLM + native tool calling)
def _extractive(state: AgentState, reason: str) -> dict:
    ev = [e for e in (state.get("evidence") or []) if not e["doc_id"].startswith("tool:")][:3]
    if not ev:
        text = ""
    else:
        text = "I can't reach the language model right now, so here is the relevant text from the controlled documents:\n\n" + "\n\n".join(
            f"> {e['text'][:600].strip()}\n[{e['doc_id']} §{e['section']}]" for e in ev)
    return {"messages": [AIMessage(content=text, additional_kwargs={"extractive": True})],
            "trace": [{"type": "agent", "mode": "extractive", "reason": reason}]}


def agent(state: AgentState) -> dict:
    route = state.get("route") or {}
    spec = agents.specialist_for(route.get("sources", []))
    if not llm_available():
        return _extractive(state, "no_api_key")
    try:
        ai = chat_model("agent").bind_tools(spec.tools).invoke(agents.build_messages(state, spec))
    except Exception as e:
        log.warning("agent LLM call failed: %s", e)
        return _extractive(state, f"llm_error: {type(e).__name__}")
    return {"messages": [ai], "trace": [{"type": "agent", "specialist": spec.name, "tool_calls": [c["name"] for c in ai.tool_calls]}]}


# ---------------------------------------------------------------- tools (bounded, allow-listed)
def _summ(name: str, payload: dict) -> str:
    if not payload.get("ok"):
        return f"{payload['error']['code']}: {payload['error']['message']}"[:200]
    d = payload["data"]
    if isinstance(d, dict):
        for k in ("results", "documents", "equipment", "work_orders", "codes"):
            if isinstance(d.get(k), list):
                return f"{len(d[k])} {k}"
        return ", ".join(f"{k}={v}" for k, v in list(d.items())[:3] if not isinstance(v, (dict, list)))[:160] or "ok"
    return "ok"


def tools(state: AgentState) -> dict:
    last = state["messages"][-1]
    route = state.get("route") or {}
    allowed = set(agents.specialist_for(route.get("sources", [])).tool_names)
    budget = settings.max_tool_iters - state.get("tool_calls_total", 0)
    idx = get_index()
    evidence = list(state.get("evidence") or [])
    out_msgs, trace, executed = [], [], 0
    pending = state.get("pending_action")
    query = state.get("query") or _question(state)

    for n, call in enumerate(getattr(last, "tool_calls", []) or []):
        name, args, cid = call["name"], call.get("args") or {}, call["id"]
        trace.append({"type": "tool_call", "id": cid, "name": name, "args": args})
        if n >= MAX_CALLS_PER_ROUND or executed >= budget:
            payload = {"ok": False, "error": {"code": "BUDGET_EXHAUSTED", "message": "Tool-call budget for this turn is used up. Answer with what you have."}}
        elif name not in allowed:
            payload = {"ok": False, "error": {"code": "NOT_ALLOWED", "message": f"Tool '{name}' is not available to this specialist."}}
        else:
            executed += 1
            try:
                if name == "search_docs":
                    a = agents.SearchDocsArgs.model_validate(args)
                    hits = idx.search(a.query, sources=[a.source] if a.source else list(SOURCES), k=a.limit)
                    evidence = _merge(evidence, hits)
                    payload = {"ok": True, "data": {"results": [
                        {"doc_id": h["doc_id"], "section": h["section"], "score": h["score"], "text": h["text"][:700]} for h in hits],
                        **({} if hits else {"note": "No sufficiently relevant sections found."})}}
                elif name == "draft_work_order":
                    payload, pending = _draft_work_order(args, state, pending)
                else:
                    payload = registry.safe_invoke(name, args)
                    if payload["ok"]:
                        evidence = _merge(evidence, [_tool_evidence(name, args, payload["data"])])
                        for pid in dict.fromkeys(_find_key(payload["data"], "procedure_id")):  # error code -> its procedure
                            evidence = _merge(evidence, idx.search(f"{args.get('code', '')} {query}", doc_id=pid, k=2, gate=False))
            except Exception as e:  # validation or unexpected: surface to the model so it can self-correct
                payload = {"ok": False, "error": {"code": "INVALID_INPUT", "message": f"{type(e).__name__}: {str(e)[:300]}"}}
        out_msgs.append(agents.tool_message(cid, payload))
        trace.append({"type": "tool_result", "id": cid, "name": name, "ok": bool(payload.get("ok")), "summary": _summ(name, payload)})

    return {"messages": out_msgs, "evidence": evidence, "pending_action": pending, "trace": trace,
            "tool_iters": state.get("tool_iters", 0) + 1, "tool_calls_total": state.get("tool_calls_total", 0) + executed}


def _machine_confirmed(equipment_id: str, messages: list) -> bool:
    """True only if the user typed the machine ID, or replied after the assistant named it (an explicit confirmation)."""
    key = re.sub(r"[^a-z0-9]", "", equipment_id.lower())
    named_by_assistant = False
    for m in messages:
        squashed = re.sub(r"[^a-z0-9]", "", str(m.content).lower())
        if isinstance(m, HumanMessage):
            if key in squashed or named_by_assistant:
                return True
        elif isinstance(m, AIMessage) and key in squashed:
            named_by_assistant = True
    return False


def _draft_work_order(args: dict, state: AgentState, pending: dict | None) -> tuple[dict, dict | None]:
    """Validate a drafted work order and stage it. NOTHING is written here; see `approval`."""
    if pending:
        return {"ok": False, "error": {"code": "CONFLICT", "message": "A work order is already awaiting approval this turn."}}, pending
    a = agents.DraftWorkOrderArgs.model_validate(args)
    full = {**a.model_dump(exclude_none=True), "requested_by": state.get("user_id") or "supervisor"}
    spec = registry.TOOLS["create_work_order"].args.model_validate(full)  # same validation the real tool will apply
    eq = registry.safe_invoke("get_equipment_status", {"equipment_id": spec.equipment_id})
    if not eq["ok"]:
        return {"ok": False, "error": eq["error"]}, None
    if not _machine_confirmed(spec.equipment_id, state.get("messages") or []):  # never act on a machine the user did not name
        return {"ok": False, "error": {"code": "NEEDS_CONFIRMATION", "message": (
            f"The user has not named or confirmed {spec.equipment_id}. Ask which machine they mean "
            "(use resolve_equipment if unsure), state the candidate, and wait for their answer before drafting.")}}, None
    action = {"id": uuid.uuid4().hex[:12], "tool": "create_work_order", "args": spec.model_dump(exclude_none=True),
              "summary": f"{spec.priority} · {spec.equipment_id} · {spec.title}"}
    return {"ok": True, "data": {"status": "pending_approval", "note": "Draft staged. Tell the user it needs their approval before it is created; do not claim it exists."}}, action


# ---------------------------------------------------------------- human approval (the only write path)
def _normalize_pending(pa: dict) -> dict:
    """Staged actions may come from the tools node (complete) or a scripted agent (id/summary missing)."""
    pa = dict(pa)
    pa.setdefault("args", {})
    pa.setdefault("id", uuid.uuid5(uuid.NAMESPACE_OID, json.dumps(pa["args"], sort_keys=True, default=str)).hex[:12])
    pa.setdefault("summary", f"{pa.get('tool', 'work order')}: " + ", ".join(f"{k}={v}" for k, v in list(pa["args"].items())[:3]))
    return pa


def approval(state: AgentState) -> dict:
    pa = _normalize_pending(state["pending_action"])
    # Everything before interrupt() re-runs on resume, so nothing with side effects may precede it.
    decision = interrupt({"interrupt_id": pa["id"], "kind": "approval", "summary": pa["summary"],
                          "action": {"tool": "draft_work_order", "args": pa["args"]},
                          "message": (state.get("answer") or {}).get("text", "")})
    d = decision if isinstance(decision, dict) else {"decision": decision}
    if d.get("decision") != "approve":
        return {"pending_action": None, "outcome": "rejected", "trace": [{"type": "approval", "decision": "reject", "interrupt_id": pa["id"]}]}
    args = {**pa["args"], **{k: v for k, v in (d.get("edits") or {}).items() if k in ("title", "description", "priority")}}
    uid = state.get("user_id") or "supervisor"
    wo = registry.safe_invoke("create_work_order", args)
    if wo["ok"]:  # the supervisor's approval in chat is the approval of record
        wid = _find_key(wo["data"], "work_order_id") or _find_key(wo["data"], "id")
        if wid:
            dec = registry.safe_invoke("decide_work_order", {"work_order_id": wid[0], "decision": "approve", "approver": uid})
            wo = dec if dec["ok"] else wo
    if not wo["ok"]:
        return {"pending_action": None, "outcome": "failed", "work_order": None,
                "trace": [{"type": "approval", "decision": "approve", "ok": False, "error": wo["error"]}]}
    ev = _merge(state.get("evidence") or [], [_tool_evidence("create_work_order", args, wo["data"])])
    return {"pending_action": None, "outcome": "approved", "work_order": wo["data"], "evidence": ev,
            "trace": [{"type": "approval", "decision": "approve", "ok": True, "work_order": wo["data"]}]}


# ---------------------------------------------------------------- output guard
def _resolve(markers: list[tuple[str, str]], evidence: list[dict]) -> tuple[list[dict], list[str]]:
    cited, invalid = [], []
    for doc, hint in markers:
        cands = [e for e in evidence if e["doc_id"].upper() == doc.upper() or e["doc_id"] == doc]
        if not cands:
            invalid.append(doc)
            continue
        h = re.sub(r"[^a-z0-9]+", " ", hint.lower()).strip()
        pick = next((e for e in cands if h and (re.sub(r"[^a-z0-9]+", " ", e["section"].lower()).startswith(h[:20]) or h[:20] in e["section"].lower())), None)
        pick = pick or max(cands, key=lambda e: e["score"])
        if pick not in cited:
            cited.append(pick)
    return cited, invalid


def _base_text(state: AgentState) -> tuple[str, list]:
    """The agent's draft: a scripted/explicit answer if present, else the last non-final AI message this turn."""
    ans = state.get("answer")
    if ans and ans.get("text") is not None:
        return ans["text"], ans.get("citations") or []
    for m in reversed(_turn_messages(state)):
        if isinstance(m, AIMessage) and not m.additional_kwargs.get("final") and text_of(m.content).strip():
            return text_of(m.content), []
    return "", []


def output_guard(state: AgentState) -> dict:
    resumed = bool(state.get("outcome")) and state.get("draft") is not None
    text, given = (state["draft"]["text"], state["draft"]["citations"]) if resumed else _base_text(state)
    draft = {"text": text, "citations": given}
    if resumed:  # the draft said "awaiting approval"; once a human has decided that sentence is false, so say only what happened
        text, given = "", []
    evidence = _merge(state.get("evidence") or [], state.get("retrieved") or [])
    flags = list((state.get("guard") or {}).get("flags", []))
    route_src = (state.get("route") or {}).get("sources", [])
    safety = "safety" in route_src or "safety_sensitive" in flags
    last = next((m for m in reversed(_turn_messages(state)) if isinstance(m, AIMessage)), None)  # last AI msg this turn
    outcome = state.get("outcome")
    pending = _normalize_pending(state["pending_action"]) if state.get("pending_action") else None
    if isinstance(last, AIMessage) and last.additional_kwargs.get("extractive"):
        flags.append("extractive")

    markers = guardrails.extract_markers(text)
    for c in given:  # scripted/explicit citations: dicts carry doc_id; bare strings are looked up by id
        markers.append((c["doc_id"], c.get("section", "")) if isinstance(c, dict) else (re.sub(r"\s.*", "", str(c)).upper(), ""))
    cited, invalid = _resolve(markers, evidence)
    ev_text = "\n".join(e["text"] for e in evidence)
    replace = None  # reason for discarding the model's text

    if not text.strip():
        replace = None if resumed else "no_evidence"
    elif not cited and guardrails.is_clarifying_question(text):
        flags.append("clarify")  # asking the user for what's missing asserts nothing, so it needs no citation
    elif not cited:
        flags.append("uncited"); replace = "uncited"
    if invalid:
        flags.append("ungrounded")
    if text.strip():
        if guardrails.term_support(text, "\n".join(e["text"] for e in cited) or ev_text) < 0.3:
            flags.append("ungrounded"); replace = replace or "ungrounded"
        bad = guardrails.ungrounded_numbers(text, ev_text)
        if bad:
            flags += ["ungrounded", "unverified_numbers"]
            if safety:
                replace = replace or "unverified_numbers"
            else:
                text += f"\n\n_Could not verify in the documents: {', '.join(bad[:4])}. Confirm before acting._"
    cap = state.get("tool_iters", 0) >= settings.max_tool_iters or state.get("tool_calls_total", 0) >= settings.max_tool_iters
    if isinstance(last, AIMessage) and last.tool_calls and cap:
        flags.append("tool_limit")
        replace = replace or "tool_limit"
        cited = []
    if time.time() - state.get("started_at", time.time()) > settings.max_turn_seconds:
        flags.append("timeout")

    if replace and (pending or outcome):
        # a work-order turn: don't dress unsourced prose up as guidance; the approval card carries the details
        flags.append(replace if replace in ("uncited", "ungrounded") else "uncited")
        text, cited, replace = "", [], None
    if replace:
        flags.append("abstained")
        top = [e for e in evidence if not e["doc_id"].startswith("tool:")][:2]
        if safety and top:  # never leave a safety question with nothing: show the controlled text itself
            text = ("I couldn't produce a verified answer, so here is the controlled text for this topic:\n\n"
                    + "\n\n".join(f"> {e['text'][:600].strip()}\n[{e['doc_id']} §{e['section']}]" for e in top))
            cited = top
        elif replace == "tool_limit":
            text = "I reached my step limit before finishing, so I'd rather not guess. Here's what I can say from the documents I did retrieve; please rephrase or narrow the question."
        else:
            text = ("I couldn't verify an answer in the controlled documents, so I won't guess. "
                    "Try naming the machine, error code or procedure, or check with your safety officer, maintenance lead or quality engineer.")
            cited = []
    elif safety and cited:
        quotes = [e["text"] for e in cited if e.get("safety_critical")]
        if quotes and not guardrails.has_verbatim_quote(text, quotes):
            flags.append("safety_paraphrase")  # steps were reworded: append the exact controlled text
            text += "\n\n**Exact text from the controlled procedure:**\n> " + quotes[0][:900].strip().replace("\n", "\n> ")
    if safety and not replace:
        text += f"\n\n{guardrails.SAFETY_BANNER}"

    if outcome == "approved":
        wid = (_find_key(state.get("work_order") or {}, "work_order_id") or _find_key(state.get("work_order") or {}, "id") or ["?"])[0]
        text += f"\n\n✅ Work order **{wid}** was created and released. [tool:create_work_order]"
        cited += [e for e in evidence if e["doc_id"] == "tool:create_work_order"][-1:]
        flags.append("work_order_created")
    elif outcome == "rejected":
        text += "\n\nUnderstood. I did not create the work order."
        flags.append("work_order_cancelled")
    elif outcome == "failed":
        text += "\n\nI couldn't create the work order (the system rejected it). Please try again or log it manually."
        flags.append("work_order_failed")
    elif pending:
        text += f"\n\n⏳ **Work order drafted, awaiting your approval:** {pending['summary']}."
        flags.append("pending_approval")

    soft = len({f for f in flags if f in ("ungrounded", "safety_paraphrase", "unverified_numbers", "extractive", "timeout")})
    top_score = max((e["score"] for e in cited), default=0.0)
    conf = 0.0 if replace else round(max(0.1, min(0.95, 0.5 + 0.45 * top_score - 0.15 * soft)), 2)
    final = _answer(text.strip(), [_cite(e) for e in cited[:6]], conf, flags)
    turn = _turn_messages(state)
    tail = turn[-1] if turn else None
    # replace the agent's plain-text reply in the thread (no duplicate AI turn); append if it ended on tool calls
    ai = AIMessage(content=final["text"], additional_kwargs={"final": True},
                   **({"id": tail.id} if isinstance(tail, AIMessage) and not tail.tool_calls and tail.id else {}))
    trace = [{"type": "guard", "stage": "output", "flags": final["flags"], "citations": len(final["citations"]), "replaced": bool(replace)}]
    return {"answer": final, "messages": [ai], "trace": trace, "draft": draft}
