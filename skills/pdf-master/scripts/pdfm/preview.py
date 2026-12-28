# -*- coding: utf-8 -*-
"""Page previews and the contact sheet.

Previews are evidence for the human gate and for vision-capable agents: one
PNG per page plus a single contact sheet that shows the whole document at a
glance. Full runs write ``contact_sheet.png``; partial runs write only
``contact_sheet.partial.png`` and never overwrite the full contact sheet.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from . import postprocess
from .errors import fail
from .project import Project

DEFAULT_DPI = 110
PREVIEW_STATE_SCHEMA = "pdf-master-preview-state/1"
PREVIEW_STATE_NAME = "preview_state.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_pages(spec: str | None, total: int) -> list[int] | None:
    """Parse ``1-3,7`` into a sorted page list; ``None`` means every page.

    Raises ``preview_pages_invalid`` when the spec is malformed, blank, has a
    reversed range, or selects no page of a ``total``-page PDF.
    """
    if spec is None:
        return None
    if not spec.strip():
        fail("preview_pages_invalid", "Page selection is empty.",
             hint="Pass a selection such as 1-4,9 or omit --pages to render every page.",
             details={"pages": spec, "total_pages": total})
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                start_text, _, end_text = part.partition("-")
                start, end = int(start_text.strip()), int(end_text.strip())
                if start > end:
                    raise ValueError("reversed page range")
                pages.update(range(start, end + 1))
            else:
                pages.add(int(part))
        except ValueError:
            fail("preview_pages_invalid", f"Invalid page selection segment '{part}'.",
                 hint="Use 1-based page numbers or ascending ranges such as 1-4,9.",
                 details={"pages": spec, "total_pages": total})
    selected = sorted(p for p in pages if 1 <= p <= total)
    if not selected:
        fail("preview_pages_invalid",
             f"Page selection '{spec}' selects no page in a {total}-page PDF.",
             hint=f"Choose 1-based page numbers between 1 and {total}.",
             details={"pages": spec, "total_pages": total})
    return selected


def render_pages(pdf_path: Path, out_dir: Path, dpi: int = DEFAULT_DPI,
                 pages: Iterable[int] | None = None) -> list[Path]:
    """Render selected PDF pages to PNG files and return their paths."""
    import fitz

    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = set(pages) if pages is not None else None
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
    *,
    total_pages: int | None = None,
) -> Path:
    """Compose page thumbnails with page labels into one sheet.

    When ``total_pages`` is given (partial sheets), each label leads with
    ``page / total_pages`` so a single thumbnail never reads as page 3 of 3 of a
    longer document.
    """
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
        label = labels[number - 1] if 0 <= number - 1 < len(labels) else ""
        if total_pages is not None:
            text = f"{number} / {total_pages}"
            if label and label != str(number):
                text = f"{text} · {label}"
            thumbs.append((thumb, text))
        else:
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


def _load_state(path: Path) -> dict[str, Any]:
    """Read prior preview provenance, treating missing/corrupt state as empty."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema") != PREVIEW_STATE_SCHEMA:
        return {}
    return data


def _valid_full_sheet_record(full_sheet: Path, record: Any) -> dict[str, str] | None:
    if not isinstance(record, dict) or not full_sheet.is_file():
        return None
    file_sha = record.get("file_sha256")
    if not isinstance(file_sha, str) or _sha256(full_sheet) != file_sha:
        return None
    draft_sha = record.get("draft_sha256")
    if not isinstance(draft_sha, str):
        return None
    return {"draft_sha256": draft_sha, "file_sha256": file_sha}


def build(project: Project, pdf_path: Path | None = None, dpi: int = DEFAULT_DPI,
          pages: str | None = None, labels: list[str] | None = None,
          output_dir: Path | None = None) -> dict[str, Any]:
    """Render previews for a project PDF and return a receipt.

    Full runs (``pages=None``) write ``contact_sheet.png`` from every page.
    Partial runs (``pages`` given) refresh only the requested ``pages/pNNN.png``
    files and write ``contact_sheet.partial.png``; they never overwrite
    ``contact_sheet.png`` and never delete any file. ``stale_files`` holds bare
    filenames relative to ``pages_dir`` that were not refreshed in this run and
    are known or suspected to come from a different draft; on full runs it lists
    every leftover ``p*.png`` outside the rendered set. Provenance is tracked in
    ``preview_state.json`` inside ``output_dir``. ``contact_sheet`` is the sheet
    composed by this run; ``contact_sheet_current`` reports whether the full
    ``contact_sheet.png`` on disk currently matches ``draft_sha256``.
    """
    import fitz

    pdf_path = pdf_path or project.draft_pdf
    if not pdf_path.is_file():
        fail("draft_missing", f"No PDF to preview at {pdf_path}.", hint="Run pdf_project.py quick-verify first.")
    draft_sha = _sha256(pdf_path)
    with fitz.open(pdf_path) as doc:
        total = doc.page_count
    partial = pages is not None
    selected = parse_pages(pages, total)
    output_dir = output_dir or project.validation / "preview"
    pages_dir = output_dir / "pages"
    images = render_pages(pdf_path, pages_dir, dpi=dpi, pages=selected)
    labels = labels or []

    full_sheet = output_dir / "contact_sheet.png"
    partial_sheet = output_dir / "contact_sheet.partial.png"
    sheet = partial_sheet if partial else full_sheet
    contact_sheet(images, labels, sheet, total_pages=total if partial else None)

    state_path = output_dir / PREVIEW_STATE_NAME
    prev_state = _load_state(state_path)
    prev_sources = prev_state.get("page_sources")
    prev_sources = prev_sources if isinstance(prev_sources, dict) else {}

    current = {path.name for path in images}
    on_disk = sorted(p.name for p in pages_dir.glob("p*.png") if p.is_file())
    page_sources: dict[str, str] = {}
    stale: list[str] = []
    for name in on_disk:
        if name in current:
            page_sources[name] = draft_sha
            continue
        prior_sha = prev_sources.get(name)
        prior_sha = prior_sha if isinstance(prior_sha, str) else None
        if prior_sha is not None:
            page_sources[name] = prior_sha
        if not partial or prior_sha != draft_sha:
            stale.append(name)

    full_record = ({"draft_sha256": draft_sha, "file_sha256": _sha256(full_sheet)}
                   if not partial else _valid_full_sheet_record(full_sheet, prev_state.get("full_sheet")))
    contact_sheet_current = full_record is not None and full_record["draft_sha256"] == draft_sha

    state = {
        "schema": PREVIEW_STATE_SCHEMA,
        "draft_sha256": draft_sha,
        "total_pages": total,
        "partial": partial,
        "rendered_pages": sorted(int(p.stem[1:]) for p in images),
        "page_sources": page_sources,
        "full_sheet": full_record,
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "pdf": project.rel(pdf_path),
        "draft_sha256": draft_sha,
        "dpi": dpi,
        "pages": len(images),
        "total_pages": total,
        "partial": partial,
        "rendered_pages": state["rendered_pages"],
        "files": [p.name for p in images],
        "pages_dir": project.rel(pages_dir),
        "contact_sheet": project.rel(sheet),
        "contact_sheet_bytes": sheet.stat().st_size,
        "partial_contact_sheet": project.rel(partial_sheet) if partial else None,
        "full_contact_sheet": project.rel(full_sheet),
        "contact_sheet_current": contact_sheet_current,
        "stale_files": stale,
    }
