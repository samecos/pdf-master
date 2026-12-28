# Executor — Figures

Load when the document needs a data chart, a formula, a sourced image or a diagram. Figures must stay vector where possible, follow the tokens and carry a caption that says what the reader should see.

## 1. Choose the Carrier by Relationship

| The reader needs to see | Carrier | Tool |
|---|---|---|
| A trend over time | Line or area chart | `chart_svg.py --type line` / `area` |
| A ranking | Horizontal bar | `chart_svg.py --type hbar` |
| A comparison of a few items | Bar chart | `chart_svg.py --type bar` |
| A composition that adds to a whole | Stacked bar, or donut for a few slices | `stacked-bar` / `donut` |
| A bridge between two values | Waterfall | `chart_svg.py --type waterfall` |
| A relationship between two variables | Scatter | `chart_svg.py --type scatter` |
| Two to four headline numbers | `kpi-row` | content component |
| Exact values across many attributes | Table | Markdown pipe table |
| A formula | Vector math | `formula_svg.py` |
| A mechanism, flow or structure | Inline SVG diagram | hand-authored `svg.diagram-svg` |
| A real object, place or person | Photo | sourced image in `assets/` |

A table beats a chart when the reader needs exact numbers. A chart beats a table when the reader needs the shape.

## 2. Charts

```bash
python3 "${SKILL_DIR}/scripts/chart_svg.py" "<project_path>" --type bar \
  --data assets/charts/revenue.json --title "季度收入" --value-labels \
  --out assets/charts/revenue.svg --json
python3 "${SKILL_DIR}/scripts/chart_svg.py" "<project_path>" --type bar \
  --data assets/charts/revenue.json --title "季度收入" --value-labels \
  --verify assets/charts/revenue.svg --json
```

The read-only `--verify` pass checks the drawn geometry against the data within 1 rendered pixel. A `chart_geometry_mismatch` must be fixed in the data or generator inputs, never by editing the SVG paths or labels by hand.

Data file (bar, hbar, stacked-bar, line, area):

```json
{"categories": ["Q1", "Q2", "Q3", "Q4"],
 "series": [{"name": "收入", "values": [120, 150, 170, 210]},
            {"name": "成本", "values": [80, 90, 100, 120]}]}
```

Donut uses `{"labels": [...], "values": [...]}`; scatter uses `{"series": [{"name": "...", "points": [[x, y], ...]}]}`; waterfall uses `{"categories": [...], "values": [...]}`.

Rules:

- At most 12 categories for bar-like charts and 8 slices for a donut. If there are more, group the tail into "其他" or use a table.
- Values must be finite and lengths must match; the tool refuses otherwise.
- Colours, fonts and sizes come from the project tokens; never restyle the SVG by hand.
- Keep the data file beside the chart so a later reviewer can check the numbers.
- Reference the result as a figure:

```html
<figure class="figure chart" data-figure-id="revenue-by-quarter" data-size="large">
<img src="assets/charts/revenue.svg" alt="四个季度的收入与成本柱状图，收入逐季上升">
<figcaption>收入逐季上升，第四季度成本增幅低于收入</figcaption>
</figure>
```

## 3. Formulas

```bash
python3 "${SKILL_DIR}/scripts/formula_svg.py" "<project_path>" --latex "E = mc^2" --json
```

