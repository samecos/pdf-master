---
description: Source-preserving profile for an existing PDF whose visible pages must stay intact — metadata, bookmarks, page numbers, watermark, merge, split, rotate, reorder, redact, encrypt — using pdf_edit.py without re-rendering.
---

# Edit Native PDF Profile

> **The visible pages stay exactly as they are.** Every operation is a package-level edit with `pdf_edit.py`; nothing is re-rendered, resampled or re-typeset. Use this profile only when the user explicitly wants the existing PDF kept intact. A redesign goes through Generate PDF.

## 1. Boundary

- **Isolated workspace.** Work in `<project_path>/analysis/edit_native/<slug>/`: a copy of the input plus the outputs. Never write into `content/`, `theme/` or `build/`.
- **`rebuilt=0`.** Page content, fonts, images and annotations of untouched pages must be byte-preserving in meaning: no re-render, no resample, no flatten.
- **Never mix with Generate.** Do not load Quick Mode, Guided Mode or their stages. The only shared tools are `pdf_project.py` (for `init`, `info`, `next-commands`) and the audit log.
- **No confirmation UI.** Any requested confirmation happens in chat inside this profile.

## 2. Preconditions

1. `pdf_project.py init <name> --quick-generate --json` (a project is optional; without one, the audit log is skipped).
2. Copy the input PDF into `analysis/edit_native/<slug>/input.pdf`.
3. `python3 "${SKILL_DIR}/scripts/pdf_edit.py" info "<input>" --json` — record pages, sizes, fonts, tagged flag, outline and link counts. This is the baseline the result must preserve.

## 3. Plan and Confirm

Classify each requested change:

| Class | Operations | Gate |
|---|---|---|
| Additive | metadata, outline, page numbers, watermark, labels | Proceed |
| Structural | merge, split, extract, rotate, reorder | Confirm the exact page set with the user |
| Destructive | delete pages, redact, encrypt | ⛔ Confirm the exact action, pages and search terms; run `--dry-run` first for redaction |

State the plan in one short message — what will change, what will not — and wait at a destructive gate.

## 4. Execute

```bash
python3 "${SKILL_DIR}/scripts/pdf_edit.py" <command> "<input.pdf>" -o "<output.pdf>" --json
```

- Page numbers and watermarks are real, extractable text. `pdf_edit.py` isolates the page graphics state and subsets fonts; a CJK pattern needs a static font (`--font` or `--font-file`).
- Passwords come only from `PDF_MASTER_OWNER_PASSWORD` / `PDF_MASTER_USER_PASSWORD` in the environment. Never ask for a password in chat and never pass one on the command line.
- Chain operations by naming each intermediate output explicitly; never overwrite the input.

## 5. Verify and Deliver

1. `pdf_edit.py info "<output>" --json` and compare with the baseline: page count as planned, fonts unchanged, tagged flag unchanged, outline and link counts as expected (`preserved` in the receipt).
2. Spot-check text extraction on the affected pages (page numbers present, redacted text gone).
3. Copy the final output to `exports/<slug>.pdf` and write a short delivery note: operations performed, the baseline and final `info`, and what was preserved.

Report the output path, the operations, and any difference from the baseline. If a requested change cannot be done without re-rendering, say so and offer Generate PDF as the alternative.
