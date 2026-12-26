# -*- coding: utf-8 -*-
"""PDF -> Markdown backend built on PyMuPDF.

Reading order: text blocks are sorted top-to-bottom, then left-to-right with a
row tolerance derived from the median line height. Headings come from font size
relative to the character-weighted median body size, list items from leading
bullets/numbering, tables from `page.find_tables()`, and embedded images larger
than 100x100 px are extracted into the assets directory.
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


def heading_level(size: float, body_size: float) -> int:
    """Map a font size to a heading level relative to the document body size."""
    if size <= 0 or body_size <= 0:
        return 0
    ratio = size / body_size
    if ratio >= 1.6:
        return 1
    if ratio >= 1.3:
        return 2
    if ratio >= 1.15:
        return 3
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


def _overlap(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    x0, y0 = max(first[0], second[0]), max(first[1], second[1])
    x1, y1 = min(first[2], second[2]), min(first[3], second[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _inside_ratio(bbox: tuple[float, ...], container: tuple[float, ...]) -> float:
    area = max(1e-6, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
    return _overlap(bbox, container) / area


def _page_tables(page: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Find tables and render them as pipe tables. PyMuPDF's one-time advisory
    message is captured so stdout stays clean for the JSON receipt."""
    tables: list[dict[str, Any]] = []
    warnings: list[str] = []
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink):
            finder = page.find_tables()
            raw_tables = list(finder.tables)
    except Exception as exc:  # noqa: BLE001 - table detection is best effort
        return tables, [f"table detection failed: {type(exc).__name__}: {exc}"]
    for table in raw_tables:
        try:
            rows = table.extract()
            markdown = pipe_table([[(cell if cell is not None else "") for cell in row] for row in rows])
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"table at {tuple(round(v, 1) for v in table.bbox)} could not be read: {exc}")
            continue
        if markdown:
            tables.append({"bbox": tuple(float(v) for v in table.bbox), "md": markdown})
    return tables, warnings


def _classify_block(block: dict[str, Any], body_size: float) -> list[dict[str, Any]]:
    """Split one text block into heading / paragraph / list-item elements."""
    elements: list[dict[str, Any]] = []
    block_bbox = block["bbox"]
    paragraph: list[str] = []
    heading: dict[str, Any] | None = None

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
        level = heading_level(line["size"], body_size)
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
        if overlap / image_width < 0.2:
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
        page_infos: list[dict[str, Any]] = []
        size_pairs: list[tuple[float, int]] = []
        for page in document:
            blocks = page.get_text("dict").get("blocks", [])
            text_blocks: list[dict[str, Any]] = []
            for block in blocks:
                if block.get("type") != 0:
                    continue
                lines: list[dict[str, Any]] = []
                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    pairs = [
                        (float(span.get("size", 0.0)), len(str(span.get("text", "")).strip()))
                        for span in spans
                        if str(span.get("text", "")).strip()
                    ]
                    if not pairs:
                        continue
                    text = "".join(str(span.get("text", "")) for span in spans).strip()
                    if not text:
                        continue
                    size_pairs.extend(pairs)
                    lines.append(
                        {
                            "text": text,
                            "size": _dominant_size(pairs),
                            "bbox": tuple(float(v) for v in line.get("bbox", (0.0, 0.0, 0.0, 0.0))),
                        }
                    )
                if lines:
                    text_blocks.append(
                        {"bbox": tuple(float(v) for v in block.get("bbox", (0.0, 0.0, 0.0, 0.0))), "lines": lines}
                    )
            tables, table_warnings = _page_tables(page)
            try:
                images = list(page.get_image_info(xrefs=True) or [])
            except Exception as exc:  # noqa: BLE001
                images = []
                table_warnings.append(f"image listing failed: {exc}")
            page_infos.append({"blocks": text_blocks, "tables": tables, "images": images, "warnings": table_warnings})
        body_size = _dominant_size(size_pairs)

        extracted: dict[int, dict[str, Any]] = {}
        assets: list[dict[str, Any]] = []
        warnings: list[str] = []
        pages_without_text: list[int] = []
        page_sections: list[str] = []
        for page_number, info in enumerate(page_infos, 1):
            warnings.extend(info["warnings"])
            elements: list[dict[str, Any]] = []
            text_parts: list[str] = []
            for text_block in info["blocks"]:
                bbox = text_block["bbox"]
                if any(_inside_ratio(bbox, table["bbox"]) >= 0.5 for table in info["tables"]):
                    continue  # cell text; the pipe table carries it instead
                elements.extend(_classify_block(text_block, body_size))
                text_parts.extend(line["text"] for line in text_block["lines"])
            for table in info["tables"]:
                elements.append({"kind": "raw", "text": table["md"], "bbox": table["bbox"]})
            for image in info["images"]:
                width = int(image.get("width") or 0)
                height = int(image.get("height") or 0)
                if width <= MIN_IMAGE_SIDE or height <= MIN_IMAGE_SIDE:
                    continue
                xref = int(image.get("xref") or 0)
                bbox = tuple(float(v) for v in (image.get("bbox") or (0.0, 0.0, 0.0, 0.0)))
                if xref <= 0:
                    warnings.append(f"page {page_number}: inline image skipped (no extractable object)")
                    continue
                if xref not in extracted:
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
                    name = f"image_{len(assets) + 1}.{ext}"
                    (assets_dir / name).write_bytes(blob)
                    caption, context = _image_surroundings(info["blocks"], bbox)
                    entry = {
                        "file": name,
                        "index": len(assets) + 1,
                        "page": page_number,
                        "source_page": page_number,
                        "width": width,
                        "height": height,
                        "xref": xref,
                        "caption": caption,
                        "context": context,
                        "bbox": [round(float(v), 1) for v in bbox],
                    }
                    extracted[xref] = entry
                    assets.append(entry)
                entry = extracted[xref]
                alt = f"image {entry['index']} (page {page_number})"
                elements.append(
                    {"kind": "raw", "bbox": bbox, "text": f"![{alt}]({assets_ref}/{entry['file']})"}
                )
            has_text = bool("".join(text_parts).strip()) or any(t["md"].strip() for t in info["tables"])
            if not has_text:
                pages_without_text.append(page_number)
                warnings.append(f"page {page_number}: no extractable text (scanned or vector-only page)")
            ordered = reading_order(elements, _row_tolerance(info["blocks"]))
            body = render_elements(ordered)
            page_sections.append(f"<!-- page {page_number} -->\n\n{body}".rstrip())
        markdown = normalize_markdown("\n\n".join(section for section in page_sections if section.strip()))
        manifest_assets = [
            {"file": a["file"], "page": a["page"], "source_page": a.get("source_page", a["page"]),
             "width": a["width"], "height": a["height"], "xref": a["xref"],
             "caption": a.get("caption", ""), "context": a.get("context", ""), "bbox": a.get("bbox")}
            for a in assets
        ]
        return Conversion(
            status=CONVERTED,
            markdown=markdown,
            pages=page_count,
            images=len(assets),
            warnings=warnings,
            assets=manifest_assets,
            manifest=True,
            manifest_extra={"pages_without_text": pages_without_text},
        )
    finally:
        document.close()
