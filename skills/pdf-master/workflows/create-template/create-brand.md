---
description: Create Template child for identity truth — colours, type families, logo and the legal line.
---

# Create Brand

> Owns identity only. A brand never decides geometry, numbering or component styling.

## Input

The confirmed brief from [`create-template`](../create-template.md) Step 3 and the references it names.

## Produce

`brand.json` (`pdf-master-brand/1`):

- `id`, `name`, `summary` (Chinese catalog text), `version`, `tags`.
- `tokens.color`: the identity palette mapped to roles — `ink`, `ink_muted`, `accent`, `accent_2`, `surface`, `surface_alt`, `rule`, `link`, `on_accent`, `warn`, `risk`, `ok`. Derive `ink_muted` and `rule` from the identity when the brand does not state them.
- `tokens.typography`: the families and sizes that carry the identity (body, heading, mono, scale). Static families only.
- `running`: the legal or confidentiality line and any fixed chrome text, using `{document.*}` placeholders where the document should win.
- `assets`: named files under `assets/`, at least `logo` when a logo exists.
- `legal`: the legal line as text.

`assets/logo.svg` (or the supplied file), `brand.css` only when a token-based rule is needed, and `README.md` (身份 / 适用 / 应该 / 避免).

## Rules

- **Measured contrast.** Every text role should reach 4.5:1 against `surface` and `surface_alt` as a craft target; `on_accent` against `accent` (and `running.color` against `surface`/`surface_alt`) is also machine-enforced by `tokens.validate` (`theme_invalid`). Verify craft pairs with `pdfm.tokens.contrast_ratio` and record the worst ratio in the README; see `scripts/README.md` §Theme Tokens and Fonts for the exact validated pairs.
- **Static fonts.** Never list a variable family; on many machines it degrades to Type 3 outlines.
- **Logo hygiene.** A vector logo: explicit `viewBox`, `width`, `height`, `role="img"`, `aria-label`, static fills, no scripts, no external references. It must stay legible on `surface_alt` and on white.
- **Identity truth only.** No page margins, no numbering, no component rules.
- Never invent a colour the references do not show; label a derived role as derived.

## Validate and prove

`template_tool.py validate "<root>" --kind brand --json`, then the prototype round of `create-template` Step 5.1 with a cover and one chapter. The logo must not trigger an overflow or resolution warning.
