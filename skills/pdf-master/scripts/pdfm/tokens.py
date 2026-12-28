# -*- coding: utf-8 -*-
"""Design tokens.

``theme/theme.json`` is the single source of truth for page geometry,
typography, colour roles, spacing, numbering, running chrome and page labels.
This module owns the defaults, validation, derived colours and the CSS
projections the builder emits.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from . import frontmatter
from .errors import fail
from .project import default_document, load_page_formats

THEME_FILE = "theme.json"
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
FONT_STACKS = {
    "body": '"Times New Roman", "Source Han Serif SC", "Noto Serif CJK SC", "Songti SC", SimSun, "STSong", serif',
    "heading": '"Segoe UI", "Source Han Sans SC", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", sans-serif',
    "mono": 'Consolas, "SFMono-Regular", Menlo, "Courier New", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", monospace',
    "strong": '"Times New Roman", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
}
#: Reserved family routing CJK punctuation to full-width static glyphs via unicode-range.
PUNCT_FONT_FAMILY = "Pdfm Punct"
PUNCT_RANGES = (
    (0x00B7, 0x00B7), (0x2014, 0x2014), (0x2018, 0x2019), (0x201C, 0x201D), (0x2026, 0x2026),
    (0x3001, 0x3002), (0x3008, 0x3011), (0xFF01, 0xFF01), (0xFF08, 0xFF09),
    (0xFF0C, 0xFF0C), (0xFF1A, 0xFF1B), (0xFF1F, 0xFF1F),
)


def _format_unicode_range(ranges: Iterable[tuple[int, int]]) -> str:
    # CSS syntax forbids a second ``U+`` after the hyphen (Chrome drops the token otherwise).
    return ", ".join(f"U+{a:04X}" if a == b else f"U+{a:04X}-{b:04X}" for a, b in ranges)


PUNCT_UNICODE_RANGE = _format_unicode_range(PUNCT_RANGES)
DARK_COLOR_KEYS = (
    "dark_bg", "dark_ink", "dark_muted", "dark_panel", "dark_rule", "dark_link",
    "dark_accent", "dark_accent_soft", "dark_on_accent", "dark_warn", "dark_risk", "dark_ok",
)
RUNNING_TEMPLATE_KEYS = ("header_left", "header_right", "footer_left", "footer_center", "footer_right")
RUNNING_DOCUMENT_FIELDS = frozenset(default_document()) - {"keywords"}
RUNNING_SECTION_FIELDS = frozenset({"title", "subtitle", "kicker", "number", "role", "id", "file"})
LABEL_ENTRY_KEYS = ("role", "style", "start")
LABEL_STYLES = ("r", "R", "D", "A", "a", "none")
NUMBERING = ("chinese", "decimal", "roman", "none")
ALIGNMENTS = ("left", "justify", "center", "right")
CAPTION_POSITIONS = ("below", "above")

DEFAULTS: dict[str, Any] = {
    "page": {
        "format": "A4",
        "orientation": "portrait",
        "margin": {"top": 22, "right": 18, "bottom": 20, "left": 18},
        "gutter": 0,
    },
    "typography": {
        "body": {"family": FONT_STACKS["body"], "size": 10.5, "line_height": 1.75, "align": "justify"},
        "heading": {"family": FONT_STACKS["heading"], "weight": 700},
        "mono": {"family": FONT_STACKS["mono"], "size": 9},
        "scale": {"h1": 24, "h2": 16, "h3": 12.5, "h4": 11, "small": 9, "caption": 8.5, "kicker": 8.5,
                  "lead": 12, "cover": 34},
    },
    "color": {
        "ink": "#1c1e21",
        "ink_muted": "#5b6169",
        "accent": "#1456c8",
        "accent_2": "#0b6e55",
        "surface": "#ffffff",
        "surface_alt": "",
        "rule": "#d5d9df",
        "link": "#1456c8",
        "on_accent": "#ffffff",
        "warn": "#8a5a00",
        "risk": "#c0392b",
        "ok": "#0b6e55",
        "accent_soft": "",
    },
    "spacing": {"unit": 4, "paragraph": 4, "block": 7, "section": 12},
    "numbering": {"chapter": "chinese", "figure": "decimal", "table": "decimal"},
    "running": {
        "font": "DengXian",
        "size": 8,
        "color": "#5b6169",
        "header_left": "{document.title}",
        "header_right": "{section.title}",
        "footer_left": "{document.confidentiality}",
        "footer_center": "{page_label}",
        "footer_right": "{document.version}",
        "rule": True,
        "mirror": False,
    },
    "page_labels": [{"role": "frontmatter", "style": "r"}, {"role": "chapter", "style": "D", "start": 1}],
    "toc": {"depth": 2, "leader": True},
    "outline": {"depth": 3, "exclude_roles": ["cover", "colophon"]},
    "figures": {"caption": "below", "min_dpi": 150},
    "cover": {"background": "", "ink": "", "pad_x": 24, "pad_y": 40},
}


def default_tokens() -> dict[str, Any]:
    """Return a deep copy of the default token set."""
    return copy.deepcopy(DEFAULTS)


def merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge ``override`` into ``base``; lists and scalars are replaced."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def mix(color_a: str, color_b: str, weight_a: float) -> str:
    """Blend two ``#RRGGBB`` colours; ``weight_a`` is color_a's share."""
    a, b = _hex_to_rgb(color_a), _hex_to_rgb(color_b)
    return _rgb_to_hex(tuple(round(a[i] * weight_a + b[i] * (1 - weight_a)) for i in range(3)))  # type: ignore[arg-type]


