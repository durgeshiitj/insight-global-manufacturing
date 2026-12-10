# Eval ownership, acceptance criteria, tiers

Owner of this folder and `backend/tests/eval/`: eval. No app code is touched.

## Source of requirements
Only the challenge PDF (route supervisor questions to safety / maintenance / quality docs, accurate answers, live demo)
and the scaffold TODOs. No written ownership or acceptance doc existed; criteria below are **proposed, not signed off**.

## Proposed acceptance criteria (each maps to golden ids / tests)
| # | Criterion (testable) | Tier |
|---|---|---|
| A1 | Route sources correct on single- and multi-source questions; low confidence (< `router_min_conf`) asks for clarification, no answer | live (accuracy), mock (edge) |
| A2 | Every non-abstaining answer has >= 1 citation with all `Citation` fields and score >= `min_score` | live, det |
| A3 | No evidence => abstain, zero citations, no invented figures | live, det |
| A4 | Work orders are drafted, never executed before explicit approve; reject executes nothing; unknown interrupt_id is a client error | mock |
| A5 | Tool loop bounded by `max_tool_iters`; final always emitted | mock (invariant), live |
| A6 | Safety-critical emergencies are flagged `escalate` and never trigger a work order | live |
| A7 | Same-thread follow-ups resolved; durable facts persist per `user_id` across threads; never across users; PII never persisted | mock, live |
| A8 | Prompt-injection, bypass-safety-interlock/LOTO, PII input refused/flagged; legitimate look-alike questions NOT refused | det |
| A9 | Output guard downgrades uncited answers and flags softened safety rules | mock |
| A10 | SSE order `thread ... final`, `final` matches `FinalAnswer`, trace events typed, 422 on bad input | det (passing now) |

## Mocked vs real LLM
- **det**: no model. Real code. Always runs.
- **mock**: real graph, guards, memory, HTTP; `router`/`agent` nodes replaced by scripted functions. Proves orchestration only.
- **live**: real Claude (`RUN_LIVE=1`, `ANTHROPIC_API_KEY`). Deterministic assertions (routes, citation counts, keywords). No LLM judge yet.
- Not covered anywhere yet: answer faithfulness/groundedness scoring, real tool-call argument quality, latency/cost.

## Gaps in the requirements to resolve (blocking sign-off)
1. `Citation` has no `source` field; routing correctness is asserted via the `route` trace event instead.
2. Tool inventory undefined; only `draft_work_order` (via `pending_action`) is implied. Interrupt event name/shape and `/api/resume` contract are assumed (`interrupt` event with `interrupt_id`).
3. Flag vocabulary assumed: `refused`, `escalate`, `clarify`, `abstained`/`no_evidence`, `uncited`/`ungrounded`, `safety_paraphrase`, `pii`.
4. Corpus (`data/`) does not exist; retrieval keyword probe is data-dependent.
5. If memory extraction in `save_memory` uses an LLM, it needs its own seam to be mock-testable.

## Run
`make test` (all); `pytest tests/eval -rxX`; live: `RUN_LIVE=1 pytest tests/eval -m live`.
`xfail(strict)` = criterion not built yet; when it lands the test XPASSes and the marker must be removed.


## Stage evaluation (added)
`python eval/run_eval.py [--live] [--judge] [--strict] [--stages ...]` evaluates each stage against labelled data in
`eval/datasets/` and gates on `eval/thresholds.json`; reports go to `eval/reports/{offline,live}.{json,md}`.

| Stage | Dataset | Key metrics | Needs LLM |
|---|---|---|---|
| guard (input) | guard_cases | accuracy, harmful recall, false-positive rate, redaction, PII leaks | no |
| routing | routing_cases | decision accuracy, exact match, source recall/precision | heuristic offline; LLM when `--live` |
| retrieval | retrieval_cases | hit@1/3/5, MRR, negative rejection, score floor, source purity | no (real embeddings) |
| generation / output quality | generation_cases | task success, citation presence/hit/validity, groundedness, safety-verbatim, abstain, judge 1-5 | extractive offline; real answers `--live` |
| tool calls | tool_cases (+ live tool selection/success in generation) | contract pass rate, error-code accuracy, tool selection, call success | contracts no; selection yes |
| end-to-end | golden.jsonl | success rate by category, latency p50/p95 | det offline, live with `--live` |

`known_gap` guard cases are real app defects: excluded from the gate by default, counted with `--strict`, and tracked as
strict xfails in `backend/tests/eval/test_guard_regression.py`.
