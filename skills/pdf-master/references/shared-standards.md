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
  `role="img"` and a non-empty `aria-label` are required. `vocabulary.json` and
  `pdf_project.py components --json` are the exact allowed class and attribute list.
- Text inside SVG stays real `<text>` so it remains selectable.
- Colour shapes and strokes with `currentColor` (inherits the surrounding text
  colour, including dark-variant sections) or `var(--color-*)` token variables via
  presentation attributes (`fill`, `stroke`, `color`, `fill-opacity`,
  `stroke-width` on `<svg>` or its children). Do not write literal hex colours or
  `style=` attributes inside `<svg>`; appearance belongs to theme tokens.
- Never place `<script>`, `<style>`, `<foreignObject>`, `<image>` or `<iframe>`
  inside `<svg>`, and never use SMIL animation/mutation tags (`<set>`, `<animate>`
  and related elements): an inline `<style>` is a document-level stylesheet, not
  scoped to the SVG. Event attributes (`on*`) and `style=` are forbidden on every
  SVG element.
- `href` / `xlink:href` and `url(...)` references inside inline SVG may only
  reference local `#id` fragments (such as `<use href="#shape-id">` or
  `fill="url(#grad-id)">`); external URLs, network `url(...)` and `xml:base` are
  errors.
- Prefer `chart_svg.py` for data charts so colours and type follow the tokens.
  Formula SVG files produced by `formula_svg.py` are placed with `<img>` (see §2.8),
  not pasted as inline `<svg>`.

### 2.8 Formulas

- Generate math with `formula_svg.py` (vector path outlines, not selectable text;
  see `scripts/README.md` §Figures for flags, defaults and receipt keys). Define
  every symbol in the surrounding prose or the formula caption, and give the
  `<img>` an `alt` that states the expression.
- Inline math inside a sentence uses
  `<img class="formula-inline" data-depth="<depth_pt>" src="assets/formulas/<slug>-<sha8>.svg" alt="…">`
  directly inside its `<p>` with `depth_pt` taken from the tool receipt. Never put
  `vertical-align` or `style=` on the `<p>`.
- Display math uses `<figure class="figure formula">` containing `<img>` and an
  optional `<figcaption>` explaining what the formula expresses. Add `text-center`
  on the `<figure>` to centre it. Formula figures are never numbered as `"图 N"` /
  `"Figure N"` and are never matched against stock or photo collections.
- For formulas placed on a dark surface (`variant: dark` section or a dark panel),
  generate with `--on-dark` (or `--color` with a light token role) so the glyphs
  are baked in a light colour; `<img>`-referenced SVG cannot inherit page
  `currentColor`.
- Keep single Greek letters or simple symbols as raw Unicode text in prose when
  they are ordinary characters; reserve `formula_svg.py` for real math notation
  such as fractions, roots, sums, integrals and multi-symbol relations.

### 2.9 Tables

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
  layers reference `var(--…)` and contain no hex colours, no `@import`, no `@page`
  rules and no network references (`@page` rules come from `page.*` tokens).
- Who may write each `theme/` file — and what `template_tool.py apply` replaces on
  re-apply — is owned by
  [`artifact-ownership.md`](./artifact-ownership.md). Agent-written local CSS goes
  in `theme/overrides.css`; reusable visual systems belong to
  [Create Template](../workflows/create-template.md).
- A project may add `theme/overrides.css` for a project-specific need (local to this
  document rather than reusable across documents). Its cascade position after the
  other theme layers is defined in [`template-designer.md`](./template-designer.md)
  §2. `overrides.css` must also use `var(--…)` only (no hex, `@import` or `@page`).
- Before writing any theme CSS, run `python3 "${SKILL_DIR}/scripts/pdf_project.py"
  theme-spec "<project>" --json` (read-only; receipt contract in `scripts/README.md`)
  to get the actual projected `css_variables` names and values and current shell
  class hooks; never guess `--*` names from token JSON keys.
- The builder emits each section wrapper as `<section class="section
  section--<role>" data-role="…" data-chrome="…" data-variant="…" data-break="…">`.
  Theme CSS may use `data-role`, `data-chrome`, `data-variant`, `data-break` or
  `.section--<role>` for local scoping, never the positional `data-pdfm-section`
  index (section order changes).
