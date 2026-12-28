# -*- coding: utf-8 -*-
"""Filesystem anchors for the skill package.

Every runtime path is resolved from this file's location, never from the
current working directory, so commands work from any harness.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = PACKAGE_DIR.parent
SKILL_DIR = SCRIPTS_DIR.parent
REPO_ROOT = SKILL_DIR.parent.parent
TEMPLATES_DIR = SKILL_DIR / "templates"
DATA_DIR = PACKAGE_DIR / "data"
CSS_DIR = PACKAGE_DIR / "css"
SHELLS_DIR = PACKAGE_DIR / "shells"

PROJECT_ENV = "PDF_MASTER_PROJECT_PATH"
PROJECTS_DIR_ENV = "PDF_MASTER_PROJECTS_DIR"


def projects_root() -> Path:
    """Return the default parent directory for new projects.

    Inside a repository checkout that ships ``projects/`` the repository owns
    new projects; a skill-only installation falls back to the working folder.
    """
    override = os.environ.get(PROJECTS_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    if (REPO_ROOT / "projects").is_dir() and (SKILL_DIR / "SKILL.md").is_file():
        return REPO_ROOT / "projects"
    return Path.cwd() / "projects"


def skill_path(*parts: str) -> Path:
    """Return an absolute path inside the skill directory."""
    return SKILL_DIR.joinpath(*parts)


def package_path(*parts: str) -> Path:
    """Return an absolute path inside this package."""
    return PACKAGE_DIR.joinpath(*parts)


def posix(path: Path | str) -> str:
    """Return a forward-slash string for receipts and manifests."""
    return str(path).replace("\\", "/")


@lru_cache(maxsize=1)
def builtin_style_ids() -> tuple[str, ...]:
    """Return built-in style preset ids from styles_index.json (index order)."""
    path = TEMPLATES_DIR / "styles" / "styles_index.json"
    if not path.is_file():
        return ()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    return tuple(str(entry["id"]) for entry in data.get("entries", []) if entry.get("id"))
