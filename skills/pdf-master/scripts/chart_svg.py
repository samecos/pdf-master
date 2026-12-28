#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate theme-aware, deterministic vector chart SVGs for a pdf-master project.

    python chart_svg.py <project> --type bar --data data.json [--title TEXT]
                        [--out PATH] [--width 360] [--height 220]
                        [--value-labels | --no-value-labels] [--no-legend]
                        [--unit TEXT] [--zero-baseline] [--kinds delta,total,...] [--json]

Chart types and data shapes
---------------------------
- bar, hbar, stacked-bar, line, area:
  {"categories": ["Q1", ...], "series": [{"name": "Revenue", "values": [1, 2, 3]}]}
- donut:     {"labels": [...], "values": [...]}  (negative values rejected; value == 0
  entries draw no slice, legend entry or outer label)
- scatter:   {"series": [{"name": "...", "points": [[x, y], ...], "annotate": [0, 2]}]}
  ("annotate" point indices optional; default draws no per-point value labels)
- waterfall: {"categories": [...], "values": [...], "kinds": ["total", "delta", ...]}
  Default kinds are all "delta" (signed increments accumulated from 0; a running-total
  bar is appended only when the last kind is not "total"). "total" bars draw from 0 to
  their value (running total, never re-accumulated); a "total" after index 0 must match
  the running sum, otherwise fails with chart_data_invalid (waterfall_total_mismatch).

Optional data keys / CLI options:
- "unit" / --unit: axis unit label drawn at top-left in ink_muted (Cartesian charts only;
  preserved in normalized data and drawn, so it changes pixels and data_sha256 together).
- "zero_baseline" / --zero-baseline / --no-zero-baseline: line defaults to adaptive
  non-zero domain (false), area keeps zero baseline default (true).
- "annotate" on scatter series: explicit point indices to label. --value-labels labels
  scatter points with anti-collision placement and waterfall deltas/totals by default.

Limits: at most 12 categories (bar-like and waterfall), 8 slices (donut) and 8 series
(bar-like, line/area and scatter); palette has 8 perceptually spaced colours so colours
never wrap within limits. Invalid data fails with code chart_data_invalid and a reason.

Output
------
A single self-contained <svg> root with viewBox="0 0 W H", role="img" and an aria-label
(root has no id attribute, and no internal node carries an id attribute; parts are tagged
with data-chart-part="..." so inline copies never trigger duplicate_id). Text stays real
<text> so it remains selectable, and every visual property is a presentation attribute
(no <style>, CSS classes, scripts, <image> or <foreignObject>). Series colours, fonts and
type sizes come from theme/theme.json through pdfm.tokens.

