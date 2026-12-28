---
description: Control stage for resuming Guided Mode authoring after an interruption.
---

# Resume Execute Stage

> Rebuild the state from files, then continue at the first unfinished section.

## When to Run

Guided Mode Step 6 was interrupted (a new session, a compaction, a stop), and `spec_lock.md` exists.

## Procedure

1. Read `design_spec.md`, then `spec_lock.md`, once.
2. `python3 "${SKILL_DIR}/scripts/pdf_project.py" info "<project_path>" --json` and `next-commands --json`.
3. Determine progress:
   - Planned roster: compare the lock's roster ids with the files in `content/`; resume at the first missing id.
   - Unrestricted outline: list `content/`; resume at the first section that has no file or whose file is only a skeleton (`pdfm:todo` markers remain).
4. Reload the Executor bundle, conditional theme inputs and mode/style leaves per [`executor.md`](../../references/executor.md) (Executor Reference Bundle and its resume rule — single owner for which leaves and files a resumed session loads).
5. Continue authoring from that section. Do not regenerate finished sections, and do not change a locked value, an `applied_layers` fixed token or the established palette, typography and chapter motif of completed chapters — if the written content conflicts with the lock, the content is wrong.

## If the lock is missing or stale

`spec_lock.md` older than `design_spec.md`, or absent: return to Guided Mode Step 4 Gate 2 and recompile before authoring.
