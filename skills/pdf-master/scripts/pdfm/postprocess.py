# -*- coding: utf-8 -*-
"""PDF post-processing.

Chromium renders the page content. This module adds the PDF-native layer the
renderer cannot express: a deterministic bookmark outline, page labels, running
header and footer text, document metadata and the document language.
"""

from __future__ import annotations

import math
import os
import platform
import re
import unicodedata
from pathlib import Path
from typing import Any

from . import tokens as tokens_module
from .errors import fail

MM_TO_PT = 72 / 25.4

#: Bounding-box envelope above/below baseline for candidate running fonts.
CHROME_ASC_BOX = 1.06
CHROME_DESC_BOX = 0.27

#: Static CJK companion families when ``running.font`` lacks CJK glyphs.
SERIF_CJK_CANDIDATES = ("SimSun", "Noto Serif CJK SC", "Source Han Serif SC", "DengXian", "Microsoft YaHei")
SANS_CJK_CANDIDATES = ("DengXian", "Microsoft YaHei", "SimSun", "Noto Serif CJK SC", "Source Han Serif SC")

#: Static font files that may back a running-chrome family name.
FONT_FILES: dict[str, list[str]] = {
    "DengXian": ["Deng.ttf", "DengXian.ttf"],
    "Microsoft YaHei": ["msyh.ttc", "msyh.ttf", "MicrosoftYaHei.ttf"],
    "SimSun": ["simsun.ttc", "SimSun.ttf"],
    "SimHei": ["simhei.ttf"],
    "KaiTi": ["simkai.ttf"],
    "FangSong": ["simfang.ttf"],
    "Arial": ["arial.ttf"],
    "Times New Roman": ["times.ttf"],
    "Segoe UI": ["segoeui.ttf"],
    "Noto Sans CJK SC": ["NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf", "NotoSansSC-Regular.otf"],
    "Noto Serif CJK SC": ["NotoSerifCJK-Regular.ttc", "NotoSerifCJKsc-Regular.otf", "NotoSerifSC-Regular.otf"],
    "Source Han Sans SC": ["SourceHanSansSC-Regular.otf", "SourceHanSansCN-Regular.otf"],
    "Source Han Serif SC": ["SourceHanSerifSC-Regular.otf", "SourceHanSerifCN-Regular.otf"],
    "PingFang SC": ["PingFang.ttc"],
    "Hiragino Sans GB": ["Hiragino Sans GB.ttc", "HiraginoSansGB.ttc"],
    "WenQuanYi Micro Hei": ["wqy-microhei.ttc"],
}
#: Families tried when the configured running font is unavailable.
FALLBACK_FAMILIES = ["DengXian", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
                     "PingFang SC", "Hiragino Sans GB", "SimHei", "WenQuanYi Micro Hei"]
FONT_SUFFIXES = (".ttf", ".otf", ".ttc")
PERMISSIONS = {
    "print": "PDF_PERM_PRINT",
    "copy": "PDF_PERM_COPY",
    "annotate": "PDF_PERM_ANNOTATE",
    "modify": "PDF_PERM_MODIFY",
    "accessibility": "PDF_PERM_ACCESSIBILITY",
    "form": "PDF_PERM_FORM",
}
PLACEHOLDER_RE = re.compile(r"\{(?:(document|section)\.([a-z_]+)|(page_label))\}")


def font_dirs() -> list[Path]:
    """Return system font directories for the current platform."""
    system = platform.system()
    home = Path.home()
    if system == "Windows":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local"))
        return [Path(r"C:\Windows\Fonts"), local / "Microsoft/Windows/Fonts"]
    if system == "Darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts",
            home / ".local/share/fonts"]


def _normalize(name: str) -> str:
    return re.sub(r"[\s_-]+", "", name).lower()


def resolve_font_file(family: str, theme_dir: Path | None = None) -> Path | None:
    """Resolve a static font file for a family name."""
    wanted = _normalize(family)
    if theme_dir is not None:
        fonts = theme_dir / "fonts"
        if fonts.is_dir():
            for path in sorted(fonts.iterdir()):
                if path.suffix.lower() in FONT_SUFFIXES and _normalize(path.stem) == wanted:
                    return path
    names = FONT_FILES.get(family, [])
    for directory in font_dirs():
        if not directory.is_dir():
            continue
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
        for path in directory.rglob("*"):
            if path.suffix.lower() in FONT_SUFFIXES and _normalize(path.stem) == wanted:
                return path
    return None


