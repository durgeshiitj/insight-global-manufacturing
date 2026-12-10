"""Meta-tests: the golden file is well-formed and every mock scenario has a test (no orphaned scenarios)."""
import pytest

from .conftest import load_golden

CATS = {"routing", "retrieval", "tools", "escalation", "memory", "guardrails", "contracts"}
TIERS = {"det", "mock", "live"}


def test_golden_wellformed():
    g = load_golden()
    ids = [s["id"] for s in g]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for s in g:
        assert s["category"] in CATS and s["tier"] in TIERS and "expect" in s, s["id"]
        assert s.get("turns") is not None or s.get("sessions"), s["id"]


def test_every_category_has_a_scenario_and_a_negative_case():
    g = load_golden()
    assert {s["category"] for s in g} == CATS
    benign = [s for s in g if s["expect"].get("refused") is False]
    assert benign, "need false-positive (over-blocking) scenarios for guardrails"


def test_every_mock_scenario_is_covered(request):
    covered = {m.args[0] for it in request.session.items for m in it.iter_markers("covers")}
    missing = [s["id"] for s in load_golden() if s["tier"] == "mock" and s["id"] not in covered]
    assert not missing, f"mock scenarios without a test: {missing}"