Reference the SVG from content as <img src="assets/charts/<name>.svg" alt="...">
inside a chart figure, or inline it as
<svg class="chart-svg" role="img" aria-label="..."> (when pasting inline, keep root
attributes and inner nodes; chart_svg output carries no id attributes to collide).
"""
from __future__ import annotations

import argparse
import colorsys
import hashlib
import itertools
import json
import math
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lxml import etree  # noqa: E402

from pdfm import cli, tokens as tokens_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, fail  # noqa: E402
from pdfm.paths import posix  # noqa: E402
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
MAX_SERIES = 8
PALETTE_SIZE = 8
MIN_DONUT_LABEL_SHARE = 0.03
DATA_SIZE_FRACTIONS = {"small": 0.35, "medium": 0.55, "large": 0.80, "full": 1.0}
LINE_DASHES = ("", "6 3", "2 2", "8 3 2 3", "10 3", "4 2", "12 4 2 4", "2 1 5 2")
PAD = 12.0
PX_PER_PT = 96.0 / 72.0
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8",
                    "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}


# -- numbers and text metrics -------------------------------------------------

def _format_number(value: float, decimals: int = 1, *, group_threshold: float = 10000.0) -> str:
    """Format with at most ``decimals`` decimals; group thousands >= ``group_threshold``."""
    rounded = round(float(value), max(0, int(decimals)))
    if rounded == 0:
        rounded = 0.0
    magnitude = abs(rounded)
    text = (f"{magnitude:,.{decimals}f}" if magnitude >= group_threshold
            else f"{magnitude:.{decimals}f}")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("-" if rounded < 0 else "") + text


def _f(value: float) -> str:
    """Geometry coordinate precision (1 decimal) — intentionally independent of labels."""
    return _format_number(value, 1)


def _decimals_for_step(step: float) -> int:
    step = abs(float(step))
    if step <= 0 or not math.isfinite(step):
        return 1
    return max(0, -int(math.floor(math.log10(step) + 1e-9)))


def _tick_strings(ticks: list[float]) -> list[str]:
    """Format axis ticks with step-derived decimals, pairwise distinct strings, unified grouping."""
    if not ticks:
        return []
    step = abs(ticks[1] - ticks[0]) if len(ticks) > 1 else abs(ticks[0]) or 1.0
    decimals = _decimals_for_step(step)
    labels = [_format_number(t, decimals, group_threshold=1000.0) for t in ticks]
    while len(set(labels)) < len(labels) and decimals < 8:
        decimals += 1
        labels = [_format_number(t, decimals, group_threshold=1000.0) for t in ticks]
    return labels


def _data_decimals(values: list[float], cap: int = 4) -> int:
    for d in range(cap + 1):
        if all(abs(round(v, d) - v) <= 1e-9 * max(1.0, abs(v)) for v in values):
            return d
    return cap


def _value_decimals(values: list[float], ticks: list[float]) -> int:
    step_dec = _decimals_for_step(abs(ticks[1] - ticks[0])) if len(ticks) > 1 else 1
    return max(step_dec, _data_decimals(values))


def _format_value(value: float, decimals: int) -> str:
    """Value label formatting: thousands >= 1000, and non-zero never rounds to '0' / '-0'."""
    dec = max(0, int(decimals))
    text = _format_number(value, dec, group_threshold=1000.0)
    while value != 0 and float(text.replace(",", "")) == 0.0 and dec < 6:
        dec += 1
        text = _format_number(value, dec, group_threshold=1000.0)
    return text


_CHAR_DIGITS = frozenset("0123456789")


def _char_width(ch: str, *, bold: bool = False) -> float:
    """Conservative advance-width estimate in em units.

    Nominal advances measured from Chromium PDF text spans and getBBox advances across all
    eight theme stacks; em dash / ellipsis / arrows are 1.0em, curly quotes stay at real width
    (0.50em, 0.53em bold), digits 0.62em (0.67em bold, covering Georgia/Cambria wide figures).
    """
    cp = ord(ch)
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    if cp in (0x2014, 0x2026) or 0x2190 <= cp <= 0x21FF:
        return 1.0
    if 0x2460 <= cp <= 0x24FF or 0x25A0 <= cp <= 0x25FF or cp in (0x2605, 0x2606, 0x2713, 0x2714, 0x2715, 0x2716):
        return 1.02
    if ch in "“”":
        return 0.53 if bold else 0.50
    if ch in "‘’":
        return 0.36
    if ch == "–":
        return 0.64
    if ch in _CHAR_DIGITS:
        return 0.67 if bold else 0.62
    if ch in "ilI.,'":
        return 0.35
    if ch in ":;!":
        return 0.40
    if ch == " ":
        return 0.28
    if ch in "W@":
        return 1.20 if bold else 1.10
    if ch == "M":
        return 1.05
    if ch in "mw":
        return 1.03
    if ch == "%":
        return 0.93
    if ch in "+×÷":
        return 0.74
    if ch in "¥$":
        return 0.79
    if ch in "-/":
        return 0.50
    if ch in "()[]{}":
        return 0.46
    if ch.isupper():
        return 0.86
    return 0.63


def _text_width(text: str, size: float, *, bold: bool = False) -> float:
    return sum(_char_width(ch, bold=bold) for ch in text) * size


def _truncate(text: str, size: float, max_width: float, *, bold: bool = False) -> str:
    """Truncate text with an ellipsis (1.0em width) so its estimated width fits max_width."""
    if max_width <= 0:
        return ""
    if _text_width(text, size, bold=bold) <= max_width:
        return text
    ellipsis = "…"
    ell_w = _text_width(ellipsis, size, bold=bold)
    if max_width < ell_w:
        return ""
    kept: list[str] = []
    used = 0.0
    for ch in text:
        w = _char_width(ch, bold=bold) * size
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


def _validate_unit(data: dict[str, Any], kind: str) -> str:
    raw = data.get("unit", "")
    if raw is None:
        return ""
    if not isinstance(raw, str):
        _invalid(f"'unit' must be a string, got {type(raw).__name__}.", "unit_invalid")
    unit = " ".join(raw.split())
    if unit and kind == "donut":
        _invalid("'unit' is only supported on Cartesian axis charts, not donut.", "unit_unsupported")
    return unit


def _validate_series_cap(raw_series: list[Any], kind: str) -> None:
    if len(raw_series) > MAX_SERIES:
        _invalid(f"At most {MAX_SERIES} series are supported for {kind}, got {len(raw_series)}.",
                 "too_many_series")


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
    _validate_series_cap(raw_series, kind)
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
    out: dict[str, Any] = {"categories": cats, "series": series, "unit": _validate_unit(data, kind)}
    if kind in ("line", "area") and "zero_baseline" in data:
        zb = data["zero_baseline"]
        if not isinstance(zb, bool):
            _invalid(f"'zero_baseline' must be a boolean, got {type(zb).__name__}.", "zero_baseline_invalid")
        out["zero_baseline"] = zb
    return out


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
    raw_kinds = data.get("kinds")
    if raw_kinds is None:
        kinds = ["delta"] * len(cats)
    else:
        if isinstance(raw_kinds, str):
            items = [part.strip() for part in raw_kinds.split(",") if part.strip() != ""]
        elif isinstance(raw_kinds, list):
            items = raw_kinds
        else:
            _invalid("'kinds' must be a list of 'delta'/'total' strings (or a comma-separated string).",
                     "waterfall_kind_invalid")
        if len(items) != len(cats):
            _invalid(f"'kinds' has {len(items)} item(s) but 'categories' has {len(cats)}; lengths must match.",
                     "length_mismatch")
        kinds = []
        for ki, k in enumerate(items):
            if not isinstance(k, str) or k.strip().lower() not in ("delta", "total"):
                _invalid(f"kinds[{ki}] must be 'delta' or 'total', got {k!r}.", "waterfall_kind_invalid")
            kinds.append(k.strip().lower())
    unit = _validate_unit(data, "waterfall")
    _waterfall_plan(cats, clean, kinds, "Total")  # validate explicit totals vs running sum
    return {"categories": cats, "values": clean, "kinds": kinds, "unit": unit}


def _waterfall_plan(cats: list[str], values: list[float], kinds: list[str], total_label: str
                    ) -> list[tuple[str, str, float, float, float]]:
    """Build (label, kind, value, start, end) bars for waterfall input + optional auto total."""
    bars: list[tuple[str, str, float, float, float]] = []
    running = 0.0
    for i, (label, value, kind) in enumerate(zip(cats, values, kinds)):
        if kind == "total":
            if i > 0:
                tolerance = max(1e-6, abs(running) * 1e-9)
                if abs(value - running) > tolerance:
                    _invalid(
                        f"Waterfall total value {value:g} at index {i} ({label}) does not match "
                        f"running total {round(running, 10):g}.",
                        "waterfall_total_mismatch",
                    )
            running = float(value)
            bars.append((label, "total", float(value), 0.0, float(value)))
        else:
            start = running
            running += float(value)
            bars.append((label, "delta", float(value), start, running))
    if kinds and kinds[-1] != "total":
        bars.append((total_label, "total", running, 0.0, running))
    return bars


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
    _validate_unit(data, "donut")
    return {"labels": clean_labels, "values": clean_values}


def _validate_scatter(data: dict[str, Any]) -> dict[str, Any]:
    raw_series = data.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        _invalid("'series' must be a non-empty list of objects with 'name' and 'points'.", "series_missing")
    series: list[dict[str, Any]] = []
    _validate_series_cap(raw_series, "scatter")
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
        entry: dict[str, Any] = {"name": name.strip(), "points": clean}
        if "annotate" in item:
            raw_ann = item["annotate"]
            if not isinstance(raw_ann, list):
                _invalid(f"series[{si}].annotate must be a list of point indices.", "annotate_invalid")
            indices: list[int] = []
            for idx in raw_ann:
                if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(clean):
                    _invalid(f"series[{si}].annotate index {idx!r} is not an integer in 0..{len(clean) - 1}.",
                             "annotate_invalid")
                if idx not in indices:
                    indices.append(idx)
            entry["annotate"] = indices
        series.append(entry)
    out = {"series": series, "unit": _validate_unit(data, "scatter")}
    return out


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


def _prepare_data(kind: str, data: Any, *, unit: str | None = None,
                  kinds: list[str] | str | None = None,
                  zero_baseline: bool | None = None) -> dict[str, Any]:
    """Apply explicit option overrides to data, validate and normalize into effective render data."""
    if not isinstance(data, dict):
        _invalid("Chart data must be a JSON object.", "not_object")
    payload = dict(data)
    if unit is not None:
        if not isinstance(unit, str):
            _invalid("--unit must be a string.", "unit_invalid")
        payload["unit"] = unit
    if kinds is not None:
        if kind != "waterfall":
            _invalid("--kinds / 'kinds' is only supported for waterfall charts.", "kinds_unsupported")
        payload["kinds"] = kinds
    if zero_baseline is not None:
        if kind not in ("line", "area"):
            _invalid("--zero-baseline is only supported for line and area charts.", "zero_baseline_unsupported")
        payload["zero_baseline"] = bool(zero_baseline)
    normalized = _validate(kind, payload)
    if kind in ("line", "area"):
        zb = normalized.get("zero_baseline")
        normalized["zero_baseline"] = (kind == "area") if zb is None else bool(zb)
    return normalized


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

def _hex_rgb01(col: str) -> tuple[float, float, float]:
    return int(col[1:3], 16) / 255.0, int(col[3:5], 16) / 255.0, int(col[5:7], 16) / 255.0


def _contrast_exact(a: str, b: str) -> float:
    la = tokens_module.relative_luminance(a)
    lb = tokens_module.relative_luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _srgb_to_lab(col: str) -> tuple[float, float, float]:
    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(v) for v in _hex_rgb01(col))
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(v: float) -> float:
        return v ** (1.0 / 3.0) if v > (6.0 / 29.0) ** 3 else (29.0 / 6.0) ** 2 * v / 3.0 + 4.0 / 29.0

    fx, fy, fz = f(x), f(y), f(z)
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


def _chroma(col: str) -> float:
    _, a, b = _srgb_to_lab(col)
    return math.hypot(a, b)


def _delta_e00(c1: str, c2: str) -> float:
    """CIEDE2000 perceptual colour difference (hue/chroma aware, not WCAG luminance ratio)."""
    L1, a1, b1 = _srgb_to_lab(c1)
    L2, a2, b2 = _srgb_to_lab(c2)
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cbar = (C1 + C2) / 2.0
    G = 0.5 * (1.0 - math.sqrt(Cbar ** 7 / (Cbar ** 7 + 25.0 ** 7))) if Cbar > 0 else 0.0
    a1p, a2p = (1.0 + G) * a1, (1.0 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)

    def hp(a: float, b: float) -> float:
        if a == 0 and b == 0:
            return 0.0
        h = math.degrees(math.atan2(b, a))
        return h if h >= 0 else h + 360.0

    h1p, h2p = hp(a1p, b1), hp(a2p, b2)
    dLp, dCp = L2 - L1, C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    else:
        dhp = h2p - h1p
        if dhp > 180:
            dhp -= 360.0
        elif dhp < -180:
            dhp += 360.0
    dHp = 2.0 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2.0))
    Lbarp, Cbarp2 = (L1 + L2) / 2.0, (C1p + C2p) / 2.0
    if C1p * C2p == 0:
        hbarp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbarp = (h1p + h2p) / 2.0
    elif h1p + h2p < 360:
        hbarp = (h1p + h2p + 360.0) / 2.0
    else:
        hbarp = (h1p + h2p - 360.0) / 2.0
    T = (1.0 - 0.17 * math.cos(math.radians(hbarp - 30.0))
         + 0.24 * math.cos(math.radians(2.0 * hbarp))
         + 0.32 * math.cos(math.radians(3.0 * hbarp + 6.0))
         - 0.20 * math.cos(math.radians(4.0 * hbarp - 63.0)))
    dtheta = 30.0 * math.exp(-(((hbarp - 275.0) / 25.0) ** 2))
    Rc = 2.0 * math.sqrt(Cbarp2 ** 7 / (Cbarp2 ** 7 + 25.0 ** 7)) if Cbarp2 > 0 else 0.0
    Sl = 1.0 + 0.015 * ((Lbarp - 50.0) ** 2) / math.sqrt(20.0 + (Lbarp - 50.0) ** 2)
    Sc, Sh = 1.0 + 0.045 * Cbarp2, 1.0 + 0.015 * Cbarp2 * T
    Rt = -math.sin(math.radians(2.0 * dtheta)) * Rc
    dc, dh = dCp / Sc, dHp / Sh
    return math.sqrt(max(0.0, (dLp / Sl) ** 2 + dc ** 2 + dh ** 2 + Rt * dc * dh))


def _mix_at_contrast(fg: str, bg: str, target_ratio: float) -> str:
    lo, hi = 0.0, 1.0
    best = fg
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cand = tokens_module.mix(fg, bg, mid)
        if _contrast_exact(cand, bg) >= target_ratio:
            best, hi = cand, mid
        else:
            lo = mid
    return best


def _lift_for_both(col: str, bg1: str, bg2: str, target: float = 3.35) -> str:
    def _toward(c: str, bg: str) -> str:
        if _contrast_exact(c, bg) >= target:
            return c
        toward = "#ffffff" if tokens_module.relative_luminance(bg) < 0.35 else "#000000"
        lo, hi, best = 0.0, 1.0, c
        for _ in range(24):
            mid = (lo + hi) / 2.0
            cand = tokens_module.mix(toward, c, mid)
            if _contrast_exact(cand, bg) >= target:
                best, hi = cand, mid
            else:
                lo = mid
        return best

    out = col
    for _ in range(3):
        out = _toward(out, bg1)
        out = _toward(out, bg2)
    return out


def _is_monochrome(tokens: dict[str, Any]) -> bool:
    """Achromatic palette (black/grey): both accent slots have near-zero Lab chroma."""
    color = tokens["color"]
    return _chroma(color["accent"]) <= 8.0 and _chroma(color["accent_2"]) <= 8.0


def _is_signal_on_neutral(tokens: dict[str, Any]) -> bool:
    """Saturated single signal accent over a dark neutral accent_2 (e.g. signal red + black ink)."""
    color = tokens["color"]
    return (_chroma(color["accent"]) > 25.0 and _chroma(color["accent_2"]) <= 8.0
            and _srgb_to_lab(color["accent_2"])[0] < 35.0)


def _monochrome_greys(ink: str, surface: str, surface_alt: str, count: int = PALETTE_SIZE) -> tuple[str, ...]:
    """Equal-L* grey lightness steps from ink to lightest 3.25:1 grey, darkest ink first."""
    bg_dark = surface if tokens_module.relative_luminance(surface) <= tokens_module.relative_luminance(surface_alt) else surface_alt
    y_bg = tokens_module.relative_luminance(bg_dark)
    y_light = (y_bg + 0.05) / 3.25 - 0.05
    L_light = 116.0 * (y_light ** (1.0 / 3.0)) - 16.0 if y_light > 0 else 0.0
    L_dark = _srgb_to_lab(ink)[0]
    lo_L, hi_L = min(L_dark, L_light), max(L_dark, L_light)
    greys: list[str] = []
    for i in range(count):
        L = hi_L + (lo_L - hi_L) * (i / max(1, count - 1))
        fy = (L + 16.0) / 116.0
        Y = fy ** 3 if fy > (6.0 / 29.0) ** 3 else 3.0 * (6.0 / 29.0) ** 2 * (fy - 4.0 / 29.0)
        srgb = 12.92 * Y if Y <= 0.0031308 else 1.055 * (Y ** (1.0 / 2.4)) - 0.055
        v = max(0, min(255, int(round(srgb * 255))))
        greys.append("#%02x%02x%02x" % (v, v, v))
    # Keep ink (darkest grey, closest to L_dark) first; permute the rest for max adjacent DE00.
    ink_grey = min(greys, key=lambda g: abs(_srgb_to_lab(g)[0] - L_dark))
    ordered_pool = [ink_grey] + [g for g in greys if g != ink_grey]
    return tuple(_order_circular(ordered_pool, fixed_prefix=1))


def _order_circular(chosen: list[str], fixed_prefix: int = 1) -> list[str]:
    """Permute tail positions to maximize the minimum adjacent ΔE00 around the full cycle (incl. wrap)."""
    n = len(chosen)
    d = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d[i][j] = d[j][i] = _delta_e00(chosen[i], chosen[j])
    tail = list(range(fixed_prefix, n))
    head = list(range(fixed_prefix))

    def score(perm: tuple[int, ...]) -> float:
        order = head + list(perm)
        best = float("inf")
        prev = order[0]
        for cur in order[1:] + [order[0]]:
            e = d[prev][cur]
            if e < best:
                best = e
            if best <= best_s[0] + 1e-9:
                return best  # prune branches that cannot beat current best
            prev = cur
        return best

    best_s = [-1.0]
    best_perm = list(tail)
    for perm in itertools.permutations(tail):
        s = score(perm)
        if s > best_s[0] + 1e-9:
            best_s[0] = s
            best_perm = list(perm)
    return [chosen[i] for i in head + best_perm]


def _palette_pool_multi(color: dict[str, Any], surf: str, salt: str) -> list[str]:
    ink, surface = color["ink"], color["surface"]
    pool: list[str] = []
    seen: set[str] = set()

    def add(c: str) -> None:
        c = c.lower()
        if c not in seen and _contrast_exact(c, surf) >= 3.2 and _contrast_exact(c, salt) >= 3.2:
            seen.add(c)
            pool.append(c)

    add(ink)
    bases = [color["accent"], color["accent_2"], color.get("risk", color["ink"]), color.get("warn", color["ink_muted"]),
             color["ink_muted"]]
    for base in bases:
        add(base)
        for w in (0.86, 0.72, 0.58, 0.44):
            add(tokens_module.mix(base, ink, w))
        for target in (3.35, 4.2, 5.6, 7.5, 10.5):
            add(_mix_at_contrast(base, surface, target))
        add(tokens_module.mix(base, ink, 0.35))
    for w in (0.85, 0.7, 0.55, 0.4):
        add(tokens_module.mix(ink, surface, w))
    return pool


def _palette_pool_mono_hue(color: dict[str, Any], surf: str, salt: str, hue_base: str,
                           allow_hue_jitter: bool = False) -> list[str]:
    ink, surface = color["ink"], color["surface"]
    pool: list[str] = []
    seen: set[str] = set()

    def add(c: str) -> None:
        c = c.lower()
        if c not in seen and _contrast_exact(c, surf) >= 3.2 and _contrast_exact(c, salt) >= 3.2:
            seen.add(c)
            pool.append(c)

    add(ink)
    add(color["ink_muted"])
    for w in (0.85, 0.72, 0.58, 0.44, 0.33):
        add(tokens_module.mix(ink, surface, w))
    add(hue_base)
    for w in (0.88, 0.76, 0.64, 0.52, 0.4):
        add(tokens_module.mix(hue_base, ink, w))
    for target in (3.35, 4.2, 5.5, 7.2, 9.5, 12.5):
        add(_mix_at_contrast(hue_base, surface, target))
    if allow_hue_jitter:
        for deg in (-6.0, 6.0):
            r, g, b = _hex_rgb01(hue_base)
            h, l, s = colorsys.rgb_to_hls(r, g, b)
            h = (h + deg / 360.0) % 1.0
            rot = "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v * 255)))) for v in colorsys.hls_to_rgb(h, l, s * 0.95))
            add(_lift_for_both(rot, surf, salt, 3.35))
    return pool


def _choose_max_min(pool: list[str], fixed: list[str], count: int = PALETTE_SIZE) -> list[str]:
    chosen = list(dict.fromkeys(c.lower() for c in fixed))
    remaining = [c for c in pool if c not in chosen]
    while len(chosen) < count and remaining:
        best = max(remaining, key=lambda c: (round(min(_delta_e00(c, s) for s in chosen), 4), c))
        chosen.append(best)
        remaining.remove(best)
    # Fallback fill for pathological themes with tiny valid pools: deterministic luminance steps
    return chosen


def _palette(tokens: dict[str, Any]) -> tuple[str, ...]:
    """Return 8 perceptually spaced theme colours; adjacent indices (and wrap) stay far apart."""
    color = tokens["color"]
    ink, surface = color["ink"], color["surface"]
    salt = color.get("surface_alt") or tokens_module.mix(ink, surface, 0.04)
    if _is_monochrome(tokens):
        pal = list(_monochrome_greys(ink, surface, salt))
    else:
        accent, accent_2 = color["accent"].lower(), color["accent_2"].lower()
        if _is_signal_on_neutral(tokens):
            pool = _palette_pool_mono_hue(color, surface, salt, accent, allow_hue_jitter=False)
            chosen = _choose_max_min(pool, [ink.lower(), accent], PALETTE_SIZE)
            pal = _order_circular(chosen, fixed_prefix=2)
        elif accent_2 == accent or _chroma(accent_2) <= 8.0:
            pool = _palette_pool_mono_hue(color, surface, salt, accent, allow_hue_jitter=True)
            chosen = _choose_max_min(pool, [accent], PALETTE_SIZE)
            pal = _order_circular(chosen, fixed_prefix=1)
        else:
            a1 = accent if _contrast_exact(accent, surface) >= 3.2 and _contrast_exact(accent, salt) >= 3.2 \
                else _lift_for_both(accent, surface, salt).lower()
            a2 = accent_2 if _contrast_exact(accent_2, surface) >= 3.2 and _contrast_exact(accent_2, salt) >= 3.2 \
                else _lift_for_both(accent_2, surface, salt).lower()
            pool = _palette_pool_multi(color, surface, salt)
            chosen = _choose_max_min(pool, [a1, a2], PALETTE_SIZE)
            pal = _order_circular(chosen, fixed_prefix=2)
    # Guarantee exact PALETTE_SIZE unique entries even on degenerate custom themes
    while len(pal) < PALETTE_SIZE:
        extra = tokens_module.mix(pal[0], surface, 0.35 * (len(pal) + 1))
        if extra in pal:
            extra = _lift_for_both(extra, surface, salt)
        pal.append(extra)
    return tuple(pal[:PALETTE_SIZE])


def _waterfall_colors(tokens: dict[str, Any]) -> tuple[str, str, str]:
    """Return (rise, fall, total=ink) colours: >=3.2:1 vs surface & surface_alt, pairwise distinct."""
    color = tokens["color"]
    ink, surface = color["ink"], color["surface"]
    salt = color.get("surface_alt") or tokens_module.mix(ink, surface, 0.04)
    total = ink

    def ok_bg(c: str) -> bool:
        return _contrast_exact(c, surface) >= 3.2 and _contrast_exact(c, salt) >= 3.2

    def distinct(a: str, b: str) -> bool:
        return _delta_e00(a, b) >= 15.0 or _contrast_exact(a, b) >= 2.0

    def mono_triple() -> tuple[str, str, str]:
        bg_dark = "#ffffff" if _chroma(ink) <= 8.0 else (surface if tokens_module.relative_luminance(surface) <= tokens_module.relative_luminance(salt) else salt)
        best_pair: tuple[float, str, str] | None = None
        for tr in (7.2, 6.8, 6.4, 5.8, 5.2):
            for tf in (3.45, 3.6, 3.8, 4.0):
                rise = _mix_at_contrast(ink, bg_dark, tr)
                fall = _mix_at_contrast(ink, bg_dark, tf)
                if not (ok_bg(rise) and ok_bg(fall)):
                    continue
                if not (distinct(rise, total) and distinct(fall, total)):
                    continue
                cr_rf = _contrast_exact(rise, fall)
                de_rf = _delta_e00(rise, fall)
                if cr_rf >= 1.8 or de_rf >= 14.0:
                    score = cr_rf + de_rf / 20.0
                    if best_pair is None or score > best_pair[0]:
                        best_pair = (score, rise, fall)
        if best_pair is not None:
            return best_pair[1], best_pair[2], total
        # last-resort widely separated greys
        return _mix_at_contrast(ink, bg_dark, 8.5), _mix_at_contrast(ink, bg_dark, 4.2), total

    if _is_monochrome(tokens) or _is_signal_on_neutral(tokens):
        return mono_triple()

    rmap = {"accent": color["accent"], "risk": color.get("risk", color["ink"]), "ink_muted": color["ink_muted"]}
    pref = {("accent", "risk"): 0, ("accent", "ink_muted"): 1, ("ink_muted", "risk"): 2}
    valid: list[tuple[int, str, str]] = []
    for rname in ("accent", "ink_muted"):
        for fname in ("risk", "ink_muted"):
            if rname == fname:
                continue
            r, f = rmap[rname], rmap[fname]
            if ok_bg(r) and ok_bg(f) and distinct(r, f) and distinct(r, total) and distinct(f, total):
                valid.append((pref.get((rname, fname), 9), r, f))
    if valid:
        valid.sort(key=lambda item: item[0])
        _, r, f = valid[0]
        return r, f, total
    return mono_triple()


@dataclass(frozen=True)
class _Style:
    ink: str
    ink_muted: str
    rule: str
    surface: str
    surface_alt: str
    heading_family: str
    body_family: str
    title_size: float
    legend_size: float
    label_size: float
    weight: int
    palette: tuple[str, ...]
    monochrome: bool
    waterfall_colors: tuple[str, str, str]


def _style(tokens: dict[str, Any]) -> _Style:
    color, typo = tokens["color"], tokens["typography"]
    scale = typo["scale"]
    surface = color["surface"]
    return _Style(
        ink=color["ink"],
        ink_muted=color["ink_muted"],
        rule=color["rule"],
        surface=surface,
        surface_alt=color.get("surface_alt") or tokens_module.mix(color["ink"], surface, 0.04),
        heading_family=typo["heading"]["family"],
        body_family=typo["body"]["family"],
        title_size=round(float(scale["h4"]) * PX_PER_PT, 1),
        legend_size=round(float(scale["small"]) * PX_PER_PT, 1),
        label_size=round(float(scale["caption"]) * PX_PER_PT, 1),
        weight=int(typo["heading"].get("weight", 700) or 700),
        palette=_palette(tokens),
        monochrome=_is_monochrome(tokens),
        waterfall_colors=_waterfall_colors(tokens),
    )


@dataclass(frozen=True)
class _Spec:
    kind: str
    width: float
    height: float
    title: str
    value_labels: bool
    show_legend: bool


# -- text boxes & collision helpers ---------------------------------------------

def _text_box(x: float, y: float, content: str, size: float, anchor: str = "start", *,
              bold: bool = False, full_envelope: bool = True) -> tuple[float, float, float, float]:
    """Text bounding box in user units; default full font-line-box envelope (covers getBBox)."""
    w = _text_width(content, size, bold=bold) * (1.06 if full_envelope else 1.0)
    if anchor == "middle":
        x0, x1 = x - w / 2.0, x + w / 2.0
    elif anchor == "end":
        x0, x1 = x - w, x
    else:
        x0, x1 = x, x + w
    top = y - (1.12 * size if full_envelope else 0.85 * size)
    bot = y + (0.36 * size if full_envelope else 0.22 * size)
    return (x0, top, x1, bot)


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float],
                   *, x_tol: float = 1.0, y_min: float = 2.0, y_frac: float = 0.2) -> bool:
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    min_h = min(a[3] - a[1], b[3] - b[1])
    return ix > x_tol and iy > max(y_min, y_frac * min_h)


def _draw_first_free_label(parent: etree._Element, candidates: list[tuple[float, float, str]],
                           text: str, style: _Style, placed: list[tuple[float, float, float, float]],
                           *, fill: str | None = None, size: float | None = None,
                           bounds: tuple[float, float, float, float] | None = None,
                           also_avoid: list[tuple[float, float, float, float]] = ()
                           ) -> tuple[float, float, float, float] | None:
    sz = size if size is not None else style.label_size
    for x, y, anchor in candidates:
        box = _text_box(x, y, text, sz, anchor)
        if bounds is not None and (box[0] < bounds[0] or box[1] < bounds[1]
                                   or box[2] > bounds[2] or box[3] > bounds[3]):
            continue
        if any(_boxes_overlap(box, other, x_tol=0.5, y_min=0.5, y_frac=0.0) for other in placed):
            continue
        if any(_boxes_overlap(box, other, x_tol=0.5, y_min=0.5, y_frac=0.0) for other in also_avoid):
            continue
        _label(parent, x, y, text, style, fill=fill, anchor=anchor, size=sz)
        placed.append(box)
        return box
    return None


def _uncrowded_indices(boxes: list[tuple[float, float, float, float]]) -> list[int]:
    """Indices of tick labels that do not overlap, always keeping first and last where possible."""
    if not boxes:
        return []
    kept = [0]
    for i in range(1, len(boxes)):
        if not any(_boxes_overlap(boxes[i], boxes[k], x_tol=0.5, y_min=0.5, y_frac=0.0) for k in kept):
            kept.append(i)
    last = len(boxes) - 1
    if kept[-1] != last:
        while len(kept) > 1 and _boxes_overlap(boxes[last], boxes[kept[-1]], x_tol=0.5, y_min=0.5, y_frac=0.0):
            kept.pop()
        if not _boxes_overlap(boxes[last], boxes[kept[-1]], x_tol=0.5, y_min=0.5, y_frac=0.0):
            kept.append(last)
    return kept


def _line_dash(j: int, *, monochrome: bool) -> str | None:
    if monochrome or j >= 1:
        return LINE_DASHES[j % len(LINE_DASHES)] or None
    return None


def _series_dashes(kind: str, m: int, style: _Style) -> list[str | None]:
    if kind in ("line", "area"):
        return [_line_dash(j, monochrome=style.monochrome) for j in range(m)]
    return [None] * m


# -- scales -------------------------------------------------------------------

def _nice_ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    span = hi - lo
    if span <= 0:
        span = abs(hi) or 1.0
        hi = lo + span
    raw = span / max(1, count)
    magnitude = 10.0 ** math.floor(math.log10(raw))
    residual = raw / magnitude
    factor = (1.0 if residual <= 1.4142135623730951
              else 2.0 if residual <= 3.1622776601683795
              else 5.0 if residual <= 7.0710678118654755 else 10.0)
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
    _el(root, "title", {"data-chart-part": "chart-title"}, text=label)
    return root


def _draw_title(root: etree._Element, style: _Style, spec: _Spec) -> float:
    """Draw the optional title and return the y coordinate where content starts."""
    if not spec.title:
        return PAD
    baseline = PAD + style.title_size * 0.82
    text = _truncate(spec.title, style.title_size, (spec.width - 2 * PAD) * 0.92, bold=style.weight >= 600)
    _label(root, PAD, baseline, text, style, fill=style.ink, size=style.title_size,
           family=style.heading_family, weight=style.weight)
    return PAD + style.title_size * 0.82 + 0.36 * style.title_size + 4.0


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
                 x: float, top: float, dashes: list[str | None] | None = None) -> None:
    if not rows:
        return
    group = _el(root, "g", {"data-chart-part": "chart-legend"})
    size = style.legend_size
    row_h = size + 6.0
    swatch, text_gap, entry_gap = 8.0, 5.0, 14.0
    for r, row in enumerate(rows):
        row_top = top + r * row_h
        cursor = x
        baseline = row_top + row_h / 2.0 + 0.35 * size
        offset = sum(len(rr) for rr in rows[:r])
        for cidx, (label, colour, width) in enumerate(row):
            if dashes is None:
                _el(group, "rect", {"x": cursor, "y": row_top + (row_h - swatch) / 2.0, "width": swatch,
                                    "height": swatch, "rx": 1.5, "fill": colour})
            else:
                # Line series swatches mirror stroke + dasharray; match by legend item order
                idx = offset + cidx
                dash = dashes[idx] if idx < len(dashes) else None
                attrs: dict[str, Any] = {"x1": cursor, "y1": row_top + row_h / 2.0,
                                         "x2": cursor + swatch, "y2": row_top + row_h / 2.0,
                                         "stroke": colour, "stroke-width": 2.0}
                if dash:
                    attrs["stroke-dasharray"] = dash
                _el(group, "line", attrs)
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
    label_top: float


def _layout_vertical(width: float, height: float, content_top: float, style: _Style,
                     tick_strings: list[str], legend_rows: list[list[tuple[str, str, float]]], *,
                     value_labels: bool, has_negative: bool, end_label_width: float = 0.0,
                     unit: str = "") -> _Layout:
    label_size = style.label_size
    max_tick_w = max((_text_width(text, label_size) for text in tick_strings), default=0.0)
    px0 = PAD + max_tick_w + 8.0
    px1 = width - PAD - end_label_width
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    cat_band = label_size + 7.0
    neg_room = (1.48 * label_size + 5.0) if (value_labels and has_negative) else 0.0
    tick_clear = 0.80 * label_size + 2.0
    top_room = max((1.48 * label_size + 4.0) if value_labels else 0.0, tick_clear)
    unit_room = (1.21 * label_size + 4.0) if unit else 0.0
    py1 = height - PAD - legend_h - legend_gap - cat_band - neg_room
    py0 = content_top + unit_room + top_room
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(width)}x{_f(height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    return _Layout(px0=px0, px1=px1, py0=py0, py1=py1, legend_top=height - PAD - legend_h,
                   cat_baseline=py1 + neg_room + 5.0 + 0.8 * label_size,
                   label_top=content_top + unit_room)


def _draw_unit(root: etree._Element, style: _Style, unit: str, content_top: float) -> None:
    if not unit:
        return
    group = _el(root, "g", {"data-chart-part": "chart-unit-group"})
    _label(group, PAD, content_top + 0.85 * style.label_size, unit, style,
           fill=style.ink_muted, size=style.label_size)
    group[-1].set("data-chart-part", "chart-unit")


def _y_tick_boxes(layout: _Layout, ticks: list[float], tick_strings: list[str], project, label_size: float
                  ) -> list[tuple[float, float, float, float]]:
    """Envelope boxes of the y-axis tick labels actually drawn (shared by draw and collision avoidance)."""
    ls = label_size
    boxes = [_text_box(layout.px0 - 6.0, project(t) + 0.35 * ls, s, ls, "end")
             for t, s in zip(ticks, tick_strings)]
    keep = _uncrowded_indices(boxes)
    return [boxes[i] for i in keep]


def _draw_y_axis(root: etree._Element, style: _Style, layout: _Layout, ticks: list[float],
                 tick_strings: list[str], project, zero_line: float | None = None) -> etree._Element:
    grid = _el(root, "g", {"data-chart-part": "chart-grid"})
    for tick in ticks:
        yy = project(tick)
        _el(grid, "line", {"x1": layout.px0, "y1": yy, "x2": layout.px1, "y2": yy,
                           "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"data-chart-part": "chart-axis"})
    _el(axis, "line", {"x1": layout.px0, "y1": layout.py0, "x2": layout.px0, "y2": layout.py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    base = layout.py1 if zero_line is None else zero_line
    _el(axis, "line", {"x1": layout.px0, "y1": base, "x2": layout.px1, "y2": base,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    ls = style.label_size
    all_boxes = [_text_box(layout.px0 - 6.0, project(t) + 0.35 * ls, s, ls, "end") for t, s in zip(ticks, tick_strings)]
    keep = set(_uncrowded_indices(all_boxes))
    for idx, (tick, text) in enumerate(zip(ticks, tick_strings)):
        yy = project(tick)
        _el(axis, "line", {"x1": layout.px0 - 3.0, "y1": yy, "x2": layout.px0, "y2": yy,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        if idx in keep:
            _label(axis, layout.px0 - 6.0, yy + 0.35 * ls, text, style, anchor="end")
    return axis


def _draw_category_labels(root: etree._Element, style: _Style, labels: list[str], centers: list[float],
                          band_width: float, baseline: float) -> None:
    group = _el(root, "g", {"data-chart-part": "chart-categories"})
    max_width = max(8.0, band_width - 4.0)
    for label, cx in zip(labels, centers):
        text = _truncate(label, style.label_size, max_width)
        if not text:
            continue
        _label(group, cx, baseline, text, style, anchor="middle")


# -- vertical charts ----------------------------------------------------------

def _label_bounds_for_vertical(lay: _Layout, spec: _Spec, style: _Style) -> tuple[float, float, float, float]:
    ls = style.label_size
    top_bound = lay.label_top
    bottom_bound = lay.cat_baseline - 1.12 * ls - 0.5
    return (PAD * 0.4, top_bound, spec.width - PAD * 0.4, bottom_bound)


def _render_bar(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    unit = data.get("unit", "")
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    ticks, lo, hi = _value_domain(values)
    tick_strings = _tick_strings(ticks)
    vdec = _value_decimals(values, ticks)
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0, unit=unit)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    band = (lay.px1 - lay.px0) / n
    group_w = min(band * 0.68, 72.0)
    gap = 2.0 if m > 1 else 0.0
    bar_w = max(1.5, (group_w - gap * (m - 1)) / m)
    zero = project(0.0)
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
    label_items: list[tuple[float, float, float]] = []
    for i in range(n):
        group_x = lay.px0 + i * band + (band - (bar_w * m + gap * (m - 1))) / 2.0
        for j, s in enumerate(series):
            value = s["values"][i]
            x = group_x + j * (bar_w + gap)
            top, height = min(project(value), zero), abs(project(value) - zero)
            if abs(value) > 1e-12:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w,
                                   "height": max(height, 0.1) if height <= 0.05 else height, "fill": colors[j]})
            if spec.value_labels:
                label_items.append((x + bar_w / 2.0, project(value), value))
    if spec.value_labels:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        placed: list[tuple[float, float, float, float]] = []
        bounds = _label_bounds_for_vertical(lay, spec, style)
        y_avoid = _y_tick_boxes(lay, ticks, tick_strings, project, style.label_size)
        ls = style.label_size
        for cx, py, value in label_items:
            text = _format_value(value, vdec)
            if value >= 0:
                cands = [(cx, py - 4.0, "middle"), (cx, py - 4.0 - 1.5 * ls, "middle"),
                         (cx, py - 4.0 - 3.0 * ls, "middle")]
            else:
                cands = [(cx, py + 4.0 + ls, "middle"), (cx, py + 4.0 + 2.5 * ls, "middle")]
            _draw_first_free_label(labels, cands, text, style, placed, fill=style.ink,
                                   bounds=bounds, also_avoid=y_avoid)
    centers = [lay.px0 + band * (i + 0.5) for i in range(n)]
    _draw_category_labels(root, style, cats, centers, band, lay.cat_baseline)
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top)
    return m, n


def _render_stacked(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    unit = data.get("unit", "")
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    extent: list[float] = [0.0]
    pos_sums: list[float] = []
    neg_sums: list[float] = []
    for i in range(n):
        pos = neg = 0.0
        for s in series:
            value = s["values"][i]
            if value >= 0:
                pos += value
            else:
                neg += value
        pos_sums.append(pos)
        neg_sums.append(neg)
        extent.extend([pos, neg])
    ticks, lo, hi = _value_domain(extent)
    tick_strings = _tick_strings(ticks)
    raw_vals = [v for s in series for v in s["values"]]
    vdec = _value_decimals(raw_vals + pos_sums + neg_sums, ticks)
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0, unit=unit)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    band = (lay.px1 - lay.px0) / n
    bar_w = min(band * 0.62, 64.0)
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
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
            if abs(value) > 1e-12:
                _el(plot, "rect", {"x": x, "y": top, "width": bar_w,
                                   "height": max(height, 0.1) if height <= 0.05 else height, "fill": colors[j]})
    if spec.value_labels:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        placed: list[tuple[float, float, float, float]] = []
        bounds = _label_bounds_for_vertical(lay, spec, style)
        y_avoid = _y_tick_boxes(lay, ticks, tick_strings, project, style.label_size)
        ls = style.label_size
        for i in range(n):
            cx = lay.px0 + band * (i + 0.5)
            pos, neg = pos_sums[i], neg_sums[i]
            if pos > 1e-12:
                cands = [(cx, project(pos) - 4.0, "middle"), (cx, project(pos) - 4.0 - 1.5 * ls, "middle")]
                _draw_first_free_label(labels, cands, _format_value(pos, vdec), style, placed,
                                       fill=style.ink, bounds=bounds, also_avoid=y_avoid)
            if neg < -1e-12:
                cands = [(cx, project(neg) + 4.0 + ls, "middle"),
                         (cx, project(neg) + 4.0 + 2.5 * ls, "middle")]
                _draw_first_free_label(labels, cands, _format_value(neg, vdec), style, placed,
                                       fill=style.ink, bounds=bounds, also_avoid=y_avoid)
    centers = [lay.px0 + band * (i + 0.5) for i in range(n)]
    _draw_category_labels(root, style, cats, centers, band, lay.cat_baseline)
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top)
    return m, n


def _repel_1d(ys: list[float], min_gap: float, top_b: float, bot_b: float) -> list[float]:
    out = list(ys)
    for k in range(1, len(out)):
        if out[k] < out[k - 1] + min_gap:
            out[k] = out[k - 1] + min_gap
    if out and out[0] < top_b:
        out[0] = top_b
        for k in range(1, len(out)):
            if out[k] < out[k - 1] + min_gap:
                out[k] = out[k - 1] + min_gap
    if out and out[-1] > bot_b:
        out[-1] = bot_b
        for k in range(len(out) - 2, -1, -1):
            if out[k] > out[k + 1] - min_gap:
                out[k] = out[k + 1] - min_gap
        for k in range(1, len(out)):
            if out[k] < out[k - 1] + min_gap:
                out[k] = out[k - 1] + min_gap
    return out


def _render_line(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any],
                 area: bool) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    unit = data.get("unit", "")
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    use_zero = bool(data.get("zero_baseline", True if area else False))
    ticks, lo, hi = _value_domain(values) if use_zero else _free_domain(values)
    tick_strings = _tick_strings(ticks)
    vdec = _value_decimals(values, ticks)
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    dashes = _series_dashes("area" if area else "line", m, style)
    last_labels = [_format_value(s["values"][-1], vdec) for s in series]
    end_width = (max(_text_width(t, style.label_size) for t in last_labels) + 20.0) if spec.value_labels else 0.0
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, legend_rows,
                           value_labels=spec.value_labels, has_negative=lo < 0, end_label_width=end_width,
                           unit=unit)
    project = _scale(lo, hi, lay.py0, lay.py1)
    zero_line = project(0.0) if (lo <= 0.0 <= hi) else None
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=zero_line)
    band = (lay.px1 - lay.px0) / n
    xs = [lay.px0 + band * (i + 0.5) if n > 1 else (lay.px0 + lay.px1) / 2.0 for i in range(n)]
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
    series_points = [[(xs[i], project(v)) for i, v in enumerate(s["values"])] for s in series]
    if area:
        base_y = lay.py1
        for j in range(m):
            points = series_points[j]
            d = (f"M {_f(points[0][0])} {_f(base_y)} "
                 + " ".join(f"L {_f(px)} {_f(py)}" for px, py in points)
                 + f" L {_f(points[-1][0])} {_f(base_y)} Z")
            _el(plot, "path", {"d": d, "fill": colors[j], "fill-opacity": "0.2", "stroke": "none",
                               "data-chart-part": "chart-area-fill"})
    for j, points in enumerate(series_points):
        if n > 1:
            attrs: dict[str, Any] = {
                "points": " ".join(f"{_f(px)},{_f(py)}" for px, py in points),
                "fill": "none", "stroke": colors[j], "stroke-width": 2.0,
                "stroke-linejoin": "round", "stroke-linecap": "round",
            }
            if dashes[j]:
                attrs["stroke-dasharray"] = dashes[j]
            _el(plot, "polyline", attrs)
    for j, points in enumerate(series_points):
        markers = _el(plot, "g", {"data-chart-part": f"chart-points-{j}"})
        for px, py in points:
            _el(markers, "circle", {"cx": px, "cy": py, "r": 2.6, "fill": colors[j],
                                    "stroke": style.surface, "stroke-width": 1.2})
    _draw_category_labels(root, style, cats, xs, band, lay.cat_baseline)
    if spec.value_labels:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        ls = style.label_size
        end_items = sorted([(points[-1][1], j) for j, points in enumerate(series_points)], key=lambda p: (p[0], p[1]))
        min_gap = 1.55 * ls
        region_top = lay.label_top
        top_b = region_top + 1.12 * ls
        bot_b = (lay.legend_top - 0.36 * ls - 2.0) if legend_rows else (spec.height - PAD - 0.36 * ls)
        bys = _repel_1d([e[0] for e in end_items], min_gap, top_b, bot_b)
        placed: list[tuple[float, float, float, float]] = []
        cat_boxes = []
        for i in range(len(cats)):
            ct = _truncate(cats[i], ls, max(8.0, band - 4.0))
            if ct:
                cat_boxes.append(_text_box(xs[i], lay.cat_baseline, ct, ls, "middle"))
        bounds = (4.0, 4.0, spec.width - 2.0, lay.legend_top - 2.0 if legend_rows else spec.height - 2.0)
        for (target_y, j), by in zip(end_items, bys):
            lx_last = series_points[j][-1][0]
            lx_label = lx_last + 14.0
            colour = colors[j]
            fill = (colour if _contrast_exact(colour, style.surface) >= 4.5
                    and _contrast_exact(colour, style.surface_alt) >= 4.5 else style.ink)
            chosen = _draw_first_free_label(labels, [(lx_label, by, "start")], last_labels[j], style, placed,
                                            fill=fill, bounds=bounds, also_avoid=cat_boxes)
            if chosen is not None:
                label_center_y = by - 0.38 * ls
                if abs(label_center_y - target_y) > 3.0:
                    _el(labels, "line", {"x1": lx_last + 4.0, "y1": target_y,
                                         "x2": lx_label - 3.0, "y2": label_center_y,
                                         "stroke": colour, "stroke-width": 1.0,
                                         "data-chart-part": "chart-end-leader"})
    _draw_legend(root, style, legend_rows, PAD, lay.legend_top, dashes=dashes)
    return m, n


def _render_waterfall(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any],
                      total_label: str) -> tuple[int, int]:
    unit = data.get("unit", "")
    bars = _waterfall_plan(data["categories"], data["values"], data["kinds"], total_label)
    count = len(bars)
    n_input = len(data["values"])
    extent: list[float] = [0.0]
    for _, _, _, start, end in bars:
        extent.extend([start, end])
    ticks, lo, hi = _value_domain(extent)
    tick_strings = _tick_strings(ticks)
    vdec = _value_decimals([b[2] for b in bars], ticks)
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    lay = _layout_vertical(spec.width, spec.height, content_top, style, tick_strings, [],
                           value_labels=spec.value_labels, has_negative=lo < 0, unit=unit)
    project = _scale(lo, hi, lay.py0, lay.py1)
    _draw_y_axis(root, style, lay, ticks, tick_strings, project, zero_line=project(0.0))
    rise_color, fall_color, total_color = style.waterfall_colors
    band = (lay.px1 - lay.px0) / count
    bar_w = min(band * 0.6, 56.0)
    centers = [lay.px0 + band * (i + 0.5) for i in range(count)]
    connectors = _el(root, "g", {"data-chart-part": "chart-connectors"})
    for i in range(count - 1):
        end_y = project(bars[i][4])
        _el(connectors, "line", {"x1": centers[i] + bar_w / 2.0, "y1": end_y,
                                 "x2": centers[i + 1] - bar_w / 2.0, "y2": end_y,
                                 "stroke": style.rule, "stroke-width": 1.0, "stroke-dasharray": "3 2"})
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
    label_items: list[tuple[float, float, bool, str]] = []
    for i, (label, kind, value, start, end) in enumerate(bars):
        x = centers[i] - bar_w / 2.0
        top, height = min(project(start), project(end)), abs(project(end) - project(start))
        colour = total_color if kind == "total" else (rise_color if value >= 0 else fall_color)
        if abs(end - start) > 1e-12:
            _el(plot, "rect", {"x": x, "y": top, "width": bar_w,
                               "height": max(height, 0.1) if height <= 0.05 else height, "fill": colour})
        if spec.value_labels:
            text = (("+" if value > 0 else "") + _format_value(value, vdec)) if kind == "delta" else _format_value(value, vdec)
            label_items.append((centers[i], project(end), end >= start, text))
    if spec.value_labels:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        placed: list[tuple[float, float, float, float]] = []
        bounds = _label_bounds_for_vertical(lay, spec, style)
        ls = style.label_size
        y_avoid = _y_tick_boxes(lay, ticks, tick_strings, project, style.label_size)
        for cx, py, rising, text in label_items:
            if rising:
                cands = [(cx, py - 4.0, "middle"), (cx, py - 4.0 - 1.5 * ls, "middle")]
            else:
                cands = [(cx, py + 4.0 + ls, "middle"), (cx, py + 4.0 + 2.5 * ls, "middle")]
            _draw_first_free_label(labels, cands, text, style, placed, fill=style.ink,
                                   bounds=bounds, also_avoid=y_avoid)
    _draw_category_labels(root, style, [b[0] for b in bars], centers, band, lay.cat_baseline)
    return 1, n_input


def _render_hbar(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    cats, series = data["categories"], data["series"]
    unit = data.get("unit", "")
    n, m = len(cats), len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    values = [v for s in series for v in s["values"]]
    ticks, lo, hi = _value_domain(values)
    tick_strings = _tick_strings(ticks)
    vdec = _value_decimals(values, ticks)
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    label_size = style.label_size
    max_label_limit = max(48.0, (spec.width - 2 * PAD) * 0.34)
    cat_texts = [_truncate(cat, label_size, max_label_limit) for cat in cats]
    max_cat_w = max((_text_width(t, label_size) for t in cat_texts), default=0.0)
    all_label_texts = [_format_value(v, vdec) for v in values]
    lab_w = max((_text_width(t, label_size) for t in all_label_texts), default=0.0) if spec.value_labels else 0.0
    neg_reserve = (lab_w + 7.0) if (spec.value_labels and lo < 0) else 0.0
    pos_reserve = (lab_w + 7.0) if (spec.value_labels and hi > 0) else 0.0
    tw_first = _text_width(tick_strings[0], label_size)
    tw_last = _text_width(tick_strings[-1], label_size)
    px0 = max(PAD + max_cat_w + 8.0 + neg_reserve, PAD + tw_first / 2.0)
    px1 = spec.width - PAD - max(pos_reserve, tw_last / 2.0)
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    unit_room = (label_size + 14.0) if unit else 0.0
    x_band = label_size + 7.0
    py1 = spec.height - PAD - legend_h - legend_gap - x_band
    py0 = content_top + unit_room
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    project = _scale_x(lo, hi, px0, px1)
    grid = _el(root, "g", {"data-chart-part": "chart-grid"})
    for tick in ticks:
        xx = project(tick)
        _el(grid, "line", {"x1": xx, "y1": py0, "x2": xx, "y2": py1,
                           "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"data-chart-part": "chart-axis"})
    zero_x = project(0.0)
    _el(axis, "line", {"x1": zero_x, "y1": py0, "x2": zero_x, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    _el(axis, "line", {"x1": px0, "y1": py1, "x2": px1, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    tick_baseline = py1 + 5.0 + 0.8 * label_size
    tboxes = [_text_box(project(t), tick_baseline, s, label_size, "middle") for t, s in zip(ticks, tick_strings)]
    keep = set(_uncrowded_indices(tboxes))
    for idx, (tick, text) in enumerate(zip(ticks, tick_strings)):
        xx = project(tick)
        _el(axis, "line", {"x1": xx, "y1": py1, "x2": xx, "y2": py1 + 3.0,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        if idx in keep:
            _label(axis, xx, tick_baseline, text, style, anchor="middle")
    band = (py1 - py0) / n
    group_h = min(band * 0.68, 56.0)
    gap = 2.0 if m > 1 else 0.0
    bar_h = max(1.5, (group_h - gap * (m - 1)) / m)
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
    label_items: list[tuple[float, float, bool, str]] = []
    for i in range(n):
        row_top = py0 + i * band + (band - (bar_h * m + gap * (m - 1))) / 2.0
        for j, s in enumerate(series):
            value = s["values"][i]
            y = row_top + j * (bar_h + gap)
            left = min(project(0.0), project(value))
            width = abs(project(value) - project(0.0))
            if abs(value) > 1e-12:
                _el(plot, "rect", {"x": left, "y": y, "width": max(width, 0.1) if width <= 0.05 else width,
                                   "height": bar_h, "fill": colors[j]})
            if spec.value_labels:
                cy = y + bar_h / 2.0 + 0.35 * label_size
                label_items.append((project(value), cy, value >= 0, _format_value(value, vdec)))
    cat_x = px0 - 8.0 - neg_reserve
    cat_cys = [py0 + band * (i + 0.5) + 0.35 * label_size for i in range(n)]
    cat_boxes = [_text_box(cat_x, cy, t, label_size, "end")
                 for cy, t in zip(cat_cys, cat_texts) if t]
    if spec.value_labels:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        placed: list[tuple[float, float, float, float]] = [b for i, b in enumerate(tboxes) if i in keep]
        bounds = (4.0, py0 - 2.0, spec.width - 4.0, tick_baseline - 1.12 * label_size - 1.0)
        for px, cy, nonneg, text in label_items:
            cands = ([(px + 5.0, cy, "start"), (px + 5.0, cy - 1.45 * label_size, "start")] if nonneg
                     else [(px - 5.0, cy, "end"), (px - 5.0, cy - 1.45 * label_size, "end")])
            _draw_first_free_label(labels, cands, text, style, placed, fill=style.ink,
                                   bounds=bounds, also_avoid=cat_boxes)
    cat_group = _el(root, "g", {"data-chart-part": "chart-categories"})
    for cy, text in zip(cat_cys, cat_texts):
        if not text:
            continue
        _label(cat_group, cat_x, cy, text, style, anchor="end")
    _draw_legend(root, style, legend_rows, PAD, spec.height - PAD - legend_h)
    return m, n


def _render_scatter(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    series = data["series"]
    unit = data.get("unit", "")
    m = len(series)
    palette = style.palette
    colors = [palette[j % len(palette)] for j in range(m)]
    xs_all = [p[0] for s in series for p in s["points"]]
    ys_all = [p[1] for s in series for p in s["points"]]
    xticks, xlo, xhi = _free_domain(xs_all)
    yticks, ylo, yhi = _free_domain(ys_all)
    x_strs = _tick_strings(xticks)
    y_strs = _tick_strings(yticks)
    value_dec = _value_decimals(ys_all, yticks)
    label_size = style.label_size
    legend_items = [(s["name"], colors[j]) for j, s in enumerate(series)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    content_top = _draw_title(root, style, spec)
    _draw_unit(root, style, unit, content_top)
    max_y_w = max(_text_width(t, label_size) for t in y_strs)
    want_labels = spec.value_labels or any("annotate" in s for s in series)
    val_strs = [_format_value(y, value_dec) for y in ys_all]
    val_w = (max(_text_width(t, label_size) for t in val_strs) + 8.0) if want_labels else 0.0
    tw_first = _text_width(x_strs[0], label_size)
    tw_last = _text_width(x_strs[-1], label_size)
    px0 = max(PAD + max_y_w + 8.0, PAD + tw_first / 2.0)
    px1 = spec.width - PAD - max(val_w, tw_last / 2.0)
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    unit_room = (label_size + 14.0) if unit else 0.0
    py1 = spec.height - PAD - legend_h - legend_gap - (label_size + 7.0)
    py0 = content_top + unit_room + max((1.48 * label_size + 4.0) if want_labels else 0.0, 0.80 * label_size + 2.0)
    if px1 - px0 < 40.0 or py1 - py0 < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this chart's title, legend and labels.",
             hint="Increase --width or --height (defaults: 360x220).")
    x_proj = _scale_x(xlo, xhi, px0, px1)
    y_proj = _scale(ylo, yhi, py0, py1)
    grid = _el(root, "g", {"data-chart-part": "chart-grid"})
    for tick in xticks:
        xx = x_proj(tick)
        _el(grid, "line", {"x1": xx, "y1": py0, "x2": xx, "y2": py1, "stroke": style.rule, "stroke-width": 1.0})
    for tick in yticks:
        yy = y_proj(tick)
        _el(grid, "line", {"x1": px0, "y1": yy, "x2": px1, "y2": yy, "stroke": style.rule, "stroke-width": 1.0})
    axis = _el(root, "g", {"data-chart-part": "chart-axis"})
    _el(axis, "line", {"x1": px0, "y1": py0, "x2": px0, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    _el(axis, "line", {"x1": px0, "y1": py1, "x2": px1, "y2": py1,
                       "stroke": style.ink_muted, "stroke-width": 1.0})
    yboxes = [_text_box(px0 - 6.0, y_proj(t) + 0.35 * label_size, s, label_size, "end") for t, s in zip(yticks, y_strs)]
    ykeep = set(_uncrowded_indices(yboxes))
    for idx, (tick, text) in enumerate(zip(yticks, y_strs)):
        yy = y_proj(tick)
        _el(axis, "line", {"x1": px0 - 3.0, "y1": yy, "x2": px0, "y2": yy,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        if idx in ykeep:
            _label(axis, px0 - 6.0, yy + 0.35 * label_size, text, style, anchor="end")
    x_baseline = py1 + 5.0 + 0.8 * label_size
    xboxes = [_text_box(x_proj(t), x_baseline, s, label_size, "middle") for t, s in zip(xticks, x_strs)]
    xkeep = set(_uncrowded_indices(xboxes))
    for idx, (tick, text) in enumerate(zip(xticks, x_strs)):
        xx = x_proj(tick)
        _el(axis, "line", {"x1": xx, "y1": py1, "x2": xx, "y2": py1 + 3.0,
                           "stroke": style.ink_muted, "stroke-width": 1.0})
        if idx in xkeep:
            _label(axis, xx, x_baseline, text, style, anchor="middle")
    total_pts = len(xs_all)
    r_pt = 3.0 if total_pts <= 25 else 2.4 if total_pts <= 80 else 1.9 if total_pts <= 200 else 1.4
    fill_opacity = 0.7 if total_pts <= 80 else 0.6
    plot = _el(root, "g", {"data-chart-part": "chart-series"})
    label_jobs: list[tuple[float, float, str]] = []
    circle_boxes: list[tuple[float, float, float, float]] = []
    for j, s in enumerate(series):
        markers = _el(plot, "g", {"data-chart-part": f"chart-points-{j}"})
        if "annotate" in s:
            indices = list(s["annotate"])
        elif spec.value_labels:
            indices = list(range(len(s["points"])))
        else:
            indices = []
        label_set = set(indices)
        for pi, (x, y) in enumerate(s["points"]):
            cx, cy = x_proj(x), y_proj(y)
            _el(markers, "circle", {"cx": cx, "cy": cy, "r": r_pt, "fill": colors[j],
                                    "fill-opacity": fill_opacity})
            circle_boxes.append((cx - r_pt - 1.0, cy - r_pt - 1.0, cx + r_pt + 1.0, cy + r_pt + 1.0))
            if pi in label_set:
                label_jobs.append((cx, cy, _format_value(y, value_dec)))
    if label_jobs:
        labels = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        placed: list[tuple[float, float, float, float]] = (
            [b for i, b in enumerate(yboxes) if i in ykeep]
            + [b for i, b in enumerate(xboxes) if i in xkeep]
        )
        top_lim = content_top + unit_room
        bounds = (4.0, top_lim, spec.width - 4.0, x_baseline - 1.12 * label_size - 1.0)
        ls = label_size
        off = r_pt + 4.0
        for cx, cy, text in label_jobs:
            cands = [
                (cx + off, cy + 0.35 * ls, "start"),
                (cx + off, cy - 0.65 * ls, "start"),
                (cx - off, cy + 0.35 * ls, "end"),
                (cx - off, cy - 0.65 * ls, "end"),
                (cx, cy - off - 0.6 * ls, "middle"),
                (cx, cy + off + 0.6 * ls, "middle"),
            ]
            _draw_first_free_label(labels, cands, text, style, placed, fill=style.ink,
                                   bounds=bounds, also_avoid=circle_boxes)
    _draw_legend(root, style, legend_rows, PAD, spec.height - PAD - legend_h)
    return m, total_pts


def _polar(cx: float, cy: float, radius: float, angle: float) -> tuple[float, float]:
    rad = math.radians(angle)
    return cx + radius * math.cos(rad), cy + radius * math.sin(rad)


def _svg_arc_sweep_deg(x0: float, y0: float, x1: float, y1: float, r: float,
                       large: int, sweep_flag: int) -> float:
    """Fallback center-recovery sweep (atan2) for generic arc paths without inner radial edges."""
    if r <= 0:
        return 0.0
    dx, dy = x1 - x0, y1 - y0
    h = math.hypot(dx, dy) / 2.0
    if h <= 1e-9:
        return 0.0
    r_eff = max(r, h)
    sgn = (1.0 if sweep_flag == 1 else -1.0) * (1.0 if large == 0 else -1.0)
    d = sgn * math.sqrt(max(0.0, r_eff * r_eff - h * h))
    tx, ty = dx / (2.0 * h), dy / (2.0 * h)
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    cx, cy = mx + d * (-ty), my + d * tx
    ux, uy = x0 - cx, y0 - cy
    vx, vy = x1 - cx, y1 - cy
    delta = math.degrees(math.atan2(ux * vy - uy * vx, ux * vx + uy * vy))
    chord = math.hypot(dx, dy)
    s_chord = math.degrees(2.0 * math.asin(min(1.0, chord / (2.0 * r)))) if r > 0 else 0.0
    signed = delta if sweep_flag == 1 else -delta
    # Modulo normalization avoids the atan2 +-180 branch cut (so exact 180 deg never becomes
    # -180 deg). Disambiguate only the 0/360 seam (< 5 or > 355 deg) with the exact (unrounded)
    # large flag, where chord-based asin is far from 180 deg and well-conditioned.
    s_mod = signed % 360.0
    if large == 0:
        return s_chord if s_mod > 355.0 else s_mod
    return (360.0 - s_chord) if s_mod < 5.0 else s_mod


def _donut_sweep_deg(numbers: list[float], d: str) -> float:
    """Slice sweep in degrees from outer/inner radial vectors (robust near 180 and near 0/360)."""
    arc_count = len(re.findall(r"[Aa]", d))
    if arc_count >= 4:
        return 360.0
    if arc_count == 0:
        return 0.0
    large = int(round(numbers[5]))
    sweep_flag = int(round(numbers[6])) if len(numbers) > 6 else 1
    rx = numbers[2]
    if len(numbers) >= 18 and "L" in d.upper() and rx > 0:
        p0x, p0y, p1x, p1y = numbers[0], numbers[1], numbers[7], numbers[8]
        q1x, q1y, q0x, q0y = numbers[9], numbers[10], numbers[16], numbers[17]
        ux, uy = p0x - q0x, p0y - q0y
        vx, vy = p1x - q1x, p1y - q1y
        if math.hypot(ux, uy) > 2.0 and math.hypot(vx, vy) > 2.0:
            delta = math.degrees(math.atan2(ux * vy - uy * vx, ux * vx + uy * vy))
            signed = delta if sweep_flag == 1 else -delta
            chord = math.hypot(p1x - p0x, p1y - p0y)
            s_chord = math.degrees(2.0 * math.asin(min(1.0, chord / (2.0 * rx))))
            s_mod = signed % 360.0
            # large is a literal 0/1 flag (never rounded by _f). Normalization modulo 360
            # keeps exact-180 slices away from the atan2 sign flip; chord is used only on
            # the 0/360 seam (< 5 or > 355 deg) where s_chord is well-conditioned.
            if large == 0:
                return s_chord if s_mod > 355.0 else s_mod
            return (360.0 - s_chord) if s_mod < 5.0 else s_mod
    return _svg_arc_sweep_deg(numbers[0], numbers[1], numbers[7], numbers[8], rx, large, sweep_flag)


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


def _percent_label(value: float, total: float) -> str:
    pct = value / total * 100.0
    return _format_value(pct, 1) + "%"


def _donut_outer_label_values(values: list[float]) -> list[float]:
    """Positive slice values that receive an outer percentage label (>= MIN_DONUT_LABEL_SHARE)."""
    total = sum(values)
    if total <= 0:
        return []
    return [float(v) for v in values if v > 0 and (v / total) >= MIN_DONUT_LABEL_SHARE]


def _render_donut(root: etree._Element, spec: _Spec, style: _Style, data: dict[str, Any]) -> tuple[int, int]:
    labels, values = data["labels"], data["values"]
    n = len(labels)
    total = sum(values)
    # Filter value > 0 consistently for slices, legend and outer labels
    pos_items = [(i, labels[i], values[i]) for i in range(n) if values[i] > 0]
    n_pos = len(pos_items)
    palette = style.palette
    colors = [palette[k % len(palette)] for k in range(n_pos)]
    content_top = _draw_title(root, style, spec)
    legend_items = [(label, colors[k]) for k, (_, label, _) in enumerate(pos_items)]
    legend_rows = _legend_plan(legend_items, style, spec.width - 2 * PAD) if spec.show_legend else []
    legend_h = _legend_height(legend_rows, style)
    legend_gap = 8.0 if legend_rows else 0.0
    area_bottom = (spec.height - PAD - legend_h - legend_gap) if legend_rows else (spec.height - PAD)
    avail_h = area_bottom - content_top
    label_size = style.label_size

    max_pct_w = max(_text_width(_percent_label(v, total), label_size) for v in values if v > 0) \
        if spec.value_labels else 0.0
    side_room = (max_pct_w + 16.0) if spec.value_labels else 2.0
    vert_room = (label_size + 12.0) if spec.value_labels else 2.0
    r_out = min((spec.width - 2 * PAD) / 2.0 - side_room, avail_h / 2.0 - vert_room)
    if r_out < 8.0 or avail_h < 24.0:
        fail("chart_size_invalid",
             f"Chart canvas {_f(spec.width)}x{_f(spec.height)} px is too small for this donut chart.",
             hint="Increase --width or --height (defaults: 360x220).")
    r_in = r_out * 0.58
    cx = spec.width / 2.0
    cy = content_top + avail_h / 2.0
    slices = _el(root, "g", {"data-chart-part": "chart-slices"})
    angle = -90.0
    mids: list[tuple[int, int, float, float, str]] = []  # (orig_i, pos_k, a0, sweep, colour)
    angle_cursor = -90.0
    for k, (orig_i, label, value) in enumerate(pos_items):
        sweep = 360.0 * value / total
        a0 = angle_cursor
        d = _donut_path(cx, cy, r_out, r_in, a0, a0 + sweep)
        _el(slices, "path", {"data-chart-part": f"chart-slice-{orig_i}", "d": d, "fill": colors[k],
                             "stroke": style.surface, "stroke-width": 1.2})
        mids.append((orig_i, k, a0, sweep, colors[k]))
        angle_cursor += sweep

    if spec.value_labels:
        labels_group = _el(root, "g", {"data-chart-part": "chart-value-labels"})
        leaders = _el(root, "g", {"data-chart-part": "chart-donut-leaders"})
        min_share = MIN_DONUT_LABEL_SHARE
        right_side: list[tuple[float, float, str, float]] = []  # (ideal_baseline_y, mid_rad, text, target_y)
        left_side: list[tuple[float, float, str, float]] = []
        for orig_i, k, a0, sweep, colour in mids:
            value = values[orig_i]
            if value <= 0 or (value / total) < min_share:
                continue
            mid_deg = a0 + sweep / 2.0
            rad = math.radians(mid_deg)
            r_lab = r_out + 6.0
            ideal_y = cy + r_lab * math.sin(rad) + 0.35 * label_size
            text = _percent_label(value, total)
            if math.cos(rad) >= 0:
                right_side.append((ideal_y, mid_deg, text, colour))
            else:
                left_side.append((ideal_y, mid_deg, text, colour))
        min_gap = 1.56 * label_size
        top_lim = content_top + 1.12 * label_size + 1.0
        bot_lim = max(top_lim, area_bottom - 0.36 * label_size - 2.0)
        placed: list[tuple[float, float, float, float]] = []
        bounds = (4.0, content_top, spec.width - 4.0, area_bottom - 0.5)
        for side_items, is_right in ((right_side, True), (left_side, False)):
            side_items.sort(key=lambda item: item[0])
            bys = _repel_1d([it[0] for it in side_items], min_gap, top_lim, bot_lim)
            rail_x = (cx + r_out + 12.0) if is_right else (cx - r_out - 12.0)
            anchor = "start" if is_right else "end"
            for (_, mid_deg, text, colour), by in zip(side_items, bys):
                cands = [(rail_x, by, anchor), (rail_x, by - 1.8, anchor), (rail_x, by + 1.8, anchor)]
                chosen = _draw_first_free_label(labels_group, cands, text, style, placed,
                                                fill=style.ink, bounds=bounds)
                if chosen is not None:
                    sx, sy = _polar(cx, cy, r_out + 2.0, mid_deg)
                    ex = rail_x - 3.0 if is_right else rail_x + 3.0
                    ey = by - 0.38 * label_size
                    _el(leaders, "line", {"x1": sx, "y1": sy, "x2": ex, "y2": ey,
                                          "stroke": colour, "stroke-width": 1.0,
                                          "data-chart-part": "chart-donut-leader"})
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


# -- geometry verification ----------------------------------------------------

def _local(element: Any) -> str:
    if not isinstance(element.tag, str):
        return ""
    return etree.QName(element).localname


def _parse_svg(source: Any) -> etree._Element:
    if isinstance(source, etree._Element):
        return source
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-8")
    elif isinstance(source, str):
        stripped = source.strip()
        if stripped.startswith("<"):
            text = stripped
        else:
            path = Path(source)
            if not path.is_file():
                fail("chart_verify_missing", f"SVG file does not exist: {source}")
            text = path.read_text(encoding="utf-8")
    else:
        fail("chart_verify_invalid", "verify_geometry expects an SVG path, XML string or element.")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        return etree.fromstring(text.encode("utf-8"), parser)
    except Exception as exc:  # noqa: BLE001
        fail("chart_verify_invalid", f"SVG cannot be parsed: {exc}")


def _by_part(root: etree._Element, part: str) -> etree._Element | None:
    for element in root.iter():
        if isinstance(element.tag, str) and element.get("data-chart-part") == part:
            return element
    return None


def _by_parts(root: etree._Element, part: str) -> list[etree._Element]:
    return [el for el in root.iter() if isinstance(el.tag, str) and el.get("data-chart-part") == part]


def _rects(group: Any) -> list[dict[str, float]]:
    rects: list[dict[str, float]] = []
    if group is None:
        return rects
    for element in group.iter():
        if _local(element) != "rect":
            continue
        try:
            rects.append({
                "x": float(element.get("x") or 0.0),
                "y": float(element.get("y") or 0.0),
                "width": float(element.get("width") or 0.0),
                "height": float(element.get("height") or 0.0),
            })
        except (TypeError, ValueError):
            continue
    return rects


def _axis_zero(root: etree._Element, orientation: str) -> float | None:
    axis = _by_part(root, "chart-axis")
    if axis is None:
        return None
    for element in axis.iter():
        if _local(element) != "line":
            continue
        try:
            x1, y1 = float(element.get("x1") or 0.0), float(element.get("y1") or 0.0)
            x2, y2 = float(element.get("x2") or 0.0), float(element.get("y2") or 0.0)
        except (TypeError, ValueError):
            continue
        if orientation == "vertical" and abs(y1 - y2) <= 1e-6 and abs(x2 - x1) > 20.0:
            return y1
        if orientation == "horizontal" and abs(x1 - x2) <= 1e-6 and abs(y2 - y1) > 20.0:
            return x1
    return None


def _fit_origin(values: list[float], observed: list[float]) -> tuple[float | None, list[float]]:
    denom = sum(value * value for value in values)
    if denom <= 1e-12:
        return None, []
    scale = sum(value * item for value, item in zip(values, observed)) / denom
    return scale, [abs(item - scale * value) for value, item in zip(values, observed)]


def _fit_affine(xs: list[float], ys: list[float]) -> tuple[float | None, list[float]]:
    count = len(xs)
    if count < 2:
        return None, []
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 1e-12:
        return None, []
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
    intercept = mean_y - slope * mean_x
    return slope, [abs(y - (slope * x + intercept)) for x, y in zip(xs, ys)]


def _infer_kind(root: etree._Element, data: Any) -> str:
    declared = (root.get("data-chart") or "").strip().lower()
    if declared in CHART_TYPES:
        return declared
    if isinstance(data, dict):
        if isinstance(data.get("labels"), list) and isinstance(data.get("values"), list):
            return "donut"
        if isinstance(data.get("categories"), list) and isinstance(data.get("values"), list) \
                and "series" not in data:
            return "waterfall"
        series = data.get("series")
        if isinstance(series, list) and series and all(isinstance(item, dict) and "points" in item for item in series):
            return "scatter"
        if isinstance(data.get("categories"), list) and isinstance(series, list):
            return "bar"
    return "bar"


def _view_box(root: etree._Element) -> tuple[float, float, float, float] | None:
    vb = (root.get("viewBox") or "").strip()
    parts = vb.replace(",", " ").split()
    if len(parts) == 4:
        try:
            x, y, w, h = (float(p) for p in parts)
            if w > 0 and h > 0:
                return x, y, w, h
        except ValueError:
            return None
    return None


def _verify_text_items(root: etree._Element, *, check_fn, tolerance: float, bounds: tuple[float, float, float, float] | None,
                       min_font_pt: float | None, content_w_pt: float | None) -> float | None:
    """Scale-independent text checks (always) + optional physical font-size gate at target display width.

    Text issues never modify geometric max_error_px (check_fn receives track_max=False).
    Returns minimum physical font size in pt when a display width gate is active, else None.
    """
    vb = _view_box(root)
    if vb is not None and bounds is None:
        bounds = (vb[0], vb[1], vb[0] + vb[2], vb[1] + vb[3])
    text_boxes: list[tuple[tuple[float, float, float, float], str]] = []
    for el in root.iter():
        if _local(el) != "text":
            continue
        content = "".join(el.itertext())
        if not content or not content.strip():
            continue
        try:
            x = float(el.get("x") or 0.0)
            y = float(el.get("y") or 0.0)
            size = float(el.get("font-size") or 12.0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(size) or size <= 0:
            continue
        anchor = el.get("text-anchor") or "start"
        try:
            weight = int(float(el.get("font-weight") or 400))
        except (TypeError, ValueError):
            weight = 400
        bold = weight >= 600
        env = _text_box(x, y, content, size, anchor, bold=bold, full_envelope=True)
        if bounds is not None:
            clip_over = max(bounds[0] - env[0], env[2] - bounds[2], bounds[1] - env[1], env[3] - bounds[3], 0.0)
            check_fn(clip_over <= tolerance, clip_over,
                     f"Text {content!r} extends {clip_over:.2f}px outside the SVG viewBox and would be clipped "
                     f"by the viewer / dropped from the PDF text stream.",
                     code="chart_text_clipped", track_max=False, reason="text_outside_viewbox",
                     text=content, overflow_px=round(clip_over, 3))
        ink_box = _text_box(x, y, content, size, anchor, bold=bold)
        text_boxes.append((ink_box, content))
        if min_font_pt is not None and content_w_pt is not None and vb is not None:
            scale_pt_per_unit = content_w_pt / vb[2]
            physical_pt = size * scale_pt_per_unit
            check_fn(physical_pt >= min_font_pt - 1e-6, 0.0,
                     f"Text {content!r} renders at {physical_pt:.2f}pt at the target display width "
                     f"({physical_pt:.2f}pt < {min_font_pt:g}pt minimum); reduce canvas width or enlarge the figure.",
                     code="chart_text_too_small", track_max=False, reason="font_too_small",
                     text=content, font_pt=round(physical_pt, 2), min_font_pt=min_font_pt)

    for i in range(len(text_boxes)):
        bi, ti = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            bj, tj = text_boxes[j]
            if _boxes_overlap(bi, bj, x_tol=1.5, y_min=2.5, y_frac=0.2):
                ix = max(0.0, min(bi[2], bj[2]) - max(bi[0], bj[0]))
                iy = max(0.0, min(bi[3], bj[3]) - max(bi[1], bj[1]))
                check_fn(False, 0.0,
                         f"Text labels {ti!r} and {tj!r} overlap by {ix:.1f}x{iy:.1f}px.",
                         code="chart_text_overlap", track_max=False, reason="text_overlap",
                         text=ti, other_text=tj, overlap_area=round(ix * iy, 1))

    legend = _by_part(root, "chart-legend")
    if legend is not None:
        l_rects = _rects(legend)
        l_text_els = [el for el in legend.iter() if _local(el) == "text" and (el.text or "").strip()]
        legend_boxes: list[tuple[float, float, float, float]] = []
        for el in l_text_els:
            sz = float(el.get("font-size") or 12.0)
            legend_boxes.append(_text_box(float(el.get("x") or 0.0), float(el.get("y") or 0.0),
                                          el.text or "", sz, el.get("text-anchor") or "start"))
        for r in l_rects:
            rb = (r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"])
            for tb, te in zip(legend_boxes, [(el.text or "") for el in l_text_els]):
                ix = min(rb[2], tb[2]) - max(rb[0], tb[0])
                iy = min(rb[3], tb[3]) - max(rb[1], tb[1])
                if ix > 1.0 and iy > 1.0:
                    check_fn(False, 0.0, f"Legend swatch overlaps legend label {te!r} ({ix:.1f}x{iy:.1f}px).",
                             code="chart_text_overlap", track_max=False, reason="legend_swatch_overlap", text=te)
                    break

    if min_font_pt is not None and content_w_pt is not None and vb is not None:
        return content_w_pt / vb[2]
    return None


def verify_geometry(source: Any, data: Any, kind: str | None = None, tolerance: float = 1.0, *,
                    data_size: str | None = None, target_width_mm: float | None = None,
                    tokens: dict[str, Any] | None = None, min_font_pt: float = 7.0,
                    total_label: str = "合计", unit: str | None = None,
                    kinds: list[str] | str | None = None,
                    zero_baseline: bool | None = None) -> dict[str, Any]:
    """Check drawn SVG geometry (and text layout/clipping) against input values.

    Geometry uses a shared 1 px default tolerance and derives scale independently from
    the data. Text checks verify text stays inside viewBox, text boxes do not overlap and
    legend swatches do not overlap legend text; pass data_size ("small"/"medium"/"large"/"full")
    or target_width_mm to also enforce min_font_pt at the physical display width. Text issues
    never change geometry max_error_px.
    """
    root = _parse_svg(source)
    chosen_kind = kind or _infer_kind(root, data)
    result: dict[str, Any] = {
        "ok": False,
        "kind": chosen_kind,
        "tolerance_px": float(tolerance),
        "checks": 0,
        "max_error_px": 0.0,
        "issues": [],
        "data_sha256": "",
    }
    if chosen_kind not in CHART_TYPES:
        result["issues"].append({"code": "chart_geometry_mismatch",
                                 "message": f"Unknown chart kind '{chosen_kind}' for geometry verification."})
        return result
    if data_size is not None and data_size not in DATA_SIZE_FRACTIONS:
        result["issues"].append({"code": "chart_size_invalid",
                                 "message": f"Unknown data_size '{data_size}'; expected one of {sorted(DATA_SIZE_FRACTIONS)}."})
        return result
    try:
        normalized = _prepare_data(chosen_kind, data, unit=unit, kinds=kinds, zero_baseline=zero_baseline)
    except Exception as exc:  # noqa: BLE001 - chart_data_invalid is reported by callers
        result["issues"].append({"code": "chart_geometry_mismatch",
                                 "message": f"Input data cannot be verified: {exc}"})
        return result
    result["data_sha256"] = _data_digest(normalized)

    issues: list[dict[str, Any]] = result["issues"]
    state = {"checks": 0, "max_error": 0.0}

    def check(ok: bool, error: float, message: str, *, code: str = "chart_geometry_mismatch",
              track_max: bool = True, **detail: Any) -> None:
        state["checks"] += 1
        pixel_error = float(error)
        if track_max:
            state["max_error"] = max(state["max_error"], pixel_error)
        if not ok:
            record = {"code": code, "message": message, "error_px": round(pixel_error, 4)}
            record.update(detail)
            issues.append(record)

    def verify_bars(rects: list[dict[str, float]], categories: list[str], series: list[dict[str, Any]],
                    *, horizontal: bool = False) -> None:
        expected: list[tuple[int, int, float]] = []
        for i in range(len(categories)):
            for j, item in enumerate(series):
                value = float(item["values"][i])
                if abs(value) > 1e-12:
                    expected.append((i, j, value))
        if len(rects) != len(expected):
            check(False, tolerance + 1.0,
                  f"Expected {len(expected)} bars for the data but found {len(rects)} drawn bars.",
                  reason="rect_count", expected=len(expected), actual=len(rects))
            return
        if not expected:
            return
        zero = _axis_zero(root, "horizontal" if horizontal else "vertical")
        values = [abs(value) for _, _, value in expected]
        if horizontal:
            observed = [rect["width"] for rect in rects]
            fallback_zero = min(rect["x"] for rect in rects) if all(v >= 0 for _, _, v in expected) \
                else max(rect["x"] + rect["width"] for rect in rects)
            anchor_positions = [(rect["x"] + rect["width"]) if value < 0 else rect["x"]
                                for rect, (_, _, value) in zip(rects, expected)]
        else:
            observed = [rect["height"] for rect in rects]
            fallback_zero = max(rect["y"] + rect["height"] for rect in rects) if all(v >= 0 for _, _, v in expected) \
                else min(rect["y"] for rect in rects)
            anchor_positions = [rect["y"] if value < 0 else (rect["y"] + rect["height"])
                                for rect, (_, _, value) in zip(rects, expected)]
        if zero is None:
            zero = fallback_zero
        scale, errors = _fit_origin(values, observed)
        if scale is None:
            return
        for index, (rect, (i, j, value), observed_px, error, anchor) in enumerate(
                zip(rects, expected, observed, errors, anchor_positions)):
            expected_px = scale * abs(value)
            name = series[j]["name"]
            axis_name = "width" if horizontal else "height"
            check(error <= tolerance, error,
                  f"Bar {index + 1} (category '{categories[i]}', series '{name}') for value {value:g} "
                  f"expected {expected_px:.2f}px {axis_name} but drew {observed_px:.2f}px "
                  f"(error {error:.2f}px > {tolerance:g}px).",
                  reason="bar_height", category=categories[i], series=name, value=value,
                  expected_px=round(expected_px, 3), actual_px=round(observed_px, 3))
            anchor_error = abs(anchor - zero) if zero is not None else 0.0
            check(anchor_error <= tolerance, anchor_error,
                  f"Bar {index + 1} (category '{categories[i]}', series '{name}') does not start at the "
                  f"shared zero baseline (off by {anchor_error:.2f}px).",
                  reason="bar_baseline", category=categories[i], series=name,
                  expected_px=round(zero or 0.0, 3), actual_px=round(anchor, 3))

    if chosen_kind == "bar":
        group = _by_part(root, "chart-series")
        if group is None:
            group = root
        verify_bars(_rects(group), normalized["categories"], normalized["series"])
    elif chosen_kind == "hbar":
        group = _by_part(root, "chart-series")
        if group is None:
            group = root
        verify_bars(_rects(group), normalized["categories"], normalized["series"], horizontal=True)
    elif chosen_kind == "stacked-bar":
        group = _by_part(root, "chart-series")
        if group is None:
            group = root
        rects = _rects(group)
        categories, series = normalized["categories"], normalized["series"]
        expected: list[tuple[int, int, float, float, float]] = []
        for i in range(len(categories)):
            pos = neg = 0.0
            for j, item in enumerate(series):
                value = float(item["values"][i])
                start = pos if value >= 0 else neg
                end = start + value
                if value >= 0:
                    pos = end
                else:
                    neg = end
                if abs(value) > 1e-12:
                    expected.append((i, j, value, start, end))
        if len(rects) != len(expected):
            check(False, tolerance + 1.0,
                  f"Expected {len(expected)} stacked segments but found {len(rects)} drawn bars.",
                  reason="rect_count", expected=len(expected), actual=len(rects))
        else:
            values = [abs(value) for _, _, value, _, _ in expected]
            observed = [rect["height"] for rect in rects]
            scale, errors = _fit_origin(values, observed)
            zero = _axis_zero(root, "vertical")
            if zero is None and rects:
                zero = max(rect["y"] + rect["height"] for rect in rects) if all(v >= 0 for _, _, v, _, _ in expected) \
                    else min(rect["y"] for rect in rects)
            if scale is not None:
                for index, (rect, (i, j, value, start, end), observed_px, error) in enumerate(
                        zip(rects, expected, observed, errors)):
                    if zero is not None:
                        expected_top = zero - scale * max(start, end)
                        expected_bottom = zero - scale * min(start, end)
                        position_error = max(abs(rect["y"] - expected_top),
                                             abs(rect["y"] + rect["height"] - expected_bottom))
                        error = max(error, position_error)
                    check(error <= tolerance, error,
                          f"Stacked segment {index + 1} (category '{categories[i]}', series '{series[j]['name']}') "
                          f"for value {value:g} expected {scale * abs(value):.2f}px but drew {observed_px:.2f}px.",
                          reason="stacked_height", category=categories[i], series=series[j]["name"], value=value,
                          expected_px=round(scale * abs(value), 3), actual_px=round(observed_px, 3))
    elif chosen_kind == "waterfall":
        group = _by_part(root, "chart-series")
        if group is None:
            group = root
        rects = _rects(group)
        try:
            bars = _waterfall_plan(normalized["categories"], normalized["values"], normalized["kinds"], total_label)
        except Exception as exc:  # noqa: BLE001
            check(False, tolerance + 1.0, f"Waterfall kinds/values are inconsistent: {exc}",
                  reason="waterfall_plan_invalid")
            bars = []
        steps = [(start, end, value, label) for (label, kind_name, value, start, end) in bars]
        expected = [(i, value, start, end, label) for i, (start, end, value, label) in enumerate(steps)
                    if abs(end - start) > 1e-12]
        if len(rects) != len(expected):
            check(False, tolerance + 1.0,
                  f"Expected {len(expected)} waterfall bars but found {len(rects)} drawn bars.",
                  reason="rect_count", expected=len(expected), actual=len(rects))
        elif expected:
            observed = [rect["height"] for rect in rects]
            mags = [abs(value) for _, value, _, _, _ in expected]
            scale, errors = _fit_origin(mags, observed)
            zero = _axis_zero(root, "vertical")
            if scale is not None:
                for index, (rect, (i, value, start, end, label), observed_px, error) in enumerate(
                        zip(rects, expected, observed, errors)):
                    if zero is not None:
                        expected_top = zero - scale * max(start, end)
                        expected_bottom = zero - scale * min(start, end)
                        error = max(error, abs(rect["y"] - expected_top),
                                    abs(rect["y"] + rect["height"] - expected_bottom))
                    check(error <= tolerance, error,
                          f"Waterfall bar {index + 1} ({label}) for value {value:g} expected "
                          f"{scale * abs(value):.2f}px but drew {observed_px:.2f}px.",
                          reason="waterfall_height", category=label, value=value,
                          expected_px=round(scale * abs(value), 3), actual_px=round(observed_px, 3))
    elif chosen_kind in ("line", "area"):
        categories, series = normalized["categories"], normalized["series"]
        group = _by_part(root, "chart-series")
        if group is None:
            check(False, tolerance + 1.0, "Line chart has no chart-series group.", reason="missing_series")
        else:
            for j, item in enumerate(series):
                markers = _by_part(root, f"chart-points-{j}")
                circles = [el for el in (markers.iter() if markers is not None else [])
                           if _local(el) == "circle"]
                values = [float(v) for v in item["values"]]
                if len(circles) != len(values):
                    check(False, tolerance + 1.0,
                          f"Series '{item['name']}' expected {len(values)} points but found {len(circles)}.",
                          reason="point_count", series=item["name"], expected=len(values), actual=len(circles))
                    continue
                try:
                    cxs = [float(el.get("cx") or 0.0) for el in circles]
                    cys = [float(el.get("cy") or 0.0) for el in circles]
                except (TypeError, ValueError):
                    check(False, tolerance + 1.0, f"Series '{item['name']}' has unreadable point coordinates.",
                          reason="point_invalid", series=item["name"])
                    continue
                if len(values) >= 2:
                    x_slope, x_errors = _fit_affine([float(i) for i in range(len(values))], cxs)
                    y_slope, y_errors = _fit_affine(values, cys)
                    x_error = max(x_errors) if x_errors else 0.0
                    y_error = max(y_errors) if y_errors else 0.0
                    if x_slope is not None and x_slope <= 0:
                        check(False, tolerance + 1.0,
                              f"Series '{item['name']}' x positions are not increasing left to right.",
                              reason="axis_direction", series=item["name"])
                    if y_slope is not None and max(values) != min(values) and y_slope >= 0:
                        check(False, tolerance + 1.0,
                              f"Series '{item['name']}' y positions do not match the value direction.",
                              reason="axis_direction", series=item["name"])
                    check(max(x_error, y_error) <= tolerance, max(x_error, y_error),
                          f"Series '{item['name']}' points deviate by up to {max(x_error, y_error):.2f}px "
                          f"from an exact linear scale through the data.",
                          reason="point_position", series=item["name"],
                          expected_px=0.0, actual_px=round(max(x_error, y_error), 3))
                polylines = [el for el in group.iter() if _local(el) == "polyline"]
                if len(values) >= 2 and len(polylines) > j:
                    points_text = polylines[j].get("points") or ""
                    pairs = []
                    for token in points_text.split():
                        if "," in token:
                            try:
                                px, py = token.split(",", 1)
                                pairs.append((float(px), float(py)))
                            except ValueError:
                                continue
                    if len(pairs) == len(values):
                        deviation = max(max(abs(px - cx), abs(py - cy))
                                        for (px, py), (cx, cy) in zip(pairs, zip(cxs, cys))) \
                            if pairs else 0.0
                        check(deviation <= tolerance, deviation,
                              f"Series '{item['name']}' polyline deviates from its data points by {deviation:.2f}px.",
                              reason="polyline_position", series=item["name"],
                              expected_px=0.0, actual_px=round(deviation, 3))
    elif chosen_kind == "scatter":
        group = _by_part(root, "chart-series")
        if group is None:
            group = root
        for j, item in enumerate(normalized["series"]):
            markers = _by_part(root, f"chart-points-{j}")
            circles = [el for el in ((markers if markers is not None else group).iter())
                       if _local(el) == "circle"]
            points = item["points"]
            if len(circles) != len(points):
                check(False, tolerance + 1.0,
                      f"Series '{item['name']}' expected {len(points)} points but found {len(circles)}.",
                      reason="point_count", series=item["name"], expected=len(points), actual=len(circles))
                continue
            try:
                cxs = [float(el.get("cx") or 0.0) for el in circles]
                cys = [float(el.get("cy") or 0.0) for el in circles]
            except (TypeError, ValueError):
                check(False, tolerance + 1.0, f"Series '{item['name']}' has unreadable point coordinates.",
                      reason="point_invalid", series=item["name"])
                continue
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
            x_error = y_error = 0.0
            if len(points) >= 2:
                x_slope, x_errors = _fit_affine(xs, cxs)
                y_slope, y_errors = _fit_affine(ys, cys)
                x_error = max(x_errors) if x_errors else 0.0
                y_error = max(y_errors) if y_errors else 0.0
                if x_slope is not None and max(xs) != min(xs) and x_slope <= 0:
                    check(False, tolerance + 1.0, f"Series '{item['name']}' x axis is not ascending.",
                          reason="axis_direction", series=item["name"])
                if y_slope is not None and max(ys) != min(ys) and y_slope >= 0:
                    check(False, tolerance + 1.0, f"Series '{item['name']}' y axis is not ascending upward.",
                          reason="axis_direction", series=item["name"])
            error = max(x_error, y_error)
            check(error <= tolerance, error,
                  f"Series '{item['name']}' points deviate by up to {error:.2f}px from an exact linear "
                  f"scale through the data.", reason="point_position", series=item["name"],
                  expected_px=0.0, actual_px=round(error, 3))
    elif chosen_kind == "donut":
        values = [float(v) for v in normalized["values"]]
        total = sum(values)
        group = _by_part(root, "chart-slices")
        if group is None:
            group = root
        paths = [el for el in group.iter() if _local(el) == "path" and (el.get("d") or "").strip()]
        tagged = [el for el in paths if (el.get("data-chart-part") or "").startswith("chart-slice-")]
        if tagged:
            paths = tagged
        expected = [value for value in values if value > 0]
        if len(paths) != len(expected):
            check(False, tolerance + 1.0,
                  f"Expected {len(expected)} donut slices but found {len(paths)} paths.",
                  reason="slice_count", expected=len(expected), actual=len(paths))
        else:
            number_re = re.compile(r"-?\d+(?:\.\d+)?")
            for index, (path, value) in enumerate(zip(paths, expected)):
                d = path.get("d") or ""
                numbers = [float(number) for number in number_re.findall(d)]
                arc_count = len(re.findall(r"[Aa]", d))
                if len(numbers) < 9 or arc_count == 0:
                    check(False, tolerance + 1.0, f"Donut slice {index + 1} has an unreadable path.",
                          reason="slice_path", slice=index + 1)
                    continue
                x0, y0 = numbers[0], numbers[1]
                rx = numbers[2]
                large = int(round(numbers[5]))
                sweep_flag = int(round(numbers[6]))
                x1, y1 = numbers[7], numbers[8]
                if rx <= 0:
                    check(False, tolerance + 1.0, f"Donut slice {index + 1} has an invalid radius.",
                          reason="slice_path", slice=index + 1)
                    continue
                if arc_count >= 4:
                    sweep = 360.0
                else:
                    sweep = _donut_sweep_deg(numbers, d)
                expected_sweep = 360.0 * value / total
                angle_error = abs(sweep - expected_sweep)
                pixel_error = math.radians(angle_error) * rx
                check(pixel_error <= tolerance, pixel_error,
                      f"Donut slice {index + 1} for value {value:g} should sweep {expected_sweep:.2f} degrees "
                      f"but sweeps {sweep:.2f} degrees (arc error {pixel_error:.2f}px).",
                      reason="slice_angle", slice=index + 1, value=value,
                      expected_px=round(expected_sweep, 3), actual_px=round(sweep, 3))
        labels_group = _by_part(root, "chart-value-labels")
        if labels_group is not None:
            texts = [el.text or "" for el in labels_group.iter() if _local(el) == "text"]
            percentages = sorted(text for text in texts if text.strip().endswith("%"))
            expected_labels = sorted(_percent_label(value, total) for value in _donut_outer_label_values(values))
            check(percentages == expected_labels, 0.0 if percentages == expected_labels else tolerance + 1.0,
                  f"Donut percentage labels {percentages} do not match the expected outer labels {expected_labels}.",
                  reason="slice_labels", expected=expected_labels, actual=percentages)

    # -- text layout / clipping / optional physical font-size gate --
    content_w_pt = None
    if data_size is not None or target_width_mm is not None:
        tok = tokens if tokens is not None else tokens_module.default_tokens()
        col_w_mm = tokens_module.content_box_mm(tok)[0]
        col_w_pt = col_w_mm * 72.0 / 25.4
        if target_width_mm is not None:
            display_pt = float(target_width_mm) * 72.0 / 25.4
        else:
            display_pt = col_w_pt * DATA_SIZE_FRACTIONS[data_size]
        vb = _view_box(root)
        vw = vb[2] if vb is not None else float(root.get("width") or 360.0)
        # <img> intrinsic CSS width is viewBox width px (vw * 0.75 pt), capped by max-width
        content_w_pt = min(vw * 0.75, display_pt)
    _verify_text_items(root, check_fn=check, tolerance=tolerance, bounds=None,
                       min_font_pt=(float(min_font_pt) if content_w_pt is not None else None),
                       content_w_pt=content_w_pt)

    result["checks"] = state["checks"]
    result["max_error_px"] = round(state["max_error"], 4)
    result["ok"] = not issues
    return result


def _data_digest(data: Any) -> str:
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


def generate(project: Project, kind: str, data: Any, *, title: str = "", out: str | None = None,
             width: float = 360.0, height: float = 220.0, value_labels: bool | None = None,
             show_legend: bool = True, unit: str | None = None,
             kinds: list[str] | str | None = None, zero_baseline: bool | None = None,
             data_size: str | None = None, target_width_mm: float | None = None,
             min_font_pt: float = 7.0) -> dict[str, Any]:
    """Generate, verify and write one chart SVG; shared by the CLI and figure matching."""
    if kind not in CHART_TYPES:
        fail("chart_type_unknown", f"Unknown chart type '{kind}'.",
             hint="Supported types: " + ", ".join(CHART_TYPES) + ".")
    for name, value in (("width", width), ("height", height)):
        if not math.isfinite(float(value)) or not 120.0 <= float(value) <= 2400.0:
            fail("chart_size_invalid", f"--{name} must be between 120 and 2400 px, got {value!r}.")
    if data_size is not None and target_width_mm is not None:
        fail("chart_size_invalid", "--data-size and --target-width-mm are mutually exclusive.")
    if data_size is not None and data_size not in DATA_SIZE_FRACTIONS:
        fail("chart_size_invalid", f"Unknown data_size '{data_size}'; expected one of {sorted(DATA_SIZE_FRACTIONS)}.")
    if target_width_mm is not None and (not math.isfinite(float(target_width_mm)) or float(target_width_mm) <= 0):
        fail("chart_size_invalid", f"target_width_mm must be a positive finite number, got {target_width_mm!r}.")
    width, height = round(float(width), 1), round(float(height), 1)
    normalized = _prepare_data(kind, data, unit=unit, kinds=kinds, zero_baseline=zero_baseline)
    tokens = tokens_module.load(project.theme)
    style = _style(tokens)
    effective_vl = (kind == "waterfall") if value_labels is None else bool(value_labels)
    title = " ".join((title or "").split())
    spec = _Spec(kind=kind, width=width, height=height, title=title,
                 value_labels=effective_vl, show_legend=bool(show_legend))
    label = title or DESCRIPTIONS[kind]
    root = _new_root(width, height, label)
    root.set("data-chart", kind)
    language = str(project.document.get("language") or "zh-CN").lower()
    total_label = "合计" if language.startswith("zh") else "Total"
    series_count, category_count = _render(root, spec, style, normalized, total_label)
    geometry = verify_geometry(root, normalized, kind=kind, data_size=data_size,
                               target_width_mm=target_width_mm, tokens=tokens,
                               total_label=total_label, min_font_pt=min_font_pt)
    if not geometry["ok"]:
        first_code = geometry["issues"][0].get("code", "chart_geometry_mismatch")
        fail(first_code,
             "Generated chart failed geometry/text verification: " + geometry["issues"][0]["message"],
             details={"geometry": geometry})
    payload = (etree.tostring(root, encoding="unicode") + "\n").encode("utf-8")
    slug = _slug(title or kind, fallback=kind)
    target = _resolve_out(project, out, Path("assets") / "charts" / f"{slug}.svg")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    tok_col_w_pt = tokens_module.content_box_mm(tokens)[0] * 72.0 / 25.4
    full_display_pt = min(width * 0.75, tok_col_w_pt)
    min_pt_full = min(
        (float(el.get("font-size") or 12.0) * (full_display_pt / width))
        for el in root.iter() if _local(el) == "text" and (el.text or "").strip()
    ) if any(_local(el) == "text" for el in root.iter()) else 0.0
    return {
        "ok": True,
        "path": project.rel(target),
        "type": kind,
        "series": series_count,
        "categories": category_count,
        "bytes": len(payload),
        "data_sha256": _data_digest(normalized),
        "geometry": {"ok": True, "checks": geometry["checks"], "max_error_px": geometry["max_error_px"]},
        "width": width,
        "height": height,
        "min_font_pt_full": round(min_pt_full, 3),
    }


def _total_label_for(project: Project) -> str:
    language = str(project.document.get("language") or "zh-CN").lower()
    return "合计" if language.startswith("zh") else "Total"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a theme-aware vector chart SVG for a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--type", dest="kind", required=True, help="Chart type: " + ", ".join(CHART_TYPES))
    parser.add_argument("--data", required=True, help="Chart data as a JSON file, or '-' to read stdin")
    parser.add_argument("--title", default="", help="Chart title (also names the default output file)")
    parser.add_argument("--out", help="Output SVG path inside the project (default: assets/charts/<slug>.svg)")
    parser.add_argument("--width", type=float, default=360.0, help="Canvas width in px (default: 360)")
    parser.add_argument("--height", type=float, default=220.0, help="Canvas height in px (default: 220)")
    parser.add_argument("--value-labels", dest="value_labels", action="store_true", default=None,
                        help="Draw value labels (default off except waterfall, which defaults to signed labels)")
    parser.add_argument("--no-value-labels", dest="value_labels", action="store_false",
                        help="Suppress value labels (overrides waterfall default labels and JSON defaults)")
    parser.add_argument("--no-legend", action="store_true", help="Never draw the legend")
    parser.add_argument("--unit", default=None,
                        help="Axis unit label drawn above plot top-left (Cartesian charts only)")
    parser.add_argument("--zero-baseline", dest="zero_baseline", action="store_true", default=None,
                        help="Force zero-based value axis (default for area; line uses adaptive domain by default)")
    parser.add_argument("--no-zero-baseline", dest="zero_baseline", action="store_false",
                        help="Use non-zero adaptive domain for line/area")
    parser.add_argument("--kinds", default=None, metavar="K1,K2,...",
                        help="Waterfall only: comma-separated 'delta'/'total' per value (default: all delta; "
                             "total bars start at 0 and equal running sum)")
    parser.add_argument("--data-size", default=None, choices=sorted(DATA_SIZE_FRACTIONS),
                        help="Target figure data-size tier (35/55/80/100%% of content width); enables physical min-font check")
    parser.add_argument("--target-width-mm", type=float, default=None,
                        help="Expected rendered <img> width in mm; enables physical min-font check")
    parser.add_argument("--min-font-pt", type=float, default=7.0,
                        help="Minimum physical label size in pt enforced with --data-size or --target-width-mm (default: 7)")
    parser.add_argument("--verify", metavar="SVG", help="Verify an existing SVG's geometry and text layout against the data instead of writing")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    if args.kind not in CHART_TYPES:
        fail("chart_type_unknown", f"Unknown chart type '{args.kind}'.",
             hint="Supported types: " + ", ".join(CHART_TYPES) + ".")

    data_source = args.data
    if data_source != "-" and not Path(data_source).expanduser().is_absolute():
        candidate = project.root / data_source
        if candidate.is_file():
            data_source = str(candidate)
    data, _raw_digest = _load_data(data_source)

    if args.verify:
        verify_target = Path(args.verify).expanduser()
        if not verify_target.is_absolute():
            candidate = project.root / args.verify
            if candidate.is_file():
                verify_target = candidate
        tokens = tokens_module.load(project.theme)
        geometry = verify_geometry(verify_target, data, kind=args.kind,
                                   data_size=args.data_size, target_width_mm=args.target_width_mm,
                                   tokens=tokens, min_font_pt=args.min_font_pt,
                                   total_label=_total_label_for(project),
                                   unit=args.unit, kinds=args.kinds, zero_baseline=args.zero_baseline)
        receipt = {
            "ok": geometry["ok"],
            "path": posix(verify_target),
            "type": args.kind,
            "data_sha256": geometry["data_sha256"],
            "geometry": geometry,
        }
        emit(receipt, args.json, human=(
            f"Chart verification {'matches' if geometry['ok'] else 'FAILED'}: {receipt['path']} ({args.kind}, "
            f"{geometry['checks']} checks, max geometry error {geometry['max_error_px']}px, "
            f"tolerance {geometry['tolerance_px']}px)"
            + ("" if geometry["ok"] else "\n" + "\n".join(
                f"  [{i.get('code')}] {i['message']}" for i in geometry["issues"][:10]))
        ))
        return 0 if geometry["ok"] else EXIT_CHECK_FAILED

    receipt = generate(project, args.kind, data, title=args.title, out=args.out,
                       width=float(args.width), height=float(args.height),
                       value_labels=args.value_labels, show_legend=not args.no_legend,
                       unit=args.unit, kinds=args.kinds, zero_baseline=args.zero_baseline,
                       data_size=args.data_size, target_width_mm=args.target_width_mm,
                       min_font_pt=args.min_font_pt)
    project.record("chart_svg.py", sys.argv[1:], {"path": receipt["path"], "type": args.kind,
                                                 "bytes": receipt["bytes"],
                                                 "geometry_ok": receipt["geometry"]["ok"]})
    sha = receipt["data_sha256"]
    emit(receipt, args.json, human=(
        f"Chart written: {receipt['path']} ({args.kind}, {receipt['series']} series, "
        f"{receipt['categories']} categories, {receipt['bytes']} bytes, sha256 {sha}, "
        f"geometry ok (max error {receipt['geometry']['max_error_px']}px))"
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
