# Eval report (offline, backend=None, strict=False)

## retrieval

| metric | value |
|---|---|
| n_pos | 16 |
| n_neg | 4 |
| hit@1 | 1.0 |
| hit@3 | 1.0 |
| hit@5 | 1.0 |
| mrr | 1.0 |
| negative_rejection | 1.0 |
| n_hard_neg | 14 |
| hard_negative_rejection | 0.571 |
| score_floor_respected | 1.0 |
| source_filter_purity | 1.0 |
| latency_p50_s | 0.03 |
| latency_p95_s | 0.07 |
| chunks | 137 |
| stage_seconds | 21.7 |

- fail: `{"q": "What is the hydraulic oil part number for PRESS-201?", "returned": ["FP-PRS-001", "FP-PRS-001", "SOP-SAF-005"], "ok": false}`
- fail: `{"q": "What is the OSHA fine for a missed lockout inspection?", "returned": ["POL-SAF-001", "CMP-SAF-001", "CMP-SAF-001"], "ok": false}`
- fail: `{"q": "What is the forklift pre-shift inspection checklist?", "returned": ["SOP-MNT-001"], "ok": false}`
- fail: `{"q": "What is the maximum spindle rpm of CNC-101?", "returned": ["REF-ERR-001"], "ok": false}`
- fail: `{"q": "What is the coolant concentration alarm limit for CNC-102?", "returned": ["FP-CNC-001", "SOP-MNT-001"], "ok": false}`
- fail: `{"q": "What is the process for ordering spare parts from the crib?", "returned": ["POL-MNT-001"], "ok": false}`
