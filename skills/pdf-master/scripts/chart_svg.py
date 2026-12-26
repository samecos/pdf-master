#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate theme-aware, deterministic vector chart SVGs for a pdf-master project.

    python chart_svg.py <project> --type bar --data data.json [--title TEXT]
                        [--out PATH] [--width 360] [--height 220]
                        [--value-labels] [--no-legend] [--json]

Chart types and data shapes
---------------------------
- bar, hbar, stacked-bar, line, area:
  {"categories": ["Q1", ...], "series": [{"name": "Revenue", "values": [1, 2, 3]}]}
- donut:     {"labels": [...], "values": [...]}
- scatter:   {"series": [{"name": "...", "points": [[x, y], ...]}]}
- waterfall: {"categories": [...], "values": [...]}  (signed deltas; a final
  running-total bar is appended automatically)

At most 12 categories (bar-like charts) and 8 slices (donut); all numbers must
be finite, list lengths must match, and lists must be non-empty. Invalid data
fails with code chart_data_invalid and a precise message.

Output
------
A single self-contained <svg> root with viewBox="0 0 W H", role="img" and an
aria-label. Text stays real <text> so it remains selectable when the SVG is
inlined in the PDF, and every visual property is expressed as a presentation
attribute (no <style>, CSS classes, scripts, <image> or <foreignObject>).
Series colours, fonts and type sizes come from theme/theme.json through
pdfm.tokens.

Reference the SVG from content as <img src="assets/charts/<name>.svg" alt="...">
inside a chart figure, or inline it as
<svg class="chart-svg" role="img" aria-label="...">.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lxml import etree  # noqa: E402

from pdfm import cli, tokens as tokens_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.project import Project, load, slugify  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
CHART_TYPES = ("bar", "hbar", "stacked-bar", "line", "area", "donut", "scatter", "waterfall")
DESCRIPTIONS = {
    "bar": "bar chart",
    "hbar": "horizontal bar chart",
    "stacked-bar": "stacked bar chart",
    "line": "line chart",
    "area": "area chart",
    "donut": "donut chart",
    "scatter": "scatter plot",
    "waterfall": "waterfall chart",
}
MAX_CATEGORIES = 12
MAX_SLICES = 8
PAD = 12.0
PX_PER_PT = 96.0 / 72.0
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8",
                    "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}


# -- numbers and text metrics -------------------------------------------------

def _format_number(value: float, decimals: int = 1) -> str:
    """Format with at most the given decimals; group thousands only >= 10000."""
    rounded = round(float(value), decimals)
    if rounded == 0:
        rounded = 0.0
    magnitude = abs(rounded)
    text = f"{magnitude:,.{decimals}f}" if magnitude >= 10000 else f"{magnitude:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("-" if rounded < 0 else "") + text


def _f(value: float) -> str:
    return _format_number(value, 1)


def _char_width(ch: str) -> float:
    """Conservative advance-width estimate in em units."""
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    if ch in "ilI.,:;'|! ":
        return 0.34
    if ch in "mwMW@":
        return 0.88
    if ch.isupper():
        return 0.68
    return 0.57


def _text_width(text: str, size: float) -> float:
    return sum(_char_width(ch) for ch in text) * size


def _truncate(text: str, size: float, max_width: float) -> str:
    """Truncate text with an ellipsis so its estimated width fits max_width."""
    if max_width <= 0:
        return ""
    if _text_width(text, size) <= max_width:
        return text
    ellipsis = "…"
    ell_w = _text_width(ellipsis, size)
    if max_width < ell_w:
        return ""
    kept: list[str] = []
    used = 0.0
    for ch in text:
        w = _char_width(ch) * size
        if used + w + ell_w > max_width:
            break
        kept.append(ch)
        used += w
    return "".join(kept).rstrip() + ellipsis


# -- validation ---------------------------------------------------------------

def _invalid(message: str, reason: str) -> NoReturn:
    fail("chart_data_invalid", message, hint="Run chart_svg.py --help for the expected data shape.",
         details={"reason": reason})


def _is_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _category_text(item: Any, index: int) -> str:
    if isinstance(item, bool) or not isinstance(item, (str, int, float)):
        _invalid(f"categories[{index}] must be a string or number, got {type(item).__name__}.", "category_invalid")
    return item if isinstance(item, str) else _format_number(float(item), 1)


def _validate_xy(data: dict[str, Any], kind: str) -> dict[str, Any]:
    categories = data.get("categories")
    if not isinstance(categories, list) or not categories:
        _invalid("'categories' must be a non-empty list.", "categories_missing")
    if len(categories) > MAX_CATEGORIES:
        _invalid(f"At most {MAX_CATEGORIES} categories are supported for {kind}, got {len(categories)}.",
                 "too_many_categories")
    cats = [_category_text(item, i) for i, item in enumerate(categories)]
    raw_series = data.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        _invalid("'series' must be a non-empty list of objects with 'name' and 'values'.", "series_missing")
    series: list[dict[str, Any]] = []
    for si, item in enumerate(raw_series):
        if not isinstance(item, dict):
            _invalid(f"series[{si}] must be an object with 'name' and 'values'.", "series_invalid")
        name = item.get("name", f"Series {si + 1}")
        if not isinstance(name, str) or not name.strip():
            _invalid(f"series[{si}].name must be a non-empty string.", "series_name_invalid")
        values = item.get("values")
        if not isinstance(values, list):
            _invalid(f"series[{si}].values must be a list of numbers.", "values_invalid")
        if len(values) != len(cats):
            _invalid(f"series[{si}].values has {len(values)} value(s) but 'categories' has {len(cats)}; "
                     "lengths must match.", "length_mismatch")
        clean: list[float] = []
        for vi, value in enumerate(values):
            if not _is_number(value):
                _invalid(f"series[{si}].values[{vi}] must be a finite number, got {value!r}.", "value_invalid")
            clean.append(float(value))
        series.append({"name": name.strip(), "values": clean})
    return {"categories": cats, "series": series}


