# -*- coding: utf-8 -*-
"""Page mapping, page labels and outline planning.

The page map is derived from the PDF's own embedded heading outline, matched
positionally against the manifest heading list. Page labels and the final
bookmark outline are computed from that map and the token set.
"""

from __future__ import annotations

import re
from typing import Any

from .errors import fail

ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
         (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]


def roman(number: int, upper: bool = False) -> str:
    """Return the Roman numeral for a positive integer."""
    if number <= 0:
        return ""
    out = []
    remaining = number
    for value, glyph in ROMAN:
        while remaining >= value:
            out.append(glyph)
            remaining -= value
    text = "".join(out)
    return text.upper() if upper else text


def alpha(number: int, upper: bool = False) -> str:
    """Return the spreadsheet-style letter label (1 -> a, 27 -> aa)."""
    if number <= 0:
        return ""
    letters = []
    remaining = number
    while remaining > 0:
        remaining, index = divmod(remaining - 1, 26)
        letters.append(chr(ord("a") + index))
    text = "".join(reversed(letters))
    return text.upper() if upper else text


def format_label(style: str, number: int) -> str:
    """Format one page label for a label style."""
    if style == "D":
        return str(number)
    if style == "r":
        return roman(number)
    if style == "R":
        return roman(number, upper=True)
    if style == "a":
        return alpha(number)
    if style == "A":
        return alpha(number, upper=True)
    return ""


def read_outline(pdf_path: Any) -> list[list[Any]]:
    """Read the embedded outline as ``[level, title, page]`` rows."""
    import fitz

    doc = fitz.open(pdf_path)
    try:
        return [list(row) for row in doc.get_toc()]
    finally:
        doc.close()


def read_named_destinations(pdf_path: Any) -> dict[str, int]:
    """Return ``id -> 1-based page`` for every named destination in a PDF."""
    import fitz

    doc = fitz.open(pdf_path)
    try:
        names = doc.resolve_names()
    finally:
        doc.close()
    pages: dict[str, int] = {}
    for name, value in names.items():
        if isinstance(value, dict) and isinstance(value.get("page"), int):
            pages[str(name)] = int(value["page"]) + 1
    return pages


def map_from_outline(outline: list[list[Any]], headings: list[dict[str, Any]]) -> dict[str, int]:
    """Match an embedded outline to manifest headings positionally."""
    if len(outline) != len(headings):
        fail(
            "outline_mismatch",
            f"The rendered PDF exposes {len(outline)} heading outline entries but the manifest lists "
            f"{len(headings)} headings.",
            hint="Every section needs exactly one visible level-1 title and no heading may be hidden; "
                 "rebuild and inspect build/document.html.",
            details={"outline": [[r[0], r[1], r[2]] for r in outline[:12]],
                     "headings": [[h["level"], h["text"], h["id"]] for h in headings[:12]]},
        )
    page_map: dict[str, int] = {}
    for row, heading in zip(outline, headings):
        if int(row[0]) != int(heading["level"]):
            fail(
                "outline_mismatch",
                f"Outline entry {row[1]!r} is level {row[0]} but the manifest heading "
                f"{heading['text']!r} is level {heading['level']}.",
                hint="Heading levels must match the document order exactly.",
            )
        page_map[heading["id"]] = int(row[2])
    return page_map


def label_regimes(sections: list[dict[str, Any]], tokens: dict[str, Any]) -> list[dict[str, Any]]:
    """Return one regime per section: ``{style, start}`` (style 'none' = no label).

    A regime starts when a section's frontmatter ``label`` forces one, or when a
    ``page_labels`` token entry matches the section role and differs from the
    active regime. Sections before the first regime carry no label.
    """
    entries = tokens.get("page_labels", [])
    regimes: list[dict[str, Any]] = []
    active_key: str | None = None
    active: dict[str, Any] = {"style": "none", "start": 1}
    forced_styles = {"roman": "r", "decimal": "D", "none": "none"}
    for section in sections:
        forced = section.get("label", "inherit")
        if forced in forced_styles:
            key = f"forced:{forced}"
            if key != active_key:
                active_key = key
                active = {"style": forced_styles[forced], "start": 1}
        else:
            entry = next((e for e in entries if e.get("role") == section["role"]), None)
            if entry is not None:
                key = f"token:{section['role']}"
                if key != active_key:
                    active_key = key
                    active = {"style": entry.get("style", "D"), "start": int(entry.get("start", 1))}
        regimes.append({"key": active_key, "style": active["style"], "start": active["start"]})
    return regimes


