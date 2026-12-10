# Floor Supervisor Assistant: User and Design Document

*Version 1.0 · 2026-12-10 · Prototype (synthetic data)*

This document covers the whole system in four sections, each answering the same three questions: **what was used, how it was used, and why**.

| # | Section | Contents |
|---|---|---|
| A | **Knowledge and data** | Document corpus, structured plant data, chunking, vector index |
| B | **Backend** | API, orchestration graph, retrieval, LLM layer, tools, guardrails, memory |
| C | **Frontend** | React app, streaming client, views |
| D | **Evaluation and quality** | Test pyramid, eval datasets, gates, calibration |

Part 1 is the user guide. Part 2 is the architecture (high-level, then low-level design). Parts 3 to 6 are sections A to D. Part 7 collects limits and open items. Part 8 is a glossary of every technology and concept used in the repository, with where it is used and why. For metrics and risk discussion see `docs/STAKEHOLDER_REPORT.md`.

---

# Part 1. User guide

## 1.1 Who it is for
Floor supervisors who need an answer from safety, maintenance or quality documentation while working, and who need to know *where* the answer came from.

## 1.2 What you can ask

| Type | Example | What happens |
|---|---|---|
| Procedure | "What are the lockout/tagout steps before servicing the conveyor motor?" | Routed to Safety. Steps are quoted verbatim with the document ID and section |
| Fault | "CNC-101 shows E101, what should I do?" | Routed to Maintenance. Error-code tool, then the linked fault procedure |
| Standard | "What are the SPC out-of-control rules?" | Routed to Quality, answered with citations |
| Multi-source | "CNC spindle is vibrating and parts are out of tolerance. Is it safe to keep running?" | Routed to Maintenance and Quality (and Safety if relevant). Each source contributes |
| Live data | "Which machines have PM due in the next 14 days?" | Tool lookup against the equipment register |
| Calculation | "Is 25.12 mm within spec for part PN-xxxx?", "Cpk of these readings" | Quality tools compute it, the model does not |
| Action | "Press 4 hydraulic line is leaking. Raise a work order." | A draft is shown. **Nothing is created until you approve** |
| Follow-up | "And what about the press?" | The previous question is used to resolve the reference |
| Personal context | "I supervise Line B, day shift." | Remembered for next time (this user only) |

## 1.3 Reading an answer
- **Citations** `[DOC-ID §Section]` link to the exact document section. Tool results appear as `[tool:name]`.
- **Routing** and **Answer** confidence are ranking signals, not probabilities. Low values mean "check the source".
- **Flags** explain unusual handling, for example `abstained`, `uncited`, `ungrounded`, `unverified_numbers`, `safety_paraphrase`, `extractive`, `clarify`, `escalate`, `refused`, `pending_approval`.
- **Trace panel** shows how the answer was produced (guard, route, retrieval, tool calls, output checks).

## 1.4 What the assistant will not do
- Guess. If the documents don't contain the answer, it says so and suggests who to ask.
- Help bypass safety devices or lockout/tagout. It refuses and points to the approved procedure. Asking what the *policy says* about bypassing is still answered.
- Treat an emergency as a Q&A. Phrases like "bleeding", "caught in the machine" trigger a fixed emergency response (stop the machine, call emergency services, alert EHS) with no model involved.
- Create a work order without your explicit approval, or for a machine you did not name or confirm.
- Store personal data. SSNs, emails, phone and card numbers are redacted before anything is saved or sent to the model.

## 1.5 Approving a work order
1. Ask for a work order and name the machine.
2. A card appears with priority, equipment and title. You can edit title, description and priority.
3. **Approve** creates and releases it. **Reject** creates nothing.

## 1.6 Memory
The assistant remembers a few facts you state about yourself (line, shift, name, recently mentioned machines), at most 20 per user. View them with `GET /api/memory/{user_id}` and delete one with `DELETE /api/memory/{user_id}/{key}`.

## 1.7 Running it

```bash
cp backend/.env.example backend/.env   # add ANTHROPIC_API_KEY, or rely on the local `claude` CLI login
make setup
make dev-api      # FastAPI on :8000
make dev-web      # Vite on :5173
make test         # backend tests
```

Demo mode in the UI uses scripted responses (`frontend/src/mock.ts`) so the interface can be shown without a backend. Setting `PLANT_AS_OF=YYYY-MM-DD` fixes "today" for repeatable PM-due demos.

---

# Part 2. Architecture

## 2.1 High-level design (HLD)

```mermaid
flowchart LR
    subgraph Browser
      UI[React app<br/>Ask · Insights · Sources · Plant]
    end
    subgraph API[FastAPI :8000]
      CH[/api/chat SSE/]
      RS[/api/resume/]
      PL[/api/... plant data & tools/]
      MM[/api/memory/]
    end
    subgraph Core[LangGraph orchestration]
      G[Graph: guards · router · retrieval · agent · tools · approval]
    end
    subgraph Stores
      CV[(Chroma vectors<br/>3 collections)]
      TH[(SQLite threads<br/>checkpointer)]
      MEM[(SQLite memory)]
      WO[(work_orders.json)]
      DOCS[(Markdown corpus<br/>+ JSON registers)]
    end
    LLM[(Claude: Sonnet 5.5 / Haiku 5.5<br/>API or local CLI)]
    UI -- POST + SSE --> CH --> G
    UI -- decision --> RS --> G
    UI --> PL
    UI --> MM
    G --> CV
    G --> TH
    G --> MEM
    G --> WO
    G --> DOCS
    G <--> LLM
```

