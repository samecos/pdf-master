# -*- coding: utf-8 -*-
"""Markdown and raw-HTML section body rendering.

Markdown is the default authoring surface for prose; raw HTML carries the
closed component vocabulary. The renderer normalizes Markdown output into the
project-canonical paged-HTML shapes (identified headings, figure wrappers,
table wrappers) and returns the heading records the builder needs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import lxml.html
from markdown_it import MarkdownIt

from .errors import fail

DIRECTIVE_RE = re.compile(r"<!--\s*pdfm:(toc|pagebreak|include)\b([^>]*?)\s*-->", re.I)
TOC_PLACEHOLDER = '<nav class="toc" data-pdfm-toc="1"></nav>'
FIRST_H1_RE = re.compile(r"\A\s*#\s+(.+?)\s*(?:\r?\n|\Z)")


@dataclass
class RenderResult:
    """Rendered section body plus its structural records."""

    html: str
    headings: list[dict] = field(default_factory=list)
    title_from_body: str | None = None
    directives: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    internal_links: list[str] = field(default_factory=list)


def _engine() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    return md


def extract_leading_title(body: str) -> tuple[str | None, str]:
    """Take a leading ``# Title`` as the section title and strip it."""
    match = FIRST_H1_RE.match(body)
    if not match:
        return None, body
    return match.group(1).strip(), body[match.end():]


def _expand_directives(text: str, include: Callable[[str], str] | None, source: str) -> tuple[str, list[str]]:
    used: list[str] = []

    def repl(match: re.Match) -> str:
        kind, raw = match.group(1).lower(), match.group(2).strip()
        used.append(kind)
        if kind == "toc":
            return TOC_PLACEHOLDER
        if kind == "pagebreak":
            return '<div class="page-break" data-pdfm-gen="1"></div>'
        if kind == "include":
            if include is None:
                fail("include_not_supported", f"{source}: includes are not available here.")
            return include(raw)
        return match.group(0)

    return DIRECTIVE_RE.sub(repl, text), used


def parse_fragment(html: str) -> lxml.html.HtmlElement:
    """Parse an HTML fragment into a container element without losing text."""
    container = lxml.html.Element("div")
    last = None
    for node in lxml.html.fragments_fromstring(html):
        if isinstance(node, str):
            if last is None:
                container.text = (container.text or "") + node
            else:
                last.tail = (last.tail or "") + node
        else:
            container.append(node)
            last = node
    return container


def serialize(container: lxml.html.HtmlElement) -> str:
    """Serialize a container's children back to an HTML fragment."""
    parts = [container.text or ""]
    parts.extend(lxml.html.tostring(child, encoding="unicode") for child in container)
    return "".join(parts)


def _text_of(element: lxml.html.HtmlElement) -> str:
    return re.sub(r"\s+", " ", "".join(element.itertext())).strip()


def _is_empty_paragraph(node: lxml.html.HtmlElement) -> bool:
    return not _text_of(node) and not node.findall(".//img") and not node.findall(".//svg")


