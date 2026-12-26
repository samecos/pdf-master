# -*- coding: utf-8 -*-
"""Guided Mode specification: design_spec.md -> spec_lock.md.

``design_spec.md`` is the single source of truth for restricted choices.
``compile-lock`` validates it and derives the deterministic ``spec_lock.md``
the authoring stage reads. Dimensions the user never restricted stay
unrestricted and are listed as such in the lock.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .errors import fail
from .project import Project, load_page_formats

SPEC_FILE = "design_spec.md"
LOCK_FILE = "spec_lock.md"
LOCK_SCHEMA = "pdf-master-spec-lock/1"

SECTION_RE = re.compile(r"^##\s+(?:§\s*)?([IVX]+)[.\s]+(.+?)\s*$")
FIELD_RE = re.compile(r"^-\s+([^:：]{1,60})[:：]\s*(.*)$")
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
    "III": "Visual Direction",
    "IV": "Typography System",
    "V": "Page Geometry",
    "VI": "Figure & Image Usage",
    "VII": "Component Usage",
    "VIII": "Figure Resource List",
    "IX": "Section Roster",
}
# A canonical tag carries a region or script subtag: zh-CN, en-GB, zh-Hans.
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})+$")
BOOLEANS = ("true", "false")


def parse_spec(text: str) -> dict[str, Any]:
    """Parse a design specification into sections, fields and prohibitions."""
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
    return problems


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
    lines.extend([f"- {name}" for name in unrestricted] if unrestricted else ["- (none)"])
    lines.extend(["", "## forbidden"])
    lines.extend([f"- {item}" for item in data["forbidden"]] if data["forbidden"] else ["- (none)"])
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
        "unrestricted": unrestricted,
        "forbidden": len(data["forbidden"]),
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