def relative_luminance(color: str) -> float:
    """WCAG relative luminance of a ``#RRGGBB`` colour."""

    def channel(value: int) -> float:
        srgb = value / 255
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(color_a: str, color_b: str) -> float:
    """WCAG contrast ratio between two ``#RRGGBB`` colours."""
    la, lb = relative_luminance(color_a), relative_luminance(color_b)
    lighter, darker = max(la, lb), min(la, lb)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def _number(value: Any, path: str, minimum: float = 0, maximum: float = 1000) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail("theme_invalid", f"theme.json: '{path}' must be a number.")
    if not minimum <= float(value) <= maximum:
        fail("theme_invalid", f"theme.json: '{path}' must be between {minimum} and {maximum}.")
    return float(value)


def _closed_keys(value: Any, allowed: Iterable[str], path: str) -> dict[str, Any]:
    allowed_set = set(allowed)
    label = path or "<root>"
    if not isinstance(value, dict):
        fail("theme_invalid", f"theme.json: '{label}' must be a JSON object.",
             hint=f"Expected keys: {', '.join(sorted(allowed_set))}.")
    unknown = sorted(set(value) - allowed_set)
    if unknown:
        first = f"{path + '.' if path else ''}{unknown[0]}"
        extra = f" (and {len(unknown) - 1} more)" if len(unknown) > 1 else ""
        fail("theme_invalid", f"theme.json: unknown key '{first}'{extra}.",
             hint=f"Valid keys for {label}: {', '.join(sorted(allowed_set))}.")
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_int(value: Any, path: str, minimum: int, maximum: int) -> None:
    if not _is_int(value) or not minimum <= value <= maximum:
        fail("theme_invalid", f"theme.json: '{path}' must be an integer between {minimum} and {maximum}.")


def _validate_running_template(value: Any, path: str) -> None:
    from .postprocess import PLACEHOLDER_RE

    hint = ("Use string templates with {page_label}, {document.<field>} or {section.<field>} "
            "placeholders only; {page} is not supported.")
    if not isinstance(value, str):
        fail("theme_invalid", f"theme.json: '{path}' must be a string.", hint=hint)
    rest = PLACEHOLDER_RE.sub("", value)
    if "{" in rest or "}" in rest:
        fail("theme_invalid", f"theme.json: '{path}' contains an unsupported placeholder or brace.", hint=hint)
    for match in PLACEHOLDER_RE.finditer(value):
        if match.group(3):
            continue
        source, field = match.group(1), match.group(2)
        allowed = RUNNING_DOCUMENT_FIELDS if source == "document" else RUNNING_SECTION_FIELDS
        if field not in allowed:
            fail("theme_invalid", f"theme.json: '{path}' placeholder '{{{source}.{field}}}' is not a known field.",
                 hint=f"Allowed {source} fields: {', '.join(sorted(allowed))}; or use {{page_label}}.")


