#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-preserving edits for existing PDFs (the "edit native PDF" profile).

    python pdf_edit.py info <input.pdf> [--json]
    python pdf_edit.py metadata <input.pdf> -o OUT.pdf [--title T] [--author A] [--subject S]
                            [--keywords K] [--creator C] [--lang zh-CN] [--force] [--json]
    python pdf_edit.py outline <input.pdf> (--toc TOC.json | --auto) -o OUT.pdf [--force] [--json]
    python pdf_edit.py page-numbers <input.pdf> -o OUT.pdf [--pattern "第 {page} 页 / 共 {pages} 页"]
                            [--position footer-center|footer-right|header-center]
                            [--font FAMILY | --font-file PATH] [--size 9] [--skip 1,2] [--start 1]
    python pdf_edit.py watermark <input.pdf> -o OUT.pdf --text T [--size 64] [--opacity 0.14]
                            [--angle 45] [--font FAMILY | --font-file PATH] [--color "#808080"]
    python pdf_edit.py merge <input.pdf> <input2.pdf> [input3.pdf ...] -o OUT.pdf [--force]
    python pdf_edit.py split <input.pdf> -o OUTDIR [--ranges 1-3,4-6 | --every N] [--force]
    python pdf_edit.py extract <input.pdf> --pages 2-5 -o OUT.pdf [--force]
    python pdf_edit.py delete <input.pdf> --pages 2-5 -o OUT.pdf [--force]
    python pdf_edit.py reorder <input.pdf> --order 3,1,2 -o OUT.pdf [--force]
    python pdf_edit.py rotate <input.pdf> --pages 1-3 --angle 90 -o OUT.pdf [--force]
    python pdf_edit.py redact <input.pdf> --search TEXT [--regex] [--pages 1-9] [--dry-run] -o OUT.pdf
    python pdf_edit.py encrypt <input.pdf> -o OUT.pdf [--permissions print,copy,...] [--force]
    python pdf_edit.py decrypt <input.pdf> -o OUT.pdf [--force]
    python pdf_edit.py labels <input.pdf> --ranges "1-2:r,3-:D" -o OUT.pdf [--force]

The tool edits existing PDFs with PyMuPDF: pages are copied or annotated, never
re-rendered, images are never resampled and annotations are never flattened
(only ``redact`` applies its own redaction marks). Every writing command
requires ``-o`` and refuses to overwrite its input or an existing file unless
``--force`` is given. Passwords for ``encrypt`` / ``decrypt`` come only from the
environment variables ``PDF_MASTER_OWNER_PASSWORD`` and
``PDF_MASTER_USER_PASSWORD``; they are never accepted on the command line and
never printed. Every command accepts ``--json`` for a JSON receipt on stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import string
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fitz  # noqa: E402

from pdfm import cli, postprocess, project as project_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, EXIT_OK, PdfmError, fail  # noqa: E402
from pdfm.paths import posix  # noqa: E402

TOOL = "pdf_edit.py"
ENV_OWNER = "PDF_MASTER_OWNER_PASSWORD"
ENV_USER = "PDF_MASTER_USER_PASSWORD"
META_KEYS = ("title", "author", "subject", "keywords", "creator", "producer",
             "creationDate", "modDate", "trapped")
META_FIELDS = ("title", "author", "subject", "keywords", "creator")
DEFAULT_PAGE_PATTERN = "第 {page} 页 / 共 {pages} 页"
DEFAULT_FONT = "DengXian"
DEFAULT_PERMISSIONS = "print,accessibility"
DEFAULT_WATERMARK_COLOR = "#808080"
LABEL_STYLES = ("r", "R", "D", "A", "a")
MAX_AUTO_OUTLINE = 500
MAX_REPORTED_MATCHES = 500
OUTLINE_TITLE_MAX = 200
PAGE_MARGIN_X = 36.0
PAGE_MARGIN_Y = 24.0
LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*$")
ASCII_PREFIX_RE = re.compile(r"^[\x20-\x7e]*$")
PAGE_TOKEN_RE = re.compile(r"^(\d+)(?:\s*-\s*(\d*))?$")


# -- small helpers ------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique(items: Iterable[Any]) -> list[Any]:
    seen: set[Any] = set()
    out: list[Any] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def _needs_cjk(text: str) -> bool:
    return any(ord(ch) > 0x2E7F for ch in text)


def _parse_hex_color(value: str) -> tuple[float, float, float]:
    text = (value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        fail("invalid_argument", f"Invalid color '{value}'.", hint="Pass a 6-digit hex color such as #808080.")
    return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _join_fragments(parts: list[str]) -> str:
    """Join text fragments: no space after a trailing dash and between CJK runs."""
    result = ""
    for raw in parts:
        piece = raw.strip()
        if not piece:
            continue
        if not result:
            result = piece
            continue
        if result.endswith(("-", "–", "—", "/")):
            result += piece
        elif ord(result[-1]) > 0x2E7F or ord(piece[0]) > 0x2E7F:
            result += piece
        else:
            result += " " + piece
    return result


# -- opening and inspecting PDFs ---------------------------------------------

def _require_pdf(raw: str | None, label: str = "Input") -> Path:
    if not raw:
        fail("missing_input", f"{label} PDF path is required.")
    path = Path(str(raw)).expanduser()
    if not path.exists():
        fail("input_not_found", f"{label} PDF does not exist: {path}", hint="Check the path and retry.")
    if not path.is_file():
        fail("input_not_found", f"{label} path is not a file: {path}", hint="Pass a PDF file, not a directory.")
    return path


def _open_raw(path: Path) -> Any:
    try:
        doc = fitz.open(str(path))
    except Exception as exc:  # noqa: BLE001 - normalize library failures
        fail("pdf_invalid", f"Cannot open {path.name}: {type(exc).__name__}: {str(exc)[:160]}",
             hint="Check that the file is a readable PDF.")
    if not doc.is_pdf:
        doc.close()
        fail("pdf_invalid", f"{path.name} is not a PDF document.", hint="Pass a PDF file.")
    return doc


def _open_pdf(path: Path, *, allow_encrypted: bool = False) -> Any:
    """Open an editable input. Encrypted inputs must be decrypted first."""
    doc = _open_raw(path)
    if doc.needs_pass:
        doc.close()
        fail("pdf_encrypted", f"{path.name} is encrypted and needs a password.",
             hint="Run pdf_edit.py decrypt -o plain.pdf first; passwords come from "
                  "PDF_MASTER_OWNER_PASSWORD / PDF_MASTER_USER_PASSWORD.")
    if _is_encrypted(doc) and not allow_encrypted:
        doc.close()
        fail("pdf_encrypted", f"{path.name} is encrypted.",
             hint="Run pdf_edit.py decrypt -o plain.pdf first; passwords come from "
                  "PDF_MASTER_OWNER_PASSWORD / PDF_MASTER_USER_PASSWORD.")
    if doc.page_count < 1:
        doc.close()
        fail("pdf_empty", f"{path.name} contains no pages.", exit_code=EXIT_CHECK_FAILED)
    return doc


def _is_encrypted(doc: Any) -> bool:
    """True when the trailer carries /Encrypt.

    fitz' ``is_encrypted`` is False for files whose user password is empty even
    though they are still encrypted, so the trailer key is authoritative.
    """
    try:
        kind, value = doc.xref_get_key(-1, "Encrypt")
        if kind not in ("null", "") and value not in ("null", ""):
            return True
    except Exception:  # noqa: BLE001 - malformed trailer
        pass
    return bool(getattr(doc, "is_encrypted", False))


def _is_tagged(doc: Any) -> bool:
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")
    except Exception:  # noqa: BLE001
        return False
    return kind not in ("null", "") and value not in ("null", "")


def _get_lang(doc: Any) -> str | None:
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "Lang")
    except Exception:  # noqa: BLE001
        return None
    return value if kind == "string" and value else None


def _doc_stats(doc: Any) -> dict[str, Any]:
    links = 0
    for page in doc:
        links += len(page.get_links())
    try:
        outline = len(doc.get_toc())
    except Exception:  # noqa: BLE001 - malformed outlines count as empty
        outline = 0
    return {"tagged": _is_tagged(doc), "links": links, "outline": outline}


def _copy_metadata(src: Any, dst: Any) -> dict[str, str]:
    meta = src.metadata or {}
    clean = {key: str(meta.get(key) or "") for key in META_KEYS}
    try:
        dst.set_metadata(clean)
    except Exception:  # noqa: BLE001 - metadata is best effort on rebuilt documents
        pass
    return clean


