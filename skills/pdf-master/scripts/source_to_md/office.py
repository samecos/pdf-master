# -*- coding: utf-8 -*-
"""Office document backends: XLSX (openpyxl), PPTX (python-pptx) and DOCX.

DOCX conversion needs python-docx, which is an optional dependency: when it is
missing the item is reported as skipped (dependency_missing) with a hint.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Iterable

from .common import (
    CONVERTED,
    SKIPPED,
    Conversion,
    escape_line,
    normalize_markdown,
    pipe_table,
    reading_order,
    render_elements,
)

#: Maximum non-empty rows rendered per worksheet (header included).
MAX_SHEET_ROWS = 5000
#: Hard stop for scanning sparse worksheets with huge trailing row indexes.
MAX_SHEET_SCAN = 200_000
#: Shape row tolerance in EMU (6 pt).
PPTX_ROW_TOLERANCE = 12700 * 6
DOCX_HINT = "python-docx is not installed; run: pip install python-docx"


def _heading_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        # openpyxl hands back date cells as midnight datetimes; keep them date-only.
        if value.time() == time(0, 0) and value.tzinfo is None:
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.15g}"
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return " ".join(part.strip() for part in text.split("\n")).strip()


def convert_xlsx(path: Path) -> Conversion:
    """One `## <sheet name>` section per worksheet; first non-empty row is the header."""
    import openpyxl

    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    warnings: list[str] = []
    sections: list[str] = []
    try:
        for worksheet in workbook.worksheets:
            title = _heading_text(worksheet.title) or f"Sheet{len(sections) + 1}"
            rows: list[list[str]] = []
            truncated = False
            scanned = 0
            for row in worksheet.iter_rows(values_only=True):
                scanned += 1
                if scanned > MAX_SHEET_SCAN:
                    truncated = True
                    break
                cells = [_cell_text(value) for value in (row or ())]
                if not any(cells):
                    continue
                if len(rows) >= MAX_SHEET_ROWS:
                    truncated = True
                    break
                rows.append(cells)
            if truncated:
                warnings.append(f"sheet '{title}' truncated at {MAX_SHEET_ROWS} rows")
            width = max((len(row) for row in rows), default=0)
            while width > 0 and all(len(row) < width or not row[width - 1] for row in rows):
                width -= 1
            table = pipe_table([(row + [""] * width)[:width] for row in rows]) if width else ""
            body = table if table else "_(empty sheet)_"
            sections.append(f"## {title}\n\n{body}")
    finally:
        workbook.close()
    markdown = normalize_markdown("\n\n".join(sections))
    return Conversion(status=CONVERTED, markdown=markdown, pages=len(sections), warnings=warnings)


def _iter_shapes(shapes: Iterable[Any]) -> Iterable[Any]:
    for shape in shapes:
        shape_type = getattr(shape, "shape_type", None)
        if shape_type is not None and int(shape_type) == 6 and hasattr(shape, "shapes"):  # group
            yield from _iter_shapes(shape.shapes)
        else:
            yield shape


def _slide_notes(slide: Any) -> str:
    try:
        if not slide.has_notes_slide:
            return ""
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            return ""
        lines = [escape_line(" ".join(str(paragraph.text).split())) for paragraph in frame.paragraphs]
        return "\n\n".join(line for line in lines if line)
    except Exception:  # noqa: BLE001 - notes are best effort
        return ""


def _shape_bbox(shape: Any) -> tuple[float, float, float, float]:
    left = float(getattr(shape, "left", 0) or 0)
    top = float(getattr(shape, "top", 0) or 0)
    width = float(getattr(shape, "width", 0) or 0)
    height = float(getattr(shape, "height", 0) or 0)
    return (left, top, left + width, top + height)


def convert_pptx(path: Path) -> Conversion:
    """One `## Slide N — <title>` section per slide; notes follow an <!-- notes --> marker."""
    from pptx import Presentation

    presentation = Presentation(str(path))
    warnings: list[str] = []
    sections: list[str] = []
    slides = list(presentation.slides)
    for index, slide in enumerate(slides, 1):
        title_shape = slide.shapes.title
        title = ""
        title_id: int | None = None
        if title_shape is not None:
            title_id = title_shape.shape_id
            try:
                title = _heading_text(title_shape.text_frame.text)
            except Exception:  # noqa: BLE001
                title = ""
        heading = f"## Slide {index} — {title}" if title else f"## Slide {index}"
        blocks: list[dict[str, Any]] = []
        for shape in _iter_shapes(slide.shapes):
            if title_id is not None and shape.shape_id == title_id:
                continue
            bbox = _shape_bbox(shape)
            if getattr(shape, "has_table", False):
                try:
                    rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"slide {index}: table skipped ({exc})")
                    rows = []
                table = pipe_table(rows)
                if table:
                    blocks.append({"kind": "raw", "text": table, "bbox": bbox})
                continue
            if getattr(shape, "has_text_frame", False):
                lines: list[str] = []
                try:
                    paragraphs = list(shape.text_frame.paragraphs)
                except Exception:  # noqa: BLE001
                    paragraphs = []
                for paragraph in paragraphs:
                    text = _heading_text(paragraph.text)
                    if not text:
                        continue
                    level = max(0, min(int(getattr(paragraph, "level", 0) or 0), 4))
                    lines.append("  " * level + "- " + escape_line(text))
                if lines:
                    blocks.append({"kind": "raw", "text": "\n".join(lines), "bbox": bbox})
        parts = [heading]
        body = render_elements(reading_order(blocks, PPTX_ROW_TOLERANCE))
        if body:
            parts.append(body)
        notes = _slide_notes(slide)
        if notes:
            parts.append("<!-- notes -->\n\n" + notes)
        sections.append("\n\n".join(parts))
    markdown = normalize_markdown("\n\n".join(sections))
    return Conversion(status=CONVERTED, markdown=markdown, pages=len(slides), warnings=warnings)


def _docx_paragraph(paragraph: Any) -> dict[str, Any]:
    text = _heading_text(paragraph.text)
    if not text:
        return {}
    style = ""
    try:
        style = str(paragraph.style.name or "") if paragraph.style is not None else ""
    except Exception:  # noqa: BLE001
        style = ""
    lowered = style.lower()
    match = re.match(r"heading\s*(\d+)", lowered)
    if match:
        return {"kind": "heading", "level": max(1, min(6, int(match.group(1)))), "text": text}
    if lowered == "title":
        return {"kind": "heading", "level": 1, "text": text}
    if "list" in lowered:
        prefix = "1." if "number" in lowered else "-"
        return {"kind": "item", "prefix": prefix, "text": text}
    return {"kind": "para", "text": text}


def _docx_table(table: Any) -> dict[str, Any]:
    rows = [[cell.text for cell in row.cells] for row in table.rows]
    markdown = pipe_table(rows)
    return {"kind": "raw", "text": markdown} if markdown else {}


def convert_docx(path: Path) -> Conversion:
    """Convert DOCX when python-docx is installed; otherwise report skipped."""
    try:
        import docx  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - optional dependency
        return Conversion(status=SKIPPED, reason="dependency_missing", warnings=[DOCX_HINT])

    document = docx.Document(str(path))
    elements: list[dict[str, Any]] = []
    try:
        blocks: Iterable[Any] = document.iter_inner_content()
    except AttributeError:  # python-docx < 1.1
        blocks = [*document.paragraphs, *document.tables]
    for block in blocks:
        element = _docx_table(block) if hasattr(block, "rows") else _docx_paragraph(block)
        if element:
            elements.append(element)
    markdown = normalize_markdown(render_elements(elements))
    return Conversion(status=CONVERTED, markdown=markdown)
