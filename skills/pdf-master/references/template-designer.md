# Template Designer

Load in Create Template to author tokens, CSS layers and section shells. The contracts below are what `template_tool.py validate` and the checkers enforce.

## 1. Token Schema

`theme/theme.json` (and a workspace's `tokens`) is a partial of this shape; every key is optional in a workspace.

```json
{
  "page": {"format": "A4", "orientation": "portrait",
           "margin": {"top": 22, "right": 18, "bottom": 20, "left": 18}, "gutter": 0},
  "typography": {
    "body": {"family": "<css stack>", "size": 10.5, "line_height": 1.75, "align": "justify"},
    "heading": {"family": "<css stack>", "weight": 700},
    "mono": {"family": "<css stack>", "size": 9},
    "scale": {"h1": 24, "h2": 16, "h3": 12.5, "h4": 11, "small": 9, "caption": 8.5,
              "kicker": 8.5, "lead": 12, "cover": 34}
  },
  "color": {"ink": "#1c1e21", "ink_muted": "#5b6169", "accent": "#1456c8", "accent_2": "#0b6e55",
            "surface": "#ffffff", "surface_alt": "#f4f6f9", "rule": "#d5d9df", "link": "#1456c8",
            "on_accent": "#ffffff", "warn": "#8a5a00", "risk": "#c0392b", "ok": "#0b6e55"},
  "spacing": {"unit": 4, "paragraph": 4, "block": 7, "section": 12},
  "numbering": {"chapter": "chinese", "figure": "decimal", "table": "decimal"},
  "running": {"font": "DengXian", "size": 8, "color": "#8a9099",
              "header_left": "{document.title}", "header_right": "{section.title}",
              "footer_left": "{document.confidentiality}", "footer_center": "{page_label}",
              "footer_right": "{document.version}", "rule": true, "mirror": false},
  "page_labels": [{"role": "frontmatter", "style": "r"}, {"role": "chapter", "style": "D", "start": 1}],
  "toc": {"depth": 2, "leader": true},
  "outline": {"depth": 3, "exclude_roles": ["cover", "colophon"]},
  "figures": {"caption": "below", "min_dpi": 150},
  "cover": {"background": "", "ink": "", "pad_x": 24, "pad_y": 40}
}
```

Units: geometry and spacing in millimetres, type sizes in points, line height unitless, colours `#RRGGBB`.

Derived at build time: `color.accent_soft` (10% accent on surface) and `color.surface_alt` (4% ink on surface) when not supplied.

**Ownership by kind**: style owns `typography`, `color`, `spacing`, `cover`; deck owns `numbering`, `toc`, `outline`, `page_labels`, `running`; brand owns `color`, `typography`, `running` text; layout owns `page`, `page_labels`, `running` placement.

## 2. CSS Layer Rules

- Layers load in this order: `base.css`, `components.css` (skill), then `layout.css`, `style.css`, `brand.css`, `deck.css`, `overrides.css` (project).
- Use `var(--…)` only. No hex colours, no `@import`, no network `url()`.
- Restyle registered classes and elements; do not invent classes that content cannot use.
- Page rules (`@page`) are generated from tokens; a layer must not write its own `@page` rule.
- Print-safe properties: `break-before`, `break-after`, `break-inside`, `orphans`, `widows`, `page`. Avoid `position: fixed` (it repeats on every page without page awareness) and avoid `float` for layout.
- Running header and footer are drawn after rendering from `running.*`; CSS cannot create them.

## 3. Shell Contract

A shell is a Jinja2 template (strict undefined, `trim_blocks`, `lstrip_blocks`) for one section role. It must render **exactly one `<h1>`** and set `id="{{ id }}"` on it.

Slots: `id`, `role`, `title`, `subtitle`, `kicker`, `number`, `body` (rendered section HTML), `toc` (generated table of contents), `document` (metadata mapping), `meta_line`, `assets` (mapping; `assets.logo` when a brand supplies one), `meta`. A missing mapping key reads as an empty string.

```html
<header class="section-header">
  {% if number %}<p class="section-number">{{ number|e }}</p>{% endif %}
  <h1 class="section-title" id="{{ id }}">{{ title|e }}</h1>
  {% if subtitle %}<p class="section-subtitle">{{ subtitle|e }}</p>{% endif %}
</header>
<div class="section-body">{{ body }}</div>
```

Rules:

- Escape text slots with `|e`; `body` and `toc` are already HTML.
- Asset paths in shells are project-relative (`assets/brand/logo.svg`); the builder rewrites them for `build/`.
- A shell never contains document prose and never hard-codes a section title.
- Cover and full-bleed shells sit on zero-margin named pages; manage padding inside the shell.

## 4. Validation and Proof

`template_tool.py validate "<root>" --kind <kind> --json` checks the manifest, token validity, CSS hygiene, shell rendering and skeleton frontmatter. Then prove the workspace on a throwaway project and read the contact sheet.

## 5. Common Pitfalls

- A hex colour in a layer: move it to a token.
- A variable font in a stack: it degrades to Type 3 outlines; choose a static family.
- A logo that is too small for the cover: keep it at least 30 mm wide at 150 dpi equivalent, or supply a vector.
- An atomic component taller than the page: it cannot split and will overflow; shorten the content or change the component.
- A table wider than the column: reduce columns, shorten labels or use `data-compact`.
- A page-label prefix with non-ASCII characters: prefixes must be ASCII.
