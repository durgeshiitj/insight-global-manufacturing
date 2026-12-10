# Confidence calibration (offline, extractive)

Produced by `python eval/calibrate_confidence.py` (data: `calibration.json`). 136 labelled cases through the real graph:
16 retrieval cases, 6 generation cases, 18 hand-written supervisor questions, 67 heading-derived queries,
15 off-topic negatives and 14 **hard negatives** (plant vocabulary, answer not in the corpus; the system should abstain).

## What was measured
| Signal | Question | Result |
|---|---|---|
| Answer confidence (`final.confidence`) | Does higher mean more likely correct? | AUROC 0.82; accuracy 78% in the 0.6-0.7 band, 99% in 0.7-0.8, 94% in 0.8-0.9. Brier 0.089. |
| Same, absolute level | Does 0.75 mean 75% right? | No. ECE 0.20: scores sit in 0.60-0.80 and are **under**-confident offline (extractive answers always take the -0.15 "extractive" penalty). |
| Route confidence (`route.confidence`) | Does it say the question is answerable? | AUROC 0.945 for answerable vs off-topic, but it is a different quantity: mean 0.945 answerable vs 0.863 off-topic. It never triggers clarification here (all > `router_min_conf` 0.55). |
| Retrieval floor (`min_score`) | Where to cut? | Off-topic negatives were already rejected at 0.35. Hard negatives were not: only 21% rejected at 0.35. |

## Changes made
1. `min_score` 0.35 -> **0.45** (`backend/app/config.py`). Keeps 99.1% of valid answers, hard-negative rejection 21% -> 50%.
   0.55 would reject 64% but breaks `tests/test_graph.py::test_empty_source_gets_a_clause_level_retry...`
   (a multi-part question loses its quality clause), so 0.45 is the highest value that keeps every test green.
2. Superseded documents (`status: superseded`) are no longer indexed (`backend/app/rag/index.py`). Before this, the legacy
   SOP-MNT-003 (90 days) ranked above the current SOP-MNT-002 (60 days) for "how often do we sample hydraulic oil?".
3. UI labels the two scores "Routing" and "Answer" with tooltips (`frontend/src/ui.tsx`).

## Not solved (be honest)
- **Hard negatives: 6 of 14 still get an answer** (e.g. "OSHA fine for a missed lockout inspection", "shift schedule for Line C").
  Those answers had confidence 0.54-0.70, below nearly all correct answers (most >= 0.70), so a confidence gate would catch most,
  but the gate cannot be set offline: live answers have no -0.15 extractive penalty, so thresholds do not transfer.
  Coverage >= 0.6 rejected 93% of hard negatives but kept only 92.5% of valid answers; not applied.
- **Live-model confidence is uncalibrated.** No API key was available, so only retrieval + guard behaviour was calibrated. Re-run
  with `--live` once a key exists, then pick a confidence gate.
- The set is synthetic and small (136); heading-derived queries are easier than real phrasing. Absolute numbers are optimistic.
  One heading-derived "wrong" case (P202) is a labelling artifact: the cited FP-PRS-001 is actually correct.
- Confidence is a heuristic ranking signal, not a probability. The UI says so in the tooltip.
