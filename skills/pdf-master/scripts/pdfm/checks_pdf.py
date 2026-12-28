# -*- coding: utf-8 -*-
"""Checks against the rendered PDF.

Everything here is measured on the delivered artifact: page geometry, blank
pages, font embedding, real text on the mapped pages, the bookmark outline,
links, page labels, safe margins and suspected widows and orphans.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import fitz
import lxml.html

from . import pagemap, postprocess, tokens as tokens_module
from .vocabulary import issue

MM_TO_PT = 72 / 25.4
MAX_REPORTED = 8
ACCURATE_FLAGS = int(fitz.TEXTFLAGS_DICT) | int(fitz.TEXT_ACCURATE_BBOXES)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _is_chrome_span(span: dict[str, Any], geometry: dict[str, float], rsize: float) -> bool:
    """Return True for a running header/footer span at the chrome baseline and size."""
    oy = float((span.get("origin") or (0, span["bbox"][1]))[1])
    sz = float(span.get("size", 0.0))
    return ((abs(oy - geometry["header_y"]) <= 1.0 or abs(oy - geometry["footer_y"]) <= 1.0)
            and abs(sz - rsize) <= 0.5)


def _is_horizontal_line(line: dict[str, Any]) -> bool:
    d = line.get("dir") or (1.0, 0.0)
    return abs(float(d[1])) < 0.05 and float(d[0]) > 0.95


def _watermark_texts(render: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    pp = ((render or {}).get("postprocess") or {})
    return str(pp.get("watermark") or ""), dict(pp.get("watermark_detail") or {})


def _flow_blocks(page: Any, top: float, bottom: float, *,
                 tokens: dict[str, Any] | None = None,
                 watermark: str = "",
                 watermark_detail: dict[str, Any] | None = None,
                 exclude_texts: set[str] | None = None) -> list[dict[str, Any]]:
    """Return body paragraph-flow blocks in visual (y0, x0) order, excluding chrome and watermark."""
    tok = tokens or tokens_module.default_tokens()
    geom = postprocess.chrome_geometry(tok, page.rect.height)
    rsize = float(tok["running"]["size"])
    body_size = float(tok["typography"]["body"]["size"])
    excl = exclude_texts or set()
    wmd = watermark_detail or {}
    rows: list[dict[str, Any]] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0 or not block.get("lines"):
            continue
        if watermark and _is_watermark_block(block, page.rect, watermark, wmd):
            continue
        kept_lines: list[list[dict[str, Any]]] = []
        for line in block["lines"]:
            if abs(float((line.get("dir") or (1.0, 0.0))[1])) >= 0.05:
                continue
            spans = [s for s in (line.get("spans") or []) if str(s.get("text") or "").strip()]
            if not spans or all(_is_chrome_span(s, geom, rsize) for s in spans):
                continue
            kept_lines.append(spans)
        if not kept_lines:
            continue
        flat_spans = [s for sp in kept_lines for s in sp]
        x0 = min(float(s["bbox"][0]) for s in flat_spans)
        y0 = min(float(s["bbox"][1]) for s in flat_spans)
        x1 = max(float(s["bbox"][2]) for s in flat_spans)
        y1 = max(float(s["bbox"][3]) for s in flat_spans)
        if y1 <= top or y0 >= bottom:
            continue
        if _normalize("".join(str(s.get("text") or "") for s in flat_spans)) in excl:
            continue
        sizes = sorted(float(s.get("size", 0.0)) for s in flat_spans)
        med_size = sizes[len(sizes) // 2]
        if med_size >= body_size * 1.15:
            continue
        rows.append({"lines": len(kept_lines), "x0": x0, "x1": x1, "y0": y0, "y1": y1, "size": med_size})
    rows.sort(key=lambda r: (r["y0"], r["x0"]))
    return rows


class _PageIndex:
    """Per-page body line, visual-row and PDF-block text index shared by PDF checks."""

    def __init__(self, doc: Any, tokens: dict[str, Any], render: dict[str, Any] | None = None):
        self.tokens = tokens
        self.rsize = float(tokens["running"]["size"])
        self.body_size = float(tokens["typography"]["body"]["size"])
        self.watermark, self.wm_detail = _watermark_texts(render)
        self.pages: dict[int, dict[str, Any]] = {}
        for number, page in enumerate(doc, start=1):
            geom = postprocess.chrome_geometry(tokens, page.rect.height)
            lines = self._lines(page, geom)
            body = [l for l in lines if not l["chrome"] and l["horizontal"] and l["norm"]]
            row_strs, block_list = self._units(body)
            sizes_sorted = sorted(l["size"] for l in body)
            typical = sizes_sorted[len(sizes_sorted) // 2] if sizes_sorted else self.body_size
            self.pages[number] = {
                "geom": geom, "lines": lines, "body": body, "typical_size": typical,
                "block_lines": block_list, "rows": self._visual_rows(body),
                "haystack": "\n".join(row_strs + [_normalize("".join(l["text"] for l in b)) for b in block_list]),
                "page_text": _normalize(page.get_text()),
            }

    def _lines(self, page: Any, geom: dict[str, float]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for bi, block in enumerate(page.get_text("dict", flags=ACCURATE_FLAGS).get("blocks", [])):
            if block.get("type") != 0:
                continue
            if self.watermark and _is_watermark_block(block, page.rect, self.watermark, self.wm_detail):
                continue
            for li, line in enumerate(block.get("lines") or []):
                spans = [s for s in (line.get("spans") or []) if str(s.get("text") or "").strip()]
                if not spans:
                    continue
                d = line.get("dir") or (1.0, 0.0)
                horizontal = abs(float(d[1])) < 0.05 and float(d[0]) > 0.95
                chrome = all(_is_chrome_span(s, geom, self.rsize) for s in spans)
                text = "".join(str(s.get("text") or "") for s in spans)
                out.append({
                    "block_id": bi, "line_id": li, "text": text, "norm": _normalize(text),
                    "x0": min(float(s["bbox"][0]) for s in spans),
                    "y0": min(float(s["bbox"][1]) for s in spans),
                    "x1": max(float(s["bbox"][2]) for s in spans),
                    "y1": max(float(s["bbox"][3]) for s in spans),
                    "size": max(float(s.get("size", 0.0)) for s in spans),
                    "chrome": chrome, "horizontal": horizontal,
                })
        return out

    @staticmethod
    def _units(body: list[dict[str, Any]]) -> tuple[list[str], list[list[dict[str, Any]]]]:
        rows: list[list[dict[str, Any]]] = []
        for l in sorted(body, key=lambda x: (x["y0"], x["x0"])):
            for row in rows:
                if abs(l["y0"] - row[0]["y0"]) <= 2.5:
                    row.append(l)
                    break
            else:
                rows.append([l])
        row_strs: list[str] = []
        for row in rows:
            row.sort(key=lambda r: r["x0"])
            s = "".join(r["norm"] for r in row)
            if s:
                row_strs.append(s)
        blocks: dict[int, list[dict[str, Any]]] = {}
        for l in body:
            blocks.setdefault(l["block_id"], []).append(l)
        block_list = sorted((sorted(v, key=lambda l: (l["y0"], l["x0"])) for v in blocks.values()),
                            key=lambda b: (b[0]["y0"], b[0]["x0"]))
        return row_strs, block_list

    @staticmethod
    def _visual_rows(body: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Group body lines into visual rows so headings split across PDF blocks still join in order."""
        groups: list[list[dict[str, Any]]] = []
        for l in sorted(body, key=lambda x: (x["y0"], x["x0"])):
            for row in groups:
                if abs(l["y0"] - row[0]["y0"]) <= 2.5:
                    row.append(l)
                    break
            else:
                groups.append([l])
        out: list[dict[str, Any]] = []
        for row in groups:
            row.sort(key=lambda r: r["x0"])
            norm = "".join(r["norm"] for r in row)
            if norm:
                out.append({
                    "norm": norm, "size": max(r["size"] for r in row),
                    "y0": min(r["y0"] for r in row), "x0": min(r["x0"] for r in row),
                })
        return out


