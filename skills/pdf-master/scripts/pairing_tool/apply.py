# -*- coding: utf-8 -*-
"""Apply a confirmed pairing choice to a project's theme files.

Scope of writes (registered in references/artifact-ownership.md):
- template layers through ``template_tool.apply_layers`` (when ``style`` names a
  built-in preset and ``install_style`` is true; never ``--with-skeleton``);
- ``theme/theme.json`` token overrides through ``tokens.save`` (replayed after
  the layer apply so explicit choices are not overwritten by layer defaults);
- only the marked ``pdfm:pairing`` block inside ``theme/overrides.css`` (user CSS
  outside the markers is preserved byte for byte; the file is never deleted).

This module never writes ``content/``, ``confirm/``, ``design_spec.md``,
``spec_lock.md`` or anything under ``build/``. Cover and TOC section file changes
are returned in ``content_plan`` for the agent to author.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from pdfm import tokens as tokens_module
from pdfm.errors import fail
from pdfm.paths import posix
from pdfm.project import Project

import template_tool as template_tool_module

from . import options

TOOL = "pairing_tool.py"
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def _assert_safe_css_rules(block_text: str, defined_vars: set[str]) -> None:
    """Machine-enforce shared-standards §4 CSS rules on generated managed CSS."""
    if not block_text:
        return
    if HEX_RE.search(block_text):
        fail("pairing_css_unsafe", "Generated pairing CSS contains a literal hex colour.")
    lowered = block_text.lower()
    for forbidden in ("@import", "@page", "url("):
        if forbidden in lowered:
            fail("pairing_css_unsafe", f"Generated pairing CSS contains forbidden construct '{forbidden}'.")
    for match in re.finditer(r"var\(\s*(--[a-zA-Z0-9_-]+)", block_text):
        if match.group(1) not in defined_vars:
            fail("pairing_css_unsafe", f"Undefined CSS variable reference '{match.group(1)}'.")


def _write_text_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.pairing-{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _existing_managed_rules(existing_css: str | None) -> list[str]:
    """Read pairing rule lines from an on-disk managed block without modifying it."""
    if not existing_css:
        return []
    b = existing_css.find(options.PAIRING_CSS_BEGIN)
    e = existing_css.find(options.PAIRING_CSS_END)
    if b < 0 or e <= b:
        return []
    inner = existing_css[b + len(options.PAIRING_CSS_BEGIN):e]
    rules: list[str] = []
    for line in inner.splitlines():
        s = line.strip()
        if not s or s.startswith("/*") or not s.endswith("}"):
            continue
        rules.append(s)
    return rules


def apply_choice(
    project: Project,
    choice: dict[str, Any],
    *,
    install_style: bool = True,
    write_css: bool = True,
    argv: list[str] | None = None,
) -> dict[str, Any]:
    """Apply pairing choices to one project and return the structured receipt."""
    c = options.normalize_choice(choice)

    # Preflight everything fallible that does not depend on the new layer BEFORE
    # any theme write (marker structure, CSS rule safety, content role scan).
    rules = options.css_rules_for(c)
    block_text = options.render_managed_css_block(c)
    defined_vars = {
        m.group(1) for m in re.finditer(r"(--[a-zA-Z0-9_-]+)\s*:",
                                        tokens_module.css_variables(tokens_module.load(project.theme)))
    }
    _assert_safe_css_rules(block_text, defined_vars)

    overrides_path = project.theme / "overrides.css"
    existing_css: str | None = None
    if overrides_path.is_file():
        try:
            existing_css = overrides_path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            fail("pairing_css_unsafe", "theme/overrides.css is not valid UTF-8.")
        except OSError as exc:
            fail("pairing_css_unsafe", f"Could not read theme/overrides.css: {exc}")
    new_css, css_changed = options.merge_managed_css(existing_css, c) if write_css else (existing_css, False)
    content_plan = options.content_plan_for(project, c)

    style_summary: dict[str, Any] = {
        "id": c["style"],
        "name": c["style"],
        "root": None,
        "installed": False,
    }
    template_receipt: dict[str, Any] | None = None
    if install_style and c["style"] != options.STYLE_CURRENT:
        entry = options.resolve_style_entry(c["style"])
        root = Path(entry["root"])
        # apply_layers validates the workspace in memory before writing any file,
        # replays retained layers in PRECEDENCE order and never touches content/
        # when with_skeleton=False. Passing an absolute root honours routing §6.
        template_receipt = template_tool_module.apply_layers(
            project, {"style": root}, with_skeleton=False
        )
        style_summary = {
            "id": entry["id"],
            "name": entry["name"],
            "root": posix(root),
            "installed": True,
        }
    else:
        existing = project.data.get("templates", {}) if isinstance(project.data.get("templates"), dict) else {}
        style_info = existing.get("style") if isinstance(existing, dict) else None
        if isinstance(style_info, dict) and style_info.get("id"):
            style_summary = {
                "id": str(style_info["id"]),
                "name": str(style_info.get("name") or style_info["id"]),
                "root": style_info.get("root"),
                "installed": False,
                "kept_existing": True,
            }

    token_changes = options.apply_tokens_to_theme(project.theme, c)

    retained_rules = _existing_managed_rules(existing_css)
    overrides_info: dict[str, Any] = {
        "path": "theme/overrides.css",
        "written": False,
        "rules": rules if write_css else retained_rules,
        "managed_block_active": bool(rules) if write_css else bool(retained_rules),
    }
    if write_css and css_changed and new_css is not None:
        project.theme.mkdir(parents=True, exist_ok=True)
        _write_text_atomic(overrides_path, new_css)
        overrides_info["written"] = True

    effective = tokens_module.load(project.theme)

    receipt: dict[str, Any] = {
        "ok": True,
        "schema": options.RECEIPT_SCHEMA,
        "action": "apply",
        "project": posix(project.root),
        "mode": project.mode,
        "choice": c,
        "style": style_summary,
        "token_changes": token_changes,
        "overrides_css": overrides_info,
        "content_plan": content_plan,
        "effective": {
            "body_family": effective["typography"]["body"]["family"],
            "heading_family": effective["typography"]["heading"]["family"],
            "body_size_pt": effective["typography"]["body"]["size"],
            "line_height": effective["typography"]["body"]["line_height"],
            "numbering_chapter": effective["numbering"]["chapter"],
            "accent": effective["color"]["accent"],
            "toc_depth": effective["toc"]["depth"],
            "outline_exclude_roles": effective["outline"]["exclude_roles"],
        },
        "boundary": {
            "writes_content": False,
            "writes_confirm": False,
            "writes_design_spec": False,
            "writes_build": False,
        },
    }
    project.record(
        TOOL,
        argv if argv is not None else sys.argv[1:],
        {
            "action": "apply",
            "mode": project.mode,
            "style": style_summary["id"],
            "token_paths": [item["path"] for item in token_changes][:20],
            "cover_page": c["cover_page"],
            "toc_page": c["toc_page"],
            "toc_depth": c["toc_depth"],
        },
        status="ok",
    )
    return receipt