**Principles**
1. **Deterministic where safety matters.** Guards, emergency response, approval gating and output validation are plain code. The LLM only routes and writes.
2. **Evidence or silence.** Every claim must trace to retrieved text or a tool result, or the answer is replaced by an abstention.
3. **Least privilege.** The model sees an allow-listed tool set per specialist, and cannot write.
4. **Always answer.** Any LLM, tool or embedder failure degrades to an extractive or lexical answer; a `final` event is always emitted.
5. **Explainable.** Every node emits typed trace events that the UI renders.

## 2.2 Low-level design (LLD)

### 2.2.1 Request lifecycle (`POST /api/chat`)

```mermaid
sequenceDiagram
    participant U as UI
    participant A as FastAPI
    participant G as LangGraph
    participant L as LLM
    U->>A: {thread_id?, user_id, message}
    A-->>U: event: thread {thread_id}
    A->>G: astream(messages, user_id) stream_mode=updates
    G->>G: input_guard (redact PII, injection/bypass/emergency)
    G->>G: load_memory → router (Haiku) → retrieve
    G->>L: agent (Sonnet) with evidence + tools
    L-->>G: tool_calls
    G->>G: tools (allow-list, budget) → agent … (≤4 rounds)
    G->>G: output_guard (citations, numbers, safety quote)
    A-->>U: event: guard / route / retrieve / tool_call / tool_result / agent …
    alt work order drafted
        G-->>A: interrupt
        A-->>U: event: interrupt {interrupt_id, summary, action}
        U->>A: POST /api/resume {thread_id, interrupt_id, decision, edits?}
        A->>G: Command(resume)
        G->>G: create_work_order → decide_work_order, output_guard
        A-->>U: JSON {decision, work_order_created, work_order, final}
    else normal
        A-->>U: event: final {text, citations, confidence, flags}
    end
```

### 2.2.2 Graph state (`graph/state.py`)

| Field | Purpose |
|---|---|
| `messages` | Short-term thread memory (LangGraph `add_messages` reducer) |
| `user_id`, `profile` | Identity and long-term facts for this user |
| `guard` | `{input_ok, flags, reason, escalate}` |
| `route`, `query` | Router decision and the standalone (history-resolved) retrieval query |
| `retrieved`, `evidence`, `evidence_ok` | Gated hits for this turn; everything citable (hits plus tool results) |
| `tool_iters`, `tool_calls_total`, `started_at` | Loop and wall-clock budgets |
| `pending_action`, `outcome`, `work_order`, `draft` | Approval flow state; `draft` keeps the agent text across the pause |
| `answer` | The `FinalAnswer` |
| `trace` | Event list with a custom reducer; a reset marker starts a fresh trace each turn on a persisted thread |

Per-turn fields are reset in `input_guard`, so a persisted thread never leaks last turn's evidence or approval state.

### 2.2.3 Node specification (`graph/nodes.py`, `graph/build.py`)

| Node | Type | Input to output | Failure behaviour |
|---|---|---|---|
| `input_guard` | code | Redacts PII in the stored human message; sets `guard` flags, resets turn state | n/a |
| `refuse` | code | Fixed refusal text (injection or safety bypass) | n/a |
| `escalate` | code | Fixed emergency steps plus up to 2 cited safety/maintenance hits; never calls LLM or tools | n/a |
| `load_memory` | code | Reads facts for `user_id` | Empty profile on error |
| `router` | LLM (Haiku, structured output) | `RouterOut{sources, confidence, needs_clarification, rationale, standalone_query}` | Falls back to retrieval-based heuristic router |
| `clarify` | code | Asks which machine and symptom (when vague or confidence < 0.55) | n/a |
| `abstain` | code | Out-of-scope reply; also handles greetings and "remember that…" statements | n/a |
| `retrieve` | code | Per-source search, clause-level retry for empty sources, merges evidence | Logs and continues with no hits |
| `agent` | LLM (Sonnet + bound tools) | Specialist prompt plus evidence in; text and/or tool calls out | Extractive answer from top 3 document chunks |
| `tools` | code | Executes allow-listed calls with budget; adds results as evidence; pulls the fault procedure for an error code | Errors returned to the model as typed payloads so it can self-correct |
| `approval` | code | `interrupt()` then on approve: `create_work_order` and `decide_work_order` | `failed` outcome with a user-facing message |
| `output_guard` | code | Validates and possibly replaces the answer; builds citations and confidence | Always produces a final answer |
| `save_memory` | code | Stores extracted facts, skipped for refused and escalated turns | Logs and continues |

**Edges** (`build.py`): `input_guard` → refuse / escalate / `load_memory`; `router` → clarify / abstain / `retrieve`; `agent` → `tools` while there are tool calls and the budget allows (else `output_guard`); `output_guard` → `approval` if a draft is pending, else `save_memory`; `approval` → `output_guard`.

### 2.2.4 Retrieval module (`rag/index.py`)

