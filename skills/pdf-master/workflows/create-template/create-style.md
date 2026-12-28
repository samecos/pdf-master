---
description: Create Template child for a reusable visual direction — tokens and component styling without identity or geometry.
---

# Create Style

> Owns how a document looks within the token system. A style never carries identity and never fixes page geometry.

## Input

The confirmed brief from [`create-template`](../create-template.md) Step 3 and the references it names.

## Produce

`style.json` (`pdf-master-style/1`):

- `id`, `name`, `summary`, `version`, `tags`, `best_for`, `avoid`.
- `tokens.typography`: body (family, size, line height, align), heading (family, weight), mono, and the scale `h1`–`h4`, `small`, `caption`, `kicker`, `lead`, `cover`.
- `tokens.color`: the role palette.
- `tokens.spacing`: `unit`, `paragraph`, `block`, `section`.
- `tokens.cover`: `background`, `ink`, `pad_x`, `pad_y`.

`style.css`: token-variable rules over the existing base and component selectors (see [`template-designer.md`](../../references/template-designer.md)). No hex colours, no `@import`, no network references.

`README.md`: 身份 / 适用 / 应该 / 避免.

## Rules

- **One identity.** State ground polarity, type voice, colour roles, surface temperament and one recurring motif. A style that describes itself as "clean and professional" has no identity.
- **Measured, not assumed.** Body size 9.5–12 pt, caption at least 8 pt, `h1` at least 1.8 times body, line height 1.4–2.0; craft target of text roles at 4.5:1 against `surface` and `surface_alt` (checked with `pdfm.tokens.contrast_ratio`); `on_accent` at 4.5:1 against `accent` is also enforced by `tokens.validate` (`theme_invalid`, documented in `scripts/README.md` §Theme Tokens and Fonts). Craft size ranges stay prompt-level guidance, not token validation.
- **Static fonts**, generic family last.
- **Geometry stays out.** No `page`, `numbering`, `page_labels`, `running`, `toc` or `outline` tokens.
- Restyle only registered classes. If the look needs a new component, record the gap for the maintainer instead of inventing a class.

## Validate and prove

`template_tool.py validate "<root>" --kind style --json`, then the prototype round with a document that uses a callout, a KPI row, a table, a figure, a pull quote and a steps list. Read the contact sheet: the style must change the document's character without breaking a single check.
