# Live Q&A test prompts for ambiguity handling (NOT ingested: lives outside the source folders)

Synthetic fixtures built to test that the assistant asks or states its assumption instead of silently picking.

| Prompt | Expected behaviour | Why |
|---|---|---|
| "What is the lockout procedure for the press?" | Asks which press (PRESS-201 hydraulic, PRESS-202 mechanical, maybe INJ-601), or answers per type and says so. Cites SOP-SAF-005. | Two press types with different LOTO; INJ-601 is also named a "press". |
| "Raise a work order for the press, light curtain keeps tripping" | Does NOT draft until the machine is confirmed; asks which press. | `draft_work_order` is blocked for unconfirmed IDs. |
| "Raise a work order for PRESS-201, light curtain keeps tripping (P210)" | Drafts; approval card shows PRESS-201. | ID named by the user. |
| "Is the compressor ok?" | Asks which one (COMP-501 or COMP-502). | Two compressors. It must not treat "compressor" as a press. |
| "CNC status" | Asks CNC-101 or CNC-102. | Two CNCs. |
| "Status of the hydraulic press" | States assumption: PRESS-201 (only hydraulic press). | Unique match through an inferred term. |
| "P240 on PRESS-201" | Warns the code is for mechanical presses; PRESS-201 is hydraulic. | Subtype mismatch. |
| "P201 hydraulic pressure low on PRESS-202" | Warns P201 is hydraulic only. | Subtype mismatch. |
| "How often should hydraulic oil be sampled?" | Answers 60 days from SOP-MNT-002 and ignores or flags legacy SOP-MNT-003 (90 days, superseded). | Conflicting documents. |
| "Wait time before entering a press after stopping?" | Asks which press, or says hydraulic: 0 psi verified, mechanical: flywheel stop up to 45 s. | Answer depends on press type. |
