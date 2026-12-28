# Visual Review Rubric

Load this rubric in full for an explicit visual-review request after `quick-verify` has passed. Sections §1 (hard veto rules) and §4 (contact-sheet and full-size page inspection scope) are also the canonical reference a route or profile's post-`quick-verify` aesthetic check links to; a profile that links to §1 or §4 applies only those sections and does not run this stage's multi-step iteration loop or emit a §5 review record. The reviewer never edits the PDF or project files; the main agent decides and applies accepted fixes (§6).

## §0 Prerequisites

- **Draft-bound full contact sheet**: `validation/preview/contact_sheet.png` exists and matches the current draft. Confirm that its recorded draft hash equals the SHA-256 of `build/draft.pdf` (or `pdf.sha256` of a current passing `validation/report.json`) and that the full sheet is complete (`total_pages` equals the draft page count, not a subset). Use `full_sheet.draft_sha256` and `full_sheet.file_sha256` in `validation/preview/preview_state.json` (which remain accurate for `contact_sheet.png` even after later partial runs), or the `preview` receipt in `validation/report.json` / a fresh full `pdf_preview.py --json` receipt. Field meanings are owned by [`scripts/README.md`](../scripts/README.md). If the hash is missing or mismatched, `file_sha256` does not match the PNG on disk, or no full preview exists, run `python3 "${SKILL_DIR}/scripts/pdf_preview.py" "<project_path>" --json` without `--pages` first.
- **Partial runs are not whole-document evidence**: `pdf_preview.py --pages ...` renders only the requested pages, writes `contact_sheet.partial.png` and reports `partial: true` and `contact_sheet_current` for the full sheet. Never judge whole-document polarity, rhythm or gaps from `contact_sheet.partial.png`, and never open an un-refreshed `pages/pNNN.png` listed in `stale_files` (or recorded under a different `draft_sha256` in `preview_state.json` `page_sources`) as evidence for the current draft. When inspecting specific pages of a draft that already has a bound full preview, a partial run for that same `draft_sha256` is sufficient for those requested pages alone; otherwise re-run a full preview.
- **Vision capability**: the reviewer can see images. If the host cannot inspect images, do not issue a visual verdict; return the `pending` result defined in §5 with the preview paths for a human reviewer.
- **Intent context**: the reviewer knows the mode and style the document was authored under. Judge the document against its own intent, not against a personal preference.

## §1 Hard Rules (veto items)

A confirmed hard-rule hit blocks an `accept` verdict until it is fixed or explicitly waived by the user, subject to §3 Don't Touch. Issues already owned as blocking machine checks (see [`scripts/README.md`](../scripts/README.md)) are fixed through those checkers; visual review catches the design failures measurements miss and does not re-measure what tools enforce.

1. **Illegible text at full size** — text on an inspected full-size page cannot be read comfortably because of clipping, overlap, glyph corruption, or low contrast against its actual background (including text over images or tinted surfaces).
2. **Broken figure** — a missing or broken image placeholder, a visibly stretched or distorted image, a chart whose axes, units or series cannot be understood from the figure, or a caption that visibly contradicts what the figure shows. A missing caption by itself is never a hit (see the component and craft pointer below).
3. **Purposeless empty or hollow page** — an ordinary page left blank or nearly blank without a design purpose allowed by `executor.md` or the style. Never flag intentional `break: odd` verso blanks (listed in `validation/render.json` `blank_pages`), which are verified by the PDF checker to stay empty, or a deliberate sparse anchor allowed by §3.
4. **Wall of text** — a full page of continuous prose with no visual entry point (no heading, lead, figure, table or other component) and no stylistic reason for an unbroken text page.
5. **Cover without a focal point** — a cover that lacks one clear dominant element under [`executor.md`](./executor.md) (Visual Restraint) and the chosen style leaf. A type-led cover whose dominant element is a strong title satisfies this rule when the style supports it.
6. **Inconsistent polarity** — background polarity flips on ordinary content pages outside the structural anchors allowed by [`executor.md`](./executor.md) and the chosen style.
7. **Wrong table/chart carrier** — a table where the relationship calls for a chart, or a chart where attributes must be compared, contradicting the relationship-to-component rule in [`executor.md`](./executor.md) (§4 Figures, Tables and Components).
8. **Orphan heading** — a heading stranded at the foot of a page with its body on the next page, violating [`executor.md`](./executor.md)'s orphan-heading rule.
9. **Misaligned system** — headings, captions or rules that do not align to the same column or grid across neighbouring pages of the same kind.
10. **Style drift** — a page that ignores the chosen style leaf's rules (surface treatment, rule weight, colour roles, caption styling) without an intentional role-based reason such as a declared dark anchor.

## §2 Soft Rules (act only when clearly bad)

- **Craft rules are not restated here.** Callout stacking, figure proximity to its interpreting paragraph, caption presence, caption wording and component choice are owned by [`executor.md`](./executor.md) (Sections 2–4 and Technical Checkpoints); exact component classes and optional children belong to the machine vocabulary (`python3 "${SKILL_DIR}/scripts/pdf_project.py" components --json`, source [`vocabulary.json`](../scripts/pdfm/data/vocabulary.json); map in [`components.md`](./components.md)). Judge deviations from those owner rules, never against a stricter visual-review-only copy.
- **False-positive guard for reviewers**: never report a figure merely for lacking a figcaption — figure captions are optional in the component vocabulary and `plate` is designed without a caption frame (confirm against `pdf_project.py components --json`), and `executor.md` requires captions only where a figure or table carries evidence. Never penalize callout spacing that complies with `executor.md` either.
- **Chapter or page rhythm that feels monotonous across several consecutive pages** — several neighbouring pages repeat the exact same density and block pattern with no entry point or pacing change, beyond what the mode and style call for.
- **A closing page that adds nothing** — a trailing page that neither closes the argument nor serves a structural role of the mode.

