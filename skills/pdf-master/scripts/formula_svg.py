#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Render a LaTeX math expression as a vector SVG formula for a pdf-master project.

    python formula_svg.py <project> --latex "E = mc^2" [--out PATH] [--font-size PT]
                                  [--fontset NAME] [--color ROLE|HEX | --on-dark] [--json]

The expression is parsed by matplotlib mathtext (Agg backend, never a window)
and emitted as SVG with svg.fonttype = "path", so every glyph becomes a vector
path outline coloured with the resolved colour token (default color.ink, or a
--color role/hex or --on-dark). matplotlib's metadata, CSS block, white
background rectangle, ids and xlink references are stripped; the result is one
self-contained <svg role="img" aria-label="<latex>" width="<w>pt" height="<h>pt">
that uses presentation attributes only, with no external references and no
scripts. The math baseline sits depth_pt above the bottom of the image box;
inline images align it with surrounding text through
class="formula-inline" data-depth="<depth_pt>".

Default output is assets/formulas/<slug>-<sha8>.svg where <sha8> is the first
8 hex digits of SHA-256 over the canonical render parameters (normalized latex,
font_size, resolved hex color, fontset, dpi and fonttype). Identical parameters
resolve to the same path; different formulas or render parameters never
overwrite each other. Explicit --out writes exactly that path.

Honest boundary
---------------
The result is vector paths, not selectable text. The formula stays sharp at any
zoom and inside the PDF, but readers cannot select, copy or search its glyphs.
When selectable text matters, repeat the expression in plain document text or
in the figure caption. matplotlib mathtext implements a TeX math subset: it
supports \frac, \sqrt, \sum, \int, Greek letters and sub/superscripts, but not
\begin{...} environments, line breaks or CJK glyphs. Anything mathtext cannot
parse (or cannot draw without missing glyphs) fails with code
formula_unsupported.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from lxml import etree  # noqa: E402
from matplotlib import mathtext  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402

from pdfm import cli, tokens as tokens_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.project import Project, load  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8",
                    "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
FONTSETS = ("dejavusans", "dejavuserif", "cm", "stix", "stixsans")
SERIF_NAME_HINTS = ("serif", "times", "georgia", "garamond", "palatino", "book antiqua", "baskerville",
                    "cambria", "constantia", "song", "ming", "mincho", "simsun", "nsimsun")
HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX3_RE = re.compile(r"^#[0-9a-fA-F]{3}$")
HINT = ("mathtext supports a TeX math subset such as \\frac{a}{b}, \\sqrt{x}, \\sum_{i=1}^{n} x_i and \\alpha; "
        "it has no \\begin{...} environments, no line breaks and no CJK glyphs.")


