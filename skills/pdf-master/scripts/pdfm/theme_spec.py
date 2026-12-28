# -*- coding: utf-8 -*-
"""Read-only theme specification query (CSS variables, layers and shell hooks).

Used by ``pdf_project.py theme-spec`` so agents never guess ``--*`` variable names
or shell class hooks, and never read ``theme/applied.json`` directly. The module
performs no filesystem writes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import lxml.html

from . import builder, theme as theme_module, tokens as tokens_module
from .paths import SHELLS_DIR, posix

#: Shared sample slot context for rendering shells outside a build (also used by
#: ``template_tool.py`` shell validation so both agree on slot shape).
SAMPLE_CONTEXT: dict[str, Any] = {
    "id": "sec-00", "role": "chapter", "title": "示例标题", "subtitle": "示例副标题", "kicker": "示例眉标",
    "number": "第一章", "body": "<p>正文</p>", "toc": '<nav class="toc"></nav>', "meta_line": "作者 · 2026-01-01",
    "document": {"title": "文档", "author": "作者", "date": "2026-01-01", "version": "v1", "confidentiality": ""},
    "assets": {"logo": ""}, "meta": {},
}

_CSS_DECL_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;{}]+);")


def parse_css_variables(css_text: str) -> dict[str, str]:
    """Parse ``--name: value`` declarations from a ``:root`` CSS block."""
    return {m.group(1): m.group(2).strip() for m in _CSS_DECL_RE.finditer(css_text)}


def _applied_summary(theme_dir: Path) -> dict[str, dict[str, Any]]:
    path = theme_dir / "applied.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    layers = data.get("layers") if isinstance(data, dict) else None
    if not isinstance(layers, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for kind, layer in layers.items():
        if not isinstance(layer, dict):
            continue
        written = layer.get("values")
        if isinstance(written, dict):
            token_keys = sorted(str(p) for p in written.keys())
        else:
            legacy = layer.get("tokens") if isinstance(layer.get("tokens"), dict) else {}
            token_keys = sorted(str(p) for p in legacy.keys())
        out[str(kind)] = {
            "id": str(layer.get("id") or ""),
            "name": str(layer.get("name") or ""),
            "root": str(layer.get("root") or ""),
            "version": str(layer.get("version") or ""),
            "token_paths": token_keys,
            "installed": [str(x) for x in (layer.get("installed") or [])],
        }
    return out


def _render_shell_selectors(shell: Path, role: str) -> dict[str, Any]:
    text = shell.read_text(encoding="utf-8")
    env = builder._env()
    classes: set[str] = set()
    selectors: set[str] = set()
    errors: list[str] = []
    variants = (
        {},
        {"logo": "assets/brand/logo.png", "cover_image": "assets/cover.png", "cover_alt": "Sample cover image"},
    )
    try:
        template = env.from_string(text)
    except Exception as exc:  # noqa: BLE001 - reported in receipt, never raised from a query
        return {"shell": posix(shell), "classes": [], "selectors": [], "errors": [str(exc)[:300]]}
    for assets_extra in variants:
        context = dict(SAMPLE_CONTEXT)
        context["role"] = role
        context["document"] = builder._Slots(dict(SAMPLE_CONTEXT["document"]))
        context["assets"] = builder._Slots({**SAMPLE_CONTEXT["assets"], **assets_extra})
        context["meta"] = builder._Slots(dict(SAMPLE_CONTEXT["meta"]))
        try:
            html = template.render(**context)
        except Exception as exc:  # noqa: BLE001 - reported in receipt
            errors.append(str(exc)[:300])
            continue
        root = lxml.html.fromstring(f"<div>{html}</div>")
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            cls_tokens = (el.get("class") or "").split()
            if cls_tokens:
                classes.update(cls_tokens)
                selectors.add(f"{el.tag}.{'.'.join(cls_tokens)}")
    result: dict[str, Any] = {
        "shell": posix(shell),
        "classes": sorted(classes),
        "selectors": sorted(selectors),
    }
    if errors:
        result["errors"] = errors
    return result


def build_theme_spec(project: Any | None) -> dict[str, Any]:
    """Build the read-only ``theme-spec`` receipt for an optional project."""
    if project is not None:
        loaded = tokens_module.load(project.theme)
        theme_dir: Path | None = project.theme
    else:
        loaded = tokens_module.with_derived(tokens_module.default_tokens())
        theme_dir = None
    variables = parse_css_variables(tokens_module.css_variables(loaded))
    shells: dict[str, dict[str, Any]] = {}
    for role in theme_module.SHELL_ROLES:
        shell = theme_module.shell_path(theme_dir, role) if theme_dir is not None else SHELLS_DIR / f"{role}.html"
        shells[role] = _render_shell_selectors(shell, role)
    sample = SimpleNamespace(role="chapter", index=1, chrome="default", variant="default", break_="page")
    sec_el = lxml.html.fromstring(builder.section_open_tag(sample))
    section_element = {
        "tag": str(sec_el.tag),
        "classes": (sec_el.get("class") or "").split(),
        "attributes": {str(k): str(v) for k, v in sec_el.attrib.items()},
        "volatile_attributes": ["data-pdfm-section"],
    }
    return {
        "ok": True,
        "project": posix(project.root) if project is not None else None,
        "css_variables": variables,
        "variable_count": len(variables),
        "layers": {
            "base": list(theme_module.BASE_LAYERS),
            "theme": list(theme_module.THEME_LAYERS),
        },
        "applied_layers": _applied_summary(theme_dir) if theme_dir is not None else {},
        "shells": shells,
        "section_element": section_element,
    }


def format_human(receipt: dict[str, Any]) -> str:
    """Compact human-readable rendering of a ``theme-spec`` receipt."""
    lines = [f"CSS variables ({receipt['variable_count']}):"]
    lines.extend(f"  {name}: {value}" for name, value in receipt["css_variables"].items())
    lines.append("Base layers: " + ", ".join(receipt["layers"]["base"]))
    lines.append("Theme layers: " + ", ".join(receipt["layers"]["theme"]))
    applied = receipt["applied_layers"]
    if applied:
        lines.append("Applied layers:")
        for kind, info in applied.items():
            lines.append(f"  {kind}: {info['id']} ({len(info['token_paths'])} token paths, root {info['root']})")
    lines.append("Shell classes by role:")
    for role, info in receipt["shells"].items():
        lines.append(f"  {role}: " + (", ".join(info["classes"]) or "(no classes)"))
    sec = receipt["section_element"]
    lines.append("Section element: <" + sec["tag"] + " class=\"" + " ".join(sec["classes"]) + "\" "
                 + " ".join(f"{k}={v}" for k, v in sec["attributes"].items() if k != "class") + ">")
    return "\n".join(lines)