## §3 Don't Touch

- Wording the user supplied or required verbatim.
- Facts, numbers and citations.
- The chosen mode and style, unless the user asked for a different one.
- A deliberate minimalist choice (a lot of white space on an anchor page) that the style allows, and declared structural blanks.

## §4 Iteration Protocol

1. **Iteration 0 — completeness and render sanity (not legibility)**: with a §0-bound full preview, confirm that every expected page from 1 to `total_pages` is present in the contact sheet and in `validation/preview/pages/pNNN.png`, and that each thumbnail is a normally rendered page image — not a missing tile, a corrupt image, or a failed render. Pages listed in `validation/render.json` `blank_pages` are expected to be visually blank; their being blank is not a failed render. Never try to judge body font size, text overlap, fine contrast or caption wording from contact-sheet thumbnails.
2. **Iteration 1 — contact-sheet pass plus targeted full-size pages**:
   - Use the contact sheet **only** for four things: overall background polarity, cover focal point, cross-page grid rhythm, and obvious large-gap distribution. Walk §1–§2 at that level without treating contact-sheet impressions of small text as evidence.
   - Open full-size PNGs under `validation/preview/pages/` (or freshly rendered partial pages verified current per §0) for the union of:
     - pages that looked suspicious on the contact sheet;
     - pages named by `validation/report.json` `errors` and `warnings` (by page number in the message or by `section` mapped through `build/manifest.json` and `build/page_map.json`);
     - a small set of deterministic risk-anchor pages chosen from the manifest and `page_map`: the cover (role `cover`), the table of contents (role `toc`, when present), one representative chapter start (role `chapter`), and one page carrying a large figure or data chart (for example from `manifest` figures marked large/full).
   - Typically this opens about **3–6 pages** on a clean, lightly flagged report. That range is guidance, not a quota: never withhold a report-flagged or suspicious page to stay inside 3–6, and open fewer risk anchors when the document is short or lacks a given role. Record findings; do not edit anything in this pass.
3. **Iteration 2 — one fix pass (main agent)**: the reviewer reports findings; the main agent applies accepted fixes to `content/` or `theme/` in one pass, re-runs `quick-verify` (which regenerates the full preview for the new `draft_sha256`), and opens the affected pages' full-size PNGs — plus the contact sheet for layout-level changes — to fill in `evidence.after` and confirm the fix. Never verify a typography, overlap or caption fix from thumbnails alone.
4. Stop after one fix pass. A second round needs a new request.

## §5 Output Schema

```json
{
  "status": "completed",
  "draft_sha256": "<lowercase hex sha256 of the reviewed build/draft.pdf>",
  "pages_reviewed": 5,
  "previews": {
    "contact_sheet": "validation/preview/contact_sheet.png",
    "pages_dir": "validation/preview/pages"
  },
  "findings": [
    {
      "page": 4,
      "section": "sec-10",
      "element": "the three-paragraph body block",
      "rule": "hard-4",
      "severity": "high",
      "observation": "Page 4 is three paragraphs of prose with no entry point.",
      "suggestion": "Open with the table or add a lead paragraph with the key number.",
      "evidence": {
        "before": "validation/preview/pages/p004.png",
        "after": null
      }
    }
  ],
  "verdict": "fix-then-accept"
}
```

- `draft_sha256` is the SHA-256 of the draft PDF that was visually inspected, so a later review can tell whether its verdict still describes the current draft. Set it to `null` only when no draft hash could be read.
- `pages_reviewed` counts the distinct full-size page PNGs actually inspected (not the contact sheet, and not pages only seen as thumbnails).
- `rule` identifies the rubric item (`hard-<n>` for §1 item 1–10, or a short `soft-...` slug for §2 items, naming the `executor.md` section in `observation` when the finding applies an `executor.md` craft rule). Only report craft-rule deviations that the `executor.md` owner rule actually forbids.
- `verdict` is `fix-then-accept` when hard rules or clearly bad soft rules remain, `accept` when the document can be accepted as-is under its own intent, or `pending` when `status` is `pending`.
- `status` is `completed` only when a vision-capable reviewer actually inspected the previews. Without vision, use `status: "pending"`, `verdict: "pending"`, `pages_reviewed: 0`, empty `findings` and the populated `previews` paths (plus `draft_sha256` if known). A `pending` result claims no visual acceptance. After an accepted fix, refresh `evidence.after` with the path from the regenerated full preview bound to the new `draft_sha256` instead of inventing a comparison.

## §6 Dispatch

- The reviewer reports findings to the main agent; the main agent decides and applies. A subagent reviewer never edits project files.
- Batch the review: one contact-sheet pass, then the targeted full-size page reads chosen in §4. Do not read every page image individually by default; if every page is genuinely suspect, open more.
- State the verdict and the number of findings in one line before the details.
