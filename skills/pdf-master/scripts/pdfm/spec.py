# -*- coding: utf-8 -*-
"""Guided Mode specification: design_spec.md -> spec_lock.md.

``design_spec.md`` is the single source of truth for user-restricted choices.
``compile-lock`` validates it (including canonical §III fields and preset ids) and
derives the deterministic ``spec_lock.md`` the authoring stage reads. Dimensions
the user never restricted stay unrestricted and are listed per dimension in the
lock, except coarse dimensions already fixed by installed template layers, which
are recorded with their exact written token paths under ``applied_layers`` from
``theme/applied.json`` (read-only; ``compile-lock`` never writes ``theme/``).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .errors import fail
from .paths import builtin_style_ids
from .project import Project, load_page_formats

SPEC_FILE = "design_spec.md"
LOCK_FILE = "spec_lock.md"
LOCK_SCHEMA = "pdf-master-spec-lock/2"

SECTION_RE = re.compile(r"^##\s+(?:§\s*)?([IVX]+)[.\s]+(.+?)\s*$")
FIELD_RE = re.compile(r"^-\s+([^:：]{1,60})[:：]\s*(.*)$")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
CUSTOM_VALUE_RE = re.compile(r"^custom(?:\s*[:：]\s*\S.*)?$", re.I)
REQUIRED_FIELDS = (
    "Document Title",
    "Primary Language",
    "Page Format",
    "Outline Mode",
    "Required Coverage",
    "Figure Acquisition Path",
    "Spec Refinement",
    "Running Chrome",
    "Page Labels",
    "Table of Contents",
    "Bookmark Outline",
    "Tagged PDF",
)
OPTIONAL_SECTIONS = {
    "IV": "Typography System",
    "V": "Page Geometry",
    "VI": "Figure & Image Usage",
    "VII": "Component Usage",
    "VIII": "Figure Resource List",
    "IX": "Section Roster",
}
# Canonical §III field names; lock keys are always ``III.<canonical field>``.
III_MODE = "Mode"
III_STYLE = "Visual Style"
III_COLOR = "Color Scheme"
III_MODE_NOTES = "Mode Notes"
III_STYLE_NOTES = "Style Notes"
III_FIELDS = (III_MODE, III_STYLE, III_COLOR, III_MODE_NOTES, III_STYLE_NOTES)
III_DIMENSIONS = (III_MODE, III_STYLE, III_COLOR)
# Communication mode ids from modes/_index.md (pinned equal by tests).
MODE_IDS = ("pyramid", "briefing", "narrative", "instructional", "showcase")

_III_KEY_ALIASES = {
    "mode": III_MODE,
    "visual style": III_STYLE,
    "color scheme": III_COLOR,
    "color": III_COLOR,
    "mode notes": III_MODE_NOTES,
    "style notes": III_STYLE_NOTES,
    "visual style notes": III_STYLE_NOTES,
}
# Coarse unrestricted dimensions withheld once an applied layer actually writes
# matching token paths; the exact paths always appear under ``## applied_layers``.
APPLIED_DIMENSION_PREFIXES = (
    ("page.", "Page Geometry"),
    ("typography.", "Typography System"),
    ("spacing.", "Typography System"),
    ("color.", III_COLOR),
)
# A canonical tag carries a region or script subtag: zh-CN, en-GB, zh-Hans.
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})+$")
BOOLEANS = ("true", "false")


def parse_spec(text: str) -> dict[str, Any]:
    """Parse a design specification into sections, fields and prohibitions."""
    text = HTML_COMMENT_RE.sub("", text)
    sections: dict[str, dict[str, Any]] = {}
    forbidden: list[str] = []
    current: str | None = None
    in_forbidden = False
    for raw in text.splitlines():
        line = raw.rstrip()
        heading = SECTION_RE.match(line)
        if heading:
            current = heading.group(1)
            sections[current] = {"title": heading.group(2), "fields": {}, "bullets": [], "rows": []}
            in_forbidden = False
            continue
        if line.startswith("## "):
            current = None
            in_forbidden = line[3:].strip().lower().startswith("forbidden")
            continue
        if not line.strip():
            continue
        if in_forbidden and line.lstrip().startswith("-"):
            item = line.lstrip()[1:].strip()
            if item and item.lower() not in ("(none)", "none"):
                forbidden.append(item)
            continue
        if current is None:
            continue
        if line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                sections[current]["rows"].append(cells)
            continue
        field = FIELD_RE.match(line)
        if field:
            sections[current]["fields"][field.group(1).strip()] = field.group(2).strip()
        elif line.lstrip().startswith("-"):
            sections[current]["bullets"].append(line.lstrip()[1:].strip())
    return {"sections": sections, "forbidden": forbidden}


def validate_spec(data: dict[str, Any], project: Project) -> list[str]:
    """Return a list of specification problems (empty when valid)."""
    problems: list[str] = []
    sections = data["sections"]
    if "I" not in sections:
        return ["§I Project Information is missing."]
    fields = sections["I"]["fields"]
    for name in REQUIRED_FIELDS:
        if not fields.get(name, "").strip():
            problems.append(f"§I '{name}' is empty.")
    language = fields.get("Primary Language", "")
    if language and (language == "und" or not LANGUAGE_RE.match(language)):
        problems.append(f"§I 'Primary Language' must be a BCP-47 tag with a region or script subtag "
                        f"such as zh-CN or en-GB, got '{language}'.")
    page_format = fields.get("Page Format", "")
    if page_format and page_format not in load_page_formats():
        problems.append(f"§I 'Page Format' must be a registered format, got '{page_format}'.")
    outline_mode = fields.get("Outline Mode", "")
    if outline_mode and outline_mode not in ("planned", "unrestricted"):
        problems.append("§I 'Outline Mode' must be planned or unrestricted.")
    if outline_mode == "planned" and not sections.get("IX", {}).get("rows"):
        problems.append("§IX Section Roster is required when Outline Mode is planned.")
    for name in ("Spec Refinement", "Table of Contents", "Bookmark Outline", "Tagged PDF"):
        value = fields.get(name, "")
        if value and value.lower() not in BOOLEANS:
            problems.append(f"§I '{name}' must be true or false.")
    sec3 = sections.get("III")
    if sec3:
        for item in sec3.get("bullets", []):
            problems.append(
                f"§III bare list item '{item}' is not a canonical field; write an explicit "
                "'- Mode:', '- Visual Style:' or '- Color Scheme:' line.")
        seen_canon: set[str] = set()
        builtin_styles = builtin_style_ids()
        for raw_key, raw_value in sec3.get("fields", {}).items():
            canon = _iii_canonical_key(raw_key)
            if canon is None:
                problems.append(
                    f"§III unknown field '{raw_key}'; canonical fields are: {', '.join(III_FIELDS)}.")
                continue
            if canon in seen_canon:
                problems.append(f"§III field '{canon}' is specified more than once (key '{raw_key}').")
            seen_canon.add(canon)
            value = raw_value.strip()
            if not value:
                problems.append(
                    f"§III '{canon}' must not be empty; omit the line when the dimension is unrestricted.")
                continue
            if canon == III_MODE:
                if value.lower() not in MODE_IDS and not CUSTOM_VALUE_RE.match(value):
                    problems.append(
                        f"§III 'Mode' value '{value}' must be a built-in mode id "
                        f"({', '.join(MODE_IDS)}) or 'custom' / 'custom: <behaviour>'.")
            elif canon == III_STYLE:
                if value not in builtin_styles and not CUSTOM_VALUE_RE.match(value):
                    problems.append(
                        f"§III 'Visual Style' value '{value}' must be a built-in style preset id "
                        f"({', '.join(builtin_styles)}) or 'custom' / 'custom: <behaviour>'.")
    return problems


def _iii_canonical_key(raw: str) -> str | None:
    norm = re.sub(r"\s+", " ", raw.strip().lower().replace("_", " ").replace("-", " ")).strip()
    return _III_KEY_ALIASES.get(norm)


def _locked_fields(data: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    locked: dict[str, str] = {}
    unrestricted: list[str] = []
    sections = data["sections"]
    for key, value in sections.get("I", {}).get("fields", {}).items():
        if value.strip():
            locked[key] = value.strip()
    for key, value in sections.get("II", {}).get("fields", {}).items():
        if value.strip():
            locked[f"II.{key}"] = value.strip()
    sec3_fields: dict[str, str] = {}
    for raw_key, raw_value in sections.get("III", {}).get("fields", {}).items():
        canon = _iii_canonical_key(raw_key)
        if canon and raw_value.strip():
            sec3_fields[canon] = raw_value.strip()
    for canon in III_FIELDS:
        if canon in sec3_fields:
            value = sec3_fields[canon]
            if canon == III_MODE and value.lower() in MODE_IDS:
                value = value.lower()
            locked[f"III.{canon}"] = value
    for dim in III_DIMENSIONS:
        if dim not in sec3_fields:
            unrestricted.append(dim)
    for roman, title in OPTIONAL_SECTIONS.items():
        section = sections.get(roman)
        if section and (section["fields"] or section["bullets"] or section["rows"]):
            for key, value in section["fields"].items():
                locked[f"{roman}.{key}"] = value
            for index, bullet in enumerate(section["bullets"], start=1):
                locked[f"{roman}.note{index}"] = bullet
        else:
            unrestricted.append(title)
    return locked, unrestricted


def _applied_layer_records(project: Project) -> list[dict[str, Any]]:
    """Read ``theme/applied.json`` (read-only) into per-layer written token paths."""
    path = Path(project.theme) / "applied.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    layers = data.get("layers") if isinstance(data, dict) else None
    if not isinstance(layers, dict):
        return []
    records: list[dict[str, Any]] = []
    for kind, layer in layers.items():
        if not isinstance(layer, dict):
            continue
        written = layer.get("values")
        if isinstance(written, dict):
            keys = list(written.keys())
        else:
            legacy = layer.get("tokens") if isinstance(layer.get("tokens"), dict) else {}
            keys = list(legacy.keys())
        records.append({
            "kind": str(kind),
            "id": str(layer.get("id") or ""),
            "root": str(layer.get("root") or ""),
            "token_paths": sorted(str(p) for p in keys),
            "installed": [str(x) for x in (layer.get("installed") or [])],
        })
    return records


def compile_lock(project: Project) -> dict[str, Any]:
    """Validate ``design_spec.md`` and write ``spec_lock.md`` atomically."""
    spec_path = project.root / SPEC_FILE
    if not spec_path.is_file():
        fail("spec_missing", f"{SPEC_FILE} does not exist in the project root.",
             hint="Run pdf_project.py scaffold-spec, then record the confirmed constraints.")
    text = spec_path.read_text(encoding="utf-8")
    data = parse_spec(text)
    problems = validate_spec(data, project)
    if problems:
        fail("spec_invalid", f"{SPEC_FILE} has {len(problems)} problem(s).",
             hint="Fix every listed problem; unrestricted dimensions must be omitted, not invented.",
             details={"problems": problems})
    locked, unrestricted = _locked_fields(data)
    applied = _applied_layer_records(project)
    fixed_dims: set[str] = set()
    for rec in applied:
        for prefix, label in APPLIED_DIMENSION_PREFIXES:
            if any(p.startswith(prefix) for p in rec["token_paths"]):
                fixed_dims.add(label)
    template_fixed_labels = [name for name in unrestricted if name in fixed_dims]
    effective_unrestricted = [name for name in unrestricted if name not in fixed_dims]
    outline_mode = data["sections"]["I"]["fields"]["Outline Mode"]
    roster = data["sections"].get("IX", {}).get("rows", [])
    lines = [
        f"# spec_lock — {locked.get('Document Title', project.name)}",
        "",
        f"schema: {LOCK_SCHEMA}",
        f"generated: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"source_sha256: {hashlib.sha256(text.encode('utf-8')).hexdigest()}",
        f"outline_mode: {outline_mode}",
        "",
        "## locked",
    ]
    lines.extend(f"- {key}: {value}" for key, value in locked.items())
    lines.extend(["", "## unrestricted"])
    lines.extend([f"- {name}" for name in effective_unrestricted] if effective_unrestricted else ["- (none)"])
    lines.extend(["", "## forbidden"])
    lines.extend([f"- {item}" for item in data["forbidden"]] if data["forbidden"] else ["- (none)"])
    lines.extend(["", "## applied_layers"])
    if not applied:
        lines.append("- (none)")
    for rec in applied:
        lines.append(f"- kind: {rec['kind']}")
        lines.append(f"  id: {rec['id']}")
        lines.append(f"  root: {rec['root']}")
        lines.append("  fixed_tokens: " + (", ".join(rec["token_paths"]) or "(none)"))
        lines.append("  installed: " + (", ".join(rec["installed"]) or "(none)"))
    if roster:
        lines.extend(["", "## roster", "", "| " + " | ".join(roster[0]) + " |",
                      "| " + " | ".join("---" for _ in roster[0]) + " |"])
        lines.extend("| " + " | ".join(row) + " |" for row in roster[1:])
    lock_path = project.root / LOCK_FILE
    temporary = lock_path.with_suffix(".md.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(lock_path)
    return {
        "path": project.rel(lock_path),
        "outline_mode": outline_mode,
        "roster_rows": max(0, len(roster) - 1),
        "locked_fields": len(locked),
        "unrestricted": effective_unrestricted,
        "forbidden": len(data["forbidden"]),
        "applied_layers": [
            {"kind": rec["kind"], "id": rec["id"], "root": rec["root"],
             "token_paths": len(rec["token_paths"]), "installed": len(rec["installed"])}
            for rec in applied
        ],
        "applied_fixed_unrestricted": template_fixed_labels,
    }


def reconstruct(project: Project, manifest: dict[str, Any]) -> Path:
    """Write ``analysis/design_spec.as-built.md`` from the built manifest."""
    document = manifest.get("document", {})
    tokens = manifest.get("page", {})
    lines = [
        f"# {document.get('title') or project.name} — Design Specification (as built)",
        "",
        "> Reconstructed from build/manifest.json. This file is an archive, not an input.",
        "",
        "## §I Project Information",
        f"- Document Title: {document.get('title', '')}",
        f"- Primary Language: {document.get('language', '')}",
        f"- Page Format: {tokens.get('format', '')} ({tokens.get('orientation', 'portrait')})",
        "- Outline Mode: as built",
        f"- Required Coverage: {manifest['stats']['sections']} sections, "
        f"{manifest['stats']['chars']} characters, {manifest['stats']['figures']} figures, "
        f"{manifest['stats']['tables']} tables",
        "",
        "## §IX Section Roster",
        "",
        "| # | id | role | title | number | chars | figures | tables |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for section in manifest["sections"]:
        lines.append(
            f"| {section['index']} | {section['id']} | {section['role']} | {section['title']} | "
            f"{section['number']} | {section['chars']} | {section['figures']} | {section['tables']} |"
        )
    target = project.analysis / "design_spec.as-built.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
