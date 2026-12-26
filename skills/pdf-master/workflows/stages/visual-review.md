---
description: Optional opt-in visual review after verification and before publish.
---

# Visual Review Stage

> An explicit request only. `quick-verify` plus one contact-sheet look is the default; this stage is a structured second opinion.

## When to Run

The user asks for a visual review, design critique or "make it look professional" pass after a passing `quick-verify`, outside `image-to-pdf` (which has its own reconstruction check). A vision host performs the rubric; without one, record `status: "pending"` and provide the contact sheet and per-page previews for human review instead of stopping without evidence.

## Procedure

1. Run `python3 "${SKILL_DIR}/scripts/pdf_preview.py" "<project_path>" --json` if previews are stale.
2. Load [`visual-review.md`](../../references/visual-review.md) and follow its rubric against `validation/preview/contact_sheet.png` and the flagged pages under `validation/preview/pages/`.
3. Return the reference schema: top-level `status`, `pages_reviewed`, `previews`, `findings` and `verdict`. Each finding names `page`, `section`, `element`, `rule`, `severity`, `observation`, `suggestion` and before/after `evidence`. Report findings; do not silently apply.
4. If the host cannot inspect images, return `status: "pending"`, `verdict: "pending"`, `pages_reviewed: 0`, the preview paths and no claimed findings. Ask a human to review those pages; publication requiring visual approval waits for that review.
5. Otherwise set `status: "completed"`. Apply only the accepted fixes to `content/` or `theme/` in one pass, re-run `quick-verify`, refresh the after evidence, and publish when no required review remains pending.

## Boundaries

- One review round per request. A second round needs a new request.
- The review judges design and readability, never facts. A suspected factual error goes back to the sources.
- Never edit `build/` or the PDF directly to satisfy a finding.
