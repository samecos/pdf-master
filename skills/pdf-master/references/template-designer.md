# Template Designer

Load in Create Template to author tokens, CSS layers and section shells. Machine-enforced contracts (token schema, CSS hex/`@import`/`@page`/URL hygiene, shell rendering and owned token groups) are checked by `template_tool.py validate`/`apply` and `checks_static`; layout craft notes (such as avoiding `position: fixed` or invented classes) are authoring guidance.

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
            "surface": "#ffffff", "surface_alt": "", "rule": "#d5d9df", "link": "#1456c8",
            "on_accent": "#ffffff", "warn": "#8a5a00", "risk": "#c0392b", "ok": "#0b6e55",
            "accent_soft": ""},
  "spacing": {"unit": 4, "paragraph": 4, "block": 7, "section": 12},
  "numbering": {"chapter": "chinese", "figure": "decimal", "table": "decimal"},
  "running": {"font": "DengXian", "size": 8, "color": "#5b6169",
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

Never hand-derive CSS variable names from JSON keys (several are abbreviated, such as `--space-para` or `--color-ink-muted`). Run `pdf_project.py theme-spec [<project>] --json` to list the exact projected variable names and values (contract in [`scripts/README.md`](../scripts/README.md)).

The key schema is **closed** (`tokens.DEFAULTS` in `scripts/pdfm/tokens.py` owns it; `scripts/README.md` §Theme Tokens and Fonts lists every allowed subkey and bound). Unknown keys — such as `spacing.paragraph_gap`, `typography.heading.size`, `typography.scale.subtitle`, custom `color.*` names, or `page_labels[].prefix` — fail with `theme_invalid`. Put extra local CSS overrides using `var(--…)` token variables in project `theme/overrides.css` rather than inventing `color.*` roles or writing hex values.

Derived at load time when omitted or set to `""`: `color.surface_alt` (4% ink on `surface`), `color.accent_soft` (10% accent on `surface`), `cover.background` (`surface_alt`) and `cover.ink` (`color.ink`), plus the `color.dark_*` group and `page.width_mm`/`height_mm` that are always computed. `tokens.save` (and `theme.ensure`) never write derived-only values to `theme.json` and preserve explicit `accent_soft`/`surface_alt`/`cover` hexes that differ from the derived fallback — so changing only `surface` or `accent` re-derives its companions. `running.color` must reach 4.5:1 against both `color.surface` and effective `color.surface_alt`. `color.on_accent` must likewise reach 4.5:1 against `color.accent`; `tokens.validate` enforces both role pairs (`running.color` vs `surface`/`surface_alt`, and `on_accent` vs `accent`) with `theme_invalid`. Craft text-role ratios against `surface` are not hard-validated globally.

**Ownership by kind**: token groups under manifest `tokens` follow `OWNED_TOKENS` in `template_tool.py` (contract in `scripts/README.md` §Templates): style owns `typography`, `color`, `spacing`, `cover`; deck owns `numbering`, `page_labels`, `toc`, `outline`, `running`, `figures`; brand owns `color`, `typography`; layout owns `page`, `page_labels`, `running`. Only a brand may additionally set manifest top-level `running` defaults (merged as `running.*` token paths on apply). Layers record `values` and `asset_keys` in `theme/applied.json` and replay in `PRECEDENCE` order across calls; brand `assets` are installed to `assets/brand/<basename>` and their slots are removed or restored on brand switch or `--remove brand` only while they still point at the layer's own written values.

## 2. CSS Layer Rules

- Layers load in this order: `base.css`, `components.css` (skill), then `layout.css`, `style.css`, `brand.css`, `deck.css`, `overrides.css` (project).
- Use `var(--…)` only, referencing variable names listed by `theme-spec --json`. No hex colours, no `@import` and no network `url()` — enforced by `template_tool.py validate` (`_lint_css`) and `checks_static` (`raw_color_in_theme`, `css_import`, `external_resource`) on every layer. Undefined `var(--name)` references without a fallback are reported as `undefined_css_var` warnings by `checks_static`.
- Local fonts follow `shared-standards.md` §4: `url("theme/fonts/<file>.ttf")` is the permitted local font `url()` (contract owned there); `data:` and network URLs stay rejected.
- Restyle registered classes and elements (shell classes come from `theme-spec --json` or the shell templates); do not invent classes that content cannot use.
- Page rules (`@page`) are generated from tokens; a layer must not write its own `@page` rule (enforced by `_lint_css` and `page_rule_in_theme` in `checks_static` for project theme layers).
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
- A variable font in a stack: it degrades to Type 3 outlines; choose a static family. On Windows `"Noto Serif SC"` and `"Noto Sans SC"` (without `CJK`) match installed variable `*-VF.ttf` files, whereas `"Noto Serif CJK SC"` / `"Noto Sans CJK SC"` do not. Weight >= 600 on SimSun does not thicken strokes in PDF (`cjk_bold_ineffective`), and KaiTi/STZhongsong at weight >= 600 turn into Type 3 outlines — `<strong>` already uses `--font-strong` to avoid both. Use weight 400 with a Song family for serif display headings rather than synthesizing 700 on SimSun. Heading and heading-family selectors must use `font-weight: var(--heading-weight)` instead of hard-coding 700, so a brand or deck override of `typography.heading.weight` reaches every title and does not collide with `SimSun` in the stack.
- A Chinese serif face with `hhea` ascender near 1.0 em (for example `STZhongsong` at 1.007 or `STSong` at 0.986): its text span bounding box reaches further above the baseline than SimSun (0.859 em), so a page-top heading can cross `top - 1.5` and fail `text_outside_margins` even when the ink sits inside the margin. Prefer SimSun-backed stacks for headings that start near the top margin.
- A logo that is too small for the cover: keep it at least 30 mm wide at 150 dpi equivalent, or supply a vector.
- An atomic component taller than the page: it cannot split and will overflow; shorten the content or change the component.
- A table wider than the column: reduce columns, shorten labels or use `data-compact`.
- A `page_labels` entry with `prefix`, an unknown `role` or a non-positive `start`: Generate labels accept only `role`, `style` and integer `start` >= 1. Non-ASCII label prefixes (`non_ascii_prefix`) exist only in Edit Native PDF (`pdf_edit.py labels --ranges`), not in `theme.json`.