def _fmt(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded == 0:
        rounded = 0.0
    text = f"{abs(rounded):.1f}".rstrip("0").rstrip(".")
    return ("-" if rounded < 0 else "") + text


def _wrap_math(source: str) -> str:
    """Wrap a bare expression in math delimiters; keep already-delimited input."""
    stripped = source.strip()
    if len(stripped) >= 2 and stripped.startswith("$") and stripped.endswith("$"):
        return stripped
    return "$" + stripped + "$"


def _normalize_latex(source: str) -> str:
    """Collapse whitespace runs without merging TeX control words."""
    return re.sub(r"\s+", " ", source.strip())


def _pt(value: str | None, fallback: float = 0.0) -> float:
    if not value:
        return fallback
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?\s*$", value)
    if not match:
        return fallback
    number = float(match.group(1))
    return number * 0.75 if match.group(2) == "px" else number


def _default_fontset(family: str) -> str:
    """Map a CSS body font stack to 'stix' for serif text or 'dejavusans' for sans text."""
    families = [part.strip().strip("\"'").lower() for part in str(family or "").split(",") if part.strip()]
    for name in families:
        if name in ("sans-serif", "system-ui", "ui-sans-serif", "monospace"):
            return "dejavusans"
        if name == "serif":
            return "stix"
        if "sans" not in name and any(hint in name for hint in SERIF_NAME_HINTS):
            return "stix"
    return "dejavusans"


def _resolve_color(tokens: dict, color_arg: str | None, on_dark: bool) -> tuple[str, str]:
    """Return (lowercase #rrggbb, role label) for the requested colour option."""
    colors = tokens.get("color") or {}
    if on_dark:
        return str(colors.get("dark_ink") or colors.get("surface") or "#ffffff").lower(), "dark_ink"
    if color_arg is None:
        return str(colors.get("ink") or "#1c1e21").lower(), "ink"
    raw = color_arg.strip()
    key = raw.lower()
    if key.startswith("color."):
        key = key[6:]
    key = key.replace("-", "_")
    if key in colors:
        value = str(colors[key])
        if not HEX6_RE.match(value):
            fail("formula_color_invalid", f"Theme colour role '{raw}' is not a #RRGGBB token: {value!r}.")
        return value.lower(), key
    hex_value = raw
    if HEX3_RE.match(hex_value):
        hex_value = "#" + "".join(ch * 2 for ch in hex_value[1:])
    if HEX6_RE.match(hex_value):
        return hex_value.lower(), "custom"
    fail("formula_color_invalid",
         f"Unknown --color value {color_arg!r}: pass a theme colour role ({', '.join(sorted(colors))}) or a #RRGGBB hex.",
         hint="Use --color ink on light surfaces or --on-dark on dark surfaces.")


def _render_matplotlib(wrapped: str, font_size: float, color: str,
                       fontset: str = "dejavusans") -> tuple[bytes, float]:
    """Render to SVG paths; return (svg bytes, math baseline depth in pt below baseline)."""
    buffer = io.BytesIO()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with matplotlib.rc_context({"svg.fonttype": "path", "mathtext.fontset": fontset}):
                depth = mathtext.math_to_image(wrapped, buffer, prop=FontProperties(size=font_size), dpi=72,
                                               format="svg", color=color)
    except Exception as exc:  # noqa: BLE001 - matplotlib raises ValueError / ParseFatalException
        reason = " ".join(str(exc).split()) or type(exc).__name__
        fail("formula_unsupported", f"matplotlib mathtext cannot render this LaTeX expression: {reason}", hint=HINT)
    for item in caught:
        message = str(item.message)
        if "does not have a glyph" in message or "missing from font" in message:
            fail("formula_unsupported",
                 f"matplotlib mathtext cannot render some characters in this expression: {message}", hint=HINT)
    return buffer.getvalue(), float(depth)


def _clean(raw: bytes, latex: str, color: str) -> tuple[etree._Element, float, float]:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                             remove_comments=True, recover=False)
    try:
        source = etree.fromstring(raw, parser)
    except etree.XMLSyntaxError as exc:
        fail("formula_unsupported", f"matplotlib produced SVG that could not be parsed: {exc}")
    width_pt = _pt(source.get("width"))
    height_pt = _pt(source.get("height"))
    view_box = source.get("viewBox") or f"0 0 {_fmt(width_pt)} {_fmt(height_pt)}"
    glyphs: dict[str, etree._Element] = {}
    for defs in source.iter(f"{{{SVG_NS}}}defs"):
        for path in defs.findall(f"{{{SVG_NS}}}path"):
            gid = path.get("id")
            if gid:
                glyphs[gid] = path
    content = None
    for group in source.iter(f"{{{SVG_NS}}}g"):
        if not group.get("transform"):
            continue
        if group.find(f"{{{SVG_NS}}}use") is not None or group.find(f"{{{SVG_NS}}}path") is not None:
            content = group
            break
    if content is None or width_pt <= 0 or height_pt <= 0:
        fail("formula_unsupported", "matplotlib produced no drawable formula geometry for this LaTeX expression.",
             hint=HINT)

    root = etree.Element(f"{{{SVG_NS}}}svg", nsmap={None: SVG_NS})
    root.set("viewBox", view_box)
    root.set("width", f"{_fmt(width_pt)}pt")
    root.set("height", f"{_fmt(height_pt)}pt")
    root.set("role", "img")
    root.set("aria-label", latex)
    root.set("fill", color)
    title = etree.SubElement(root, f"{{{SVG_NS}}}title")
    title.text = latex
    group = etree.SubElement(root, f"{{{SVG_NS}}}g")
    group.set("transform", content.get("transform") or "")

    drawn = 0
    for child in content:
        if not isinstance(child.tag, str):
            continue
        tag = etree.QName(child).localname
        if tag == "use":
            ref = (child.get(XLINK_HREF) or child.get("href") or "").lstrip("#")
            glyph = glyphs.get(ref)
            if glyph is None or not glyph.get("d"):
                continue
            path = etree.SubElement(group, f"{{{SVG_NS}}}path")
            path.set("d", glyph.get("d") or "")
            transform = " ".join(part for part in (child.get("transform"), glyph.get("transform")) if part)
            if transform:
                path.set("transform", transform)
            drawn += 1
        elif tag == "path" and child.get("d"):
            # Rules drawn directly by mathtext (fraction bars, radical bars).
            path = etree.SubElement(group, f"{{{SVG_NS}}}path")
            path.set("d", child.get("d") or "")
            if child.get("transform"):
                path.set("transform", child.get("transform") or "")
            drawn += 1
    if drawn == 0:
        fail("formula_unsupported", "matplotlib produced no drawable formula geometry for this LaTeX expression.",
             hint=HINT)
    return root, round(width_pt, 1), round(height_pt, 1)