def _text_of(element: Any) -> str:
    """Return an element's text with collapsed whitespace."""
    return " ".join("".join(element.itertext()).split())


def _locate_match(page_text: list[str], text: str, tail: bool = False, start: int = 1,
                  end: int | None = None,
                  page_units: list[str] | None = None) -> tuple[int | None, bool]:
    """Return (1-based absolute page, reliable) searching bounded pages and unit haystacks."""
    needle = _normalize(text)
    if not needle:
        return None, False
    total = len(page_text)
    lo = max(1, int(start or 1))
    hi = min(total, int(end) if end is not None else total)
    if lo > hi:
        return None, False
    if page_units is not None:
        for number in range(lo, hi + 1):
            if needle in page_units[number - 1]:
                return number, True
        for size in (40, 24, 12):
            if len(needle) <= size:
                continue
            part = needle[-size:] if tail else needle[:size]
            for number in range(lo, hi + 1):
                if part in page_units[number - 1]:
                    return number, True
    sizes = list(dict.fromkeys([len(needle)] + [s for s in (40, 24, 12, 6) if len(needle) >= s]))
    for size in sizes:
        part = needle[-size:] if tail else needle[:size]
        for number in range(lo, hi + 1):
            if part in page_text[number - 1]:
                return number, False
    return None, False


def _locate(page_text: list[str], text: str, tail: bool = False) -> int | None:
    """Return the 1-based page that carries ``text`` ignoring whitespace, or ``None``."""
    return _locate_match(page_text, text, tail=tail)[0]


def _title_lines(doc: Any, text: str) -> tuple[int, list[str]] | None:
    """Return the page and the visual lines that carry a title, or ``None``."""
    for number, page in enumerate(doc, start=1):
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            lines = ["".join(span.get("text", "") for span in line.get("spans", []))
                     for line in block.get("lines", [])]
            for start in range(len(lines)):
                joined = ""
                for end in range(start, len(lines)):
                    joined += _normalize(lines[end])
                    if len(joined) >= len(text):
                        if joined == text:
                            return number, lines[start:end + 1]
                        break
    return None


def _block_issues(doc: Any, page_text: list[str], html_path: Path,
                  page_map: dict[str, int] | None = None,
                  sections: list[dict[str, Any]] | None = None,
                  tokens: dict[str, Any] | None = None,
                  render: dict[str, Any] | None = None,
                  page_index: _PageIndex | None = None) -> list[dict[str, Any]]:
    """Return PDF-verifiable caption, split-block, table-header and short-title-line issues.

    Locations are bounded to the owning section's pages from ``page_map`` when supplied,
    match inside visual-row or PDF-block units first, and never concatenate across rows.
    """
    if not html_path.is_file():
        return []
    root = lxml.html.fromstring(html_path.read_text(encoding="utf-8"))
    issues: list[dict[str, Any]] = []
    if page_index is None:
        page_index = _PageIndex(doc, tokens or tokens_module.default_tokens(), render)
    page_units = [page_index.pages[n]["haystack"] for n in range(1, doc.page_count + 1)]
    raw_norm = [_normalize(page.get_text()) for page in doc] if page_text is None else list(page_text)
    total_pages = len(raw_norm)

    idx_bounds: dict[int, tuple[int, int]] = {}
    if page_map and sections:
        starts = [(idx, int(page_map[s["id"]])) for idx, s in enumerate(sections, start=1) if s["id"] in page_map]
        for pos, (idx, st) in enumerate(starts):
            later = [p for _, p in starts[pos + 1:] if p > st]
            end_p = (min(later) - 1) if later else total_pages
            end_p = max(st, min(total_pages, end_p))
            idx_bounds[idx] = (max(1, min(total_pages, st)), max(1, min(total_pages, end_p)))

    def bounds_for(el: Any) -> tuple[int, int]:
        cur = el
        while cur is not None:
            attr = cur.get("data-pdfm-section") if hasattr(cur, "get") else None
            if attr is not None and int(attr) in idx_bounds:
                return idx_bounds[int(attr)]
            cur = cur.getparent()
        return 1, total_pages

    def find(el_text: str, tail: bool, start: int, end: int) -> tuple[int | None, bool]:
        return _locate_match(raw_norm, el_text, tail=tail, start=start, end=end, page_units=page_units)

    for figure in root.iter("figure"):
        caption = figure.find("figcaption")
        if caption is None:
            continue
        text = _text_of(caption)
        if not text:
            continue
        s_lo, s_hi = bounds_for(figure)
        page, _ = find(text, False, s_lo, s_hi)
        if page is None:
            issues.append(issue(
                "caption_text_missing",
                f"Caption '{text[:40]}' is not extractable from the PDF.",
                hint="The caption may be clipped, rendered as an image or missing from the draft.",
            ))
            continue
        previous = figure.getprevious()
        if previous is None or previous.tag not in ("p", "blockquote", "div"):
            continue
        intro_page, _ = find(_text_of(previous), True, s_lo, s_hi)
        if intro_page is not None and intro_page != page:
            record = issue(
                "figure_context_split",
                f"The paragraph that introduces the figure on page {page} ends on page {intro_page}.",
                hint="Keep the claim with its evidence: the figure should follow the paragraph that introduces it.",
            )
            record["severity"] = "warning"
            issues.append(record)

    for group in root.iter("ol", "ul", "div"):
        classes = (group.get("class") or "").split()
        if "steps" in classes or "checklist" in classes:
            item_tag, item_class = "li", None
        elif "timeline" in classes:
            item_tag, item_class = "div", "timeline-item"
        else:
            continue
        items = [child for child in group
                 if child.tag == item_tag and (item_class is None or item_class in (child.get("class") or "").split())]
        if not 2 <= len(items) <= 4:
            continue
        s_lo, s_hi = bounds_for(group)
        start_page, _ = find(_text_of(items[0]), False, s_lo, s_hi)
        if start_page is None:
            continue
        pages_found = {start_page}
        cursor = start_page
        for item in items[1:]:
            page, _ = find(_text_of(item), False, cursor, s_hi)
            if page is not None:
                pages_found.add(page)
                cursor = page
        if len(pages_found) > 1:
            record = issue(
                "sequence_split",
                f"A short sequence of {len(items)} items is split across pages {min(pages_found)}-{max(pages_found)}.",
                hint="Keep a short sequence together when it fits a page.",
            )
            record["severity"] = "warning"
            issues.append(record)

    for table in root.iter("table"):
        head, body = table.find("thead"), table.find("tbody")
        if head is None or body is None:
            continue
        rows = [row for row in body if row.tag == "tr"]
        if len(rows) < 2:
            continue
        header = _normalize(_text_of(head))
        s_lo, s_hi = bounds_for(table)
        head_page, head_rel = find(_text_of(head), False, s_lo, s_hi) if header else (None, False)
        if head_page is None:
            continue
        first, first_rel = find(_text_of(rows[0]), False, head_page, s_hi)
        last, last_rel = find(_text_of(rows[-1]), True, head_page, s_hi)
        if first is None or last is None or last <= first:
            continue
        reliable = head_rel and first_rel and last_rel
        for number in range(first + 1, last + 1):
            header_present = (header in page_index.pages[number]["haystack"]
                              if number <= doc.page_count else header in raw_norm[number - 1])
            if not header_present:
                record = issue(
                    "table_header_not_repeated",
                    f"The table that starts on page {first} continues on page {number} without its header row.",
                    hint="Keep the header row repeating: thead must stay a table-header-group.",
                )
                record["severity"] = "error" if reliable else "warning"
                issues.append(record)
                break

    for title in root.iter("h1"):
        text = _normalize(_text_of(title))
        if len(text) < 4:
            continue
        found: tuple[int, list[str]] | None = None
        s_lo, s_hi = bounds_for(title)
        for number in range(s_lo, s_hi + 1):
            for bl in page_index.pages[number]["block_lines"]:
                norms = [l["norm"] for l in bl]
                for i in range(len(norms)):
                    joined = ""
                    for j in range(i, len(norms)):
                        joined += norms[j]
                        if len(joined) >= len(text):
                            if joined == text:
                                found = (number, [l["text"] for l in bl[i:j + 1]])
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        if found is None:
            legacy = _title_lines(doc, text)
            if legacy is None:
                continue
            number, lines = legacy
        else:
            number, lines = found
        if len(lines) < 2:
            continue
        lengths = [len(_normalize(line)) for line in lines]
        last, widest = lengths[-1], max(lengths)
        cjk = any(ord(ch) > 0x2E7F for ch in text)
        short = last <= 1 if cjk else (last * 4 < widest and last < 12)
        if short:
            record = issue(
                "title_last_line_short",
                f"The title '{text[:24]}' leaves a short last line ('{_normalize(lines[-1])}') on page {number}.",
                hint="Balance the title, shorten it or widen its measure so the last line is not left alone.",
            )
            record["severity"] = "warning"
            issues.append(record)
    return issues


