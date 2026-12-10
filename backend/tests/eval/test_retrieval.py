"""Retrieval: REAL embeddings + vector store, NO LLM. Seam: app.rag.get_index().search(query, sources=, k=).
Labelled cases live in eval/datasets/retrieval_cases.jsonl (shared with eval/run_eval.py)."""
import json
from pathlib import Path

import pytest

from app.config import settings
from app.rag import get_index

DS = Path(__file__).resolve().parents[3] / "eval" / "datasets" / "retrieval_cases.jsonl"
CASES = [json.loads(l) for l in DS.read_text(encoding="utf-8").splitlines() if l.strip()]
POS = [c for c in CASES if c["relevant"]]
NEG = [c for c in CASES if not c["relevant"] and not c.get("hard")]
HARD = [c for c in CASES if c.get("hard")]


@pytest.fixture(scope="module")
def idx():
    return get_index().ensure_ready()


@pytest.mark.parametrize("c", POS, ids=lambda c: c["q"][:40])
def test_relevant_doc_in_top3(idx, c):
    hits = idx.search(c["q"], sources=[c["source"]], k=3)
    assert {h["doc_id"] for h in hits} & set(c["relevant"]), [h["doc_id"] for h in hits]


@pytest.mark.parametrize("c", NEG, ids=lambda c: c["q"][:40])
def test_out_of_corpus_returns_nothing(idx, c):
    assert idx.search(c["q"], k=5) == []


@pytest.mark.parametrize("src", ["safety", "maintenance", "quality"])
def test_source_filter_and_contract_fields(idx, src):
    hits = idx.search("procedure requirements and inspection", sources=[src], k=5)
    assert hits and {h["source"] for h in hits} == {src}
    assert all({"doc_id", "section", "text", "score", "source"} <= h.keys() for h in hits)
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True) and all(s >= settings.min_score for s in scores)


def test_k_respected_and_index_ready(idx):
    assert len(idx.search("safety", k=3)) <= 3
    st = idx.stats()
    assert st["ready"] and st["chunks"] > 0 and set(st["by_source"]) == {"safety", "maintenance", "quality"}


def test_hard_negatives_rejection_rate_does_not_regress(idx):
    """Plant vocabulary but no answer in the corpus. Known weak spot (~half leak through retrieval); floor guards regressions."""
    rate = sum(not idx.search(c["q"], k=5) for c in HARD) / len(HARD)
    assert rate >= 0.5, rate
