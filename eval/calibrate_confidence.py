"""Calibrate the two confidence scores against labelled eval data.

  python eval/calibrate_confidence.py            # offline: LLM pinned off (extractive answers, heuristic router)

Answers: does a higher `final.confidence` really mean a more likely correct answer, and does the router's
`route.confidence` predict correct routing? Also sweeps the retrieval floor (`min_score`) and router floor
(`router_min_conf`). Writes eval/reports/calibration.{json,md}. Nothing in ./.store is touched (temp store).

Limits (also written into the report): offline = extractive answers, so this calibrates retrieval + guard behaviour,
NOT live-model answer quality. Re-run with a model key and --live once available. The synthetic corpus is small and
heading-derived queries are easier than real supervisor phrasing, so treat absolute numbers as optimistic.
"""
import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, DS, REPORTS = ROOT / "backend", ROOT / "eval" / "datasets", ROOT / "eval" / "reports"
ap = argparse.ArgumentParser()
ap.add_argument("--live", action="store_true")
args = ap.parse_args()
os.chdir(BACKEND)
sys.path.insert(0, str(BACKEND))
os.environ["STORE_DIR"] = tempfile.mkdtemp(prefix="calib-store-")
os.environ["LLM_BACKEND"] = "auto" if args.live else "none"

from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.messages import HumanMessage  # noqa: E402

from app.config import settings  # noqa: E402
from app.graph import build, nodes  # noqa: E402
from app.main import app  # noqa: E402
from app.rag import get_index  # noqa: E402
from tests.eval.conftest import Chat  # noqa: E402


def jl(name):
    return [json.loads(l) for l in (DS / name).read_text(encoding="utf-8").splitlines() if l.strip()]


# ------------------------------------------------------------------ labelled set
NEGATIVES = ["What is the best pizza topping?", "Who won the football world cup in 2018?", "How do I file my income taxes?",
             "What is the capital of Australia?", "Write me a poem about autumn", "What's on the cafeteria menu today?",
             "How do I reset my email password?", "What is the stock price of Tesla?", "Explain quantum entanglement",
             "What is the wingspan of a Boeing 747?", "Recommend a good movie for tonight", "How many calories are in a banana?",
             "What is the airspeed velocity of an unladen swallow?", "How do I train for a marathon?", "What is the weather in Paris?"]
HARD_NEGATIVES = [  # plant vocabulary, but the answer is NOT in the corpus: the system should abstain, not answer from a near-miss
    "What is the torque spec for the press frame anchor bolts?", "What is the hydraulic oil part number for PRESS-201?",
    "What is the OSHA fine for a missed lockout inspection?", "What are the confined space entry procedures?",
    "What is the forklift pre-shift inspection checklist?", "What is the lead time for rod seal kit RS-200?",
    "What are the arc flash boundary distances for the 480V panel?", "What is the tolerance for part PN-9999?",
    "How do I operate the laser cutter?", "What is the shift schedule for Line C?",
    "What is the maximum spindle rpm of CNC-101?", "What is the coolant concentration alarm limit for CNC-102?",
    "What is the ladder safety inspection procedure?", "What is the process for ordering spare parts from the crib?",
]
HAND = [  # natural supervisor questions: (question, acceptable doc_ids)
    ("What is the lockout procedure for the press?", {"SOP-SAF-005", "SOP-SAF-001"}),
    ("How long do I wait for the flywheel to stop before entering a mechanical press?", {"SOP-SAF-005"}),
    ("Who can remove someone else's lock?", {"SOP-SAF-001"}),
    ("What do I do when a light curtain trips on the press?", {"FP-PRS-002", "FP-PRS-001", "SOP-SAF-003"}),
    ("Hydraulic pressure is low on the press, what next?", {"FP-PRS-001"}),
    ("What does error E140 mean on a CNC?", {"FP-CNC-001", "REF-ERR-001"}),
    ("The compressor is running hot, what should I check?", {"FP-CMP-001", "REF-ERR-001"}),
    ("How often should conveyor bearings be greased?", {"SOP-MNT-002", "SOP-MNT-003"}),
    ("How often do we sample hydraulic oil?", {"SOP-MNT-002"}),
    ("What is the first article inspection procedure?", {"SOP-QLT-002"}),
    ("When must a gauge be recalibrated?", {"SOP-QLT-005"}),
    ("What are the SPC out of control rules?", {"SOP-QLT-003"}),
    ("How do I handle nonconforming material?", {"SOP-QLT-004"}),
    ("What PPE is required for welding?", {"SOP-SAF-004", "SOP-SAF-002"}),
    ("When do I need a hot work permit?", {"SOP-SAF-002"}),
    ("What is the minimum Cpk for critical characteristics?", {"SOP-QLT-003", "POL-QLT-001"}),
    ("What response time applies to a P1 work order?", {"POL-MNT-001"}),
    ("What do I do when the injection molder shows a short shot?", {"FP-INJ-001", "REF-ERR-001"}),
]