def _is_watermark_block(block: dict[str, Any], page_rect: Any, text: str, detail: dict[str, Any]) -> bool:
    """Recognize only the centred, rotated stamp written by ``postprocess.finalize``."""
    if not text or block.get("type") != 0:
        return False
    lines = block.get("lines") or []
    if len(lines) != 1:
        return False
    line = lines[0]
    actual_text = "".join(str(span.get("text") or "") for span in line.get("spans") or [])
    if postprocess.normalize_watermark_text(actual_text) != postprocess.normalize_watermark_text(text):
        return False
    direction = line.get("dir")
    if not isinstance(direction, (list, tuple)) or len(direction) != 2:
        return False
    dx, dy = float(direction[0]), float(direction[1])
    if math.hypot(dx, dy) < 0.5:
        return False
    expected_direction = detail.get("direction")
    if isinstance(expected_direction, (list, tuple)) and len(expected_direction) == 2:
        ex, ey = float(expected_direction[0]), float(expected_direction[1])
        if math.hypot(ex, ey) < 0.5 or dx * ex + dy * ey < 0.999:
            return False
    else:
        # Legacy receipts did not record the extracted direction. Compare the
        # undirected acute angle so either PDF coordinate convention is accepted.
        actual_angle = math.degrees(math.atan2(abs(dy), abs(dx)))
        expected_angle = abs(float(detail.get("angle", 45.0))) % 180.0
        if expected_angle > 90.0:
            expected_angle = 180.0 - expected_angle
        if abs(actual_angle - expected_angle) > 0.75:
            return False
    bbox = block.get("bbox") or (0, 0, 0, 0)
    center_x = (float(bbox[0]) + float(bbox[2])) / 2.0
    center_y = (float(bbox[1]) + float(bbox[3])) / 2.0
    size = float(detail.get("fitted_size") or detail.get("size") or 64.0)
    tolerance = max(24.0, size * 0.9)
    return (abs(center_x - (page_rect.x0 + page_rect.width / 2.0)) <= tolerance
            and abs(center_y - (page_rect.y0 + page_rect.height / 2.0)) <= tolerance)


def _safe_area_issues(doc: Any, section_of_page: dict[int, dict[str, Any]], tokens: dict[str, Any],
                      width_pt: float, height_pt: float, render: dict[str, Any]) -> list[dict[str, Any]]:
    """Check ink bboxes against printable margins and cover/fullbleed text against paper bounds."""
    issues: list[dict[str, Any]] = []
    rsize = float(tokens["running"]["size"])
    wm, wmd = _watermark_texts(render)
    for number, page in enumerate(doc, start=1):
        section = section_of_page.get(number, {})
        role = section.get("role")
        geom = postprocess.chrome_geometry(tokens, page.rect.height)
        blocks_kept: list[tuple[float, float, float, float]] = []
        for block in page.get_text("dict", flags=ACCURATE_FLAGS).get("blocks", []):
            if block.get("type") != 0:
                continue
            if wm and _is_watermark_block(block, page.rect, wm, wmd):
                continue
            spans = [s for l in (block.get("lines") or []) if _is_horizontal_line(l)
                     for s in (l.get("spans") or []) if str(s.get("text") or "").strip()]
            if not spans or all(_is_chrome_span(s, geom, rsize) for s in spans):
                continue
            x0 = min(float(s["bbox"][0]) for s in spans)
            y0 = min(float(s["bbox"][1]) for s in spans)
            x1 = max(float(s["bbox"][2]) for s in spans)
            y1 = max(float(s["bbox"][3]) for s in spans)
            blocks_kept.append((x0, y0, x1, y1))

        if role in ("cover", "fullbleed"):
            worst: tuple[float, str] | None = None
            for x0, y0, x1, y1 in blocks_kept:
                for amount, side in ((0.0 - x0, "left"), (x1 - width_pt, "right"),
                                     (0.0 - y0, "top"), (y1 - page.rect.height, "bottom")):
                    if amount > 1.5 and (worst is None or amount > worst[0]):
                        worst = (amount, side)
            if worst is not None:
                record = issue(
                    "text_outside_paper",
                    f"Text on page {number} extends {worst[0]:.1f}pt beyond the {worst[1]} physical paper edge.",
                    hint="Keep cover/fullbleed text inside the sheet (0..paper width, 0..paper height), "
                         "at least 1.5pt inside each edge.",
                    section=section.get("id"))
                record["severity"] = "error"
                issues.append(record)
            continue

        eff = tokens_module.effective_margins_mm(tokens, number, role)
        left, right = eff["left"] * MM_TO_PT, width_pt - eff["right"] * MM_TO_PT
        top, bottom = eff["top"] * MM_TO_PT, height_pt - eff["bottom"] * MM_TO_PT
        images = page.get_image_info()
        edge_image = any(
            info["bbox"][0] < 6 or info["bbox"][2] > width_pt - 6
            or info["bbox"][1] < 6 or info["bbox"][3] > height_pt - 6
            for info in images
        )
        severity = "warning" if edge_image else "error"
        for x0, y0, x1, y1 in blocks_kept:
            problems = []
            if x0 < left - 1.5 or x1 > right + 1.5:
                problems.append("horizontal")
            if y0 < top - 1.5 or y1 > bottom + 1.5:
                problems.append("vertical")
            if problems:
                record = issue("text_outside_margins",
                               f"Text on page {number} crosses the {', '.join(problems)} page margin.",
                               hint="A bleed image can justify a warning; otherwise fix the overflowing block.")
                record["severity"] = severity
                issues.append(record)
    return issues