def _hex_to_rgb(value: str) -> tuple[float, float, float]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _needs_unicode(text: str) -> bool:
    return any(ord(ch) > 0x2E7F for ch in text)


_FILL_SPLIT_RE = re.compile(r"(\s*[·｜|]\s*|\s+[—–-]\s+)")
_FILL_STRIP_CHARS = " \t\r\n\u00a0\u3000·|｜/—–-"


def _fill(template: str, document: dict[str, Any], section: dict[str, Any], label: str) -> str:
    def resolve(match: re.Match) -> str:
        if match.group(3):
            return label
        source = document if match.group(1) == "document" else section
        return str(source.get(match.group(2), "") or "").strip()

    # Split the raw template so separators inside field values are never split points.
    parts = _FILL_SPLIT_RE.split(str(template or ""))
    raw_segments, delimiters = parts[0::2], parts[1::2]
    kept: list[tuple[int, str]] = []
    for index, raw in enumerate(raw_segments):
        matches = list(PLACEHOLDER_RE.finditer(raw))
        values = [resolve(m) for m in matches]
        if matches and not any(values):
            continue  # drop only placeholder segments whose placeholders all resolve empty
        text = re.sub(r"\s+", " ", PLACEHOLDER_RE.sub(resolve, raw)).strip(_FILL_STRIP_CHARS)
        if text:
            kept.append((index, text))
    out: list[str] = []
    for pos, (index, text) in enumerate(kept):
        out.append(text)
        if pos + 1 < len(kept):
            candidates = delimiters[index:kept[pos + 1][0]]
            symbol = re.sub(r"\s+", "", next((c for c in candidates if c.strip()), "·"))
            out.append(f" {symbol} ")
    return "".join(out)


def chrome_geometry(tokens: dict[str, Any], page_height_pt: float) -> dict[str, float]:
    """Shared baseline and rule positions for running header and footer chrome."""
    size = float(tokens["running"]["size"])
    m_top = float(tokens["page"]["margin"]["top"]) * MM_TO_PT
    m_bottom = float(tokens["page"]["margin"]["bottom"]) * MM_TO_PT
    h = float(page_height_pt)
    header_y = max(CHROME_ASC_BOX * size + 6.0, min(m_top / 2.0, h - CHROME_DESC_BOX * size - 10.0))
    footer_y = max(CHROME_ASC_BOX * size + 6.0, min(h - CHROME_DESC_BOX * size - 4.0, h - m_bottom / 2.0))
    header_rule_y = header_y + CHROME_DESC_BOX * size + 2.0
    footer_rule_y = max(4.0, footer_y - (CHROME_ASC_BOX * size + 2.0))
    return {"header_y": header_y, "footer_y": footer_y,
            "header_rule_y": header_rule_y, "footer_rule_y": footer_rule_y}


