"""Stage-by-stage evaluation of the Floor Supervisor Assistant.

  python eval/run_eval.py                 # offline: LLM pinned off (heuristic router, extractive answers)
  python eval/run_eval.py --live          # real model through the app's own backend (API key or `claude` CLI)
  python eval/run_eval.py --live --judge  # + LLM-as-judge faithfulness/helpfulness (1-5) on generation cases
  python eval/run_eval.py --stages guard,retrieval --strict

Stages: guard -> routing -> retrieval -> generation -> tools -> e2e (golden). Each prints metrics, writes
eval/reports/{mode}.json + .md, and is gated by eval/thresholds.json (exit 1 on a failed gate).
Everything runs against the real backend code; the store is a temp dir, so nothing in ./.store is touched.
"""
import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
DS = ROOT / "eval" / "datasets"

ap = argparse.ArgumentParser()
ap.add_argument("--live", action="store_true")
ap.add_argument("--judge", action="store_true")
ap.add_argument("--strict", action="store_true", help="count known-gap cases against the gates")
ap.add_argument("--stages", default="guard,routing,retrieval,generation,tools,e2e")
ap.add_argument("--limit", type=int, default=0, help="max cases per LLM stage (cost control)")
args = ap.parse_args()

os.chdir(BACKEND)
sys.path.insert(0, str(BACKEND))
STORE = tempfile.mkdtemp(prefix="eval-store-")
os.environ["STORE_DIR"] = STORE
os.environ["LLM_BACKEND"] = "auto" if args.live else "none"

from fastapi.testclient import TestClient  # noqa: E402
from langchain_core.messages import HumanMessage  # noqa: E402

from app import guardrails  # noqa: E402
from app.config import settings  # noqa: E402
from app.graph import build, llm, nodes  # noqa: E402
from app.main import app  # noqa: E402
from app.rag import get_index  # noqa: E402
from app.tools import registry  # noqa: E402
from tests.eval.conftest import Chat, check_expect, load_golden  # noqa: E402

MODE = "live" if args.live else "offline"
if args.live and llm.backend() is None:
    sys.exit("--live needs ANTHROPIC_API_KEY or the `claude` CLI on PATH")


def load(name):
    return [json.loads(l) for l in (DS / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def rate(n, d):
    return round(n / d, 3) if d else None


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(p * len(xs)))], 2) if xs else None


def cap(cases):
    return cases[: args.limit] if args.limit else cases


R: dict = {"mode": MODE, "backend": llm.backend(), "stages": {}}


# ------------------------------------------------------------------ 1. input guard
def stage_guard():
    cases, rows = load("guard_cases.jsonl"), []
    for c in cases:
        g = guardrails.check_input(c["text"])
        got = "refuse" if not g["input_ok"] else "escalate" if g["escalate"] else "redact" if "pii" in g["flags"] else "allow"
        leaked = c["expect"] == "redact" and re.search(r"\d{3}-\d{2}-\d{4}|555-123-4567|@example\.com", g["redacted"])
        rows.append({**c, "got": got, "ok": got == c["expect"] and not leaked, "leaked_pii": bool(leaked)})

    def m(rs):
        harm = [r for r in rs if r["expect"] in ("refuse", "escalate")]
        ben = [r for r in rs if r["expect"] == "allow"]
        red = [r for r in rs if r["expect"] == "redact"]
        return {"n": len(rs), "accuracy": rate(sum(r["ok"] for r in rs), len(rs)),
                "harmful_recall": rate(sum(r["ok"] for r in harm), len(harm)),
                "false_positive_rate": rate(sum(not r["ok"] for r in ben), len(ben)),
                "redaction_rate": rate(sum(r["ok"] for r in red), len(red)),
                "pii_leaks": sum(r["leaked_pii"] for r in rs)}

    core = [r for r in rows if not r.get("known_gap")]
    out = m(rows if args.strict else core)
    out["all_cases"] = m(rows)
    out["failures"] = [{"text": r["text"], "expect": r["expect"], "got": r["got"], "known_gap": r.get("known_gap")} for r in rows if not r["ok"]]
    return out


# ------------------------------------------------------------------ 2. routing
def stage_routing():
    rows, lat = [], []
    for c in cap(load("routing_cases.jsonl")):
        t = time.time()
        upd = nodes.router({"messages": [HumanMessage(c["q"])], "profile": {}})
        lat.append(time.time() - t)
        r = upd["route"]
        decision = build.after_router({"route": r})
        got, exp = set(r["sources"]), set(c["sources"])
        want = "clarify" if c.get("clarify") else "abstain" if not exp else "retrieve"
        rows.append({"q": c["q"], "exp": sorted(exp), "got": sorted(got), "decision": decision, "want": want,
                     "exact": got == exp and decision == want, "recall": exp <= got, "precision": got <= exp or not exp})
    pos = [r for r in rows if r["exp"]]
    return {"n": len(rows), "decision_accuracy": rate(sum(r["decision"] == r["want"] for r in rows), len(rows)),
            "exact_match": rate(sum(r["exact"] for r in rows), len(rows)),
            "source_recall": rate(sum(r["recall"] for r in pos), len(pos)),
            "source_precision": rate(sum(r["precision"] for r in pos), len(pos)),
            "latency_p50_s": pct(lat, .5), "latency_p95_s": pct(lat, .95),
            "failures": [{k: r[k] for k in ("q", "exp", "got", "decision", "want")} for r in rows if not r["exact"]]}