def _copy_lang(src: Any, dst: Any) -> str | None:
    value = _get_lang(src)
    if value and LANG_RE.match(value):
        try:
            dst.xref_set_key(dst.pdf_catalog(), "Lang", f"({value})")
            return value
        except Exception:  # noqa: BLE001
            return None
    return None


def _preservation_notes(before: dict[str, Any], after: dict[str, Any], *,
                        labels_reset: bool = False, source_had_labels: bool = False) -> list[str]:
    notes: list[str] = []
    if before.get("tagged") and not after.get("tagged"):
        notes.append("structure tree (tagged PDF) is not carried into the rebuilt document")
    if labels_reset and source_had_labels:
        notes.append("page labels were reset because pages were rebuilt")
    return notes


# -- output guards and receipts ----------------------------------------------

def _prepare_output(output: str | None, inputs: list[Path], force: bool) -> Path:
    if not output:
        fail("missing_output", "This command writes a PDF and requires -o OUTPUT.pdf.",
             hint="Pass -o OUTPUT.pdf; pdf_edit never modifies the input in place.")
    out = Path(str(output)).expanduser()
    if out.suffix.lower() != ".pdf":
        fail("invalid_output", f"Output path must end with .pdf: {out}", hint="Pass -o OUTPUT.pdf.")
    if out.exists() and out.is_dir():
        fail("invalid_output", f"Output path is a directory: {out}", hint="Pass a file path with -o OUTPUT.pdf.")
    for src in inputs:
        if _same_path(out, src):
            fail("output_is_input", f"Refusing to overwrite the input file: {out}",
                 hint="Choose a different -o path; pdf_edit never modifies its input in place.")
    if out.exists() and not force:
        fail("output_exists", f"Output already exists: {out}",
             hint="Pass --force to overwrite it, or choose another -o path.")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _save_doc(doc: Any, out_path: Path, **extra: Any) -> None:
    options: dict[str, Any] = {"garbage": 4, "deflate": True}
    options.update(extra)
    try:
        doc.save(str(out_path), **options)
    except Exception as exc:  # noqa: BLE001 - normalize library failures
        fail("save_failed", f"Could not write {out_path.name}: {type(exc).__name__}: {str(exc)[:160]}",
             hint="Check that the output path is writable and not open in another program.")


def _receipt(command: str, input_path: Path, output: str | Path | None, before: dict[str, Any],
             after: dict[str, Any], pages: int, sha: str, details: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "command": command,
        "input": posix(input_path),
        "output": posix(output) if output is not None else None,
        "pages": int(pages),
        "sha256": sha,
        "preserved": {
            "tagged": bool(after["tagged"]),
            "links_before": int(before["links"]),
            "links_after": int(after["links"]),
            "outline_before": int(before["outline"]),
            "outline_after": int(after["outline"]),
        },
        "details": details,
    }


# -- page selections and outlines --------------------------------------------

def parse_pages(spec: str | None, page_count: int, *, allow_open_end: bool = False) -> list[int]:
    """Expand '1-3,5,8-' into 1-based page numbers, in the order written."""
    if spec is None or not str(spec).strip():
        fail("missing_option", "A page selection is required.",
             hint=f"Use 1-based pages or ranges within 1-{page_count}, e.g. --pages 1-3,5.")
    pages: list[int] = []
    for raw in str(spec).split(","):
        token = raw.strip()
        if not token:
            continue
        match = PAGE_TOKEN_RE.match(token)
        if not match:
            fail("invalid_page_range", f"Invalid page specification '{token}'.",
                 hint=f"Use 1-based pages or ranges within 1-{page_count}, e.g. 1-3,5.")
        start = int(match.group(1))
        if match.group(2) is None:
            end = start
        elif match.group(2) == "":
            if not allow_open_end:
                fail("invalid_page_range", f"Open-ended range '{token}' is not allowed here.",
                     hint=f"Write an explicit end page within 1-{page_count}, e.g. {start}-{page_count}.")
            end = page_count
        else:
            end = int(match.group(2))
        if start < 1 or end > page_count or start > end:
            fail("invalid_page_range", f"Page range '{token}' is outside 1-{page_count} or reversed.",
                 hint=f"Pages are 1-based; use values within 1-{page_count} with start <= end.")
        pages.extend(range(start, end + 1))
    if not pages:
        fail("missing_option", "A page selection is required.",
             hint=f"Use 1-based pages or ranges within 1-{page_count}, e.g. --pages 1-3,5.")
    return pages


def parse_split_ranges(spec: str, page_count: int) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for raw in str(spec).split(","):
        token = raw.strip()
        if not token:
            continue
        match = PAGE_TOKEN_RE.match(token)
        if not match or match.group(2) == "":
            fail("invalid_page_range", f"Invalid split range '{token}'.",
                 hint=f"Use pages or ranges within 1-{page_count}, e.g. --ranges 1-3,4-6.")
        start = int(match.group(1))
        end = start if match.group(2) is None else int(match.group(2))
        if start < 1 or end > page_count or start > end:
            fail("invalid_page_range", f"Split range '{token}' is outside 1-{page_count} or reversed.",
                 hint=f"Pages are 1-based within 1-{page_count}.")
        ranges.append((start, end))
    if not ranges:
        fail("missing_option", "--ranges is empty.", hint="Example: --ranges 1-3,4-6")
    return ranges


def _parse_order(spec: str | None, page_count: int) -> list[int]:
    if not spec or not str(spec).strip():
        fail("missing_option", "reorder needs --order, e.g. --order 3,1,2.",
             hint=f"List every page 1-{page_count} exactly once.")
    order: list[int] = []
    for raw in str(spec).split(","):
        token = raw.strip()
        if not re.fullmatch(r"\d+", token):
            fail("invalid_order", f"Invalid page number '{token}' in --order.",
                 hint=f"List every page 1-{page_count} exactly once, e.g. 3,1,2.")
        order.append(int(token))
    if sorted(order) != list(range(1, page_count + 1)):
        example = ",".join(str(i) for i in list(range(2, page_count + 1)) + [1])
        fail("invalid_order", f"--order must list every page 1-{page_count} exactly once; got '{spec}'.",
             hint=f"Example for {page_count} pages: --order {example}")
    return order


def _normalize_toc_levels(entries: Iterable[Iterable[Any]]) -> list[list[Any]]:
    """Clamp outline levels: first entry level 1, no level skipped."""
    out: list[list[Any]] = []
    previous = 0
    for entry in entries:
        row = (list(entry) + [1, "", -1])[:3]
        level = max(1, int(row[0]))
        level = 1 if not out else min(level, previous + 1)
        out.append([level, str(row[1]), int(row[2])])
        previous = level
    return out


def _remap_outline(entries: list[list[Any]], mapper: Callable[[int], int | None]) -> list[list[Any]]:
    """Keep entries whose page still exists, remapped to the new 1-based page."""
    kept: list[list[Any]] = []
    for entry in entries:
        row = (list(entry) + [1, "", -1])[:3]
        level, title, page = int(row[0]), str(row[1]), int(row[2])
        if page < 1:
            kept.append([level, title, -1])
            continue
        new_page = mapper(page)
        if new_page is not None:
            kept.append([level, title, new_page])
    if not any(int(item[2]) >= 1 for item in kept):
        return []
    return _normalize_toc_levels(kept)


