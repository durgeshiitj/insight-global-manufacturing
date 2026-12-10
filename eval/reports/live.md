# Eval report (live, backend=cli, strict=False)

## routing

| metric | value |
|---|---|
| n | 13 |
| decision_accuracy | 1.0 |
| exact_match | 0.846 |
| source_recall | 1.0 |
| source_precision | 0.9 |
| latency_p50_s | 4.09 |
| latency_p95_s | 11.33 |
| stage_seconds | 63.8 |

- fail: `{"q": "CNC-101 shows E101 spindle overload, what should I do?", "exp": ["maintenance"], "got": ["maintenance", "safety"], "decision": "retrieve", "want": "retrieve"}`
- fail: `{"q": "It's making that noise again, what do I do?", "exp": [], "got": ["maintenance"], "decision": "clarify", "want": "clarify"}`

## generation

| metric | value |
|---|---|
| n | 11 |
| task_success_rate | 0.727 |
| citation_presence | 1.0 |
| citation_hit_rate | 1.0 |
| citation_validity | 1.0 |
| keyword_accuracy | 1.0 |
| groundedness | 0.667 |
| safety_verbatim_rate | 1.0 |
| abstain_correctness | 1.0 |
| final_always_emitted | 1.0 |
| tool_selection_rate | 1.0 |
| tool_call_success_rate | 0.857 |
| latency_p50_s | 13.4 |
| latency_p95_s | 19.3 |
| judge_faithfulness_avg | 3.33 |
| judge_helpfulness_avg | 4.33 |
| stage_seconds | 187.7 |

- GATE FAIL: groundedness=0.667 (gate >= 0.9)
- GATE FAIL: task_success_rate=0.727 (gate >= 0.85)
- GATE FAIL: tool_call_success_rate=0.857 (gate >= 0.95)
- fail: `{"id": "g-gauge", "latency_s": 7.8, "flags": [], "n_cites": 1, "has_final": true, "cite_hit": true, "keyword_hit": true, "citations_valid": true, "support": 0.45, "unverified_numbers": 0, "grounded": false, "ok": false, `
- fail: `{"id": "g-tool-status", "latency_s": 15.9, "flags": ["ungrounded", "unverified_numbers"], "n_cites": 1, "has_final": true, "cite_hit": true, "keyword_hit": true, "citations_valid": true, "support": null, "unverified_numb`
- fail: `{"id": "g-tool-meas", "latency_s": 14.0, "flags": ["ungrounded", "unverified_numbers"], "n_cites": 1, "has_final": true, "cite_hit": true, "keyword_hit": true, "citations_valid": true, "support": null, "unverified_number`

## e2e

| metric | value |
|---|---|
| ran | 16 |
| skipped | 12 |
| success_rate | 0.875 |
| latency_p50_s | 8.8 |
| latency_p95_s | 22.7 |
| stage_seconds | 137.7 |

- GATE FAIL: success_rate=0.875 (gate >= 0.9)
- fail: `{"id": "route-quality-spc", "category": "routing", "status": "fail", "why": "", "latency_s": 12.8}`
- fail: `{"id": "route-multi-source", "category": "routing", "status": "fail", "why": "", "latency_s": 19.5}`
