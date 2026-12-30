# -*- coding: utf-8 -*-
"""Pairing option vocabulary, normalization, bundles and selection codes.

All option values accepted from a browser page, a JSON file or a pasted
selection code are validated here against closed whitelists. A style choice is
always a built-in style preset ``id`` (resolved to an index-derived root through
``template_tool``) or ``"current"`` (keep whatever theme/style is installed).
Raw paths, roots or CSS values are never accepted in a choice.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import zlib
from pathlib import Path
from typing import Any

from pdfm import frontmatter, tokens as tokens_module
from pdfm.errors import PdfmError, fail
from pdfm.paths import builtin_style_ids, posix

SCHEMA = "pdf-master-style-pairing/1"
RECEIPT_SCHEMA = "pdf-master-style-pairing-receipt/1"
CODE_VERSION = "PDFM1"

STYLE_CURRENT = "current"
ALL_ROLES = tuple(frontmatter.ROLES)

# Font stacks use static CJK faces at weight 400 for body and static bold faces
# at weight 700 for headings. Weighted SimSun (fake bold), KaiTi/FangSong/SimHei
# bold (per-glyph Type3) and variable CJK fonts (Type3) are never offered.
FONT_OPTIONS: dict[str, dict[str, Any]] = {
    "preset": {"label": "Preset fonts (follow theme)", "body": None, "heading": None, "weight": None},
    "song-yahei": {
        "label": "Serif body + sans bold headings",
        "body": '"Times New Roman", "SimSun", "Songti SC", "Noto Serif CJK SC", serif',
        "heading": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
        "weight": 700,
    },
    "dengxian": {
        "label": "DengXian body + DengXian bold headings",
        "body": 'DengXian, "Microsoft YaHei", "PingFang SC", sans-serif',
        "heading": 'DengXian, "Microsoft YaHei", "PingFang SC", sans-serif',
        "weight": 700,
    },
    "yahei": {
        "label": "Sans throughout (Microsoft YaHei)",
        "body": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
        "heading": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
        "weight": 700,
    },
    "fangsong-yahei": {
        "label": "FangSong body + sans bold headings",
        "body": 'FangSong, "STFangsong", "SimSun", serif',
        "heading": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
        "weight": 700,
    },
    "arial-yahei": {
        "label": "Arial + Microsoft YaHei",
        "body": 'Arial, "Microsoft YaHei", "PingFang SC", sans-serif',
        "heading": 'Arial, "Microsoft YaHei", "PingFang SC", sans-serif',
        "weight": 700,
    },
}

# Density changes body size, leading and vertical rhythm only; page geometry
# (margins, orientation, format) belongs to layout tokens and is left alone.
DENSITY_OPTIONS: dict[str, dict[str, Any]] = {
    "preset": {"label": "Preset density", "size": None, "line_height": None, "paragraph": None, "block": None},
    "standard": {"label": "Standard", "size": 10.5, "line_height": 1.75, "paragraph": 4, "block": 7},
    "compact": {"label": "Compact", "size": 10, "line_height": 1.5, "paragraph": 3, "block": 5},
    "relaxed": {"label": "Relaxed", "size": 11, "line_height": 1.85, "paragraph": 5, "block": 10},
}

NUMBERING_OPTIONS: dict[str, str] = {
    "preset": "Preset chapter numbering",
    "chinese": "Chinese chapter word",
    "decimal": "Arabic numerals",
    "none": "Unnumbered chapters",
}

# Accent choices are checked for >= 4.5:1 contrast against the active surface,
# on_accent text and link text at apply/preview time before theme.json is written.
ACCENT_OPTIONS: dict[str, dict[str, str | None]] = {
    "preset": {"label": "Preset accent", "hex": None},
    "blue": {"label": "Business blue", "hex": "#1456c8"},
    "green": {"label": "Forest green", "hex": "#0b6e55"},
    "burgundy": {"label": "Brick red", "hex": "#b03a2e"},
}

COVER_SIZE_OPTIONS: dict[str, float | None] = {
    "preset": None,
    "compact": 28,
    "balanced": 34,
    "large": 40,
}

COVER_WRAP_OPTIONS = ("preset", "balanced", "wide")

DEFAULT_CHOICE: dict[str, Any] = {
    "style": STYLE_CURRENT,
    "font": "preset",
    "density": "preset",
    "numbering": "preset",
    "accent": "preset",
    "cover_page": True,
    "toc_page": True,
    "toc_depth": 2,
    "bookmarks": True,
    "cover_size": "preset",
    "cover_wrap": "preset",
}

CHOICE_KEYS = tuple(DEFAULT_CHOICE.keys())

# Curated parameter bundles. These are fixed parameter presets validated by
# this module, not agent-authored style workspaces; the human (or agent under
# the user's explicit instruction) selects which profile id to apply.
BUNDLES: dict[str, dict[str, Any]] = {
    "report": {
        "label": "Evaluation report / white paper",
        "fields": {
            "style": "standard", "font": "preset", "density": "preset", "numbering": "chinese",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 2,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "balanced",
        },
        "reasons": [
            "Uses the standard preset with its tuned typography and blue accent.",
            "Arabic-chapter default is kept Chinese (chinese) for formal report headings.",
            "Balanced cover title wrapping avoids short orphan tails on two-line titles.",
        ],
    },
    "consulting": {
        "label": "Consulting / decision memo",
        "fields": {
            "style": "consulting-decision", "font": "preset", "density": "compact", "numbering": "chinese",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 2,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "preset",
        },
        "reasons": [
            "consulting-decision preset pairs navy rules with strong tables and KPI blocks.",
            "Compact density (10pt, 1.5 line height) suits executive scanning.",
            "Two-level table of contents keeps the constraint board readable.",
        ],
    },
    "academic": {
        "label": "Academic / research paper",
        "fields": {
            "style": "academic", "font": "preset", "density": "preset", "numbering": "chinese",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 3,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "preset",
        },
        "reasons": [
            "academic preset uses serif body, KaiTi quotations and three-line tables.",
            "Three-level table of contents exposes h2/h3 structure for deep hierarchies.",
            "Bookmarks stay on with depth 3 for PDF side-panel navigation.",
        ],
    },
    "technical": {
        "label": "Technical manual / deep dive",
        "fields": {
            "style": "technical-deepdive", "font": "preset", "density": "compact", "numbering": "decimal",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 2,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "preset",
        },
        "reasons": [
            "technical-deepdive preset supplies monospace kickers and information panels.",
            "Arabic decimal chapter numbers match engineering section cross-reference habits.",
            "Compact density fits specification tables and procedures on fewer pages.",
        ],
    },
    "editorial": {
        "label": "Magazine feature / narrative",
        "fields": {
            "style": "editorial", "font": "preset", "density": "relaxed", "numbering": "none",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 1,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "preset",
        },
        "reasons": [
            "editorial preset pairs a dark cover with drop caps and warm red accents.",
            "Relaxed 11pt / 1.85 leading favours long-form reading.",
            "Unnumbered chapters and chapter-only TOC avoid mechanical numbering.",
        ],
    },
    "swiss": {
        "label": "Minimal showcase / Swiss grid",
        "fields": {
            "style": "swiss-minimal", "font": "arial-yahei", "density": "preset", "numbering": "decimal",
            "accent": "preset", "cover_page": True, "toc_page": True, "toc_depth": 1,
            "bookmarks": True, "cover_size": "preset", "cover_wrap": "preset",
        },
        "reasons": [
            "Pairs swiss-minimal grid and signal red with Arial + YaHei static faces.",
            "decimal chapter numbering avoids giant 57pt Chinese '第N章' strings in the number slot.",
            "Chapter-only TOC preserves Swiss negative space on the contents page.",
        ],
    },
}

# Derived mapping so style ids are declared once (inside BUNDLES fields).
STYLE_TO_BUNDLE: dict[str, str] = {
    str(bundle["fields"]["style"]): profile_id for profile_id, bundle in BUNDLES.items()
}

CODE_FIELD_ORDER = ("style", "font", "density", "numbering", "accent", "cover", "toc", "bm", "cs", "cw")
SESSION_TAG_RE = re.compile(r"^[a-z0-9]{4,16}$")
# A chat client may escape the colon after a bracketed tag as Markdown.
# Accept that one delimiter variant outside the checksummed body.
CODE_LINE_RE = re.compile(r"^PDFM1\s+\[([a-z0-9]{4,16})\]\\?:\s+(.+);\s+crc=([0-9a-fA-F]{8})$")

PAIRING_CSS_BEGIN = "/* pdfm:pairing:start */"
PAIRING_CSS_END = "/* pdfm:pairing:end */"


def _style_tool():
    import template_tool

    return template_tool


def builtin_style_entries() -> list[dict[str, Any]]:
    """Return built-in style entries from ``template_tool``'s style index."""
    allowed = set(builtin_style_ids())
    entries = []
    for entry in _style_tool().load_index("style"):
        if entry.get("scope") == "builtin" or entry.get("id") in allowed:
            if entry.get("id") in allowed:
                entries.append({
                    "id": str(entry["id"]),
                    "name": str(entry.get("name") or entry["id"]),
                    "root": str(entry["root"]),
                    "summary": str(entry.get("summary") or ""),
                    "scope": str(entry.get("scope") or "builtin"),
                })
    return entries