def validate(tokens: dict[str, Any]) -> None:
    """Validate a token set against the closed schema; raises ``theme_invalid``."""
    if not isinstance(tokens, dict):
        fail("theme_invalid", "theme.json: token set must be a JSON object.")
    t = merge(default_tokens(), tokens)
    _closed_keys(t, DEFAULTS.keys(), "")

    formats = load_page_formats()
    page = _closed_keys(t.get("page"), set(DEFAULTS["page"]) | {"width_mm", "height_mm"}, "page")
    if not isinstance(page.get("format"), str) or page["format"] not in formats:
        fail("theme_invalid", f"theme.json: unknown page.format {page.get('format')!r}.",
             hint="Registered: " + ", ".join(sorted(formats)))
    if page.get("orientation", "portrait") not in ("portrait", "landscape"):
        fail("theme_invalid", "theme.json: page.orientation must be portrait or landscape.")
    margin = _closed_keys(page.get("margin"), ("top", "right", "bottom", "left"), "page.margin")
    for side in ("top", "right", "bottom", "left"):
        _number(margin.get(side), f"page.margin.{side}", 0, 80)
    _number(page.get("gutter", 0), "page.gutter", 0, 40)
    for key in ("width_mm", "height_mm"):
        if key in page:
            _number(page[key], f"page.{key}", 10, 2000)

    typo = _closed_keys(t.get("typography"), ("body", "heading", "mono", "scale"), "typography")
    body = _closed_keys(typo.get("body"), ("family", "size", "line_height", "align"), "typography.body")
    heading = _closed_keys(typo.get("heading"), ("family", "weight"), "typography.heading")
    mono = _closed_keys(typo.get("mono"), ("family", "size"), "typography.mono")
    for group, values in (("body", body), ("heading", heading), ("mono", mono)):
        family = values.get("family")
        if not isinstance(family, str) or not family.strip():
            fail("theme_invalid", f"theme.json: typography.{group}.family must be a non-empty CSS font stack.")
    _number(body.get("size"), "typography.body.size", 7, 24)
    _number(body.get("line_height"), "typography.body.line_height", 1.0, 2.6)
    if body.get("align", "justify") not in ALIGNMENTS:
        fail("theme_invalid", "theme.json: typography.body.align must be one of " + ", ".join(ALIGNMENTS))
    _validate_int(heading.get("weight", 700), "typography.heading.weight", 100, 900)
    _number(mono.get("size"), "typography.mono.size", 6, 20)
    scale = _closed_keys(typo.get("scale"), DEFAULTS["typography"]["scale"].keys(), "typography.scale")
    for name, value in scale.items():
        _number(value, f"typography.scale.{name}", 6, 96)

    color = _closed_keys(t.get("color"), set(DEFAULTS["color"]) | set(DARK_COLOR_KEYS), "color")
    for name, value in color.items():
        if name in ("surface_alt", "accent_soft") and value == "":
            continue
        if not isinstance(value, str) or not COLOR_RE.match(value):
            suffix = " or empty string" if name in ("surface_alt", "accent_soft") else ""
            fail("theme_invalid", f"theme.json: color.{name} must be #RRGGBB{suffix}, got {value!r}.")
    surface_alt_eff = color.get("surface_alt") or mix(color["ink"], color["surface"], 0.04)
    on_accent_ratio = contrast_ratio(color["on_accent"], color["accent"])
    if on_accent_ratio < 4.5:
        fail("theme_invalid",
             f"theme.json: color.on_accent {color['on_accent']} has {on_accent_ratio}:1 contrast against color.accent {color['accent']}; 4.5:1 required.",
             hint="Adjust color.on_accent or color.accent so accent-filled labels and step-number circles keep at least 4.5:1 contrast.")

    spacing = _closed_keys(t.get("spacing"), DEFAULTS["spacing"].keys(), "spacing")
    for name, value in spacing.items():
        _number(value, f"spacing.{name}", 0, 80)
    numbering = _closed_keys(t.get("numbering"), DEFAULTS["numbering"].keys(), "numbering")
    for name, value in numbering.items():
        if value not in NUMBERING:
            fail("theme_invalid", f"theme.json: numbering.{name} must be one of {', '.join(NUMBERING)}.")

    running = _closed_keys(t.get("running"), DEFAULTS["running"].keys(), "running")
    font = running.get("font")
    if not isinstance(font, str) or not font.strip() or "," in font:
        fail("theme_invalid", "theme.json: running.font must be a single non-empty font family name.",
             hint="running.font names a font file family (for example DengXian), not a CSS stack.")
    _number(running.get("size"), "running.size", 7, 11)
    rc = running.get("color")
    if not isinstance(rc, str) or not COLOR_RE.match(rc):
        fail("theme_invalid", "theme.json: running.color must be #RRGGBB.")
    for bg_name, bg in (("surface", color["surface"]), ("surface_alt", surface_alt_eff)):
        ratio = contrast_ratio(rc, bg)
        if ratio < 4.5:
            fail("theme_invalid",
                 f"theme.json: running.color {rc} has {ratio}:1 contrast against color.{bg_name} {bg}; 4.5:1 required.",
                 hint="Choose a darker chrome colour (for example #5b6169) or adjust color.surface/surface_alt.")
    for flag in ("rule", "mirror"):
        if not isinstance(running.get(flag), bool):
            fail("theme_invalid", f"theme.json: running.{flag} must be true or false.")
    for key in RUNNING_TEMPLATE_KEYS:
        _validate_running_template(running.get(key), f"running.{key}")

    labels = t.get("page_labels")
    if not isinstance(labels, list):
        fail("theme_invalid", "theme.json: page_labels must be a list of objects.")
    for index, entry in enumerate(labels):
        entry = _closed_keys(entry, LABEL_ENTRY_KEYS, f"page_labels[{index}]")
        role = entry.get("role")
        if not isinstance(role, str) or role not in frontmatter.ROLES:
            fail("theme_invalid", f"theme.json: page_labels[{index}].role {role!r} is not a section role.",
                 hint="Valid roles: " + ", ".join(frontmatter.ROLES))
        if entry.get("style") not in LABEL_STYLES:
            fail("theme_invalid", f"theme.json: page_labels[{index}].style must be one of {', '.join(LABEL_STYLES)}.")
        if "start" in entry:
            _validate_int(entry["start"], f"page_labels[{index}].start", 1, 100000)

    toc = _closed_keys(t.get("toc"), ("depth", "leader"), "toc")
    _validate_int(toc.get("depth", 2), "toc.depth", 1, 3)
    if not isinstance(toc.get("leader", True), bool):
        fail("theme_invalid", "theme.json: toc.leader must be true or false.")
    outline = _closed_keys(t.get("outline"), ("depth", "exclude_roles"), "outline")
    _validate_int(outline.get("depth", 3), "outline.depth", 1, 6)
    exclude_roles = outline.get("exclude_roles", [])
    if not isinstance(exclude_roles, list) or any(r not in frontmatter.ROLES for r in exclude_roles):
        fail("theme_invalid", "theme.json: outline.exclude_roles must be a list of section roles.",
             hint="Valid roles: " + ", ".join(frontmatter.ROLES))
    figures = _closed_keys(t.get("figures"), ("caption", "min_dpi"), "figures")
    if figures.get("caption", "below") not in CAPTION_POSITIONS:
        fail("theme_invalid", "theme.json: figures.caption must be below or above.")
    _number(figures.get("min_dpi", 150), "figures.min_dpi", 72, 600)
    cover = _closed_keys(t.get("cover"), DEFAULTS["cover"].keys(), "cover")
    for name in ("background", "ink"):
        value = cover.get(name)
        if not isinstance(value, str) or (value and not COLOR_RE.match(value)):
            fail("theme_invalid", f"theme.json: cover.{name} must be #RRGGBB or empty.")
    _number(cover.get("pad_x", 24), "cover.pad_x", 0, 100)
    _number(cover.get("pad_y", 40), "cover.pad_y", 0, 200)


