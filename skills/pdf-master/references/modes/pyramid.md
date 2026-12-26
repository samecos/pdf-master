# pyramid — Conclusion-First Argument

## Intent

A pyramid document puts the answer first: the executive summary carries the conclusion, chapters hold the supporting arguments in descending importance, and appendices the evidence. It optimises for a reader who acts on page one and tests the reasoning only in the body, and refuses buried conclusions and suspense.

## Reader and use

Decision-makers and senior reviewers who read the summary first, perhaps only it, then jump to the argument they doubt. Afterwards they can state the answer, list its arguments in order and name the proof for each.

## Structure

- `cover` — subject and document type.
- `toc` — generated from roles; never hand-written.
- `frontmatter` — the executive summary: the answer in its first paragraph, then three to five supporting arguments, one sentence each.
- `chapter` × N — one supporting argument each, ordered by weight not process; later chapters cover qualification, risk and next steps.
- `appendix` × M — methodology, raw tables and data that prove a claim without advancing it.
- `colophon` — provenance and publication notes.

## Section rhythm

The summary is an anchor page: short, plain, load-bearing. Chapters run dense — one `table`, `chart` or `figure` per argument, a `kpi-row` where two to four numbers decide, a `callout` with `data-kind="key"` only for an unmissable conclusion. End each chapter on its consequence or a bridge to the next claim; keep supporting `sidebar`, `note` and data rows in the appendix.

## Openers and closers

The first page makes the answer visible; the last lands the consequence or the ask. Appendices never introduce a claim, and the ending resolves what the summary raised.

## Do

- Put the answer in the summary's first paragraph, before any background.
- Make every chapter title a claim, not a topic label.
- Open each chapter with its conclusion; use the `subtitle` for the question it answers.
- Order chapters by importance of argument, not order of work.
- Keep the summary and chapter openers enough to reconstruct the argument; move supporting proof to an appendix.

## Do not

- Do not open with background, scope or boilerplate.
- Do not save the recommendation for the final chapter.
- Do not add a chapter that only lists facts.
- Do not put a new argument in an appendix or the colophon.

## Pairs with

`consulting-decision`, `standard`, `academic`; a complementary `technical-deepdive` may cover a data appendix.