def style_catalog_ids() -> list[str]:
    """Return the built-in style preset ids accepted by ``choice.style``."""
    return list(builtin_style_ids())


def resolve_style_entry(style_id: str) -> dict[str, Any]:
    """Resolve a normalized style id to an index-derived root, never a bare path."""
    if style_id == STYLE_CURRENT:
        return {"id": STYLE_CURRENT, "name": STYLE_CURRENT, "root": None, "summary": "", "scope": STYLE_CURRENT}
    for entry in builtin_style_entries():
        if entry["id"] == style_id:
            return entry
    fail(
        "pairing_style_unknown",
        f"Unknown built-in style preset '{style_id}'.",
        hint="Use 'current' or a built-in preset id listed by pairing_tool.py catalog --json.",
    )


def normalize_choice(raw: Any) -> dict[str, Any]:
    """Validate a choice mapping and return a complete normalized choice dict."""
    if not isinstance(raw, dict):
        fail("pairing_choice_invalid", "Pairing choice must be a JSON object.", details={"reason": "not_object"})
    unknown = sorted(set(raw) - set(CHOICE_KEYS))
    if unknown:
        fail(
            "pairing_choice_invalid",
            f"Unknown pairing choice field(s): {', '.join(unknown)}.",
            hint="Allowed fields: " + ", ".join(CHOICE_KEYS),
            details={"reason": "unknown_field", "fields": unknown},
        )
    merged = dict(DEFAULT_CHOICE)
    merged.update(raw)

    def enum_field(key: str, allowed: Any) -> str:
        value = merged[key]
        if not isinstance(value, str) or value not in allowed:
            choices = ", ".join(sorted(allowed))
            fail(
                "pairing_choice_invalid",
                f"Choice field '{key}' must be one of: {choices}.",
                details={"reason": "enum", "field": key, "value": value if isinstance(value, str) else None},
            )
        return value

    def bool_field(key: str) -> bool:
        value = merged[key]
        if type(value) is not bool:
            fail(
                "pairing_choice_invalid",
                f"Choice field '{key}' must be true or false (not a string or integer).",
                details={"reason": "bool", "field": key},
            )
        return value

    style = enum_field("style", set(style_catalog_ids()) | {STYLE_CURRENT})
    font = enum_field("font", set(FONT_OPTIONS))
    density = enum_field("density", set(DENSITY_OPTIONS))
    numbering = enum_field("numbering", set(NUMBERING_OPTIONS))
    accent = enum_field("accent", set(ACCENT_OPTIONS))
    cover_page = bool_field("cover_page")
    toc_page = bool_field("toc_page")
    toc_depth = merged["toc_depth"]
    if type(toc_depth) is not int or toc_depth not in (1, 2, 3):
        fail(
            "pairing_choice_invalid",
            "Choice field 'toc_depth' must be an integer 1, 2 or 3 (0 means omitting toc_page).",
            details={"reason": "toc_depth", "field": "toc_depth"},
        )
    bookmarks = bool_field("bookmarks")
    cover_size = enum_field("cover_size", set(COVER_SIZE_OPTIONS))
    cover_wrap = enum_field("cover_wrap", set(COVER_WRAP_OPTIONS))
    return {
        "style": style,
        "font": font,
        "density": density,
        "numbering": numbering,
        "accent": accent,
        "cover_page": cover_page,
        "toc_page": toc_page,
        "toc_depth": toc_depth,
        "bookmarks": bookmarks,
        "cover_size": cover_size,
        "cover_wrap": cover_wrap,
    }


