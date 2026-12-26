---
description: Optional opt-in visual review after verification and before publish.
---

# Visual Review Stage

> An explicit request only. `quick-verify` plus one contact-sheet look is the default; this stage is a structured second opinion.

## When to Run

The user asks for a visual review, design critique or "make it look professional" pass after a passing `quick-verify`, outside `image-to-pdf` (which has its own reconstruction check). Requires a vision host.

## Procedure

1. Run `python3 "${SKILL_DIR}/scripts/pdf_preview.py" "<project_path>" --json` if previews are stale.
2. Load [`visual-review.md`](../../references/visual-review.md) and follow its rubric against `validation/preview/contact_sheet.png` and the flagged pages under `validation/preview/pages/`.
3. Collect findings as a list of `{page, section, rule, severity, observation, suggestion}`. Report them; do not silently apply.
4. Apply the accepted fixes to `content/` or `theme/` in one pass, re-run `quick-verify`, and publish.

## Boundaries

- One review round per request. A second round needs a new request.
- The review judges design and readability, never facts. A suspected factual error goes back to the sources.
- Never edit `build/` or the PDF directly to satisfy a finding.
