# briefing — Decision Briefing

## Intent

A briefing is a decision memo — situation, complication, options, recommendation — readable before a meeting. It optimises for one decision by one reader and ends on a clear recommendation. It refuses several decisions in one document, background essays and surveys that never recommend.

## Reader and use

A decision-maker reading alone or in a meeting, often on short notice and only the opening section. Afterwards they can state the decision, compare options on one set of criteria, name the recommendation's cost and risk, and know what would change it.

## Structure

- `cover` — subject, the decision, and the date it serves.
- `toc` — omit on briefings of a few pages (`toc: false`); keep only when the briefing needs it.
- `frontmatter` — the decision page: the recommendation first, the decision asked for, timing, and the cost of not deciding.
- `chapter` — situation, complication, options and recommendation, one chapter each.
- `appendix` — supporting data, assumptions and method.
- `colophon` — provenance and publication notes.

## Section rhythm

Pages are dense and clipped. The options chapter carries the one comparison `table`: a row per option, a column per criterion, including "do nothing" when real. Use `kpi-row` only when two to four numbers settle the case, a `callout` with `data-kind="key"` for the recommendation and one with `data-kind="risk"` for the decisive risk, and `source` under externally sourced tables.

## Openers and closers

The cover names the decision; the decision page opens with the recommendation. The final chapter closes on the ask, the cost of delay and what would change the recommendation; the appendix proves it.

## Do

- Name the one decision in the title or `subtitle`.
- Put the recommendation in the first paragraph of the decision page.
- Compare options in one `table` against shared criteria and recommend one.
- State the recommendation's main risk and what would change it.
- Put evidence that does not change the choice in the appendix.

## Do not

- Do not add an executive summary that repeats the decision page.
- Do not close on a neutral summary instead of a recommendation.
- Do not raise a second decision in the recommendation chapter.
- Do not weigh options in prose when a `table` compares them faster.

## Pairs with

`consulting-decision`, `standard`, `swiss-minimal`; a complementary `technical-deepdive` may carry a data appendix.
