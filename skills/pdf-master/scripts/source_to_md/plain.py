# -*- coding: utf-8 -*-
"""Plain-text backends: TXT/MD copy, CSV/TSV pipe tables and image copy."""

from __future__ import annotations

import codecs
import csv
import io
import shutil
from pathlib import Path

from .common import COPIED, CONVERTED, Conversion, normalize_markdown, pipe_table

TEXT_SUFFIXES = (".txt", ".md", ".markdown")
TABLE_SUFFIXES = (".csv", ".tsv")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
VISION_NOTE = (
    "Image source copied without text extraction; a vision-capable host is required to read it."
)


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Decode text bytes with normalised UTF-8 semantics and LF line endings."""
    if data.startswith(codecs.BOM_UTF8):
        return _lf(data.decode("utf-8-sig", errors="replace")), "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return _lf(data.decode("utf-16", errors="replace")), "utf-16"
    for encoding in ("utf-8", "gb18030"):
        try:
            return _lf(data.decode(encoding)), encoding
        except UnicodeDecodeError:
            continue
    return _lf(data.decode("latin-1")), "latin-1"


def _lf(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text[1:] if text.startswith("\ufeff") else text


def convert_text(path: Path) -> Conversion:
    """TXT/MD: copy with normalised UTF-8 (BOM stripped, LF line endings)."""
    text, _encoding = decode_bytes(path.read_bytes())
    return Conversion(status=CONVERTED, markdown=text)


def convert_table(path: Path, delimiter: str) -> Conversion:
    """CSV/TSV: render as a GitHub pipe table (first row is the header)."""
    text, _encoding = decode_bytes(path.read_bytes())
    warnings: list[str] = []
    rows: list[list[str]] = []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        for row in reader:
            if any(str(cell).strip() for cell in row):
                rows.append(row)
    except csv.Error as exc:
        warnings.append(f"CSV parse stopped early: {exc}")
    if not rows:
        warnings.append("table is empty")
    elif len(rows) == 1:
        warnings.append("table has no data rows")
    markdown = normalize_markdown(pipe_table(rows))
    return Conversion(status=CONVERTED, markdown=markdown, warnings=warnings)


def copy_image(source: Path, target: Path) -> Conversion:
    """Copy an image beside its Markdown outputs; text extraction is not possible."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)
    return Conversion(
        status=COPIED,
        images=1,
        manifest=True,
        manifest_extra={"copied_file": str(target), "requires_vision": True, "note": VISION_NOTE},
    )