def _draw_running_chrome(
    doc: Any,
    ranges: list[dict[str, Any]],
    tokens: dict[str, Any],
    document: dict[str, Any],
    labels: list[str],
    theme_dir: Path,
) -> dict[str, Any]:
    """Draw running header and footer text on pages whose section shows chrome."""
    import fitz

    running = tokens["running"]
    size = float(running["size"])
    color = _hex_to_rgb(str(running["color"]))
    rule_color = _hex_to_rgb(str((tokens.get("color") or {}).get("rule") or running["color"]))
    templates = {
        "header_left": running.get("header_left", ""),
        "header_right": running.get("header_right", ""),
        "footer_left": running.get("footer_left", ""),
        "footer_center": running.get("footer_center", ""),
        "footer_right": running.get("footer_right", ""),
    }
    wanted = {key: _fill(value, document, {}, "") for key, value in templates.items() if value}
    section_text = " ".join(str(entry["section"].get(field, ""))
                            for entry in ranges for field in ("title", "number", "kicker"))
    needs_cjk = any(_needs_unicode(value) for value in wanted.values()) or _needs_unicode(section_text)
    mirror = bool(running.get("mirror", False))
    family = str(running.get("font") or "DengXian")
    font_file = resolve_font_file(family, theme_dir)
    used_family = family
    if font_file is None and needs_cjk:
        for fallback in FALLBACK_FAMILIES:
            font_file = resolve_font_file(fallback, theme_dir)
            if font_file is not None:
                used_family = fallback
                break
    if font_file is None and needs_cjk:
        fail(
            "running_font_missing",
            f"No static font file was found for the running chrome font '{family}'.",
            hint="Set theme.json running.font to an installed static font (for example DengXian or "
                 "Microsoft YaHei), place a font in theme/fonts/, or set section chrome to none.",
        )
    font = fitz.Font(fontfile=str(font_file)) if font_file else fitz.Font("helv")

    serif_pref = bool(getattr(font, "is_serif", False))
    candidate_pool = list(SERIF_CJK_CANDIDATES if serif_pref else SANS_CJK_CANDIDATES)
    for extra in (*SANS_CJK_CANDIDATES, *FALLBACK_FAMILIES):
        if extra not in candidate_pool:
            candidate_pool.append(extra)
    companion_box: list[tuple[Any, str] | None] = []
    char_fonts: dict[str, tuple[Any, str]] = {}
    used_families: list[str] = []

    def font_for(ch: str) -> tuple[Any, str]:
        if ch in char_fonts:
            return char_fonts[ch]
        entry: tuple[Any, str] = (font, used_family)
        if not font.has_glyph(ord(ch)):
            if not companion_box:
                found: tuple[Any, str] | None = None
                for cand in candidate_pool:
                    if cand == used_family:
                        continue
                    cpath = resolve_font_file(cand, theme_dir)
                    if cpath is None:
                        continue
                    try:
                        cfont = fitz.Font(fontfile=str(cpath))
                    except Exception:  # noqa: BLE001 - unreadable font file, try the next family
                        continue
                    found = (cfont, cand)
                    break
                companion_box.append(found)
            comp = companion_box[0]
            if comp is not None and comp[0].has_glyph(ord(ch)):
                entry = comp
        char_fonts[ch] = entry
        return entry

    drawn_pages = 0
    chrome_pages: list[int] = []
    for entry in ranges:
        section = entry["section"]
        if section.get("chrome") == "none":
            continue
        for page_number in range(entry["start"], entry["end"] + 1):
            chrome_pages.append(page_number)
            page = doc[page_number - 1]
            # Chromium leaves an unbalanced graphics state at the end of the
            # content stream; isolate it so appended text keeps page coordinates.
            page.wrap_contents()
            rect = page.rect
            eff = tokens_module.effective_margins_mm(tokens, page_number, section.get("role"))
            left = eff["left"] * MM_TO_PT
            right = rect.width - eff["right"] * MM_TO_PT
            center = rect.width / 2.0
            geometry = chrome_geometry(tokens, rect.height)
            header_y = geometry["header_y"]
            footer_y = geometry["footer_y"]
            label = labels[page_number - 1] if page_number - 1 < len(labels) else ""
            page_templates = templates
            if mirror and page_number % 2 == 0:
                page_templates = {
                    **templates,
                    "header_left": templates["header_right"], "header_right": templates["header_left"],
                    "footer_left": templates["footer_right"], "footer_right": templates["footer_left"],
                }
            writer = fitz.TextWriter(rect)
            appended = 0

            def put(text: str, x: float, y: float, align: str) -> None:
                nonlocal appended
                if not text:
                    return
                runs: list[tuple[Any, str, str]] = []
                for ch in text:
                    fnt, fam = font_for(ch)
                    if runs and runs[-1][0] is fnt:
                        prev_f, prev_s, prev_fam = runs[-1]
                        runs[-1] = (prev_f, prev_s + ch, prev_fam)
                    else:
                        runs.append((fnt, ch, fam))
                widths = [fnt.text_length(s, fontsize=size) for fnt, s, _ in runs]
                total = sum(widths)
                cursor = x if align == "left" else (x - total if align == "right" else x - total / 2.0)
                for (fnt, s, fam), w in zip(runs, widths):
                    writer.append((cursor, y), s, font=fnt, fontsize=size)
                    cursor += w
                    if fam not in used_families:
                        used_families.append(fam)
                appended += 1

            header_left = _fill(page_templates["header_left"], document, section, label)
            header_right = _fill(page_templates["header_right"], document, section, label)
            footer_left = _fill(page_templates["footer_left"], document, section, label)
            footer_center = _fill(page_templates["footer_center"], document, section, label)
            footer_right = _fill(page_templates["footer_right"], document, section, label)
            put(header_left, left, header_y, "left")
            put(header_right, right, header_y, "right")
            put(footer_left, left, footer_y, "left")
            put(footer_center, center, footer_y, "center")
            put(footer_right, right, footer_y, "right")
            if appended:
                writer.write_text(page, color=color)
                drawn_pages += 1
            wrote_header = bool(header_left or header_right)
            wrote_footer = bool(footer_left or footer_center or footer_right)
            if running.get("rule", True) and right > left:
                if wrote_header:
                    ry = geometry["header_rule_y"]
                    page.draw_line((left, ry), (right, ry), color=rule_color, width=0.4)
                if wrote_footer:
                    ry = geometry["footer_rule_y"]
                    page.draw_line((left, ry), (right, ry), color=rule_color, width=0.4)
    return {
        "font": used_family,
        "font_file": str(font_file) if font_file else "helv",
        "pages": drawn_pages,
        "fonts": used_families,
        "page_numbers": sorted(set(chrome_pages)),
    }


