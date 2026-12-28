# -*- coding: utf-8 -*-
"""Document builder.

Turns ``content/`` plus ``theme/`` into the project-canonical paged HTML
(``build/document.html``) and a manifest that records every structural fact
the renderer, the checker and the human need: sections, headings, table-of-
contents entries, assets, links and content-contract issues.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

import lxml.html
from jinja2 import Environment, StrictUndefined

from . import figures as figures_module, frontmatter, markdown, pagemap, theme as theme_module, \
    tokens as tokens_module, vocabulary
from .errors import fail
from .paths import CSS_DIR, PACKAGE_DIR, posix
from .project import PROJECT_FILE, Project

MANIFEST_SCHEMA = "pdf-master-manifest/1"
INPUT_SCHEMA = "pdf-master-inputs/1"
FIGURES_FILE = "figures.json"
CONTENT_SUFFIXES = (".md", ".html")
PREFIX_RE = re.compile(r"^(\d{1,4})(?=[-_.\s]|$)")
ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
TOC_PLACEHOLDER_RE = re.compile(r'<nav[^>]*data-pdfm-toc="1"[^>]*></nav>')
CAPTION_RE = re.compile(r"^(图|表|Figure|Fig\.|Table)\s*(\d+)", re.I)
TODO_RE = re.compile(r"<!--\s*pdfm:todo\b(.*?)-->", re.S | re.I)
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
WINDOWS_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
CSS_URL_RE = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)
CSS_URL_PARTS_RE = re.compile(r"""url\(\s*(?P<q>['"]?)(?P<u>.*?)(?P=q)\s*\)""", re.I)
FONT_MIME = {".ttf": "font/ttf", ".otf": "font/otf"}
CN_DIGITS = "零一二三四五六七八九"


@dataclass
class Section:
    """One authored content file and its resolved structure."""

    index: int
    file: str
    id: str
    role: str
    title: str
    subtitle: str = ""
    kicker: str = ""
    number: str = ""
    toc: bool = True
    toc_level: int = 2
    break_: str = "page"
    chrome: str = "default"
    label: str = "inherit"
    variant: str = "default"
    body: str = ""
    headings: list[dict[str, Any]] = field(default_factory=list)
    chars: int = 0
    figures: int = 0
    tables: int = 0
    images: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    internal_links: list[str] = field(default_factory=list)

    def record(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "file": self.file,
            "id": self.id,
            "role": self.role,
            "title": self.title,
            "subtitle": self.subtitle,
            "kicker": self.kicker,
            "number": self.number,
            "toc": self.toc,
            "toc_level": self.toc_level,
            "break": self.break_,
            "chrome": self.chrome,
            "label": self.label,
            "variant": self.variant,
            "chars": self.chars,
            "figures": self.figures,
            "tables": self.tables,
            "images": self.images,
            "external_links": self.external_links,
            "internal_links": self.internal_links,
            "headings": len(self.headings),
        }


class _Slots(dict):
    """A mapping whose missing keys read as empty strings inside shells."""

    def __missing__(self, key: str) -> str:
        return ""


def _env() -> Environment:
    return Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)


def section_open_tag(section: Any) -> str:
    """Return the ``<section ...>`` opening tag emitted by the builder."""
    return (
        f'<section class="section section--{section.role}" data-pdfm-section="{section.index}" '
        f'data-role="{section.role}" data-chrome="{section.chrome}" data-variant="{section.variant}" '
        f'data-break="{section.break_}">'
    )


def discover(content_dir: Path) -> list[Path]:
    """Return authored section files in filename order."""
    if not content_dir.is_dir():
        return []
    return sorted(
        (p for p in content_dir.iterdir()
         if p.is_file() and not p.name.startswith("_") and p.suffix.lower() in CONTENT_SUFFIXES),
        key=lambda p: p.name,
    )


def chinese_number(number: int) -> str:
    """Return 1..99 as Chinese numerals; larger values fall back to digits."""
    if number < 1 or number > 99:
        return str(number)
    if number < 10:
        return CN_DIGITS[number]
    tens, ones = divmod(number, 10)
    prefix = "" if tens == 1 else CN_DIGITS[tens]
    return f"{prefix}十{CN_DIGITS[ones] if ones else ''}"


def chapter_number(index: int, style: str) -> str:
    """Return the chapter label for a 1-based chapter index."""
    if style == "chinese":
        return f"第{chinese_number(index)}章"
    if style == "decimal":
        return str(index)
    if style == "roman":
        return pagemap.roman(index, upper=True)
    return ""


def _section_id(path: Path, index: int, explicit: str | None, seen: set[str]) -> str:
    if explicit:
        sid = explicit
    else:
        match = PREFIX_RE.match(path.stem)
        sid = f"sec-{int(match.group(1)):02d}" if match else f"sec-{index:02d}"
    if not ID_RE.match(sid):
        fail("section_id_invalid", f"{path.name}: section id '{sid}' must match {ID_RE.pattern}.")
    if sid in seen:
        fail("duplicate_section_id", f"{path.name}: section id '{sid}' is already used.",
             hint="Give each file a unique numeric prefix or set an explicit 'id:'.")
    seen.add(sid)
    return sid


def _visible_text(html: str) -> str:
    container = markdown.parse_fragment(html)
    return re.sub(r"\s+", " ", "".join(container.itertext())).strip()


def _is_local_reference(value: str) -> bool:
    if not value or value.startswith("#") or value.startswith("/") or value.startswith("//"):
        return False
    if SCHEME_RE.match(value) or WINDOWS_ABS_RE.match(value):
        return False
    return True


def _rewrite_paths(html: str, source: str = "<content>", allow_parent: bool = False) -> str:
    """Make project-relative references resolve from ``build/``.

    Authored content may not use ``..``, absolute paths or ``file:`` URLs: every
    reference must stay inside the project. ``allow_parent`` is used for shell
    output, which already contains rewritten body references.
    """
    container = markdown.parse_fragment(html)
    for element in container.iter("img", "a"):
        attr = "src" if element.tag == "img" else "href"
        value = (element.get(attr) or "").strip()
        if not value or value.startswith("#") or value.startswith("data:"):
            continue
        if value.startswith(("/", "\\")) or WINDOWS_ABS_RE.match(value) or value.lower().startswith("file:"):
            fail("asset_outside_project", f"{source}: reference '{value}' points outside the project.",
                 hint="Use a project-relative path such as assets/<file>.")
        if not _is_local_reference(value):
            continue
        if value.startswith("../"):
            if allow_parent:
                continue
            fail("asset_outside_project", f"{source}: reference '{value}' leaves the project root.",
                 hint="Use a project-relative path such as assets/<file>.")
        normalized = posixpath.normpath(value.replace("\\", "/"))
        if normalized == ".." or normalized.startswith("../"):
            fail("asset_outside_project", f"{source}: reference '{value}' resolves outside the project root.",
                 hint="Use a project-relative path such as assets/<file>.")
        element.set(attr, f"../{normalized}")
    return markdown.serialize(container)


def _number_captions(html: str, prefix_figure: str, prefix_table: str, figure_no: int, table_no: int) -> tuple[str, int, int]:
    """Prefix unnumbered captions with running figure/table numbers."""
    container = markdown.parse_fragment(html)
    for figure in container.iter("figure"):
        if "formula" in (figure.get("class") or "").split():
            continue
        caption = figure.find("figcaption")
        if caption is None:
            continue
        text = (caption.text or "").strip()
        manual = CAPTION_RE.match(text)
        if manual:
            figure_no = max(figure_no, int(manual.group(2)))
        elif text:
            figure_no += 1
            caption.text = f"{prefix_figure} {figure_no}　{text}"
    for table in container.iter("table"):
        caption = table.find("caption")
        if caption is None:
            continue
        text = (caption.text or "").strip()
        manual = CAPTION_RE.match(text)
        if manual:
            table_no = max(table_no, int(manual.group(2)))
        elif text:
            table_no += 1
            caption.text = f"{prefix_table} {table_no}　{text}"
    return markdown.serialize(container), figure_no, table_no


def _render_html_section(body: str, section_id: str, source: str) -> markdown.RenderResult:
    container = markdown.parse_fragment(body)
    result = markdown.RenderResult(html="")
    for image in container.iter("img"):
        result.images.append(image.get("src") or "")
    for anchor in container.iter("a"):
        href = (anchor.get("href") or "").strip()
        if href.startswith("#"):
            result.internal_links.append(href[1:])
        elif SCHEME_RE.match(href):
            result.external_links.append(href)
    result.html = markdown.serialize(container)
    return result


def _include_partial(project: Project, reference: str, source: str, partials: list[Path] | None) -> str:
    """Read one included partial and remember the file it resolved to."""
    path = markdown.resolve_partial(project.content, reference, source)
    if partials is not None and path not in partials:
        partials.append(path)
    return path.read_text(encoding="utf-8")


def _element_text(element: Any) -> str:
    return re.sub(r"\s+", " ", "".join(element.itertext())).strip()


def _figure_claim(figure: Any) -> str:
    """Return the nearest surrounding claim text (previous sibling, else following, else parent)."""
    for sibling in figure.itersiblings(preceding=True):
        text = _element_text(sibling)
        if text:
            return text[:400]
    for sibling in figure.itersiblings():
        text = _element_text(sibling)
        if text:
            return text[:400]
    parent = figure.getparent()
    if parent is not None:
        for sibling in parent.itersiblings(preceding=True):
            text = _element_text(sibling)
            if text:
                return text[:400]
    return ""


def _svg_aspect(svg: Any) -> float | None:
    view_box = (svg.get("viewBox") or svg.get("viewbox") or "").strip()
    parts = re.split(r"[\s,]+", view_box)
    if len(parts) == 4:
        try:
            width, height = float(parts[2]), float(parts[3])
        except ValueError:
            return None
        if width > 0 and height > 0:
            return round(width / height, 6)
    return None


def _resolve_figures(
    html: str,
    section_id: str,
    project: Project,
    bindings: dict[str, dict[str, Any]],
    seen_ids: set[str],
    issues: list[dict[str, Any]],
    figure_records: list[dict[str, Any]],
) -> str:
    """Assign stable ids, apply binding overrides and record each figure placement."""
    container = markdown.parse_fragment(html)
    figures = list(container.iter("figure"))
    for ordinal, figure in enumerate(figures, start=1):
        explicit = figure.get("data-figure-id")
        figure_id = figures_module.stable_figure_id(section_id, ordinal, explicit)
        if figure_id in seen_ids:
            fail("duplicate_figure_id", f"{section_id}: figure id '{figure_id}' is already used.",
                 hint="Give each figure a unique 'data-figure-id' or remove the duplicate attribute.")
        seen_ids.add(figure_id)
        imgs = list(figure.iter("img"))
        img = imgs[0] if imgs else None
        svg = figure.find(".//svg")
        src = (img.get("src") or "").strip() if img is not None else ""
        alt = (img.get("alt") or "") if img is not None else ""
        figcaption = figure.find("figcaption")
        caption = _element_text(figcaption) if figcaption is not None else ""
        claim = _figure_claim(figure)
        css_class = (figure.get("class") or "").split()
        svg_is_chart = svg is not None and (bool(svg.get("data-chart")) or
                                            "chart-svg" in (svg.get("class") or "").split())
        src_ref = _project_reference(src) if src else None
        img_classes = (img.get("class") or "").split() if img is not None else []
        is_formula = (
            "formula" in css_class
            or "formula-inline" in img_classes
            or (src_ref is not None and src_ref.lower().startswith("assets/formulas/") and src_ref.lower().endswith(".svg"))
        )
        is_inline_diagram = img is None and svg is not None and not svg_is_chart and "chart" not in css_class
        figure.set("data-pdfm-figure", figure_id)
        if is_formula or is_inline_diagram:
            # Formulas and hand-authored inline diagrams without <img> are not replaceable
            # photo placements: keep them out of figure_records (consumed by match-figures,
            # figure inventory and preview figure matching) and skip binding overrides.
            if is_formula and "formula" not in css_class:
                css_class = [*css_class, "formula"]
                figure.set("class", " ".join(css_class))
            continue
        intent_hint = "data" if ("chart" in css_class or svg_is_chart) else "factual"
        aspect: float | None = None
        if src:
            reference = _project_reference(src)
            if reference is not None:
                aspect = figures_module.asset_aspect(project.root / reference)
        if aspect is None and svg is not None:
            aspect = _svg_aspect(svg)
        binding = bindings.get(figure_id)
        binding_note = figures_module.binding_summary(binding) if binding else None
        if binding:
            asset_rel = binding.get("asset")
            if isinstance(asset_rel, str) and asset_rel:
                target = figures_module.safe_project_path(project, asset_rel)
                if target is not None:
                    if not target.is_file():
                        issues.append({
                            "code": "figure_asset_missing",
                            "severity": "error" if binding.get("locked") else "warning",
                            "message": f"Figure '{figure_id}' bound asset '{asset_rel}' does not exist.",
                            "figure": figure_id,
                            "hint": "Restore the file or run the asset command to choose a replacement.",
                        })
                    elif img is None:
                        replacement = lxml.html.Element("img")
                        replacement.set("src", asset_rel)
                        replacement.set("alt", alt)
                        if svg is not None and svg.getparent() is not None:
                            svg.getparent().replace(svg, replacement)
                        else:
                            figure.insert(0, replacement)
                        img = replacement
                    else:
                        img.set("src", asset_rel)
            if img is not None and binding.get("alt") is not None and str(binding.get("alt")).strip():
                img.set("alt", str(binding["alt"]))
            if binding.get("caption") is not None and str(binding.get("caption")).strip():
                caption = str(binding["caption"])
                if figcaption is None:
                    figcaption = lxml.html.Element("figcaption")
                    figcaption.text = caption
                    figure.append(figcaption)
                else:
                    for child in list(figcaption):
                        figcaption.remove(child)
                    figcaption.text = caption
            figure.set("data-pdfm-figure-revision", str(binding.get("revision")))
            if binding.get("locked"):
                figure.set("data-pdfm-figure-locked", "1")
            if binding.get("fit"):
                figure.set("data-pdfm-figure-fit", str(binding["fit"]))
            focus_text = figures_module.format_focus(binding.get("focus"))
            if focus_text:
                figure.set("data-pdfm-figure-focus", focus_text)
        final_imgs = list(figure.iter("img"))
        final_img = final_imgs[0] if final_imgs else None
        final_src = (final_img.get("src") or "").strip() if final_img is not None else None
        final_alt = (final_img.get("alt") or "") if final_img is not None else ""
        still_svg = figure.find(".//svg") is not None
        context = {"id": figure_id, "caption": caption, "alt": final_alt, "claim": claim,
                   "aspect_ratio": aspect, "intent_hint": intent_hint}
        plan = figures_module.build_plan(context, binding)
        figure_records.append({
            "id": figure_id,
            "section": section_id,
            "ordinal": ordinal,
            "kind": "image" if final_img is not None else ("svg" if still_svg else "other"),
            "asset": final_src if final_src else None,
            "alt": final_alt,
            "caption": caption,
            "intent": plan["intent"],
            "required": plan["essential"],
            "purpose": plan.get("purpose") or "",
            "plan": plan,
            "binding": binding_note,
            "page": None,
            "bounds": None,
        })
    return markdown.serialize(container)


def _parse_sections(project: Project, tokens: dict[str, Any],
                    partials: list[Path] | None = None,
                    figure_records: list[dict[str, Any]] | None = None) -> tuple[list[Section], list[dict[str, Any]]]:
    """Parse every section file; ``partials`` collects the partials that were actually included."""
    files = discover(project.content)
    if not files:
        fail("no_content", f"No .md or .html section files in {project.content}.",
             hint="Author at least one section file, for example content/00-cover.md.")
    language = str(project.document.get("language") or "zh-CN").lower()
    prefix_figure, prefix_table = ("图", "表") if language.startswith("zh") else ("Figure", "Table")
    sections: list[Section] = []
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    seen_figure_ids: set[str] = set()
    bindings = figures_module.load_bindings(project)
    if figure_records is None:
        figure_records = []
    chapter_index = appendix_index = figure_no = table_no = 0

    for index, path in enumerate(files, start=1):
        rel = project.rel(path)
        text = path.read_text(encoding="utf-8-sig")
        meta, body = frontmatter.parse(text, rel)
        role = str(meta.get("role", "chapter"))
        defaults = frontmatter.defaults(role)
        sid = _section_id(path, index, meta.get("id"), seen)
        for marker in TODO_RE.findall(text):
            issues.append(vocabulary.issue(
                "todo_marker_left",
                f"Template instruction left in the document: {marker.strip()[:80]}",
                hint="Replace the skeleton placeholder with real content, then delete the marker.",
                section=sid,
            ))

        if path.suffix.lower() == ".md":
            title_from_body, body = markdown.extract_leading_title(body)
            title = str(meta.get("title") or title_from_body or "").strip()
            if not title:
                fail("section_title_missing", f"{rel}: the section has no title.",
                     hint="Add frontmatter 'title:' or a first '# Title' line.")
            rendered = markdown.render(
                body, sid,
                include=lambda ref, _rel=rel: _include_partial(project, ref, _rel, partials),
                source=rel,
            )
        else:
            title = str(meta.get("title") or "").strip()
            if not title:
                fail("section_title_missing", f"{rel}: an .html section requires frontmatter 'title:'.")
            rendered = _render_html_section(body, sid, rel)

        if role == "chapter":
            chapter_index += 1
            auto_number = chapter_number(chapter_index, tokens["numbering"]["chapter"])
        elif role == "appendix":
            appendix_index += 1
            auto_number = f"附录 {chr(64 + appendix_index)}" if language.startswith("zh") else f"Appendix {chr(64 + appendix_index)}"
        else:
            auto_number = ""
        spec = meta.get("number")
        if spec is None or str(spec).lower() == "auto":
            number = auto_number
        elif spec is False or str(spec).lower() in ("none", "false", "no"):
            number = ""
        else:
            number = str(spec)

        # Bindings resolve before numbering so a bound caption keeps its running figure number.
        records_before = len(figure_records)
        body_html = _resolve_figures(rendered.html, sid, project, bindings, seen_figure_ids, issues, figure_records)
        body_html, figure_no, table_no = _number_captions(
            body_html, prefix_figure, prefix_table, figure_no, table_no
        )
        issues.extend(vocabulary.validate_html(body_html, section=sid))
        resolved = markdown.parse_fragment(body_html)
        image_refs = [image.get("src") or "" for image in resolved.iter("img")]
        section_records = {record["id"]: record for record in figure_records[records_before:]}
        for figure_el in resolved.iter("figure"):
            caption_el = figure_el.find("figcaption")
            record = section_records.get(figure_el.get("data-pdfm-figure") or "")
            if record is not None and caption_el is not None:
                record["caption"] = _element_text(caption_el)
        body_html = _rewrite_paths(body_html, rel)
        container = markdown.parse_fragment(body_html)

        sections.append(Section(
            index=index,
            file=rel,
            id=sid,
            role=role,
            title=title,
            subtitle=str(meta.get("subtitle") or ""),
            kicker=str(meta.get("kicker") or ""),
            number=number,
            toc=bool(meta.get("toc", defaults["toc"])),
            toc_level=int(meta.get("toc_level", tokens["toc"]["depth"])),
            break_=str(meta.get("break", defaults["break"])),
            chrome=str(meta.get("chrome", defaults["chrome"])),
            label=str(meta.get("label", defaults["label"])),
            variant=str(meta.get("variant", defaults["variant"])),
            body=body_html,
            headings=rendered.headings,
            chars=len(re.sub(r"\s+", "", _visible_text(body_html))),
            figures=len(container.findall(".//figure")),
            tables=len(container.findall(".//table")),
            images=image_refs,
            external_links=rendered.external_links,
            internal_links=rendered.internal_links,
        ))
    return sections, issues


def _headings(sections: list[Section]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for section in sections:
        rows.append({
            "id": section.id,
            "level": 1,
            "text": section.title,
            "title": pagemap.heading_title(section.record()),
            "section": section.id,
            "role": section.role,
        })
        for heading in section.headings:
            rows.append({
                "id": heading["id"],
                "level": heading["level"],
                "text": heading["text"],
                "title": heading["text"],
                "section": section.id,
                "role": section.role,
            })
    return rows


def _toc_entries(sections: list[Section]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for section in sections:
        if not section.toc:
            continue
        entries.append({"id": section.id, "level": 1, "title": section.title,
                        "number": section.number, "section": section.id})
        for heading in section.headings:
            if heading["level"] <= section.toc_level:
                entries.append({"id": heading["id"], "level": heading["level"], "title": heading["text"],
                                "number": "", "section": section.id})
    return entries


def _toc_html(entries: list[dict[str, Any]], labels: dict[str, str], tokens: dict[str, Any]) -> str:
    leader = bool(tokens["toc"].get("leader", True))
    leader_span = '<span class="toc-leader"></span>' if leader else ""
    items: list[str] = []
    for entry in entries:
        number = f'<span class="toc-number">{escape(entry["number"])}</span>' if entry["number"] else ""
        page = escape(labels.get(entry["id"], ""))
        items.append(
            f'<li class="toc-item toc-level-{entry["level"]}"><a href="#{entry["id"]}">{number}'
            f'<span class="toc-title">{escape(entry["title"])}</span>'
            f'{leader_span}<span class="toc-page">{page}</span></a></li>'
        )
    return f'<nav class="toc" data-pdfm-toc="1"><ol class="toc-list">{"".join(items)}</ol></nav>'


def _ensure_title(html: str, section: Section, shell: Path) -> str:
    container = markdown.parse_fragment(html)
    titles = list(container.iter("h1"))
    if len(titles) != 1:
        fail("shell_invalid", f"{shell.name}: a section shell must render exactly one <h1>, found {len(titles)}.",
             hint="Fix the layout shell or the built-in shell for this role.")
    titles[0].set("id", section.id)
    titles[0].set("data-pdfm-heading", "1")
    return markdown.serialize(container)


def _rewrite_font_urls(css: str) -> str:
    """Rebase project-root-relative ``theme/fonts/`` URLs for inline ``<style>`` in ``build/``.

    Only URLs whose normalized path stays under ``theme/fonts/`` are rewritten to
    ``../theme/fonts/<file>`` (quotes preserved); everything else is left verbatim so
    ``checks_static`` continues to judge on-disk theme CSS.
    """
    def repl(match: re.Match) -> str:
        raw = match.group("u")
        quote = match.group("q") or ""
        u = raw.strip()
        if not u or u.startswith(("#", "/", "\\", "//")) or SCHEME_RE.match(u) or WINDOWS_ABS_RE.match(u):
            return match.group(0)
        path_part = u.split("#", 1)[0].split("?", 1)[0].strip().replace("\\", "/")
        if not path_part:
            return match.group(0)
        normalized = posixpath.normpath(path_part)
        if normalized == "theme/fonts" or not normalized.startswith("theme/fonts/"):
            return match.group(0)
        if normalized.startswith("../") or normalized.endswith("/.."):
            return match.group(0)
        return f"url({quote}../{normalized}{quote})"

    return CSS_URL_PARTS_RE.sub(repl, css)


def _font_name(name_table: Any) -> str:
    for name_id in (16, 1):
        records = [r for r in name_table.names if r.nameID == name_id]
        records.sort(key=lambda r: 0 if (r.platformID == 3 and r.langID == 0x409)
                    else (1 if (r.platformID == 1 and r.langID == 0) else 2))
        for record in records:
            try:
                text = record.toUnicode().strip()
            except Exception:  # noqa: BLE001 - malformed name record
                continue
            if text:
                return text
    return ""


def _theme_font_face_css(project: Project) -> str:
    """Generate deterministic static ``@font-face`` rules for fonts in ``theme/fonts/``.

    Unreadable files, ``.ttc`` collections and variable (``fvar``) fonts are skipped so
    bad bytes never break builds or trigger failing browser font loads.
    """
    fonts_dir = theme_module.fonts_dir(project.theme)
    if not fonts_dir.is_dir():
        return ""
    try:
        from fontTools.ttLib import TTFont
    except Exception:  # noqa: BLE001 - optional parser guard
        return ""

    candidates = sorted(
        (p for p in fonts_dir.iterdir() if p.is_file() and p.suffix.lower() in (".ttf", ".otf")),
        key=lambda p: (p.name.lower(), p.name),
    )
    rules: dict[tuple[str, int, str], str] = {}
    with tokens_module._quiet_fonttools():
        for path in candidates:
            font = None
            try:
                with open(path, "rb") as stream:
                    font = TTFont(stream, lazy=True)
                    if "fvar" in font or "name" not in font:
                        continue
                    family = _font_name(font["name"])
                    if not family:
                        continue
                    os2 = font["OS/2"] if "OS/2" in font else None
                    head = font["head"] if "head" in font else None
                    fs_selection = int(os2.fsSelection) if os2 is not None else 0
                    mac_style = int(head.macStyle) if head is not None else 0
                    weight = int(os2.usWeightClass) if os2 is not None and 1 <= int(os2.usWeightClass) <= 1000 else (
                        700 if (mac_style & 1) or (fs_selection & 0x20) else 400)
                    italic = bool((fs_selection & 0x0001) or (mac_style & 0x02) or (fs_selection & 0x0200))
                    font_style = "italic" if italic else "normal"
                    key = (family.casefold(), weight, font_style)
                    if key in rules:
                        continue
                    fmt = "truetype" if path.suffix.lower() == ".ttf" else "opentype"
                    rel = posix(Path("theme/fonts") / path.name)
                    rules[key] = (
                        "@font-face {\n"
                        f'  font-family: "{tokens_module._css_string(family)}";\n'
                        f"  font-weight: {weight};\n"
                        f"  font-style: {font_style};\n"
                        f'  src: url("{tokens_module._css_string(rel)}") format("{fmt}");\n'
                        "}"
                    )
            except Exception:  # noqa: BLE001 - corrupt or unsupported font bytes
                continue
            finally:
                if font is not None:
                    tokens_module._close_tt_font(font)
    return "\n".join(rules[key] for key in sorted(rules))


def _inline_style_fonts(css_text: str, project: Project) -> str:
    """Inline local ``theme/fonts`` URLs in ``<style>`` as data URIs for ``--standalone``."""
    root_resolved = project.root.resolve()

    def repl(match: re.Match) -> str:
        u = match.group("u").strip()
        if not u or u.startswith(("#", "/", "\\")) or u.lower().startswith("data:"):
            return match.group(0)
        if SCHEME_RE.match(u) or WINDOWS_ABS_RE.match(u):
            return match.group(0)
        ref = u.split("#", 1)[0].split("?", 1)[0].strip()
        target = (project.build / ref).resolve()
        if not target.is_relative_to(root_resolved) or not target.is_file():
            return match.group(0)
        mime = FONT_MIME.get(target.suffix.lower())
        if not mime:
            return match.group(0)
        payload = base64.b64encode(target.read_bytes()).decode("ascii")
        return f'url("data:{mime};base64,{payload}")'

    return CSS_URL_PARTS_RE.sub(repl, css_text)


def _inline_assets(html: str, project: Project) -> str:
    """Embed local images and fonts as data URIs for a standalone HTML file."""
    root = lxml.html.fromstring(html)
    for image in root.iter("img"):
        src = (image.get("src") or "").strip()
        if not src.startswith("../"):
            continue
        target = (project.build / src).resolve()
        if not target.is_file():
            continue
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        payload = base64.b64encode(target.read_bytes()).decode("ascii")
        image.set("src", f"data:{mime};base64,{payload}")
    for style_el in root.iter("style"):
        if style_el.text:
            style_el.text = _inline_style_fonts(style_el.text, project)
    return lxml.html.tostring(root, encoding="unicode", doctype="<!doctype html>")


def file_digest(path: Path) -> str:
    """Return the SHA-256 of a file's bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_digest(value: Any) -> str:
    """Return the SHA-256 of a value's canonical JSON form."""
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def source_digest(files: list[dict[str, Any]]) -> str:
    """Return the shared source digest of a canonical input file list."""
    payload = json.dumps({"schema": INPUT_SCHEMA, "files": files}, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def theme_digest(project: Project) -> str:
    """Return the digest of the effective token set (defaults merged, derived values filled)."""
    return _canonical_digest(tokens_module.load(project.theme))


def metadata_digest(project: Project) -> str:
    """Return the digest of the project settings that reach the rendered document."""
    return _canonical_digest({
        "name": project.name,
        "document": project.document,
        "assets": project.data.get("assets") or {},
    })


def _input_label(project: Project, path: Path) -> str:
    """Return a stable label: project-relative for project files, ``pdfm/``-relative for package files."""
    resolved = path.resolve()
    for base, prefix in ((project.root.resolve(), ""), (PACKAGE_DIR, "pdfm/")):
        try:
            return prefix + posix(resolved.relative_to(base))
        except ValueError:
            continue
    return posix(path)


def _project_reference(value: str) -> str | None:
    """Return the project-relative path of a local asset reference, or ``None`` for anything else."""
    value = value.split("#", 1)[0].split("?", 1)[0].strip()
    if not value or value.startswith(("data:", "#", "/", "\\")):
        return None
    if SCHEME_RE.match(value) or WINDOWS_ABS_RE.match(value):
        return None
    normalized = posixpath.normpath(value.replace("\\", "/"))
    if normalized.startswith("../"):
        normalized = normalized[3:]  # the build-relative form emitted by _rewrite_paths
    if normalized in ("", ".", "..") or normalized.startswith("../"):
        return None
    return normalized


def _asset_references(html: str) -> list[str]:
    """Return project-relative paths of the local files the composed document references."""
    root = lxml.html.fromstring(html)
    references: list[str] = []
    for image in root.iter("img"):
        reference = _project_reference(image.get("src") or "")
        if reference is not None:
            references.append(reference)
    return references


def _inputs_record(project: Project, tokens: dict[str, Any], sections: list[Section], html: str,
                   shells: list[Path], partials: list[Path]) -> dict[str, Any]:
    """Return the canonical record of every input this build resolved, with content digests.

    Only stable relative paths, file contents and canonical settings enter the
    record. Timestamps, previews, logs, unselected candidates and credentials
    are not inputs.
    """
    entries: dict[tuple[str, str], str | None] = {}

    def add(kind: str, label: str, digest: str | None) -> None:
        entries.setdefault((kind, label), digest)

    def add_file(kind: str, path: Path) -> None:
        add(kind, _input_label(project, path), file_digest(path) if path.is_file() else None)

    for section in sections:
        add_file("content", project.root / section.file)
    for path in partials:
        add_file("partial", path)
    add("theme", f"theme/{tokens_module.THEME_FILE}", _canonical_digest(tokens))
    for name in theme_module.BASE_LAYERS:
        add_file("style", CSS_DIR / name)
    for name in theme_module.THEME_LAYERS:
        path = project.theme / name
        if not path.is_file():
            continue
        add_file("style", path)
        for raw in CSS_URL_RE.findall(path.read_text(encoding="utf-8")):
            reference = _project_reference(raw)
            if reference is not None:
                add_file("font" if reference.startswith("theme/fonts/") else "asset", project.root / reference)
    for shell in shells:
        add_file("shell", shell)
    fonts = theme_module.fonts_dir(project.theme)
    if fonts.is_dir():
        for path in sorted(fonts.rglob("*")):
            if path.is_file():
                add_file("font", path)
    for reference in _asset_references(html):
        add_file("asset", project.root / reference)
    bindings = project.assets / FIGURES_FILE
    if bindings.is_file():
        add_file("bindings", bindings)
    add("metadata", PROJECT_FILE, metadata_digest(project))
    files = [{"kind": kind, "path": path, "sha256": digest} for (kind, path), digest in sorted(entries.items())]
    return {"schema": INPUT_SCHEMA, "source": source_digest(files), "files": files}


def resolve_inputs(project: Project) -> dict[str, Any]:
    """Enumerate the inputs a build of ``project`` would resolve, without writing anything.

    The same record backs the build manifest and the read-only comparison a
    publication makes against the verified revision.
    """
    return build(project, write=False)["inputs"]


def _geometry_of_last_render(project: Project, source: str) -> dict[str, dict[str, Any]]:
    """Return the measured figure geometry of the last render when it still describes this revision.

    A read-only build carries no table-of-contents page numbers, so its HTML
    digest never equals the digest of the rendered document. When the manifest
    on disk was built from the same inputs, its measured pages still describe
    the current content and are reused.
    """
    path = project.manifest_path
    if not path.is_file():
        return {}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(manifest, dict):
        return {}
    build = manifest.get("build")
    recorded = manifest.get("inputs")
    if not isinstance(build, dict) or not isinstance(recorded, dict):
        return {}
    if recorded.get("source") != source or not build.get("html_sha256"):
        return {}
    return figures_module.load_geometry(project, str(build["html_sha256"]))


def build(
    project: Project,
    page_map: dict[str, int] | None = None,
    page_count: int | None = None,
    standalone: bool = False,
    probe: bool = False,
    write: bool = True,
    blank_before: list[str] | None = None,
) -> dict[str, Any]:
    """Build ``build/document.html`` and ``build/manifest.json``.

    With ``write=False`` nothing is written and only the resolved inputs are
    returned, so a caller can compare a project with a verified record.

    With ``probe=True`` the builder also writes ``build/document.map.html``:
    the same document plus a trailing probe section whose links point at every
    heading. Rendering that variant yields named destinations for every heading,
    which is how the render pipeline resolves the page map.
    """
    tokens = tokens_module.load(project.theme)
    partials: list[Path] = []
    figure_records: list[dict[str, Any]] = []
    sections, issues = _parse_sections(project, tokens, partials, figure_records)
    headings = _headings(sections)
    toc_entries = _toc_entries(sections)

    blank_set = set(blank_before or [])
    labels_by_id: dict[str, str] = {}
    if page_map:
        count = page_count or max(page_map.values())
        inserted_blank_pages = sorted({page_map[sid] - 1 for sid in blank_set
                                       if sid in page_map and page_map[sid] > 1})
        labels = pagemap.page_labels([s.record() for s in sections], tokens, page_map, count,
                                     blank_pages=inserted_blank_pages)
        for heading in headings:
            page = page_map.get(heading["id"])
            labels_by_id[heading["id"]] = labels[page - 1] if page and page <= len(labels) else ""
    toc_html = _toc_html(toc_entries, labels_by_id, tokens)

    env = _env()
    document = dict(project.document)
    meta_line = " · ".join(str(document.get(key) or "").strip() for key in ("author", "date", "version")
                           if str(document.get(key) or "").strip())
    assets = dict(project.data.get("assets") or {})
    rendered: list[str] = []
    shells: list[Path] = []
    for section in sections:
        if section.id in blank_set:
            rendered.append('<div class="pdfm-blank" data-pdfm-blank="1" aria-hidden="true"></div>')
        body = section.body
        if TOC_PLACEHOLDER_RE.search(body):
            body = TOC_PLACEHOLDER_RE.sub(lambda _m: toc_html, body)
        shell = theme_module.shell_path(project.theme, section.role)
        shells.append(shell)
        try:
            template = env.from_string(shell.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - Jinja syntax errors
            fail("shell_invalid", f"{shell}: template error: {exc}")
        html = template.render(
            id=section.id, role=section.role, title=section.title, subtitle=section.subtitle,
            kicker=section.kicker, number=section.number, body=body, toc=toc_html,
            document=_Slots(document), meta_line=meta_line, assets=_Slots(assets), meta=_Slots(),
        )
        html = _rewrite_paths(_ensure_title(html, section, shell), shell.name, allow_parent=True)
        rendered.append(f"{section_open_tag(section)}{html}</section>")

    css_parts: list[str] = []
    theme_font_css = _theme_font_face_css(project)
    if theme_font_css:
        css_parts.append(f"/* fonts: generated from theme/fonts/ */\n{theme_font_css}")
    punct_font_css = tokens_module.punctuation_font_css()
    if punct_font_css:
        css_parts.append(f"/* fonts: CJK punctuation routing */\n{punct_font_css}")
    css_parts.extend([f"/* page */\n{tokens_module.page_css(tokens)}",
                      f"/* tokens */\n{tokens_module.css_variables(tokens)}"])
    css_parts.extend(f"/* layer: {name} */\n{text}" for name, text in theme_module.css_layers(project.theme))
    figure_css = figures_module.binding_css(figures_module.load_bindings(project))
    if figure_css:
        css_parts.append(f"/* figures: generated from assets/{figures_module.FIGURES_FILE} */\n{figure_css}")
    style = _rewrite_font_urls("\n".join(css_parts))
    title = str(document.get("title") or project.name)
    language = str(document.get("language") or "zh-CN")
    html = (
        "<!doctype html>\n"
        f'<html lang="{escape(language)}">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{escape(title)}</title>\n<style>\n{style}\n</style>\n</head>\n<body>\n"
        f'<main class="document" data-pdfm-document="1">\n' + "\n".join(rendered) + "\n</main>\n</body>\n</html>\n"
    )
    inputs = _inputs_record(project, tokens, sections, html, shells, partials)
    if standalone:
        html = _inline_assets(html, project)
    html_sha = hashlib.sha256(html.encode("utf-8")).hexdigest()
    geometry = figures_module.load_geometry(project, html_sha)
    if not geometry and page_map is None:
        geometry = _geometry_of_last_render(project, inputs["source"])
    for figure in figure_records:
        measured = geometry.get(figure["id"]) or {}
        figure["page"] = measured.get("page")
        figure["bounds"] = measured.get("bounds")

    if not write:
        return {"schema": MANIFEST_SCHEMA, "inputs": inputs, "figures": figure_records,
                "content_issues": issues}

    project.build.mkdir(parents=True, exist_ok=True)
    project.document_html.write_text(html, encoding="utf-8")
    if probe:
        links = "".join(f'<a href="#{heading["id"]}">.</a>' for heading in headings)
        probe_section = (
            '<section class="pdfm-probe" id="pdfm-probe" data-pdfm-probe="1" aria-hidden="true">'
            f'<a href="#pdfm-probe">.</a>{links}</section>'
        )
        (project.build / "document.map.html").write_text(
            html.replace("</main>", probe_section + "\n</main>"), encoding="utf-8")
    (project.build / "tokens.css").write_text(tokens_module.css_variables(tokens) + "\n", encoding="utf-8")

    assets_used = sorted({img for s in sections for img in s.images})
    manifest: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "project": {"name": project.name, "mode": project.mode, "root": posix(project.root)},
        "document": document,
        "page": {
            "format": tokens["page"]["format"],
            "orientation": tokens["page"].get("orientation", "portrait"),
            "width_mm": tokens["page"]["width_mm"],
            "height_mm": tokens["page"]["height_mm"],
            "margin": tokens["page"]["margin"],
        },
        "tokens_digest": tokens_module.digest(tokens),
        "inputs": inputs,
        "sections": [s.record() for s in sections],
        "figures": figure_records,
        "headings": headings,
        "toc": toc_entries,
        "toc_page_numbers": bool(page_map),
        "assets": assets_used,
        "external_links": sorted({link for s in sections for link in s.external_links}),
        "content_issues": issues,
        "stats": {
            "sections": len(sections),
            "headings": len(headings),
            "chars": sum(s.chars for s in sections),
            "figures": sum(s.figures for s in sections),
            "tables": sum(s.tables for s in sections),
        },
        "files": {"document": project.rel(project.document_html), "manifest": project.rel(project.manifest_path),
                  **({"map_document": project.rel(project.build / "document.map.html")} if probe else {})},
        "build": {"generated": datetime.now().astimezone().isoformat(timespec="seconds"),
                  "standalone": standalone,
                  "html_sha256": html_sha},
    }
    project.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def load_manifest(project: Project) -> dict[str, Any]:
    """Load the current manifest or fail with a precise code."""
    if not project.manifest_path.is_file():
        fail("manifest_missing", "build/manifest.json does not exist.", hint="Run build_document.py first.")
    return json.loads(project.manifest_path.read_text(encoding="utf-8"))
