"""Frontend <-> backend contract (static): every endpoint the React client calls exists in the FastAPI app,
and every SSE event the UI handles is one the backend can emit. Plus the UI's own typecheck/tests if node is available."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.main import app

FE = Path(__file__).resolve().parents[3] / "frontend"
SRC = "\n".join(p.read_text(encoding="utf-8") for p in (FE / "src").rglob("*.ts*") if "__tests__" not in str(p) and "mock" not in p.name)
# events the backend emits: nodes' trace types + thread/interrupt/final/error
BACKEND_EVENTS = {"thread", "route", "retrieve", "agent", "tool_call", "tool_result", "guard", "memory", "abstain",
                  "escalate", "approval", "interrupt", "final", "error"}


def _routes():
    return {(m, r.path) for r in app.routes for m in getattr(r, "methods", []) if r.path.startswith("/api")}


# Endpoints the UI already degrades gracefully on (ApiError.unavailable -> "not shipped yet"). Tracked as a gap below.
UI_DEGRADES = {"/api/documents"}


def _missing():
    paths = {p for _, p in _routes()}
    called = {re.sub(r"\$\{[^}]+\}", "{x}", m) for m in re.findall(r"""fetch\(\s*[`"'](/api[^`"']*)""", SRC)}
    assert called, "no fetch calls found; regex out of date"
    return {c for c in called if not any(re.fullmatch(re.sub(r"\{[^}/]+\}", "[^/]+", p), c.split("?")[0]) for p in paths)}


def test_every_fetched_endpoint_exists_in_backend():
    assert not (_missing() - UI_DEGRADES), f"frontend calls endpoints the backend does not serve: {_missing() - UI_DEGRADES}"


@pytest.mark.xfail(strict=True, reason="GET/POST /api/documents (bring-your-own evidence) not built; UI shows 'not shipped yet'")
def test_documents_endpoint_gap_is_closed():
    assert not (_missing() & UI_DEGRADES)


def test_frontend_handled_events_are_emittable():
    handled = set(re.findall(r"""(?:case|===)\s*["'](\w+)["']""", SRC)) & {
        "thread", "route", "retrieve", "agent", "tool_call", "tool_result", "guard", "memory", "abstain", "escalate",
        "approval", "interrupt", "final", "error", "intent", "plan"}
    assert not (handled - BACKEND_EVENTS), f"UI handles events the backend never emits: {handled - BACKEND_EVENTS}"


@pytest.mark.skipif(not (FE / "node_modules").exists() or not shutil.which("npm"), reason="frontend deps not installed")
def test_frontend_typecheck_and_unit_tests():
    for cmd in (["npm", "run", "typecheck"], ["npm", "test"]):
        r = subprocess.run(cmd, cwd=FE, capture_output=True, text=True, shell=True, timeout=300)
        assert r.returncode == 0, (cmd, (r.stdout + r.stderr)[-1500:])