The result is vector paths, not selectable text — a documented boundary. Default font size follows the theme body size and serif bodies use a serif math fontset automatically; default files are content-addressed `<slug>-<sha8>.svg` under `assets/formulas/` so two formulas never overwrite each other. Full flags, defaults and receipt fields live in [`scripts/README.md`](../scripts/README.md#figures); the canonical markup contract is in [`shared-standards.md`](./shared-standards.md#28-formulas) §2.8.

- Inline: embed `<img class="formula-inline" data-depth="<depth_pt>" src="…" alt="<expression>">` inside the prose `<p>` using `depth_pt` from the JSON receipt. Never put `vertical-align` or `style=` on the `<p>`.
- Display: use `<figure class="figure formula">` (add `text-center` to centre). Display formulas are not numbered `"图 N"` and are excluded from `figures` / `match-figures` placement lists — do not give them `data-figure-id` for retrieval or try to replace them through `figure_assets.py`.
- Dark backgrounds: when the formula sits on a `variant: dark` section or another dark surface, generate it with `--on-dark` (or `--color` with a light theme role). Formulas loaded through `<img>` do not inherit page `currentColor`; default dark ink is invisible on dark backgrounds.
- Define every symbol in the surrounding prose. If the expression cannot be parsed, the tool fails with `formula_unsupported`; rewrite the expression rather than substituting an image of a formula. Simple Greek letters or operators that read naturally as text can stay Unicode text.

## 4. Diagrams

Hand-author inline SVG for mechanisms and flows:

- `<svg class="diagram-svg" role="img" aria-label="…" viewBox="0 0 W H">` with real `<text>` labels.
- A small number of shapes; one visual direction (left-to-right or top-to-bottom); no decoration that is not a label.
- Colour inline SVG with `currentColor` or `var(--color-*)` token variables and follow the inline SVG colour and reference contract in [shared-standards.md](shared-standards.md#27-inline-svg) §2.7 — never lift literal hex values out of `chart_svg.py`. `currentColor` and token variables resolve inline and adapt to dark-variant sections. For a diagram driven by data, generate it with `chart_svg.py` rather than hand-authoring shapes.
- Keep labels outside shapes where possible so nothing depends on text measurement.

## 5. Placement Identity, Matching and Locks

Give every sourced, generated or replaceable `<figure>` a stable `data-figure-id` that does not depend on its page or filename. The builder otherwise derives `<section-id>-fig-<ordinal>`; two placements of the same file still have different ids and independent bindings.

Formula figures (`figure.formula`) and hand-authored inline SVG diagram figures that contain no `<img>` are not replaceable placements: the builder leaves them out of figure placement records, so `pdf_project.py figures`, `match-figures` and `figure_assets.py` skip them.

Choose the selection rule by intent:

| Intent | Required evidence | Fallback when unresolved |
|---|---|---|
| `factual` | Correct identity, version, viewpoint, provenance and visible required details | Request evidence or omit an optional figure; never use a synthetic scene as documentation |
| `data` | `chart_svg.py` output verified against the source data | A verified table |
| `procedure` | Matching version, complete ordered steps and truthful controls or arrows | Flag missing steps; never invent controls |
| `concept` | Permitted illustration with recorded generated provenance and the document palette | Typography or a simple diagram |

Inspect placements and rank local candidates:

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" figures "<project_path>" --json
python3 "${SKILL_DIR}/scripts/pdf_project.py" match-figures "<project_path>" --json
```

Matching is offline and never writes `assets/figures.json`. It prefers a human lock, then user originals and extracted source images, then approved local collections; external search and generation require their separate project choices. Contradictions, unknown external rights and insufficient resolution are rejected before ranking. An uncertain required choice stays `deferred` / `needs_review` until a vision `match` or explicit human confirmation.

Only `figure_assets.py` writes `assets/figures.json`. Use its `replace`, `candidate`, `crop`, `lock`, `unlock` and `undo` actions for a reviewed side-by-side change; each apply creates a new revision, rebuilds the draft and preserves history. Never hand-edit the binding record.

## 6. Images

- Save into `assets/` at a size that renders at **150 dpi or more** at the displayed width: a full-column image (about 170 mm wide) needs at least 1000 px; a half-column image at least 500 px.
- `alt` says what the image shows; the caption says what the reader should notice.
- Record the source of an external image in a `p.source` line and keep the licence note in `analysis/`.
- Crop and resize with an image tool before placing; never stretch with attributes.
- A screenshot of text is a defect: transcribe the text.

## 7. Before Verification

Run [`verify-figures`](../workflows/stages/verify-figures.md): the numbers in the prose must match the data, labels and units must be present, and every figure needs alt text and, when it carries evidence, a caption and a source.
