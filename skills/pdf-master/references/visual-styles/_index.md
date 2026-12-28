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
3. Choose **one lead style**. Add **at most one complementary style** with a distinct job (for example `editorial` for the cover and chapter openers, `technical-deepdive` for an appendix). A third only for a genuinely separate task.
4. A bare style word from the user ("make it executive") is a brief cue, not a template selection. It never resolves to a workspace path.

## 2. Anti-Homogenization

Before committing, write one sentence that names this document's positive visual identity: ground polarity, type voice, colour roles, surface temperament, motif. If the sentence could describe any of the six styles, the choice is not yet real — pick again or define the identity in tokens.

## 3. Subject-Derived Check

Ask what shape the subject suggests: a regulation reads as a grid, a market shift as a slope, a mechanism as a flow. Let the motif echo that shape (rule weight, number treatment, figure framing). Do not force a motif that belongs to another subject.

## 4. Applying a Style

Free design: decide in active context and, when the look needs to be repeatable, set tokens in `theme/theme.json`. Exact workspace root supplied by the user: apply it with `template_tool.py apply --style "<root>"`. The style constrains appearance only; geometry, numbering and chrome stay with the layout, deck and brand.