def _chrome_issues(doc: Any, section_of_page: dict[int, dict[str, Any]], tokens: dict[str, Any],
                   render: dict[str, Any]) -> list[dict[str, Any]]:
    """Check running chrome slot overlap and bounds against effective page margins."""
    issues: list[dict[str, Any]] = []
    postprocess_info = render.get("postprocess") or {}
    chrome_info = postprocess_info.get("chrome") or {}
    watermark = str(postprocess_info.get("watermark") or "")
    watermark_detail = postprocess_info.get("watermark_detail") or {}
    page_numbers = chrome_info.get("page_numbers")
    if isinstance(page_numbers, list):
        allowed_pages = {int(n) for n in page_numbers}
    else:
        allowed_pages = {
            n for n, s in section_of_page.items()
            if s.get("chrome") != "none" and s.get("role") not in ("cover", "fullbleed")
        }
    size = float(tokens["running"]["size"])
    for number in sorted(allowed_pages):
        if number < 1 or number > doc.page_count:
            continue
        section = section_of_page.get(number, {})
        if section.get("role") in ("cover", "fullbleed"):
            continue
        page = doc[number - 1]
        geometry = postprocess.chrome_geometry(tokens, page.rect.height)
        eff = tokens_module.effective_margins_mm(tokens, number, section.get("role"))
        left = eff["left"] * MM_TO_PT
        right = page.rect.width - eff["right"] * MM_TO_PT
        bands: dict[str, list[tuple[float, float, float, float, str]]] = {"header": [], "footer": []}
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            if watermark and _is_watermark_block(block, page.rect, watermark, watermark_detail):
                continue
            for line in block.get("lines") or []:
                direction = line.get("dir") or (1.0, 0.0)
                if float(direction[0]) < 0.99 or abs(float(direction[1])) > 0.01:
                    continue
                for s in line.get("spans") or []:
                    raw = str(s.get("text") or "")
                    if not raw.strip():
                        continue
                    oy = float((s.get("origin") or (0, s["bbox"][1]))[1])
                    sz = float(s.get("size", 0))
                    if abs(sz - size) > 0.5:
                        continue
                    bbox = s["bbox"]
                    entry = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]),
                             raw.replace("\u00a0", " "))
                    if abs(oy - geometry["header_y"]) <= 1.0:
                        bands["header"].append(entry)
                    elif abs(oy - geometry["footer_y"]) <= 1.0:
                        bands["footer"].append(entry)
        for band_name, spans in bands.items():
            if not spans:
                continue
            overlap: tuple[str, str, float] | None = None
            for i in range(len(spans)):
                for j in range(i + 1, len(spans)):
                    a, b = spans[i], spans[j]
                    ox = min(a[2], b[2]) - max(a[0], b[0])
                    oy = min(a[3], b[3]) - max(a[1], b[1])
                    if ox > 1.0 and oy > 2.0:
                        overlap = (a[4][:20], b[4][:20], ox)
                        break
                if overlap:
                    break
            if overlap:
                issues.append(issue(
                    "chrome_overlap",
                    f"Running {band_name} texts overlap on page {number}: '{overlap[0]}' and '{overlap[1]}' "
                    f"overlap by {overlap[2]:.1f}pt.",
                    section=section.get("id"),
                    hint="Shorten or clear a running header/footer slot template in theme.json running.*, "
                         "or disable running.rule/slots for narrow measures."))
            if any(s[0] < left - 1.5 or s[2] > right + 1.5 or s[0] < 0 or s[2] > page.rect.width for s in spans):
                record = issue(
                    "chrome_outside_margins",
                    f"Running {band_name} text on page {number} extends outside the effective page margins "
                    f"({left:.1f}pt to {right:.1f}pt).",
                    section=section.get("id"),
                    hint="Shorten the running slot text or adjust page margin/gutter tokens.")
                record["severity"] = "warning"
                issues.append(record)
    return issues


def _image_dpi_issues(doc: Any, section_of_page: dict[int, dict[str, Any]], tokens: dict[str, Any],
                      width_pt: float, height_pt: float, render: dict[str, Any]) -> list[dict[str, Any]]:
    """Backstop raster DPI on cover/fullbleed and margin-crossing bleed images from PDF transforms."""
    out: list[dict[str, Any]] = []
    min_dpi = float(tokens["figures"].get("min_dpi", 150))
    blank_pages = {int(n) for n in (render.get("blank_pages") or [])}
    for number, page in enumerate(doc, start=1):
        if number in blank_pages:
            continue
        section = section_of_page.get(number, {})
        role = section.get("role")
        eff = tokens_module.effective_margins_mm(tokens, number, role)
        left, right = eff["left"] * MM_TO_PT, width_pt - eff["right"] * MM_TO_PT
        top, bottom = eff["top"] * MM_TO_PT, height_pt - eff["bottom"] * MM_TO_PT
        reported: set[tuple[int, int]] = set()
        for info in page.get_image_info(xrefs=True):
            if len(reported) >= MAX_REPORTED:
                break
            bb = info["bbox"]
            tr = info.get("transform") or (1, 0, 0, 1, 0, 0)
            w_pt = math.hypot(float(tr[0]), float(tr[1]))
            h_pt = math.hypot(float(tr[2]), float(tr[3]))
            if w_pt <= 0 or h_pt <= 0 or not info.get("width") or not info.get("height"):
                continue
            in_cover = role in ("cover", "fullbleed")
            crosses_margin = bb[0] < left - 6 or bb[2] > right + 6 or bb[1] < top - 6 or bb[3] > bottom + 6
            if not (in_cover or crosses_margin) or w_pt < 36 or h_pt < 36:
                continue
            dpi = min(info["width"] / (w_pt / 72.0), info["height"] / (h_pt / 72.0))
            key = (round(dpi), min(95, int(min_dpi)))
            if dpi >= min_dpi or key in reported:
                continue
            reported.add(key)
            if dpi < 96:
                rec = issue("image_low_resolution",
                            f"Raster image on page {number} renders at {dpi:.0f} dpi "
                            f"({info['width']}x{info['height']} px at {w_pt:.1f}x{h_pt:.1f}pt), below 96 dpi.",
                            section=section.get("id"),
                            hint="Use a higher-resolution raster image or reduce its rendered size.")
                rec["severity"] = "error"
                out.append(rec)
            else:
                rec = issue("image_resolution_warning",
                            f"Raster image on page {number} renders at {dpi:.0f} dpi, below configured "
                            f"figures.min_dpi ({min_dpi:g}).",
                            section=section.get("id"),
                            hint="Export a larger source image or reduce its display size.")
                rec["severity"] = "warning"
                out.append(rec)
    return out