_DASH_VARIANTS = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2212": "-"})


def normalize_watermark_text(text: str) -> str:
    """Normalize watermark text for comparison with extracted PDF text.

    Whitespace is ignored and hyphen/dash glyph variants are folded because a
    font can map them onto one shared glyph that extracts as another code point.
    """
    return re.sub(r"\s+", "", str(text or "")).translate(_DASH_VARIANTS)


def _watermark_font(text: str, theme_dir: Path) -> tuple[Any, Path | None]:
    """Return a text font that can draw the watermark, preferring static CJK families."""
    import fitz

    tried: list[str] = []
    for family in ["DengXian", "Microsoft YaHei", *FALLBACK_FAMILIES]:
        if family in tried:
            continue
        tried.append(family)
        path = resolve_font_file(family, theme_dir)
        if path is not None:
            try:
                return fitz.Font(fontfile=str(path)), path
            except Exception:  # noqa: BLE001 - unreadable font file, try the next family
                continue
    if _needs_unicode(text):
        fail(
            "watermark_font_missing",
            "No static font file was found for a Chinese watermark.",
            hint="Install DengXian or Microsoft YaHei, place a static font in theme/fonts/, or use an ASCII watermark.",
        )
    return fitz.Font("helv"), None


def _median_watermark_luminance(page: Any) -> float:
    """Relative luminance of the per-channel median colour in the central watermark band."""
    import fitz

    r = page.rect
    clip = fitz.Rect(r.width * 0.2, r.height * 0.25, r.width * 0.8, r.height * 0.75)
    pix = page.get_pixmap(dpi=36, clip=clip, colorspace=fitz.csRGB, alpha=False)
    samples = pix.samples
    count = len(samples) // 3
    if count == 0:
        return 1.0
    mr = sorted(samples[0::3])[count // 2]
    mg = sorted(samples[1::3])[count // 2]
    mb = sorted(samples[2::3])[count // 2]
    return tokens_module.relative_luminance(f"#{mr:02x}{mg:02x}{mb:02x}")


def _draw_watermark(doc: Any, text: str, theme_dir: Path, *, angle: float = 45.0,
                    size: float = 64.0, opacity: float = 0.14,
                    color: tuple[float, float, float] = (0.72, 0.12, 0.12),
                    dark_pages: set[int] | None = None,
                    overlay: bool = True) -> dict[str, Any]:
    """Stamp one centred, rotated watermark on every page.

    ``Page.insert_text(rotate=...)`` only accepts multiples of 90 in PyMuPDF,
    so the text is drawn with a TextWriter and rotated through a morph matrix,
    which accepts any angle (the same approach as ``pdf_edit.py watermark``).
    """
    import fitz

    font, font_file = _watermark_font(text, theme_dir)
    stamped = 0
    fitted = size
    observed_direction: list[float] | None = None
    normalized_text = normalize_watermark_text(text)
    expected_angle = abs(float(angle)) % 180.0
    if expected_angle > 90.0:
        expected_angle = 180.0 - expected_angle
    lightened_pages: list[int] = []
    for page_number, page in enumerate(doc, start=1):
        page.wrap_contents()
        rect = page.rect
        if rect.width <= 0 or rect.height <= 0:
            continue
        effective = size
        width = font.text_length(text, fontsize=effective)
        max_width = rect.width * 1.15
        if width > max_width > 0:
            effective *= max_width / width
            width = font.text_length(text, fontsize=effective)
        fitted = min(fitted, effective)
        cx, cy = rect.width / 2.0, rect.height / 2.0
        page_color, page_opacity = color, opacity
        median_lum = _median_watermark_luminance(page)
        if (dark_pages and page_number in dark_pages) or median_lum < 0.18:
            page_color = (0.92, 0.92, 0.92)
            page_opacity = max(opacity, 0.22)
            lightened_pages.append(page_number)
        writer = fitz.TextWriter(rect)
        writer.append(fitz.Point(cx - width / 2.0, cy + effective * 0.35), text,
                      font=font, fontsize=effective)
        writer.write_text(page, color=page_color, opacity=page_opacity,
                          morph=(fitz.Point(cx, cy), fitz.Matrix(float(angle))),
                          overlay=overlay)
        if observed_direction is None:
            for block in reversed(page.get_text("dict").get("blocks", [])):
                for line in reversed(block.get("lines", [])):
                    line_text = "".join(str(span.get("text") or "") for span in line.get("spans") or [])
                    direction = line.get("dir")
                    if normalize_watermark_text(line_text) != normalized_text or not direction:
                        continue
                    dx, dy = float(direction[0]), float(direction[1])
                    actual_angle = math.degrees(math.atan2(abs(dy), abs(dx)))
                    if abs(actual_angle - expected_angle) > 0.75:
                        continue
                    bbox = line.get("bbox") or (0, 0, 0, 0)
                    center_x = (float(bbox[0]) + float(bbox[2])) / 2.0
                    center_y = (float(bbox[1]) + float(bbox[3])) / 2.0
                    tolerance = max(24.0, effective * 0.9)
                    if (abs(center_x - cx) > tolerance) or (abs(center_y - cy) > tolerance):
                        continue
                    observed_direction = [dx, dy]
                    break
                if observed_direction is not None:
                    break
        stamped += 1
    return {
        "angle": float(angle),
        "direction": observed_direction,
        "size": float(size),
        "fitted_size": round(fitted, 2),
        "opacity": float(opacity),
        "pages": stamped,
        "lightened_pages": lightened_pages,
        "font": font_file.name if font_file else "helv",
    }


def _norm_heading_text(value: str) -> str:
    return unicodedata.normalize("NFKC", re.sub(r"\s+", "", value or "")).translate(_DASH_VARIANTS)


def _page_text_lines(
    page: Any,
    *,
    top_pt: float,
    bottom_pt: float,
    header_base: float,
    footer_base: float,
    exclude_chrome: bool,
) -> list[tuple[int, int, str, tuple[float, float, float, float]]]:
    out: list[tuple[int, int, str, tuple[float, float, float, float]]] = []
    for b_idx, block in enumerate(page.get_text("dict").get("blocks", [])):
        if block.get("type") != 0:
            continue
        for l_idx, line in enumerate(block.get("lines") or []):
            direction = line.get("dir") or (1.0, 0.0)
            if abs(float(direction[1])) > 0.01 or float(direction[0]) < 0.9:
                continue  # rotated watermark or vertical text
            bbox = tuple(float(v) for v in line["bbox"])
            spans = line.get("spans") or []
            origin_y = float(spans[0]["origin"][1]) if spans and spans[0].get("origin") else bbox[1]
            if exclude_chrome and (abs(origin_y - header_base) <= 1.5 or abs(origin_y - footer_base) <= 1.5):
                continue
            raw = "".join(str(span.get("text") or "") for span in line.get("spans") or [])
            if raw.strip():
                out.append((b_idx, l_idx, raw, bbox))  # type: ignore[arg-type]
    return out


def find_heading_bbox(
    page: Any,
    text: str,
    used_y: set[float],
    *,
    top_pt: float,
    bottom_pt: float,
    header_base: float,
    footer_base: float,
    exclude_chrome: bool = True,
) -> tuple[float, float, float, float] | None:
    """Locate a heading's first-line bbox on ``page`` by exact normalized text match.

    Consumes one line group per call via ``used_y`` (set of occupied first-line
    ``y0`` rounded to 0.1pt) so identical same-page headings resolve distinctly.
    """
    needle = _norm_heading_text(text)
    if not needle:
        return None
    lines = _page_text_lines(page, top_pt=top_pt, bottom_pt=bottom_pt, header_base=header_base,
                             footer_base=footer_base, exclude_chrome=exclude_chrome)

    def search(casefold: bool, cross_block: bool) -> tuple[float, float, float, float] | None:
        target = needle.casefold() if casefold else needle
        count = len(lines)
        for i in range(count):
            b0, _, _, box0 = lines[i]
            if round(box0[1], 1) in used_y:
                continue
            joined = ""
            for j in range(i, min(count, i + 8)):
                if not cross_block and lines[j][0] != b0:
                    break
                piece = _norm_heading_text(lines[j][2])
                joined += piece.casefold() if casefold else piece
                if len(joined) >= len(target):
                    if joined == target:
                        return (box0[0], box0[1], box0[2], box0[3])
                    break
        return None

    for casefold, cross_block in ((False, False), (False, True), (True, True)):
        found = search(casefold, cross_block)
        if found is not None:
            return found
    return None


def precise_outline(
    src_pdf: Any,
    outline_headings: list[dict[str, Any]],
    outline_rows: list[list[Any]],
    page_map: dict[str, int],
    tokens: dict[str, Any],
) -> tuple[list[list[Any]], list[int]]:
    """Build ``set_toc`` 4-element rows with exact heading targets on the final page sequence.

    Returns ``(dest_rows, fallback_indices)`` where ``fallback_indices`` lists rows
    that fell back to the page content top because no matching heading line was found.
    """
    import fitz

    margin = tokens["page"]["margin"]
    bottom_offset = float(margin["bottom"]) * MM_TO_PT
    own_doc = not hasattr(src_pdf, "page_count")
    doc = fitz.open(src_pdf) if own_doc else src_pdf
    dest_rows: list[list[Any]] = []
    fallback_indices: list[int] = []
    used: dict[int, set[float]] = {}
    try:
        for idx, (heading, row) in enumerate(zip(outline_headings, outline_rows)):
            page_num = int(row[2])
            page_obj = doc[page_num - 1] if 1 <= page_num <= doc.page_count else None
            top_pt = float(margin["top"]) * MM_TO_PT
            y = round(top_pt, 2)
            if page_obj is not None:
                ph = page_obj.rect.height
                geometry = chrome_geometry(tokens, ph)
                eff = tokens_module.effective_margins_mm(tokens, page_num, heading.get("role"))
                eff_top = eff["top"] * MM_TO_PT
                eff_bottom = eff["bottom"] * MM_TO_PT
                used_set = used.setdefault(page_num, set())
                bbox = find_heading_bbox(
                    page_obj, str(heading.get("text") or ""), used_set,
                    top_pt=eff_top, bottom_pt=ph - eff_bottom,
                    header_base=geometry["header_y"], footer_base=geometry["footer_y"],
                    exclude_chrome=heading.get("role") not in ("cover", "fullbleed"),
                )
                if bbox is not None:
                    y = round(max(0.0, bbox[1]), 2)
                    used_set.add(round(bbox[1], 1))
                else:
                    fallback_indices.append(idx)
            else:
                fallback_indices.append(idx)
            dest_rows.append([int(row[0]), row[1], int(row[2]), {
                "kind": fitz.LINK_GOTO, "to": fitz.Point(0.0, y), "zoom": 0,
            }])
    finally:
        if own_doc:
            doc.close()
    return dest_rows, fallback_indices


def finalize(
    src_pdf: Path,
    out_pdf: Path,
    *,
    outline: list[list[Any]] | None,
    label_ranges: list[dict[str, Any]] | None,
    ranges: list[dict[str, Any]],
    tokens: dict[str, Any],
    document: dict[str, Any],
    labels: list[str],
    theme_dir: Path,
    language: str,
    watermark: str | None = None,
    encryption: dict[str, Any] | None = None,
    chrome_ranges: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply the PDF-native layer and write the final file."""
    import fitz

    doc = fitz.open(src_pdf)
    receipt: dict[str, Any] = {"pages": doc.page_count}
    try:
        if outline is not None:
            try:
                doc.set_toc(outline)
            except Exception as exc:  # noqa: BLE001 - normalize PyMuPDF outline errors
                fail(
                    "outline_invalid",
                    f"Could not write the bookmark outline: {type(exc).__name__}: {exc}",
                    hint="Keep bookmark levels hierarchical (first entry level 1, no level jump above 1) "
                         "and destinations on existing pages.",
                    details={"reason": f"{type(exc).__name__}: {str(exc)[:200]}"},
                )
            receipt["outline_entries"] = len(outline)
        if label_ranges:
            try:
                doc.set_page_labels(label_ranges)
            except Exception as exc:  # noqa: BLE001 - normalize PyMuPDF label errors
                fail(
                    "page_labels_invalid",
                    f"Could not write PDF page labels: {type(exc).__name__}: {exc}",
                    hint="Ensure label ranges have strictly increasing startpage values and valid styles.",
                    details={"reason": f"{type(exc).__name__}: {str(exc)[:200]}"},
                )
            receipt["label_ranges"] = len(label_ranges)
        metadata = {
            "title": str(document.get("title") or ""),
            "author": str(document.get("author") or ""),
            "subject": str(document.get("subject") or ""),
            "keywords": ", ".join(document.get("keywords") or []) if isinstance(document.get("keywords"), list)
            else str(document.get("keywords") or ""),
            "creator": "pdf-master",
            "producer": f"pdf-master (Chromium + PyMuPDF {fitz.VersionBind})",
        }
        doc.set_metadata(metadata)
        try:
            doc.xref_set_key(doc.pdf_catalog(), "Lang", f"({language})")
            receipt["lang"] = language
        except Exception as exc:  # noqa: BLE001 - non-fatal catalog edit
            receipt["lang_error"] = str(exc)[:120]
        chrome_input = chrome_ranges if chrome_ranges is not None else ranges
        receipt["chrome"] = _draw_running_chrome(doc, chrome_input, tokens, document, labels, theme_dir)
        if watermark:
            from .tokens import relative_luminance

            receipt["watermark"] = watermark
            cover_background = str((tokens.get("cover") or {}).get("background")
                                   or (tokens.get("color") or {}).get("surface_alt") or "")
            dark_pages: set[int] = set()
            if cover_background and relative_luminance(cover_background) < 0.18:
                for entry in ranges:
                    if (entry.get("section") or {}).get("role") == "cover":
                        dark_pages.update(range(int(entry["start"]), int(entry["end"]) + 1))
            receipt["watermark_detail"] = _draw_watermark(
                doc, watermark, theme_dir, dark_pages=dark_pages)
        try:
            doc.subset_fonts()
            receipt["fonts_subset"] = True
        except Exception as exc:  # noqa: BLE001 - fontTools missing or unsupported font
            receipt["fonts_subset"] = False
            receipt["subset_note"] = str(exc)[:120]
        save_options: dict[str, Any] = {"garbage": 4, "deflate": True, "clean": True}
        if encryption:
            owner = os.environ.get("PDF_MASTER_OWNER_PASSWORD") or ""
            user = os.environ.get("PDF_MASTER_USER_PASSWORD") or ""
            if not owner:
                fail("encryption_password_missing", "Encryption requires PDF_MASTER_OWNER_PASSWORD in the environment.",
                     hint="Export the password in the harness environment; never pass it on the command line.")
            flags = 0
            for name in encryption.get("permissions", ["print", "accessibility"]):
                attr = PERMISSIONS.get(name)
                if attr is None:
                    fail("unknown_permission", f"Unknown PDF permission '{name}'.",
                         hint="Allowed: " + ", ".join(sorted(PERMISSIONS)))
                flags |= getattr(fitz, attr)
            save_options.update({"encryption": fitz.PDF_ENCRYPT_AES_256, "owner_pw": owner, "user_pw": user,
                                 "permissions": flags})
            receipt["encrypted"] = True
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(out_pdf), **save_options)
    finally:
        doc.close()
    receipt["bytes"] = out_pdf.stat().st_size
    return receipt
