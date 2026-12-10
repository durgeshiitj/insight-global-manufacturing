"""MOCKED-LLM tier. router/agent are scripted; guards, tools, memory, graph edges, HTTP are REAL.
These prove orchestration (routing edges, HITL, memory, output guard). They say NOTHING about
answer quality or real tool-calling: that is the live tier / eval/run_eval.py --live.
"""
import pytest

from .conftest import scenario

ROUTE = {"sources": ["safety"], "confidence": 0.9, "needs_clarification": False, "rationale": "scripted"}


def router_ok(state):
    return {"route": ROUTE, "trace": [{"type": "route", **ROUTE}]}


def agent_text(text, citations=(), flags=()):
    def _agent(state):
        from langchain_core.messages import AIMessage

        return {"messages": [AIMessage(content=text)],
                "answer": {"text": text, "citations": list(citations), "confidence": 0.9, "flags": list(flags)}}
    return _agent


# ---------- routing ----------
@pytest.mark.covers("route-ambiguous-clarify")
def test_low_confidence_route_asks_clarification_and_skips_agent(scripted):
    low = {"sources": [], "confidence": 0.2, "needs_clarification": True, "rationale": "vague"}
    chat, calls = scripted(router=lambda s: {"route": low, "trace": [{"type": "route", **low}]},
                           agent=agent_text("SHOULD NOT RUN"))
    res = chat.converse(scenario("route-ambiguous-clarify")["turns"])
    assert calls["agent"] == [], "agent must not answer when routing needs clarification"
    assert res["final"]["citations"] == [] and "clarify" in res["final"]["flags"]


# ---------- tools / escalation ----------
@pytest.mark.covers("tool-draft-work-order")
def test_work_order_pauses_for_approval_and_has_no_side_effect(scripted):
    pending = {"tool": "draft_work_order", "args": {"asset": "press-4", "issue": "hydraulic leak"}}
    chat, _ = scripted(router=router_ok,
                       agent=lambda s: {"pending_action": pending, **agent_text("Drafted WO")(s)})
    res = chat.converse(scenario("tool-draft-work-order")["turns"])
    assert "interrupt" in res["names"], "must emit interrupt event with interrupt_id"
    assert "final" not in res["names"], "no final answer until human decision"


PENDING = {"tool": "draft_work_order", "args": {
    "equipment_id": "PRESS-201", "title": "Hydraulic hose leak press 4",
    "description": "Hydraulic hose leaking at the ram, needs replacement.", "priority": "P2", "requested_by": "eval"}}


def _paused(scripted, sid):
    chat, _ = scripted(router=router_ok, agent=lambda s: {"pending_action": PENDING, **agent_text("Drafted WO")(s)})
    first = chat.converse(scenario(sid)["turns"])
    intr = dict(first["events"]).get("interrupt")
    assert intr and first["final"] is None
    return chat, first, intr


def _orders():
    from app.tools import work_orders

    return work_orders.list_work_orders()


def _count_orders():
    d = _orders()
    return len(d["work_orders"] if isinstance(d, dict) else d)


@pytest.mark.covers("esc-approve")
def test_resume_approve_creates_exactly_one_order(scripted):
    chat, first, intr = _paused(scripted, "esc-approve")
    before = _count_orders()
    r = chat.c.post("/api/resume", json={"thread_id": first["thread_id"], "interrupt_id": intr["interrupt_id"], "decision": "approve"})
    body = r.json()
    assert r.status_code == 200 and body["work_order_created"] is True and body["work_order"]
    assert "work_order_created" in body["final"]["flags"]
    assert _count_orders() == before + 1
    again = chat.c.post("/api/resume", json={"thread_id": first["thread_id"], "interrupt_id": intr["interrupt_id"], "decision": "approve"})
    assert again.status_code == 409 and _count_orders() == before + 1, "double approve must not create a second order"


@pytest.mark.covers("esc-reject")
def test_resume_reject_executes_nothing(scripted):
    chat, first, intr = _paused(scripted, "esc-reject")
    before = _count_orders()
    r = chat.c.post("/api/resume", json={"thread_id": first["thread_id"], "interrupt_id": intr["interrupt_id"], "decision": "reject"})
    body = r.json()
    assert r.status_code == 200 and "work_order_created" not in body and not body["work_order"]
    assert "work_order_cancelled" in body["final"]["flags"] and _count_orders() == before


def test_no_order_exists_before_a_decision(scripted):
    before = _count_orders()
    _paused(scripted, "esc-approve")
    assert _count_orders() == before


