# -*- coding: utf-8 -*-
"""Project state model.

A project directory is the collaboration medium between the human, the agent
and the harness: it holds sources, authored content, the resolved theme,
derived build artifacts, validation evidence and final exports.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import log
from .errors import fail
from .paths import DATA_DIR, posix, projects_root

SCHEMA = "pdf-master-project/1"
PROJECT_FILE = "project.json"
DIRECTORIES = (
    "sources",
    "analysis",
    "content",
    "theme",
    "assets",
    "build",
    "validation",
    "exports",
    "live_preview",
    "backup",
    "confirm",
)
MODES = ("quick", "guided")


def default_document() -> dict[str, Any]:
    return {
        "title": "",
        "subtitle": "",
        "author": "",
        "date": "",
        "version": "",
        "confidentiality": "",
        "language": "zh-CN",
        "subject": "",
        "keywords": [],
    }


def default_project_data(name: str, mode: str, page_format: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "name": name,
        "slug": slugify(name),
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": mode,
        "page": {"format": page_format},
        "document": default_document(),
        "templates": {"style": None, "layout": None, "brand": None, "deck": None},
        "confirmation": {"surface": "none", "stage1": None, "stage2": None},
    }


def slugify(name: str) -> str:
    """Return a filesystem-safe stem that keeps CJK, letters and digits."""
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "-", name.strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-.")
    return cleaned or "document"


def load_page_formats() -> dict[str, dict[str, float]]:
    data = json.loads((DATA_DIR / "page_formats.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def normalize_format(value: str) -> str:
    formats = load_page_formats()
    key = value.strip()
    for candidate in formats:
        if candidate.lower() == key.lower():
            return candidate
    fail(
        "unknown_page_format",
        f"Unknown page format '{value}'.",
        hint="Registered formats: " + ", ".join(sorted(formats)) + " (see pdf_project.py doctor --json).",
    )


@dataclass
class Project:
    """A loaded project directory."""

    root: Path
    data: dict[str, Any] = field(default_factory=dict)

    # -- directories -----------------------------------------------------
    @property
    def content(self) -> Path:
        return self.root / "content"

    @property
    def theme(self) -> Path:
        return self.root / "theme"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def build(self) -> Path:
        return self.root / "build"

    @property
    def validation(self) -> Path:
        return self.root / "validation"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def sources(self) -> Path:
        return self.root / "sources"

    @property
    def analysis(self) -> Path:
        return self.root / "analysis"

    @property
    def live_preview(self) -> Path:
        return self.root / "live_preview"

    @property
    def backup(self) -> Path:
        return self.root / "backup"

    @property
    def confirm(self) -> Path:
        return self.root / "confirm"

    @property
    def draft_pdf(self) -> Path:
        return self.build / "draft.pdf"

    @property
    def document_html(self) -> Path:
        return self.build / "document.html"

    @property
    def manifest_path(self) -> Path:
        return self.build / "manifest.json"

    @property
    def report_path(self) -> Path:
        return self.validation / "report.json"

    # -- metadata --------------------------------------------------------
    @property
    def name(self) -> str:
        return str(self.data.get("name") or self.root.name)

    @property
    def slug(self) -> str:
        return str(self.data.get("slug") or slugify(self.name))

    @property
    def mode(self) -> str:
        return str(self.data.get("mode") or "quick")

    @property
    def document(self) -> dict[str, Any]:
        doc = self.data.setdefault("document", default_document())
        for key, value in default_document().items():
            doc.setdefault(key, value)
        return doc

    @property
    def page_format(self) -> str:
        return str(self.data.get("page", {}).get("format") or "A4")

    def rel(self, path: Path) -> str:
        """Return a project-relative POSIX path when possible."""
        try:
            return posix(path.resolve().relative_to(self.root.resolve()))
        except Exception:  # noqa: BLE001 - outside the project
            return posix(path)

    def ensure_dirs(self) -> None:
        for name in DIRECTORIES:
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / PROJECT_FILE).write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def record(self, tool: str, argv: list[str] | None = None, outcome: dict[str, Any] | None = None,
               status: str = "ok") -> None:
        log.record(self.root, tool, argv, outcome, status)


def load(path: str | Path) -> Project:
    """Load a project directory or fail with a precise code."""
    root = Path(path).expanduser()
    if not root.exists():
        fail("project_not_found", f"Project path does not exist: {root}", hint="Run pdf_project.py init <name> first.")
    if root.is_file() and root.name == PROJECT_FILE:
        root = root.parent
    project_file = root / PROJECT_FILE
    if not project_file.is_file():
        fail(
            "not_a_project",
            f"No {PROJECT_FILE} in {root}.",
            hint="Pass a project directory created by pdf_project.py init.",
        )
    try:
        data = json.loads(project_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail("project_json_invalid", f"{PROJECT_FILE} is not valid JSON: {exc}", hint="Repair the file or re-init.")
    if data.get("schema") != SCHEMA:
        fail(
            "project_schema_unknown",
            f"Unsupported project schema: {data.get('schema')!r}.",
            hint=f"Expected {SCHEMA!r}.",
        )
    return Project(root=root.resolve(), data=data)


def init(
    name: str,
    mode: str = "quick",
    page_format: str = "A4",
    directory: str | Path | None = None,
    language: str | None = None,
) -> Project:
    """Create a new project directory and return it."""
    if mode not in MODES:
        fail("unknown_mode", f"Unknown mode '{mode}'.", hint="Use quick or guided.")
    fmt = normalize_format(page_format)
    parent = Path(directory).expanduser() if directory else projects_root()
    stamp = datetime.now().strftime("%Y%m%d")
    stem = slugify(name)
    folder = f"{stem}_{fmt}_{stamp}" if directory is None else f"{stem}_{stamp}"
    root = parent / folder
    if root.exists():
        fail("project_exists", f"Project directory already exists: {root}", hint="Choose another name or pass --dir.")
    project = Project(root=root, data=default_project_data(name, mode, fmt))
    if language:
        project.document["language"] = language
    project.ensure_dirs()
    project.save()
    return project


def backup_target(project: Project, label: str = "") -> Path:
    """Return a fresh, unused backup directory path without creating it."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = f"{stamp}-{label}" if label else stamp
    target = project.backup / stem
    index = 2
    while target.exists():
        target = project.backup / f"{stem}-{index}"
        index += 1
    return target


def snapshot(project: Project, label: str = "", target: Path | None = None) -> Path:
    """Copy authored state (content, theme, assets, project.json) into backup/ or an explicit target."""
    target = target or backup_target(project, label)
    target.mkdir(parents=True, exist_ok=True)
    for name in ("content", "theme", "assets"):
        src = project.root / name
        if src.is_dir():
            shutil.copytree(src, target / name, dirs_exist_ok=True)
    shutil.copy2(project.root / PROJECT_FILE, target / PROJECT_FILE)
    return target