def _lift_for_background(fg: str, ref_bg: str, min_ratio: float = 4.7) -> str:
    """Mix ``fg`` toward white until its contrast against ``ref_bg`` reaches ``min_ratio``."""
    if contrast_ratio(fg, ref_bg) >= min_ratio:
        return fg
    lo, hi, best = 0.0, 1.0, "#ffffff"
    for _ in range(24):
        mid = (lo + hi) / 2
        candidate = mix("#ffffff", fg, mid)
        if contrast_ratio(candidate, ref_bg) >= min_ratio:
            best, hi = candidate, mid
        else:
            lo = mid
    return best


def derive_dark_colors(color: dict[str, str]) -> dict[str, str]:
    """Derive the non-cyclic ``dark_*`` colour group used by ``data-variant=\"dark\"``.

    Foregrounds are lifted against the brightest dark background they can sit on so
    contrast holds on the ground, on panels and on the soft accent fill alike.
    """
    dark_bg = mix(color["ink"], "#14171c", 0.06)
    dark_ink = "#f4f6f8"
    dark_panel = mix("#ffffff", dark_bg, 0.07)
    accent_seed = _lift_for_background(color["accent"], dark_bg)
    dark_accent_soft = mix(accent_seed, dark_bg, 0.14)
    ref_bg = max((dark_bg, dark_panel, dark_accent_soft), key=relative_luminance)
    dark_accent = _lift_for_background(color["accent"], ref_bg)
    on_dark, on_light = "#14171c", "#ffffff"
    dark_on_accent = (on_dark if contrast_ratio(on_dark, dark_accent) >= contrast_ratio(on_light, dark_accent)
                      else on_light)
    return {
        "dark_bg": dark_bg,
        "dark_ink": dark_ink,
        "dark_muted": _lift_for_background(mix(dark_ink, dark_bg, 0.68), ref_bg),
        "dark_panel": dark_panel,
        "dark_rule": mix("#ffffff", dark_bg, 0.22),
        "dark_link": _lift_for_background(color["link"], ref_bg),
        "dark_accent": dark_accent,
        "dark_accent_soft": dark_accent_soft,
        "dark_on_accent": dark_on_accent,
        "dark_warn": _lift_for_background(color["warn"], ref_bg),
        "dark_risk": _lift_for_background(color["risk"], ref_bg),
        "dark_ok": _lift_for_background(color["ok"], ref_bg),
    }


