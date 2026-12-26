#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Render a LaTeX math expression as a vector SVG formula for a pdf-master project.

    python formula_svg.py <project> --latex "E = mc^2" [--out PATH] [--font-size 12] [--json]

The expression is parsed by matplotlib mathtext (Agg backend, never a window)
and emitted as SVG with svg.fonttype = "path", so every glyph becomes a vector
path outline coloured with the theme's ink token. matplotlib's metadata, CSS
block, white background rectangle, ids and xlink references are stripped; the
result is one self-contained <svg role="img" aria-label="<latex>"> that uses
presentation attributes only, with no external references and no scripts.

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
import io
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
PX_PER_PT = 96.0 / 72.0
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8",
                    "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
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


def _pt(value: str | None, fallback: float = 0.0) -> float:
    if not value:
        return fallback
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?\s*$", value)
    if not match:
        return fallback
    number = float(match.group(1))
    return number * 0.75 if match.group(2) == "px" else number


def _render_matplotlib(wrapped: str, font_size: float, color: str) -> bytes:
    buffer = io.BytesIO()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with matplotlib.rc_context({"svg.fonttype": "path"}):
                mathtext.math_to_image(wrapped, buffer, prop=FontProperties(size=font_size), dpi=72,
                                       format="svg", color=color)
    except Exception as exc:  # noqa: BLE001 - matplotlib raises ValueError / ParseFatalException
        reason = " ".join(str(exc).split()) or type(exc).__name__
        fail("formula_unsupported", f"matplotlib mathtext cannot render this LaTeX expression: {reason}", hint=HINT)
    for item in caught:
        message = str(item.message)
        if "does not have a glyph" in message or "missing from font" in message:
            fail("formula_unsupported",
                 f"matplotlib mathtext cannot render some characters in this expression: {message}", hint=HINT)
    return buffer.getvalue()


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
    root.set("width", _fmt(width_pt * PX_PER_PT))
    root.set("height", _fmt(height_pt * PX_PER_PT))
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
    parser.add_argument("--out", help="Output SVG path inside the project (default: assets/formulas/<slug>.svg)")
    parser.add_argument("--font-size", type=float, default=12.0, help="Font size in pt (default: 12)")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    latex = args.latex.strip()
    if not latex:
        fail("formula_unsupported", "The LaTeX expression is empty.",
             hint='Pass a non-empty math expression, e.g. --latex "E = mc^2".')
    font_size = float(args.font_size)
    if not math.isfinite(font_size) or not 4.0 <= font_size <= 96.0:
        fail("formula_font_size_invalid", f"--font-size must be between 4 and 96 pt, got {args.font_size!r}.")
    tokens = tokens_module.load(project.theme)
    ink = tokens["color"]["ink"]

    raw = _render_matplotlib(_wrap_math(latex), font_size, ink)
    root, width_pt, height_pt = _clean(raw, latex, ink)
    payload = (etree.tostring(root, encoding="unicode") + "\n").encode("utf-8")

    target = _resolve_out(project, args.out, Path("assets") / "formulas" / f"{_slug(latex)}.svg")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)

    receipt = {
        "ok": True,
        "path": project.rel(target),
        "latex": latex,
        "bytes": len(payload),
        "width_pt": width_pt,
        "height_pt": height_pt,
    }
    project.record("formula_svg.py", sys.argv[1:], {"path": receipt["path"], "bytes": len(payload)})
    emit(receipt, args.json, human=(
        f"Formula written: {receipt['path']} ({width_pt}x{height_pt} pt, {len(payload)} bytes)"
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
