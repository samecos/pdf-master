# -*- coding: utf-8 -*-
"""Shared helpers for the source_to_md backends.

Source documents are untrusted DATA. Text extracted from them is escaped so it
cannot forge Markdown structure (headings, lists, code fences, tables or HTML
comments), and nothing found inside a document is ever executed or fetched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

#: A single input larger than this is refused (per item, status "failed").
MAX_INPUT_BYTES = 200 * 1024 * 1024
#: Schema tag written into every <stem>.manifest.json.
MANIFEST_SCHEMA = "pdf-master-source/1"

CONVERTED = "converted"
COPIED = "copied"
SKIPPED = "skipped"
FAILED = "failed"


@dataclass
class Conversion:
    """Outcome of one backend conversion, before the runner writes it out."""

    status: str
    markdown: str | None = None
    reason: str | None = None
    pages: int | None = None
    images: int = 0
    warnings: list[str] = field(default_factory=list)
    assets: list[dict[str, Any]] = field(default_factory=list)
    #: Write <stem>.manifest.json even when no assets were extracted.
    manifest: bool = False
    #: Extra manifest keys (pages_without_text, vision note, ...).
    manifest_extra: dict[str, Any] = field(default_factory=dict)


_CJK_RE = re.compile(r"[\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")
_ORDERED_LINE_RE = re.compile(r"^(\d{1,9})[.)](\s)")
_RULE_LINE_RE = re.compile(r"^(-{3,}|={2,}|\*{3,}|_{3,})\s*$")


def escape_line(line: str) -> str:
    """Escape one line so it cannot open a heading, list, fence, table or comment."""
    if not line:
        return line
    stripped = line.lstrip(" \t")
    if not stripped:
        return line
    indent = line[: len(line) - len(stripped)]
    if stripped.startswith(("#", ">", "|", "```", "~~~", "<!--")):
        return indent + "\\" + stripped
    if stripped[0] in "-+*" and len(stripped) > 1 and stripped[1] in " \t":
        return indent + "\\" + stripped
    match = _ORDERED_LINE_RE.match(stripped)
    if match:
        return indent + match.group(1) + "\\" + stripped[len(match.group(1)):]
    if _RULE_LINE_RE.match(stripped):
        return indent + "\\" + stripped
    return line


def escape_lines(text: str) -> str:
    """Apply :func:`escape_line` to every line of a block of text."""
    return "\n".join(escape_line(line) for line in text.split("\n"))


def escape_cell(value: Any) -> str:
    """Render one table cell: single line, single spaces, pipes escaped."""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = " ".join(part.strip() for part in text.split("\n"))
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text.replace("|", "\\|")


def pipe_table(rows: Iterable[Iterable[Any]]) -> str:
    """Render rows as a GitHub pipe table (first row is the header)."""
    cleaned = [[escape_cell(cell) for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(cell for cell in row)]
    width = max((len(row) for row in cleaned), default=0)
    while width > 0 and all(len(row) < width or not row[width - 1] for row in cleaned):
        width -= 1
    if width == 0:
        return ""
    normal = [(row + [""] * width)[:width] for row in cleaned]
    lines = ["| " + " | ".join(normal[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in normal[1:])
    return "\n".join(lines)


def join_lines(lines: Iterable[str]) -> str:
    """Join wrapped lines into one paragraph; no space between adjacent CJK glyphs."""
    out = ""
    for raw in lines:
        piece = " ".join(str(raw).split())
        if not piece:
            continue
        if not out:
            out = piece
        elif _CJK_RE.match(out[-1]) and _CJK_RE.match(piece[0]):
            out += piece
        else:
            out += " " + piece
    return out


def normalize_markdown(text: str) -> str:
    """Canonicalise line endings and blank lines that are not inside code fences."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    fence: str | None = None
    blank = 0
    for line in text.split("\n"):
        stripped = line.lstrip()
        if fence is None and (stripped.startswith("```") or stripped.startswith("~~~")):
            fence = stripped[:3]
        elif fence is not None and stripped.startswith(fence) and not stripped.strip(fence[0]).strip():
            fence = None
        if fence is None:
            line = line.rstrip()
            if not line:
                blank += 1
                if blank > 1:
                    continue
            else:
                blank = 0
        lines.append(line)
    body = "\n".join(lines).strip("\n")
    return body + "\n" if body else ""


def reading_order(elements: list[dict[str, Any]], tolerance: float) -> list[dict[str, Any]]:
    """Sort elements top-to-bottom, then left-to-right within a row tolerance."""
    ordered = sorted(elements, key=lambda el: (el["bbox"][1], el["bbox"][0]))
    rows: list[tuple[float, list[dict[str, Any]]]] = []
    for element in ordered:
        y0 = element["bbox"][1]
        for index in range(len(rows) - 1, max(-1, len(rows) - 4), -1):
            if abs(y0 - rows[index][0]) <= tolerance:
                rows[index][1].append(element)
                break
        else:
            rows.append((y0, [element]))
    result: list[dict[str, Any]] = []
    for _, row in rows:
        result.extend(sorted(row, key=lambda el: el["bbox"][0]))
    return result


def render_elements(elements: list[dict[str, Any]]) -> str:
    """Render classified block elements into Markdown blocks.

    Kinds: heading {level, text}, para {text}, item {prefix, text},
    raw {text} (already-rendered table, list lines or image reference).
    """
    chunks: list[str] = []
    items: list[str] = []

    def flush_items() -> None:
        if items:
            chunks.append("\n".join(items))
            items.clear()

    for element in elements:
        kind = element["kind"]
        if kind == "item":
            prefix = element.get("prefix") or "-"
            text = escape_line(" ".join(str(element["text"]).split()))
            if text:
                items.append(f"{prefix} {text}")
            continue
        flush_items()
        if kind == "heading":
            text = " ".join(str(element["text"]).split()).replace("<!--", "&lt;!--")
            if text:
                chunks.append("#" * int(element["level"]) + " " + text)
        elif kind == "para":
            text = escape_lines(str(element["text"])).strip()
            if text:
                chunks.append(text)
        elif kind == "raw":
            text = str(element["text"]).strip()
            if text:
                chunks.append(text)
    flush_items()
    return "\n\n".join(chunks)
