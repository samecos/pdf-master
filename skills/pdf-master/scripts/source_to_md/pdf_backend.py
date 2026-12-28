# -*- coding: utf-8 -*-
"""PDF -> Markdown backend built on PyMuPDF (candidate Wave 4 replacement).

Reading order: text blocks are sorted top-to-bottom, then left-to-right with a
row tolerance derived from the median line height. Running header/footer lines
are stripped before computing `body_size` (conservative outer y-bands plus
cross-page repetition and pure page-number matching). Headings combine font size
relative to `body_size` with span character-weighted boldness, text length and
punctuation guards; pure numeric/percentage/multiplier strings are never
headings. Tables come from sanity-filtered ruled/partitioned rule detection
inside the non-chrome body clip. Embedded images larger than 100x100 px are
extracted once per `xref`, and Markdown placements are deduplicated by exact
`(page, xref, quantized bbox)` key (never once-per-page).
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path
from statistics import median
from typing import Any

from .common import (
    CONVERTED,
    FAILED,
    Conversion,
    join_lines,
    normalize_markdown,
    pipe_table,
    reading_order,
    render_elements,
)

#: Embedded images must be strictly larger than this on both sides.
MIN_IMAGE_SIDE = 100

_CAPTION_RE = re.compile(r"^\s*(?:图|表|Figure|Fig\.|Table)\s*\d+", re.I)
_PAGE_NUM_ONLY_RE = re.compile(
    r"^\s*(?:\d{1,4}|[ivxlcdmIVXLCDM]{1,7}|[-–—·]\s*\d{1,4}\s*[-–—·]|第\s*\d{1,4}\s*页|\d{1,4}\s*[/／]\s*\d{1,4})\s*$"
)
_PURE_NUMERIC_HEADING_RE = re.compile(
    r"^[\d\s,.\-+±%‰×xX*~～/()（）]+(?:[a-zA-Z]{1,4}|倍|万元|亿元|万|亿|元|天|小时|人|个|台|件)?$"
)
_SENTENCE_END_RE = re.compile(r"[。．.!！?？;；:：]$")
_TOC_DOT_LINE_RE = re.compile(r"^\s*(?P<title>.{2,90}?)\s*(?:\.{3,}|…{2,}|·{3,})\s*(?P<pg>\d{1,4}|[ivxlcdmIVXLCDM]{1,7})\s*$")
_TOC_PAGE_RE = re.compile(r"^\s*(?:\d{1,4}|[ivxlcdmIVXLCDM]{1,7})\s*$")

_BULLET_RE = re.compile(
    r"^\s*(?:(?P<sym>[•●○▪◦·■□◆◇►▸‣∙])\s*|(?P<dash>[-–—*+])\s+)(?P<text>\S.*)$"
)
_ORDERED_RES = (
    re.compile(r"^\s*(?P<num>[（(]?\d{1,3})\s*[、)）]\s*(?P<text>\S.*)$"),
    re.compile(r"^\s*(?P<num>\d{1,3})[.]\s+(?P<text>\S.*)$"),
    re.compile(r"^\s*(?P<num>[一二三四五六七八九十]{1,3})\s*[、.]\s*(?P<text>\S.*)$"),
)


def list_item(line: str) -> tuple[str, str] | None:
    """Return (prefix, text) when a line starts with a bullet or numbering."""
    match = _BULLET_RE.match(line)
    if match:
        return "-", match.group("text").strip()
    for pattern in _ORDERED_RES:
        match = pattern.match(line)
        if match:
            digits = re.sub(r"\D", "", match.group("num"))
            text = match.group("text").strip()
            if digits:
                return f"{digits}.", text
            return "-", f"{match.group('num')}、{text}"
    return None


def heading_level(size: float, body_size: float, text: str = "", bold: bool = False,
                  block_bold: bool = False) -> int:
    """Map a line to a heading level (1-5, 0 = not a heading).

    Pure numbers/percentages/multipliers are never headings. Levels 1-3 come from
    size ratios (with sentence-punctuation guards below ratio 1.6); body-scale
    bold headings (h4-h6) require the whole block to be bold and concise.
    """
    if size <= 0 or body_size <= 0:
        return 0
    t = (text or "").strip()
    if t and _PURE_NUMERIC_HEADING_RE.match(t):
        return 0
    ratio = size / body_size
    if ratio >= 1.6:
        return 1
    is_sentence = bool(t and _SENTENCE_END_RE.search(t))
    if ratio >= 1.3:
        if is_sentence and len(t) > 12:
            return 0
        return 2
    if ratio >= 1.15:
        if is_sentence:
            return 0
        if not bold and len(t) > 30:
            return 0
        return 3
    if t and len(t) <= 40 and not is_sentence and not t.endswith("，") and (bold and block_bold) and ratio >= 1.0:
        return 4 if ratio >= 1.03 else 5
    return 0


def _dominant_size(pairs: list[tuple[float, int]]) -> float:
    """Character-weighted median of (size, char count) pairs."""
    usable = sorted(((size, weight) for size, weight in pairs if size > 0 and weight > 0), key=lambda p: p[0])
    if not usable:
        return 0.0
    total = sum(weight for _, weight in usable)
    seen = 0
    for size, weight in usable:
        seen += weight
        if seen * 2 >= total:
            return size
    return usable[-1][0]


def _line_is_bold(line: dict[str, Any]) -> bool:
    return float(line.get("bold_ratio", 0.0)) >= 0.8


def _overlap(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1, y1 = min(first[2], second[2]), min(first[3], second[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _inside_ratio(bbox: tuple[float, ...], container: tuple[float, ...]) -> float:
    area = max(1e-6, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
    return _overlap(bbox, container) / area


def _norm_key(text: str) -> str:
    return re.sub(r"\s+", "", text)


def detect_chrome_lines(pages_lines: list[list[dict[str, Any]]], page_heights: list[float]) -> list[set[int]]:
    """Return per-page index sets (into pages_lines[p]) of running header/footer lines.

    Uses conservative outer bands (bottom of top-band line <= 6% page height, top
    of bottom-band line >= 93% page height) plus pure page-number matching,
    cross-page exact/digit-masked text repetition across >= 2 pages, and
    baseline+font-size propagation to the same outer band on other pages.
    """
    n = len(pages_lines)
    chrome_idx: list[set[int]] = [set() for _ in range(n)]
    top_pool: list[list[int]] = []
    bot_pool: list[list[int]] = []
    for p in range(n):
        h = page_heights[p]
        tp, bp = [], []
        for i, ln in enumerate(pages_lines[p]):
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            if y1 <= h * 0.06:
                tp.append(i)
            elif y0 >= h * 0.93:
                bp.append(i)
        top_pool.append(tp)
        bot_pool.append(bp)

    for pools in (top_pool, bot_pool):
        exact_pages: dict[str, set[int]] = {}
        masked_pages: dict[str, set[int]] = {}
        for p in range(n):
            seen_exact: set[str] = set()
            seen_masked: set[str] = set()
            for i in pools[p]:
                t = _norm_key(pages_lines[p][i]["text"])
                if not t:
                    continue
                if _PAGE_NUM_ONLY_RE.fullmatch(pages_lines[p][i]["text"]):
                    chrome_idx[p].add(i)
                    continue
                seen_exact.add(t)
                seen_masked.add(re.sub(r"\d+", "#", t))
            for t in seen_exact:
                exact_pages.setdefault(t, set()).add(p)
            for m in seen_masked:
                masked_pages.setdefault(m, set()).add(p)

        seeds: list[tuple[float, float]] = []
        for p in range(n):
            for i in pools[p]:
                ln = pages_lines[p][i]
                t = _norm_key(ln["text"])
                is_rep = (len(exact_pages.get(t, ())) >= 2 or
                          len(masked_pages.get(re.sub(r"\d+", "#", t), ())) >= 2)
                if is_rep or _PAGE_NUM_ONLY_RE.fullmatch(ln["text"]):
                    seeds.append((float(ln["origin_y"]), float(ln["size"])))

        seed_clusters: list[list[float]] = []
        for oy, sz in sorted(seeds, key=lambda s: (s[0], s[1])):
            if seed_clusters and abs(seed_clusters[-1][0] - oy) <= 2.0 and abs(seed_clusters[-1][1] - sz) <= 0.8:
                continue
            seed_clusters.append([oy, sz])

        for p in range(n):
            for i in pools[p]:
                if i in chrome_idx[p]:
                    continue
                ln = pages_lines[p][i]
                t = _norm_key(ln["text"])
                if (len(exact_pages.get(t, ())) >= 2 or
                        len(masked_pages.get(re.sub(r"\d+", "#", t), ())) >= 2):
                    chrome_idx[p].add(i)
                    continue
                for oy, sz in seed_clusters:
                    if abs(float(ln["origin_y"]) - oy) <= 2.0 and abs(float(ln["size"]) - sz) <= 0.6:
                        chrome_idx[p].add(i)
                        break
    return chrome_idx


def detect_toc_lines(blocks: list[dict[str, Any]], page_w: float, page_h: float) -> tuple[set[int], list[str]]:
    """Return (set of line dict id()s to omit, TOC entry strings) on a page with a TOC anchor.

    Only fires when a standalone `目录`/`Contents`/`Table of Contents` line sits in
    the top 35% of the page AND at least two entry+page-label rows appear below it.
    The TOC heading itself is never omitted.
    """
    flat = [ln for b in blocks for ln in b["lines"]]
    anchor_idx = None
    for idx, ln in enumerate(flat):
        key = _norm_key(ln["text"]).lower()
        if key in ("目录", "contents", "tableofcontents") and ln["bbox"][1] < page_h * 0.35:
            anchor_idx = idx
            break
    if anchor_idx is None:
        return set(), []
    anchor_bottom = flat[anchor_idx]["bbox"][3]
    below = [ln for ln in flat[anchor_idx + 1:] if ln["bbox"][1] >= anchor_bottom - 2.0]

    bands: list[list[dict[str, Any]]] = []
    for ln in below:
        for band in bands:
            if abs(band[0]["bbox"][1] - ln["bbox"][1]) <= 3.0:
                band.append(ln)
                break
        else:
            bands.append([ln])

    drop: set[int] = set()
    entries: list[str] = []
    for band in sorted(bands, key=lambda b: b[0]["bbox"][1]):
        items = sorted(band, key=lambda ln: ln["bbox"][0])
        if len(items) == 1 and _TOC_DOT_LINE_RE.match(items[0]["text"]):
            m = _TOC_DOT_LINE_RE.match(items[0]["text"])
            drop.add(id(items[0]))
            entries.append(f"{m.group('title').strip()} {m.group('pg')}")
            continue
        left_parts = [ln for ln in items if ln["bbox"][0] < page_w * 0.65 and not _TOC_PAGE_RE.fullmatch(ln["text"])]
        right_parts = [ln for ln in items if ln["bbox"][0] > page_w * 0.55 and _TOC_PAGE_RE.fullmatch(ln["text"])]
        if left_parts and right_parts:
            title_txt = " ".join(ln["text"].strip() for ln in left_parts)
            pg_txt = right_parts[-1]["text"].strip()
            if right_parts[-1]["bbox"][0] > left_parts[-1]["bbox"][0] + 10.0:
                for ln in left_parts + right_parts[-1:]:
                    drop.add(id(ln))
                entries.append(f"{title_txt} {pg_txt}")
    if len(entries) >= 2:
        return drop, entries
    return set(), []


# -- Table extraction ------------------------------------------------------


def _bbox_overlap_frac(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1.0, area)


def _clean_table_rows(rows: list[list[Any]]) -> list[list[str]]:
    out = [[("" if c is None else str(c)) for c in r] for r in rows]
    while out and not any(c.strip() for c in out[0]):
        out.pop(0)
    while out and not any(c.strip() for c in out[-1]):
        out.pop()
    if out:
        width = max(len(r) for r in out)
        out = [(r + [""] * width)[:width] for r in out]
        while width > 0 and all(len(r) >= width and not r[width - 1].strip() for r in out):
            for r in out:
                r.pop()
            width -= 1
    return out


def _table_sane(rows: list[list[str]]) -> bool:
    """Reject prose/KPI blocks wrapped into sparse merged-cell grids."""
    if len(rows) < 2:
        return False
    cols = max((len(r) for r in rows), default=0)
    if cols < 2:
        return False
    ne = [sum(1 for c in r if c.strip()) for r in rows]
    if ne[0] < 2:
        return False
    return sum(1 for n in ne if n >= 2) / len(ne) >= 0.5


def _drawn_h_segments(page: Any, body_top: float, body_bottom: float) -> list[tuple[float, float, float]]:
    segs: list[tuple[float, float, float]] = []
    for d in page.get_drawings():
        r = d["rect"]
        if r.width < 12.0 or r.height > 4.0:
            continue
        y = (r.y0 + r.y1) / 2.0
        if y < body_top or y > body_bottom:
            continue
        x0, x1 = round(min(r.x0, r.x1), 1), round(max(r.x0, r.x1), 1)
        segs.append((x0, round(y, 1), x1))
    segs.sort(key=lambda s: (s[1], s[0], s[2]))
    merged: list[list[float]] = []
    for x0, y, x1 in segs:
        if merged and abs(merged[-1][1] - y) <= 1.5 and abs(merged[-1][0] - x0) <= 2.0 and abs(merged[-1][2] - x1) <= 2.0:
            continue
        merged.append([x0, y, x1])
    return [(m[0], m[1], m[2]) for m in merged]


def _partition_chains_at_y(segs: list[tuple[float, float, float]], y: float,
                           y_tol: float = 2.0, join_tol: float = 3.0) -> list[tuple[float, float, list[float]]]:
    band = sorted([(x0, x1) for x0, yy, x1 in segs if abs(yy - y) <= y_tol], key=lambda t: t[0])
    chains: list[list[tuple[float, float]]] = []
    for x0, x1 in band:
        if chains and abs(x0 - chains[-1][-1][1]) <= join_tol:
            chains[-1].append((x0, x1))
        else:
            chains.append([(x0, x1)])
    out: list[tuple[float, float, list[float]]] = []
    for ch in chains:
        if len(ch) >= 2:
            xs = [ch[0][0]] + [s[1] for s in ch]
            if all(xs[i + 1] - xs[i] > 8.0 for i in range(len(xs) - 1)):
                out.append((ch[0][0], ch[-1][1], xs))
    return out


def _v_edge(x: float, y0: float, y1: float) -> dict[str, Any]:
    return {"object_type": "raw_edge", "orientation": "v", "x0": x, "x1": x,
            "top": y0, "bottom": y1, "width": 0.0, "height": y1 - y0}


def _h_edge(y: float, x0: float, x1: float) -> dict[str, Any]:
    return {"object_type": "raw_edge", "orientation": "h", "x0": x0, "x1": x1,
            "top": y, "bottom": y, "width": x1 - x0, "height": 0.0}


def _page_tables(page: Any, blocks: list[dict[str, Any]], body_top: float,
                 body_bottom: float) -> tuple[list[dict[str, Any]], list[str]]:
    """Find tables inside the non-chrome body band without swallowing prose/KPI cards."""
    tables: list[dict[str, Any]] = []
    warnings: list[str] = []
    pw = float(page.rect.width)
    clip = (0.0, body_top, pw, body_bottom)
    accepted: list[tuple[tuple[float, ...], tuple[float, ...], list[list[str]]]] = []

    try:
        with contextlib.redirect_stdout(io.StringIO()):
            finder_a = page.find_tables(clip=clip)
        if finder_a is not None:
            for t in list(finder_a.tables):
                rows = _clean_table_rows(t.extract())
                if not _table_sane(rows):
                    continue
                ne = [sum(1 for c in r if c.strip()) for r in rows]
                density = sum(ne) / max(1, len(rows) * max(len(r) for r in rows))
                sc = (density, float(sum(1 for n in ne if n >= 2)))
                accepted.append((sc, tuple(float(v) for v in t.bbox), rows))

            segs = _drawn_h_segments(page, body_top, body_bottom)
            ys = sorted({y for _, y, _ in segs})
            chains_by_y: list[tuple[float, tuple[float, float, list[float]]]] = []
            for y in ys:
                ch = _partition_chains_at_y(segs, y)
                if len(ch) == 1:
                    chains_by_y.append((y, ch[0]))

            # Pass B: row rules partitioned into per-cell segments with uniform tight pitch
            runs: list[list[tuple[float, tuple[float, float, list[float]]]]] = []
            for y, ch in chains_by_y:
                if runs:
                    prev_y, prev_ch = runs[-1][-1]
                    xs_prev, xs_cur = prev_ch[2], ch[2]
                    if (len(xs_prev) == len(xs_cur)
                            and all(abs(a - b) <= 3.0 for a, b in zip(xs_prev, xs_cur))
                            and y - prev_y <= 60.0):
                        runs[-1].append((y, ch))
                        continue
                runs.append([(y, ch)])

            for run in runs:
                if len(run) < 2:
                    continue
                y_top, y_bot = run[0][0], run[-1][0]
                gaps = [run[i + 1][0] - run[i][0] for i in range(len(run) - 1)]
                if gaps and median(gaps) > 45.0:
                    continue
                xs = run[0][1][2]
                vlines = [_v_edge(x, y_top, y_bot) for x in xs]
                hlines = [_h_edge(r[0], xs[0], xs[-1]) for r in run]
                with contextlib.redirect_stdout(io.StringIO()):
                    fb = page.find_tables(
                        clip=(max(0.0, xs[0] - 1.0), max(body_top, y_top - 1.0),
                              min(pw, xs[-1] + 1.0), min(body_bottom, y_bot + 1.0)),
                        vertical_strategy="explicit", horizontal_strategy="explicit",
                        vertical_lines=vlines, horizontal_lines=hlines,
                    )
                if fb is None:
                    continue
                for t in list(fb.tables):
                    rows = _clean_table_rows(t.extract())
                    if not _table_sane(rows):
                        continue
                    ne = [sum(1 for c in r if c.strip()) for r in rows]
                    density = sum(ne) / max(1, len(rows) * max(len(r) for r in rows))
                    accepted.append(((density + 0.05, float(sum(1 for n in ne if n >= 2))),
                                     tuple(float(v) for v in t.bbox), rows))

            # Pass C: three-line tables (top rule, header rule, bottom rule; unruled body rows)
            wide_runs: list[list[tuple[float, tuple[float, float, list[float]]]]] = []
            for y, ch in chains_by_y:
                if wide_runs:
                    prev_y, prev_ch = wide_runs[-1][-1]
                    xs_prev, xs_cur = prev_ch[2], ch[2]
                    if (len(xs_prev) == len(xs_cur)
                            and all(abs(a - b) <= 3.0 for a, b in zip(xs_prev, xs_cur))
                            and y - prev_y <= 220.0):
                        wide_runs[-1].append((y, ch))
                        continue
                wide_runs.append([(y, ch)])

            lines_flat = [(ln["bbox"], ln["text"]) for b in blocks for ln in b["lines"] if ln["text"].strip()]
            for run in wide_runs:
                if len(run) < 3:
                    continue
                for idx in range(len(run) - 2):
                    y_top, y_hbot = run[idx][0], run[idx + 1][0]
                    if not (10.0 <= y_hbot - y_top <= 45.0):
                        continue
                    y_bot = run[-1][0]
                    if y_bot - y_hbot < 12.0 or y_bot - y_hbot > 300.0:
                        continue
                    xs = run[idx][1][2]
                    body_lines = [(bb, t) for bb, t in lines_flat
                                  if bb[1] >= y_hbot + 1.0 and bb[3] <= y_bot - 0.5
                                  and bb[0] >= xs[0] - 2.0 and bb[2] <= xs[-1] + 2.0]
                    if not body_lines:
                        continue
                    body_lines.sort(key=lambda item: (item[0][1], item[0][0]))
                    rows_lines: list[list[tuple]] = []
                    for bb, t in body_lines:
                        if rows_lines and abs(bb[1] - rows_lines[-1][0][0][1]) <= max(3.0, (bb[3] - bb[1]) * 0.45):
                            rows_lines[-1].append((bb, t))
                        else:
                            rows_lines.append([(bb, t)])
                    last_y1 = max(bb[3] for bb, _ in rows_lines[-1])
                    if y_bot - last_y1 > 22.0 or y_bot - last_y1 < -1.0:
                        continue
                    first_y0 = min(bb[1] for bb, _ in rows_lines[0])
                    if first_y0 - y_hbot > 35.0:
                        continue
                    y_bounds = [y_hbot]
                    for r in range(len(rows_lines) - 1):
                        b_r1 = max(bb[3] for bb, _ in rows_lines[r])
                        b_r2 = min(bb[1] for bb, _ in rows_lines[r + 1])
                        y_bounds.append((b_r1 + b_r2) / 2.0)
                    y_bounds.append(y_bot)
                    y_all = [y_top] + y_bounds
                    vlines = [_v_edge(x, y_top, y_bot) for x in xs]
                    hlines = [_h_edge(y, xs[0], xs[-1]) for y in y_all]
                    with contextlib.redirect_stdout(io.StringIO()):
                        fc = page.find_tables(
                            clip=(max(0.0, xs[0] - 1.0), max(body_top, y_top - 1.0),
                                  min(pw, xs[-1] + 1.0), min(body_bottom, y_bot + 1.0)),
                            vertical_strategy="explicit", horizontal_strategy="explicit",
                            vertical_lines=vlines, horizontal_lines=hlines,
                        )
                    if fc is None:
                        continue
                    for t in list(fc.tables):
                        rows = _clean_table_rows(t.extract())
                        if not _table_sane(rows):
                            continue
                        ne = [sum(1 for c in r if c.strip()) for r in rows]
                        density = sum(ne) / max(1, len(rows) * max(len(r) for r in rows))
                        bbox = (float(t.bbox[0]), float(y_top), float(t.bbox[2]), float(y_bot))
                        if any(_bbox_overlap_frac(bbox, kb[1]) > 0.5 for kb in accepted):
                            continue
                        accepted.append(((density, float(len(rows))), bbox, rows))
    except Exception as exc:  # noqa: BLE001 - table detection is best effort
        return tables, [f"table detection failed: {type(exc).__name__}: {exc}"]

    accepted.sort(key=lambda item: item[0], reverse=True)
    kept: list[tuple[tuple[float, ...], tuple[float, ...], list[list[str]]]] = []
    for item in accepted:
        if any(_bbox_overlap_frac(item[1], k[1]) > 0.5 for k in kept):
            continue
        kept.append(item)
    kept.sort(key=lambda k: (k[1][1], k[1][0]))
    for _sc, bbox, rows in kept:
        md = pipe_table(rows)
        if md:
            tables.append({"bbox": tuple(float(v) for v in bbox), "md": md})
    return tables, warnings


def _classify_block(block: dict[str, Any], body_size: float) -> list[dict[str, Any]]:
    """Split one text block into heading / paragraph / list-item elements."""
    elements: list[dict[str, Any]] = []
    block_bbox = block["bbox"]
    paragraph: list[str] = []
    heading: dict[str, Any] | None = None

    nonempty_lines = [l for l in block["lines"] if l["text"].strip()]
    block_bold = bool(nonempty_lines) and all(_line_is_bold(l) for l in nonempty_lines)
    block_chars = sum(len(l["text"].strip()) for l in nonempty_lines)

    def flush_paragraph() -> None:
        if paragraph:
            text = join_lines(paragraph)
            paragraph.clear()
            if text:
                elements.append({"kind": "para", "text": text, "bbox": block_bbox})

    def flush_heading() -> None:
        nonlocal heading
        if heading is not None:
            elements.append(heading)
            heading = None

    for line in block["lines"]:
        text = line["text"].strip()
        if not text:
            continue
        level = heading_level(line["size"], body_size, text=text, bold=_line_is_bold(line),
                              block_bold=block_bold and block_chars <= 80)
        if level:
            flush_paragraph()
            if heading is not None and heading["level"] == level:
                heading["text"] = join_lines([heading["text"], text])
            else:
                flush_heading()
                heading = {"kind": "heading", "level": level, "text": text, "bbox": line["bbox"]}
            continue
        flush_heading()
        item = list_item(text)
        if item:
            flush_paragraph()
            prefix, item_text = item
            elements.append({"kind": "item", "prefix": prefix, "text": item_text, "bbox": line["bbox"]})
            continue
        paragraph.append(text)
    flush_paragraph()
    flush_heading()
    return elements


def _row_tolerance(blocks: list[dict[str, Any]]) -> float:
    heights = [
        line["bbox"][3] - line["bbox"][1]
        for block in blocks
        for line in block["lines"]
        if line["bbox"][3] > line["bbox"][1]
    ]
    base = float(median(heights)) if heights else 12.0
    return max(4.0, min(24.0, base * 0.6))


def _block_text(block: dict[str, Any]) -> str:
    return re.sub(r"\s+", " ", " ".join(str(line.get("text", "")).strip() for line in block.get("lines", []))).strip()


def _image_surroundings(text_blocks: list[dict[str, Any]], bbox: tuple[float, ...]) -> tuple[str, str]:
    """Return (caption, surrounding claim) for an image from nearby text blocks on the same page."""
    if len(bbox) != 4 or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        return "", ""
    image_width = max(1.0, bbox[2] - bbox[0])
    candidates: list[dict[str, Any]] = []
    for block in text_blocks:
        text = _block_text(block)
        if not text:
            continue
        bx0, by0, bx1, by1 = block["bbox"]
        overlap = max(0.0, min(bbox[2], bx1) - max(bbox[0], bx0))
        block_width = max(1.0, bx1 - bx0)
        if overlap / max(1.0, min(image_width, block_width)) < 0.5:
            continue
        if by0 >= bbox[3] - 2.0:
            gap, side = max(0.0, by0 - bbox[3]), "below"
        elif by1 <= bbox[1] + 2.0:
            gap, side = max(0.0, bbox[1] - by1), "above"
        else:
            continue
        if gap <= 80.0:
            candidates.append({"text": text, "gap": gap, "side": side,
                               "caption": bool(_CAPTION_RE.match(text))})
    caption = ""
    caption_pool = [item for item in candidates if item["gap"] <= 40.0]
    tagged = sorted((item for item in caption_pool if item["caption"]), key=lambda item: item["gap"])
    if tagged:
        caption = tagged[0]["text"]
    else:
        below = sorted((item for item in caption_pool
                        if item["side"] == "below" and item["gap"] <= 24.0 and len(item["text"]) <= 160),
                       key=lambda item: item["gap"])
        above = sorted((item for item in caption_pool
                        if item["side"] == "above" and item["gap"] <= 18.0 and len(item["text"]) <= 160),
                       key=lambda item: item["gap"])
        if below:
            caption = below[0]["text"]
        elif above:
            caption = above[0]["text"]
    context_pool = sorted((item for item in candidates if item["text"] != caption), key=lambda item: item["gap"])
    context = context_pool[0]["text"] if context_pool else caption
    return caption[:300], context[:400]


def convert_pdf(path: Path, assets_dir: Path, assets_ref: str) -> Conversion:
    """Convert one PDF file. Image files are written into `assets_dir`."""
    try:
        import pymupdf as fitz  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover - older PyMuPDF
        import fitz  # type: ignore[no-redef]

    try:
        document = fitz.open(str(path))
    except Exception as exc:  # noqa: BLE001 - corrupt or non-PDF input
        return Conversion(status=FAILED, reason="pdf_unreadable", warnings=[f"PyMuPDF could not open the file: {exc}"])
    try:
        if not document.is_pdf:
            return Conversion(status=FAILED, reason="pdf_unreadable", warnings=["file is not a PDF document"])
        if document.needs_pass:
            return Conversion(
                status=FAILED,
                reason="pdf_encrypted",
                warnings=["PDF is password-protected; decrypt it before importing"],
            )
        page_count = int(document.page_count)
        pages_blocks: list[list[dict[str, Any]]] = []
        pages_images: list[list[dict[str, Any]]] = []
        page_heights: list[float] = []
        page_widths: list[float] = []
        pages_flat: list[list[dict[str, Any]]] = []

        for page in document:
            blocks = page.get_text("dict").get("blocks", [])
            text_blocks: list[dict[str, Any]] = []
            flat_lines: list[dict[str, Any]] = []
            for block in blocks:
                if block.get("type") != 0:
                    continue
                lines: list[dict[str, Any]] = []
                for line in block.get("lines", []):
                    d = line.get("dir", (1.0, 0.0))
                    if len(d) >= 2 and abs(float(d[1])) > 0.05:
                        continue  # rotated text (e.g. diagonal watermark), not body prose
                    spans = line.get("spans", [])
                    usable_spans = [s for s in spans if str(s.get("text", "")).strip()]
                    pairs = [(float(s.get("size", 0.0)), len(str(s.get("text", "")).strip())) for s in usable_spans]
                    if not pairs:
                        continue
                    text = "".join(str(s.get("text", "")) for s in spans).strip()
                    if not text:
                        continue
                    oy_vals = [float(s.get("origin", (0, line["bbox"][3]))[1]) for s in usable_spans]
                    bold_chars = sum(
                        w for (sz, w), s in zip(pairs, usable_spans)
                        if (int(s.get("flags", 0)) & 16)
                        or any(tok in str(s.get("font", "")).lower() for tok in ("bold", "black", "semibold", "heavy"))
                    )
                    tot_chars = sum(w for _, w in pairs)
                    bbox = tuple(float(v) for v in line.get("bbox", (0.0, 0.0, 0.0, 0.0)))
                    rec = {
                        "text": text,
                        "size": _dominant_size(pairs),
                        "pairs": pairs,
                        "bbox": bbox,
                        "origin_y": float(median(oy_vals)) if oy_vals else bbox[3],
                        "bold_ratio": (bold_chars / tot_chars) if tot_chars else 0.0,
                    }
                    lines.append(rec)
                    flat_lines.append(rec)
                if lines:
                    text_blocks.append(
                        {"bbox": tuple(float(v) for v in block.get("bbox", (0.0, 0.0, 0.0, 0.0))), "lines": lines}
                    )
            try:
                images = list(page.get_image_info(xrefs=True) or [])
            except Exception:  # noqa: BLE001
                images = []
            pages_blocks.append(text_blocks)
            pages_images.append(images)
            page_heights.append(float(page.rect.height))
            page_widths.append(float(page.rect.width))
            pages_flat.append(flat_lines)

        # 1) Strip running header/footer lines BEFORE computing body_size.
        chrome_sets = detect_chrome_lines(pages_flat, page_heights)
        size_pairs: list[tuple[float, int]] = []
        for p in range(page_count):
            flat = pages_flat[p]
            chrome_objs = {id(flat[i]) for i in chrome_sets[p]}
            kept_blocks: list[dict[str, Any]] = []
            for b in pages_blocks[p]:
                kept_lines = [ln for ln in b["lines"] if id(ln) not in chrome_objs]
                for ln in kept_lines:
                    size_pairs.extend(ln["pairs"])
                if kept_lines:
                    b["bbox"] = (
                        min(ln["bbox"][0] for ln in kept_lines),
                        min(ln["bbox"][1] for ln in kept_lines),
                        max(ln["bbox"][2] for ln in kept_lines),
                        max(ln["bbox"][3] for ln in kept_lines),
                    )
                    b["lines"] = kept_lines
                    kept_blocks.append(b)
            pages_blocks[p] = kept_blocks
        body_size = _dominant_size(size_pairs)

        # 2) Strip TOC entry rows (kept in manifest toc_entries), detect tables, render pages.
        extracted_by_xref: dict[int, dict[str, Any]] = {}
        seen_placement_keys: set[tuple] = set()
        assets: list[dict[str, Any]] = []
        warnings: list[str] = []
        pages_without_text: list[int] = []
        page_sections: list[str] = []
        toc_manifest: list[dict[str, Any]] = []

        for page_number in range(1, page_count + 1):
            p = page_number - 1
            pw, ph = page_widths[p], page_heights[p]
            blocks = pages_blocks[p]
            toc_drop, toc_entries = detect_toc_lines(blocks, pw, ph)
            if toc_entries:
                for entry_text in toc_entries:
                    toc_manifest.append({"page": page_number, "text": entry_text})
            if toc_drop:
                filtered: list[dict[str, Any]] = []
                for b in blocks:
                    kept_lines = [ln for ln in b["lines"] if id(ln) not in toc_drop]
                    if kept_lines:
                        b["bbox"] = (
                            min(ln["bbox"][0] for ln in kept_lines),
                            min(ln["bbox"][1] for ln in kept_lines),
                            max(ln["bbox"][2] for ln in kept_lines),
                            max(ln["bbox"][3] for ln in kept_lines),
                        )
                        b["lines"] = kept_lines
                        filtered.append(b)
                blocks = filtered
                pages_blocks[p] = blocks

            body_top, body_bottom = ph * 0.055, ph * 0.935
            page_tables, table_warnings = _page_tables(document[p], blocks, body_top, body_bottom)
            warnings.extend(table_warnings)

            elements: list[dict[str, Any]] = []
            text_parts: list[str] = []
            emitted_body_parts: list[str] = []
            for text_block in blocks:
                bbox = text_block["bbox"]
                if any(_inside_ratio(bbox, t["bbox"]) >= 0.5 for t in page_tables):
                    continue
                els = _classify_block(text_block, body_size)
                elements.extend(els)
                for el in els:
                    if el.get("text"):
                        emitted_body_parts.append(_norm_key(el["text"]))
                text_parts.extend(line["text"] for line in text_block["lines"])
            for table in page_tables:
                elements.append({"kind": "raw", "text": table["md"], "bbox": table["bbox"]})

            for image in pages_images[p]:
                width = int(image.get("width") or 0)
                height = int(image.get("height") or 0)
                if width <= MIN_IMAGE_SIDE or height <= MIN_IMAGE_SIDE:
                    continue
                xref = int(image.get("xref") or 0)
                bbox = tuple(float(v) for v in (image.get("bbox") or (0.0, 0.0, 0.0, 0.0)))
                qbbox = tuple(int(round(v)) for v in bbox)
                pkey = (page_number, xref, qbbox)
                if pkey in seen_placement_keys:
                    continue  # exact duplicate placement of the same image instance
                seen_placement_keys.add(pkey)
                if xref <= 0:
                    warnings.append(f"page {page_number}: inline image skipped (no extractable object)")
                    continue

                caption, context = _image_surroundings(blocks, bbox)
                if xref not in extracted_by_xref:
                    try:
                        payload = document.extract_image(xref)
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"page {page_number}: image {xref} could not be extracted: {exc}")
                        continue
                    blob = payload.get("image") if payload else None
                    if not blob:
                        warnings.append(f"page {page_number}: image {xref} has no data")
                        continue
                    ext = re.sub(r"[^a-z0-9]", "", str((payload or {}).get("ext") or "png").lower()) or "png"
                    assets_dir.mkdir(parents=True, exist_ok=True)
                    name = f"image_{len(extracted_by_xref) + 1}.{ext}"
                    (assets_dir / name).write_bytes(blob)
                    entry = {
                        "file": name,
                        "index": len(extracted_by_xref) + 1,
                        "page": page_number,
                        "source_page": page_number,
                        "width": width,
                        "height": height,
                        "xref": xref,
                        "caption": caption,
                        "context": context,
                        "bbox": [round(float(v), 1) for v in bbox],
                    }
                    extracted_by_xref[xref] = entry
                    assets.append(entry)
                entry = extracted_by_xref[xref]

                alt = (caption or re.sub(r"^[•\-*]\s+", "", context) or "image")
                alt = " ".join(alt.replace("[", "").replace("]", "").split()) or "image"
                elements.append({"kind": "raw", "bbox": bbox, "text": f"![{alt}]({assets_ref}/{entry['file']})"})

                # Guarantee caption text is in Markdown body exactly once (not duplicated if its block already emitted).
                page_body_norm = "".join(emitted_body_parts)
                if caption and _norm_key(caption) not in page_body_norm:
                    elements.append({
                        "kind": "para", "text": caption,
                        "bbox": (bbox[0], bbox[3] + 0.5, bbox[2], bbox[3] + 14.0),
                    })
                    emitted_body_parts.append(_norm_key(caption))

            has_text = bool("".join(text_parts).strip()) or any(t["md"].strip() for t in page_tables)
            if not has_text:
                pages_without_text.append(page_number)
                warnings.append(f"page {page_number}: no extractable text (scanned or vector-only page)")
            ordered = reading_order(elements, _row_tolerance(blocks))
            body = render_elements(ordered)
            page_sections.append(f"<!-- page {page_number} -->\n\n{body}".rstrip())

        markdown = normalize_markdown("\n\n".join(section for section in page_sections if section.strip()))
        manifest_assets = [
            {"file": a["file"], "page": a["page"], "source_page": a.get("source_page", a["page"]),
             "width": a["width"], "height": a["height"], "xref": a["xref"],
             "caption": a.get("caption", ""), "context": a.get("context", ""), "bbox": a.get("bbox")}
            for a in assets
        ]
        manifest_extra: dict[str, Any] = {"pages_without_text": pages_without_text}
        if toc_manifest:
            manifest_extra["toc_entries"] = toc_manifest
        return Conversion(
            status=CONVERTED,
            markdown=markdown,
            pages=page_count,
            images=len(assets),
            warnings=warnings,
            assets=manifest_assets,
            manifest=True,
            manifest_extra=manifest_extra,
        )
    finally:
        document.close()