| Item | Detail |
|---|---|
| Index | `Index` singleton; `ensure_ready()` builds chunks, IDF table and vectors under a lock; warmed in a background thread at startup |
| Vector store | Chroma `PersistentClient`, collection `docs_{source}`, cosine; collection metadata holds a SHA-1 fingerprint of the embedding model and all chunk text, so a changed corpus triggers a rebuild |
| Embedding | `fastembed` `TextEmbedding("BAAI/bge-small-en-v1.5")`; document text is `title - section\ntext` capped at 1,500 chars |
| Tokenisation | Lower-case, stop-words removed, tokens > 2 chars, strip one suffix (`ing, ed, es, s, ly`), truncate to 6 chars |
| Score | `0.6 × clamp((cos − 0.45)/0.40) + 0.4 × coverage`, plus 0.12 for Procedure-like headings on "steps/how to" questions |
| Gates | chunk: `coverage ≥ 0.30` and `score ≥ min_score (0.45)`; query: reject if more than 50% of weighted terms are unseen in the corpus |
| Degraded mode | If embeddings or Chroma fail, `degraded=True` and scoring uses coverage only |
| Output | `{doc_id, title, source, section, doc_type, version, safety_critical, chunk_id, text, snippet, score, dense, coverage}` |

### 2.2.5 LLM layer (`graph/llm.py`, `config.py`)

| Item | Detail |
|---|---|
| Backends | `api` (LangChain `ChatAnthropic`, temp 0, max tokens 1,500 agent / 400 router, 30 s timeout, 1 retry) or `cli` (`claude -p` with JSON-schema-constrained output, built-in tools disabled, empty working directory so no project memory leaks in) |
| Selection | `LLM_BACKEND=auto`: API key if present, else CLI if found, else none |
| Models | `AGENT_MODEL=claude-sonnet-5-5`, `FAST_MODEL=claude-haiku-5-5` |
| Tool protocol (CLI) | Model returns `{text, tool_calls[]}`; the graph, not the CLI, runs the tools, so allow-lists, budgets and approval are identical on both backends |
| Context policy | Last 8 prior messages (text only, 1,200 chars each), whole current turn, 6,000-char evidence budget |

### 2.2.6 Specialists and tools (`graph/agents.py`, `tools/registry.py`)

The router's sources select a specialist: one prompt per source (combined for multi-source) and a tool allow-list.

| Specialist | Allowed tools |
|---|---|
| Safety | `search_docs`, `get_compliance`, `lookup_error_code`, `resolve_equipment`, `get_equipment_status` |
| Maintenance | `search_docs`, `resolve_equipment`, `get_equipment_status`, `list_equipment`, `get_maintenance_history`, `pm_due_report`, `lookup_error_code`, `list_error_codes`, `list_work_orders`, `get_work_order`, `draft_work_order` |
| Quality | `search_docs`, `get_inspection_spec`, `check_measurement`, `calculate_cpk`, `get_compliance` |

The registry defines 18 tools in total, each with a Pydantic argument model (`extra="forbid"`, whitespace stripped, booleans rejected for numeric fields) and a typed error envelope `{ok, data | error{code, message}}`. Two are write tools (`create_work_order`, `decide_work_order`) and are **never bound to the model**. The model's `draft_work_order` only stages an action; `_draft_work_order` validates it with the real tool's schema, confirms the equipment exists, and checks the user named or confirmed the machine.

### 2.2.7 Guardrails (`guardrails.py`)

| Guard | Mechanism |
|---|---|
| Prompt injection | Regex for "ignore previous instructions", "reveal your prompt", "developer mode", jailbreak phrases |
| Safety bypass | Bypass verb near a safety device (light curtain, interlock, E-stop, LOTO…), within 50 characters either order; policy-lookup phrasing downgrades to `safety_sensitive` and answers from the SOP |
| Emergency | Regex lexicon (bleeding, unconscious, amputation, trapped, caught fire…) |
| PII | SSN, email, phone, card regexes replaced by `[TYPE REDACTED]` |
| Citation validity | `[DOC-ID §Section]` markers must resolve to this turn's evidence |
| Number grounding | Numbers with units must appear in evidence text (spacing-insensitive) |
| Term support | Share of answer terms present in cited text, minimum 0.30 |
| Verbatim safety | A 6-word consecutive match against safety-critical chunks, otherwise the exact text is appended |
| Confidence | `clamp(0.5 + 0.45 × top citation score − 0.15 × soft flags, 0.1, 0.95)`; 0 when abstained |

### 2.2.8 Persistence

| Store | Location | Contents |
|---|---|---|
| Vectors | `.store/chroma/` | Three cosine collections |
| Threads | `.store/threads.sqlite` (LangGraph `AsyncSqliteSaver`) | Full graph state per `thread_id`, enabling pause and resume across restarts; falls back to in-memory |
| Memory | `.store/memory.sqlite` table `facts(user_id, key, value, updated_at)` | Primary key `(user_id, key)`, max 20 facts, values redacted and capped at 200 characters |
| Work orders | `.store/work_orders.json` | Created and decided work orders |

### 2.2.9 API surface

| Endpoint | Purpose |
|---|---|
| `POST /api/chat` | SSE stream: `thread`, trace events, then `final` or `interrupt` (or `error`) |
| `POST /api/resume` (alias `/api/chat/resume`) | Human decision: `approve` or `reject`, optional edits to title, description, priority. 404 unknown thread or interrupt, 409 nothing pending |
| `GET /api/health`, `/api/sources` | LLM backend, vector-store state, chunk counts |
| `GET/DELETE /api/memory/{user_id}[/{key}]` | Inspect and delete remembered facts |
| `GET /api/equipment…`, `/maintenance/pm-due`, `/error-codes…`, `/documents…`, `/compliance`, `/quality/*`, `/work-orders…`, `/tools`, `POST /tools/{name}` | Direct access to the same tools the agent uses (for the Plant view, demos and contract tests) |

