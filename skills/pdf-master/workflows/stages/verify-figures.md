---
description: Quality gate for data charts, generated figures and formulas before verification.
---

# Verify Figures Stage

> Runs before `quick-verify` whenever the document contains data charts, generated figures or formulas. It checks meaning; the checkers handle pixels.

## When to Run

- Quick Mode §4 or Guided Mode Step 7, when `content/` references an SVG from `chart_svg.py` / `formula_svg.py`, an inline data chart, or a figure built from numbers.
- Not for decorative photos or logos.

## Checklist

For each figure, confirm and fix in one pass:

1. **Data agrees with the prose.** Every number the text quotes about the figure appears in the figure's data file, and vice versa for headline values. Open the chart's `--data` JSON and compare.
2. **The figure answers one question.** The caption states what the reader should see. If the figure repeats the paragraph above it without adding a relationship, replace it with prose or a table.
3. **Labels are readable and complete**: axis or category labels, units, a legend when more than one series, and a source line (`p.source`) when the data is not the author's own.
4. **Accessibility**: `role="img"` and a non-empty `aria-label` on inline SVG; non-empty `alt` on images.
5. **Vector where possible**: charts are SVG from `chart_svg.py`; a raster screenshot of a chart is a defect unless no data exists.
6. **Formulas** render without error and the surrounding text defines the symbols.

## Receipt

State the number of figures checked and any correction made. A figure that cannot pass stays in the document only with an explicit limitation in the caption or the text.