def _pdf_font_small_issues(doc: Any, section_of_page: dict[int, dict[str, Any]], tokens: dict[str, Any],
                           render: dict[str, Any], floor_pt: float = 6.0) -> list[dict[str, Any]]:
    """Report PDF text spans below the print floor (superscripts, chrome and watermarks exempt)."""
    out: list[dict[str, Any]] = []
    rsize = float(tokens["running"]["size"])
    wm, wmd = _watermark_texts(render)
    blank_pages = {int(n) for n in (render.get("blank_pages") or [])}
    sup_flag = int(getattr(fitz, "TEXT_FONT_SUPERSCRIPT", 1))
    for number, page in enumerate(doc, start=1):
        if number in blank_pages:
            continue
        geom = postprocess.chrome_geometry(tokens, page.rect.height)
        candidates: list[tuple[float, str]] = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            if wm and _is_watermark_block(block, page.rect, wm, wmd):
                continue
            for line in block.get("lines") or []:
                spans = [s for s in (line.get("spans") or []) if str(s.get("text") or "").strip()]
                if not spans or all(_is_chrome_span(s, geom, rsize) for s in spans):
                    continue
                for s in spans:
                    sz = float(s.get("size", 0.0))
                    if sz < floor_pt and not (int(s.get("flags", 0)) & sup_flag):
                        candidates.append((sz, str(s["text"]).strip()))
        if candidates:
            sizes = sorted({round(sz, 1) for sz, _ in candidates})
            min_sz = min(sz for sz, _ in candidates)
            sizes_txt = ", ".join(f"{v:.1f}" for v in sizes[:5]) + ("..." if len(sizes) > 5 else "")
            sample = sorted(candidates, key=lambda item: item[0])[0][1][:24]
            sec = section_of_page.get(number, {})
            rec = issue("font_too_small",
                        f"Page {number} renders {len(candidates)} text span(s) below the {floor_pt:g}pt floor "
                        f"(minimum {min_sz:.2f}pt; span sizes {sizes_txt}pt; smallest e.g. '{sample}').",
                        section=sec.get("id"),
                        hint="Chart or SVG labels scaled below print size; enlarge the figure data-size, "
                             "shrink the viewBox, or raise the source font size.")
            rec["severity"] = "error"
            out.append(rec)
    return out


def _union_rects_area(rects: list[Any]) -> float:
    """Exact area of the union of axis-aligned rectangles via sweep line."""
    rects = [r for r in rects if not r.is_empty and r.width > 0 and r.height > 0]
    if not rects:
        return 0.0
    xs = sorted({r.x0 for r in rects} | {r.x1 for r in rects})
    area = 0.0
    for i in range(len(xs) - 1):
        xa, xb = xs[i], xs[i + 1]
        if xb <= xa:
            continue
        ys = [(r.y0, r.y1) for r in rects if r.x0 < xb and r.x1 > xa]
        if not ys:
            continue
        ys.sort()
        total_y = 0.0
        cy0, cy1 = ys[0]
        for y0, y1 in ys[1:]:
            if y0 <= cy1:
                cy1 = max(cy1, y1)
            else:
                total_y += cy1 - cy0
                cy0, cy1 = y0, y1
        total_y += cy1 - cy0
        area += (xb - xa) * total_y
    return area


def _section_spans_per_page(manifest: dict[str, Any], page_map: dict[str, int],
                            pages: int) -> dict[int, list[dict[str, Any]]]:
    """Map each physical page to every section range covering it (including shared pages)."""
    secs = [s for s in manifest["sections"] if s["id"] in page_map]
    starts = sorted((int(page_map[s["id"]]), idx, s) for idx, s in enumerate(secs))
    out: dict[int, list[dict[str, Any]]] = {n: [] for n in range(1, pages + 1)}
    for i, (st, _idx, s) in enumerate(starts):
        next_st = starts[i + 1][0] if i + 1 < len(starts) else pages + 1
        end = max(st, next_st - 1)
        for n in range(max(1, st), min(pages, end) + 1):
            out[n].append(s)
    for st, _idx, s in starts:
        if 1 <= st <= pages and s not in out[st]:
            out[st].append(s)
    return out


def _meaningful_drawings(page: Any, cb: tuple[float, float, float, float], geom: dict[str, float],
                         for_interior: bool = False) -> int:
    """Count non-background, non-chrome-rule drawing paths intersecting the page or content box."""
    drawings = page.get_drawings()
    pr = page.rect
    page_area = pr.width * pr.height
    cbr = fitz.Rect(*cb)
    cb_area = max(1.0, cbr.width * cbr.height)
    bg_fill = drawings[0].get("fill") if drawings else None
    count = 0
    for d in drawings:
        raw_r = d["rect"]
        r = raw_r & (cbr if for_interior else pr)
        if r.is_empty or r.width <= 0.05 or r.height <= 0.05:
            continue
        f = d.get("fill")
        c = d.get("color")
        if f is not None and all(float(v) >= 0.99 for v in f) and c is None:
            continue
        inter_full = raw_r & pr
        if c is None and f is not None and (inter_full.width * inter_full.height) >= 0.95 * page_area:
            continue
        if (c is None and f is not None and bg_fill is not None and len(f) == len(bg_fill)
                and all(abs(a - b) < 0.02 for a, b in zip(f, bg_fill))
                and (inter_full.width * inter_full.height) >= 0.90 * cb_area):
            continue
        yc = 0.5 * (r.y0 + r.y1)
        if r.height <= 1.5 and (abs(yc - geom["header_rule_y"]) <= 2.0
                                or abs(yc - geom["footer_rule_y"]) <= 2.0):
            continue
        if (r.width * r.height) > 2.0:
            count += 1
    return count


def _plate_section_ids(html_path: Path | None, sections: list[dict[str, Any]]) -> set[str]:
    """Return section ids whose images all sit inside figure.plate containers."""
    plate_sids: set[str] = set()
    if not (html_path and html_path.is_file()):
        return plate_sids
    root = lxml.html.fromstring(html_path.read_text(encoding="utf-8"))
    for sec_el in root.iter("section"):
        attr = sec_el.get("data-pdfm-section")
        if not attr:
            continue
        idx = int(attr)
        if not (1 <= idx <= len(sections)):
            continue
        imgs = list(sec_el.iter("img"))
        if not imgs:
            continue
        all_plate = True
        for im in imgs:
            in_plate = False
            anc = im.getparent()
            while anc is not None and anc is not sec_el:
                if anc.tag == "figure" and "plate" in (anc.get("class") or "").split():
                    in_plate = True
                    break
                anc = anc.getparent()
            if not in_plate:
                all_plate = False
                break
        if all_plate:
            plate_sids.add(sections[idx - 1]["id"])
    return plate_sids


