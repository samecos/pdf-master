# -*- coding: utf-8 -*-
"""Input expansion, naming, dispatch and receipt assembly for source_to_md.

For every input the runner picks a collision-safe stem, dispatches to a format
backend, writes `<OUT_DIR>/<stem>.md` (plus `<stem>_files/` and
`<stem>.manifest.json` when assets or page notes exist) and records one receipt
item. Re-running on the same source regenerates the same outputs in place.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from pdfm.console import emit, warn
from pdfm.errors import PdfmError, fail

from . import office, pdf_backend, plain, web
from .common import (
    COPIED,
    CONVERTED,
    FAILED,
    MANIFEST_SCHEMA,
    MAX_INPUT_BYTES,
    SKIPPED,
    Conversion,
)

URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
HTTP_RE = re.compile(r"^https?://", re.IGNORECASE)
MANIFEST_SUFFIX = ".manifest.json"
MAX_URL_STEM_CHARS = 80
_BAD_STEM_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _absolute(path: Path) -> Path:
    return Path(os.path.abspath(os.fspath(path)))


def _expand_user(raw: str) -> str:
    return os.path.expanduser(raw)


def source_key(raw: str) -> str:
    """Identity of a source used for collision detection (abs path or URL)."""
    if URL_RE.match(raw):
        return "url:" + raw
    return "file:" + os.path.normcase(os.path.abspath(_expand_user(raw)))


def _owned_by(manifest: Path, key: str) -> bool:
    """True when a manifest exists and names this source as the owner of an output."""
    if not manifest.is_file():
        return False
    try:
        stored = str(json.loads(manifest.read_text(encoding="utf-8")).get("source_path") or "")
    except Exception:  # noqa: BLE001 - unreadable manifest proves nothing
        return False
    return bool(stored) and source_key(stored) == key


def sanitize_stem(name: str, max_chars: int | None = None) -> str:
    cleaned = _BAD_STEM_RE.sub("_", name).strip().strip(".")
    if max_chars and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip(". ")
    return cleaned.strip()


def url_stem(url: str) -> str:
    """Derive a file stem from a URL: last path segment, else the host."""
    parts = urlsplit(url)
    segments = [segment for segment in parts.path.split("/") if segment]
    candidate = ""
    if segments:
        last = unquote(segments[-1])
        candidate = Path(last).stem or last
    if not candidate:
        candidate = parts.netloc.rsplit("@", 1)[-1].split(":", 1)[0]
    return sanitize_stem(candidate, MAX_URL_STEM_CHARS) or "index"


def expand_inputs(inputs: list[str]) -> list[str]:
    """Expand directories non-recursively (sorted by name, skipping `_` names)."""
    expanded: list[str] = []
    for raw in inputs:
        if URL_RE.match(raw):
            expanded.append(raw)
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            try:
                entries = sorted(path.iterdir(), key=lambda entry: entry.name)
            except OSError as exc:
                fail("input_unreadable", f"Cannot list directory {raw}: {exc}")
            for entry in entries:
                name = entry.name
                # Sidecar manifests from earlier conversions are our own artifacts.
                if name.startswith("_") or name.endswith(MANIFEST_SUFFIX):
                    continue
                if entry.is_file():
                    expanded.append(str(path / name))
            continue
        expanded.append(raw)
    return expanded


def _default_out_dir(inputs: list[str]) -> Path:
    first = inputs[0]
    if URL_RE.match(first):
        return _absolute(Path.cwd())
    path = Path(first).expanduser()
    if path.is_dir():
        return _absolute(path)
    return _absolute(path.parent)


class _Stems:
    """Assigns collision-safe output stems for one run (name, name_2, ...)."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.used: dict[str, str] = {}

    def assign(self, desired: str, key: str) -> str:
        base = sanitize_stem(desired) or "source"
        counter = 1
        while True:
            candidate = base if counter == 1 else f"{base}_{counter}"
            owner = self.used.get(candidate)
            if owner is not None:
                if owner == key:
                    return candidate
                counter += 1
                continue
            if self._taken_on_disk(candidate, key):
                counter += 1
                continue
            self.used[candidate] = key
            return candidate

    def _taken_on_disk(self, stem: str, key: str) -> bool:
        """A stem is taken when another source owns it, or when an unowned output exists.

        An existing ``<stem>.md`` (or copied image) without a manifest proving this
        source owns it is never overwritten.
        """
        manifest = self.out_dir / f"{stem}{MANIFEST_SUFFIX}"
        if manifest.is_file():
            try:
                stored = str(json.loads(manifest.read_text(encoding="utf-8")).get("source_path") or "")
            except Exception:  # noqa: BLE001 - unreadable manifest: treat as foreign
                return True
            return (not stored) or source_key(stored) != key
        # An existing output that is not this source's own file is never replaced.
        markdown = self.out_dir / f"{stem}.md"
        if markdown.is_file() and source_key(str(markdown)) != key:
            return True
        return any((self.out_dir / f"{stem}{ext}").is_file() and source_key(str(self.out_dir / f"{stem}{ext}")) != key
                   for ext in plain.IMAGE_SUFFIXES)


