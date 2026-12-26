---
description: Create Template child for brand-neutral page geometry and the section shells that form the page roster.
---

# Create Layout

> Owns where things sit on the page and how each section role is wrapped. A layout never decides colour or type family.

## Input

The confirmed brief from [`create-template`](../create-template.md) Step 3 and the references it names.

## Produce

`layout.json` (`pdf-master-layout/1`):

- `id`, `name`, `summary`, `version`, `tags`.
- `tokens.page`: `format` (registered), `orientation`, `margin` (`top`, `right`, `bottom`, `left`), `gutter`.
- `tokens.page_labels`: label regimes by role (`r`, `R`, `D`, `A`, `a`, `none`).
- `tokens.running` (optional): chrome templates and `mirror` for duplex.
- `roster`: one line per role describing its shell.

`roster/<role>.html` for each role the layout defines: `cover`, `toc`, `frontmatter`, `chapter`, `appendix`, `colophon`, `fullbleed`. Each shell is a Jinja2 template that renders **exactly one `<h1>`** with `id="{{ id }}"`. Available slots: `id`, `role`, `title`, `subtitle`, `kicker`, `number`, `body`, `toc`, `document`, `meta_line`, `assets`, `meta`.

`layout.css` (optional, token variables only) and `README.md`.

## Rules

- **Brand-neutral.** No colour literals; no font stacks. Use tokens.
- **Geometry is measured.** Margins must leave a text column that fits the body size; a gutter implies mirrored margins for duplex and a running chrome with `mirror: true`.
- **Shells own the title.** The body never contains a level-1 heading. A shell that renders zero or two `<h1>` fails validation.
- **Cover and full-bleed** use zero-margin named pages; their shells manage padding.
- **Page labels** use ASCII prefixes only.

## Validate and prove

`template_tool.py validate "<root>" --kind layout --json`, then the prototype round with a cover, a table of contents, two chapters, an appendix and a colophon. Check the contact sheet for the text column width, the opener rhythm, and the header and footer bands.
