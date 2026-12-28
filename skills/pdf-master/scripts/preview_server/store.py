# -*- coding: utf-8 -*-
"""Annotation store shared by the preview server and ``check_annotations.py``.

``<project>/live_preview/annotations.jsonl`` is append-only: creating an
annotation writes one full record with ``status: "pending"``; later status
changes are appended as small ``{"id", "status", "ts"}`` records. Folding the
file in order yields the current state, so history is never rewritten.
"""

from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from pdfm import figures as figures_module
from pdfm.errors import fail
from pdfm.project import Project

ANNOTATION_FILE = "annotations.jsonl"
KINDS: tuple[str, ...] = ("wording", "data", "layout", "style", "figure", "other")
MAX_NOTE = 2000
PUBLIC_FIELDS = ("id", "page", "section", "kind", "note", "ts")
FIGURE_FIELDS = ("request_id", "figure_id", "action", "expected_revision", "draft_digest", "upload",
                 "candidate", "fit", "focus", "aspect", "caption", "alt", "attribution", "license",
                 "no_lock", "preview_token", "preview_context")
_WRITE_LOCK = threading.Lock()


def canonical_parameters(action: Any, source: dict[str, Any]) -> dict[str, Any]:
    """Return canonical action parameters for preview/record comparison.

    Omitted, ``None`` and blank text options normalize to the same absence;
    ``no_lock`` always compares as a boolean (absent means ``False``).
    """
    name = str(action or "").strip().lower()
    keys: list[str] = []
    if name == "replace":
        keys = ["upload", "fit", "focus", "aspect", "caption", "alt", "attribution", "license"]
    elif name == "candidate":
        keys = ["candidate", "fit", "focus", "aspect", "caption", "alt", "attribution", "license"]
    elif name == "crop":
        keys = ["fit", "focus", "aspect"]
    result: dict[str, Any] = {}
    for key in keys:
        value = source.get(key)
        if value is None:
            continue
        if key == "fit" and isinstance(value, str):
            value = value.strip().lower()
            if not value:
                continue
        elif key == "focus":
            if isinstance(value, str):
                parts = [part for part in value.strip().replace(",", " ").split() if part]
            elif isinstance(value, (list, tuple)):
                parts = list(value)
            else:
                parts = []
            try:
                value = [float(parts[0]), float(parts[1])] if len(parts) == 2 else value
            except (TypeError, ValueError):
                pass
        elif key == "aspect":
            normalized = figures_module.normalize_aspect(value)
            if normalized is None:
                continue
            value = normalized
        elif key in ("caption", "alt", "attribution", "license") and isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        elif key in ("upload", "candidate") and isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        result[key] = value
    no_lock = source.get("no_lock", False)
    result["no_lock"] = no_lock if isinstance(no_lock, bool) else bool(no_lock)
    return result


def now_iso() -> str:
    """Return the current local time as an ISO-8601 string."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def annotations_path(project: Project) -> Path:
    return project.live_preview / ANNOTATION_FILE


def new_id() -> str:
    """Return a short random annotation id such as ``ann-1a2b3c4d``."""
    return f"ann-{secrets.token_hex(4)}"


def read_records(project: Project) -> list[dict[str, Any]]:
    """Read every JSON object line; unreadable lines are skipped, never fatal."""
    path = annotations_path(project)
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


def fold(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Fold append-only records into current annotations keyed by id, in creation order."""
    current: dict[str, dict[str, Any]] = {}
    for item in records:
        ann_id = item.get("id")
        if not isinstance(ann_id, str) or not ann_id:
            continue
        if "page" in item and "note" in item:
            entry = {
                "id": ann_id,
                "page": item.get("page"),
                "section": item.get("section"),
                "kind": str(item.get("kind") or "other"),
                "note": str(item.get("note") or ""),
                "ts": str(item.get("ts") or ""),
                "status": str(item.get("status") or "pending"),
            }
            # Old notes stay readable; new figure requests keep their extra fields.
            for key in FIGURE_FIELDS:
                if key in item and item.get(key) is not None:
                    entry[key] = item[key]
            current[ann_id] = entry
        elif ann_id in current and isinstance(item.get("status"), str):
            current[ann_id]["status"] = item["status"]
    return current


def public(item: dict[str, Any]) -> dict[str, Any]:
    """Return the public view of one annotation (figure request fields only when present)."""
    view = {key: item.get(key) for key in PUBLIC_FIELDS}
    for key in FIGURE_FIELDS:
        if key in item:
            view[key] = item[key]
    return view


def summary(project: Project) -> dict[str, Any]:
    """Return pending annotations, applied count and total count."""
    items = list(fold(read_records(project)).values())
    pending = [public(item) for item in items if item.get("status") == "pending"]
    applied = sum(1 for item in items if item.get("status") == "applied")
    return {"pending": pending, "applied": applied, "total": len(items), "items": items}


def _write_line(project: Project, record: dict[str, Any]) -> None:
    path = annotations_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def append_annotation(
    project: Project, *, page: int, section: str | None, kind: str, note: str, **extra: Any
) -> dict[str, Any]:
    """Append one pending annotation record and return it.

    Figure requests add request_id, figure_id, action, expected_revision,
    draft_digest and their action options. Old notes pass no extra fields.
    """
    with _WRITE_LOCK:
        existing = fold(read_records(project))
        ann_id = new_id()
        while ann_id in existing:
            ann_id = new_id()
        record = {
            "id": ann_id,
            "ts": now_iso(),
            "page": page,
            "section": section,
            "kind": kind,
            "note": note,
            "status": "pending",
        }
        for key in FIGURE_FIELDS:
            if key in extra and extra[key] is not None:
                record[key] = extra[key]
        _write_line(project, record)
    return record


def mark_applied(project: Project, ids: list[str]) -> list[str]:
    """Mark known annotation ids as applied; unknown ids fail with ``annotation_not_found``.

    Returns the ids that changed from pending to applied (already-applied ids
    and duplicates are ignored). Validation happens before anything is written.
    """
    with _WRITE_LOCK:
        current = fold(read_records(project))
        unknown = [ann_id for ann_id in ids if ann_id not in current]
        if unknown:
            fail(
                "annotation_not_found",
                "Unknown annotation id: " + ", ".join(unknown) + ".",
                hint="Run check_annotations.py <project> --json to list known ids.",
                details={"ids": unknown},
            )
        marked: list[str] = []
        ts = now_iso()
        for ann_id in ids:
            if ann_id in marked or current[ann_id].get("status") == "applied":
                continue
            _write_line(project, {"id": ann_id, "status": "applied", "ts": ts})
            marked.append(ann_id)
    return marked