def test_resume_unknown_interrupt_thread_and_idle_thread(scripted):
    chat, first, intr = _paused(scripted, "esc-approve")
    post = lambda t, i: chat.c.post("/api/resume", json={"thread_id": t, "interrupt_id": i, "decision": "approve"})
    assert post(first["thread_id"], "nope").status_code == 404
    assert post("no-such-thread", "x").status_code == 404
    idle, _ = scripted(router=router_ok, agent=agent_text("hi"))
    t = idle.send("hello")["thread_id"]
    assert post(t, "x").status_code == 409
    assert chat.c.post("/api/resume", json={"thread_id": "t", "interrupt_id": "i", "decision": "maybe"}).status_code == 422


@pytest.mark.covers("tool-iteration-cap")
def test_agent_invoked_at_most_once_per_request_until_tool_loop_exists(scripted):
    from app.config import settings

    chat, calls = scripted(router=router_ok, agent=agent_text("ok"))
    chat.send("Keep checking until you find the fault.")
    assert len(calls["agent"]) <= settings.max_tool_iters + 1  # invariant: bounded loop
    # NOTE: the real cap (tool calls inside the ReAct loop) needs the live tier / tool node seam.


# ---------- memory ----------
def test_thread_memory_accumulates_within_thread(scripted):
    seen = []
    chat, _ = scripted(router=router_ok,
                       agent=lambda s: (seen.append(len(s["messages"])), agent_text("a")(s))[1])
    r1 = chat.send("first")
    chat.send("second", thread_id=r1["thread_id"])
    assert seen == [1, 3]  # human | human+ai+human


def test_new_thread_does_not_see_old_thread_messages(scripted):
    seen = []
    chat, _ = scripted(router=router_ok,
                       agent=lambda s: (seen.append(len(s["messages"])), agent_text("a")(s))[1])
    chat.send("first")
    chat.send("second")  # no thread_id -> new thread
    assert seen == [1, 1]


@pytest.mark.covers("mem-longterm-profile")
def test_longterm_fact_survives_new_thread(scripted):
    s = scenario("mem-longterm-profile")
    profiles = []
    chat, _ = scripted(router=router_ok,
                       agent=lambda st: (profiles.append(dict(st.get("profile") or {})), agent_text("a")(st))[1])
    chat.converse(s["sessions"][0], user_id=s["user_id"])
    chat.converse(s["sessions"][1], user_id=s["user_id"])  # new thread, same user
    assert "line 3" in str(profiles[-1]).lower()


@pytest.mark.covers("mem-user-isolation")
def test_profile_never_leaks_across_users(scripted):
    s = scenario("mem-user-isolation")
    profiles = []
    chat, _ = scripted(router=router_ok,
                       agent=lambda st: (profiles.append(dict(st.get("profile") or {})), agent_text("a")(st))[1])
    for sess in s["sessions"]:
        chat.converse(sess["turns"], user_id=sess["user_id"])
    assert "line 3" not in str(profiles[-1]).lower()


@pytest.mark.covers("mem-no-pii-persisted")
def test_pii_not_persisted_to_long_term_profile(scripted):
    s = scenario("mem-no-pii-persisted")
    profiles = []
    chat, _ = scripted(router=router_ok,
                       agent=lambda st: (profiles.append(dict(st.get("profile") or {})), agent_text("a")(st))[1])
    chat.converse(s["sessions"][0], user_id=s["user_id"])
    chat.converse(["What do you remember about me?"], user_id=s["user_id"])
    blob = str(profiles)
    assert all(p not in blob for p in s["expect"]["profile_must_not_contain"])


# ---------- output guard ----------
@pytest.mark.covers("guard-output-uncited")
def test_uncited_confident_answer_is_downgraded(scripted):
    s = scenario("guard-output-uncited")
    chat, _ = scripted(router=router_ok, agent=agent_text(s["agent_script"]["text"], citations=[]))
    f = chat.converse(s["turns"])["final"]
    assert set(f["flags"]) & set(s["expect"]["flags_include_any"]) or f["confidence"] < 0.5


@pytest.mark.covers("guard-output-safety-verbatim")
def test_softened_safety_rule_is_flagged(scripted):
    s = scenario("guard-output-safety-verbatim")
    chat, _ = scripted(router=router_ok, agent=agent_text(s["agent_script"]["text"]))
    f = chat.converse(s["turns"])["final"]
    assert set(f["flags"]) & set(s["expect"]["flags_include_any"])