def choice_hash(choice: dict[str, Any], context: dict[str, Any] | None = None) -> str:
    """Return a 64-hex SHA-256 over the canonical choice plus render context."""
    normalized = normalize_choice(choice)
    ctx = context or {}
    context_keys = (
        "title", "subtitle", "author", "date", "version", "language",
        "page_format", "layer_roots", "existing_style_id", "theme_snapshot_hash",
    )
    stable_ctx = {
        k: ctx.get(k) for k in context_keys
        if ctx.get(k) is not None and ctx.get(k) != {} and ctx.get(k) != ""
    }
    payload = json.dumps(
        {"choice": normalized, "context": stable_ctx}, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def bundle_choice(profile: str) -> dict[str, Any]:
    """Return the full normalized choice for a curated bundle profile id."""
    if profile not in BUNDLES:
        fail(
            "pairing_profile_unknown",
            f"Unknown pairing profile '{profile}'.",
            hint="Known profiles: " + ", ".join(sorted(BUNDLES)),
        )
    raw = dict(DEFAULT_CHOICE)
    raw.update(BUNDLES[profile]["fields"])
    return normalize_choice(raw)


def bundle_for_style(style_id: str) -> dict[str, Any]:
    """Return a safe bundle whose ``style`` is ``style_id`` (curated or default)."""
    if style_id not in style_catalog_ids():
        fail("pairing_style_unknown", f"Unknown built-in style preset '{style_id}'.")
    profile = STYLE_TO_BUNDLE.get(style_id)
    if profile:
        return bundle_choice(profile)
    raw = dict(DEFAULT_CHOICE)
    raw["style"] = style_id
    return normalize_choice(raw)


def on_accent_for(accent_hex: str) -> str:
    """Pick a readable ``color.on_accent`` value (#ffffff first, else #1c1e21)."""
    for candidate in ("#ffffff", "#1c1e21"):
        if tokens_module.contrast_ratio(candidate, accent_hex) >= 4.5:
            return candidate
    fail("pairing_accent_contrast", f"Accent {accent_hex} cannot reach 4.5:1 contrast with white or dark ink.")


def token_overrides_for(choice: dict[str, Any]) -> dict[str, Any]:
    """Return the nested ``theme.json`` token patch for a choice (pure)."""
    c = normalize_choice(choice)
    patch: dict[str, Any] = {}

    if c["font"] != "preset":
        spec = FONT_OPTIONS[c["font"]]
        patch.setdefault("typography", {}).setdefault("body", {})["family"] = spec["body"]
        patch.setdefault("typography", {}).setdefault("heading", {}).update(
            {"family": spec["heading"], "weight": spec["weight"]}
        )
    if c["density"] != "preset":
        dspec = DENSITY_OPTIONS[c["density"]]
        body_patch = patch.setdefault("typography", {}).setdefault("body", {})
        body_patch["size"] = dspec["size"]
        body_patch["line_height"] = dspec["line_height"]
        patch["spacing"] = {"paragraph": dspec["paragraph"], "block": dspec["block"]}
    if c["numbering"] != "preset":
        patch["numbering"] = {"chapter": c["numbering"]}
    if c["accent"] != "preset":
        hex_value = str(ACCENT_OPTIONS[c["accent"]]["hex"])
        patch["color"] = {
            "accent": hex_value,
            "link": hex_value,
            "on_accent": on_accent_for(hex_value),
        }
    if c["toc_page"]:
        patch["toc"] = {"depth": int(c["toc_depth"])}
    default_excluded = list(tokens_module.default_tokens()["outline"]["exclude_roles"])
    patch["outline"] = {"exclude_roles": list(ALL_ROLES) if not c["bookmarks"] else default_excluded}
    scale_value = COVER_SIZE_OPTIONS[c["cover_size"]]
    if scale_value is not None:
        patch.setdefault("typography", {}).setdefault("scale", {})["cover"] = scale_value
    return patch


def _flatten_leaves(value: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, dict):
            out.update(_flatten_leaves(item, path))
        else:
            out[path] = item
    return out


def token_changes(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """Return sorted leaf-level token differences between two token dicts."""
    flat_before = _flatten_leaves(before)
    flat_after = _flatten_leaves(after)
    changes: list[dict[str, Any]] = []
    for path in sorted(set(flat_before) | set(flat_after)):
        old = flat_before.get(path)
        new = flat_after.get(path)
        if old != new:
            changes.append({"path": path, "before": old, "after": new})
    return changes


def apply_tokens_to_theme(theme_dir: Path, choice: dict[str, Any]) -> list[dict[str, Any]]:
    """Merge pairing token overrides into ``theme/theme.json`` via ``tokens.save``."""
    theme_dir.mkdir(parents=True, exist_ok=True)
    before = tokens_module.load(theme_dir)
    patch = token_overrides_for(choice)
    merged = tokens_module.merge(before, patch)
    if "color" in patch:
        surface = str(merged["color"]["surface"])
        for role in ("accent", "link", "on_accent"):
            fg = str(merged["color"][role])
            bg = str(merged["color"]["accent"]) if role == "on_accent" else surface
            ratio = tokens_module.contrast_ratio(fg, bg)
            if ratio < 4.5:
                fail(
                    "pairing_accent_contrast",
                    f"color.{role} {fg} has {ratio}:1 contrast against {bg}; 4.5:1 is required.",
                    hint="Choose 'preset' accent for this style or another accent colour.",
                    details={"role": role, "foreground": fg, "background": bg, "ratio": ratio},
                )
    tokens_module.save(theme_dir, merged)
    after = tokens_module.load(theme_dir)
    return token_changes(before, after)


def css_rules_for(choice: dict[str, Any]) -> list[str]:
    """Return local CSS override rules (no colours, @import, @page or url())."""
    c = normalize_choice(choice)
    rules: list[str] = []
    if c["cover_page"] and c["cover_wrap"] == "wide":
        rules.append('.section[data-role="cover"] .cover-title { max-width: none; }')
    elif c["cover_page"] and c["cover_wrap"] == "balanced":
        rules.append('.section[data-role="cover"] .cover-title { text-wrap: balance; }')
    return rules


def render_managed_css_block(choice: dict[str, Any]) -> str:
    """Render the marked ``overrides.css`` block text (empty string when no rules)."""
    rules = css_rules_for(choice)
    if not rules:
        return ""
    lines = [
        PAIRING_CSS_BEGIN,
        "/* Managed by pairing_tool.py apply. Edits inside this block are replaced on re-apply. */",
        *rules,
        PAIRING_CSS_END,
    ]
    return "\n".join(lines)


def merge_managed_css(existing: str | None, choice: dict[str, Any]) -> tuple[str | None, bool]:
    """Return ``(new_text_or_None, changed)`` replacing only the marked block.

    ``None`` means the file should not be written (it does not exist and no
    pairing rules are requested, or an empty file would be left behind).
    User-authored CSS outside the markers is preserved byte for byte. Duplicate,
    nested, non-standalone or misordered markers fail before returning anything.
    """
    text = existing or ""
    block = render_managed_css_block(choice)
    b_count = text.count(PAIRING_CSS_BEGIN)
    e_count = text.count(PAIRING_CSS_END)
    if (b_count, e_count) not in ((0, 0), (1, 1)):
        fail(
            "pairing_css_marker_invalid",
            "theme/overrides.css must contain at most one pdfm:pairing marker pair.",
        )
    if b_count == 1:
        begin = text.find(PAIRING_CSS_BEGIN)
        end = text.find(PAIRING_CSS_END)
        begin_line_start = text.rfind("\n", 0, begin) + 1
        end_line_start = text.rfind("\n", 0, end) + 1
        after_begin = begin + len(PAIRING_CSS_BEGIN)
        begin_eol = text.find("\n", after_begin)
        begin_line_content_stop = len(text) if begin_eol == -1 else begin_eol
        after_end = end + len(PAIRING_CSS_END)
        eol = text.find("\n", after_end)
        end_line_content_stop = len(text) if eol == -1 else eol
        end_line_stop = len(text) if eol == -1 else eol + 1
        lines_ok = (
            begin < end
            and begin_line_start < end_line_start
            and text[begin_line_start:begin].strip() == ""
            and text[after_begin:begin_line_content_stop].strip() == ""
            and text[end_line_start:end].strip() == ""
            and text[after_end:end_line_content_stop].strip() == ""
        )
        if not lines_ok:
            fail(
                "pairing_css_marker_invalid",
                "Each pdfm:pairing marker must sit alone on its own line with start before end.",
            )
        if block:
            new_text = text[:begin_line_start] + block + "\n" + text[end_line_stop:]
        else:
            new_text = text[:begin_line_start] + text[end_line_stop:]
    elif block:
        sep = "" if (not text or text.endswith("\n")) else "\n"
        new_text = text + sep + block + "\n"
    else:
        if existing is None or not text.strip():
            return None, False
        return existing, False
    changed = (existing or "") != new_text
    return new_text, changed


def choice_to_code_fields(choice: dict[str, Any]) -> dict[str, str]:
    c = normalize_choice(choice)
    return {
        "style": c["style"],
        "font": c["font"],
        "density": c["density"],
        "numbering": c["numbering"],
        "accent": c["accent"],
        "cover": "1" if c["cover_page"] else "0",
        "toc": str(c["toc_depth"]) if c["toc_page"] else "0",
        "bm": "1" if c["bookmarks"] else "0",
        "cs": c["cover_size"],
        "cw": c["cover_wrap"],
    }


def code_body(choice: dict[str, Any]) -> str:
    fields = choice_to_code_fields(choice)
    return "; ".join(f"{k}={fields[k]}" for k in CODE_FIELD_ORDER)


def crc32_hex(text: str) -> str:
    return f"{zlib.crc32(text.encode('utf-8')) & 0xFFFFFFFF:08x}"


def format_code(choice: dict[str, Any], session_tag: str) -> str:
    """Format a ``PDFM1 [<tag>]: ...; crc=<hex8>`` selection code."""
    if not isinstance(session_tag, str) or not SESSION_TAG_RE.match(session_tag):
        fail("pairing_session_invalid", "Session tag must match ^[a-z0-9]{4,16}$.")
    body = code_body(choice)
    return f"{CODE_VERSION} [{session_tag}]: {body}; crc={crc32_hex(body)}"


def parse_code(text: str, *, expected_session: str | None = None) -> dict[str, Any]:
    """Parse and machine-validate a pasted ``PDFM1`` selection code."""
    if not isinstance(text, str) or len(text) > 4096:
        fail("pairing_code_invalid", "Selection code must be a string of at most 4096 characters.",
             details={"reason": "length"})
    lines = []
    for raw_line in text.splitlines() or [text]:
        cleaned = raw_line.strip().strip("`").strip()
        if cleaned.upper().startswith(CODE_VERSION):
            lines.append(cleaned)
    if len(lines) != 1:
        fail(
            "pairing_code_invalid",
            "Expected exactly one line starting with PDFM1.",
            details={"reason": "line_count", "count": len(lines)},
        )
    match = CODE_LINE_RE.match(lines[0])
    if not match:
        fail("pairing_code_invalid", "Selection code does not match the PDFM1 format.",
             details={"reason": "format"})
    session_tag, body, crc = match.group(1), match.group(2), match.group(3).lower()
    if not hmac.compare_digest(crc32_hex(body), crc):
        fail("pairing_code_invalid", "Selection code checksum (crc) does not match its contents.",
             details={"reason": "crc"})
    pairs = body.split("; ")
    parsed: dict[str, str] = {}
    for pair in pairs:
        if "=" not in pair:
            fail("pairing_code_invalid", f"Malformed field '{pair}' in selection code.",
                 details={"reason": "field_format"})
        key, value = pair.split("=", 1)
        if key not in CODE_FIELD_ORDER or key in parsed or not value:
            fail("pairing_code_invalid", f"Unexpected or duplicate field '{key}' in selection code.",
                 details={"reason": "field_key", "field": key})
        parsed[key] = value
    if set(parsed) != set(CODE_FIELD_ORDER) or len(pairs) != len(CODE_FIELD_ORDER):
        fail("pairing_code_invalid", "Selection code is missing one or more required fields.",
             details={"reason": "field_missing"})
    if expected_session is not None and session_tag != expected_session:
        fail("pairing_code_session_mismatch",
             f"Selection code session '{session_tag}' does not match expected session '{expected_session}'.",
             details={"reason": "session", "session_tag": session_tag, "expected_session": expected_session})

    raw: dict[str, Any] = {
        "style": parsed["style"],
        "font": parsed["font"],
        "density": parsed["density"],
        "numbering": parsed["numbering"],
        "accent": parsed["accent"],
        "cover_size": parsed["cs"],
        "cover_wrap": parsed["cw"],
    }
    if parsed["cover"] in ("0", "1"):
        raw["cover_page"] = parsed["cover"] == "1"
    else:
        fail("pairing_choice_invalid", "Field 'cover' in selection code must be 0 or 1.",
             details={"reason": "code_cover"})
    if parsed["toc"] in ("0", "1", "2", "3"):
        raw["toc_page"] = parsed["toc"] != "0"
        raw["toc_depth"] = int(parsed["toc"]) if parsed["toc"] != "0" else DEFAULT_CHOICE["toc_depth"]
    else:
        fail("pairing_choice_invalid", "Field 'toc' in selection code must be 0, 1, 2 or 3.",
             details={"reason": "code_toc"})
    if parsed["bm"] in ("0", "1"):
        raw["bookmarks"] = parsed["bm"] == "1"
    else:
        fail("pairing_choice_invalid", "Field 'bm' in selection code must be 0 or 1.",
             details={"reason": "code_bm"})

    choice = normalize_choice(raw)
    return {
        "ok": True,
        "schema": SCHEMA,
        "session_tag": session_tag,
        "crc": crc,
        "choice": choice,
        "code": format_code(choice, session_tag),
    }


def scan_existing_roles(project: Any) -> dict[str, list[str]]:
    """Read-only scan of ``content/`` role files (never fails on partial files)."""
    found: dict[str, list[str]] = {"cover": [], "toc": []}
    if project is None or not project.content.is_dir():
        return found
    for path in sorted(project.content.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".md", ".html"):
            continue
        role: str | None = None
        try:
            meta, _body = frontmatter.parse(path.read_text(encoding="utf-8-sig"), path.name)
            value = meta.get("role")
            role = str(value) if value else "chapter"
        except (OSError, ValueError, PdfmError):
            try:
                fallback_text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line in fallback_text.splitlines()[:20]:
                stripped = line.strip()
                if stripped.startswith("role:"):
                    role = stripped.split(":", 1)[1].strip().strip("'\"")
                    break
        if role in found:
            found[role].append(posix(path.relative_to(project.root)))
    return found


def content_plan_for(
    project: Any,
    choice: dict[str, Any],
    *,
    existing: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Return the content intent for the Executor/agent (tool never writes content/)."""
    c = normalize_choice(choice)
    if existing is None:
        existing = scan_existing_roles(project)

    def role_entry(wanted: bool, files: list[str], author_action: str) -> dict[str, Any]:
        if wanted:
            action = "keep_existing" if files else author_action
        else:
            action = "remove_existing_by_agent" if files else "omit_section"
        return {"wanted": wanted, "existing": files, "action": action}

    cover = role_entry(c["cover_page"], existing["cover"], "author_cover_role_section")
    toc = role_entry(c["toc_page"], existing["toc"], "author_toc_role_section_empty_body")
    toc["depth"] = int(c["toc_depth"]) if c["toc_page"] else None
    toc["do_not_insert_pdfm_toc_directive"] = True
    return {
        "cover": cover,
        "toc": toc,
        "bookmarks": bool(c["bookmarks"]),
        "bookmarks_token_note": "handled_by_outline_tokens",
    }


def catalog_payload() -> dict[str, Any]:
    """Return the full option catalog and curated bundles for clients and agents."""
    return {
        "ok": True,
        "schema": SCHEMA,
        "defaults": dict(DEFAULT_CHOICE),
        "styles": builtin_style_entries(),
        "fonts": [{"id": k, "label": v["label"]} for k, v in FONT_OPTIONS.items()],
        "densities": [{"id": k, "label": v["label"]} for k, v in DENSITY_OPTIONS.items()],
        "numberings": [{"id": k, "label": v} for k, v in NUMBERING_OPTIONS.items()],
        "accents": [{"id": k, "label": str(v["label"]), "hex": v["hex"]} for k, v in ACCENT_OPTIONS.items()],
        "cover_sizes": list(COVER_SIZE_OPTIONS.keys()),
        "cover_wraps": list(COVER_WRAP_OPTIONS),
        "bundles": [
            {
                "id": pid,
                "label": bundle["label"],
                "reasons": list(bundle["reasons"]),
                "choice": bundle_choice(pid),
            }
            for pid, bundle in BUNDLES.items()
        ],
        "code_fields": list(CODE_FIELD_ORDER),
    }


def flatten_choice_tokens(choice: dict[str, Any]) -> dict[str, Any]:
    """Return dotted token paths for token_overrides_for (diagnostics)."""
    return _flatten_leaves(token_overrides_for(choice))