def page_labels(
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
    page_count: int,
) -> list[str]:
    """Return the visible label for every page (index 0 = page 1)."""
    regimes = label_regimes(sections, tokens)
    labels = [""] * max(page_count, 0)
    starts: list[tuple[int, dict[str, Any]]] = []
    for section, regime in zip(sections, regimes):
        page = page_map.get(section["id"])
        if page:
            starts.append((page, regime))
    starts.sort(key=lambda item: item[0])
    current_key: str | None = None
    origin = 0
    for index, (page, regime) in enumerate(starts):
        end = starts[index + 1][0] - 1 if index + 1 < len(starts) else page_count
        if regime["key"] != current_key:
            current_key, origin = regime["key"], page
        for current in range(page, end + 1):
            if regime["style"] == "none":
                labels[current - 1] = ""
            else:
                labels[current - 1] = format_label(regime["style"], regime["start"] + current - origin)
    return labels


def pymupdf_label_ranges(
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
) -> list[dict[str, Any]]:
    """Return PyMuPDF ``set_page_labels`` ranges with ASCII-only prefixes."""
    regimes = label_regimes(sections, tokens)
    ranges: list[dict[str, Any]] = []
    last_key: tuple[str | None, str, int] | None = None
    for section, regime in zip(sections, regimes):
        page = page_map.get(section["id"])
        if not page:
            continue
        key = (regime["key"], regime["style"], regime["start"])
        if key == last_key:
            continue
        last_key = key
        ranges.append({
            "startpage": page - 1,
            "prefix": "",
            "style": None if regime["style"] == "none" else regime["style"],
            "firstpagenum": regime["start"],
        })
    return ranges


def section_pages(
    sections: list[dict[str, Any]],
    page_map: dict[str, int],
    page_count: int,
) -> list[dict[str, Any]]:
    """Return ``{section, start, end}`` ranges from the page map."""
    # Sort by page only: two sections may start on one page, and document order
    # must win the tie.
    starts = sorted(((page_map[s["id"]], s) for s in sections if s["id"] in page_map),
                    key=lambda item: item[0])
    ranges: list[dict[str, Any]] = []
    for index, (page, section) in enumerate(starts):
        end = starts[index + 1][0] - 1 if index + 1 < len(starts) else page_count
        ranges.append({"section": section, "start": page, "end": end})
    return ranges


def outline_entries(
    headings: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
) -> list[list[Any]]:
    """Return the desired bookmark outline as ``[level, title, page]`` rows."""
    depth = int(tokens.get("outline", {}).get("depth", 3))
    excluded = set(tokens.get("outline", {}).get("exclude_roles", []))
    rows: list[list[Any]] = []
    for heading in headings:
        if heading.get("role") in excluded:
            continue
        if heading["level"] > depth:
            continue
        page = page_map.get(heading["id"])
        if not page:
            continue
        rows.append([heading["level"], heading["title"], page])
    return rows


def heading_title(section: dict[str, Any]) -> str:
    """Return the outline title for a section heading (number + title)."""
    number = str(section.get("number") or "").strip()
    title = str(section.get("title") or "").strip()
    if number and number.lower() not in ("none", "auto"):
        return f"{number} {title}".strip()
    return title


def normalize_text(value: str) -> str:
    """Normalize text for loose comparisons."""
    return re.sub(r"\s+", "", value or "")
