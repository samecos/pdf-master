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

import lxml.html

from . import pagemap, postprocess
from .vocabulary import issue

MM_TO_PT = 72 / 25.4
MAX_REPORTED = 8


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _flow_blocks(page: Any, top: float, bottom: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = block.get("lines", [])
        if not lines:
            continue
        bbox = block["bbox"]
        if bbox[3] <= top - 2 or bbox[1] >= bottom + 2:
            continue  # running chrome band
        spans = lines[0].get("spans", [])
        rows.append({
            "lines": len(lines),
            "x0": bbox[0],
            "x1": bbox[2],
            "y0": bbox[1],
            "y1": bbox[3],
            "size": spans[0]["size"] if spans else 0.0,
        })
    return rows


def _text_of(element: Any) -> str:
    """Return an element's text with collapsed whitespace."""
    return " ".join("".join(element.itertext()).split())


def _locate(page_text: list[str], text: str, tail: bool = False) -> int | None:
    """Return the 1-based page that carries ``text`` ignoring whitespace, or ``None``."""
    needle = _normalize(text)
    if not needle:
        return None
    sizes = [size for size in (40, 24, 12, 6) if len(needle) >= size] or [len(needle)]
    for size in sizes:
        part = needle[-size:] if tail else needle[:size]
        for number, page in enumerate(page_text, start=1):
            if part in page:
                return number
    return None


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


def _block_issues(doc: Any, page_text: list[str], html_path: Path) -> list[dict[str, Any]]:
    """Return issues for captions, split blocks and title breaks that the PDF can show.

    Every finding here is measured on the rendered pages against the built
    document: a caption that is not extractable, a figure that left the
    paragraph introducing it, a short sequence that spans pages, a table that
    continues without its header, and a title whose last line is left with a
    single character.
    """
    if not html_path.is_file():
        return []
    root = lxml.html.fromstring(html_path.read_text(encoding="utf-8"))
    issues: list[dict[str, Any]] = []

    for figure in root.iter("figure"):
        caption = figure.find("figcaption")
        if caption is None:
            continue
        text = _text_of(caption)
        if not text:
            continue
        page = _locate(page_text, text)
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
        intro_page = _locate(page_text, _text_of(previous), tail=True)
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
        start = _locate(page_text, _text_of(items[0]))
        if start is None:
            continue
        pages = {start}
        for item in items[1:]:
            page = _locate(page_text[start - 1:], _text_of(item))
            if page is not None:
                pages.add(start + page - 1)
        if len(pages) > 1:
            record = issue(
                "sequence_split",
                f"A short sequence of {len(items)} items is split across pages {min(pages)}-{max(pages)}.",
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
        head_page = _locate(page_text, _text_of(head)) if header else None
        if head_page is None:
            continue
        first = _locate(page_text[head_page - 1:], _text_of(rows[0]))
        last = _locate(page_text[head_page - 1:], _text_of(rows[-1]), tail=True)
        if first is None or last is None:
            continue
        first, last = head_page + first - 1, head_page + last - 1
        if last <= first:
            continue
        for number in range(first + 1, last + 1):
            if header not in page_text[number - 1]:
                issues.append(issue(
                    "table_header_not_repeated",
                    f"The table that starts on page {first} continues on page {number} without its header row.",
                    hint="Keep the header row repeating: thead must stay a table-header-group.",
                ))
                break

    for title in root.iter("h1"):
        text = _normalize(_text_of(title))
        if len(text) < 4:
            continue
        found = _title_lines(doc, text)
        if found is None:
            continue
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
    """Check body text against the printable area, excluding running chrome and the exact watermark."""
    issues: list[dict[str, Any]] = []
    margin = tokens["page"]["margin"]
    left, right = margin["left"] * MM_TO_PT, width_pt - margin["right"] * MM_TO_PT
    top, bottom = margin["top"] * MM_TO_PT, height_pt - margin["bottom"] * MM_TO_PT
    postprocess = render.get("postprocess") or {}
    watermark = str(postprocess.get("watermark") or "")
    watermark_detail = postprocess.get("watermark_detail") or {}
    for number, page in enumerate(doc, start=1):
        section = section_of_page.get(number, {})
        if section.get("role") in ("cover", "fullbleed"):
            continue
        images = page.get_image_info()
        edge_image = any(
            info["bbox"][0] < 6 or info["bbox"][2] > width_pt - 6
            or info["bbox"][1] < 6 or info["bbox"][3] > height_pt - 6
            for info in images
        )
        severity = "warning" if edge_image else "error"
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            if watermark and _is_watermark_block(block, page.rect, watermark, watermark_detail):
                continue
            x0, y0, x1, y1 = block["bbox"]
            text = "".join(str(span.get("text") or "") for line in block.get("lines") or []
                           for span in line.get("spans") or [])
            if not text.strip():
                continue
            header_base = margin["top"] * MM_TO_PT / 2
            footer_base = height_pt - margin["bottom"] * MM_TO_PT / 2
            if y1 <= top - 2 and y0 >= header_base - 14 and y1 <= header_base + 6:
                continue  # running header band
            if y0 >= bottom + 2 and y0 >= footer_base - 14 and y1 <= footer_base + 6:
                continue  # running footer band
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
        margin = tokens["page"]["margin"]
        top, bottom = margin["top"] * MM_TO_PT, height_pt - margin["bottom"] * MM_TO_PT
        ranges = pagemap.section_pages(sections, page_map, pages)
        section_of_page: dict[int, dict[str, Any]] = {}
        for entry in ranges:
            for number in range(entry["start"], entry["end"] + 1):
                section_of_page[number] = entry["section"]

        # -- geometry and emptiness -------------------------------------
        odd_starts = {page_map[s["id"]] for s in sections if s.get("break") == "odd" and s["id"] in page_map}
        for number, page in enumerate(doc, start=1):
            if abs(page.rect.width - width_pt) > 1 or abs(page.rect.height - height_pt) > 1:
                issues.append(issue(
                    "page_size_mismatch",
                    f"Page {number} is {page.rect.width:.1f}×{page.rect.height:.1f}pt, expected "
                    f"{width_pt:.1f}×{height_pt:.1f}pt.", hint="Check theme.json page.format and orientation."))
            text = page.get_text().strip()
            has_images = bool(page.get_images(full=True))
            has_drawings = bool(page.get_drawings())
            if not text and not has_images and not has_drawings:
                if number + 1 not in odd_starts:
                    issues.append(issue("blank_page", f"Page {number} is blank.",
                                        hint="Remove the empty section or fill it."))
            elif len(_normalize(text)) < 15 and not has_images and not has_drawings:
                issues.append(issue("near_empty_page", f"Page {number} carries almost no content."))
            else:
                images = page.get_image_info()
                covered = sum(max(0.0, i["bbox"][2] - i["bbox"][0]) * max(0.0, i["bbox"][3] - i["bbox"][1]) for i in images)
                role = section_of_page.get(number, {}).get("role")
                if images and covered > 0.5 * width_pt * height_pt and not _normalize(text) and role not in ("fullbleed", "cover"):
                    issues.append(issue("image_only_page",
                                        f"Page {number} is image-only; its content is not selectable text."))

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
        page_text = [_normalize(page.get_text()) for page in doc]
        for heading in manifest["headings"]:
            page = page_map.get(heading["id"])
            if page and _normalize(heading["text"]) not in page_text[page - 1]:
                issues.append(issue("heading_text_missing",
                                    f"Heading '{heading['text']}' is not extractable on page {page}.",
                                    section=heading["section"],
                                    hint="The heading may be rendered as an image or clipped."))

        # -- outline -------------------------------------------------------
        actual_outline = [list(row) for row in doc.get_toc()]
        if actual_outline != expected_outline:
            detail = next(
                (f"expected {e} but found {a}" for e, a in zip(expected_outline, actual_outline) if e != a),
                f"expected {len(expected_outline)} entries but found {len(actual_outline)}",
            )
            issues.append(issue("outline_mismatch", f"The bookmark outline differs from the plan: {detail}."))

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
        for number in range(1, pages + 1):
            expected = labels[number - 1] if number - 1 < len(labels) else ""
            if not expected:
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
            issues.append(issue("file_size_large", f"The PDF is {pdf_path.stat().st_size / 1048576:.1f} MB."))

        # -- safe area -----------------------------------------------------
        issues.extend(_safe_area_issues(doc, section_of_page, tokens, width_pt, height_pt, render))

        # -- captions, split blocks and title breaks ---------------------
        issues.extend(_block_issues(doc, page_text, pdf_path.parent / "document.html"))

        # -- suspected widows and orphans ----------------------------------
        for number in range(1, pages):
            previous = _flow_blocks(doc[number - 1], top, bottom)
            following = _flow_blocks(doc[number], top, bottom)
            if not previous or not following:
                continue
            last, first = previous[-1], following[0]
            if abs(last["size"] - first["size"]) > 0.6 or abs(last["x0"] - first["x0"]) > 2:
                continue
            if last["lines"] >= 2 and first["lines"] == 1 and first["y0"] < top + 12:
                issues.append(issue("suspected_widow",
                                    f"Page {number + 1} may start with a paragraph's last line alone.",
                                    hint="Tighten or expand the preceding paragraph, or set section break to none."))
            if last["lines"] == 1 and first["lines"] >= 2 and last["y1"] > bottom - 12:
                issues.append(issue("suspected_orphan",
                                    f"Page {number} may end with a paragraph's first line alone.",
                                    hint="Tighten the paragraph or move the following block."))
    finally:
        doc.close()
    return issues
