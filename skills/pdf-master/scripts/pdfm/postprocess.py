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
from pathlib import Path
from typing import Any

from .errors import fail

MM_TO_PT = 72 / 25.4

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


def _fill(template: str, document: dict[str, Any], section: dict[str, Any], label: str) -> str:
    def repl(match: re.Match) -> str:
        if match.group(3):
            return label
        source = document if match.group(1) == "document" else section
        return str(source.get(match.group(2), "") or "").strip()

    text = PLACEHOLDER_RE.sub(repl, template)
    text = re.sub(r"\s+", " ", text).strip()
    # Drop separators left dangling by an empty placeholder.
    text = re.sub(r"^[\s·|｜/—-]+", "", text)
    text = re.sub(r"[\s·|｜/—-]+$", "", text)
    text = re.sub(r"([·|｜/—-])\s*([·|｜/—-])", r"\1", text)
    return text.strip()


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
    margin = tokens["page"]["margin"]
    size = float(running["size"])
    color = _hex_to_rgb(str(running["color"]))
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

    drawn_pages = 0
    for entry in ranges:
        section = entry["section"]
        if section.get("chrome") == "none":
            continue
        for page_number in range(entry["start"], entry["end"] + 1):
            page = doc[page_number - 1]
            # Chromium leaves an unbalanced graphics state at the end of the
            # content stream; isolate it so appended text keeps page coordinates.
            page.wrap_contents()
            rect = page.rect
            left = margin["left"] * MM_TO_PT
            right = rect.width - margin["right"] * MM_TO_PT
            center = rect.width / 2
            header_y = margin["top"] * MM_TO_PT / 2
            footer_y = rect.height - margin["bottom"] * MM_TO_PT / 2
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
                width = font.text_length(text, fontsize=size)
                if align == "right":
                    x -= width
                elif align == "center":
                    x -= width / 2
                writer.append((x, y), text, font=font, fontsize=size)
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
            wrote_footer = bool(label or footer_left or footer_right)
            if running.get("rule", True):
                if wrote_header:
                    page.draw_line((left, margin["top"] * MM_TO_PT - 6), (right, margin["top"] * MM_TO_PT - 6),
                                   color=color, width=0.4)
                if wrote_footer:
                    y = rect.height - margin["bottom"] * MM_TO_PT + 6
                    page.draw_line((left, y), (right, y), color=color, width=0.4)
    return {"font": used_family, "font_file": str(font_file) if font_file else "helv", "pages": drawn_pages}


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


def _draw_watermark(doc: Any, text: str, theme_dir: Path, *, angle: float = 45.0,
                    size: float = 64.0, opacity: float = 0.14,
                    color: tuple[float, float, float] = (0.72, 0.12, 0.12),
                    dark_pages: set[int] | None = None) -> dict[str, Any]:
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
        if dark_pages and page_number in dark_pages:
            page_color = (0.96, 0.58, 0.58)
            page_opacity = max(opacity, 0.22)
            lightened_pages.append(page_number)
        writer = fitz.TextWriter(rect)
        writer.append(fitz.Point(cx - width / 2.0, cy + effective * 0.35), text,
                      font=font, fontsize=effective)
        writer.write_text(page, color=page_color, opacity=page_opacity,
                          morph=(fitz.Point(cx, cy), fitz.Matrix(float(angle))))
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
) -> dict[str, Any]:
    """Apply the PDF-native layer and write the final file."""
    import fitz

    doc = fitz.open(src_pdf)
    receipt: dict[str, Any] = {"pages": doc.page_count}
    try:
        if outline is not None:
            doc.set_toc(outline)
            receipt["outline_entries"] = len(outline)
        if label_ranges:
            doc.set_page_labels(label_ranges)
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
        receipt["chrome"] = _draw_running_chrome(doc, ranges, tokens, document, labels, theme_dir)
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
