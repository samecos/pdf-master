# showcase — Visual Showcase

## Intent

A showcase is visual-led: large numbers, images and short captions with minimal prose. It optimises for impression and scanning — highlights, product overviews, portfolios — so the subject registers in one pass. It refuses long prose, dense tables and claims no figure or source supports.

## Reader and use

A reader flicking through rather than studying — a prospective customer, reviewer, visitor or hiring panel — often seeing only one or two pages. Afterwards they can state the headline fact, describe what is shown and remember the offer or work.

## Structure

- `cover` — the name, one image or one sourced number.
- `toc` — optional; set `toc: false` on short showcases that read as a sequence.
- `frontmatter` — optional "at a glance" page: one positioning sentence and a headline `kpi-row`.
- `chapter` × N — one theme, product, project or plate each, led by a single element.
- `appendix` — data notes, specifications, sources and method, only when figures need proof.
- `colophon` — credits, contact and provenance.

## Section rhythm

Default to airy pages: one idea per page, anchored by a `figure` (`data-size="large"` or `data-size="full"`), a `kpi-row` or a `pull` sentence, then a short paragraph and a caption stating what to notice. Put a `source` line under every sourced number or image. Use `columns` or `grid` for parallel highlights and `tag` for short status labels. Never run two paragraphs without a visual or component.

## Openers and closers

The first page shows the one thing to notice — the product, the result, the place — before prose. The last page closes with one statement and the next step, then the colophon, never on a table.

## Do

- Give each chapter one subject and one dominant element.
- Write every `kpi-row` with two to four numbers, each labelled with what it measures.
- Caption every image with what the reader should notice, not its name.
- Add a `source` line under every number, chart or image not from the document.
- Keep body prose to one or two sentences a page.

## Do not

- Do not carry an argument in prose; choose `pyramid` or `briefing`.
- Do not place dense tables or a many-series `chart` on an anchor page; move them to the appendix.
- Do not use an image or number that no `source` supports.
- Do not repeat one layout page after page; vary the anchor element.

## Pairs with

`editorial`, `swiss-minimal`; a complementary `standard` may carry the appendix.
