# Visual Styles — Index

A style is a reusable visual direction: type scale, colour roles, surface temperament and one recurring motif. Each id below has a workspace under `templates/styles/<id>/` (tokens and `style.css`) and a leaf file with prompt-side guidance.

| Id | Identity | Use when |
|---|---|---|
| `standard` | Quiet corporate long-form: Song-style body, sans headings, one blue accent, hairline rules | Evaluation reports, proposals, whitepapers with no stated visual direction |
| `editorial` | Magazine long-form: serif display, drop caps, large pull quotes, warm accent | Narrative reports, essays, annual reviews |
| `swiss-minimal` | Grid, sans type, heavy black rules, one signal colour, generous white space | Design-led briefings, product overviews |
| `technical-deepdive` | Dense and scannable: monospace labels, tinted panels, compact tables | Engineering docs, architecture notes, API guides |
| `consulting-decision` | Decision memo: conclusion in the subtitle, heavy rules, strong tables | Board memos, investment papers, recommendations |
| `academic` | Scholarly: Song body with open leading, bold sans headings, sober black and grey, formal figures | Papers, theses, research reports |

## 1. How to Choose

1. Read the table and shortlist ids whose identity fits the material and the reader.
2. Open only those leaf files. Never read all leaves and never glob the directory.
3. Choose **one lead style** when doing free design. If a second style helps, keep its role as local treatment borrowing only, as defined by [`executor.md`](../executor.md) §2.4.
4. What to do with a style phrase or id from the user (vague brief cue vs named built-in preset id resolved through `list --json` to an exact root and installed vs custom brief) is owned by [`routing.md`](../../workflows/routing.md) §6. Always pass an exact root — never a bare id — to `apply`.

## 2. Anti-Homogenization

Before committing, state one sentence that names this document's positive visual identity: ground polarity, type voice, colour roles, surface temperament, motif. If the sentence could describe any of the six styles, the choice is not yet real — pick again or define the identity in tokens.

## 3. Subject-Derived Check

Ask what shape the subject suggests: a regulation reads as a grid, a market shift as a slope, a mechanism as a flow. Let the motif echo that shape (rule weight, number treatment, figure framing). Do not force a motif that belongs to another subject.

## 4. Applying a Style

Branch selection and timing are owned by [`routing.md`](../../workflows/routing.md) §6; execution steps live in [`apply-template-workspace.md`](../../workflows/stages/apply-template-workspace.md).

- **Workspace installed**: `apply --style "<root>"` (with `<root>` taken from `list --json`) installs that style's tokens into `theme/theme.json` and its motif CSS into `theme/style.css`, delivering the full preset look (for example the oversized chapter numeral, heavy header rule and full-width cover bar of `swiss-minimal`). Read the workspace `README.md` and treat `applied_layers` fixed tokens and installed files as fixed. The style constrains appearance only; geometry, numbering and chrome stay with the layout, deck, brand and `theme.json` `numbering` tokens.
- **Free design (leaf guidance only)**: read only the chosen leaf, decide in active context and set tokens in `theme/theme.json` when the look needs tokens. Leaf prose expresses craft intent for free design and supplements an installed workspace; token values live in `style.json` / `theme/theme.json`, never as numbers copied out of leaf prose.