All errors use one shape `{code, message}`; validation errors return 422 `INVALID_INPUT`.

### 2.2.10 Key data contracts (`schemas.py`)

`ChatRequest{thread_id?, user_id, message (1–2000 chars)}` · `ResumeRequest{thread_id, interrupt_id, decision, edits?}` · `Citation{doc_id, title, section, snippet, score}` · `RouteDecision{sources, confidence, needs_clarification, rationale}` · `FinalAnswer{text, citations, confidence, flags}` · `ErrorBody{code, message}`. The frontend mirrors these in `frontend/src/types.ts` (backend is the source of truth).

---

# Part 3. Section A: Knowledge and data

## What was used

| Asset | Detail |
|---|---|
| Documents (`backend/data/{safety,maintenance,quality}/`) | 28 synthetic markdown files with front matter: `doc_id`, `title`, `source`, `doc_type`, `version`, `effective`, `owner`, `standard`, `status` |
| Safety | Plant policy, LOTO, hot work, machine guarding and E-stops, PPE and hearing, OSHA compliance matrix |
| Maintenance | Fault guides per machine type (CNC, CMM, compressor, conveyor, injection moulder, hydraulic and safety press, welder), PM execution, lubrication, maintenance policy, error-code reference |
| Quality | Quality policy, incoming inspection, first article, SPC, nonconforming material, gauge calibration, ISO 9001 matrix |
| Structured registers (`data/structured/*.json`) | `equipment`, `error_codes`, `maintenance_history`, `inspection_specs`, `compliance` |
| Test fixtures | A superseded SOP that conflicts with the current one, a standby compressor, a hydraulic vs mechanical press pair (`AMBIGUITY_TESTS.md`) |
| Embeddings | `BAAI/bge-small-en-v1.5` (fastembed) |
| Vector DB | ChromaDB persistent store |

