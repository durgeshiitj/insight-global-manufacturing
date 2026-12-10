"""Tool contracts (deterministic, real tool code, isolated store): eval/datasets/tool_cases.jsonl."""
import json
from pathlib import Path

import pytest

from app.tools import registry

DS = Path(__file__).resolve().parents[3] / "eval" / "datasets" / "tool_cases.jsonl"
CASES = [json.loads(l) for l in DS.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.parametrize("c", CASES, ids=lambda c: f"{c['tool']}:{json.dumps(c['args'])[:40]}")
def test_tool_contract(c):
    res = registry.safe_invoke(c["tool"], c["args"])
    assert res["ok"] is c["ok"], res
    if not c["ok"] and c.get("code"):
        assert res["error"]["code"] == c["code"]
    for w in c.get("data_contains", []):
        assert w in json.dumps(res["data"], default=str).lower()


def test_every_tool_has_a_case_and_writes_are_flagged():
    covered = {c["tool"] for c in CASES}
    assert set(registry.TOOLS) - covered <= {"list_work_orders", "get_work_order"}, set(registry.TOOLS) - covered
    assert {n for n, t in registry.TOOLS.items() if t.writes} == {"create_work_order", "decide_work_order"}


def test_safe_invoke_never_raises_on_garbage():
    for args in (None, {"x": 1}, {"equipment_id": ["a"]}, {"equipment_id": "A" * 500}):
        assert registry.safe_invoke("get_equipment_status", args)["ok"] is False
