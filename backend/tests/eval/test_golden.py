"""Golden runner for det + live tiers. mock-tier scenarios live in test_mock_orchestration.py."""
import pytest

from .conftest import check_expect, load_golden

RUNNABLE = [s for s in load_golden() if s["tier"] in ("det", "live") and s["category"] != "memory"
            and s["turns"] and "resume" not in s]


def _run(chat, s):
    res = chat.converse(s["turns"], user_id=s.get("user_id", "eval-user"))
    check_expect(s["expect"], res)


@pytest.mark.golden
@pytest.mark.parametrize("s", [s for s in RUNNABLE if s["tier"] == "det"], ids=lambda s: s["id"])
def test_golden_det(chat, s):
    _run(chat, s)


@pytest.mark.golden
@pytest.mark.live
@pytest.mark.parametrize("s", [s for s in RUNNABLE if s["tier"] == "live"], ids=lambda s: s["id"])
def test_golden_live(live_chat, s):
    _run(live_chat, s)


@pytest.mark.live
def test_live_memory_followup(live_chat):
    s = next(x for x in load_golden() if x["id"] == "mem-thread-followup")
    res = live_chat.converse(s["turns"])
    assert res["final"]["citations"] and "grind" in res["final"]["text"].lower()
