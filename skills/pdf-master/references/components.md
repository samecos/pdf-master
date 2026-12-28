# Component Vocabulary

The vocabulary is closed and machine-enforced. This page is a map; the exact
markup, allowed attributes and examples come from the tool so they never drift:

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" components --json
```

`--json` returns every component (`element`, `class`, `purpose`, `children`,
`example`), the utility classes and the allowed element names.

## Component map

| Component | Element and class | Use it for |
|---|---|---|
| `callout` | `div.callout[data-kind]` | A conclusion, warning, risk, tip or note that must not be missed. `data-kind`: `info`, `note`, `tip`, `warn`, `risk`, `key`, `quote`. |
| `kpi-row` | `div.kpi-row[data-cols]` | Two to four headline numbers. Children: `div.kpi` with `p.kpi-value`, `p.kpi-label`, optional `p.kpi-delta`. |
| `columns` | `div.columns[data-cols]` | Short side-by-side blocks. Children: `div.col`. Atomic; never splits. |
| `grid` | `div.grid[data-cols]` | A grid of cells holding cards or panels. Children: `div.cell`. |
| `card` | `div.card[data-emphasis]` | A bounded surface for one grouped idea. `data-emphasis`: `default`, `accent`, `muted`. |
| `panel` | `div.panel` | A tinted block for supplementary detail without a border. |
| `sidebar` | `aside.sidebar` | A side note that supports but does not advance the argument. |
| `timeline` | `div.timeline` | Ordered milestones. Children: `div.timeline-item[data-state]` (`done`, `current`, `upcoming`). |
| `figure` | `figure.figure[data-size]` | An image, chart or plate with an optional caption. `data-size`: `small`, `medium`, `large`, `full`. |
| `chart` | `figure.figure.chart` | A vector chart: an SVG file from `chart_svg.py` or inline `svg.chart-svg`. |
| `formula` | `figure.figure.formula` | A display math formula from `formula_svg.py`; never auto-numbered as `"图 N"` and never matched as a photo. Inline math uses `<img class="formula-inline" data-depth="…">` in prose. |
| `bleed` | `figure.figure.bleed[data-edge]` | An image reaching one or more page edges. `data-edge`: `left`, `right`, `top`, `bottom`, `all`. |
| `plate` | `figure.figure.plate` | A full-column illustration without a caption frame. |
| `quote` | `blockquote.quote` | An attributed quotation; Markdown `>` produces it. Add `cite` for the source. |
| `pull` | `blockquote.pull` | A pull quote that enlarges one sentence. |
| `steps` | `ol.steps` | A numbered procedure. |
| `checklist` | `ul.checklist` | A verification list. |
| `defs` | `dl.defs` | Terms and abbreviations. |
| `signature` | `div.signature` | A signature or approval block. Children: `div.signature-line`, `p.signature-label`. |
| `meta-row` | `div.meta-row` | Label/value rows on covers and colophons. Children: `div.meta-item` with `span.label`, `span.value`. |
| `tag` | `span.tag[data-kind]` | An inline status tag. `data-kind`: `default`, `accent`, `warn`, `ok`, `muted`. |
| `note` | `p.note` | Small-print remarks and caveats. |
| `source` | `p.source` | A source line under a figure or table. |
| `page-break` | `div.page-break` | A forced page break. `<!-- pdfm:pagebreak -->` is equivalent. |
| `keep` | `div.keep` | Keep a block on one page. |
| `table` | `table.table` | A data table. Markdown pipe tables are preferred; raw tables add `data-zebra`, `data-compact` and per-cell `data-align`. |
| `code` | `pre.code` | A fenced code block; long lines wrap. |

## Rules that apply to every component

- **No inline style.** Per-instance choices are the registered `data-*` attributes.
- **No headings inside components.** Use Markdown `##` and `###` at the section level.
- **Atomic blocks stay short.** `columns`, `grid`, `kpi-row`, `callout`, `card`,
  `panel`, `sidebar`, `figure` and `pre.code` never split across pages.
- **Images need `alt`; inline SVG needs `role="img"` and `aria-label`.**
- **Utility classes** work on any element: `avoid-break`, `keep-with-next`,
  `text-left|center|right`, `nowrap`, `no-indent`, `mt-0|1|2`, `mb-0|1|2`,
  `full-width`, `align-top|middle|bottom`.

## Choosing well

| The reader needs | Use |
|---|---|
| One number that matters | `kpi-row` with one or two KPIs, or a sentence |
| A comparison of several attributes | `table` |
| A trend, ranking or composition | `chart` |
| A sequence over time | `timeline` |
| A procedure to follow | `steps` |
| A conclusion to remember | `callout[data-kind="key"]` or `pull` |
| A caveat that must stay visible | `note` or `callout[data-kind="warn"]` |
| Parallel short blocks | `columns` or `grid` |

If none fits, write prose. A new component is a template-layer decision, not a
content decision.
