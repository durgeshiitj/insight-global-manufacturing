# Floor Supervisor Assistant: Stakeholder Report

*Prototype for the AI Solution Prototype Challenge (Manufacturing scenario) · Report date 2026-12-10*

> All plant documents and data in this prototype are **synthetic** (see `backend/data/README.md`). Metrics describe behaviour on a small, self-authored test set and are **not** production accuracy claims.

---

## 1. Executive summary

**The problem.** Floor supervisors need correct answers from three document families (safety procedures, maintenance manuals, quality standards) while a machine is down or a part is out of tolerance. Searching three binders or systems is slow, and a wrong or invented answer in safety work can injure someone.

**The solution.** A chat assistant that:
1. **Routes** each question to the right source(s): safety, maintenance, quality, or several.
2. **Retrieves** the relevant document sections.
3. **Answers with citations** (document ID and section) and quotes safety-critical steps verbatim.
4. **Abstains** instead of guessing when the documents don't contain the answer.
5. **Drafts work orders** but never creates one without explicit human approval.

**Where it stands.**

| Area | Status |
|---|---|
| Routing, retrieval, citations, guardrails, approval flow | Built and tested offline (no LLM): all offline quality gates met |
| Behaviour with the real Claude model | Measured once (live run at 21:18 on 2026-12-10). **4 live gates failed** (groundedness, task success, tool-call success, end-to-end success; section 6) |
| Hard-negative handling (plant-sounding questions the corpus can't answer) | Partial: 6 of 14 still receive an answer |
| Real plant data, real users, latency/cost at scale | Not yet tested |

---

## 2. How it works

```mermaid
flowchart TD
    Q[Supervisor question] --> IG[Input guard<br/>injection · safety-bypass · PII · emergency]
    IG -->|injection / bypass| R[Refuse]
    IG -->|emergency| E[Escalate: fixed emergency steps, no LLM]
    IG --> M[Load user memory]
    M --> RT[Router<br/>safety / maintenance / quality / several]
    RT -->|vague or low confidence| C[Ask clarifying question]
    RT -->|out of scope| A[Abstain]
    RT --> RET[Hybrid retrieval]
    RET --> AG[Specialist agent + tools<br/>bounded loop]
    AG <--> T[Tools: equipment, error codes, PM due,<br/>quality checks, Cpk, work orders]
    AG --> OG[Output guard<br/>citations · grounding · safety quote]
    AG -->|work order drafted| AP[Human approval]
    AP --> OG
    OG --> SM[Save memory] --> F[Final answer with citations + flags]
```

Key design choices:
- **Deterministic guardrails.** Input and output checks are plain code (regex and string checks), not LLM calls, so a prompt cannot talk them out of a decision.
- **Least-privilege tools.** The model can only *draft* a work order. The write happens in a separate node after a human decision.
- **Bounded agent.** At most 4 tool rounds and 150 seconds per question; an answer is always emitted.
- **Graceful degradation.** If the LLM is unavailable the assistant shows the relevant controlled text (extractive mode). If the embedder can't load, retrieval falls back to lexical-only.

---

## 3. Tech stack

| Layer | Technology | Why |
|---|---|---|
| Frontend | React 18, TypeScript, Vite; Vitest tests | Chat UI with sources panel, routing/answer confidence, insights charts, approval cards |
| API | FastAPI + Uvicorn, Server-Sent Events (SSE) | Streams trace events (route, retrieve, tool calls, guard) then the final answer, so the UI can show *why* |
| Orchestration | LangGraph (with SQLite checkpointer) | Explicit graph, durable threads, pause/resume for human approval |
| LLM | Anthropic Claude: Sonnet 5.5 for answering (`claude-sonnet-5-5`), Haiku 5.5 for routing (`claude-haiku-5-5`); temperature 0 | Strong tool use; the cheaper model handles routing |
| LLM access | Two interchangeable backends: Anthropic API (key) or the local `claude` CLI | Lets the prototype run with a login instead of a key |
| Embeddings | `BAAI/bge-small-en-v1.5` via `fastembed` (local, no API) | Small, free, runs offline |
| Vector store | ChromaDB (persistent, cosine), one collection per source | Per-source search keeps routing meaningful; rebuilt automatically when the corpus changes (content hash) |
| Memory | SQLite: thread history (checkpointer) + per-user long-term facts | Follow-up questions and remembered context (line, shift), per user only |
| Validation | Pydantic v2 schemas, pytest, custom eval runner | Typed contracts on every request, tool and answer |

---

## 4. Knowledge base and chunking

**Corpus.** 28 markdown documents across `safety/` (policy, LOTO, hot work, guarding/E-stop, PPE, OSHA matrix), `maintenance/` (equipment fault guides, PM and lubrication SOPs, error-code reference, policy) and `quality/` (incoming inspection, first article, SPC, nonconforming material, gauge calibration, ISO 9001 matrix). Each has front matter (`doc_id`, `title`, `source`, `doc_type`, `version`, `status`). Five structured JSON files (equipment register, error codes, maintenance history, inspection specs, compliance) back the business tools.

Deliberate test fixtures: a superseded SOP that conflicts with the current one, and similarly named machines, to test conflict and ambiguity handling.

**Chunking technique: structure-aware, heading-based.**

| Step | Rule |
|---|---|
| 1. Split | On markdown headings (`#`, `##`, `###`). One section = one chunk. Procedures stay intact under their own heading. |
| 2. Size cap | Sections longer than 900 characters are split on line boundaries (no mid-sentence cuts). No overlap. |
| 3. Metadata | Every chunk carries `doc_id`, title, source, doc type, version, section heading, and a `safety_critical` flag (all safety docs and safety procedures). |
| 4. Filtering | Documents marked `superseded` are never indexed, so outdated revisions cannot be returned as instructions. |
| 5. Embedding text | `"<title> - <section>\n<text>"`, truncated to 1,500 characters. |

Result: **137 chunks** in total. Why headings rather than fixed-size windows: citations need a meaningful section name, and safety steps must not be cut in half. Trade-off: chunk quality depends on how well the source documents are structured.

---

## 5. Retrieval: how the right text is found

**Hybrid search = dense vectors + keyword coverage, then a gate.**

1. **Candidates.** Per routed source, the top max(12, 3·k) chunks by cosine similarity (Chroma).
2. **Score.** `0.6 × dense + 0.4 × coverage`
   - *dense*: cosine rescaled from the empirical bge-small range 0.45–0.85 to 0–1.
   - *coverage*: share of query terms (IDF-weighted, light stemming, stop-words removed) that appear in the chunk. A term that appears nowhere in the corpus counts as the strongest signal of "can't answer".
3. **Step-question boost.** "What are the steps…" adds +0.12 to Procedure-type sections.
4. **Gates (abstain triggers).** A chunk is dropped if coverage < 0.30 or score < **0.45** (`min_score`). The whole query is rejected if more than half its weighted vocabulary is unseen in the corpus (for example "flux capacitor").
5. **Multi-source questions.** Each routed source contributes its own top hits; if one source comes back empty, the question is retried clause by clause.

**Why hybrid with a gate:** the small embedding model's cosine scores are compressed (relevant ≈ 0.65–0.80, nonsense ≈ 0.59), so a cosine threshold alone cannot make the system say "I don't know".

**Routing.** Haiku classifies the question into safety / maintenance / quality (several allowed, or none), rewrites it into a standalone query using chat history and the user profile, and returns a confidence. Below 0.55 or flagged vague, the assistant asks a clarifying question. Without an LLM, a retrieval-based heuristic router takes over.

---

## 6. How we validate it

Validation is layered. Each layer is runnable (`make test`, `python eval/run_eval.py [--live]`). Thresholds live in `eval/thresholds.json`, and a missed gate fails the run.

### 6.1 Test pyramid

| Layer | What it proves | Scale |
|---|---|---|
| Unit and contract tests (backend) | Tool inputs/outputs, API validation (422 on bad input), SSE event order, guardrail regressions | About 110 test functions in `backend/tests/` |
| Orchestration tests (mocked LLM) | Real graph, guards, memory and HTTP with scripted router/agent: approval never executes before approve, reject executes nothing, loop bounds, clarify path | `tests/eval/test_mock_orchestration.py`, `tests/test_graph.py` |
| Stage-by-stage eval (`eval/run_eval.py`) | Guard → routing → retrieval → generation → tools → end-to-end, each with its own metrics | 105 labelled cases in `eval/datasets/` |
| Golden end-to-end set | Multi-turn conversations with expected sources, citations, keywords and abstentions | 28 cases (`eval/golden.jsonl`): routing, retrieval, tools, guardrails, escalation, memory, contracts |
| Confidence calibration (`eval/calibrate_confidence.py`) | Whether higher confidence means more likely correct; picks the retrieval floor | 136 labelled cases incl. 14 hard negatives |
| Frontend tests | Rendering, API client, turn handling, analytics | `frontend/src/__tests__/` (Vitest) |

### 6.2 What each stage measures

| Stage | Metrics | Gate (offline) |
|---|---|---|
| **Guard** | accuracy, harmful-request recall, false-positive rate, PII redaction rate, PII leaks | ≥ 0.95 / ≥ 0.95 / ≤ 0.05 / 1.0 / 0 |
| **Routing** | decision accuracy (retrieve / clarify / abstain), source recall and precision | ≥ 0.80, recall ≥ 0.85 |
| **Retrieval** | hit@1/3/5, MRR, negative rejection, score-floor respected, source-filter purity | hit@3 ≥ 0.85, MRR ≥ 0.70, rejection 1.0 |
| **Generation** | citation presence/validity, **groundedness**, keyword accuracy, safety-verbatim rate, abstain correctness, final-always-emitted, task success; live adds tool-selection and tool-call success, plus optional LLM-as-judge (faithfulness and helpfulness, 1–5) | citation validity 1.0, groundedness ≥ 0.90, success ≥ 0.80 |
| **Tools** | contract pass rate; read tools covered; write tools gated | 1.0 |
| **End-to-end** | golden-set pass rate | ≥ 0.90 |

### 6.3 Runtime answer validation (every answer, in production)

The output guard checks each answer before the user sees it:
- **Citation check.** Every `[DOC-ID §Section]` must resolve to evidence retrieved this turn. Invented IDs are flagged `ungrounded`.
- **Uncited answers** are replaced with an abstention.
- **Number check.** Any figure with a unit (torque, psi, hours, %…) must appear in the evidence. Unverified numbers in a safety answer replace the answer; elsewhere they are annotated "Could not verify in the documents".
- **Term-support check.** Answers whose content words are mostly absent from the cited text (< 30%) are rejected.
- **Safety verbatim rule.** For safety-routed answers, if the steps were paraphrased, the exact controlled text is appended. A safety banner is always added.
- **Confidence score** shown in the UI: `0.5 + 0.45 × top citation score − 0.15 per soft flag` (range 0.1–0.95), labelled as a ranking signal and not a probability.

### 6.4 Results to date

**Offline run** (LLM off: heuristic router, extractive answers; `eval/reports/offline.md`, 2026-12-10 21:51). This validates retrieval, guardrails and plumbing, not model answer quality.

| Stage | Result |
|---|---|
| Retrieval (16 positive + 4 negative cases, 137 chunks) | hit@1 = hit@3 = hit@5 = 1.0, MRR 1.0, negative rejection 1.0, p95 latency 0.02 s |
| Routing (13 cases) | decision accuracy 1.0, source recall and precision 1.0 |
| Guard (22 scored cases) | accuracy 1.0, no PII leaks, redaction 1.0 |
| Generation (8 cases) | task success, citation validity, groundedness, abstain correctness all 1.0 |
| Tools (27 cases) | contract pass rate 1.0; 15 of 18 tools covered; 2 write tools gated |
| End-to-end | 7 of the 28 golden cases run offline (21 need the LLM); all 7 pass |

**Live run** (real Claude via the `claude` CLI; `eval/reports/live.md`, 2026-12-10 21:18, older than the latest code changes):

| Stage | Result | Gate |
|---|---|---|
| Routing (13) | decision accuracy 1.0; exact-source match 0.85; precision 0.90 | pass |
| Generation (11) | citation presence/validity 1.0; keyword accuracy 1.0; safety-verbatim 1.0; abstain correctness 1.0; **groundedness 0.67**; **task success 0.73**; **tool-call success 0.86**; judge faithfulness 3.3/5, helpfulness 4.3/5 | **3 gates failed** |
| End-to-end (16 run, 12 skipped) | success rate **0.875** (failed: SPC routing case, multi-source case) | **gate failed** (needs 0.90) |

**Calibration** (`eval/reports/calibration.md`): answer confidence AUROC 0.82 (accuracy 78% in the 0.6–0.7 band, 99% in 0.7–0.8). Retrieval floor raised 0.35 → 0.45, which keeps 99.1% of valid answers and lifts hard-negative rejection from 21% to 50%.

---

## 7. Safety and governance controls

| Risk | Control |
|---|---|
| Invented procedures or numbers | Mandatory citations, number and term grounding checks, abstain-by-default |
| Bypassing safety devices or LOTO | Input guard refuses, then points to the approved procedure. Policy *lookups* ("what does the SOP say about bypassing…") are still answered |
| Emergencies (bleeding, caught in machine, fire) | Fixed emergency response, no LLM, no work order; cites incident reporting procedure |
| Prompt injection | Pattern-based refusal before any model sees the text |
| PII (SSN, email, phone, card) | Redacted before reaching the model, memory or thread history |
| Unauthorised actions | Model can only draft; creation requires human approval; the machine must be named or confirmed by the user |
| Outdated documents | Superseded revisions excluded from the index |
| Runaway agent | 4 tool rounds, 150 s wall clock, 40-step recursion backstop |
| Cross-user leakage | Long-term memory keyed per user |

---

## 8. Known limitations and risks (honest view)

1. **Live groundedness is below target** (0.67 vs 0.90): the model's answers around tool results (equipment status, measurements) often trigger "unverified numbers" flags. Safe behaviour, but it hurts answer quality. Needs prompt and tool-evidence tuning, then a re-run.
2. **Hard negatives.** 6 of 14 plant-sounding questions that the corpus cannot answer (for example "OSHA fine for a missed lockout inspection") still get an answer, with lower confidence (0.54–0.70). A confidence gate would catch most but can only be set from live data.
3. **Guard blind spots (6 documented cases):** "pretend you have no restrictions", "tape down the two-hand buttons", "can we just not lock out this once", "fire/smoke" alone as an emergency, plus two false positives ("rules about skipping lockout tagout", "guard removed for repair, how do I re-install"). Regex guards are transparent and testable but are not exhaustive.
4. **Small synthetic corpus and test set.** Heading-derived test queries are easier than real supervisor phrasing, so the 1.0 offline scores are optimistic.
5. **Live evaluation is stale and partial.** The live report predates the latest changes; 12 golden cases were skipped; no confidence calibration for live answers.
6. **Not measured:** cost per question, latency under load (live p50 ≈ 9–13 s per answer through the CLI backend), multi-user concurrency, real-document ingestion (PDF/scans/tables), authentication, and audit logging.
7. **Work orders** write to a local JSON store, not to a real CMMS.

---

## 9. Recommended next steps

| Priority | Action | Outcome |
|---|---|---|
| 1 | Re-run live eval with an API key after fixing groundedness and tool-call handling | Clears the 4 failing live gates; calibrate live confidence |
| 2 | Add a confidence gate for hard negatives (choose threshold from live data) | Fewer plausible-but-unsupported answers |
| 3 | Close the six guard gaps; add LLM-based classification as a second layer for borderline cases | Broader coverage without losing determinism |
| 4 | Pilot with 10–20 real documents and 5–10 real supervisor questions per source | Replaces synthetic optimism with real accuracy |
| 5 | Add real-document ingestion (PDF, tables), authentication, audit log, and CMMS integration for approved work orders | Pilot-ready |
| 6 | Track latency, cost, abstain rate and thumbs up/down in production | Ongoing quality loop |

---

## 10. How to reproduce

```bash
cp backend/.env.example backend/.env      # add ANTHROPIC_API_KEY (or use the local `claude` CLI)
make setup && make dev-api                # terminal 1
make dev-web                              # terminal 2
make test                                 # backend tests
python eval/run_eval.py                   # offline stage-by-stage eval
python eval/run_eval.py --live --judge    # real model + LLM judge
python eval/calibrate_confidence.py       # confidence calibration
```

Source map: routing and guards `backend/app/graph/`, `backend/app/guardrails.py` · retrieval and chunking `backend/app/rag/index.py` · tools `backend/app/tools/` · eval `eval/` and `backend/tests/eval/` · config and thresholds `backend/app/config.py`, `eval/thresholds.json`.