ITEM_KEYS = (
    "source", "markdown", "assets_dir", "manifest", "status", "reason", "pages", "chars", "images", "warnings",
)


def _ordered_item(item: dict[str, Any]) -> dict[str, Any]:
    """Return the item with the receipt's canonical key order ("reason" after "status")."""
    return {key: item[key] for key in ITEM_KEYS if key in item}


def _new_item(raw: str) -> dict[str, Any]:
    return {
        "source": raw,
        "markdown": None,
        "assets_dir": None,
        "manifest": None,
        "status": FAILED,
        "pages": None,
        "chars": 0,
        "images": 0,
        "warnings": [],
    }


def _fail_item(item: dict[str, Any], reason: str, *messages: str | None) -> dict[str, Any]:
    item["status"] = FAILED
    item["reason"] = reason
    item["markdown"] = None
    item["assets_dir"] = None
    item["manifest"] = None
    for message in messages:
        if message:
            item["warnings"].append(str(message))
    return item


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_manifest(
    path: Path, item: dict[str, Any], raw: str, source_path: str, kind: str, conversion: Conversion
) -> None:
    data: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "source": raw,
        "source_path": source_path,
        "type": kind,
        "markdown": item["markdown"],
        "assets_dir": item["assets_dir"],
        "pages": item["pages"],
        "chars": item["chars"],
        "images": item["images"],
    }
    data.update(conversion.manifest_extra)
    if conversion.manifest or conversion.assets:
        data["assets"] = conversion.assets
    data["warnings"] = list(item["warnings"])
    _write_json(path, data)


def convert_one(raw: str, out_dir: Path, stems: _Stems) -> dict[str, Any]:
    """Convert a single (already expanded) input and return its receipt item."""
    item = _new_item(raw)
    is_url = bool(URL_RE.match(raw))
    if is_url and not HTTP_RE.match(raw):
        return _fail_item(item, "unsupported_url", "only http:// and https:// URLs are fetched")

    image_target: Path | None = None
    assets_dir: Path | None = None
    try:
        if is_url:
            stem = stems.assign(url_stem(raw), source_key(raw))
            kind = "url"
            manifest_source = raw
            conversion = web.convert_url(raw)
        else:
            path = Path(raw).expanduser()
            if not path.exists():
                return _fail_item(item, "not_found", "input does not exist")
            if not path.is_file():
                return _fail_item(item, "unsupported_type", "input is not a regular file")
            try:
                size = path.stat().st_size
            except OSError as exc:
                return _fail_item(item, "unreadable", f"cannot stat input: {exc}")
            if size > MAX_INPUT_BYTES:
                limit_mb = MAX_INPUT_BYTES // (1024 * 1024)
                return _fail_item(
                    item,
                    "input_too_large",
                    f"input is {size / (1024 * 1024):.1f} MB; the limit is {limit_mb} MB",
                )
            ext = path.suffix.lower()
            kind = ext.lstrip(".") or "file"
            manifest_source = os.path.abspath(os.fspath(path))
            stem = stems.assign(path.stem, source_key(raw))
            assets_dir = out_dir / f"{stem}_files"
            if ext == ".pdf":
                conversion = pdf_backend.convert_pdf(path, assets_dir, f"{stem}_files")
            elif ext in (".html", ".htm"):
                conversion = web.convert_html(path)
            elif ext == ".xlsx":
                conversion = office.convert_xlsx(path)
            elif ext == ".pptx":
                conversion = office.convert_pptx(path)
            elif ext == ".docx":
                conversion = office.convert_docx(path)
            elif ext in plain.TEXT_SUFFIXES:
                conversion = plain.convert_text(path)
            elif ext == ".csv":
                conversion = plain.convert_table(path, ",")
            elif ext == ".tsv":
                conversion = plain.convert_table(path, "\t")
            elif ext in plain.IMAGE_SUFFIXES:
                image_target = out_dir / f"{stem}{ext}"
                if image_target.exists() and image_target.resolve() != path.resolve() \
                        and not _owned_by(out_dir / f"{stem}{MANIFEST_SUFFIX}", source_key(raw)):
                    return _fail_item(item, "output_exists", f"refusing to overwrite {image_target}")
                conversion = plain.copy_image(path, image_target)
            else:
                item["status"] = SKIPPED
                item["reason"] = "unsupported_type"
                item["warnings"].append(f"no converter for '{ext or '(no extension)'}' files")
                return item
    except PdfmError as exc:
        return _fail_item(item, exc.code, exc.message, exc.hint)
    except Exception as exc:  # noqa: BLE001 - one bad input must not abort the run
        return _fail_item(item, "conversion_error", f"{type(exc).__name__}: {exc}")

    item["warnings"].extend(conversion.warnings)
    if conversion.status == FAILED:
        return _fail_item(item, conversion.reason or "conversion_error")
    if conversion.status == SKIPPED:
        item["status"] = SKIPPED
        item["reason"] = conversion.reason or "unsupported_type"
        return item

    try:
        if conversion.status == COPIED:
            manifest_path = out_dir / f"{stem}{MANIFEST_SUFFIX}"
            item["status"] = COPIED
            item["images"] = conversion.images
            _write_manifest(manifest_path, item, raw, manifest_source, kind, conversion)
            item["manifest"] = str(manifest_path)
            return item

        text = conversion.markdown or ""
        markdown_path = out_dir / f"{stem}.md"
        manifest_path = out_dir / f"{stem}{MANIFEST_SUFFIX}"
        if not is_url and _absolute(Path(raw).expanduser()) == _absolute(markdown_path):
            # The input already is the Markdown output: record ownership, leave the file untouched.
            item["status"] = COPIED
            item["markdown"] = str(markdown_path)
            item["chars"] = len(text)
            _write_manifest(manifest_path, item, raw, manifest_source, kind, conversion)
            item["manifest"] = str(manifest_path)
            return item
        if markdown_path.exists() and not _owned_by(manifest_path, source_key(raw)):
            return _fail_item(item, "output_exists", f"refusing to overwrite {markdown_path}")
        markdown_path.write_text(text, encoding="utf-8", newline="\n")
        item["status"] = CONVERTED
        item["markdown"] = str(markdown_path)
        item["pages"] = conversion.pages
        item["chars"] = len(text)
        item["images"] = conversion.images
        has_assets = bool(
            assets_dir is not None
            and conversion.images > 0
            and assets_dir.is_dir()
            and any(assets_dir.iterdir())
        )
        if has_assets and assets_dir is not None:
            item["assets_dir"] = str(assets_dir)
        # Always write a manifest: it proves which source owns the output, so a
        # later run can regenerate in place and a foreign file is never replaced.
        manifest_path = out_dir / f"{stem}{MANIFEST_SUFFIX}"
        _write_manifest(manifest_path, item, raw, manifest_source, kind, conversion)
        item["manifest"] = str(manifest_path)
        return item
    except OSError as exc:
        item.pop("reason", None)
        return _fail_item(item, "write_failed", f"could not write output: {exc}")


