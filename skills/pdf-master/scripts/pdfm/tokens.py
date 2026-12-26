# -*- coding: utf-8 -*-
"""Design tokens.

``theme/theme.json`` is the single source of truth for page geometry,
typography, colour roles, spacing, numbering, running chrome and page labels.
This module owns the defaults, validation, derived colours and the CSS
projections the builder emits.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .errors import fail
from .project import load_page_formats

THEME_FILE = "theme.json"
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
FONT_STACKS = {
    "body": '"Times New Roman", "Source Han Serif SC", "Noto Serif CJK SC", "Songti SC", SimSun, "STSong", serif',
    "heading": '"Segoe UI", "Source Han Sans SC", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", sans-serif',
    "mono": 'Consolas, "SFMono-Regular", Menlo, "Courier New", monospace',
}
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
        "surface_alt": "#f4f6f9",
        "rule": "#d5d9df",
        "link": "#1456c8",
        "on_accent": "#ffffff",
        "warn": "#8a5a00",
        "risk": "#c0392b",
        "ok": "#0b6e55",
    },
    "spacing": {"unit": 4, "paragraph": 4, "block": 7, "section": 12},
    "numbering": {"chapter": "chinese", "figure": "decimal", "table": "decimal"},
    "running": {
        "font": "DengXian",
        "size": 8,
        "color": "#8a9099",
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


def validate(tokens: dict[str, Any]) -> None:
    """Validate a token set; raises :class:`PdfmError` with a precise path."""
    formats = load_page_formats()
    page = tokens["page"]
    if page["format"] not in formats:
        fail("theme_invalid", f"theme.json: unknown page.format '{page['format']}'.",
             hint="Registered: " + ", ".join(sorted(formats)))
    if page.get("orientation", "portrait") not in ("portrait", "landscape"):
        fail("theme_invalid", "theme.json: page.orientation must be portrait or landscape.")
    for side in ("top", "right", "bottom", "left"):
        _number(page["margin"][side], f"page.margin.{side}", 0, 80)
    _number(page.get("gutter", 0), "page.gutter", 0, 40)

    typo = tokens["typography"]
    for group in ("body", "heading", "mono"):
        if not str(typo[group].get("family", "")).strip():
            fail("theme_invalid", f"theme.json: typography.{group}.family must be a non-empty CSS font stack.")
    _number(typo["body"]["size"], "typography.body.size", 7, 24)
    _number(typo["body"]["line_height"], "typography.body.line_height", 1.0, 2.6)
    if typo["body"].get("align", "justify") not in ALIGNMENTS:
        fail("theme_invalid", "theme.json: typography.body.align must be one of " + ", ".join(ALIGNMENTS))
    _number(typo["mono"]["size"], "typography.mono.size", 6, 20)
    for name, value in typo["scale"].items():
        _number(value, f"typography.scale.{name}", 6, 96)

    for name, value in tokens["color"].items():
        if not COLOR_RE.match(str(value)):
            fail("theme_invalid", f"theme.json: color.{name} must be #RRGGBB, got {value!r}.")
    for name, value in tokens["spacing"].items():
        _number(value, f"spacing.{name}", 0, 80)
    for name, value in tokens["numbering"].items():
        if value not in NUMBERING:
            fail("theme_invalid", f"theme.json: numbering.{name} must be one of {', '.join(NUMBERING)}.")
    running = tokens["running"]
    _number(running["size"], "running.size", 6, 14)
    if not COLOR_RE.match(str(running["color"])):
        fail("theme_invalid", "theme.json: running.color must be #RRGGBB.")
    if not isinstance(running.get("mirror", False), bool):
        fail("theme_invalid", "theme.json: running.mirror must be true or false.")
    for entry in tokens["page_labels"]:
        if entry.get("style") not in LABEL_STYLES:
            fail("theme_invalid", f"theme.json: page_labels style must be one of {', '.join(LABEL_STYLES)}.")
    if not 1 <= int(tokens["toc"].get("depth", 2)) <= 3:
        fail("theme_invalid", "theme.json: toc.depth must be 1, 2 or 3.")
    if not 1 <= int(tokens["outline"].get("depth", 3)) <= 6:
        fail("theme_invalid", "theme.json: outline.depth must be between 1 and 6.")
    if tokens["figures"].get("caption", "below") not in CAPTION_POSITIONS:
        fail("theme_invalid", "theme.json: figures.caption must be below or above.")
    _number(tokens["figures"].get("min_dpi", 150), "figures.min_dpi", 72, 600)
    cover = tokens.get("cover", {})
    for name in ("background", "ink"):
        if cover.get(name) and not COLOR_RE.match(str(cover[name])):
            fail("theme_invalid", f"theme.json: cover.{name} must be #RRGGBB or empty.")


def with_derived(tokens: dict[str, Any]) -> dict[str, Any]:
    """Return tokens with derived colours and geometry filled in."""
    result = copy.deepcopy(tokens)
    color = result["color"]
    color.setdefault("accent_soft", mix(color["accent"], color["surface"], 0.10))
    color.setdefault("surface_alt", mix(color["ink"], color["surface"], 0.04))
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


def save(theme_dir: Path, tokens: dict[str, Any]) -> Path:
    """Write a token set (without derived values) to ``theme/theme.json``."""
    theme_dir.mkdir(parents=True, exist_ok=True)
    stored = copy.deepcopy(tokens)
    stored["color"] = {k: v for k, v in stored["color"].items() if k in DEFAULTS["color"]}
    stored["page"] = {k: v for k, v in stored["page"].items() if k in DEFAULTS["page"]}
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
    variables: dict[str, str] = {
        "--page-w": f"{page['width_mm']}mm",
        "--page-h": f"{page['height_mm']}mm",
        "--margin-top": f"{page['margin']['top']}mm",
        "--margin-right": f"{page['margin']['right']}mm",
        "--margin-bottom": f"{page['margin']['bottom']}mm",
        "--margin-left": f"{page['margin']['left']}mm",
        "--font-body": typo["body"]["family"],
        "--fs-body": f"{typo['body']['size']}pt",
        "--lh-body": str(typo["body"]["line_height"]),
        "--body-align": typo["body"].get("align", "justify"),
        "--font-heading": typo["heading"]["family"],
        "--heading-weight": str(typo["heading"].get("weight", 700)),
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
        variables[f"--color-{name.replace('_', '-')}"] = str(value)
    lines = [":root {"]
    lines.extend(f"  {name}: {value};" for name, value in variables.items())
    lines.append("}")
    return "\n".join(lines)


def page_css(tokens: dict[str, Any]) -> str:
    """Emit literal ``@page`` rules (custom properties do not apply there)."""
    page = tokens["page"]
    margin = page["margin"]
    gutter = float(page.get("gutter", 0))
    width_mm, height_mm = page_size_mm(tokens)
    rules = [f"@page {{ size: {width_mm}mm {height_mm}mm; "
             f"margin: {margin['top']}mm {margin['right']}mm {margin['bottom']}mm {margin['left']}mm; }}"]
    if gutter > 0:
        rules.append(f"@page :left {{ margin-left: {margin['left']}mm; margin-right: {margin['right'] + gutter}mm; }}")
        rules.append(f"@page :right {{ margin-left: {margin['left'] + gutter}mm; margin-right: {margin['right']}mm; }}")
    rules.append("@page cover { margin: 0; }")
    rules.append("@page fullbleed { margin: 0; }")
    return "\n".join(rules)
