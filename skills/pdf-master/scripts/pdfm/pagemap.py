# -*- coding: utf-8 -*-
"""Page mapping, page labels and outline planning.

The page map is derived from the PDF's own embedded heading outline, matched
positionally against the manifest heading list. Page labels and the final
bookmark outline are computed from that map and the token set.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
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
    """Return one regime per section: ``{key, style, start}`` (style 'none' = no visible label).

    A counting regime starts when a section's frontmatter ``label`` forces one,
    or when a ``page_labels`` token entry matches the section role and differs
    from the active regime. ``label: none`` only suppresses the visible label: it
    keeps the underlying counting key/start so ``label: inherit`` resumes the
    sequence. Sections before the first regime carry no label.
    """
    entries = tokens.get("page_labels", [])
    regimes: list[dict[str, Any]] = []
    active_key: str | None = None
    active: dict[str, Any] = {"style": "none", "start": 1}
    forced_styles = {"roman": "r", "decimal": "D"}
    for section in sections:
        forced = section.get("label", "inherit")
        if forced == "none":
            regimes.append({"key": active_key, "style": "none", "start": active["start"]})
            continue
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


def _label_segments(
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
    blank_pages: Iterable[int] = (),
    page_count: int | None = None,
) -> list[tuple[int, dict[str, Any]]]:
    """Return strictly increasing ``(page, regime)`` segments starting at physical page 1.

    Shared physical pages follow the last section that starts on that page (one
    PDF page label per page); inserted blank pages hide the label without breaking
    the counting origin.
    """
    regimes = label_regimes(sections, tokens)
    by_page: dict[int, dict[str, Any]] = {}
    for section, regime in zip(sections, regimes):
        page = page_map.get(section["id"])
        if page and int(page) >= 1 and (page_count is None or int(page) <= page_count):
            by_page[int(page)] = regime
    blanks = {int(b) for b in blank_pages if int(b) >= 1 and (page_count is None or int(b) <= page_count)}
    pages = sorted(set(by_page) | blanks)
    entries: list[tuple[int, dict[str, Any]]] = []
    last_regime: dict[str, Any] | None = None
    for page in pages:
        if page in by_page:
            regime = by_page[page]
            last_regime = regime
        else:
            base = last_regime or {"key": None, "style": "none", "start": 1}
            regime = {"key": base["key"], "style": "none", "start": base["start"]}
        if not entries or entries[-1][1] != regime:
            entries.append((page, regime))
    if not entries or entries[0][0] > 1:
        entries.insert(0, (1, {"key": "__pre_label_none__", "style": "none", "start": 1}))
    return entries


def page_labels(
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
    page_count: int,
    blank_pages: Iterable[int] = (),
) -> list[str]:
    """Return the visible label for every page (index 0 = page 1)."""
    labels = [""] * max(page_count, 0)
    starts = _label_segments(sections, tokens, page_map, blank_pages, page_count)
    current_key: str | None = None
    origin = 0
    for index, (page, regime) in enumerate(starts):
        end = starts[index + 1][0] - 1 if index + 1 < len(starts) else page_count
        if regime["key"] != current_key:
            current_key, origin = regime["key"], page
        for current in range(page, end + 1):
            if 1 <= current <= page_count and regime["style"] != "none":
                labels[current - 1] = format_label(regime["style"], regime["start"] + current - origin)
    return labels


def pymupdf_label_ranges(
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
    blank_pages: Iterable[int] = (),
    page_count: int | None = None,
) -> list[dict[str, Any]]:
    """Return PyMuPDF ``set_page_labels`` ranges matching ``page_labels`` page by page.

    ``startpage`` values are unique and strictly increasing starting at 0; hidden
    segments use ``style: ""`` (an empty ``<< >>`` dictionary, never ``/S/None``)
    and resumed segments carry the continuous ``firstpagenum``.
    """
    starts = _label_segments(sections, tokens, page_map, blank_pages, page_count)
    ranges: list[dict[str, Any]] = []
    current_key: str | None = None
    origin = 0
    for page, regime in starts:
        if regime["key"] != current_key:
            current_key, origin = regime["key"], page
        if regime["style"] == "none":
            entry = {"startpage": page - 1, "prefix": "", "style": "", "firstpagenum": 1}
        else:
            entry = {
                "startpage": page - 1,
                "prefix": "",
                "style": regime["style"],
                "firstpagenum": regime["start"] + page - origin,
            }
        if ranges and ranges[-1]["style"] == entry["style"]:
            previous = ranges[-1]
            if entry["style"] == "" or entry["firstpagenum"] == previous["firstpagenum"] + (
                    entry["startpage"] - previous["startpage"]):
                continue
        ranges.append(entry)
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


def odd_blank_sections(sections: list[dict[str, Any]], base_starts: dict[str, int]) -> list[str]:
    """Return section ids that need an explicit blank page before them to land on a physical odd page.

    ``base_starts`` holds section start pages without inserted blanks. The scan is
    a single forward pass over document order so inserted blanks never oscillate.
    """
    offset = 0
    result: list[str] = []
    for section in sections:
        sid = section["id"]
        if sid in base_starts and section.get("break") == "odd":
            if (int(base_starts[sid]) + offset) % 2 == 0:
                result.append(sid)
                offset += 1
    return result


def recover_base_starts(
    sections: list[dict[str, Any]],
    current_starts: dict[str, int],
    blank_before: Iterable[str],
) -> dict[str, int]:
    """Recover section start positions without inserted blanks from a layout that has them.

    Each blank for section ``b`` sits at physical page ``current_starts[b] - 1``,
    strictly before ``b``'s start page, so counting blanks with
    ``current_starts[b] <= current_starts[sid]`` never double-counts or misses.
    """
    blank_set = set(blank_before)
    placed = [int(current_starts[b]) for b in blank_set if b in current_starts]
    result: dict[str, int] = {}
    for section in sections:
        sid = section["id"]
        if sid in current_starts:
            current = int(current_starts[sid])
            result[sid] = current - sum(1 for pos in placed if pos <= current)
    return result


def chrome_ranges(
    sections: list[dict[str, Any]],
    page_map: dict[str, int],
    page_count: int,
    pdf_path: Any = None,
    blank_pages: Iterable[int] = (),
) -> list[dict[str, Any]]:
    """Return non-overlapping ``{section, start, end}`` ranges for running chrome.

    Each non-blank physical page draws at most one chrome, owned by the section
    of the page's first body block. Chrome is omitted only when the whole page
    belongs to ``chrome: none`` sections (or the page is an inserted blank).
    """
    if page_count <= 0:
        return []
    ordered = [s for s in sections if s.get("id") in page_map and int(page_map[s["id"]]) >= 1]
    if not ordered:
        return []
    doc_index = {s["id"]: i for i, s in enumerate(ordered)}
    start_page = {s["id"]: int(page_map[s["id"]]) for s in ordered}
    blanks = {int(b) for b in blank_pages}
    by_id = {s["id"]: s for s in ordered}
    starts_sorted = sorted({start_page[s["id"]] for s in ordered})

    pages_doc = None
    if pdf_path is not None:
        import fitz

        pages_doc = fitz.open(pdf_path)

    page_owners: list[tuple[int, dict[str, Any] | None]] = []
    try:
        for number in range(1, page_count + 1):
            if number in blanks:
                page_owners.append((number, None))
                continue
            previous_starts = [p for p in starts_sorted if p < number]
            if previous_starts:
                fallback_owner = next(s for s in reversed(ordered)
                                      if start_page[s["id"]] in previous_starts)
            elif number in starts_sorted:
                fallback_owner = next(s for s in ordered if start_page[s["id"]] == number)
            else:
                fallback_owner = ordered[0]
            rows: list[str] = []
            if pages_doc is not None and number - 1 < pages_doc.page_count:
                raw_blocks: list[tuple[float, float, str]] = []
                for block in pages_doc[number - 1].get_text("dict").get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    text = "".join(str(span.get("text") or "") for line in block.get("lines") or []
                                   for span in line.get("spans") or [])
                    norm = normalize_text(text)
                    if norm:
                        bbox = block.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                        raw_blocks.append((float(bbox[1]), float(bbox[0]), norm))
                raw_blocks.sort(key=lambda item: (round(item[0], 1), round(item[1], 1)))
                rows = [item[2] for item in raw_blocks]

            present: list[str] = []
            if rows:
                candidates_today = [s for s in ordered if start_page[s["id"]] == number]
                anchors: dict[str, list[str]] = {}
                for s in candidates_today:
                    key = normalize_text(str(s.get("title") or ""))
                    if key:
                        anchors.setdefault(key, []).append(s["id"])
                owner_of_block: list[str] = []
                cur_sid = fallback_owner["id"]
                anchor_hits: dict[int, str] = {}
                for idx, text in enumerate(rows):
                    matched: str | None = None
                    best_key: str | None = None
                    for key, queue in anchors.items():
                        if not queue:
                            continue
                        if text == key or (len(key) >= 2 and text.endswith(key) and len(text) - len(key) <= 16):
                            if best_key is None or len(key) > len(best_key):
                                best_key, matched = key, queue[0]
                    if matched is not None and best_key is not None:
                        anchors[best_key].pop(0)
                        anchor_hits[idx] = matched
                for idx, text in enumerate(rows):
                    if idx in anchor_hits:
                        cur_sid = anchor_hits[idx]
                    else:
                        for near in (idx + 1, idx + 2):
                            if near in anchor_hits:
                                sid = anchor_hits[near]
                                s = by_id[sid]
                                labels_of_s = {normalize_text(str(s.get(k) or "")) for k in ("number", "kicker")}
                                labels_of_s.discard("")
                                if text in labels_of_s:
                                    cur_sid = sid
                                break
                    owner_of_block.append(cur_sid)
                first_sid = owner_of_block[0]
                for sid in owner_of_block:
                    if sid not in present:
                        present.append(sid)
            else:
                first_sid = fallback_owner["id"]
                present = [first_sid]
            present_sections = [by_id[sid] for sid in present]
            if present_sections and all(s.get("chrome") == "none" for s in present_sections):
                page_owners.append((number, None))
            else:
                owner = by_id[first_sid]
                if owner.get("chrome") == "none":
                    owner = {**owner, "chrome": "default"}
                page_owners.append((number, owner))
    finally:
        if pages_doc is not None:
            pages_doc.close()

    merged: list[dict[str, Any]] = []
    for number, owner in page_owners:
        if owner is None:
            continue
        if merged and merged[-1]["end"] + 1 == number and merged[-1]["section"] == owner:
            merged[-1]["end"] = number
        else:
            merged.append({"section": owner, "start": number, "end": number})
    return merged


def outline_headings(
    headings: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
) -> list[dict[str, Any]]:
    """Return manifest headings that participate in the bookmark outline, in order."""
    depth = int(tokens.get("outline", {}).get("depth", 3))
    excluded = set(tokens.get("outline", {}).get("exclude_roles", []))
    return [
        h for h in headings
        if h.get("role") not in excluded
        and h["level"] <= depth
        and page_map.get(h["id"])
    ]


def normalize_outline_levels(levels: list[int]) -> list[int]:
    """Clamp bookmark levels so the first is 1 and each is at most ``previous + 1``."""
    out: list[int] = []
    prev = 0
    for raw in levels:
        level = max(1, int(raw))
        level = 1 if prev == 0 else min(level, prev + 1)
        out.append(level)
        prev = level
    return out


def outline_entries(
    headings: list[dict[str, Any]],
    tokens: dict[str, Any],
    page_map: dict[str, int],
) -> list[list[Any]]:
    """Return the desired bookmark outline as ``[level, title, page]`` rows."""
    selected = outline_headings(headings, tokens, page_map)
    levels = normalize_outline_levels([int(h["level"]) for h in selected])
    return [
        [level, heading["title"], int(page_map[heading["id"]])]
        for level, heading in zip(levels, selected)
    ]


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