def _slug(latex: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", latex).strip("-")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    if len(cleaned) > 48:
        cleaned = cleaned[:48].rstrip("-")
    if not cleaned:
        cleaned = "formula"
    if cleaned.upper() in WINDOWS_RESERVED:
        cleaned += "-formula"
    return cleaned


def _param_sha8(normalized_latex: str, font_size: float, color: str, fontset: str) -> str:
    key = {
        "latex": _wrap_math(normalized_latex),
        "font_size": round(float(font_size), 4),
        "color": color.lower(),
        "fontset": fontset,
        "dpi": 72,
        "fonttype": "path",
    }
    blob = json.dumps(key, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:8]


def _resolve_out(project: Project, out: str | None, default_rel: Path) -> Path:
    root = project.root.resolve()
    if out:
        candidate = Path(out).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
    else:
        candidate = root / default_rel
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        fail("output_outside_project", f"Refusing to write outside the project directory: {resolved}",
             hint="Pass --out relative to the project root, e.g. assets/formulas/energy.svg.")
    if resolved == root or resolved.is_dir():
        fail("output_is_directory", f"Output path is a directory: {resolved}",
             hint="Pass a file path such as assets/formulas/energy.svg.")
    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render a LaTeX math expression as a vector SVG formula for a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--latex", required=True, help='LaTeX math expression, e.g. "E = mc^2"')
    parser.add_argument("--out", help="Output SVG path inside the project (default: assets/formulas/<slug>-<sha8>.svg)")
    parser.add_argument("--font-size", type=float, default=None,
                        help="Font size in pt (default: theme typography.body.size)")
    parser.add_argument("--fontset", default=None, help=f"mathtext fontset: {', '.join(FONTSETS)} (default: stix for serif body, dejavusans for sans)")
    colour_group = parser.add_mutually_exclusive_group()
    colour_group.add_argument("--color", dest="color", default=None,
                              help="Theme colour role (ink, accent, ink_muted, surface, ...) or #RRGGBB hex (default: color.ink)")
    colour_group.add_argument("--on-dark", action="store_true",
                              help="Bake color.dark_ink (light ink for dark surfaces) into the SVG")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    latex = _normalize_latex(args.latex)
    if not latex:
        fail("formula_unsupported", "The LaTeX expression is empty.",
             hint='Pass a non-empty math expression, e.g. --latex "E = mc^2".')
    tokens = tokens_module.load(project.theme)

    font_size = (float(tokens["typography"]["body"]["size"])
                 if args.font_size is None else float(args.font_size))
    if not math.isfinite(font_size) or not 4.0 <= font_size <= 96.0:
        fail("formula_font_size_invalid", f"--font-size must be between 4 and 96 pt, got {args.font_size!r}.")

    fontset = args.fontset.strip().lower() if args.fontset else _default_fontset(tokens["typography"]["body"]["family"])
    if fontset not in FONTSETS:
        fail("formula_fontset_invalid", f"--fontset must be one of {', '.join(FONTSETS)}, got {args.fontset!r}.")

    color_hex, color_role = _resolve_color(tokens, args.color, bool(args.on_dark))

    raw, depth = _render_matplotlib(_wrap_math(latex), font_size, color_hex, fontset)
    root, width_pt, height_pt = _clean(raw, latex, color_hex)
    payload = (etree.tostring(root, encoding="unicode") + "\n").encode("utf-8")

    default_rel = Path("assets") / "formulas" / f"{_slug(latex)}-{_param_sha8(latex, font_size, color_hex, fontset)}.svg"
    target = _resolve_out(project, args.out, default_rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_bytes() != payload:
        target.write_bytes(payload)

    depth_pt = round(float(depth), 2)
    receipt = {
        "ok": True,
        "path": project.rel(target),
        "latex": latex,
        "bytes": len(payload),
        "width_pt": width_pt,
        "height_pt": height_pt,
        "depth_pt": depth_pt,
        "font_size": round(font_size, 4),
        "fontset": fontset,
        "color": color_hex,
        "color_role": color_role,
    }
    project.record("formula_svg.py", sys.argv[1:], {"path": receipt["path"], "bytes": len(payload)})
    emit(receipt, args.json, human=(
        f"Formula written: {receipt['path']} ({width_pt}x{height_pt} pt, depth {depth_pt} pt, {fontset}, {color_hex})"
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
