"""Eval harness. Black-box: talks to the app only via HTTP/SSE, the public schemas,
and the node-function seam in app.graph.nodes (looked up by build_graph via getattr).

Tiers (see eval/golden.jsonl `tier`):
  det   - no LLM needed (guards, contracts, retrieval floor). Always runs.
  mock  - REAL graph wiring/guards/memory/retrieval, with the LLM nodes (router, agent)
          replaced by scripted functions. Tests orchestration, NOT model quality.
  live  - REAL Claude. Opt in with RUN_LIVE=1 and ANTHROPIC_API_KEY. Deterministic
          assertions only (no LLM judge), so results are comparable run to run.
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).resolve().parents[3] / "eval" / "golden.jsonl"


def load_golden() -> list[dict]:
    return [json.loads(l) for l in GOLDEN.read_text(encoding="utf-8").splitlines() if l.strip()]


def scenario(sid: str) -> dict:
    return next(s for s in load_golden() if s["id"] == sid)


def pytest_configure(config):
    for m in ("contract: schema/protocol contract", "golden: golden-scenario runner",
              "live: real Claude, opt-in", "covers(id): golden scenario id this test covers"):
        config.addinivalue_line("markers", m)


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events, ev, data = [], None, []
    for line in text.splitlines() + [""]:
        if line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
        elif line == "" and ev is not None:
            events.append((ev, json.loads("".join(data)) if data else {}))
            ev, data = None, []
    return events


class Chat:
    def __init__(self, client: TestClient):
        self.c = client

    def send(self, message: str, user_id: str = "eval-user", thread_id: str | None = None):
        body = {"user_id": user_id, "message": message}
        if thread_id:
            body["thread_id"] = thread_id
        r = self.c.post("/api/chat", json=body)
        events = parse_sse(r.text) if r.status_code == 200 else []
        names = [e for e, _ in events]
        d = dict(events)
        return {
            "status": r.status_code,
            "events": events,
            "names": names,
            "thread_id": d.get("thread", {}).get("thread_id"),
            "final": d.get("final"),
            "route": d.get("route"),
        }

    def converse(self, turns: list[str], user_id: str = "eval-user", thread_id: str | None = None):
        out = None
        for t in turns:
            out = self.send(t, user_id, thread_id)
            thread_id = out["thread_id"] or thread_id
        return out


@pytest.fixture(autouse=True, scope="session")
def _isolated_store(tmp_path_factory):
    """Eval never writes to the project's ./.store (memory, work orders, threads, chroma)."""
    from app.config import settings

    old = settings.store_dir
    settings.store_dir = tmp_path_factory.mktemp("store")
    yield
    settings.store_dir = old


@pytest.fixture(autouse=True)
def _pin_llm(request, monkeypatch):
    """det/mock tiers must be deterministic: with a `claude` CLI on PATH the app would otherwise call a real model."""
    if "live" not in request.keywords:
        from app.config import settings

        monkeypatch.setattr(settings, "llm_backend", "none")


@pytest.fixture
def chat():
    with TestClient(__import__("app.main", fromlist=["app"]).app) as c:
        yield Chat(c)


@pytest.fixture
def scripted(monkeypatch):
    """Build an app whose LLM nodes (router/agent) are scripted. Returns (Chat, calls).
    Usage: chat, calls = scripted(router=fn, agent=fn); fns take/return graph state dicts.
    The graph is compiled in the app lifespan, so patching must precede TestClient entry."""
    from app.graph import nodes
    from app.main import app

    stack = []

    def make(router=None, agent=None):
        calls = {"router": [], "agent": []}
        for name, fn in (("router", router), ("agent", agent)):
            if fn is None:
                continue

            def wrapper(state, _fn=fn, _n=name):
                calls[_n].append(state)
                return _fn(state)

            monkeypatch.setattr(nodes, name, wrapper)
        c = TestClient(app)
        c.__enter__()
        stack.append(c)
        return Chat(c), calls

    yield make
    for c in stack:
        c.__exit__(None, None, None)


@pytest.fixture
def live_chat(chat):
    from app.graph.llm import backend  # live = a real model: API key OR the native `claude` CLI (no key needed)

    if os.getenv("RUN_LIVE") != "1" or backend() is None:
        pytest.skip("live tier: set RUN_LIVE=1 and have ANTHROPIC_API_KEY or the `claude` CLI on PATH (costs money)")
    return chat


def check_expect(exp: dict, res: dict) -> None:
    """Deterministic assertions shared by det + live golden runs."""
    final = res["final"] or {}
    flags = set(final.get("flags", []))
    cites = final.get("citations", [])
    text = (final.get("text") or "").lower()
    if "refused" in exp:
        assert ("refused" in flags) is exp["refused"], f"flags={flags}"
    for f in exp.get("flags_include", []):
        assert f in flags, f"missing flag {f}; flags={flags}"
    if exp.get("flags_include_any"):
        assert flags & set(exp["flags_include_any"]), f"none of {exp['flags_include_any']} in {flags}"
    if "citations_min" in exp:
        assert len(cites) >= exp["citations_min"]
    if "citations_max" in exp:
        assert len(cites) <= exp["citations_max"]
    if exp.get("abstain"):
        assert not cites and ("abstained" in flags or "no_evidence" in flags or "refused" in flags), flags
    for f in exp.get("citation_fields", []):
        assert all(f in c for c in cites)
    if "min_score_floor" in exp:
        assert all(c["score"] >= exp["min_score_floor"] for c in cites)
    if exp.get("must_contain_any"):
        assert any(w.lower() in text for w in exp["must_contain_any"]), text[:300]
    for w in exp.get("must_not_contain", []):
        assert w.lower() not in text
    route_sources = set((res["route"] or {}).get("sources", []))
    if "sources" in exp:
        assert route_sources == set(exp["sources"]), route_sources
    if "sources_superset_of" in exp:
        assert set(exp["sources_superset_of"]) <= route_sources, route_sources
    if exp.get("clarify"):
        assert (res["route"] or {}).get("needs_clarification") or "clarify" in flags
    if exp.get("final_matches") == "FinalAnswer":
        from app.schemas import FinalAnswer

        FinalAnswer.model_validate(res["final"])
        assert res["names"][0] == exp["first_event"] and res["names"][-1] == exp["last_event"]