def _page_content_issues(doc: Any, manifest: dict[str, Any], tokens: dict[str, Any], render: dict[str, Any],
                         html_path: Path | None, page_index: _PageIndex,
                         page_secs: dict[int, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Detect blank, near-empty and image-only screenshot pages from body text and real geometry."""
    pages = doc.page_count
    blank_pages = {int(n) for n in (render.get("blank_pages") or [])}
    plate_sids = _plate_section_ids(html_path, manifest["sections"])
    global_num_kickers = {_normalize(str(s[k])) for s in manifest["sections"] for k in ("number", "kicker") if s.get(k)}
    global_num_kickers.discard("")
    out: list[dict[str, Any]] = []

    for number in range(1, pages + 1):
        if number in blank_pages:
            continue
        page = doc[number - 1]
        secs_here = page_secs.get(number) or []
        sec_attr_obj = secs_here[-1] if secs_here else {}
        eff = tokens_module.effective_margins_mm(tokens, number, sec_attr_obj.get("role"))
        left, right = eff["left"] * MM_TO_PT, page.rect.width - eff["right"] * MM_TO_PT
        top, bottom = eff["top"] * MM_TO_PT, page.rect.height - eff["bottom"] * MM_TO_PT
        cb = (left, top, right, bottom)
        geom = page_index.pages[number]["geom"]
        body_ls = page_index.pages[number]["body"]
        body_norm = "".join(l["norm"] for l in body_ls)

        for l in body_ls:
            for s in manifest["sections"]:
                if s.get("number") and l["norm"] == _normalize(str(s["number"])) and len(body_norm) < 30:
                    sec_attr_obj = s
        role_attr = sec_attr_obj.get("role")
        sec_id_attr = sec_attr_obj.get("id")

        titles = {_normalize(str(s["title"])) for s in secs_here if s.get("title")}
        if sec_attr_obj.get("title"):
            titles.add(_normalize(str(sec_attr_obj["title"])))
        titles.discard("")
        stripped = "".join(l["norm"] for l in body_ls if l["norm"] not in global_num_kickers)
        residual = "".join(l["norm"] for l in body_ls
                           if l["norm"] not in global_num_kickers and l["norm"] not in titles)

        img_rects: list[Any] = []
        has_img = False
        for inf in page.get_image_info():
            r = fitz.Rect(inf["bbox"]) & page.rect
            if not r.is_empty and r.width > 0.5 and r.height > 0.5 and (r.width * r.height) > 4.0:
                has_img = True
                rc = fitz.Rect(inf["bbox"]) & fitz.Rect(*cb)
                if not rc.is_empty:
                    img_rects.append(rc)
        cb_area = max(1.0, (right - left) * (bottom - top))
        cov = _union_rects_area(img_rects) / cb_area
        md_p = _meaningful_drawings(page, cb, geom, for_interior=False)
        md_i = _meaningful_drawings(page, cb, geom, for_interior=True)

        if not body_norm and not has_img and md_p == 0:
            rec = issue("blank_page", f"Page {number} is blank (only running chrome or background fills).",
                        hint="Remove the empty section or fill it.", section=sec_id_attr)
            rec["severity"] = "error"
            out.append(rec)
        elif role_attr not in ("cover", "fullbleed") and len(stripped) < 15 and not has_img and md_i == 0:
            rec = issue("near_empty_page",
                        f"Page {number} carries almost no body content ({len(stripped)} characters after "
                        f"excluding running chrome, watermark, section number and kicker).",
                        hint="Merge the nearly empty section with an adjacent one or supply its missing body content.",
                        section=sec_id_attr)
            rec["severity"] = "error"
            out.append(rec)

        cand_secs = [s for s in (secs_here or ([sec_attr_obj] if sec_attr_obj else []))
                     if s.get("role") not in ("cover", "toc")]
        only_plate = bool(cand_secs) and all(s["id"] in plate_sids for s in cand_secs)
        if cov >= 0.85 and len(residual) < 12 and role_attr not in ("cover", "fullbleed", "toc") and not only_plate:
            rec = issue("image_only_page",
                        f"Page {number} is covered {cov * 100:.0f}% of the text area by raster image(s) "
                        f"with no meaningful selectable body text.",
                        hint="Transcribe the page as real text/tables and keep only genuine illustrations as images, "
                             "or declare a picture page as role: fullbleed / figure.plate.",
                        section=sec_id_attr)
            rec["severity"] = "error"
            out.append(rec)
    return out


def _heading_missing_issues(page_index: _PageIndex, manifest: dict[str, Any], page_map: dict[str, int],
                            tokens: dict[str, Any]) -> list[dict[str, Any]]:
    """Check each heading on its mapped page in body text lines (never running chrome)."""
    out: list[dict[str, Any]] = []
    body_size = float(tokens["typography"]["body"]["size"])
    for h in manifest["headings"]:
        p = page_map.get(h["id"])
        if not p:
            continue
        target = _normalize(str(h.get("text") or ""))
        if not target:
            continue
        found = False
        if 1 <= int(p) <= len(page_index.pages):
            pg_info = page_index.pages[int(p)]
            size_floor = max(6.0, min(body_size, pg_info["typical_size"]) - 0.3)
            for bl in pg_info["block_lines"]:
                n = len(bl)
                for i in range(n):
                    if bl[i]["size"] < size_floor:
                        continue
                    joined = ""
                    for j in range(i, n):
                        joined += bl[j]["norm"]
                        if len(joined) >= len(target):
                            if joined == target and bl[j]["size"] >= size_floor:
                                found = True
                            break
                    if found:
                        break
                if found:
                    break
            # Chromium can emit each wrapped heading line as its own PDF block; join adjacent visual rows.
            if not found:
                rows = pg_info["rows"]
                n = len(rows)
                for i in range(n):
                    if rows[i]["size"] < size_floor:
                        continue
                    joined = ""
                    for j in range(i, min(n, i + 8)):
                        if rows[j]["size"] < size_floor:
                            break
                        joined += rows[j]["norm"]
                        if len(joined) >= len(target):
                            if joined == target:
                                found = True
                            break
                    if found:
                        break
        if not found:
            out.append(issue("heading_text_missing",
                             f"Heading '{h['text']}' is not extractable on page {p}.",
                             section=h["section"],
                             hint="The heading may be rendered as an image, missing from body text or clipped."))
    return out


def _chapter_header_split_issues(index: _PageIndex, manifest: dict[str, Any], page_map: dict[str, int],
                                 render: dict[str, Any]) -> list[dict[str, Any]]:
    """Detect a section number stranded on the page before its h1 title."""
    out: list[dict[str, Any]] = []
    blank_pages = {int(n) for n in (render.get("blank_pages") or [])}
    pages = len(index.pages)
    page_starts_roles: dict[int, set[str]] = {}
    for s in manifest["sections"]:
        if s["id"] in page_map and 1 <= int(page_map[s["id"]]) <= pages:
            page_starts_roles.setdefault(int(page_map[s["id"]]), set()).add(s.get("role"))

    for s in manifest["sections"]:
        number = str(s.get("number") or "").strip()
        if not number or number.lower() in ("none", "auto"):
            continue
        h1_page_raw = page_map.get(s["id"])
        if not h1_page_raw or not (1 <= int(h1_page_raw) <= pages):
            continue
        h1_page = int(h1_page_raw)
        target_title = _normalize(str(s.get("title") or ""))
        if not target_title:
            continue
        h1_y0 = None
        for bl in index.pages[h1_page]["block_lines"]:
            n = len(bl)
            for i in range(n):
                joined = ""
                for j in range(i, min(n, i + 8)):
                    joined += bl[j]["norm"]
                    if len(joined) >= len(target_title):
                        if joined == target_title:
                            h1_y0 = bl[i]["y0"]
                        break
                if h1_y0 is not None:
                    break
            if h1_y0 is not None:
                break
        if h1_y0 is None:
            rows = index.pages[h1_page]["rows"]
            n = len(rows)
            for i in range(n):
                joined = ""
                for j in range(i, min(n, i + 8)):
                    joined += rows[j]["norm"]
                    if len(joined) >= len(target_title):
                        if joined == target_title:
                            h1_y0 = rows[i]["y0"]
                        break
                if h1_y0 is not None:
                    break
        if h1_y0 is None:
            continue
        nnum = _normalize(number)
        same_page = any(l["norm"] == nnum and l["y0"] < h1_y0 - 0.5 and l["y1"] <= h1_y0 + 4.0
                        for l in index.pages[h1_page]["body"])
        if same_page:
            continue
        prev_p = h1_page - 1
        if prev_p < 1 or prev_p in blank_pages or page_starts_roles.get(prev_p) == {"cover"}:
            continue
        prev_lines = sorted(index.pages[prev_p]["body"], key=lambda l: (l["y0"], l["x0"]))
        kicker_norm = _normalize(str(s.get("kicker") or "")) if s.get("kicker") else ""
        for cand in [l for l in prev_lines if l["norm"] == nnum]:
            below = [l for l in prev_lines if l["y0"] > cand["y0"] + 2.0]
            non_kicker_below = [l for l in below if not (kicker_norm and l["norm"] == kicker_norm)]
            if not non_kicker_below:
                rec = issue("chapter_header_split",
                            f"Section number '{number}' is on page {prev_p} while its level-1 title "
                            f"'{s.get('title')}' is on page {h1_page}.",
                            section=s["id"],
                            hint="Keep the section header unbreakable (break-inside: avoid on .section-header "
                                 "and its shell wrapper).")
                rec["severity"] = "error"
                out.append(rec)
                break
    return out


def _widow_orphan_issues(doc: Any, manifest: dict[str, Any], tokens: dict[str, Any], render: dict[str, Any],
                         html_path: Path, page_secs: dict[int, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Advisory widow/orphan heuristic on body flow blocks, identical with or without watermark."""
    out: list[dict[str, Any]] = []
    wm, wmd = _watermark_texts(render)
    blank_pages = {int(n) for n in (render.get("blank_pages") or [])}
    exclude_texts: set[str] = set()
    for h in manifest.get("headings", []):
        if h.get("text"):
            exclude_texts.add(_normalize(str(h["text"])))
        if h.get("title"):
            exclude_texts.add(_normalize(str(h["title"])))
    for s in manifest.get("sections", []):
        for k in ("kicker", "number"):
            if s.get(k):
                exclude_texts.add(_normalize(str(s[k])))
    if html_path.is_file():
        root = lxml.html.fromstring(html_path.read_text(encoding="utf-8"))
        for el in root.iter("figcaption", "caption", "td", "th"):
            exclude_texts.add(_normalize("".join(el.itertext())))
    exclude_texts.discard("")

    for number in range(1, doc.page_count):
        if number in blank_pages or (number + 1) in blank_pages:
            continue
        prev_secs = page_secs.get(number) or []
        next_secs = page_secs.get(number + 1) or []
        if ({s.get("role") for s in prev_secs} | {s.get("role") for s in next_secs}) & {"cover", "fullbleed"}:
            continue
        prev_role = (prev_secs[-1] if prev_secs else {}).get("role")
        next_role = (next_secs[-1] if next_secs else {}).get("role")
        eff_prev = tokens_module.effective_margins_mm(tokens, number, prev_role)
        eff_next = tokens_module.effective_margins_mm(tokens, number + 1, next_role)
        top_prev = eff_prev["top"] * MM_TO_PT
        bottom_prev = doc[number - 1].rect.height - eff_prev["bottom"] * MM_TO_PT
        top_next = eff_next["top"] * MM_TO_PT
        bottom_next = doc[number].rect.height - eff_next["bottom"] * MM_TO_PT
        prev = _flow_blocks(doc[number - 1], top_prev, bottom_prev, tokens=tokens, watermark=wm,
                            watermark_detail=wmd, exclude_texts=exclude_texts)
        nxt = _flow_blocks(doc[number], top_next, bottom_next, tokens=tokens, watermark=wm,
                           watermark_detail=wmd, exclude_texts=exclude_texts)
        if not prev or not nxt:
            continue
        last, first = prev[-1], nxt[0]
        if abs(last["size"] - first["size"]) > 0.6 or abs(last["x0"] - first["x0"]) > 2:
            continue
        if last["lines"] >= 2 and first["lines"] == 1 and first["y0"] < top_next + 12:
            rec = issue("suspected_widow", f"Page {number + 1} may start with a paragraph's last line alone.",
                        hint="Tighten or expand the preceding paragraph, or set section break to none.",
                        section=(next_secs[-1] if next_secs else {}).get("id"))
            rec["severity"] = "warning"
            out.append(rec)
        if last["lines"] == 1 and first["lines"] >= 2 and last["y1"] > bottom_prev - 12:
            rec = issue("suspected_orphan", f"Page {number} may end with a paragraph's first line alone.",
                        hint="Tighten the paragraph or move the following block.",
                        section=(prev_secs[-1] if prev_secs else {}).get("id"))
            rec["severity"] = "warning"
            out.append(rec)
    return out


def run(
    pdf_path: Path,
    manifest: dict[str, Any],
    render: dict[str, Any],
    tokens: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return issues found in the rendered draft PDF."""
    import fitz

    issues: list[dict[str, Any]] = []
    page_map: dict[str, int] = {k: int(v) for k, v in render["page_map"].items()}
    labels: list[str] = render["labels"]
    expected_outline = render["outline"]
    sections = manifest["sections"]
    doc = fitz.open(pdf_path)
    try:
        pages = doc.page_count
        width_pt = float(manifest["page"]["width_mm"]) * MM_TO_PT
        height_pt = float(manifest["page"]["height_mm"]) * MM_TO_PT
        ranges = pagemap.section_pages(sections, page_map, pages)
        section_of_page: dict[int, dict[str, Any]] = {}
        for entry in ranges:
            for number in range(entry["start"], entry["end"] + 1):
                section_of_page[number] = entry["section"]
        html_path = pdf_path.parent / "document.html"
        page_index = _PageIndex(doc, tokens, render)
        page_secs = _section_spans_per_page(manifest, page_map, pages)

        # -- geometry and emptiness -------------------------------------
        blank_pages = {int(n) for n in (render.get("blank_pages") or []) if int(n) >= 1}
        postprocess_info = render.get("postprocess") or {}
        watermark_text = str(postprocess_info.get("watermark") or "")
        watermark_detail = postprocess_info.get("watermark_detail") or {}
        for number, page in enumerate(doc, start=1):
            if abs(page.rect.width - width_pt) > 1 or abs(page.rect.height - height_pt) > 1:
                issues.append(issue(
                    "page_size_mismatch",
                    f"Page {number} is {page.rect.width:.1f}×{page.rect.height:.1f}pt, expected "
                    f"{width_pt:.1f}×{height_pt:.1f}pt.", hint="Check theme.json page.format and orientation."))
            if number in blank_pages:
                stray: list[str] = []
                for block in page.get_text("dict").get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    btext = "".join(str(s.get("text") or "") for line in block.get("lines") or []
                                    for s in line.get("spans") or [])
                    if not btext.strip():
                        continue
                    if watermark_text and _is_watermark_block(block, page.rect, watermark_text, watermark_detail):
                        continue
                    stray.append(btext.strip()[:30])
                if stray or page.get_images(full=True):
                    issues.append(issue(
                        "blank_page",
                        f"Page {number} is an inserted break: odd verso page but carries non-watermark content "
                        f"({stray[:2] if stray else 'images'}).",
                        hint="Rebuild the draft so break: odd blank pages stay intentionally empty."))
                continue
        issues.extend(_page_content_issues(doc, manifest, tokens, render, html_path, page_index, page_secs))

        # -- fonts --------------------------------------------------------
        type3_pages: set[int] = set()
        not_embedded: list[str] = []
        for number, page in enumerate(doc, start=1):
            for font in page.get_fonts(full=True):
                ext, ftype, basefont = font[1], font[2], font[3]
                if ftype == "Type3":
                    type3_pages.add(number)
                elif ext == "n/a":
                    not_embedded.append(f"p{number}:{basefont or '?'}")
        if type3_pages:
            record = issue(
                "font_type3",
                f"Type 3 fallback fonts appear on {len(type3_pages)} page(s): "
                f"{', '.join(str(p) for p in sorted(type3_pages)[:MAX_REPORTED])}.",
                hint="A variable or restricted font was used. Switch the stack to a static font "
                     "(for example SimSun, Microsoft YaHei or DengXian) so text embeds as a real subset.")
            record["severity"] = "warning"  # advisory: text stays extractable, publishing is not blocked
            issues.append(record)
        if not_embedded:
            issues.append(issue("font_not_embedded",
                                f"Fonts are not embedded: {', '.join(not_embedded[:MAX_REPORTED])}."))

        # -- real text on mapped pages -----------------------------------
        page_text = [page_index.pages[number]["page_text"] for number in range(1, pages + 1)]
        issues.extend(_heading_missing_issues(page_index, manifest, page_map, tokens))

        # -- outline -------------------------------------------------------
        actual_outline = [list(row) for row in doc.get_toc()]
        if actual_outline != expected_outline:
            detail = next(
                (f"expected {e} but found {a}" for e, a in zip(expected_outline, actual_outline) if e != a),
                f"expected {len(expected_outline)} entries but found {len(actual_outline)}",
            )
            issues.append(issue("outline_mismatch", f"The bookmark outline differs from the plan: {detail}."))
        else:
            toc_full = doc.get_toc(simple=False)
            oheadings = pagemap.outline_headings(manifest["headings"], tokens, page_map)
            fallback_idx = set((postprocess_info.get("outline_fallback") or []))
            if len(toc_full) == len(oheadings) == len(expected_outline):
                used_by_page: dict[int, set[float]] = {}
                for idx, row in enumerate(toc_full):
                    if idx in fallback_idx or len(row) < 4 or not isinstance(row[3], dict):
                        continue
                    heading = oheadings[idx]
                    expected_page = int(page_map.get(heading["id"], row[2]))
                    dest = row[3]
                    if int(row[2]) != expected_page or dest.get("kind") != fitz.LINK_GOTO:
                        continue
                    if not 1 <= expected_page <= pages:
                        continue
                    target_page = doc[expected_page - 1]
                    geometry = postprocess.chrome_geometry(tokens, target_page.rect.height)
                    eff = tokens_module.effective_margins_mm(tokens, expected_page, heading.get("role"))
                    used_set = used_by_page.setdefault(expected_page, set())
                    bbox = postprocess.find_heading_bbox(
                        target_page, str(heading.get("text") or ""), used_set,
                        top_pt=eff["top"] * MM_TO_PT,
                        bottom_pt=target_page.rect.height - eff["bottom"] * MM_TO_PT,
                        header_base=geometry["header_y"], footer_base=geometry["footer_y"],
                        exclude_chrome=heading.get("role") not in ("cover", "fullbleed"),
                    )
                    if bbox is None:
                        continue
                    used_set.add(round(bbox[1], 1))
                    to_point = dest.get("to")
                    ty = float(to_point.y if hasattr(to_point, "y") else to_point[1]) if to_point is not None else 0.0
                    if not (bbox[1] - 8.0 <= ty <= bbox[3] + 4.0):
                        record = issue(
                            "outline_dest_off_target",
                            f"Bookmark '{row[1]}' on page {expected_page} lands at y={ty:.1f}pt, away from its "
                            f"heading line at y={bbox[1]:.1f}-{bbox[3]:.1f}pt.",
                            section=heading.get("section"),
                            hint="Rebuild the draft so bookmarks are regenerated with exact heading targets.")
                        record["severity"] = "warning"
                        issues.append(record)

        # -- links ---------------------------------------------------------
        names = doc.resolve_names()
        toc_ids = {entry["id"] for entry in manifest["toc"]}
        toc_pages = {page_map[s["id"]] for s in sections if s["role"] == "toc" and s["id"] in page_map}
        toc_links = 0
        for number, page in enumerate(doc, start=1):
            for link in page.get_links():
                kind = link.get("kind")
                if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED):
                    target = link.get("page")
                    name = link.get("nameddest")
                    if name and (target is None or target < 0):
                        resolved = names.get(name)
                        target = resolved.get("page") if isinstance(resolved, dict) else None
                    if target is None or not 0 <= int(target) < pages:
                        issues.append(issue("broken_internal_link",
                                            f"Internal link on page {number} does not resolve to a page."))
                    elif number in toc_pages and name in toc_ids:
                        toc_links += 1
                        if int(target) + 1 != page_map.get(name):
                            issues.append(issue("toc_link_mismatch",
                                                f"Table-of-contents link '{name}' points to page {int(target) + 1}, "
                                                f"but the heading is on page {page_map.get(name)}."))
                elif kind == fitz.LINK_URI:
                    uri = str(link.get("uri") or "")
                    if not re.match(r"^(https://|mailto:|tel:)", uri):
                        issues.append(issue("unusual_link_scheme", f"Link on page {number} uses '{uri[:60]}'.",
                                            hint="Use https://, mailto: or tel: links."))
        if toc_pages and manifest.get("toc_page_numbers") and toc_links < len(toc_ids):
            issues.append(issue("toc_links_missing",
                                f"The table of contents exposes {toc_links} working links for {len(toc_ids)} entries."))

        # -- page labels and metadata -------------------------------------
        label_starts = [int(item["startpage"]) for item in doc.get_page_labels()]
        if any(label_starts[i] == label_starts[i - 1] for i in range(1, len(label_starts))):
            issues.append(issue("page_label_mismatch",
                                "PDF /PageLabels /Nums contains duplicate startpage keys.",
                                hint="Rebuild the draft so page label ranges have strictly increasing startpage values."))
        for number in range(1, pages + 1):
            expected = labels[number - 1] if number - 1 < len(labels) else ""
            if not expected:
                if number in blank_pages and doc[number - 1].get_label() != "":
                    issues.append(issue("page_label_mismatch",
                                        f"Inserted blank page {number} has label "
                                        f"'{doc[number - 1].get_label()}', expected ''."))
                continue
            actual = doc[number - 1].get_label()
            if actual != expected:
                issues.append(issue("page_label_mismatch",
                                    f"Page {number} is labelled '{actual}', expected '{expected}'."))
        if not str(doc.metadata.get("title") or "").strip():
            issues.append(issue("metadata_title_missing", "The PDF has no title metadata."))
        catalog = doc.pdf_catalog()
        if doc.xref_get_key(catalog, "Lang")[0] == "null":
            issues.append(issue("metadata_lang_missing", "The PDF catalog has no /Lang entry."))
        if doc.xref_get_key(catalog, "StructTreeRoot")[0] == "null":
            issues.append(issue("not_tagged", "The PDF has no structure tree; it is not tagged."))
        if pdf_path.stat().st_size > 40 * 1024 * 1024:
            record = issue(
                "file_size_large",
                f"The PDF is {pdf_path.stat().st_size / 1048576:.1f} MB, above the advisory 40 MB size budget.",
                hint="40 MB is an advisory budget, not a fixed image-quality target; reduce unnecessary "
                     "embedded assets rather than lowering text/figure legibility.")
            record["severity"] = "warning"
            issues.append(record)

        # -- safe area, fonts, page content -------------------------------
        issues.extend(_safe_area_issues(doc, section_of_page, tokens, width_pt, height_pt, render))
        issues.extend(_chrome_issues(doc, section_of_page, tokens, render))
        issues.extend(_image_dpi_issues(doc, section_of_page, tokens, width_pt, height_pt, render))
        issues.extend(_pdf_font_small_issues(doc, section_of_page, tokens, render))
        issues.extend(_chapter_header_split_issues(page_index, manifest, page_map, render))

        # -- captions, split blocks and title breaks ---------------------
        issues.extend(_block_issues(doc, page_text, html_path, page_map=page_map, sections=sections,
                                    tokens=tokens, render=render, page_index=page_index))

        # -- suspected widows and orphans ----------------------------------
        issues.extend(_widow_orphan_issues(doc, manifest, tokens, render, html_path, page_secs))
    finally:
        doc.close()
    return issues