def _load_toc(path_str: str | None, page_count: int) -> list[list[Any]]:
    if not path_str:
        fail("missing_option", "outline needs --toc TOC.json or --auto.",
             hint='TOC.json is [{"level": 1, "title": "...", "page": 3}, ...] with 1-based pages.')
    path = Path(path_str).expanduser()
    if not path.is_file():
        fail("toc_not_found", f"TOC file does not exist: {path}",
             hint='Pass a JSON list like [{"level": 1, "title": "Intro", "page": 1}].')
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        fail("invalid_toc", f"TOC file is not valid JSON: {str(exc)[:160]}",
             hint="Use UTF-8 JSON: a list of objects with level, title and page.")
    if not isinstance(raw, list) or not raw:
        fail("invalid_toc", "TOC file must contain a non-empty JSON list.",
             hint='Example: [{"level": 1, "title": "Intro", "page": 1}].')
    entries: list[list[Any]] = []
    previous = 0
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            fail("invalid_toc", f"Entry {index} is not an object.",
                 hint='Each entry is {"level": int, "title": str, "page": int}.', details={"index": index})
        level, title, page = item.get("level"), item.get("title"), item.get("page")
        if isinstance(level, bool) or not isinstance(level, int) or level < 1:
            fail("invalid_toc", f"Entry {index} has an invalid level ({level!r}); levels start at 1.",
                 details={"index": index})
        if not isinstance(title, str) or not title.strip():
            fail("invalid_toc", f"Entry {index} needs a non-empty string title.", details={"index": index})
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= page_count:
            fail("invalid_toc", f"Entry {index} page ({page!r}) must be a 1-based page within 1-{page_count}.",
                 details={"index": index})
        allowed = 1 if index == 0 else previous + 1
        if level > allowed:
            fail("invalid_toc",
                 f"Entry {index} jumps from level {previous if index else 0} to level {level}; a level may skip at most one.",
                 hint="Start at level 1 and increase levels one step at a time.", details={"index": index})
        entries.append([level, title.strip(), page])
        previous = level
    return entries


def _auto_outline(doc: Any) -> tuple[list[list[Any]], dict[str, Any]]:
    """Derive bookmarks from text size: >= 1.6x body median is level 1, >= 1.3x is level 2."""
    pages: list[tuple[int, list[dict[str, Any]]]] = []
    weights: dict[float, int] = {}
    for page_number, page in enumerate(doc, start=1):
        lines: list[dict[str, Any]] = []
        raw = page.get_text("dict")
        for block in raw.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if str(s.get("text", "")).strip()]
                if not spans:
                    continue
                best = spans[0]
                best_chars = -1
                total_chars = 0
                for span in spans:
                    text = str(span.get("text", ""))
                    count = sum(1 for ch in text if not ch.isspace())
                    if count <= 0:
                        continue
                    size = round(float(span.get("size", 0.0)), 1)
                    weights[size] = weights.get(size, 0) + count
                    total_chars += count
                    if count > best_chars:
                        best_chars = count
                        best = span
                if total_chars == 0:
                    continue
                bbox = [float(v) for v in line.get("bbox", (0, 0, 0, 0))]
                lines.append({
                    "size": round(float(best.get("size", 0.0)), 1),
                    "text": _join_fragments([str(s.get("text", "")) for s in spans]),
                    "y0": bbox[1],
                    "y1": bbox[3],
                    "height": max(1.0, bbox[3] - bbox[1]),
                })
        if lines:
            pages.append((page_number, lines))
    if not weights:
        return [], {"body_median_size": None, "level1_threshold": None, "level2_threshold": None,
                    "candidates": 0, "entries_before_cap": 0, "truncated": False}
    ordered = sorted(weights.items())
    total_weight = sum(weight for _, weight in ordered)
    median = ordered[-1][0]
    cumulative = 0
    for size, weight in ordered:
        cumulative += weight
        if cumulative * 2 >= total_weight:
            median = size
            break
    level1 = median * 1.6
    level2 = median * 1.3
    accepted: list[dict[str, Any]] = []
    candidates = 0
    for page_number, lines in pages:
        for index, line in enumerate(lines):
            size = line["size"]
            level = 1 if size + 1e-6 >= level1 else (2 if size + 1e-6 >= level2 else 0)
            if not level:
                continue
            title = re.sub(r"\s+", " ", line["text"]).strip()
            if not title or not any(ch.isalnum() for ch in title):
                continue
            if re.fullmatch(r"[\d\s\-–—/.,:]+", title):
                continue
            candidates += 1
            previous = accepted[-1] if accepted else None
            if (previous is not None and previous["page"] == page_number and previous["level"] == level
                    and previous["last_index"] == index - 1
                    and line["y0"] >= previous["y0"] - 1.0
                    and line["y0"] - previous["y1"] <= 0.9 * max(line["height"], previous["height"])):
                previous["title"] = _join_fragments([previous["title"], title])
                previous["key"] = re.sub(r"\s+", "", previous["title"]).lower()
                previous["last_index"] = index
                previous["y1"] = line["y1"]
                previous["height"] = line["height"]
                continue
            key = re.sub(r"\s+", "", title).lower()
            if previous is not None and previous["key"] == key and previous["level"] == level:
                continue  # repeated running heading (consecutive occurrence)
            accepted.append({
                "level": level, "title": title, "key": key, "page": page_number,
                "last_index": index, "y0": line["y0"], "y1": line["y1"], "height": line["height"],
            })
    entries: list[list[Any]] = []
    for item in accepted:
        title = item["title"]
        if len(title) > OUTLINE_TITLE_MAX:
            title = title[:OUTLINE_TITLE_MAX - 1] + "…"
        entries.append([item["level"], title, item["page"]])
    entries = _normalize_toc_levels(entries)
    total_candidates = len(entries)
    truncated = total_candidates > MAX_AUTO_OUTLINE
    entries = entries[:MAX_AUTO_OUTLINE]
    return entries, {
        "body_median_size": median,
        "level1_threshold": round(level1, 2),
        "level2_threshold": round(level2, 2),
        "candidates": candidates,
        "entries_before_cap": total_candidates,
        "truncated": truncated,
    }


# -- fonts --------------------------------------------------------------------

def _resolve_drawing_font(family: str | None, font_file: str | None, sample: str) -> dict[str, Any]:
    """Return {"font", "family", "file", "fallback"} for stamped text."""
    if font_file:
        path = Path(font_file).expanduser()
        if not path.is_file():
            fail("font_not_found", f"Font file does not exist: {path}",
                 hint="Pass --font-file PATH to a static .ttf/.otf/.ttc file.")
        try:
            font = fitz.Font(fontfile=str(path))
        except Exception as exc:  # noqa: BLE001
            fail("font_not_found", f"Font file could not be loaded: {path.name} ({type(exc).__name__}).",
                 hint="Use a static .ttf/.otf/.ttc font file.")
        return {"font": font, "family": path.stem, "file": path, "fallback": False}
    wanted = family or DEFAULT_FONT
    resolved = postprocess.resolve_font_file(wanted)
    if resolved is not None:
        try:
            font = fitz.Font(fontfile=str(resolved))
            return {"font": font, "family": wanted, "file": resolved, "fallback": False}
        except Exception:  # noqa: BLE001 - unreadable font file counts as missing
            resolved = None
    if _needs_cjk(sample):
        fail("font_not_found", f"No static font file was found for '{wanted}', and the text needs CJK glyphs.",
             hint="Pass --font-file PATH to a static .ttf/.otf/.ttc, or --font with an installed family "
                  "such as DengXian, Microsoft YaHei or SimSun.")
    return {"font": fitz.Font("helv"), "family": "helv", "file": None, "fallback": True}


def _subset_fonts(doc: Any) -> tuple[bool, str | None]:
    try:
        doc.subset_fonts()
        return True, None
    except Exception as exc:  # noqa: BLE001 - fontTools missing or unsupported font
        return False, f"{type(exc).__name__}: {str(exc)[:120]}"


# -- page rebuild helpers -----------------------------------------------------

def _rebuilt_doc(doc: Any, pages: list[int]) -> Any:
    """Copy the listed 1-based pages, in order, into a new document (no re-rendering)."""
    out = fitz.open()
    for page_number in pages:
        out.insert_pdf(doc, from_page=page_number - 1, to_page=page_number - 1)
    return out


# -- command handlers ---------------------------------------------------------