def with_derived(tokens: dict[str, Any]) -> dict[str, Any]:
    """Return tokens with derived colours and geometry filled in."""
    result = copy.deepcopy(tokens)
    color = result["color"]
    color["surface_alt"] = color.get("surface_alt") or mix(color["ink"], color["surface"], 0.04)
    color["accent_soft"] = color.get("accent_soft") or mix(color["accent"], color["surface"], 0.10)
    color.update(derive_dark_colors(color))
    cover = result.setdefault("cover", {})
    cover["background"] = cover.get("background") or color["surface_alt"]
    cover["ink"] = cover.get("ink") or color["ink"]
    result["page"]["width_mm"], result["page"]["height_mm"] = page_size_mm(result)
    return result


def page_size_mm(tokens: dict[str, Any]) -> tuple[float, float]:
    fmt = load_page_formats()[tokens["page"]["format"]]
    width, height = float(fmt["width_mm"]), float(fmt["height_mm"])
    if tokens["page"].get("orientation") == "landscape":
        return height, width
    return width, height


def content_box_mm(tokens: dict[str, Any]) -> tuple[float, float]:
    """Return the printable content box (width, height) in millimetres."""
    width, height = page_size_mm(tokens)
    margin = tokens["page"]["margin"]
    return (width - margin["left"] - margin["right"], height - margin["top"] - margin["bottom"])