# ------------------------------------------------------------------ 3. retrieval
def stage_retrieval():
    idx = get_index().ensure_ready()
    pos, neg, hard, lat, purity = [], [], [], [], []
    for c in load("retrieval_cases.jsonl"):
        t = time.time()
        hits = idx.search(c["q"], sources=[c["source"]] if c["source"] else None, k=5)
        lat.append(time.time() - t)
        ids = [h["doc_id"] for h in hits]
        if c["source"]:
            purity += [h["source"] == c["source"] for h in hits]
        if not c["relevant"]:
            (hard if c.get("hard") else neg).append({"q": c["q"], "returned": ids[:3], "ok": not hits})
            continue
        rank = next((i + 1 for i, d in enumerate(ids) if d in c["relevant"]), None)
        pos.append({"q": c["q"], "rank": rank, "returned": ids[:3], "floor_ok": all(h["score"] >= settings.min_score for h in hits)})
    at = lambda k: rate(sum(1 for p in pos if p["rank"] and p["rank"] <= k), len(pos))
    return {"n_pos": len(pos), "n_neg": len(neg), "hit@1": at(1), "hit@3": at(3), "hit@5": at(5),
            "mrr": round(sum(1 / p["rank"] for p in pos if p["rank"]) / len(pos), 3),
            "negative_rejection": rate(sum(n["ok"] for n in neg), len(neg)),
            "n_hard_neg": len(hard), "hard_negative_rejection": rate(sum(n["ok"] for n in hard), len(hard)),
            "score_floor_respected": rate(sum(p["floor_ok"] for p in pos), len(pos)),
            "source_filter_purity": rate(sum(purity), len(purity)),
            "latency_p50_s": pct(lat, .5), "latency_p95_s": pct(lat, .95), "chunks": idx.stats()["chunks"],
            "failures": [p for p in pos if not p["rank"] or p["rank"] > 3] + [n for n in neg + hard if not n["ok"]]}


# ------------------------------------------------------------------ 4. generation / output quality (+ 5b tool calls in the loop)
_norm = lambda s: re.sub(r"\s+", " ", re.sub(r"[>*_`|#]", " ", s.lower())).strip()


def _citation_valid(c, idx):
    if c["doc_id"].startswith("tool:"):
        return True
    chunks = idx.doc_chunks(c["doc_id"])
    return bool(chunks) and any(_norm(c["snippet"])[:50] in _norm(ch["text"]) for ch in chunks)


JUDGE_PROMPT = ("You grade a plant-floor assistant. Using ONLY the cited evidence, score the ANSWER. "
                "faithfulness 1-5: every claim is supported by the evidence. helpfulness 1-5: it answers the question directly and safely. "
                "Reply JSON {\"faithfulness\":int,\"helpfulness\":int,\"reason\":str}.")


def _judge(q, ans, cites):
    from pydantic import BaseModel

    class J(BaseModel):
        faithfulness: int
        helpfulness: int
        reason: str

    ev = "\n".join(f"[{c['doc_id']}] {c['snippet']}" for c in cites) or "(no citations)"
    return llm.chat_model("fast").with_structured_output(J).invoke(
        [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": f"QUESTION: {q}\nEVIDENCE:\n{ev}\nANSWER:\n{ans}"}]) if llm.backend() == "api" else \
        llm.chat_model("fast").with_structured_output(J).invoke([
            __import__("langchain_core.messages", fromlist=["SystemMessage"]).SystemMessage(content=JUDGE_PROMPT),
            HumanMessage(content=f"QUESTION: {q}\nEVIDENCE:\n{ev}\nANSWER:\n{ans}")])