def _human(payload: dict[str, Any]) -> str:
    lines: list[str] = []
    for item in payload["items"]:
        status = item["status"]
        parts: list[str] = []
        if item["status"] in (SKIPPED, FAILED) and item.get("reason"):
            parts.append(str(item["reason"]))
        if item.get("pages") is not None:
            parts.append(f"{item['pages']} pages")
        if item["chars"]:
            parts.append(f"{item['chars']} chars")
        if item["images"]:
            parts.append(f"{item['images']} image(s)")
        if item["markdown"]:
            parts.append(f"-> {item['markdown']}")
        if item["manifest"]:
            parts.append(f"manifest: {item['manifest']}")
        if item["warnings"]:
            parts.append(f"{len(item['warnings'])} warning(s)")
        prefix = f"{status:<9} {item['source']}"
        lines.append(prefix + ("  " + ", ".join(parts) if parts else ""))
    counts = {name: 0 for name in (CONVERTED, COPIED, SKIPPED, FAILED)}
    for item in payload["items"]:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    lines.append(
        f"{counts[CONVERTED]} converted, {counts[COPIED]} copied, {counts[SKIPPED]} skipped, "
        f"{counts[FAILED]} failed -> {payload['out_dir']}"
    )
    return "\n".join(lines)


def run(inputs: list[str], out: str | None, json_mode: bool) -> int:
    """Convert every input and emit the receipt. Returns the process exit code."""
    out_dir = _absolute(Path(out).expanduser()) if out else _default_out_dir(inputs)
    if out_dir.exists() and not out_dir.is_dir():
        fail("out_dir_invalid", f"Output path is not a directory: {out_dir}", hint="Pass a directory with -o OUT_DIR.")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        fail("out_dir_invalid", f"Cannot create output directory {out_dir}: {exc}")
    stems = _Stems(out_dir)
    items: list[dict[str, Any]] = []
    for raw in expand_inputs(inputs):
        item = convert_one(raw, out_dir, stems)
        items.append(_ordered_item(item))
        for message in item["warnings"]:
            warn(f"{raw}: {message}")
    ok = all(item["status"] != FAILED for item in items)
    payload = {"ok": ok, "out_dir": str(out_dir), "items": items}
    emit(payload, json_mode, _human(payload))
    return 0 if ok else 1