def load(theme_dir: Path) -> dict[str, Any]:
    """Load and validate ``theme/theme.json`` (defaults when absent)."""
    path = theme_dir / THEME_FILE
    if not path.is_file():
        return with_derived(default_tokens())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail("theme_invalid", f"{THEME_FILE} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        fail("theme_invalid", f"{THEME_FILE} must contain a JSON object.")
    tokens = merge(default_tokens(), data)
    validate(tokens)
    return with_derived(tokens)


def _filter_schema(value: Any, schema: dict[str, Any]) -> dict[str, Any]:
    """Keep schema keys of a mapping, recursing into nested dict schemas."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for key, default_value in schema.items():
        if key not in value:
            continue
        item = value[key]
        out[key] = _filter_schema(item, default_value) if isinstance(default_value, dict) else copy.deepcopy(item)
    return out


def stored_tokens(tokens: dict[str, Any]) -> dict[str, Any]:
    """Return the exact JSON token mapping ``save`` writes (pure, no filesystem I/O)."""
    merged = merge(default_tokens(), tokens if isinstance(tokens, dict) else {})
    validate(merged)
    stored: dict[str, Any] = {}
    for key, default_value in DEFAULTS.items():
        value = merged.get(key)
        stored[key] = _filter_schema(value, default_value) if isinstance(default_value, dict) else copy.deepcopy(value)
    color = stored["color"]
    derived_sa = mix(color["ink"], color["surface"], 0.04)
    derived_as = mix(color["accent"], color["surface"], 0.10)
    effective_sa = color.get("surface_alt") or derived_sa
    for name, derived in (("surface_alt", derived_sa), ("accent_soft", derived_as)):
        if not color.get(name) or color[name] == derived:
            color.pop(name, None)
    cover = stored["cover"]
    if not cover.get("background") or cover["background"] == effective_sa:
        cover.pop("background", None)
    if not cover.get("ink") or cover["ink"] == color["ink"]:
        cover.pop("ink", None)
    return stored


def save(theme_dir: Path, tokens: dict[str, Any]) -> Path:
    """Write a token set (without derived-only values or unknown keys) to ``theme/theme.json``."""
    stored = stored_tokens(tokens)
    theme_dir.mkdir(parents=True, exist_ok=True)
    path = theme_dir / THEME_FILE
    path.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def digest(tokens: dict[str, Any]) -> str:
    """Return a stable digest of the token set."""
    payload = json.dumps(tokens, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()[:16]


def css_variables(tokens: dict[str, Any]) -> str:
    """Project tokens into a ``:root`` custom-property block."""
    page, typo, color, spacing = tokens["page"], tokens["typography"], tokens["color"], tokens["spacing"]
    cover = tokens["cover"]
    punct = f'"{PUNCT_FONT_FAMILY}"'
    variables: dict[str, str] = {
        "--page-w": f"{page['width_mm']}mm",
        "--page-h": f"{page['height_mm']}mm",
        "--margin-top": f"{page['margin']['top']}mm",
        "--margin-right": f"{page['margin']['right']}mm",
        "--margin-bottom": f"{page['margin']['bottom']}mm",
        "--margin-left": f"{page['margin']['left']}mm",
        "--font-body": f"{punct}, {typo['body']['family']}",
        "--fs-body": f"{typo['body']['size']}pt",
        "--lh-body": str(typo["body"]["line_height"]),
        "--body-align": typo["body"].get("align", "justify"),
        "--font-heading": f"{punct}, {typo['heading']['family']}",
        "--heading-weight": str(typo["heading"].get("weight", 700)),
        "--font-strong": f"{punct}, {FONT_STACKS['strong']}",
        "--font-mono": typo["mono"]["family"],
        "--fs-mono": f"{typo['mono']['size']}pt",
        "--space-unit": f"{spacing['unit']}mm",
        "--space-para": f"{spacing['paragraph']}mm",
        "--space-block": f"{spacing['block']}mm",
        "--space-section": f"{spacing['section']}mm",
        "--cover-bg": cover["background"],
        "--cover-ink": cover["ink"],
        "--cover-pad-x": f"{cover['pad_x']}mm",
        "--cover-pad-y": f"{cover['pad_y']}mm",
    }
    for name, value in typo["scale"].items():
        variables[f"--fs-{name}"] = f"{value}pt"
    for name, value in color.items():
        if value != "":
            variables[f"--color-{name.replace('_', '-')}"] = str(value)
    lines = [":root {"]
    lines.extend(f"  {name}: {value};" for name, value in variables.items())
    lines.append("}")
    return "\n".join(lines)


def _css_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _norm_font_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _ascii_local_names(name_table: Any) -> list[str]:
    """Collect deterministic ASCII full/PostScript names for CSS ``local()``."""
    chosen: list[str] = []
    for nid in (4, 6):
        records = [r for r in name_table.names if r.nameID == nid]
        records.sort(key=lambda r: 0 if (r.platformID == 3 and r.langID == 0x409)
                    else (1 if (r.platformID == 1 and r.langID == 0) else 2))
        for record in records:
            try:
                text = record.toUnicode().strip()
            except Exception:  # noqa: BLE001 - malformed name record
                continue
            if text and text not in chosen and all(ord(ch) < 128 for ch in text):
                chosen.append(text)
                break
    return chosen[:3]


def _close_tt_font(font: Any) -> None:
    try:
        font.close()
    except Exception:  # noqa: BLE001 - best-effort handle release
        pass
    reader = getattr(font, "reader", None)
    if reader is not None:
        try:
            reader.close()
        except Exception:  # noqa: BLE001 - best-effort handle release
            pass


def _close_tt_collection(collection: Any) -> None:
    for item in list(getattr(collection, "fonts", []) or []):
        _close_tt_font(item)
    reader = getattr(collection, "reader", None)
    if reader is not None:
        try:
            reader.close()
        except Exception:  # noqa: BLE001 - best-effort handle release
            pass


@contextlib.contextmanager
def _quiet_fonttools():
    logger = logging.getLogger("fontTools")
    previous = logger.level
    logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        logger.setLevel(previous)


@lru_cache(maxsize=1)
def punctuation_font_css() -> str:
    """Build ``unicode-range`` punctuation ``@font-face`` rules from installed static fonts.

    Two weight bands (100–500 and 600–900) under one pseudo-family keep Latin text on
    its Latin font while routing CJK punctuation to full-width glyphs at both body and
    bold weights. A face is only emitted when fontTools confirms a matching non-variable
    installed font that covers every range codepoint, so ``local()`` never misses.
    """
    with _quiet_fonttools():
        return _punctuation_font_css_uncached()


def _punctuation_font_css_uncached() -> str:
    try:
        from fontTools.ttLib import TTCollection, TTFont
    except Exception:  # noqa: BLE001 - optional parser guard
        return ""
    from .postprocess import font_dirs

    regular_keys = ("simsun", "notoserifcjksc", "sourcehanserifsc", "songtisc", "microsoftyahei")
    bold_keys = ("microsoftyahei", "dengxian", "pingfangsc", "notosanscjksc", "sourcehansanssc")
    targets = set(regular_keys) | set(bold_keys)
    pools: dict[str, list[tuple[str, int, list[str]]]] = {key: [] for key in targets}

    files: list[Path] = []
    for directory in font_dirs():
        if directory.is_dir():
            for path in directory.rglob("*"):
                if path.is_file() and path.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    files.append(path)
    for path in sorted(set(files), key=lambda p: (str(p).lower(), str(p))):
        collection = None
        fonts: list[Any] = []
        try:
            with open(path, "rb") as stream:
                if path.suffix.lower() == ".ttc":
                    collection = TTCollection(stream, lazy=True)
                    fonts = list(collection.fonts)
                else:
                    fonts = [TTFont(stream, lazy=True)]
                for index, font in enumerate(fonts):
                    try:
                        if "fvar" in font or "name" not in font:
                            continue
                        os2 = font["OS/2"] if "OS/2" in font else None
                        head = font["head"] if "head" in font else None
                        if os2 is not None and (int(os2.fsSelection) & 0x01) or (head is not None and (head.macStyle & 0x02)):
                            continue
                        weight = int(os2.usWeightClass) if os2 is not None else (700 if head is not None and head.macStyle & 1 else 400)
                        if not 1 <= weight <= 1000:
                            continue
                        keys: set[str] = set()
                        for record in font["name"].names:
                            if record.nameID in (1, 16):
                                try:
                                    key = _norm_font_key(record.toUnicode())
                                except Exception:  # noqa: BLE001 - malformed name record
                                    continue
                                if key in targets:
                                    keys.add(key)
                        if not keys:
                            continue
                        local_names = _ascii_local_names(font["name"])
                        if not local_names:
                            continue
                        for key in keys:
                            pools[key].append((str(path), index, local_names))
                    except Exception:  # noqa: BLE001 - unreadable face metadata
                        continue
        except Exception:  # noqa: BLE001 - corrupt font container
            continue
        finally:
            if collection is not None:
                _close_tt_collection(collection)
            else:
                for font in fonts:
                    _close_tt_font(font)

    codepoints = [cp for start, end in PUNCT_RANGES for cp in range(start, end + 1)]
    faces: list[tuple[str, list[str]]] = []
    for preferred_keys, min_weight, max_weight, weight_band in (
        (regular_keys, 1, 599, "100 500"),
        (bold_keys, 600, 1000, "600 900"),
    ):
        chosen: tuple[list[str], str, int] | None = None
        for key in preferred_keys:
            candidates = sorted(pools[key], key=lambda item: (item[0].lower(), item[0], item[1]))
            for file_str, font_number, local_names in candidates:
                font = None
                try:
                    with open(file_str, "rb") as stream:
                        font = TTFont(stream, fontNumber=font_number, lazy=True)
                        os2 = font["OS/2"] if "OS/2" in font else None
                        weight = int(os2.usWeightClass) if os2 is not None else 400
                        if not min_weight <= weight <= max_weight:
                            continue
                        if "fvar" in font:
                            continue
                        cmap = font.getBestCmap() or {}
                    if all(cp in cmap for cp in codepoints):
                        chosen = (local_names, file_str, font_number)
                        break
                except Exception:  # noqa: BLE001 - unreadable candidate
                    continue
                finally:
                    if font is not None:
                        _close_tt_font(font)
            if chosen is not None:
                break
        if chosen is not None:
            src = ", ".join(f'local("{_css_string(name)}")' for name in chosen[0])
            faces.append((weight_band, src))

    if not faces:
        return ""
    blocks = [
        "@font-face {\n"
        f'  font-family: "{_css_string(PUNCT_FONT_FAMILY)}";\n'
        f"  src: {src};\n"
        f"  font-weight: {band};\n"
        "  font-style: normal;\n"
        f"  unicode-range: {PUNCT_UNICODE_RANGE};\n"
        "}"
        for band, src in faces
    ]
    return "\n".join(blocks)


def effective_margins_mm(tokens: dict[str, Any], page_number: int, role: str | None = None) -> dict[str, float]:
    """Return effective margins (mm) for a 1-based physical page, matching ``page_css``.

    Odd physical pages match CSS ``:right`` (gutter on the left/spine), even
    physical pages match ``:left`` (gutter on the right/spine). Named zero-margin
    pages (``cover``/``fullbleed``) have all margins 0 regardless of gutter.
    """
    margin = tokens["page"]["margin"]
    if role in ("cover", "fullbleed"):
        return {"top": 0.0, "right": 0.0, "bottom": 0.0, "left": 0.0}
    left, right = float(margin["left"]), float(margin["right"])
    gutter = float(tokens["page"].get("gutter", 0) or 0)
    if gutter > 0:
        if page_number % 2 == 1:
            left += gutter
        else:
            right += gutter
    return {"top": float(margin["top"]), "right": right, "bottom": float(margin["bottom"]), "left": left}


def page_css(tokens: dict[str, Any]) -> str:
    """Emit literal ``@page`` rules (custom properties do not apply there)."""
    page = tokens["page"]
    margin = page["margin"]
    gutter = float(page.get("gutter", 0))
    width_mm, height_mm = page_size_mm(tokens)
    rules = [f"@page {{ size: {width_mm}mm {height_mm}mm; "
             f"margin: {margin['top']}mm {margin['right']}mm {margin['bottom']}mm {margin['left']}mm; }}"]
    if gutter > 0:
        left_page = effective_margins_mm(tokens, 2)
        right_page = effective_margins_mm(tokens, 1)
        rules.append(f"@page :left {{ margin-left: {left_page['left']:g}mm; margin-right: {left_page['right']:g}mm; }}")
        rules.append(f"@page :right {{ margin-left: {right_page['left']:g}mm; margin-right: {right_page['right']:g}mm; }}")
    rules.append("@page cover { margin: 0; }")
    rules.append("@page fullbleed { margin: 0; }")
    return "\n".join(rules)