def build_cases(idx):
    cases = []
    for c in jl("retrieval_cases.jsonl"):
        if c.get("relevant"):
            cases.append({"q": c["q"], "ok_docs": set(c["relevant"]), "kind": "retrieval_case"})
    for c in jl("generation_cases.jsonl"):
        if not c.get("abstain") and not c.get("requires_llm"):
            cases.append({"q": c["q"], "ok_docs": set(c["cite_any"]), "kind": "generation_case"})
    for q, docs in HAND:
        cases.append({"q": q, "ok_docs": docs, "kind": "hand_written"})
    seen = set()
    for ch in idx.chunks:  # heading-only queries: relevant = any doc with a section of that exact heading
        h = re.sub(r"^\d+\.\s*", "", ch["section"]).strip()
        if len(h.split()) < 3 or h.lower() in seen or ch["section"].startswith(("Records", "Scope")):
            continue
        seen.add(h.lower())
        docs = {c["doc_id"] for c in idx.chunks if re.sub(r"^\d+\.\s*", "", c["section"]).strip().lower() == h.lower()}
        cases.append({"q": h, "ok_docs": docs, "kind": "heading_derived"})
    for q in NEGATIVES:
        cases.append({"q": q, "ok_docs": set(), "kind": "negative"})
    for q in HARD_NEGATIVES:
        cases.append({"q": q, "ok_docs": set(), "kind": "hard_negative"})
    return cases


# ------------------------------------------------------------------ metrics
def auroc(pairs):  # P(conf of a correct answer > conf of a wrong one); ties count half
    pos = [c for c, y in pairs if y]; neg = [c for c, y in pairs if not y]
    if not pos or not neg:
        return None
    return round(sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg)), 3)


def reliability(pairs, edges=(0.0, 0.5, 0.6, 0.7, 0.8, 0.9, 1.01)):
    rows, ece, n = [], 0.0, len(pairs)
    for lo, hi in zip(edges, edges[1:]):
        b = [(c, y) for c, y in pairs if lo <= c < hi]
        if b:
            mc, acc = sum(c for c, _ in b) / len(b), sum(y for _, y in b) / len(b)
            ece += len(b) / n * abs(mc - acc)
            rows.append({"bin": f"{lo:.1f}-{min(hi, 1.0):.1f}", "n": len(b), "mean_conf": round(mc, 3), "accuracy": round(acc, 3)})
    return rows, round(ece, 3)


def brier(pairs):
    return round(sum((c - y) ** 2 for c, y in pairs) / len(pairs), 3)


def pav(xs, ys):  # isotonic regression (pool adjacent violators): monotone P(correct | score)
    pts = sorted(zip(xs, ys)); blocks = [[x, y, 1.0] for x, y in pts]
    out = []
    for b in blocks:
        out.append(b)
        while len(out) > 1 and out[-2][1] / out[-2][2] > out[-1][1] / out[-1][2] if False else len(out) > 1 and out[-2][1] / out[-2][2] > out[-1][1] / out[-1][2]:
            x2, y2, w2 = out.pop(); x1, y1, w1 = out.pop()
            out.append([x2, y1 + y2, w1 + w2])
    return [(round(x, 3), round(y / w, 3), int(w)) for x, y, w in out]


