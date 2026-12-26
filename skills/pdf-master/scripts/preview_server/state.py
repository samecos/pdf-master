# -*- coding: utf-8 -*-
"""Read-only view of what the preview page should show."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pdfm.project import Project

from . import store

PAGE_NAME_RE = re.compile(r"^p(\d{3,})\.png$")


def pages_dir(project: Project) -> Path:
    return project.validation / "preview" / "pages"


def page_numbers(project: Project) -> list[int]:
    """Return sorted page numbers that have rendered PNG previews."""
    directory = pages_dir(project)
    if not directory.is_dir():
        return []
    numbers: set[int] = set()
    for entry in directory.iterdir():
        if not entry.is_file():
            continue
        match = PAGE_NAME_RE.match(entry.name)
        if match:
            numbers.add(int(match.group(1)))
    return sorted(numbers)


def sections(project: Project) -> list[dict[str, str]]:
    """Return ``[{"id", "title", "role"}]`` from build/manifest.json when available."""
    path = project.manifest_path
    if not path.is_file():
        return []
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    raw = manifest.get("sections") if isinstance(manifest, dict) else None
    rows: list[dict[str, str]] = []
    for entry in raw or []:
        if not isinstance(entry, dict):
            continue
        sid = str(entry.get("id") or "").strip()
        if not sid:
            continue
        rows.append({
            "id": sid,
            "title": str(entry.get("title") or ""),
            "role": str(entry.get("role") or ""),
        })
    return rows


def has_draft(project: Project) -> bool:
    return project.draft_pdf.is_file()


def figures(project: Project) -> list[dict[str, Any]]:
    """Return the read-only figure list for the preview (empty when content cannot build)."""
    try:
        import figure_assets

        return figure_assets.preview_figures(project)
    except Exception:  # noqa: BLE001 - preview must keep working without a buildable project
        return []


def draft_digest(project: Project) -> str:
    """Return the digest of the draft the preview is showing."""
    try:
        import figure_assets

        return figure_assets.current_draft_digest(project)
    except Exception:  # noqa: BLE001
        return ""


def page_dpi() -> int:
    """Return the DPI used by the rendered page PNGs so bounds scale correctly."""
    try:
        from pdfm import preview as preview_module

        return int(preview_module.DEFAULT_DPI)
    except Exception:  # noqa: BLE001
        return 110


def collect_state(project: Project) -> dict[str, Any]:
    """Return the payload served by ``GET /api/state``."""
    annotations = store.summary(project)
    return {
        "ok": True,
        "project": project.name,
        "pages": len(page_numbers(project)),
        "sections": sections(project),
        "pending": annotations["pending"],
        "has_draft": has_draft(project),
    }