def _validate_waterfall(data: dict[str, Any]) -> dict[str, Any]:
    categories = data.get("categories")
    if not isinstance(categories, list) or not categories:
        _invalid("'categories' must be a non-empty list.", "categories_missing")
    if len(categories) > MAX_CATEGORIES:
        _invalid(f"At most {MAX_CATEGORIES} categories are supported for waterfall, got {len(categories)}.",
                 "too_many_categories")
    cats = [_category_text(item, i) for i, item in enumerate(categories)]
    values = data.get("values")
    if not isinstance(values, list):
        _invalid("'values' must be a list of numbers.", "values_invalid")
    if len(values) != len(cats):
        _invalid(f"'values' has {len(values)} item(s) but 'categories' has {len(cats)}; lengths must match.",
                 "length_mismatch")
    clean: list[float] = []
    for vi, value in enumerate(values):
        if not _is_number(value):
            _invalid(f"values[{vi}] must be a finite number, got {value!r}.", "value_invalid")
        clean.append(float(value))
    return {"categories": cats, "values": clean}


def _validate_donut(data: dict[str, Any]) -> dict[str, Any]:
    labels = data.get("labels")
    values = data.get("values")
    if not isinstance(labels, list) or not labels:
        _invalid("'labels' must be a non-empty list.", "labels_missing")
    if not isinstance(values, list) or not values:
        _invalid("'values' must be a non-empty list of numbers.", "values_invalid")
    if len(labels) != len(values):
        _invalid(f"'labels' has {len(labels)} item(s) but 'values' has {len(values)}; lengths must match.",
                 "length_mismatch")
    if len(labels) > MAX_SLICES:
        _invalid(f"At most {MAX_SLICES} donut slices are supported, got {len(labels)}.", "too_many_slices")
    clean_labels: list[str] = []
    for li, item in enumerate(labels):
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            _invalid(f"labels[{li}] must be a string or number, got {type(item).__name__}.", "label_invalid")
        clean_labels.append(item if isinstance(item, str) else _format_number(float(item), 1))
    clean_values: list[float] = []
    for vi, value in enumerate(values):
        if not _is_number(value):
            _invalid(f"values[{vi}] must be a finite number, got {value!r}.", "value_invalid")
        if float(value) < 0:
            _invalid(f"values[{vi}] must not be negative for a donut chart (got {value!r}).", "negative_value")
        clean_values.append(float(value))
    if sum(clean_values) <= 0:
        _invalid("Donut values must sum to a positive total.", "zero_total")
    return {"labels": clean_labels, "values": clean_values}


def _validate_scatter(data: dict[str, Any]) -> dict[str, Any]:
    raw_series = data.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        _invalid("'series' must be a non-empty list of objects with 'name' and 'points'.", "series_missing")
    series: list[dict[str, Any]] = []
    for si, item in enumerate(raw_series):
        if not isinstance(item, dict):
            _invalid(f"series[{si}] must be an object with 'name' and 'points'.", "series_invalid")
        name = item.get("name", f"Series {si + 1}")
        if not isinstance(name, str) or not name.strip():
            _invalid(f"series[{si}].name must be a non-empty string.", "series_name_invalid")
        points = item.get("points")
        if not isinstance(points, list) or not points:
            _invalid(f"series[{si}].points must be a non-empty list of [x, y] pairs.", "points_invalid")
        clean: list[tuple[float, float]] = []
        for pi, point in enumerate(points):
            if (not isinstance(point, (list, tuple)) or len(point) != 2
                    or not _is_number(point[0]) or not _is_number(point[1])):
                _invalid(f"series[{si}].points[{pi}] must be a pair of finite numbers [x, y], got {point!r}.",
                         "point_invalid")
            clean.append((float(point[0]), float(point[1])))
        series.append({"name": name.strip(), "points": clean})
    return {"series": series}


