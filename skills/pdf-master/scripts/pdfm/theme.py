# -*- coding: utf-8 -*-
"""Theme directory resolution.

A project's ``theme/`` holds the resolved token set plus the CSS layers and
section shells installed from template workspaces. The skill's own base CSS
and default shells are always present underneath.
"""

from __future__ import annotations

from pathlib import Path

from . import tokens as tokens_module
from .paths import CSS_DIR, SHELLS_DIR

#: Project CSS layers, applied after the skill base layers, in this order.
THEME_LAYERS = ("layout.css", "style.css", "brand.css", "deck.css", "overrides.css")
BASE_LAYERS = ("base.css", "components.css")
SHELL_ROLES = ("cover", "toc", "frontmatter", "chapter", "appendix", "colophon", "fullbleed")


def ensure(theme_dir: Path) -> Path:
    """Create ``theme/theme.json`` with non-derived defaults when it does not exist."""
    path = theme_dir / tokens_module.THEME_FILE
    if not path.is_file():
        tokens_module.save(theme_dir, tokens_module.default_tokens())
    return path


def css_layers(theme_dir: Path) -> list[tuple[str, str]]:
    """Return ordered ``(name, text)`` CSS layers for the document."""
    layers: list[tuple[str, str]] = []
    for name in BASE_LAYERS:
        layers.append((f"pdfm/{name}", (CSS_DIR / name).read_text(encoding="utf-8")))
    for name in THEME_LAYERS:
        path = theme_dir / name
        if path.is_file():
            layers.append((f"theme/{name}", path.read_text(encoding="utf-8")))
    return layers


def shell_path(theme_dir: Path, role: str) -> Path:
    """Resolve the section shell for a role: project layout first, then built-in."""
    project_shell = theme_dir / "layout" / f"{role}.html"
    if project_shell.is_file():
        return project_shell
    builtin = SHELLS_DIR / f"{role}.html"
    if builtin.is_file():
        return builtin
    return SHELLS_DIR / "chapter.html"


def fonts_dir(theme_dir: Path) -> Path:
    return theme_dir / "fonts"