def render(
    body: str,
    section_id: str,
    include: Callable[[str], str] | None = None,
    source: str = "<content>",
) -> RenderResult:
    """Render one section body into canonical paged HTML."""
    result = RenderResult(html="")
    text, result.directives = _expand_directives(body, include, source)
    container = parse_fragment(_engine().render(text))

    # -- headings: identify and record ------------------------------------
    counters: dict[int, int] = {}
    for heading in container.iter("h1", "h2", "h3", "h4", "h5", "h6"):
        level = int(heading.tag[1])
        if level == 1:
            fail(
                "heading_level_invalid",
                f"{source}: a level-1 heading ('#') is not allowed in a section body.",
                hint="Set the section title in frontmatter 'title:' (or as the first '# ' line).",
            )
        counters[level] = counters.get(level, 0) + 1
        hid = f"{section_id}-h{level}-{counters[level]}"
        heading.set("id", hid)
        heading.set("data-pdfm-heading", str(level))
        result.headings.append({"id": hid, "level": level, "text": _text_of(heading), "section": section_id})

    # -- tables: canonical wrapper and class -------------------------------
    for table in list(container.iter("table")):
        parent = table.getparent()
        if parent is not None and parent.tag == "div" and "table-wrap" in (parent.get("class") or ""):
            continue
        classes = (table.get("class") or "").split()
        if "table" not in classes:
            table.set("class", " ".join(["table", *classes]))
        for cell in table.iter("th", "td"):
            align = re.search(r"text-align\s*:\s*(left|center|right)", cell.get("style") or "")
            if align:
                cell.set("data-align", align.group(1))
            if "style" in cell.attrib:
                del cell.attrib["style"]
            if cell.tag == "th" and cell.get("scope") is None:
                cell.set("scope", "col")
        wrapper = lxml.html.Element("div")
        wrapper.set("class", "table-wrap")
        wrapper.set("data-pdfm-gen", "1")
        parent = table.getparent()
        if parent is None:
            continue
        parent.replace(table, wrapper)
        wrapper.append(table)

    # -- images: figure when standalone ------------------------------------
    for img in list(container.iter("img")):
        src = img.get("src") or ""
        result.images.append(src)
        parent = img.getparent()
        if parent is None or parent.tag != "p":
            continue
        if _text_of(parent).strip():
            continue  # inline image inside a text paragraph stays inline
        if len(parent.findall(".//img")) != 1:
            continue
        from . import vocabulary

        vocab = vocabulary.load_vocabulary()
        fig_allowed = set(vocab["utility_classes"]) | set(vocab["elements"]["figure"].get("classes") or [])
        parent_classes = [c for c in dict.fromkeys((parent.get("class") or "").split())
                          if c in fig_allowed and c != "figure"]
        figure_classes = ["figure", *parent_classes]
        if "formula-inline" in (img.get("class") or "").split() and "formula" not in figure_classes:
            figure_classes.append("formula")
        figure = lxml.html.Element("figure")
        figure.set("class", " ".join(figure_classes))
        if parent.get("id"):
            figure.set("id", parent.get("id"))
        figure.set("data-pdfm-gen", "1")
        caption = img.get("title")
        grand = parent.getparent()
        if grand is None:
            continue
        grand.replace(parent, figure)
        figure.append(img)
        if "title" in img.attrib:
            del img.attrib["title"]
        if caption:
            figcaption = lxml.html.Element("figcaption")
            figcaption.text = caption
            figure.append(figcaption)

    # -- generated block classes -------------------------------------------
    for pre in container.iter("pre"):
        classes = (pre.get("class") or "").split()
        if "code" not in classes:
            pre.set("class", " ".join(["code", *classes]))
    for quote in container.iter("blockquote"):
        classes = (quote.get("class") or "").split()
        if "quote" not in classes and "pull" not in classes:
            quote.set("class", " ".join(["quote", *classes]))
    for rule in container.iter("hr"):
        rule.set("class", "rule")

    # -- links ---------------------------------------------------------------
    for anchor in container.iter("a"):
        href = (anchor.get("href") or "").strip()
        if href.startswith("#"):
            result.internal_links.append(href[1:])
        elif re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href):
            result.external_links.append(href)

    # -- drop empty paragraphs left by layout-only markup --------------------
    for node in list(container.iter("p")):
        if _is_empty_paragraph(node) and node.getparent() is not None and not node.get("class"):
            node.getparent().remove(node)

    result.html = serialize(container)
    return result


def resolve_partial(content_dir: Path, reference: str, source: str) -> Path:
    """Resolve an included partial to a file under ``content/_partials``."""
    name = reference.strip()
    if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$", name) or ".." in name:
        fail("include_invalid", f"{source}: include target '{name}' has an unsafe path.")
    base = content_dir / "_partials"
    for candidate in (base / name, base / f"{name}.html", base / f"{name}.md"):
        if candidate.is_file():
            return candidate
    fail("include_not_found", f"{source}: include target '{name}' was not found under content/_partials/.")


def read_partial(content_dir: Path, reference: str, source: str) -> str:
    """Read an included partial from ``content/_partials``."""
    return resolve_partial(content_dir, reference, source).read_text(encoding="utf-8")