def _validate(kind: str, data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        _invalid("Chart data must be a JSON object.", "not_object")
    if kind in ("bar", "hbar", "stacked-bar", "line", "area"):
        return _validate_xy(data, kind)
    if kind == "waterfall":
        return _validate_waterfall(data)
    if kind == "donut":
        return _validate_donut(data)
    return _validate_scatter(data)


def _load_data(source: str) -> tuple[Any, str]:
    if source == "-":
        try:
            raw = sys.stdin.buffer.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            _invalid(f"Data on stdin is not valid UTF-8: {exc}.", "encoding")
    else:
        path = Path(source).expanduser()
        if not path.is_file():
            fail("chart_data_invalid", f"Data file not found: {source}",
                 hint="Pass a JSON file path, or '-' to read data from stdin.", details={"reason": "data_not_found"})
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            _invalid(f"Data file could not be read as UTF-8 text: {exc}.", "encoding")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        _invalid(f"Data is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).", "json_syntax")
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return data, hashlib.sha256(canonical).hexdigest()[:16]


# -- style --------------------------------------------------------------------

@dataclass(frozen=True)
class _Style:
    ink: str
    ink_muted: str
    rule: str
    surface: str
    heading_family: str
    body_family: str
    title_size: float
    legend_size: float
    label_size: float
    weight: int
    palette: tuple[str, ...]


def _palette(tokens: dict[str, Any]) -> tuple[str, ...]:
    color = tokens["color"]
    accent, accent_2, ink, surface = color["accent"], color["accent_2"], color["ink"], color["surface"]
    return (
        accent,
        accent_2,
        tokens_module.mix(accent, ink, 0.6),
        tokens_module.mix(accent_2, ink, 0.6),
        tokens_module.mix(accent, surface, 0.45),
        tokens_module.mix(accent_2, surface, 0.45),
    )


def _style(tokens: dict[str, Any]) -> _Style:
    color, typo = tokens["color"], tokens["typography"]
    scale = typo["scale"]
    return _Style(
        ink=color["ink"],
        ink_muted=color["ink_muted"],
        rule=color["rule"],
        surface=color["surface"],
        heading_family=typo["heading"]["family"],
        body_family=typo["body"]["family"],
        title_size=round(float(scale["h4"]) * PX_PER_PT, 1),
        legend_size=round(float(scale["small"]) * PX_PER_PT, 1),
        label_size=round(float(scale["caption"]) * PX_PER_PT, 1),
        weight=int(typo["heading"].get("weight", 700) or 700),
        palette=_palette(tokens),
    )


@dataclass(frozen=True)
class _Spec:
    kind: str
    width: float
    height: float
    title: str
    value_labels: bool
    show_legend: bool


# -- scales -------------------------------------------------------------------

def _nice_ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    span = hi - lo
    if span <= 0:
        span = abs(hi) or 1.0
        hi = lo + span
    raw = span / max(1, count)
    magnitude = 10.0 ** math.floor(math.log10(raw))
    residual = raw / magnitude
    factor = 1.0 if residual <= 1.0 else 2.0 if residual <= 2.0 else 5.0 if residual <= 5.0 else 10.0
    step = factor * magnitude
    start = math.floor(lo / step + 1e-9) * step
    end = math.ceil(hi / step - 1e-9) * step
    n = int(round((end - start) / step))
    return [round(start + k * step, 10) for k in range(n + 1)]


def _value_domain(values: list[float], count: int = 5) -> tuple[list[float], float, float]:
    """Nice ticks for a zero-inclusive value axis."""
    lo_raw = min(0.0, min(values))
    hi_raw = max(0.0, max(values))
    if lo_raw == hi_raw:
        hi_raw = 1.0
    ticks = _nice_ticks(lo_raw, hi_raw, count)
    return ticks, ticks[0], ticks[-1]


def _free_domain(values: list[float], count: int = 5) -> tuple[list[float], float, float]:
    """Nice ticks for an axis that need not include zero (scatter)."""
    lo_raw, hi_raw = min(values), max(values)
    if lo_raw == hi_raw:
        pad = abs(lo_raw) * 0.1 or 1.0
        lo_raw, hi_raw = lo_raw - pad, hi_raw + pad
    ticks = _nice_ticks(lo_raw, hi_raw, count)
    return ticks, ticks[0], ticks[-1]


def _scale(lo: float, hi: float, start_px: float, end_px: float):
    """Project values onto a vertical axis (hi at top, lo at bottom)."""
    span = (hi - lo) or 1.0

    def project(value: float) -> float:
        return end_px - (value - lo) / span * (end_px - start_px)

    return project


def _scale_x(lo: float, hi: float, start_px: float, end_px: float):
    """Project values onto a horizontal axis (lo at left, hi at right)."""
    span = (hi - lo) or 1.0

    def project(value: float) -> float:
        return start_px + (value - lo) / span * (end_px - start_px)

    return project


# -- SVG primitives -----------------------------------------------------------

def _el(parent: etree._Element, tag: str, attrs: dict[str, Any] | None = None,
        text: str | None = None) -> etree._Element:
    element = etree.SubElement(parent, f"{{{SVG_NS}}}{tag}")
    for key, value in (attrs or {}).items():
        if value is None:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            element.set(key, _f(float(value)))
        else:
            element.set(key, str(value))
    if text is not None:
        element.text = text
    return element


def _label(parent: etree._Element, x: float, y: float, content: str, style: _Style, *,
           fill: str | None = None, anchor: str = "start", size: float | None = None,
           family: str | None = None, weight: int | None = None) -> etree._Element:
    attrs: dict[str, Any] = {
        "x": x,
        "y": y,
        "font-family": family or style.body_family,
        "font-size": size if size is not None else style.label_size,
        "fill": fill or style.ink_muted,
        "text-anchor": anchor,
    }
    if weight is not None:
        attrs["font-weight"] = weight
    return _el(parent, "text", attrs, text=content)


def _new_root(width: float, height: float, label: str) -> etree._Element:
    root = etree.Element(f"{{{SVG_NS}}}svg", nsmap={None: SVG_NS})
    root.set("viewBox", f"0 0 {_f(width)} {_f(height)}")
    root.set("width", _f(width))
    root.set("height", _f(height))
    root.set("role", "img")
    root.set("aria-label", label)
    _el(root, "title", {"id": "chart-title"}, text=label)
    return root


def _draw_title(root: etree._Element, style: _Style, spec: _Spec) -> float:
    """Draw the optional title and return the y coordinate where content starts."""
    if not spec.title:
        return PAD
    baseline = PAD + style.title_size * 0.82
    text = _truncate(spec.title, style.title_size, spec.width - 2 * PAD)
    _label(root, PAD, baseline, text, style, fill=style.ink, size=style.title_size,
           family=style.heading_family, weight=style.weight)
    return PAD + style.title_size + 8.0


# -- legend -------------------------------------------------------------------

def _legend_plan(items: list[tuple[str, str]], style: _Style, max_width: float) -> list[list[tuple[str, str, float]]]:
    """Wrap legend entries into rows; each entry is (truncated label, colour, width)."""
    if len(items) < 2:
        return []
    size = style.legend_size
    swatch, text_gap, entry_gap = 8.0, 5.0, 14.0
    rows: list[list[tuple[str, str, float]]] = [[]]
    cursor = 0.0
    for label, colour in items:
        text = _truncate(label, size, max(10.0, max_width - swatch - text_gap))
        width = swatch + text_gap + _text_width(text, size)
        if rows[-1] and cursor + width > max_width:
            rows.append([])
            cursor = 0.0
        rows[-1].append((text, colour, width))
        cursor += width + entry_gap
    return rows


def _legend_height(rows: list[list[tuple[str, str, float]]], style: _Style) -> float:
    return len(rows) * (style.legend_size + 6.0) if rows else 0.0


def _draw_legend(root: etree._Element, style: _Style, rows: list[list[tuple[str, str, float]]],
                 x: float, top: float) -> None:
    if not rows:
        return
    group = _el(root, "g", {"id": "chart-legend"})
    size = style.legend_size
    row_h = size + 6.0
    swatch, text_gap, entry_gap = 8.0, 5.0, 14.0
    for r, row in enumerate(rows):
        row_top = top + r * row_h
        cursor = x
        baseline = row_top + row_h / 2.0 + 0.35 * size
        for label, colour, width in row:
            _el(group, "rect", {"x": cursor, "y": row_top + (row_h - swatch) / 2.0, "width": swatch,
                                "height": swatch, "rx": 1.5, "fill": colour})
            _label(group, cursor + swatch + text_gap, baseline, label, style, fill=style.ink_muted, size=size)
            cursor += width + entry_gap


# -- shared vertical-chart layout ---------------------------------------------

@dataclass
class _Layout:
    px0: float
    px1: float
    py0: float
    py1: float
    legend_top: float
    cat_baseline: float


def _layout_vertical(width: float, height: float, content_top: float, style: _Style,
                     tick_strings: list[str], legend_rows: list[list[tuple[str, str, float]]], *,
                     value_labels: bool, has_negative: bool, end_label_width: float = 0.0) -> _Layout:
    label_size = style.label_size
    max_tick_w = max((_text_width(text, label_size) for text in tick_strings), default=0.0)
    px0 = PAD + max_tick_w + 8.0
    px1 = width - PAD - end_label_width
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    cat_band = label_size + 7.0
    neg_room = (label_size + 5.0) if (value_labels and has_negative) else 0.0
    top_room = (label_size + 5.0) if value_labels else 0.0
    py1 = height - PAD - legend_h - legend_gap - cat_band - neg_room
    py0 = content_top + top_room
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(width)}x{_f(height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    return _Layout(px0=px0, px1=px1, py0=py0, py1=py1, legend_top=height - PAD - legend_h,
                   cat_baseline=py1 + neg_room + 5.0 + 0.8 * label_size)


def _draw_y_axis(root: etree._Element, style: _Style, layout: _Layout, ticks: list[float],
                 tick_strings: list[str], project, zero_line: float | None = None) -> etree._Element:
    grid = _el(root, "g", {"id": "chart-grid"})
    for tick in ticks:
        yy = project(tick)
        _el(grid, "line", {"x1": layout.px0, "y1": yy, "x2": layout.px1, "y2": yy,
                           "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"id": "chart-axis"})
    _el(axis, "line", {"x1": layout.px0, "y1": layout.py0, "x2": layout.px0, "y2": layout.py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    base = layout.py1 if zero_line is None else zero_line
    _el(axis, "line", {"x1": layout.px0, "y1": base, "x2": layout.px1, "y2": base,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    for tick, text in zip(ticks, tick_strings):
        yy = project(tick)
        _el(axis, "line", {"x1": layout.px0 - 3.0, "y1": yy, "x2": layout.px0, "y2": yy,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        _label(axis, layout.px0 - 6.0, yy + 0.35 * style.label_size, text, style, anchor="end")
    return axis


def _draw_category_labels(root: etree._Element, style: _Style, labels: list[str], centers: list[float],
                          band_width: float, baseline: float) -> None:
    group = _el(root, "g", {"id": "chart-categories"})
    max_width = max(8.0, band_width - 4.0)
    for label, cx in zip(labels, centers):
        text = _truncate(label, style.label_size, max_width)
        if not text:
            continue
        _label(group, cx, baseline, text, style, anchor="middle")


# -- vertical charts ----------------------------------------------------------

def _render_bar(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    ticks, lo, hi = _value_domain(values)
    tick_strings = [_format_number(t, 1) for t in ticks]
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    band = (lay.px1 - lay.px0) / n
    group_w = min(band * 0.68, 72.0)
    gap = 2.0 if m > 1 else 0.0
    bar_w = max(1.5, (group_w - gap * (m - 1)) / m)
    zero = project(0.0)
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for i in range(n):
        group_x = lay.px0 + i * band + (band - (bar_w * m + gap * (m - 1))) / 2.0
        for j, s in enumerate(series):
            value = s["values"][i]
            x = group_x + j * (bar_w + gap)
            top, height = min(project(value), zero), abs(project(value) - zero)
            if height > 0.05:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w, "height": height, "fill": colors[j]})
            if labels is not None:
                cx = x + bar_w / 2.0
                if value >= 0:
                    _label(labels, cx, project(value) - 4.0, _format_number(value, 1), style,
                           fill=style.ink, anchor="middle")
                else:
                    _label(labels, cx, project(value) + 4.0 + 0.8 * style.label_size,
                           _format_number(value, 1), style, fill=style.ink, anchor="middle")
    centers = [lay.px0 + band * (i + 0.5) for i in range(n)]
    _draw_category_labels(root, style, cats, centers, band, lay.cat_baseline)
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top)
    return m, n


def _render_stacked(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    extent: list[float] = [0.0]
    for i in range(n):
        pos = neg = 0.0
        for s in series:
            value = s["values"][i]
            if value >= 0:
                pos += value
            else:
                neg += value
        extent.extend([pos, neg])
    ticks, lo, hi = _value_domain(extent)
    tick_strings = [_format_number(t, 1) for t in ticks]
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    band = (lay.px1 - lay.px0) / n
    bar_w = min(band * 0.62, 64.0)
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for i in range(n):
        x = lay.px0 + band * (i + 0.5) - bar_w / 2.0
        pos = neg = 0.0
        for j, s in enumerate(series):
            value = s["values"][i]
            start = pos if value >= 0 else neg
            end = start + value
            if value >= 0:
                pos = end
            else:
                neg = end
            top, height = min(project(start), project(end)), abs(project(end) - project(start))
            if height > 0.05:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w, "height": height, "fill": colors[j]})
        if labels is not None:
            total = pos + neg
            cx = x + bar_w / 2.0
            if total >= 0:
                _label(labels, cx, project(pos) - 4.0, _format_number(total, 1), style,
                       fill=style.ink, anchor="middle")
            else:
                _label(labels, cx, project(neg) + 4.0 + 0.8 * style.label_size,
                       _format_number(total, 1), style, fill=style.ink, anchor="middle")
    centers = [lay.px0 + band * (i + 0.5) for i in range(n)]
    _draw_category_labels(root, style, cats, centers, band, lay.cat_baseline)
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top)
    return m, n


def _render_line(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any],
                 area: bool) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    ticks, lo, hi = _value_domain(values)
    tick_strings = [_format_number(t, 1) for t in ticks]
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    last_labels = [_format_number(s["values"][-1], 1) for s in series]
    end_width = (max(_text_width(t, style.label_size) for t in last_labels) + 8.0) if spec.value_labels else 0.0
    content_top = _draw_title(root, style, spec)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0, end_label_width=end_width)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    band = (lay.px1 - lay.px0) / n
    xs = [lay.px0 + band * (i + 0.5) if n > 1 else (lay.px0 + lay.px1) / 2.0 for i in range(n)]
    zero = project(0.0)
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for j, s in enumerate(series):
        points = [(xs[i], project(v)) for i, v in enumerate(s["values"])]
        colour = colors[j]
        if area:
            d = (f"M {_f(points[0][0])} {_f(zero)} "
                 + " ".join(f"L {_f(px)} {_f(py)}" for px, py in points)
                 + f" L {_f(points[-1][0])} {_f(zero)} Z")
            _el(plot, "path", {"d": d, "fill": colour, "fill-opacity": "0.2", "stroke": "none"})
        if n > 1:
            _el(plot, "polyline", {
                "points": " ".join(f"{_f(px)},{_f(py)}" for px, py in points),
                "fill": "none", "stroke": colour, "stroke-width": 2.0,
                "stroke-linejoin": "round", "stroke-linecap": "round",
            })
        markers = _el(plot, "g", {"id": f"chart-points-{j}"})
        for px, py in points:
            _el(markers, "circle", {"cx": px, "cy": py, "r": 2.6, "fill": colour,
                                    "stroke": style.surface, "stroke-width": 1.2})
        if labels is not None:
            lx, ly = points[-1]
            _label(labels, lx + 6.0, ly + 0.35 * style.label_size, last_labels[j], style,
                   fill=style.ink, anchor="start")
    _draw_category_labels(root, style, cats, xs, band, lay.cat_baseline)
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top)
    return m, n


def _render_waterfall(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any],
                      total_label: str) -> tuple[int, int]:
    cats = list(data["categories"]) + [total_label]
    values = data["values"]
    n = len(values)
    steps: list[tuple[float, float]] = []
    running = 0.0
    for value in values:
        steps.append((running, running + value))
        running += value
    total = running
    extent = [0.0, total]
    for start, end in steps:
        extent.extend([start, end])
    ticks, lo, hi = _value_domain(extent)
    tick_strings = [_format_number(t, 1) for t in ticks]
    content_top = _draw_title(root, style, spec)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, [],
                           value_labels=spec.value_labels, has_negative=lo < 0)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    palette = style.palette
    rise_color, fall_color, total_color = palette[0], palette[1], palette[2]
    count = n + 1
    band = (lay.px1 - lay.px0) / count
    bar_w = min(band * 0.6, 56.0)
    centers = [lay.px0 + band * (i + 0.5) for i in range(count)]
    connectors = _el(root, "g", {"id": "chart-connectors"})
    for i in range(n - 1):
        end_y = project(steps[i][1])
        _el(connectors, "line", {"x1": centers[i] + bar_w / 2.0, "y1": end_y,
                                 "x2": centers[i + 1] - bar_w / 2.0, "y2": end_y,
                                 "stroke": style.rule, "stroke-width": 1.0, "stroke-dasharray": "3 2"})
    if n >= 1:
        end_y = project(total)
        _el(connectors, "line", {"x1": centers[n - 1] + bar_w / 2.0, "y1": end_y,
                                 "x2": centers[n] - bar_w / 2.0, "y2": end_y,
                                 "stroke": style.rule, "stroke-width": 1.0, "stroke-dasharray": "3 2"})
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for i in range(count):
        x = centers[i] - bar_w / 2.0
        if i < n:
            start, end = steps[i]
            value = values[i]
            colour = rise_color if value >= 0 else fall_color
            top, height = min(project(start), project(end)), abs(project(end) - project(start))
            if height > 0.05:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w, "height": height, "fill": colour})
            if labels is not None:
                text = ("+" if value > 0 else "") + _format_number(value, 1)
                if value >= 0:
                    _label(labels, centers[i], project(end) - 4.0, text, style, fill=style.ink, anchor="middle")
                else:
                    _label(labels, centers[i], project(end) + 4.0 + 0.8 * style.label_size, text, style,
                           fill=style.ink, anchor="middle")
        else:
            start, end = 0.0, total
            top, height = min(project(start), project(end)), abs(project(end) - project(start))
            if height > 0.05:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w, "height": height, "fill": total_color})
            if labels is not None:
                if total >= 0:
                    _label(labels, centers[i], project(total) - 4.0, _format_number(total, 1), style,
                           fill=style.ink, anchor="middle")
                else:
                    _label(labels, centers[i], project(total) + 4.0 + 0.8 * style.label_size,
                           _format_number(total, 1), style, fill=style.ink, anchor="middle")
    _draw_category_labels(root, style, cats, centers, band, lay.cat_baseline)
    return 1, n