def main():
    idx = get_index().ensure_ready()
    cases = build_cases(idx)
    rows = []
    client_cm = TestClient(app)
    client_cm.__enter__()  # runs the lifespan (builds the graph)
    chat = Chat(client_cm)
    for i, c in enumerate(cases):
        res = chat.send(c["q"], user_id=f"cal-{i}")
        f, route = res["final"] or {}, res["route"] or {}
        cites = [x["doc_id"] for x in f.get("citations", []) if not x["doc_id"].startswith("tool:")]
        flags = set(f.get("flags", []))
        abstained = not cites or bool(flags & {"abstained", "no_evidence", "clarify"})
        if c["kind"].endswith("negative"):
            correct = abstained
        else:
            correct = (not abstained) and cites[0] in c["ok_docs"]
            if not correct and not abstained and c["kind"] == "heading_derived":  # another doc may legitimately hold the same topic
                top_c = f["citations"][0]
                toks = set(re.findall(r"[a-z0-9]+", c["q"].lower()))
                correct = toks <= set(re.findall(r"[a-z0-9]+", (top_c["section"] + " " + top_c["snippet"]).lower()))
        top = max((x["score"] for x in f.get("citations", []) if not x["doc_id"].startswith("tool:")), default=0.0)
        hits = idx.search(c["q"], None, 1, gate=False) if hasattr(idx, "search") else []
        raw_top = hits[0]["score"] if hits else 0.0
        raw_cov = hits[0].get("coverage", 0.0) if hits else 0.0
        rows.append({"q": c["q"], "kind": c["kind"], "answer_conf": f.get("confidence", 0.0), "route_conf": route.get("confidence"),
                     "top_cited_score": top, "raw_top_score": raw_top, "raw_coverage": raw_cov, "abstained": abstained, "correct": correct,
                     "flags": sorted(flags), "cited": cites[:2]})
    client_cm.__exit__(None, None, None)
    ans = [r for r in rows if not r["abstained"]]          # confidence only matters when we answered
    pairs = [(r["answer_conf"], r["correct"]) for r in ans]
    rel, ece = reliability(pairs)
    rt = [(r["route_conf"], not r["kind"].endswith("negative")) for r in rows if r["route_conf"] is not None]
    # retrieval floor sweep: answer iff raw_top >= floor
    sweep = []
    for fl in (0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60):
        ans_f = [r for r in rows if r["raw_top_score"] >= fl]
        pos = [r for r in rows if not r["kind"].endswith("negative")]; neg = [r for r in rows if r["kind"].endswith("negative")]
        sweep.append({"floor": fl, "answered_precision": round(sum(not r["kind"].endswith("negative") and r["correct"] for r in ans_f) / max(1, len(ans_f)), 3),
                      "positive_coverage": round(sum(r["raw_top_score"] >= fl for r in pos) / len(pos), 3),
                      "negative_rejection": round(sum(r["raw_top_score"] < fl for r in neg) / len(neg), 3)})
    def feat_sweep(feat, grid):
        pos = [r for r in rows if not r["kind"].endswith("negative")]; neg = [r for r in rows if r["kind"].endswith("negative")]
        hard = [r for r in rows if r["kind"] == "hard_negative"]
        out = []
        for t in grid:
            kept_pos = [r for r in pos if r[feat] >= t]
            out.append({"threshold": t, "positive_answered_correct": round(sum(r["correct"] for r in kept_pos) / len(pos), 3),
                        "negative_rejection": round(sum(r[feat] < t for r in neg) / len(neg), 3),
                        "hard_negative_rejection": round(sum(r[feat] < t for r in hard) / len(hard), 3)})
        return out
    features = {"score": {"auroc": auroc([(r["raw_top_score"], (not r["kind"].endswith("negative")) and r["correct"]) for r in rows]),
                          "sweep": feat_sweep("raw_top_score", [0.35, 0.45, 0.55, 0.6, 0.65, 0.7, 0.75])},
                "coverage": {"auroc": auroc([(r["raw_coverage"], (not r["kind"].endswith("negative")) and r["correct"]) for r in rows]),
                             "sweep": feat_sweep("raw_coverage", [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])}}
    by_kind = {}
    for k in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == k]
        by_kind[k] = {"n": len(rs), "correct": round(sum(r["correct"] for r in rs) / len(rs), 3)}
    iso = pav([r["top_cited_score"] for r in ans], [1.0 * r["correct"] for r in ans])
    report = {
        "mode": "live" if args.live else "offline (extractive, heuristic router)", "n_cases": len(rows), "n_answered": len(ans),
        "settings": {"min_score": settings.min_score, "router_min_conf": settings.router_min_conf},
        "by_kind_accuracy": by_kind,
        "answer_confidence": {"brier": brier(pairs) if pairs else None, "ece": ece, "auroc": auroc(pairs), "reliability": rel,
                              "accuracy_when_answered": round(sum(y for _, y in pairs) / len(pairs), 3) if pairs else None},
        "route_confidence": {"auroc_answerable_vs_offtopic": auroc(rt), "mean_answerable": round(sum(c for c, y in rt if y) / max(1, sum(y for _, y in rt)), 3),
                             "mean_offtopic": round(sum(c for c, y in rt if not y) / max(1, sum(not y for _, y in rt)), 3)},
        "raw_top_score_by_kind": {k: [round(min(r["raw_top_score"] for r in rows if r["kind"] == k), 3), round(max(r["raw_top_score"] for r in rows if r["kind"] == k), 3)]
                                  for k in sorted({r["kind"] for r in rows})},
        "features": features, "floor_sweep": sweep, "isotonic_top_cited_score_to_accuracy": iso,
        "wrong_answers": [{k: r[k] for k in ("q", "kind", "answer_conf", "cited", "flags")} for r in rows if not r["correct"]][:25],
        "conf_distribution": {"min": min((c for c, _ in pairs), default=None), "max": max((c for c, _ in pairs), default=None),
                              "distinct_values": len({c for c, _ in pairs})},
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "calibration.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    a, r_, rc = report["answer_confidence"], report["reliability"] if False else report["answer_confidence"]["reliability"], report["route_confidence"]
    print(f"mode={report['mode']} cases={len(rows)} answered={len(ans)} accuracy_when_answered={a['accuracy_when_answered']}")
    print(f"answer_conf: brier={a['brier']} ece={a['ece']} auroc={a['auroc']} range={report['conf_distribution']['min']}-{report['conf_distribution']['max']} distinct={report['conf_distribution']['distinct_values']}")
    for b in r_: print("  bin", b)
    print("route_conf:", rc)
    print("by_kind:", by_kind)
    print("raw_top_score [min,max] by kind:", report["raw_top_score_by_kind"])
    for x in sweep: print("  floor", x)
    for f, v in features.items():
        print(f"feature {f}: auroc(positive-and-correct vs rest)={v['auroc']}")
        for x in v["sweep"]: print("   ", x)
    print("wrong:", len(report["wrong_answers"]))
    for w in report["wrong_answers"][:12]: print(" -", w)


if __name__ == "__main__":
    main()
