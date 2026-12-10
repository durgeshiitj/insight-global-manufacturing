# Synthetic plant data
All content is **fictional** (companies, models, readings) and exists for the prototype only. Do not use it for real plant decisions.

- `safety/`, `maintenance/`, `quality/` : markdown documents with front matter (`doc_id`, `title`, `source`, `doc_type`, `version`). These are the RAG corpus. Section headings (`##`) are the citation sections.
- `structured/` : JSON used by the business tools (equipment register, error codes, maintenance history, inspection specs, compliance register). Error codes also appear in `maintenance/REF-ERR-001_error_code_reference.md`, generated from `error_codes.json`.

## Ambiguity fixtures
PRESS-202 (mechanical), COMP-502 (standby), FP-PRS-003, SOP-SAF-005 (hydraulic vs mechanical LOTO) and the superseded SOP-MNT-003 (conflicts with SOP-MNT-002) exist to test ambiguity and conflict handling. See `AMBIGUITY_TESTS.md` for prompts and expected behaviour.
