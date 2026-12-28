# -*- coding: utf-8 -*-
"""Static checks on the built document.

These run before any browser is launched: vocabulary violations recorded by
the builder, identifier integrity, asset existence, offline determinism and a
few structural expectations for long-form documents.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import lxml.html

from . import pagemap, tokens as tokens_module
from .paths import CSS_DIR
from .project import Project
from .vocabulary import issue

EXTERNAL_RE = re.compile(r"^(https?:)?//", re.I)
WINDOWS_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
URL_RE = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)
IMPORT_RE = re.compile(r"@import\s", re.I)
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
PAGE_RULE_RE = re.compile(r"@page\b", re.I)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
VAR_NO_FALLBACK_RE = re.compile(r"var\(\s*(--[a-zA-Z0-9_-]+)\s*\)", re.I)
CUSTOM_PROP_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:")
THEME_LAYER_FILES = ("layout.css", "style.css", "brand.css", "deck.css", "overrides.css")


def _local_reference(value: str) -> str | None:
    """Return the project-relative path for a build-relative local reference."""
    value = value.strip()
    if not value or value.startswith("#") or value.startswith("data:"):
        return None
    if EXTERNAL_RE.match(value) or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value):
        return None
    if value.startswith("../"):
        return value[3:].split("#", 1)[0].split("?", 1)[0]
    return None


def run(project: Project, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Return static issues for the built document."""
    issues: list[dict[str, Any]] = list(manifest.get("content_issues", []))
    if not project.document_html.is_file():
        issues.append(issue("document_missing", "build/document.html does not exist.",
                            hint="Run build_document.py."))
        return issues

    root = lxml.html.fromstring(project.document_html.read_text(encoding="utf-8"))
    seen_ids: dict[str, int] = {}
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        element_id = element.get("id")
        if element_id:
            seen_ids[element_id] = seen_ids.get(element_id, 0) + 1
    for element_id, count in seen_ids.items():
        if count > 1:
            issues.append(issue("duplicate_id", f"Id '{element_id}' is used {count} times.", f"#{element_id}"))

    sections = {s["id"]: s for s in manifest["sections"]}
    for element in root.iter("img", "a"):
        if not isinstance(element.tag, str):
            continue
        attr = "src" if element.tag == "img" else "href"
        value = (element.get(attr) or "").strip()
        selector = f'{element.tag}[{attr}="{value}"]'
        if element.tag == "img" and EXTERNAL_RE.match(value):
            issues.append(issue("external_resource", f"Image '{value}' loads from the network.", selector,
                                hint="Copy the asset into assets/ and reference it locally."))
            continue
        if element.tag == "img" and value and not value.startswith(("../", "#", "data:", "/")) \
                and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value) and not WINDOWS_ABS_RE.match(value):
            issues.append(issue("unresolved_reference",
                                f"Image '{value}' is not resolved against the project root.", selector,
                                hint="Reference project assets as assets/<file>; the builder rewrites them for build/."))
            continue
        local = _local_reference(value)
        if local is not None and not (project.root / local).resolve().is_relative_to(project.root.resolve()):
            issues.append(issue("asset_outside_project",
                                f"Reference '{value}' resolves outside the project root.", selector,
                                hint="Use a project-relative path such as assets/<file>."))
            continue
        if local is None:
            if element.tag == "a":
                if value.startswith("http://"):
                    issues.append(issue("insecure_link", f"Link '{value}' uses http://.", selector,
                                        hint="Prefer https://."))
                elif value and not value.startswith("#") and not re.match(r"^(https|mailto|tel):", value):
                    issues.append(issue("unusual_link", f"Link '{value}' uses an unusual scheme.", selector))
            continue
        target = project.root / local
        if not target.is_file():
            issues.append(issue("missing_asset", f"Referenced file '{local}' does not exist.", selector,
                                hint="Paths are project-relative, for example assets/chart.png."))
        elif element.tag == "a" and target.suffix.lower() not in (".html", ".htm", ".pdf"):
            issues.append(issue("local_file_link", f"Link points to a local file '{local}'.", selector))

    for anchor in root.iter("a"):
        href = (anchor.get("href") or "").strip()
        if href.startswith("#") and href[1:] and href[1:] not in seen_ids:
            issues.append(issue("broken_anchor", f"Internal link '#{href[1:]}' has no target.",
                                f'a[href="{href}"]'))

    for section in root.iter("section"):
        if not isinstance(section.tag, str) or section.get("data-pdfm-section") is None:
            continue
        index = int(section.get("data-pdfm-section"))
        record = manifest["sections"][index - 1] if index <= len(manifest["sections"]) else None
        sid = record["id"] if record else f"#{index}"
        levels = [int(h.tag[1]) for h in section.iter("h2", "h3", "h4", "h5", "h6") if isinstance(h.tag, str)]
        previous = 1
        for level in levels:
            if level > previous + 1:
                issues.append(issue("heading_level_skip",
                                    f"Section '{sid}' jumps from h{previous} to h{level}.", section=sid))
            previous = level
        text = re.sub(r"\s+", "", "".join(section.itertext()))
        has_media = section.findall(".//img") or section.findall(".//svg")
        if not text and not has_media:
            issues.append(issue("empty_section", f"Section '{sid}' has no text and no figure.", section=sid))
        toc_navs = [nav for nav in section.iter("nav") if nav.get("data-pdfm-toc") == "1"]
        if len(toc_navs) > 1:
            record = issue(
                "duplicate_toc",
                f"Section '{sid}' renders {len(toc_navs)} table-of-contents blocks.",
                f'section[data-pdfm-section="{index}"]',
                "Remove the '<!-- pdfm:toc -->' directive when the role: toc shell already renders '{{ toc }}'.",
                section=sid,
            )
            record["severity"] = "warning"
            issues.append(record)

    section_records = manifest["sections"]
    loaded_tokens = tokens_module.load(project.theme)
    regimes = pagemap.label_regimes(section_records, loaded_tokens)
    for index in range(1, len(section_records)):
        previous, current = section_records[index - 1], section_records[index]
        before, after = regimes[index - 1], regimes[index]
        if (previous["role"] == current["role"] and before.get("key") != after.get("key")
                and after.get("style") not in (None, "none") and before.get("style") == after.get("style")
                and int(after.get("start", 1)) == 1):
            record = issue(
                "page_label_restart",
                f"Section '{current['id']}' restarts {after['style']} page labels at 1 after the adjacent "
                f"same-role section '{previous['id']}'.",
                section=current["id"],
                hint="Use label: inherit consistently or make the page_labels token regime explicit.",
            )
            record["severity"] = "warning"
            issues.append(record)

    # Also catch restarts separated by intervening `label: none` sections, which
    # the adjacent-section pass above skips because the none regime shows no label.
    index = 0
    while index < len(section_records):
        if section_records[index].get("label") != "none":
            index += 1
            continue
        start_none = index
        while index < len(section_records) and section_records[index].get("label") == "none":
            index += 1
        end_none = index
        if start_none == 0 or end_none >= len(section_records):
            continue
        previous, current = section_records[start_none - 1], section_records[end_none]
        before, after = regimes[start_none - 1], regimes[end_none]
        if (previous["role"] == current["role"] and before.get("key") != after.get("key")
                and after.get("style") not in (None, "none") and before.get("style") == after.get("style")
                and int(after.get("start", 1)) == 1):
            record = issue(
                "page_label_restart",
                f"Section '{current['id']}' restarts {after['style']} page labels at 1 after 'label: none' "
                f"sections break away from '{previous['id']}', repeating earlier page numbers.",
                section=current["id"],
                hint="Use label: inherit after label: none to resume numbering continuously.",
            )
            record["severity"] = "warning"
            issues.append(record)

    toc_sections = [s for s in manifest["sections"] if s["role"] == "toc"]
    if toc_sections and not manifest["toc"]:
        issues.append(issue("toc_empty", "A table-of-contents section exists but no entries qualify.",
                            hint="Set 'toc: true' on at least one section or remove the toc section."))
    if len(manifest["sections"]) >= 4 and not any(s["role"] == "cover" for s in manifest["sections"]):
        record = issue("no_cover", "The document has four or more sections but no cover section.",
                       hint="A cover is optional when the user or brief omits one; add a role: cover section only if a cover is wanted.")
        record["severity"] = "warning"
        issues.append(record)

    document = manifest.get("document", {})
    if not str(document.get("title") or "").strip():
        issues.append(issue("document_title_missing", "document.title is empty; PDF metadata will lack a title.",
                            hint="pdf_project.py meta <project> --set title=..."))

    theme_texts: dict[str, str] = {}
    for name in THEME_LAYER_FILES:
        path = project.theme / name
        if path.is_file():
            theme_texts[name] = path.read_text(encoding="utf-8")

    defined_vars = {m.group(1) for m in CUSTOM_PROP_RE.finditer(tokens_module.css_variables(loaded_tokens))}
    for base_name in ("base.css", "components.css"):
        base_path = CSS_DIR / base_name
        if base_path.is_file():
            base_text = CSS_COMMENT_RE.sub("", base_path.read_text(encoding="utf-8"))
            defined_vars.update(m.group(1) for m in CUSTOM_PROP_RE.finditer(base_text))
    for text in theme_texts.values():
        defined_vars.update(m.group(1) for m in CUSTOM_PROP_RE.finditer(CSS_COMMENT_RE.sub("", text)))

    for name, text in theme_texts.items():
        if IMPORT_RE.search(text):
            issues.append(issue("css_import", f"theme/{name} uses @import; inline the CSS instead."))
        for url in URL_RE.findall(text):
            if EXTERNAL_RE.match(url) or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
                issues.append(issue("external_resource", f"theme/{name} loads '{url}' from the network."))
            elif not (project.root / url.split("#", 1)[0]).is_file():
                issues.append(issue("missing_asset", f"theme/{name} references missing file '{url}'."))
        clean = CSS_COMMENT_RE.sub("", text)
        for match in HEX_RE.findall(clean):
            issues.append(issue("raw_color_in_theme",
                                f"theme/{name} hard-codes the colour {match}; use a token variable.",
                                hint="Move colours into theme.json or reference var(--color-…)."))
            break
        if PAGE_RULE_RE.search(clean):
            issues.append(issue("page_rule_in_theme",
                                f"theme/{name} writes an @page rule; page rules are generated from tokens.",
                                hint="Set page.format, page.margin and page.gutter in theme.json instead of @page."))
        reported_vars: set[str] = set()
        for var_name in VAR_NO_FALLBACK_RE.findall(clean):
            if var_name not in defined_vars and var_name not in reported_vars:
                reported_vars.add(var_name)
                record = issue(
                    "undefined_css_var",
                    f"theme/{name} references undefined custom property {var_name} without a fallback.",
                    hint="Run pdf_project.py theme-spec --json to list projected CSS variables.",
                )
                record["severity"] = "warning"
                issues.append(record)
    return issues