def cmd_info(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path, allow_encrypted=True)
    try:
        stats = _doc_stats(doc)
        meta = dict(doc.metadata or {})
        encryption_info = meta.pop("encryption", None)
        sizes: dict[tuple[float, float], int] = {}
        rotations: dict[str, int] = {}
        fonts: dict[tuple[str, str], dict[str, Any]] = {}
        annotations = 0
        images = 0
        for number, page in enumerate(doc, start=1):
            key = (round(float(page.rect.width), 2), round(float(page.rect.height), 2))
            sizes[key] = sizes.get(key, 0) + 1
            rot = str(int(page.rotation) % 360)
            rotations[rot] = rotations.get(rot, 0) + 1
            annotations += len(list(page.annots() or []))
            images += len(page.get_images(full=True))
            for font in page.get_fonts(full=True):
                row = list(font) + [None] * 7
                ext, ftype, basefont = row[1], row[2], row[3]
                fkey = (str(basefont or "?"), str(ftype or "?"))
                entry = fonts.get(fkey)
                if entry is None:
                    entry = {"basefont": fkey[0], "type": fkey[1], "embedded": ext not in ("n/a", "", None),
                             "ext": ext, "pages": []}
                    fonts[fkey] = entry
                if number not in entry["pages"]:
                    entry["pages"].append(number)
        labels_raw = doc.get_page_labels() or []
        label_ranges = [{
            "start_page": int(item.get("startpage", 0) or 0) + 1,
            "prefix": str(item.get("prefix", "") or ""),
            "style": str(item.get("style", "") or ""),
            "firstpagenum": int(item.get("firstpagenum", 1) or 1),
        } for item in labels_raw]
        # get_label() is "" when no /PageLabels tree exists; viewers then show 1, 2, ...
        labels = [page.get_label() or str(number) for number, page in enumerate(doc, start=1)]
        details = {
            "pages": doc.page_count,
            "size_bytes": path.stat().st_size,
            "page_sizes": [{"width": w, "height": h, "pages": count} for (w, h), count in sizes.items()],
            "rotations": rotations,
            "metadata": meta,
            "lang": _get_lang(doc),
            "outline_entries": stats["outline"],
            "fonts": list(fonts.values()),
            "tagged": stats["tagged"],
            "links": stats["links"],
            "annotations": annotations,
            "images": images,
            "page_label_ranges": label_ranges,
            "labels": labels,
            "encrypted": _is_encrypted(doc),
            "needs_password": bool(doc.needs_pass),
            "encryption_info": encryption_info,
        }
        receipt = _receipt("info", path, None, stats, stats, doc.page_count, sha256_file(path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_metadata(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    updates = {key: getattr(args, key) for key in META_FIELDS if getattr(args, key) is not None}
    lang = args.lang
    if not updates and lang is None:
        fail("missing_option", "metadata needs at least one of --title, --author, --subject, --keywords, --creator, --lang.",
             hint="Unspecified fields stay unchanged.")
    if lang is not None and not LANG_RE.match(lang):
        fail("invalid_lang", f"'{lang}' is not a valid language tag.", hint="Use a BCP-47 tag such as zh-CN or en-US.")
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        out_path = _prepare_output(args.output, [path], args.force)
        current = doc.metadata or {}
        meta = {key: str(current.get(key) or "") for key in META_KEYS}
        meta.update(updates)
        doc.set_metadata(meta)
        changed = list(updates)
        if lang is not None:
            doc.xref_set_key(doc.pdf_catalog(), "Lang", f"({lang})")
            changed.append("lang")
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {"changed": changed, "metadata": meta, "lang": lang if lang is not None else _get_lang(doc)}
        receipt = _receipt("metadata", path, out_path, before, after, doc.page_count, sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_outline(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    if args.toc and args.auto:
        fail("conflicting_options", "outline accepts either --toc TOC.json or --auto, not both.")
    if not args.toc and not args.auto:
        fail("missing_option", "outline needs --toc TOC.json or --auto.",
             hint='TOC.json is [{"level": 1, "title": "...", "page": 3}, ...] with 1-based pages; '
                  "--auto derives bookmarks from text size.")
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        if args.auto:
            entries, meta = _auto_outline(doc)
            if not entries:
                fail("outline_empty", "No heading-sized text was found (needs spans at least 1.3x the median body size).",
                     exit_code=EXIT_CHECK_FAILED, hint="Supply an explicit --toc TOC.json instead.")
            source = "auto"
        else:
            entries, meta = _load_toc(args.toc, doc.page_count), {}
            source = "toc"
        out_path = _prepare_output(args.output, [path], args.force)
        try:
            doc.set_toc(entries)
        except Exception as exc:  # noqa: BLE001
            fail("invalid_toc", f"PyMuPDF rejected the outline: {type(exc).__name__}: {str(exc)[:140]}",
                 hint="Check the level hierarchy and page numbers.")
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {"source": source, "entries": len(entries), **meta}
        receipt = _receipt("outline", path, out_path, before, after, doc.page_count, sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def _format_page_pattern(pattern: str, page: int, pages: int) -> str:
    try:
        fields = {name for _, name, _, _ in string.Formatter().parse(pattern) if name is not None}
    except ValueError as exc:
        fail("invalid_pattern", f"--pattern is not a valid template: {str(exc)[:120]}",
             hint='Use {page} and {pages}, e.g. "第 {page} 页 / 共 {pages} 页".')
    unknown = sorted(name for name in fields if name not in ("page", "pages"))
    if unknown:
        fail("invalid_pattern", f"--pattern uses unknown placeholder(s): {', '.join(unknown)}.",
             hint="Only {page} and {pages} are available.")
    try:
        text = pattern.format(page=page, pages=pages)
    except (ValueError, KeyError, IndexError) as exc:
        fail("invalid_pattern", f"--pattern could not be formatted: {str(exc)[:120]}",
             hint='Use {page} and {pages}, e.g. "{page}/{pages}".')
    if not text.strip():
        fail("invalid_pattern", "--pattern rendered empty text.", hint="Include {page} or literal text.")
    return text


def cmd_page_numbers(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    if args.font and args.font_file:
        fail("conflicting_options", "page-numbers accepts either --font or --font-file, not both.")
    if args.size <= 0:
        fail("invalid_argument", "--size must be greater than 0.", hint="Typical page numbers use 8-11 pt.")
    if args.start < 0:
        fail("invalid_argument", "--start must be 0 or greater.")
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        total_pages = doc.page_count
        skip = set(parse_pages(args.skip, total_pages)) if args.skip and args.skip.strip() else set()
        numbered = [p for p in range(1, total_pages + 1) if p not in skip]
        if not numbered:
            fail("no_pages_selected", "--skip leaves no pages to number.",
                 hint=f"The document has {total_pages} page(s).")
        total_number = args.start + len(numbered) - 1
        texts = {p: _format_page_pattern(args.pattern, args.start + i, total_number)
                 for i, p in enumerate(numbered)}
        chosen = _resolve_drawing_font(args.font, args.font_file, "".join(texts.values()))
        font = chosen["font"]
        size = float(args.size)
        color = (0.2, 0.2, 0.2)
        out_path = _prepare_output(args.output, [path], args.force)
        for page_number in numbered:
            page = doc[page_number - 1]
            # Isolate any unbalanced graphics state left at the end of the content stream.
            page.wrap_contents()
            rect = page.rect
            text = texts[page_number]
            width = font.text_length(text, fontsize=size)
            if args.position == "footer-center":
                x, y = (rect.width - width) / 2.0, rect.height - PAGE_MARGIN_Y
            elif args.position == "footer-right":
                x, y = rect.width - PAGE_MARGIN_X - width, rect.height - PAGE_MARGIN_Y
            else:  # header-center
                x, y = (rect.width - width) / 2.0, PAGE_MARGIN_Y + size
            if x < 4.0:
                x = 4.0
            writer = fitz.TextWriter(rect)
            writer.append(fitz.Point(x, y), text, font=font, fontsize=size)
            writer.write_text(page, color=color)
        subset_ok, subset_note = (False, None)
        if chosen["file"] is not None:
            subset_ok, subset_note = _subset_fonts(doc)
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {
            "pattern": args.pattern,
            "position": args.position,
            "font": chosen["family"],
            "font_file": posix(chosen["file"]) if chosen["file"] else None,
            "font_fallback": chosen["fallback"],
            "size": size,
            "start": args.start,
            "skip": sorted(skip),
            "numbered_pages": numbered,
            "total": total_number,
            "sample": texts[numbered[0]],
            "fonts_subset": subset_ok,
        }
        if subset_note:
            details["subset_note"] = subset_note
        receipt = _receipt("page-numbers", path, out_path, before, after, doc.page_count,
                           sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_watermark(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    if not args.text or not args.text.strip():
        fail("invalid_text", "watermark needs a non-empty --text.", hint='Example: --text "CONFIDENTIAL"')
    if args.font and args.font_file:
        fail("conflicting_options", "watermark accepts either --font or --font-file, not both.")
    if args.size <= 0:
        fail("invalid_argument", "--size must be greater than 0.")
    if not 0 < args.opacity <= 1:
        fail("invalid_argument", "--opacity must be greater than 0 and at most 1.", hint="Typical watermarks use 0.10-0.20.")
    color = _parse_hex_color(args.color)
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        chosen = _resolve_drawing_font(args.font, args.font_file, args.text)
        font = chosen["font"]
        out_path = _prepare_output(args.output, [path], args.force)
        requested = float(args.size)
        fitted = requested
        stamped = 0
        for page in doc:
            page.wrap_contents()
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                continue
            effective = requested
            width = font.text_length(args.text, fontsize=effective)
            max_width = rect.width * 1.15
            if width > max_width > 0:
                effective *= max_width / width
                width = font.text_length(args.text, fontsize=effective)
            fitted = min(fitted, effective)
            cx, cy = rect.width / 2.0, rect.height / 2.0
            writer = fitz.TextWriter(rect)
            writer.append(fitz.Point(cx - width / 2.0, cy + effective * 0.35), args.text,
                          font=font, fontsize=effective)
            writer.write_text(page, color=color, opacity=float(args.opacity),
                              morph=(fitz.Point(cx, cy), fitz.Matrix(float(args.angle))))
            stamped += 1
        subset_ok, subset_note = (False, None)
        if chosen["file"] is not None:
            subset_ok, subset_note = _subset_fonts(doc)
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {
            "text": args.text,
            "size": requested,
            "fitted_size": round(fitted, 2),
            "opacity": float(args.opacity),
            "angle": float(args.angle),
            "color": args.color,
            "font": chosen["family"],
            "font_file": posix(chosen["file"]) if chosen["file"] else None,
            "font_fallback": chosen["fallback"],
            "stamped_pages": stamped,
            "fonts_subset": subset_ok,
        }
        if subset_note:
            details["subset_note"] = subset_note
        receipt = _receipt("watermark", path, out_path, before, after, doc.page_count,
                           sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_merge(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.inputs:
        fail("missing_option", "merge needs at least two PDFs.",
             hint="python pdf_edit.py merge a.pdf b.pdf [c.pdf ...] -o OUT.pdf")
    raw_inputs = [args.input, *args.inputs]
    inputs: list[Path] = []
    docs: list[Any] = []
    merged = None
    try:
        for index, raw in enumerate(raw_inputs):
            candidate = _require_pdf(raw, label=f"Input {index + 1}")
            inputs.append(candidate)
            docs.append(_open_pdf(candidate))
        ranges_list = [src.get_page_labels() or [] for src in docs]
        any_labels = any(bool(item) for item in ranges_list)
        out_path = _prepare_output(args.output, inputs, args.force)
        before = {"tagged": any(_is_tagged(d) for d in docs), "links": 0, "outline": 0}
        merged = fitz.open()
        page_map: list[dict[str, Any]] = []
        toc: list[list[Any]] = []
        label_ranges: list[dict[str, Any]] = []
        offset = 0
        for index, (candidate, src) in enumerate(zip(inputs, docs)):
            count = src.page_count
            merged.insert_pdf(src)
            page_map.append({"input": posix(candidate), "pages": count,
                             "start": offset + 1, "end": offset + count})
            stats = _doc_stats(src)
            before["links"] += stats["links"]
            before["outline"] += stats["outline"]
            for entry in src.get_toc():
                row = (list(entry) + [1, "", -1])[:3]
                level, title, page = int(row[0]), str(row[1]), int(row[2])
                toc.append([level, title, page + offset if page >= 1 else -1])
            if any_labels:
                ranges = ranges_list[index]
                first_start = int(ranges[0].get("startpage", 0) or 0) if ranges else None
                if first_start is None or first_start > 0:
                    label_ranges.append({"startpage": offset, "prefix": "", "style": "D", "firstpagenum": 1})
                for item in ranges:
                    entry = {
                        "startpage": offset + int(item.get("startpage", 0) or 0),
                        "prefix": str(item.get("prefix", "") or ""),
                        "firstpagenum": int(item.get("firstpagenum", 1) or 1),
                    }
                    style = item.get("style")
                    if style:
                        entry["style"] = str(style)
                    label_ranges.append(entry)
            offset += count
        if toc:
            merged.set_toc(_normalize_toc_levels(toc))
        label_note = "none"
        if any_labels and label_ranges:
            try:
                merged.set_page_labels(label_ranges)
                label_note = "merged"
            except Exception as exc:  # noqa: BLE001 - labels are best effort on merge
                label_note = f"not merged: {type(exc).__name__}"
        first = docs[0]
        _copy_metadata(first, merged)
        lang = _copy_lang(first, merged)
        after = _doc_stats(merged)
        notes = []
        if before["tagged"] and not after["tagged"]:
            notes.append("structure tree (tagged PDF) is not carried into the merged document")
        _save_doc(merged, out_path)
        details = {
            "inputs": [posix(item) for item in inputs],
            "page_map": page_map,
            "outline_offset": True,
            "page_labels": label_note,
            "lang": lang,
            "metadata_source": posix(inputs[0]),
            "notes": notes,
        }
        receipt = _receipt("merge", inputs[0], out_path, before, after, merged.page_count,
                           sha256_file(out_path), details)
    finally:
        if merged is not None:
            merged.close()
        for item in docs:
            item.close()
    return receipt, EXIT_OK


def cmd_split(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    if args.ranges and args.every is not None:
        fail("conflicting_options", "split accepts either --ranges or --every, not both.")
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        count = doc.page_count
        if args.ranges:
            spans = parse_split_ranges(args.ranges, count)
            mode = "ranges"
        else:
            every = 1 if args.every is None else int(args.every)
            if every < 1:
                fail("invalid_argument", "--every must be a positive integer.")
            spans = [(start, min(start + every - 1, count)) for start in range(1, count + 1, every)]
            mode = "every"
        names = [f"part-{index:03d}.pdf" for index in range(1, len(spans) + 1)]
        if not args.output:
            fail("missing_output", "split requires -o OUTDIR.",
                 hint="Pass -o OUTDIR; part files part-001.pdf, part-002.pdf ... are written there.")
        outdir = Path(str(args.output)).expanduser()
        if outdir.exists() and not outdir.is_dir():
            fail("invalid_output", f"Output path exists and is not a directory: {outdir}",
                 hint="Pass a directory path with -o OUTDIR.")
        for name in names:
            target = outdir / name
            if _same_path(target, path):
                fail("output_is_input", f"Refusing to overwrite the input file: {target}",
                     hint="Choose another -o directory.")
        existing = [outdir / name for name in names if (outdir / name).exists()]
        if existing and not args.force:
            fail("output_exists", f"Output already exists: {existing[0]}",
                 hint="Pass --force to overwrite existing part files, or choose another -o directory.")
        outdir.mkdir(parents=True, exist_ok=True)
        parts: list[dict[str, Any]] = []
        combined = hashlib.sha256()
        for (start, end), name in zip(spans, names):
            part = _rebuilt_doc(doc, list(range(start, end + 1)))
            target = outdir / name
            try:
                _copy_metadata(doc, part)
                toc = _remap_outline(doc.get_toc(), lambda p, a=start, b=end: (p - a + 1) if a <= p <= b else None)
                if toc:
                    part.set_toc(toc)
                stats = _doc_stats(part)
                pages_in_part = part.page_count
                _save_doc(part, target)
            finally:
                part.close()
            data = target.read_bytes()
            combined.update(data)
            parts.append({
                "path": posix(target), "pages": pages_in_part, "start": start, "end": end,
                "sha256": hashlib.sha256(data).hexdigest(),
                "links": stats["links"], "outline": stats["outline"],
            })
        after = {
            "tagged": False,
            "links": sum(item["links"] for item in parts),
            "outline": sum(item["outline"] for item in parts),
        }
        had_labels = bool(doc.get_page_labels())
        total_out = sum(end - start + 1 for start, end in spans)
        details = {
            "mode": mode,
            "part_count": len(parts),
            "parts": parts,
            "page_labels": "reset" if had_labels else "none",
            "sha256_mode": "sha256 over the part files concatenated in order",
            "notes": _preservation_notes(before, after, labels_reset=had_labels, source_had_labels=had_labels),
        }
        receipt = _receipt("split", path, outdir, before, after, total_out, combined.hexdigest(), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_extract(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    out = None
    try:
        before = _doc_stats(doc)
        pages = parse_pages(args.pages, doc.page_count)
        out_path = _prepare_output(args.output, [path], args.force)
        out = _rebuilt_doc(doc, pages)
        _copy_metadata(doc, out)
        lang = _copy_lang(doc, out)
        first_position: dict[int, int] = {}
        for position, page_number in enumerate(pages, start=1):
            first_position.setdefault(page_number, position)
        toc = _remap_outline(doc.get_toc(), lambda p: first_position.get(p))
        if toc:
            out.set_toc(toc)
        after = _doc_stats(out)
        _save_doc(out, out_path)
        had_labels = bool(doc.get_page_labels())
        details = {
            "selected_pages": pages,
            "spec": args.pages,
            "lang": lang,
            "page_labels": "reset" if had_labels else "none",
            "notes": _preservation_notes(before, after, labels_reset=had_labels, source_had_labels=had_labels),
        }
        receipt = _receipt("extract", path, out_path, before, after, out.page_count,
                           sha256_file(out_path), details)
    finally:
        if out is not None:
            out.close()
        doc.close()
    return receipt, EXIT_OK


def cmd_delete(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    out = None
    try:
        before = _doc_stats(doc)
        remove = set(parse_pages(args.pages, doc.page_count))
        keep = [p for p in range(1, doc.page_count + 1) if p not in remove]
        if not keep:
            fail("cannot_delete_all_pages", f"Deleting these pages would remove all {doc.page_count} page(s).",
                 hint="Keep at least one page; use extract to pick pages instead.")
        out_path = _prepare_output(args.output, [path], args.force)
        out = _rebuilt_doc(doc, keep)
        _copy_metadata(doc, out)
        lang = _copy_lang(doc, out)
        new_position = {old: index for index, old in enumerate(keep, start=1)}
        toc = _remap_outline(doc.get_toc(), lambda p: new_position.get(p))
        if toc:
            out.set_toc(toc)
        after = _doc_stats(out)
        _save_doc(out, out_path)
        had_labels = bool(doc.get_page_labels())
        details = {
            "deleted_pages": sorted(remove),
            "remaining_pages": keep,
            "spec": args.pages,
            "lang": lang,
            "page_labels": "reset" if had_labels else "none",
            "notes": _preservation_notes(before, after, labels_reset=had_labels, source_had_labels=had_labels),
        }
        receipt = _receipt("delete", path, out_path, before, after, out.page_count,
                           sha256_file(out_path), details)
    finally:
        if out is not None:
            out.close()
        doc.close()
    return receipt, EXIT_OK


def cmd_reorder(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    out = None
    try:
        before = _doc_stats(doc)
        order = _parse_order(args.order, doc.page_count)
        out_path = _prepare_output(args.output, [path], args.force)
        out = _rebuilt_doc(doc, order)
        _copy_metadata(doc, out)
        lang = _copy_lang(doc, out)
        new_position = {old: index for index, old in enumerate(order, start=1)}
        toc = _remap_outline(doc.get_toc(), lambda p: new_position.get(p))
        if toc:
            out.set_toc(toc)
        after = _doc_stats(out)
        _save_doc(out, out_path)
        had_labels = bool(doc.get_page_labels())
        details = {
            "order": order,
            "lang": lang,
            "page_labels": "reset" if had_labels else "none",
            "notes": _preservation_notes(before, after, labels_reset=had_labels, source_had_labels=had_labels),
        }
        receipt = _receipt("reorder", path, out_path, before, after, out.page_count,
                           sha256_file(out_path), details)
    finally:
        if out is not None:
            out.close()
        doc.close()
    return receipt, EXIT_OK


def cmd_rotate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        if args.angle is None:
            fail("missing_option", "rotate needs --angle.", hint="Use a multiple of 90, e.g. --angle 90 or --angle -90.")
        angle = float(args.angle)
        if angle % 90 != 0:
            fail("invalid_angle", f"--angle must be a multiple of 90 degrees, got {args.angle}.",
                 hint="Use 90, 180, 270, -90, -180 or -270.")
        pages = _unique(parse_pages(args.pages, doc.page_count))
        out_path = _prepare_output(args.output, [path], args.force)
        changed: list[dict[str, Any]] = []
        for page_number in pages:
            page = doc[page_number - 1]
            page.set_rotation((int(page.rotation) + int(angle)) % 360)
            changed.append({"page": page_number, "rotation": int(page.rotation)})
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {"angle": int(angle), "pages": changed}
        receipt = _receipt("rotate", path, out_path, before, after, doc.page_count,
                           sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def _compile_search(search: str | None, use_regex: bool) -> re.Pattern[str]:
    if search is None or search == "":
        fail("missing_option", "redact needs --search TEXT.",
             hint="Pass the literal text, or --regex with a regular expression.")
    if use_regex:
        try:
            return re.compile(search)
        except re.error as exc:
            fail("invalid_regex", f"Invalid regular expression: {exc}",
                 hint="Check --search; escape literal metacharacters or drop --regex.")
    return re.compile(re.escape(search))


def _find_matches(page: Any, pattern: re.Pattern[str], page_number: int) -> list[dict[str, Any]]:
    """Find pattern matches within single text lines and return char-accurate rects."""
    found: list[dict[str, Any]] = []
    raw = page.get_text("rawdict")
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            chars: list[str] = []
            rects: list[fitz.Rect] = []
            for span in line.get("spans", []):
                for char in span.get("chars", []):
                    text_ch = char.get("c", "")
                    if not text_ch:
                        continue
                    chars.append(text_ch)
                    rects.append(fitz.Rect(char["bbox"]))
            if not chars:
                continue
            text = "".join(chars)
            for match in pattern.finditer(text):
                if match.start() == match.end():
                    continue
                pieces = [r for r in rects[match.start():match.end()] if not r.is_infinite and not r.is_empty]
                if not pieces:
                    continue
                rect = fitz.Rect(pieces[0])
                for piece in pieces[1:]:
                    rect |= piece
                if rect.width <= 0 or rect.height <= 0:
                    continue
                context = re.sub(r"\s+", " ", text[max(0, match.start() - 16): match.end() + 16]).strip()
                if len(context) > 90:
                    context = context[:89] + "…"
                found.append({
                    "page": page_number,
                    "rect": [round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)],
                    "snippet": context,
                    "match": match.group(0)[:120],
                })
    return found


def cmd_redact(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    pattern = _compile_search(args.search, args.regex)
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        if args.pages and args.pages.strip():
            selected = _unique(parse_pages(args.pages, doc.page_count))
        else:
            selected = list(range(1, doc.page_count + 1))
        matches: list[dict[str, Any]] = []
        for page_number in selected:
            matches.extend(_find_matches(doc[page_number - 1], pattern, page_number))
        total = len(matches)
        if total == 0:
            fail("no_matches", f"No text matches '{args.search}' on the selected page(s).",
                 exit_code=EXIT_CHECK_FAILED,
                 hint="Literal search is case-sensitive and matches within one line; "
                      "use --regex with (?i) for case-insensitive matching.",
                 details={"pages": selected, "matches": []})
        reported = matches[:MAX_REPORTED_MATCHES]
        if args.dry_run:
            receipt = _receipt("redact", path, None, before, before, doc.page_count, sha256_file(path), {
                "search": args.search, "regex": bool(args.regex), "pages": selected, "dry_run": True,
                "count": total, "matches": reported, "matches_truncated": total > len(reported),
            })
            return receipt, EXIT_OK
        out_path = _prepare_output(args.output, [path], args.force)
        by_page: dict[int, list[dict[str, Any]]] = {}
        for item in matches:
            by_page.setdefault(item["page"], []).append(item)
        for page_number in sorted(by_page):
            page = doc[page_number - 1]
            for item in by_page[page_number]:
                # Expand the rounded rect by a hair so no glyph edge survives rounding.
                rect = fitz.Rect(*item["rect"]) + (-0.05, -0.05, 0.05, 0.05)
                page.add_redact_annot(rect, fill=(1, 1, 1))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                  text=fitz.PDF_REDACT_TEXT_REMOVE)
        remaining = 0
        for page_number in sorted(by_page):
            remaining += len(_find_matches(doc[page_number - 1], pattern, page_number))
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {
            "search": args.search, "regex": bool(args.regex), "pages": selected, "dry_run": False,
            "count": total, "matches": reported, "matches_truncated": total > len(reported),
            "remaining_matches": remaining,
            "redaction_scope": "text only; images, vector graphics and links are left untouched",
            "notes": _preservation_notes(before, after),
        }
        receipt = _receipt("redact", path, out_path, before, after, doc.page_count,
                           sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


def cmd_encrypt(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        owner = os.environ.get(ENV_OWNER) or ""
        user = os.environ.get(ENV_USER) or ""
        if not owner:
            fail("encryption_password_missing", "Encryption requires PDF_MASTER_OWNER_PASSWORD in the environment.",
                 hint="Export the password in the harness environment; passwords are never accepted on the command line.")
        raw_permissions = args.permissions if args.permissions is not None else DEFAULT_PERMISSIONS
        permissions = _unique(p.strip().lower() for p in raw_permissions.split(",") if p.strip())
        if not permissions:
            fail("unknown_permission", "No permissions were listed.",
                 hint="Allowed: " + ", ".join(sorted(postprocess.PERMISSIONS)))
        flags = 0
        for name in permissions:
            attr = postprocess.PERMISSIONS.get(name)
            if attr is None:
                fail("unknown_permission", f"Unknown PDF permission '{name}'.",
                     hint="Allowed: " + ", ".join(sorted(postprocess.PERMISSIONS)))
            flags |= int(getattr(fitz, attr))
        out_path = _prepare_output(args.output, [path], args.force)
        after = _doc_stats(doc)
        pages = doc.page_count
        try:
            doc.save(str(out_path), garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
                     owner_pw=owner, user_pw=user, permissions=flags)
        except Exception as exc:  # noqa: BLE001 - scrub secrets from any failure text
            message = f"{type(exc).__name__}: {str(exc)[:160]}"
            for secret in (owner, user):
                if secret:
                    message = message.replace(secret, "***")
            fail("save_failed", f"Could not write the encrypted PDF: {message}",
                 hint="Close any viewer that has the output open and retry.")
    finally:
        doc.close()
    check = fitz.open(str(out_path))
    try:
        verified = _is_encrypted(check)
        needs_user = bool(check.needs_pass)
        owner_ok = False
        try:
            owner_ok = check.authenticate(owner) > 0
        except Exception:  # noqa: BLE001
            owner_ok = False
    finally:
        check.close()
    details = {
        "encryption": "AES-256",
        "permissions": permissions,
        "permission_flags": flags,
        "owner_password_set": True,
        "user_password_set": bool(user),
        "needs_user_password": needs_user,
        "verified_encrypted": verified,
        "owner_password_verified": owner_ok,
        "notes": [] if user else [
            "user password is empty: the PDF opens without a password but stays encrypted and permission-restricted"
        ],
    }
    receipt = _receipt("encrypt", path, out_path, before, after, pages, sha256_file(out_path), details)
    return receipt, EXIT_OK


def cmd_decrypt(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_raw(path)
    try:
        if not _is_encrypted(doc):
            fail("not_encrypted", f"{path.name} is not encrypted.", exit_code=EXIT_CHECK_FAILED,
                 hint="Nothing to decrypt; edit the PDF directly.")
        owner = os.environ.get(ENV_OWNER) or ""
        user = os.environ.get(ENV_USER) or ""
        if not owner and not user:
            fail("password_missing",
                 "Decryption requires PDF_MASTER_OWNER_PASSWORD or PDF_MASTER_USER_PASSWORD in the environment.",
                 hint="Export one of the passwords in the harness environment; "
                      "passwords are never accepted on the command line.")
        role: str | None = None
        if owner:
            result = doc.authenticate(owner)
            if result:
                role = "owner" if result & 4 else "user"
        if role is None and user:
            result = doc.authenticate(user)
            if result:
                role = "owner" if result & 4 else "user"
        if role is None:
            fail("invalid_password", f"Neither environment password could decrypt {path.name}.",
                 hint="Check PDF_MASTER_OWNER_PASSWORD / PDF_MASTER_USER_PASSWORD; password values are never echoed.")
        out_path = _prepare_output(args.output, [path], args.force)
        before = _doc_stats(doc)
        pages = doc.page_count
        _save_doc(doc, out_path, encryption=fitz.PDF_ENCRYPT_NONE)
        after = _doc_stats(doc)
    finally:
        doc.close()
    check = fitz.open(str(out_path))
    try:
        still_encrypted = _is_encrypted(check)
    finally:
        check.close()
    details = {
        "authenticated_as": role,
        "encryption": "removed",
        "encrypted_before": True,
        "encrypted_after": still_encrypted,
        "owner_password_set": bool(owner),
        "user_password_set": bool(user),
    }
    receipt = _receipt("decrypt", path, out_path, before, after, pages, sha256_file(out_path), details)
    return receipt, EXIT_OK


def _parse_label_ranges(spec: str | None, page_count: int) -> list[dict[str, Any]]:
    if not spec or not str(spec).strip():
        fail("missing_option", 'labels needs --ranges, e.g. --ranges "1-2:r,3-:D".',
             hint="Ranges are START-END:STYLE or START-END:PREFIX:STYLE with styles r, R, D, A, a.")
    ranges: list[dict[str, Any]] = []
    for raw in str(spec).split(","):
        token = raw.strip()
        if not token:
            continue
        parts = token.split(":")
        if len(parts) == 2:
            span, prefix, style = parts[0], "", parts[1].strip()
        elif len(parts) == 3:
            span, prefix, style = parts[0], parts[1], parts[2].strip()
        else:
            fail("invalid_ranges", f"Malformed label range '{token}'.",
                 hint='Use START-END:STYLE (e.g. "3-:D") or START-END:PREFIX:STYLE (e.g. "3-:Appendix-:A").')
        match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d*)\s*", span)
        if not match:
            fail("invalid_ranges", f"Malformed page span in '{token}'.",
                 hint='Start each range with START-END, e.g. "1-2:r,3-:D"; leave END empty to mean the last page.')
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else page_count
        if start < 1 or end > page_count or end < start:
            fail("invalid_ranges", f"Range '{token}' is outside pages 1-{page_count} or reversed.",
                 hint=f"This document has {page_count} page(s), numbered from 1.")
        if style not in LABEL_STYLES:
            fail("invalid_style", f"Unknown page-label style '{style}' in '{token}'.",
                 hint="Allowed styles: r (i, ii), R (I, II), D (1, 2), A (A, B), a (a, b).")
        if not ASCII_PREFIX_RE.match(prefix):
            fail("non_ascii_prefix", f"The page label prefix in '{token}' must be printable ASCII.",
                 hint='Use an ASCII prefix such as "A-" or "Appendix-"; CJK prefixes are not allowed.')
        ranges.append({"start": start, "end": end, "prefix": prefix, "style": style})
    if not ranges:
        fail("invalid_ranges", "No label ranges were given.", hint='Example: --ranges "1-2:r,3-:D".')
    expected = 1
    for item in ranges:
        if item["start"] != expected:
            fail("invalid_ranges",
                 f"Label ranges must be ordered and cover pages 1-{page_count} without gaps or overlaps; "
                 f"expected a range starting at page {expected}, got {item['start']}.",
                 hint='Example for 4 pages: --ranges "1-2:r,3-:D".')
        expected = item["end"] + 1
    if expected - 1 != page_count:
        fail("invalid_ranges",
             f"Label ranges cover pages 1-{expected - 1}, but the document has {page_count} page(s).",
             hint=f'End the last range at page {page_count} or leave its end open, e.g. "{ranges[-1]["start"]}-:D".')
    return ranges


def cmd_labels(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = _require_pdf(args.input)
    doc = _open_pdf(path)
    try:
        before = _doc_stats(doc)
        ranges = _parse_label_ranges(args.ranges, doc.page_count)
        out_path = _prepare_output(args.output, [path], args.force)
        labels_arg = [{"startpage": item["start"] - 1, "prefix": item["prefix"], "style": item["style"],
                       "firstpagenum": 1} for item in ranges]
        try:
            doc.set_page_labels(labels_arg)
        except Exception as exc:  # noqa: BLE001
            fail("labels_failed", f"PyMuPDF rejected the page labels: {type(exc).__name__}: {str(exc)[:140]}",
                 hint="Ranges must be ordered and cover pages 1..N contiguously.")
        labels = [page.get_label() for page in doc]
        after = _doc_stats(doc)
        _save_doc(doc, out_path)
        details = {"spec": args.ranges, "ranges": ranges, "labels": labels}
        receipt = _receipt("labels", path, out_path, before, after, doc.page_count,
                           sha256_file(out_path), details)
    finally:
        doc.close()
    return receipt, EXIT_OK


# -- audit log, human output, CLI --------------------------------------------

def _input_paths(args: argparse.Namespace) -> list[Path]:
    paths: list[Path] = []
    for raw in [getattr(args, "input", None), *(getattr(args, "inputs", None) or [])]:
        if raw:
            paths.append(Path(str(raw)))
    return paths


def _record_audit(inputs: list[Path], argv: list[str], outcome: dict[str, Any], status: str) -> None:
    """Append to <project>/validation/workflow.log when an input lives inside a project."""
    root: Path | None = None
    for candidate in inputs:
        try:
            resolved = candidate.expanduser().resolve()
        except Exception:  # noqa: BLE001
            continue
        for parent in resolved.parents:
            try:
                if (parent / project_module.PROJECT_FILE).is_file():
                    root = parent
                    break
            except OSError:
                continue
        if root is not None:
            break
    if root is None:
        return
    try:
        project = project_module.load(root)
        project.record(TOOL, argv, outcome, status=status)
    except Exception:  # noqa: BLE001 - auditing must never break a command
        pass


def _audit_outcome(receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        "command": receipt.get("command"),
        "output": receipt.get("output"),
        "pages": receipt.get("pages"),
        "sha256": receipt.get("sha256"),
        "preserved": receipt.get("preserved"),
    }


def _human(receipt: dict[str, Any]) -> str:
    target = str(receipt.get("input") or "")
    if receipt.get("output"):
        target += " -> " + str(receipt["output"])
    lines = [f"{receipt.get('command')}: {target}"]
    sha = receipt.get("sha256")
    lines.append(f"pages: {receipt.get('pages')}" + (f"  sha256: {str(sha)[:16]}…" if sha else ""))
    preserved = receipt.get("preserved") or {}
    if preserved:
        lines.append(
            "preserved: tagged={tagged} links {links_before}->{links_after} "
            "outline {outline_before}->{outline_after}".format(**preserved)
        )
    details = receipt.get("details") or {}
    scalars: list[str] = []
    for key, value in details.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            scalars.append(f"{key}={value}")
        elif isinstance(value, list):
            scalars.append(f"{key}: {len(value)} item(s)")
        elif isinstance(value, dict):
            scalars.append(f"{key}: {len(value)} key(s)")
    if scalars:
        lines.append("details: " + ", ".join(scalars[:12]))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf_edit.py",
        description="Source-preserving edits for existing PDFs (never re-renders content).",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    def writing(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("input", help="Input PDF")
        p.add_argument("-o", "--output", help="Output PDF (never the input; existing files need --force)")
        p.add_argument("--force", action="store_true", help="Overwrite an existing output file")
        p.add_argument("--json", action="store_true", help="Print a JSON receipt")
        return p

    p = sub.add_parser("info", help="Report pages, sizes, rotation, metadata, outline, fonts, tags, labels")
    p.add_argument("input", help="Input PDF")
    p.add_argument("--json", action="store_true", help="Print a JSON receipt")
    p.set_defaults(handler=cmd_info)

    p = writing("metadata", "Set document metadata and catalog /Lang; unspecified fields stay unchanged")
    p.add_argument("--title")
    p.add_argument("--author")
    p.add_argument("--subject")
    p.add_argument("--keywords")
    p.add_argument("--creator")
    p.add_argument("--lang", help="BCP-47 language tag for the catalog /Lang, e.g. zh-CN")
    p.set_defaults(handler=cmd_metadata)

    p = writing("outline", "Set the bookmark outline from TOC.json or derive it from text size")
    p.add_argument("--toc", help='TOC.json: [{"level": 1, "title": "...", "page": 3}, ...] (1-based pages)')
    p.add_argument("--auto", action="store_true", help="Derive bookmarks from heading text size")
    p.set_defaults(handler=cmd_outline)

    p = writing("page-numbers", "Stamp real, extractable page numbers")
    p.add_argument("--pattern", default=DEFAULT_PAGE_PATTERN, help="Template using {page} and {pages}")
    p.add_argument("--position", default="footer-center",
                   choices=("footer-center", "footer-right", "header-center"))
    p.add_argument("--font", help="Static font family (default DengXian)")
    p.add_argument("--font-file", help="Path to a static .ttf/.otf/.ttc font file")
    p.add_argument("--size", type=float, default=9.0, help="Font size in points (default 9)")
    p.add_argument("--skip", default="", help="Pages to leave unstamped, e.g. 1,2")
    p.add_argument("--start", type=int, default=1, help="Number printed on the first stamped page (default 1)")
    p.set_defaults(handler=cmd_page_numbers)

    p = writing("watermark", "Stamp a diagonal text watermark on every page")
    p.add_argument("--text", help="Watermark text")
    p.add_argument("--size", type=float, default=64.0)
    p.add_argument("--opacity", type=float, default=0.14)
    p.add_argument("--angle", type=float, default=45.0, help="Counter-clockwise rotation in degrees")
    p.add_argument("--font", help="Static font family (default DengXian)")
    p.add_argument("--font-file", help="Path to a static .ttf/.otf/.ttc font file")
    p.add_argument("--color", default=DEFAULT_WATERMARK_COLOR, help="Hex color such as #808080")
    p.set_defaults(handler=cmd_watermark)

    p = writing("merge", "Concatenate PDFs in argument order, keeping outlines offset by page count")
    p.add_argument("inputs", nargs="*", metavar="INPUT2.pdf", help="Further input PDFs in order")
    p.set_defaults(handler=cmd_merge)

    p = writing("split", "Split into part-001.pdf, part-002.pdf ...")
    p.add_argument("--ranges", help="Comma-separated page ranges, e.g. 1-3,4-6")
    p.add_argument("--every", type=int, help="Pages per part (default 1)")
    p.set_defaults(handler=cmd_split)

    p = writing("extract", "Copy selected pages into a new PDF")
    p.add_argument("--pages", help="1-based pages or ranges, e.g. 2-5 or 1,3,5-7")
    p.set_defaults(handler=cmd_extract)

    p = writing("delete", "Remove selected pages")
    p.add_argument("--pages", help="1-based pages or ranges, e.g. 2-5")
    p.set_defaults(handler=cmd_delete)

    p = writing("reorder", "Rearrange pages into the given order")
    p.add_argument("--order", help="Every page number 1..N exactly once, e.g. 3,1,2")
    p.set_defaults(handler=cmd_reorder)

    p = writing("rotate", "Rotate selected pages by a multiple of 90 degrees")
    p.add_argument("--pages", help="1-based pages or ranges, e.g. 1-3")
    p.add_argument("--angle", type=float, help="Degrees; a multiple of 90 (90, 180, 270, -90 ...)")
    p.set_defaults(handler=cmd_rotate)

    p = writing("redact", "Permanently remove matching text (adds and applies redaction annotations)")
    p.add_argument("--search", help="Text to find (literal unless --regex)")
    p.add_argument("--regex", action="store_true", help="Treat --search as a regular expression")
    p.add_argument("--pages", help="Pages to search, e.g. 1-9 (default: all)")
    p.add_argument("--dry-run", action="store_true", help="Report matches only; write nothing")
    p.set_defaults(handler=cmd_redact)

    p = writing("encrypt", "Encrypt with AES-256; passwords come only from the environment")
    p.add_argument("--permissions", help="Comma-separated: " + ", ".join(sorted(postprocess.PERMISSIONS))
                   + " (default print,accessibility)")
    p.set_defaults(handler=cmd_encrypt)

    p = writing("decrypt", "Remove encryption using PDF_MASTER_OWNER_PASSWORD or PDF_MASTER_USER_PASSWORD")
    p.set_defaults(handler=cmd_decrypt)

    p = writing("labels", 'Set page label ranges, e.g. --ranges "1-2:r,3-:D"')
    p.add_argument("--ranges", help="START-END:STYLE or START-END:PREFIX:STYLE; styles r R D A a")
    p.set_defaults(handler=cmd_labels)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    argv = sys.argv[1:]
    try:
        receipt, code = args.handler(args)
    except PdfmError as exc:
        _record_audit(_input_paths(args), argv,
                      {"command": args.command, "error": exc.code, "message": exc.message[:200]}, "error")
        raise
    _record_audit(_input_paths(args), argv, _audit_outcome(receipt), "ok" if code == EXIT_OK else "check_failed")
    emit(receipt, args.json, human=_human(receipt))
    return code


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