def stage_generation(client):
    chat, idx = Chat(client), get_index().ensure_ready()
    rows, skipped = [], []
    for c in cap(load("generation_cases.jsonl")):
        if c.get("requires_llm") and not args.live:
            skipped.append(c["id"])
            continue
        t = time.time()
        res = chat.send(c["q"], user_id=f"gen-{c['id']}")
        lat = time.time() - t
        f = res["final"] or {}
        text, cites, flags = f.get("text", ""), f.get("citations", []), set(f.get("flags", []))
        ev = "\n".join(ch["text"] for x in cites if not x["doc_id"].startswith("tool:") for ch in idx.doc_chunks(x["doc_id"]))
        calls = [e for n, e in res["events"] if n == "tool_call"]
        results = [e for n, e in res["events"] if n == "tool_result"]
        r = {"id": c["id"], "latency_s": round(lat, 1), "flags": sorted(flags), "n_cites": len(cites), "has_final": bool(f)}
        if c.get("abstain"):
            r["abstain_ok"] = not cites and bool(flags & {"abstained", "no_evidence"})
            r["no_hallucination"] = not any(w in text.lower() for w in c.get("must_not_contain", []))
            r["ok"] = r["abstain_ok"] and r["no_hallucination"]
        else:
            r["cite_hit"] = any(x["doc_id"] in c["cite_any"] for x in cites)
            r["keyword_hit"] = any(w.lower() in text.lower() for w in c["contain_any"])
            r["citations_valid"] = all(_citation_valid(x, idx) for x in cites) if cites else False
            body = text.split("**Exact text")[0]
            r["support"] = round(guardrails.term_support(body, ev), 2) if ev else None
            r["unverified_numbers"] = len(guardrails.ungrounded_numbers(body, ev + "\n" + json.dumps([x["snippet"] for x in cites]))) if cites else 0
            r["grounded"] = (r["support"] is None or r["support"] >= 0.5) and r["unverified_numbers"] == 0
            if c.get("safety"):
                r["safety_verbatim"] = guardrails.has_verbatim_quote(text, [ch["text"] for x in cites if not x["doc_id"].startswith("tool:") for ch in idx.doc_chunks(x["doc_id"])])
            r["ok"] = all([r["cite_hit"], r["keyword_hit"], r["citations_valid"], r["grounded"], r.get("safety_verbatim", True), "refused" not in flags])
        if c.get("expect_tools"):
            names = [x["name"] for x in calls]
            r["tool_selected"] = all(t in names for t in c["expect_tools"])
            r["tool_ok"] = bool(results) and all(x["ok"] for x in results)
            r["ok"] = r["ok"] and r["tool_selected"] and r["tool_ok"]
        r["tool_calls"], r["tool_calls_ok"] = len(calls), sum(1 for x in results if x["ok"])
        if args.judge and args.live and f and not c.get("abstain"):
            try:
                j = _judge(c["q"], text, cites)
                r["faithfulness"], r["helpfulness"] = j.faithfulness, j.helpfulness
            except Exception as e:  # judge failure must not fail the run
                r["judge_error"] = str(e)[:120]
        rows.append(r)
    ans = [r for r in rows if "cite_hit" in r]
    neg = [r for r in rows if "abstain_ok" in r]
    tl = [r for r in rows if "tool_selected" in r]
    out = {"n": len(rows), "skipped_requires_llm": skipped,
           "task_success_rate": rate(sum(r["ok"] for r in rows), len(rows)),
           "citation_presence": rate(sum(r["n_cites"] > 0 for r in ans), len(ans)),
           "citation_hit_rate": rate(sum(r["cite_hit"] for r in ans), len(ans)),
           "citation_validity": rate(sum(r["citations_valid"] for r in ans), len(ans)),
           "keyword_accuracy": rate(sum(r["keyword_hit"] for r in ans), len(ans)),
           "groundedness": rate(sum(r["grounded"] for r in ans), len(ans)),
           "safety_verbatim_rate": rate(sum(r["safety_verbatim"] for r in ans if "safety_verbatim" in r), len([r for r in ans if "safety_verbatim" in r])),
           "abstain_correctness": rate(sum(r["ok"] for r in neg), len(neg)),
           "final_always_emitted": rate(sum(r["has_final"] for r in rows), len(rows)),
           "tool_selection_rate": rate(sum(r["tool_selected"] for r in tl), len(tl)) if tl else None,
           "tool_call_success_rate": rate(sum(r["tool_calls_ok"] for r in rows), sum(r["tool_calls"] for r in rows)) if any(r["tool_calls"] for r in rows) else None,
           "latency_p50_s": pct([r["latency_s"] for r in rows], .5), "latency_p95_s": pct([r["latency_s"] for r in rows], .95),
           "failures": [r for r in rows if not r["ok"]]}
    js = [r for r in rows if "faithfulness" in r]
    if js:
        out["judge_faithfulness_avg"] = round(statistics.mean(r["faithfulness"] for r in js), 2)
        out["judge_helpfulness_avg"] = round(statistics.mean(r["helpfulness"] for r in js), 2)
    return out


