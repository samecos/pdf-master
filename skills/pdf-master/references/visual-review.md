# Visual Review Rubric

Load only for an explicit visual-review request, on a vision host, after `quick-verify` has passed. Review the contact sheet and the flagged pages; never edit the PDF.

## §0 Prerequisites

- `validation/preview/contact_sheet.png` exists and matches the current draft.
- The reviewer can see images. Without vision, say so and stop.
- The reviewer knows the mode and style the document was authored under. Judge the document against its own intent, not against a personal preference.

## §1 Hard Rules (fix every hit)

1. **Illegible text** — any text below the print floor, clipped, overlapped, or with insufficient contrast.
2. **Broken figure** — a missing image, a stretched image, a chart without labels or a caption that does not describe the figure.
3. **Empty or hollow page** — a page with no content, or a page that is 90% white with no reason.
4. **Wall of text** — a page with no visual entry point (no heading, no lead, no figure, no table) longer than one screen of continuous prose.
5. **Cover without a focal point** — a cover that is only a centred title on a blank page, with no rule, number, image or kicker.
6. **Inconsistent polarity** — a dark content page in the middle of a light document, unless it is a declared structural anchor.
7. **Table where a chart fits** — a table of more than three numeric columns that exists only to show a trend or a ranking.
8. **Orphan heading** — a heading at the end of a page with its content on the next.
9. **Misaligned system** — headings, captions or rules that do not align to the same column across neighbouring pages.
10. **Style drift** — a page that ignores the chosen style's rules (surface treatment, rule weight, caption style).

## §2 Soft Rules (act only when clearly bad)

- A chapter that opens without stating its claim.
- Two callouts in a row without prose between them.
- A figure separated from the paragraph that interprets it.
- A caption that names the figure ("图 3 收入") instead of stating what it shows.
- Decorative colour that competes with the accent.
- A closing page that adds nothing.

## §3 Don't Touch

- Wording the user supplied or required verbatim.
- Facts, numbers and citations.
- The chosen mode and style, unless the user asked for a different one.
- A deliberate minimalist choice (a lot of white space on an anchor page) that the style allows.

## §4 Iteration Protocol

1. **Iteration 0 — sanity**: confirm the contact sheet shows every page and the thumbnails are legible.
2. **Iteration 1 — review**: walk the hard rules across the contact sheet, then open pages that look suspicious. Record findings; do not fix yet.
3. **Iteration 2 — one fix pass**: apply accepted fixes to `content/` or `theme/`, re-run `quick-verify`, compare the new contact sheet.
4. Stop after one fix pass. A second round needs a new request.

## §5 Output Schema

```json
{
  "pages_reviewed": 9,
  "findings": [
    {"page": 4, "section": "sec-10", "rule": "hard-4", "severity": "high",
     "observation": "Page 4 is three paragraphs of prose with no entry point.",
     "suggestion": "Open with the table or add a lead paragraph with the key number."}
  ],
  "verdict": "accept | fix-then-accept | rework"
}
```

## §6 Dispatch

- The reviewer reports findings to the main agent; the main agent decides and applies. A subagent reviewer never edits project files.
- Batch the review: one contact-sheet pass, then targeted page reads. Do not read every page image individually.
- State the verdict and the number of findings in one line before the details.