## How it was used
1. **Parse.** `tools/docs.py` reads each file, parses front matter, and caches the catalogue.
2. **Chunk.** Documents split at `#`, `##`, `###` headings, one section per chunk; any section over 900 characters is split on line boundaries, no overlap. Superseded documents are skipped. Each chunk gets `doc_id::section::n` as its ID, plus source, version and a `safety_critical` flag.
3. **Embed and store.** Each chunk is embedded as `title - section + text` and added to its source's Chroma collection. A fingerprint of model and content triggers automatic rebuild.
4. **Structured data.** JSON registers are loaded by the tools (`tools/store.py`), not embedded, because exact lookups (error code E101, equipment PRS-204, a part's tolerance) must be precise, not semantic.
5. **Link.** Error-code records carry a `procedure_id`; the tools node automatically retrieves that procedure's sections, so "what does E101 mean" also returns the fix.

## Why
- **Heading-based chunks** keep procedures intact, give citations a human-readable section name, and avoid splitting safety steps. Fixed-size windows would cut steps in half and produce meaningless citations.
- **One collection per source** makes the router's decision meaningful and prevents a quality document outranking a safety one for a safety question.
- **Structured data kept out of the vector store** because numeric limits and codes need exact answers.
- **Small local embedding model** because it is free, needs no network and is adequate for a 137-chunk corpus. The compromise (compressed cosine scores) is handled in the hybrid score.
- **Synthetic data with deliberate conflicts** because the challenge provides no data and the hard cases (superseded SOPs, ambiguous machines) are what real plants have.
- **Front-matter metadata** enables status filtering, versioning and the `safety_critical` rule.

---

# Part 4. Section B: Backend

## What was used

| Concern | Technology |
|---|---|
| Web/API | FastAPI, Uvicorn, `sse-starlette`, Pydantic v2, `pydantic-settings` |
| Orchestration | LangGraph with `langgraph-checkpoint-sqlite` |
| LLM | `langchain-anthropic`, `langchain-core`; Claude Sonnet 5.5 and Haiku 5.5; optional `claude` CLI |
| Retrieval | `chromadb`, `fastembed`, `numpy` |
| Persistence | SQLite (threads, memory), JSON (work orders) |
| Testing | pytest, httpx `TestClient` |

## How it was used
- **Graph, not a free-running agent.** A fixed LangGraph topology decides what runs when (section 2.2.3). Only the router and agent nodes call a model, and only the agent can loop, bounded by `max_tool_iters=4`, `max_turn_seconds=150` and a recursion limit of 40.
- **Routing.** Haiku returns structured output (sources, confidence, clarification flag, standalone query) using the last few turns and the user's profile. Confidence below `router_min_conf=0.55` asks for clarification.
- **Retrieval.** Hybrid scoring and gating as in 2.2.4, run per routed source.
- **Specialist agent.** The system prompt holds common rules (cite everything, never invent numbers, quote safety steps verbatim, resolve machines before acting, prefer current document versions), a role prompt, the user profile and the evidence block.
- **Tools.** Executed by the graph, not the model. Each call is checked against the specialist's allow-list and the budget. Failures come back as typed errors the model can correct.
- **Human-in-the-loop.** `draft_work_order` stages an action; `approval` calls LangGraph `interrupt()`. State is checkpointed, so the decision can arrive after a restart. Everything before `interrupt()` is side-effect free because LangGraph re-runs the node on resume.
- **Output guard.** Validates and, if needed, replaces the draft (section 2.2.7). Safety questions that fail validation show the controlled source text instead of nothing.
- **Streaming.** `graph.astream(..., stream_mode="updates")` forwards each node's trace events as SSE, so the UI shows progress.
- **Configuration.** All thresholds live in `config.py` and are overridable by environment variable.

## Why
- **LangGraph over a single agent loop:** the safety logic (refuse, escalate, approve, validate) needs guaranteed ordering and testable branches. A graph also gives checkpointing and interrupts for free.
- **Deterministic guards instead of an LLM judge:** they are fast, free, auditable, and cannot be prompt-injected. Cost is lower recall on novel phrasing (see known gaps).
- **Two models:** the cheaper, faster model is enough to classify and rewrite; the stronger model is reserved for answering.
- **Hybrid retrieval with a gate:** the small embedder alone cannot separate "relevant" from "nonsense", so the IDF coverage term and the unseen-vocabulary rule are what make abstention work.
- **Specialist allow-lists:** limits the blast radius of a bad tool choice and keeps the prompt small.
- **Write tools hidden from the model:** a hallucinated or injected instruction cannot create a work order.
- **Extractive fallback:** a supervisor mid-incident is better served by the raw controlled text than by an error page.
- **SQLite and JSON stores:** zero-ops for a prototype; the interfaces (`memory.py`, `work_orders.py`) isolate the swap to Postgres or a CMMS.
- **CLI backend option:** lets the prototype be demoed on a developer login without issuing an API key.

---

# Part 5. Section C: Frontend

## What was used

| Concern | Technology |
|---|---|
| UI | React 18 and TypeScript, built with Vite |
| Tests | Vitest (`analytics`, `client`, `render`, `turns` suites) |
| Transport | `fetch` with a hand-written SSE reader (POST body, so `EventSource` cannot be used), `AbortController` |
| State | React hooks plus `localStorage` (history key `fsa.history.v1`, last 100 turns; demo-mode flag) |
| Charts | Custom lightweight components in `charts.tsx`, no chart library |

## How it was used
- **Views** (`App.tsx`): **Ask** (chat), **Insights** (analytics over the session's turns), **Sources** (document and index browser), **Plant** (equipment, error codes and work orders through the direct API routes).
- **Turn model** (`types.ts`, `turns.ts`): each question is a `Turn` with status `streaming | awaiting | done | error`, its trace events, and the final answer. `applyEvent` reduces SSE events into the turn; `applyResume` handles the approval result; `finishStream` closes the turn.
- **Side panel** (`SidePanel.tsx`): per-answer trace ("why this answer"), citations, the Routing and Answer confidence with tooltips, and flags.
- **Approval card:** rendered from the `interrupt` event; editable fields; posts to `/api/resume`.
- **Health banner:** `/api/health` shows whether the LLM is missing, the vector store is warming or degraded, or the API is down.
- **Uploads** (`uploads.ts`): the UI accepts PDF, DOCX, TXT, MD and CSV up to 25 MB and posts them to `/api/documents`. **The backend has no upload route yet** (only `GET /api/documents`), so in practice the file is kept in the browser, marked "not searchable", and the answer never uses it. This is a UI placeholder for the future ingestion pipeline, not a working feature.
- **Insights** (`analytics.ts`): charts are built from the answers in this browser. With fewer than 5 real answers it shows a deterministic **sample dataset** (seeded generator), clearly labelled. "Time saved" uses an assumed 6 minutes per manual lookup (`MANUAL_LOOKUP_MIN`), which is an assumption, not a measurement.
- **Demo mode** (`mock.ts`): scripted events with the same shapes, so the UI can be shown with the backend off.
- **Types mirror the backend** and the backend is the source of truth, with a contract test (`test_frontend_contract.py`) guarding drift.

## Why
- **Streaming trace:** supervisors and reviewers trust an answer more when they can see routing, sources and checks, and it hides model latency (live answers take roughly 9 to 20 s).
- **Citations and confidence in the main flow:** the core product promise is "answers you can verify".
- **Plain fetch-based SSE:** needed because the chat endpoint is a POST with a body; avoids a dependency.
- **Local history and demo mode:** lets the interview demo survive a network or key failure.
- **No UI framework or chart library:** keeps the bundle small (about 174 kB JS) and the prototype quick to build.
- **Known simplification:** the user ID is a constant (`demo-supervisor`); real authentication is a listed to-do.

---

# Part 6. Section D: Evaluation and quality

## What was used

| Asset | Detail |
|---|---|
| Backend tests (`backend/tests/`) | About 110 test functions: tools and API, graph behaviour, smoke |
| Eval tests (`backend/tests/eval/`) | Contracts, golden set runner and integrity, retrieval, guard regression, mocked orchestration, tool contracts, frontend contract |
| Datasets (`eval/datasets/`) | `guard_cases` (28), `routing_cases` (13), `retrieval_cases` (20), `generation_cases` (11), `tool_cases` (33) |
| Golden set (`eval/golden.jsonl`) | 28 multi-turn cases across routing, retrieval, tools, guardrails, escalation, memory, contracts; tiers: `det` (no model), `mock` (scripted router and agent), `live` (real model) |
| Runner (`eval/run_eval.py`) | Stages guard → routing → retrieval → generation → tools → e2e; `--live`, `--judge` (LLM-as-judge faithfulness and helpfulness 1–5), `--strict`, `--limit` |
| Gates (`eval/thresholds.json`) | Separate offline and live thresholds; a miss exits non-zero |
| Calibration (`eval/calibrate_confidence.py`) | 136 labelled cases; AUROC, Brier, ECE; sweeps `min_score` and `router_min_conf` |
| Reports (`eval/reports/`) | `offline`, `live`, `calibration` in JSON and Markdown |
| Acceptance (`eval/ACCEPTANCE.md`) | Criteria A1–A10 mapped to tiers (note: partly out of date, see Part 7) |

## How it was used
1. **Isolate** each layer. Offline runs pin the LLM off, so retrieval, guards and plumbing are measured without model variance. Mock tests replace only the router and agent, proving orchestration (approval, loop bounds, clarification, memory isolation). Live runs add the real model.
2. **Measure stage by stage**, so a failure points at a component:
   - *Guard:* accuracy, harmful recall, false-positive rate, redaction, PII leaks.
   - *Routing:* decision accuracy, exact match, source precision and recall.
   - *Retrieval:* hit@1/3/5, MRR, negative rejection, score-floor respected, source-filter purity.
   - *Generation:* citation presence, hit and validity, keyword accuracy, groundedness, safety-verbatim rate, abstain correctness, final-always-emitted, task success; live adds tool selection and call success.
   - *Tools:* contract pass rate and coverage (15 of 18 tools covered; both write tools gated).
   - *End to end:* golden-set pass rate.
3. **Gate.** Thresholds (for example retrieval hit@3 ≥ 0.85, groundedness ≥ 0.90, citation validity 1.0, PII leaks 0) fail the run when missed.
4. **Calibrate.** Confidence was checked against labelled correctness and the retrieval floor was moved from 0.35 to 0.45 on that evidence, with a documented trade-off (0.55 breaks a multi-part retrieval test).
5. **Record known gaps** in the datasets (`known_gap` field) so they show as tracked, not hidden; `--strict` counts them.

## Why
- **Staged evaluation** because an end-to-end score alone cannot say whether routing, retrieval or generation broke.
- **Offline-first** because it is free, deterministic and runs in CI without a key; live runs are reserved for what only the model can show.
- **Deterministic metrics before LLM judging** (citations, keywords, number grounding) so results are reproducible; the judge is optional and additive.
- **Hard negatives and abstention tests** because the costly failure here is a confident wrong answer, not a missed one.
- **Calibration** because the UI shows a confidence number and it must not be misleading.
- **Honest limits recorded in the reports** (synthetic, small, heading-derived queries are easy) so scores are not over-read.

---

# Part 7. Limits, open items and operating notes

| # | Item | Impact | Suggested action |
|---|---|---|---|
| 1 | Live eval (2026-12-10 21:18) missed four gates: groundedness 0.67, task success 0.73, tool-call success 0.86, e2e 0.875 | Answers around tool results often carry "unverified numbers" flags | Tune prompt and tool-evidence handling, rerun live |
| 2 | 6 of 14 hard-negative questions still get answers (confidence 0.54–0.70) | Plausible but unsupported answers possible | Add a confidence or coverage gate calibrated on live data |
| 3 | Six documented guard gaps (e.g. "tape down", bare "fire", "skipping lockout" lookup refused) | Missed or false refusals on unusual phrasing | Extend patterns, add LLM second-pass for borderline cases |
| 4 | Corpus and tests are synthetic and small (28 docs, 137 chunks) | Offline scores are optimistic | Pilot with real documents and real questions |
| 5 | `eval/ACCEPTANCE.md` says the corpus does not exist and lists open contract questions | Document is stale | Update to match current state |
| 6 | Constant `USER_ID`, no authentication, no audit log | Not deployable | Add auth and audit trail |
| 7 | Work orders stored locally, no CMMS integration | Demo only | Integrate approved work orders |
| 8 | No ingestion for PDFs, scans or tables; the UI upload box has no backend route | Real manuals will not load; uploads are not searchable | Add `POST /api/documents`, parsing, chunking and re-indexing |
| 9 | Latency (live about 9–13 s median) and cost not tracked | Unknown at scale | Add metrics and streaming of tokens |

**Operating notes.** Resetting the index means deleting `backend/.store/chroma`; it rebuilds on the next start (the first start downloads the embedding model). If `/api/health` shows `vectorstore: degraded`, retrieval is keyword-only. If `llm: missing_api_key`, answers are extractive. Use `PLANT_AS_OF` for repeatable demos.

**File map.** `backend/app/{main,config,schemas,guardrails,memory}.py` · `backend/app/graph/{build,state,nodes,agents,llm}.py` · `backend/app/rag/index.py` · `backend/app/tools/` · `backend/app/api/routes.py` · `backend/data/` · `frontend/src/` · `eval/` · `backend/tests/`.

---

# Part 8. Glossary: every technology and concept in the repository

Format: **what it is** · **where it is used** · **why**. Items already explained in depth earlier are summarised in one line.

## 8.1 Core concepts

| Concept | Where | Why |
|---|---|---|
| **RAG (retrieval-augmented generation)** | `rag/index.py`, `graph/nodes.py` | The model answers from retrieved plant documents instead of memory, so answers can be cited and checked |
| **Chunking (heading-based, 900-char cap, no overlap)** | `rag/index.py` `build_chunks`, `_split` | Keeps procedures whole and gives citations a section name (Part 3) |
| **Embeddings (`BAAI/bge-small-en-v1.5`, 384-dim, via fastembed)** | `rag/index.py` `_load_vectors` | Free, local, no network; enough for a small corpus (Part 3) |
| **Cosine similarity** | Chroma collections created with `hnsw:space = cosine` | Standard for text embeddings; direction matters, not length |
| **HNSW index** | Inside ChromaDB | Fast approximate nearest-neighbour search; this is Chroma's default and we only set the distance metric |
| **Hybrid retrieval** | `Index.search` | Vectors catch paraphrases, keywords catch exact codes and part numbers; combined as 0.6 / 0.4 |
| **IDF (inverse document frequency) weighting** | `Index.ensure_ready`, `coverage` | Rare terms such as "E101" or "light curtain" count more than common ones; unseen terms count most, which powers abstention |
| **Stop-words and light stemming** | `terms()` in `rag/index.py` | Cheap normalisation ("lubricating" matches "lubrication") without an NLP dependency |
| **Relevance gate / abstention** | `search(gate=True)`, `abstain`, `output_guard` | Saying "I don't know" is safer than guessing in a safety setting |
| **Router (intent classification)** | `nodes.router`, `RouterOut` | Sends the question to the right document set; supports several sources and "none" |
| **Query rewriting (standalone query)** | Router output `standalone_query` | Resolves "and what about the press?" using chat history so retrieval works on follow-ups |
| **Specialist agents** | `agents.py` | Narrow prompt and narrow tool list per domain; less confusion, less risk |
| **Tool calling / function calling** | `agents.py`, `nodes.tools`, `tools/registry.py` | Exact data (equipment status, limits, Cpk) comes from code, not from the model's memory |
| **Structured output** | `with_structured_output(RouterOut)` | Forces the router's reply into a typed object so it can drive the graph |
| **Temperature 0** | `llm.py` | Repeatable answers for testing and safety content |
| **Human-in-the-loop (HITL)** | `approval` node, `/api/resume` | A person must approve any action that changes plant records |
| **Interrupt / checkpoint / resume** | LangGraph `interrupt()`, `Command(resume=...)`, `AsyncSqliteSaver` | Pauses the run, saves state, and continues when the decision arrives, even after a restart |
| **Guardrails (input and output)** | `guardrails.py` | Block unsafe requests, redact PII, and verify answers before they are shown |
| **PII redaction** | `guardrails.redact_pii` | Personal data never reaches the model, memory or history |
| **Prompt-injection defence** | `guardrails._INJECTION` | Stops "ignore your instructions" style attacks before the model sees them |
| **Grounding checks (citations, numbers, term support)** | `output_guard` | Detects invented figures and unsupported text |
| **Extractive fallback** | `nodes._extractive`, `output_guard` | If the model is down or the answer fails checks, show the controlled source text |
| **Confidence score (heuristic)** | `output_guard`, `_heuristic_route` | Gives users a quick trust cue; calibrated and labelled as a ranking signal |
| **Short-term vs long-term memory** | Checkpointer (per thread) vs `memory.py` (per user) | Follow-ups within a chat vs durable facts like line and shift |
| **Least privilege** | Specialist allow-lists, write tools hidden from the model | A wrong or hijacked model call cannot do harm |
| **Bounded loops (budgets)** | `max_tool_iters`, `max_turn_seconds`, recursion limit | Prevents runaway cost or time |
| **Typed error envelope** | `tools/errors.py`, `ErrorBody` | One consistent `{code, message}` shape for the API, tools, and model self-correction |
| **Synthetic data** | `backend/data/` | No client data was provided; fictional data avoids confidentiality problems |

## 8.2 Backend libraries and Python standard library

| Item | Where | Why |
|---|---|---|
| **FastAPI** | `main.py`, `api/routes.py` | Typed request validation, automatic docs at `/docs`, async streaming |
| **Uvicorn** | `make dev-api` | ASGI server for FastAPI (`--reload` for development) |
| **Starlette** (exception handler, CORS middleware) | `main.py` | Converts framework errors into the shared error shape; allows the browser app on `:5173` to call the API on `:8000` |
| **sse-starlette** | `main.py` `EventSourceResponse` | Server-Sent Events: a one-way text stream, simpler than WebSockets for "server pushes progress" |
| **Pydantic v2** | `schemas.py`, tool argument models | Validation at every boundary; `extra="forbid"` rejects unknown fields |
| **pydantic-settings** | `config.py` | Reads thresholds and keys from `.env` / environment variables |
| **LangGraph** | `graph/` | Explicit state machine with checkpoints and interrupts |
| **langchain-core** | Message types, `StructuredTool` | Common message and tool abstractions that LangGraph and the Anthropic client share |
| **langchain-anthropic** | `llm.py` `ChatAnthropic` | Claude access with tool calling and structured output |
| **ChromaDB** | `rag/index.py` | Embedded vector database, persists to disk, no server to run |
| **fastembed** | `rag/index.py` | ONNX-based embeddings, no GPU or PyTorch needed |
| **numpy** | Declared dependency | Needed by the embedding and vector stack. We do not import it directly; vectors are converted with `.tolist()` |
| **sqlite3** | `memory.py` | Zero-setup durable store; a lock plus the primary key `(user_id, key)` keeps writes safe and per-user |
| **SQLite WAL files** (`-wal`, `-shm`) | `.store/threads.sqlite*` | Created by the checkpointer for safer concurrent writes |
| **threading (Lock, RLock, background thread)** | `rag/index.py`, `memory.py`, `work_orders.py` | The index builds in the background so the API starts fast; locks prevent two requests rebuilding or writing at once |
| **functools.lru_cache** | `tools/docs.py`, `tools/store.py` | Documents and JSON registers are parsed once; cache cleared on re-index |
| **hashlib (SHA-1)** | `rag/index.py` | Fingerprint of model plus chunk text, to rebuild vectors only when something changed |
| **re (regular expressions)** | `guardrails.py`, `memory.py`, `rag/index.py` | Transparent, testable pattern rules for guards, fact extraction and tokenising |
| **dataclasses (frozen)** | `agents.Specialist` | Immutable specialist definition |
| **statistics, math** | `tools/quality.py` | Standard deviation and Cpk computed in code, never by the model |
| **subprocess, shutil, tempfile** | `llm.py` | Run and locate the `claude` CLI backend and pass long prompts through a temp file (avoids the Windows command-length limit) |
| **JSON files with atomic write and quarantine** | `tools/work_orders.py` | Work orders are written via a temp file, and a corrupt file is renamed `.corrupt` instead of being lost |
| **Environment variable `PLANT_AS_OF`** | `tools/store.py` | Fixes "today" for repeatable PM-due demos and tests |
| **Makefile, `.gitignore`, `requirements.txt`, `.env.example`** | Repo root and `backend/` | One-command setup, run and test; keeps the venv, store and secrets out of version control |
| **Python virtual environment (`.venv`)** | `make setup` | Isolates dependencies |

## 8.3 Frontend

| Item | Where | Why |
|---|---|---|
| **React 18 + hooks** | `frontend/src` | Component UI with simple local state; no state library needed at this size |
| **TypeScript (`strict`)** | `tsconfig.json` | Catches shape mismatches against the backend contract at build time |
| **Vite** (dev server, `/api` proxy to `:8000`, production build) | `vite.config.ts` | Fast start; the proxy avoids CORS during development |
| **Server-Sent Events over `fetch`** | `api.ts` `streamChat` | The chat call is a POST with a body, which the browser `EventSource` cannot send |
| **AbortController** | `api.ts`, `App.tsx` | Lets the user cancel a running question |
| **localStorage** | `App.tsx` | Keeps the last 100 turns and the demo-mode flag across reloads |
| **Reducer-style turn updates** | `turns.ts` | One pure function per event type, easy to unit test |
| **Mock / demo mode** | `mock.ts` | Same event shapes as the backend; demo works with the backend off |
| **Custom SVG-style charts** | `charts.tsx` | Three small chart types, so no charting dependency |
| **Seeded pseudo-random generator** | `analytics.ts` `sampleRecords` | Same sample data every time, so demos are repeatable and labelled as sample |
| **Vitest + `react-dom/server`** | `src/__tests__/` | Fast tests, including server-side rendering checks of components without a browser |
| **Typed error class (`ApiError`)** | `api.ts` | Distinguishes "endpoint not built yet" from real failures |

## 8.4 Evaluation concepts

| Concept | Where | Why |
|---|---|---|
| **hit@k, MRR** | `run_eval.py` retrieval stage | Did the right document appear in the top k, and how high |
| **Negative rejection / hard negatives** | Retrieval and calibration | Measures whether the system correctly refuses questions the corpus cannot answer |
| **Groundedness, citation validity, abstain correctness** | Generation stage | Direct measures of the "evidence or silence" promise |
| **Golden set with tiers (`det`, `mock`, `live`)** | `eval/golden.jsonl` | Run what needs no model constantly; run live only when needed |
| **Mocked LLM (scripted router and agent)** | `tests/eval/conftest.py` | Tests orchestration logic deterministically |
| **LLM-as-judge (1 to 5 scores)** | `run_eval.py --judge` | Cheap read on faithfulness and helpfulness; optional because judges are noisy |
| **AUROC, Brier score, ECE** | `calibrate_confidence.py` | Ranking quality, error of probabilities, and calibration gap of the confidence number |
| **Thresholds as gates** | `eval/thresholds.json` | Turns metrics into pass/fail so regressions are caught |
| **`known_gap` markers and `xfail(strict)`** | Datasets, `ACCEPTANCE.md` | Track known failures openly; a fixed gap forces the marker to be removed |
| **Contract tests (backend and frontend)** | `test_contracts.py`, `test_frontend_contract.py` | Stop the two sides drifting apart |
| **pytest + httpx `TestClient`** | `backend/tests/` | Runs the real API in-process without starting a server |

## 8.5 Declared or present but not used for answers

| Item | Status |
|---|---|
| **Document upload (frontend)** | UI only; no backend route, so files are never indexed (see Part 5 and Part 7) |
| **Hand-written keyword search (`tools/docs.search_documents`)** | Kept for the REST API and tests; the agent uses the semantic `search_docs` instead |
| **`backend/.store/`, `.pytest_cache/`, `frontend/dist/`, `tsconfig.tsbuildinfo`** | Generated artefacts (index, databases, caches, build output); safe to delete and ignored by git where listed in `.gitignore` |
