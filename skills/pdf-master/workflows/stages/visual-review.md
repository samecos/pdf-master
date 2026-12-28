---
description: Optional opt-in visual review after verification and before publish.
---

# Visual Review Stage

> An explicit request only. The default post-`quick-verify` check belongs to the selected route or profile; this stage runs the full visual-review rubric.

## When to Run

The user asks for a visual review, design critique or "make it look professional" pass after a passing `quick-verify`, outside `image-to-pdf` (which has its own reconstruction check). Route selection for this stage is owned by [`routing.md`](../routing.md).

## Procedure

1. Run `python3 "${SKILL_DIR}/scripts/pdf_preview.py" "<project_path>" --json` (without `--pages`) so a full preview exists, then satisfy the draft-binding prerequisites in §0 of [`references/visual-review.md`](../../references/visual-review.md). Flags, receipt keys and error codes are owned by [`scripts/README.md`](../../scripts/README.md).
2. Load [`references/visual-review.md`](../../references/visual-review.md) and follow it as the sole owner of review prerequisites (§0), hard and soft rules (§1–§2), protected content (§3), the inspection and iteration protocol (§4), the result schema including `pending` (§5) and dispatch rules (§6). Do not restate or override those rules in stage notes.
3. Return the review result in the rubric's §5 schema to the user or main agent. Applying accepted fixes and publishing afterwards follow the rubric's §4 iteration protocol and the selected route or profile's own publish step. Visual review never authorizes editing `build/` or the PDF directly.

## Boundaries

- Opt-in only: never run this stage automatically unless the user requested a visual review.
- Visual review is prompt-layer judgement and adds no machine gate to `pipeline.publish`. Only publication that the user explicitly gated on visual approval waits for that review to reach a non-pending verdict accepted by the user; hosts without vision follow [`SKILL.md`](../../SKILL.md) Harness Capabilities and the route's publish step.
