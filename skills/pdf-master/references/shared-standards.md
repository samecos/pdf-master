# Shared Paged-HTML Standards

The mandatory content contract for every authoring route. Machine-enforced grammar
lives in `scripts/pdfm/data/vocabulary.json` and the checkers; this file keeps the
canonical authoring form and the boundaries tools cannot judge.

**Conditional module routing**: Generate routes load this file through
[`executor.md`](./executor.md). Create Template loads
[`template-designer.md`](./template-designer.md) for tokens, CSS and shells.

**Fidelity labels**: `Native` (a real PDF feature), `Normalized` (preserved in a
simpler but editable form), `Approximate` (visually close; verify), `Out of scope`.

## 1. The Three Layers

| Layer | Owns | Never does |
|---|---|---|
| `content/` | Semantics and structure: sections, headings, prose, data, figure references. | Never carries appearance. No colours, no sizes, no inline style. |
| `theme/` | Appearance: tokens, CSS layers, section shells, fonts. | Never carries document facts. |
| `scripts/` | Deterministic steps: build, render, post-process, check, preview, publish. | Never decides editorial questions. |

`build/` is generated. Never hand-edit anything under `build/`; fix `content/` or
`theme/` and rebuild.

## 2. Canonical Authoring Form

### 2.1 Sections

- One file per section, named with a numeric prefix (`00-cover.md`, `10-chapter.md`).
  Files sort by name; `_`-prefixed files are ignored.
- Every section has exactly one level-1 title. Give it in frontmatter `title:` or as
  the first `# Title` line of a Markdown body. The shell renders it; the body must
  not contain another `#`.
- Body headings start at `##`. A level-1 heading inside a body is an error.
- Raw HTML inside a component must not contain headings at all.
- A section with no text and no figure is reported as empty.

### 2.2 Frontmatter

Closed key set; an unknown key is an error.

| Key | Values | Default |
|---|---|---|
| `title` | text | first `# ` line |
| `subtitle`, `kicker` | text | empty |
| `role` | `cover`, `toc`, `frontmatter`, `chapter`, `appendix`, `colophon`, `fullbleed` | `chapter` |
| `number` | `auto`, `none`, or explicit text | `auto` for chapter and appendix |
| `toc` | `true`, `false` | `true` for frontmatter, chapter, appendix |
| `toc_level` | 1–3 | theme `toc.depth` |
| `break` | `page`, `odd`, `none` | `page` |
| `chrome` | `default`, `none` | `none` for cover, colophon, fullbleed |
| `label` | `inherit`, `roman`, `decimal`, `none` | `inherit` |
| `id` | `^[a-z][a-z0-9-]{1,40}$` | `sec-<numeric prefix>` |
| `variant` | `default`, `dense`, `airy`, `dark`, `accent` | `default` |

### 2.3 Markdown

- CommonMark plus tables and strikethrough. Typographer and linkify are **off**: write
  the punctuation you mean, as raw Unicode (`—`, `“”`, `·`, `→`), never as HTML
  entities.
- Pipe tables are the default table form. Column alignment becomes `data-align`.
- `![alt](assets/x.png "caption")` as the only content of a paragraph becomes a
  `figure` with a caption; an image inside a text paragraph stays inline.
- Fenced code blocks wrap instead of overflowing.
- Directives: `<!-- pdfm:toc -->` inserts the generated table of contents,
  `<!-- pdfm:pagebreak -->` forces a page break, `<!-- pdfm:include name -->` reads
  `content/_partials/name.html|.md`.
- HTML comments in content pass through the build and are invisible in print.
  `pdfm:todo` markers are reported by the checker until an author removes them.

### 2.4 Components

- Use only elements, classes and data attributes registered in the vocabulary. Query
  it with `pdf_project.py components --json`; [`components.md`](./components.md)
  summarizes it.
- **No `style` attributes anywhere in content.** Appearance belongs to the theme.
  Per-instance choices are registered `data-*` attributes (`data-kind`, `data-cols`,
  `data-size`, `data-edge`, `data-align`, `data-state`, `data-emphasis`, `data-zebra`,
  `data-compact`).
- Utility classes are allowed on any element: `avoid-break`, `keep-with-next`,
  `text-left|center|right`, `nowrap`, `no-indent`, `mt-0|1|2`, `mb-0|1|2`,
  `full-width`, `align-top|middle|bottom`.

### 2.5 Text and Symbols

- Write raw Unicode directly. Escape only XML's reserved characters inside raw HTML
  (`&amp;`, `&lt;`, `&gt;`).
- Never place text in an image when it can be text. A page that is image-only is
  reported.

### 2.6 Images

- Local files only, referenced project-relative (`assets/…`). Network images are an
  error: copy the asset into `assets/` first.
- Every `<img>` needs a non-empty `alt` that says what the image shows.
- Effective resolution is checked at the rendered size: below 96 dpi is an error,
  below `figures.min_dpi` (default 150) is a warning. SVG is vector and exempt.
- Size images with `figure[data-size]` (`small`, `medium`, `large`, `full`), never
  with width or height attributes.

### 2.7 Inline SVG

- `<svg class="chart-svg" role="img" aria-label="…" viewBox="…">` or `diagram-svg`.
  `role="img"` and a non-empty `aria-label` are required.
- Text inside SVG stays real `<text>` so it remains selectable.
- No `<script>`, `<foreignObject>`, `<image>` or external references inside SVG.
- Prefer `chart_svg.py` for data charts so colours and type follow the tokens.

### 2.8 Tables

- Header cells carry `scope`; numeric columns are right-aligned (`data-align="right"`
  or class `num`).
- Long tables may split across pages; the header row repeats. A row never splits.
- A table that does not fit the column width is an error: shorten labels, reduce
  columns or use `data-compact`.

## 3. Globally Forbidden in Content

`script`, `iframe`, `object`, `embed`, `video`, `audio`, `canvas`, `form` controls,
`style`, `link`, `meta`, `details`, `summary`, `template`, `picture`, `section`,
`article`, `header`, `footer`, `main`, event attributes, `style` attributes, `srcset`,
`hidden`, `contenteditable`, `width`/`height` on images, `id` values starting with
`pdfm-`, and any `data-pdfm-*` attribute (reserved for the builder).

## 4. Theme Rules

- `theme/theme.json` is the only place for literal colours, sizes and geometry. CSS
  layers reference `var(--…)` and contain no hex colours, no `@import` and no network
  references.
- A project may add `theme/overrides.css` for a genuinely local need. Everything a
  second document would reuse belongs in a template workspace instead.
- Fonts: static families only. A variable font renders as Type 3 outlines and the
  checker warns.
- Running chrome and page labels are token-driven. Page-label prefixes must be ASCII.

## 5. Page Physics

- Every section starts on a new page unless `break: none`. `break: odd` inserts a
  blank verso page when needed; that blank page is intentional.
- Headings never end a page. Paragraphs keep `orphans: 2` / `widows: 2`. Figures,
  callouts, KPI rows, columns, grids, cards and code blocks never split.
- The running header and footer are drawn after rendering from `running.*` tokens;
  sections with `chrome: none` show neither.
- Cover and full-bleed sections use zero-margin named pages; their content manages
  its own padding.

## 6. Fail-Closed Authoring

The builder records contract issues; `pdf_check.py` blocks on them. A document is
publishable only when the latest report has zero errors. Warnings never block, but a
warning caused by the document's own tokens or content must be fixed or explained.
