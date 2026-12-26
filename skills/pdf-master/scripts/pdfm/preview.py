# -*- coding: utf-8 -*-
"""Page previews and the contact sheet.

Previews are evidence for the human gate and for vision-capable agents: one
PNG per page plus a single contact sheet that shows the whole document at a
glance.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from . import postprocess
from .project import Project

DEFAULT_DPI = 110


def parse_pages(spec: str | None, total: int) -> list[int] | None:
    """Parse ``1-3,7`` into a sorted page list; ``None`` means every page."""
    if not spec:
        return None
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, _, end = part.partition("-")
            pages.update(range(int(start), int(end) + 1))
        else:
            pages.add(int(part))
    return sorted(p for p in pages if 1 <= p <= total)


def render_pages(pdf_path: Path, out_dir: Path, dpi: int = DEFAULT_DPI,
                 pages: Iterable[int] | None = None) -> list[Path]:
    """Render selected PDF pages to PNG files and return their paths."""
    import fitz

    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = set(pages) if pages else None
    written: list[Path] = []
    doc = fitz.open(pdf_path)
    try:
        for index in range(doc.page_count):
            number = index + 1
            if wanted is not None and number not in wanted:
                continue
            target = out_dir / f"p{number:03d}.png"
            doc[index].get_pixmap(dpi=dpi).save(str(target))
            written.append(target)
    finally:
        doc.close()
    return written


def _label_font(size: int) -> Any:
    from PIL import ImageFont

    for family in ("DengXian", "Microsoft YaHei", "Arial"):
        path = postprocess.resolve_font_file(family)
        if path is not None:
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:  # noqa: BLE001 - fall through to the default font
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - very old Pillow
        return ImageFont.load_default()


def contact_sheet(
    images: list[Path],
    labels: list[str],
    out_path: Path,
    columns: int = 4,
    thumb_width: int = 300,
    padding: int = 18,
) -> Path:
    """Compose page thumbnails with page labels into one sheet."""
    from PIL import Image, ImageDraw

    if not images:
        raise ValueError("no preview images to compose")
    font = _label_font(15)
    thumbs: list[tuple[Any, str]] = []
    for index, path in enumerate(images):
        with Image.open(path) as source:
            thumb = source.convert("RGB")
        ratio = thumb_width / thumb.width
        thumb = thumb.resize((thumb_width, max(1, int(thumb.height * ratio))), Image.LANCZOS)
        number = int(path.stem[1:]) if path.stem[1:].isdigit() else index + 1
        label = labels[number - 1] if number - 1 < len(labels) else ""
        thumbs.append((thumb, f"{number}" + (f" · {label}" if label else "")))
    columns = max(1, min(columns, len(thumbs)))
    rows = (len(thumbs) + columns - 1) // columns
    cell_h = max(t.height for t, _ in thumbs) + padding + 24
    sheet_w = columns * thumb_width + (columns + 1) * padding
    sheet_h = rows * cell_h + padding
    sheet = Image.new("RGB", (sheet_w, sheet_h), "#e9ebee")
    draw = ImageDraw.Draw(sheet)
    for index, (thumb, label) in enumerate(thumbs):
        column, row = index % columns, index // columns
        x = padding + column * (thumb_width + padding)
        y = padding + row * cell_h
        sheet.paste(thumb, (x, y))
        draw.rectangle((x - 1, y - 1, x + thumb.width, y + thumb.height), outline="#b9bec6")
        draw.text((x + 4, y + thumb.height + 4), label, fill="#30343a", font=font)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def build(project: Project, pdf_path: Path | None = None, dpi: int = DEFAULT_DPI,
          pages: str | None = None, labels: list[str] | None = None,
          output_dir: Path | None = None) -> dict[str, Any]:
    """Render previews for a project draft and return a receipt."""
    import fitz

    pdf_path = pdf_path or project.draft_pdf
    if not pdf_path.is_file():
        from .errors import fail

        fail("draft_missing", f"No PDF to preview at {pdf_path}.", hint="Run pdf_project.py quick-verify first.")
    with fitz.open(pdf_path) as doc:
        total = doc.page_count
    selected = parse_pages(pages, total)
    output_dir = output_dir or project.validation / "preview"
    pages_dir = output_dir / "pages"
    images = render_pages(pdf_path, pages_dir, dpi=dpi, pages=selected)
    sheet = output_dir / "contact_sheet.png"
    contact_sheet(images, labels or [], sheet)
    current = {path.name for path in images}
    stale = sorted(p.name for p in pages_dir.glob("p*.png") if p.name not in current) if pages is None else []
    return {
        "pdf": project.rel(pdf_path),
        "dpi": dpi,
        "pages": len(images),
        "files": [p.name for p in images],
        "pages_dir": project.rel(pages_dir),
        "contact_sheet": project.rel(sheet),
        "contact_sheet_bytes": sheet.stat().st_size,
        "stale_files": stale,
    }