- Fonts: static families only. A variable font renders as Type 3 outlines and the
  checker warns. Inline `<strong>`/`<b>` text uses `--font-strong` (a static bold CJK
  sans stack); `--font-body`, `--font-heading` and `--font-strong` are prefixed by a
  generated `"Pdfm Punct"` family that routes Chinese punctuation through
  `unicode-range` to installed static CJK faces when available — do not redefine
  that family in theme CSS. Never request `font-weight` >= 600 on SimSun/NSimSun
  (prints at regular stroke weight, `cjk_bold_ineffective` warning) or on KaiTi /
  STZhongsong / variable `Noto Serif SC` / `Noto Sans SC` (Type 3 outlines).
- Custom font files live in `theme/fonts/`. In theme CSS reference them only with
  project-root-relative `url("theme/fonts/<file>.ttf")` or
  `url("theme/fonts/<file>.otf")` (in `@font-face` `src` or other properties) — no
  `data:` URLs (`external_resource` error), no `../` or absolute paths, no query or
  `#` suffixes, and no network URLs. The builder rewrites `url("theme/fonts/…")` to
  `url("../theme/fonts/…")` inside `build/` and also emits static non-variable
  `@font-face` rules for `.ttf`/`.otf` files in `theme/fonts/` that fontTools can parse
  (unreadable files, `.ttc` collections and `fvar` fonts are skipped; author
  `@font-face` rules in theme layers come later and override generated ones). Prefer
  TrueType `.ttf` for body/heading text: on Chromium a CFF `.otf` loaded via
  `@font-face` renders as Type 3 outlines (`font_type3` warning). For running chrome,
  `running.font` is still matched separately by `theme/fonts/` file stem.
- Running chrome and page labels are token-driven. `running.color` must reach 4.5:1
  against both `color.surface` and effective `color.surface_alt`. `page_labels`
  entries support only `role`, `style` and optional `start` (integer >= 1); Generate
  labels have no `prefix` key (`prefix` exists only in `pdf_edit.py labels`).

## 5. Page Physics

- Every section starts on a new page unless `break: none`. Physical odd pages
  (`1, 3, …`) are recto pages and physical even pages (`2, 4, …`) are verso pages.
  `break: odd` starts a section on a physical recto page by having the machine
  insert a blank verso page when needed; that blank page carries no running
  header/footer and hides its page label while the numbering count advances.
- Headings never end a page. Paragraphs keep `orphans: 2` / `widows: 2`. Figures,
  callouts, KPI rows, columns, grids, cards and code blocks never split.
- The running header and footer are drawn after rendering from `running.*` tokens
  inside the page's effective margins (including any binding `page.gutter` on the
  physical spine side, matching `@page :left`/`:right`, with `mirror` swapping
  left/right slots on even physical pages). On a page shared by `break: none`
  sections, at most one chrome is drawn, owned by the section of the page's first
  body block; `chrome: none` omits running chrome only when every section on the
  page sets `chrome: none` (as cover, colophon and full-bleed roles do by default).
- `label: none` counts pages but hides both the page label and the printed page
  number; it does not reset the active numbering sequence, so returning to
  `label: inherit` resumes continuous numbering without repeating labels. Only an
  explicit `label: roman` or `label: decimal` or a new matching `page_labels` role
  starts a new numbered sequence at its `start`. Headings in `content/` start at
  `h2` below the section's single `h1` and never skip a level (`h2` → `h3`).
- PDF bookmarks cover headings within `outline.depth` outside
  `outline.exclude_roles`, keep a hierarchy without skipped levels and land on
  the heading's first line on its resolved page, never a fixed page offset.
- Cover and full-bleed sections use zero-margin named pages; their content manages
  its own padding, and content on these pages must still stay inside the physical sheet.

## 6. Fail-Closed Authoring

The builder records contract issues; `pdf_check.py` blocks on them. A document is
publishable only when the latest report has zero errors. Warnings never block, but a
warning caused by the document's own tokens or content must be fixed or explained.