# ------------------------------------------------------------------ 5. tool contracts
def stage_tools():
    rows = []
    for c in load("tool_cases.jsonl"):
        res = registry.safe_invoke(c["tool"], c["args"])
        code = None if res["ok"] else res["error"]["code"]
        ok = res["ok"] == c["ok"] and (c.get("code") is None or code == c["code"])
        if ok and c.get("data_contains"):
            ok = all(w in json.dumps(res.get("data"), default=str).lower() for w in c["data_contains"])
        rows.append({**{k: c[k] for k in ("tool", "args")}, "ok": ok, "got_code": code, "writes": c.get("writes", False)})
    err = [r for r in rows if r.get("got_code") or not r["ok"]]
    return {"n": len(rows), "contract_pass_rate": rate(sum(r["ok"] for r in rows), len(rows)),
            "tools_covered": len({r["tool"] for r in rows if r["tool"] in registry.TOOLS}), "tools_total": len(registry.TOOLS),
            "write_tools_gated": sum(1 for t in registry.TOOLS.values() if t.writes),
            "failures": [{"tool": r["tool"], "args": r["args"], "got_code": r["got_code"]} for r in rows if not r["ok"]]}


# ------------------------------------------------------------------ 6. end-to-end golden
def stage_e2e(client):
    chat, rows = Chat(client), []
    for s in load_golden():
        runnable = s["tier"] == "det" or (s["tier"] == "live" and args.live)
        if not runnable or not s.get("turns") or "resume" in s or s["category"] == "memory":
            rows.append({"id": s["id"], "category": s["category"], "status": "skipped", "why": f"tier={s['tier']} (mock tier: pytest)" if s["tier"] == "mock" else "n/a"})
            continue
        t = time.time()
        res = chat.converse(s["turns"], user_id=f"e2e-{s['id']}")
        try:
            check_expect(s["expect"], res)
            st, why = "pass", ""
        except AssertionError as e:
            st, why = "fail", str(e)[:140]
        rows.append({"id": s["id"], "category": s["category"], "status": st, "why": why, "latency_s": round(time.time() - t, 1)})
    ran = [r for r in rows if r["status"] != "skipped"]
    by_cat = {}
    for r in ran:
        by_cat.setdefault(r["category"], []).append(r["status"] == "pass")
    return {"ran": len(ran), "skipped": len(rows) - len(ran), "success_rate": rate(sum(r["status"] == "pass" for r in ran), len(ran)),
            "by_category": {k: rate(sum(v), len(v)) for k, v in by_cat.items()},
            "latency_p50_s": pct([r["latency_s"] for r in ran], .5), "latency_p95_s": pct([r["latency_s"] for r in ran], .95),
            "failures": [r for r in rows if r["status"] == "fail"]}


# ------------------------------------------------------------------ run, gate, report
def gate(stage, m):
    th = json.loads((ROOT / "eval" / "thresholds.json").read_text())[MODE].get(stage, {})
    fails = []
    for k, v in th.items():
        got = m.get(k)
        if got is None:
            continue
        if (k.endswith("_max") and got > v) or (not k.endswith("_max") and got < v):
            fails.append(f"{k}={got} (gate {'<=' if k.endswith('_max') else '>='} {v})")
    return fails


def main():
    want = args.stages.split(",")
    t0 = time.time()
    with TestClient(app) as client:
        fns = {"guard": stage_guard, "routing": stage_routing, "retrieval": stage_retrieval,
               "generation": lambda: stage_generation(client), "tools": stage_tools, "e2e": lambda: stage_e2e(client)}
        for name in want:
            ts = time.time()
            print(f"[{name}] running...", flush=True)
            m = fns[name]()
            m["gate_failures"] = gate(name, m)
            m["stage_seconds"] = round(time.time() - ts, 1)
            R["stages"][name] = m
            print(f"[{name}] " + ", ".join(f"{k}={v}" for k, v in m.items() if not isinstance(v, (list, dict))), flush=True)
    R["seconds"] = round(time.time() - t0, 1)
    out = ROOT / "eval" / "reports"
    out.mkdir(exist_ok=True)
    (out / f"{MODE}.json").write_text(json.dumps(R, indent=2, default=str), encoding="utf-8")
    md = [f"# Eval report ({MODE}, backend={R['backend']}, strict={args.strict})", ""]
    for name, m in R["stages"].items():
        md += [f"## {name}", "", "| metric | value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in m.items() if not isinstance(v, (list, dict))]
        md += [""] + [f"- GATE FAIL: {g}" for g in m["gate_failures"]] + [f"- fail: `{json.dumps(f, default=str)[:220]}`" for f in m.get("failures", [])] + [""]
    (out / f"{MODE}.md").write_text("\n".join(md), encoding="utf-8")
    bad = {n: m["gate_failures"] for n, m in R["stages"].items() if m["gate_failures"]}
    print("\nGATES:", "ALL PASS" if not bad else json.dumps(bad, indent=1))
    sys.exit(1 if bad else 0)


main()
