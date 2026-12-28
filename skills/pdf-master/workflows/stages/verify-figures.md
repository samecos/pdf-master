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
6. **Formulas** render without error and the surrounding text defines the symbols. Inline math uses `<img class="formula-inline" data-depth="…">` with `depth_pt` from the receipt; display math uses `<figure class="figure formula">` and is never numbered `"图 N"`. Formulas on dark surfaces are generated with `--on-dark` or a light `--color` role.

## Machine and Review Gates

1. Verify every generated chart against its source data with the same chart parameters and a 1 px geometry tolerance:

   ```bash
   python3 "${SKILL_DIR}/scripts/chart_svg.py" "<project_path>" --type bar \
     --data assets/charts/revenue.json --verify assets/charts/revenue.svg --json
   ```

   `chart_geometry_mismatch` blocks until the chart or the data is corrected; never edit the SVG geometry by hand to force a pass. Verification also fails (`ok: false`, exit 1) on `chart_text_clipped`, `chart_text_overlap` or `chart_text_too_small` when chart text leaves the viewBox, collides with other labels, or falls below 7 pt at the specified `--data-size` or `--target-width-mm`; fix the data, canvas size, unit/kinds options or placement rather than editing SVG text or geometry by hand. Pass the same `--unit`, `--kinds` and `--zero-baseline` options used at generation so verification checks the same effective data.
2. Inspect sourced or replaceable placements with `pdf_project.py figures "<project_path>" --json`, then run `pdf_project.py match-figures "<project_path>" --json`. Matching is offline, returns candidates and reasons, and never writes `assets/figures.json`. An existing human lock remains authoritative. Formula figures and hand-authored inline SVG diagrams without `<img>` are excluded from placement records by the builder, so they do not appear in this command's output.
3. Without a vision response, an uncertain candidate stays `deferred` / `needs_review`; it is not auto-approved. Apply an accepted proposal or manual replacement only through `figure_assets.py`, with a vision `match` or explicit human confirmation.

⛔ **BLOCKING — essential factual figures**: resolve identity, required details and usage rights before publication. If review is unavailable, request human review or use the intent's documented fallback; never substitute a plausible but unverified image.

## Receipt

State the number of figures checked, chart verification receipts, matching/review states and any correction made. A figure that cannot pass stays in the document only with an explicit limitation in the caption or the text.