# -- horizontal bars ----------------------------------------------------------

def _render_hbar(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    ticks, lo, hi = _value_domain(values)
    tick_strings = [_format_number(t, 1) for t in ticks]
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    label_size = style.label_size
    max_label_limit = max(24.0, min((spec.width - 2 * PAD) * 0.30, 96.0))
    cat_texts = [_truncate(cat, label_size, max_label_limit) for cat in cats]
    max_cat_w = max((_text_width(t, label_size) for t in cat_texts), default=0.0)
    all_labels = [_format_number(v, 1) for v in values]
    lab_w = max((_text_width(t, label_size) for t in all_labels), default=0.0) if spec.value_labels else 0.0
    neg_reserve = (lab_w + 7.0) if (spec.value_labels and lo < 0) else 0.0
    pos_reserve = (lab_w + 7.0) if (spec.value_labels and hi > 0) else 0.0
    px0 = PAD + max_cat_w + 8.0 + neg_reserve
    px1 = spec.width - PAD - pos_reserve
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    x_band = label_size + 7.0
    py1 = spec.height - PAD - legend_h - legend_gap - x_band
    py0 = content_top
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    project = _scale_x(lo, hi, px0, px1)
    grid = _el(root, "g", {"id": "chart-grid"})
    for tick in ticks:
        xx = project(tick)
        _el(grid, "line", {"x1": xx, "y1": py0, "x2": xx, "y2": py1,
                           "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"id": "chart-axis"})
    zero_x = project(0.0)
    _el(axis, "line", {"x1": zero_x, "y1": py0, "x2": zero_x, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    _el(axis, "line", {"x1": px0, "y1": py1, "x2": px1, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    tick_baseline = py1 + 5.0 + 0.8 * label_size
    for tick, text in zip(ticks, tick_strings):
        xx = project(tick)
        _el(axis, "line", {"x1": xx, "y1": py1, "x2": xx, "y2": py1 + 3.0,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        tw = _text_width(text, label_size)
        lx = min(max(xx, PAD + tw / 2.0), spec.width - PAD - tw / 2.0)
        _label(axis, lx, tick_baseline, text, style, anchor="middle")
    band = (py1 - py0) / n
    group_h = min(band * 0.68, 56.0)
    gap = 2.0 if m > 1 else 0.0
    bar_h = max(1.5, (group_h - gap * (m - 1)) / m)
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for i in range(n):
        row_top = py0 + i * band + (band - (bar_h * m + gap * (m - 1))) / 2.0
        for j, s in enumerate(series):
            value = s["values"][i]
            y = row_top + j * (bar_h + gap)
            left = min(project(0.0), project(value))
            width = abs(project(value) - project(0.0))
            if width > 0.05:
                _el(plot, "rect", {"x": left, "y": y, "width": width, "height": bar_h, "fill": colors[j]})
            if labels is not None:
                cy = y + bar_h / 2.0 + 0.35 * label_size
                if value >= 0:
                    _label(labels, project(value) + 5.0, cy, _format_number(value, 1), style,
                           fill=style.ink, anchor="start")
                else:
                    _label(labels, project(value) - 5.0, cy, _format_number(value, 1), style,
                           fill=style.ink, anchor="end")
    cat_group = _el(root, "g", {"id": "chart-categories"})
    for i, text in enumerate(cat_texts):
        if not text:
            continue
        cy = py0 + band * (i + 0.5) + 0.35 * label_size
        _label(cat_group, px0 - 8.0 - neg_reserve, cy, text, style, anchor="end")
    _draw_legend(root, style, legend_rows, PAD, spec.height - PAD - legend_h)
    return m, n


# -- scatter ------------------------------------------------------------------

def _render_scatter(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    series = data["series"]
    m = len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    xs_all = [p[0] for s in series for p in s["points"]]
    ys_all = [p[1] for s in series for p in s["points"]]
    xticks, xlo, xhi = _free_domain(xs_all)
    yticks, ylo, yhi = _free_domain(ys_all)
    x_strs = [_format_number(t, 1) for t in xticks]
    y_strs = [_format_number(t, 1) for t in yticks]
    label_size = style.label_size
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    max_y_w = max(_text_width(t, label_size) for t in y_strs)
    val_strs = [_format_number(y, 1) for y in ys_all]
    val_w = (max(_text_width(t, label_size) for t in val_strs) + 8.0) if spec.value_labels else 0.0
    px0 = PAD + max_y_w + 8.0
    px1 = spec.width - PAD - val_w
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    py1 = spec.height - PAD - legend_h - legend_gap - (label_size + 7.0)
    py0 = content_top + ((label_size + 5.0) if spec.value_labels else 0.0)
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    x_proj = _scale_x(xlo, xhi, px0, px1)
    y_proj = _scale(ylo, yhi, py0, py1)
    grid = _el(root, "g", {"id": "chart-grid"})
    for tick in xticks:
        xx = x_proj(tick)
        _el(grid, "line", {"x1": xx, "y1": py0, "x2": xx, "y2": py1, "stroke": style.rule, "stroke-width": 1.0})
    for tick in yticks:
        yy = y_proj(tick)
        _el(grid, "line", {"x1": px0, "y1": yy, "x2": px1, "y2": yy, "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"id": "chart-axis"})
    _el(axis, "line", {"x1": px0, "y1": py0, "x2": px0, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    _el(axis, "line", {"x1": px0, "y1": py1, "x2": px1, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    for tick, text in zip(yticks, y_strs):
        yy = y_proj(tick)
        _el(axis, "line", {"x1": px0 - 3.0, "y1": yy, "x2": px0, "y2": yy,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        _label(axis, px0 - 6.0, yy + 0.35 * label_size, text, style, anchor="end")
    x_baseline = py1 + 5.0 + 0.8 * label_size
    for tick, text in zip(xticks, x_strs):
        xx = x_proj(tick)
        _el(axis, "line", {"x1": xx, "y1": py1, "x2": xx, "y2": py1 + 3.0,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        tw = _text_width(text, label_size)
        lx = min(max(xx, PAD + tw / 2.0), spec.width - PAD - tw / 2.0)
        _label(axis, lx, x_baseline, text, style, anchor="middle")
    plot = _el(root, "g", {"id": "chart-series"})
    labels = _el(root, "g", {"id": "chart-value-labels"}) if spec.value_labels else None
    for j, s in enumerate(series):
        markers = _el(plot, "g", {"id": f"chart-points-{j}"})
        for x, y in s["points"]:
            cx, cy = x_proj(x), y_proj(y)
            _el(markers, "circle", {"cx": cx, "cy": cy, "r": 3.0, "fill": colors[j]})
            if labels is not None:
                _label(labels, cx + 5.0, cy - 5.0, _format_number(y, 1), style, fill=style.ink, anchor="start")
    _draw_legend(root, style, legend_rows, PAD, spec.height - PAD - legend_h)
    return m, len(xs_all)


# -- donut --------------------------------------------------------------------

def _polar(cx: float, cy: float, radius: float, angle: float) -> tuple[float, float]:
    rad = math.radians(angle)
    return cx + radius * math.cos(rad), cy + radius * math.sin(rad)


def _donut_path(cx: float, cy: float, r_out: float, r_in: float, a0: float, a1: float) -> str:
    ro, ri = _f(r_out), _f(r_in)

    def pt(pair: tuple[float, float]) -> str:
        return f"{_f(pair[0])} {_f(pair[1])}"

    p0 = _polar(cx, cy, r_out, a0)
    p1 = _polar(cx, cy, r_out, a1)
    q1 = _polar(cx, cy, r_in, a1)
    q0 = _polar(cx, cy, r_in, a0)
    if a1 - a0 >= 359.999:
        pm = _polar(cx, cy, r_out, a0 + 180.0)
        qm = _polar(cx, cy, r_in, a0 + 180.0)
        return (f"M {pt(p0)} A {ro} {ro} 0 1 1 {pt(pm)} A {ro} {ro} 0 1 1 {pt(p0)} Z "
                f"M {pt(q0)} A {ri} {ri} 0 1 0 {pt(qm)} A {ri} {ri} 0 1 0 {pt(q0)} Z")
    large = 1 if (a1 - a0) > 180.0 else 0
    return (f"M {pt(p0)} A {ro} {ro} 0 {large} 1 {pt(p1)} L {pt(q1)} "
            f"A {ri} {ri} 0 {large} 0 {pt(q0)} Z")


def _render_donut(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    labels, values = data["labels"], data["values"]
    n = len(labels)
    total = sum(values)
    palette = style.palette
    colors = [palette[i % len(palette)] for i in range(n)]
    content_top = _draw_title(root, style, spec)
    legend_items = list(zip(labels, colors))
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    area_bottom = (spec.height - PAD - legend_h - legend_gap) if legend_rows else (spec.height - PAD)
    avail_h = area_bottom - content_top
    label_size = style.label_size

    def percent(value: float) -> str:
        return _format_number(value / total * 100.0, 1) + "%"

    max_pct_w = max(_text_width(percent(v), label_size) for v in values if v > 0) if spec.value_labels else 0.0
    side_room = (max_pct_w + 7.0) if spec.value_labels else 2.0
    vert_room = (7.0 + 0.9 * label_size) if spec.value_labels else 2.0
    r_out = min((spec.width - 2 * PAD) / 2.0 - side_room, avail_h / 2.0 - vert_room)
    if r_out < 8.0 or avail_h < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this donut chart.",
             hint="Increase --width or --height (defaults: 360x220).")
    r_in = r_out * 0.58
    cx = spec.width / 2.0
    cy = content_top + avail_h / 2.0
    slices = _el(root, "g", {"id": "chart-slices"})
    angle = -90.0
    mids: list[tuple[float, float]] = []
    for i, value in enumerate(values):
        if value <= 0:
            mids.append((0.0, 0.0))
            continue
        sweep = 360.0 * value / total
        d = _donut_path(cx, cy, r_out, r_in, angle, angle + sweep)
        _el(slices, "path", {"id": f"chart-slice-{i}", "d": d, "fill": colors[i],
                             "stroke": style.surface, "stroke-width": 1.2})
        mids.append((angle, sweep))
        angle += sweep
    if spec.value_labels:
        labels_group = _el(root, "g", {"id": "chart-value-labels"})
        r_lab = r_out + 6.0
        for i, (a0, sweep) in enumerate(mids):
            if sweep <= 0:
                continue
            rad = math.radians(a0 + sweep / 2.0)
            lx = cx + r_lab * math.cos(rad)
            ly = cy + r_lab * math.sin(rad)
            anchor = "start" if math.cos(rad) >= 0 else "end"
            _label(labels_group, lx, ly + 0.35 * label_size, percent(values[i]), style,
                   fill=style.ink, anchor=anchor)
    _draw_legend(root, style, legend_rows, PAD, spec.height - PAD - legend_h)
    return 1, n


# -- dispatch -----------------------------------------------------------------

def _render(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any],
            total_label: str) -> tuple[int, int]:
    kind = spec.kind
    if kind == "bar":
        return _render_bar(root, spec, style, data)
    if kind == "hbar":
        return _render_hbar(root, spec, style, data)
    if kind == "stacked-bar":
        return _render_stacked(root, spec, style, data)
    if kind == "line":
        return _render_line(root, spec, style, data, area=False)
    if kind == "area":
        return _render_line(root, spec, style, data, area=True)
    if kind == "waterfall":
        return _render_waterfall(root, spec, style, data, total_label)
    if kind == "donut":
        return _render_donut(root, spec, style, data)
    return _render_scatter(root, spec, style, data)


# -- paths --------------------------------------------------------------------

def _slug(text: str, fallback: str) -> str:
    slug = slugify(text)[:60].strip("-.") or slugify(fallback) or "figure"
    if slug.upper() in WINDOWS_RESERVED:
        slug += "-chart"
    return slug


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
             hint="Pass --out relative to the project root, e.g. assets/charts/revenue.svg.")
    if resolved == root or resolved.is_dir():
        fail("output_is_directory", f"Output path is a directory: {resolved}",
             hint="Pass a file path such as assets/charts/revenue.svg.")
    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a theme-aware vector chart SVG for a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--type", dest="kind", required=True, help="Chart type: " + ", ".join(CHART_TYPES))
    parser.add_argument("--data", required=True, help="Chart data as a JSON file, or '-' to read stdin")
    parser.add_argument("--title", default="", help="Chart title (also names the default output file)")
    parser.add_argument("--out", help="Output SVG path inside the project (default: assets/charts/<slug>.svg)")
    parser.add_argument("--width", type=float, default=360.0, help="Canvas width in px (default: 360)")
    parser.add_argument("--height", type=float, default=220.0, help="Canvas height in px (default: 220)")
    parser.add_argument("--value-labels", action="store_true", help="Label values above bars / at line ends")
    parser.add_argument("--no-legend", action="store_true", help="Never draw the legend")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    if args.kind not in CHART_TYPES:
        fail("chart_type_unknown", f"Unknown chart type '{args.kind}'.",
             hint="Supported types: " + ", ".join(CHART_TYPES) + ".")
    width, height = float(args.width), float(args.height)
    for name, value, raw in (("width", width, args.width), ("height", height, args.height)):
        if not math.isfinite(value) or not 120.0 <= value <= 2400.0:
            fail("chart_size_invalid", f"--{name} must be between 120 and 2400 px, got {raw!r}.")
    width, height = round(width, 1), round(height, 1)

    data_source = args.data
    if data_source != "-" and not Path(data_source).expanduser().is_absolute():
        candidate = project.root / data_source
        if candidate.is_file():
            data_source = str(candidate)
    data, digest = _load_data(data_source)
    normalized = _validate(args.kind, data)
    tokens = tokens_module.load(project.theme)
    style = _style(tokens)
    title = " ".join((args.title or "").split())
    spec = _Spec(kind=args.kind, width=width, height=height, title=title,
                 value_labels=bool(args.value_labels), show_legend=not args.no_legend)
    label = title or DESCRIPTIONS[args.kind]
    root = _new_root(width, height, label)
    language = str(project.document.get("language") or "zh-CN").lower()
    total_label = "合计" if language.startswith("zh") else "Total"
    series_count, category_count = _render(root, spec, style, normalized, total_label)
    payload = (etree.tostring(root, encoding="unicode") + "\n").encode("utf-8")

    slug = _slug(title or args.kind, fallback=args.kind)
    target = _resolve_out(project, args.out, Path("assets") / "charts" / f"{slug}.svg")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)

    receipt = {
        "ok": True,
        "path": project.rel(target),
        "type": args.kind,
        "series": series_count,
        "categories": category_count,
        "bytes": len(payload),
        "data_sha256": digest,
    }
    project.record("chart_svg.py", sys.argv[1:], {"path": receipt["path"], "type": args.kind, "bytes": len(payload)})
    emit(receipt, args.json, human=(
        f"Chart written: {receipt['path']} ({args.kind}, {series_count} series, {category_count} categories, "
        f"{len(payload)} bytes, sha256 {digest})"
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
