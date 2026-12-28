# -*- coding: utf-8 -*-
"""Figure identity, binding record, planning and preview geometry.

Implements the shared `assets/figures.json` record (schema
`pdf-master-figures/1`) that binds each figure placement in `content/` to one
chosen asset, its provenance, its purpose and an optional crop. This module
reads, validates and resolves that record; a dedicated asset command writes it.
The builder calls :func:`load_bindings` and resolves every placement so each
bound asset becomes a recorded input of the build.
"""

from __future__ import annotations

import json
import math
import os
import re
from fractions import Fraction
from pathlib import Path
from typing import Any

from .errors import fail
from .paths import posix

FIGURES_SCHEMA = "pdf-master-figures/1"
GEOMETRY_SCHEMA = "pdf-master-figure-geometry/1"
FIGURES_FILE = "figures.json"
GEOMETRY_FILE = "figures.geometry.json"
INTENTS = ("factual", "data", "procedure", "concept")
STATUSES = ("draft", "approved", "needs_review", "rejected")
FITS = ("contain", "cover")
SOURCE_KINDS = ("user", "source_extract", "collection", "chart_svg", "generated", "external", "host", "locked")
FIG_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
WINDOWS_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
SVG_VIEWBOX_RE = re.compile(r'viewBox\s*=\s*["\']\s*([-0-9.]+)[ ,]+([-0-9.]+)[ ,]+([-0-9.]+)[ ,]+([-0-9.]+)\s*["\']', re.I)
DEFAULT_REQUIRED = {
    "factual": ["identity", "viewpoint", "source"],
    "data": ["labels", "units", "scale", "geometry"],
    "procedure": ["step order", "arrows"],
    "concept": [],
}
DEFAULT_FIGURE_POLICY: dict[str, Any] = {
    "external_search": False,
    "generation": False,
    "collections": [],
    "min_effective_dpi": 150.0,
    "target_width_mm": 120.0,
}
CROP_LOSS_WARN = 0.35
_ASPECT_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[:x/]\s*(\d+(?:\.\d+)?)\s*$", re.I)


def _issue(code: str, message: str, figure: str | None = None, severity: str = "error",
           hint: str | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if figure:
        record["figure"] = figure
    if hint:
        record["hint"] = hint
    return record


def record_path(project: Any) -> Path:
    return project.assets / FIGURES_FILE


def geometry_path(project: Any) -> Path:
    return project.build / GEOMETRY_FILE


def empty_record() -> dict[str, Any]:
    return {"schema": FIGURES_SCHEMA, "figures": []}


def normalize_record(raw: Any) -> dict[str, Any]:
    """Return one canonical record shape from the current object or the legacy list form."""
    if raw is None:
        return empty_record()
    if isinstance(raw, list):
        return {"schema": FIGURES_SCHEMA, "figures": list(raw)}
    if not isinstance(raw, dict):
        fail("figures_invalid", "assets/figures.json must contain an object or a list of bindings.",
             hint="Use the pdf-master-figures/1 object form: {\"schema\": ..., \"figures\": [...]}.")
    schema = raw.get("schema") or FIGURES_SCHEMA
    figures = raw.get("figures", [])
    if isinstance(figures, dict):
        entries: list[Any] = []
        for key, value in figures.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry.setdefault("id", key)
            else:
                entry = value
            entries.append(entry)
    elif isinstance(figures, list):
        entries = list(figures)
    else:
        fail("figures_invalid", "The 'figures' member of assets/figures.json must be a list or an object.",
             hint="Store one entry per placement, keyed or listed by id.")
    return {"schema": str(schema), "figures": entries}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def aspect_ratio_value(value: Any) -> float | None:
    """Normalize a target aspect ratio (scalar or [w, h]) to a positive float."""
    if value is None or isinstance(value, bool):
        return None
    if _number(value):
        return float(value) if float(value) > 0 else None
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(_number(v) for v in value):
        width, height = float(value[0]), float(value[1])
        if width > 0 and height > 0:
            return round(width / height, 6)
    return None


def parse_aspect(value: Any) -> tuple[float, float] | None:
    """Parse an aspect value ("3:2", a positive ratio number or [w, h]) into a positive pair."""
    if value is None or isinstance(value, bool):
        return None
    if _number(value):
        ratio = float(value)
        if ratio <= 0:
            return None
        frac = Fraction(str(ratio)).limit_denominator(1000)
        return (float(frac.numerator), float(frac.denominator))
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(_number(v) for v in value):
        width, height = float(value[0]), float(value[1])
        if width > 0 and height > 0:
            return (width, height)
        return None
    if isinstance(value, str):
        match = _ASPECT_RE.match(value)
        if match:
            width, height = float(match.group(1)), float(match.group(2))
            if width > 0 and height > 0:
                return (width, height)
    return None


def normalize_aspect(value: Any) -> str | None:
    """Return the canonical reduced ratio string (for example "3:2") or None when invalid."""
    pair = parse_aspect(value)
    if pair is None:
        return None
    width, height = pair
    if abs(width - round(width)) < 1e-6 and abs(height - round(height)) < 1e-6:
        whole_w, whole_h = int(round(width)), int(round(height))
        divisor = math.gcd(whole_w, whole_h) or 1
        return f"{whole_w // divisor}:{whole_h // divisor}"
    frac = Fraction(width / height).limit_denominator(1000)
    return f"{frac.numerator}:{frac.denominator}"


def aspect_css(value: Any) -> str | None:
    """Return the CSS aspect-ratio value for an aspect field, for example "3 / 2"."""
    pair = parse_aspect(value)
    if pair is None:
        return None
    width, height = pair
    def _number_text(item: float) -> str:
        return f"{item:.4f}".rstrip("0").rstrip(".")
    return f"{_number_text(width)} / {_number_text(height)}"


def format_percent(value: float) -> str:
    """Format a [0, 1] focus coordinate as a CSS percentage."""
    text = f"{float(value) * 100:.3f}".rstrip("0").rstrip(".")
    return f"{text or '0'}%"


def effective_resolution(
    width: Any,
    height: Any,
    *,
    fit: str = "contain",
    aspect: Any = None,
    focus: Any = None,
    target_width_mm: float = 120.0,
    min_effective_dpi: float = 150.0,
) -> dict[str, Any]:
    """Estimate effective dpi from visible pixels after cropping against the displayed width."""
    if not (_number(width) and _number(height) and float(width) > 0 and float(height) > 0):
        return {
            "effective_dpi": None, "min_dpi": float(min_effective_dpi), "below_min": False,
            "source_pixels": None, "visible_pixels": None, "cropped_fraction": 0.0,
            "large_crop": False, "crop_box": [0.0, 0.0, 1.0, 1.0], "fit": fit,
            "aspect": normalize_aspect(aspect), "focus": [0.5, 0.5],
            "target_width_mm": float(target_width_mm), "warnings": [],
        }
    source_w, source_h = float(width), float(height)
    focus_pair = [0.5, 0.5]
    if isinstance(focus, (list, tuple)) and len(focus) == 2 and all(
            _number(v) and 0.0 <= float(v) <= 1.0 for v in focus):
        focus_pair = [float(focus[0]), float(focus[1])]
    visible_w, visible_h = source_w, source_h
    crop_box = [0.0, 0.0, 1.0, 1.0]
    pair = parse_aspect(aspect) if fit == "cover" else None
    if fit == "cover" and pair is not None:
        target_ratio = pair[0] / pair[1]
        source_ratio = source_w / source_h
        if source_ratio > target_ratio + 1e-9:
            visible_w = source_h * target_ratio
        elif source_ratio < target_ratio - 1e-9:
            visible_h = source_w / target_ratio
        left = focus_pair[0] * (source_w - visible_w)
        top = focus_pair[1] * (source_h - visible_h)
        crop_box = [
            round(left / source_w, 4), round(top / source_h, 4),
            round(visible_w / source_w, 4), round(visible_h / source_h, 4),
        ]
    display_inches = float(target_width_mm) / 25.4 if float(target_width_mm) > 0 else 0.0
    dpi = visible_w / display_inches if display_inches > 0 else None
    cropped = max(0.0, 1.0 - (visible_w * visible_h) / (source_w * source_h))
    warnings: list[dict[str, Any]] = []
    if dpi is not None and dpi + 1e-6 < float(min_effective_dpi):
        warnings.append({
            "code": "low_effective_resolution", "severity": "warning",
            "message": f"{int(round(visible_w))}x{int(round(visible_h))} visible px gives "
                       f"{dpi:.0f} dpi at {float(target_width_mm):g}mm wide; "
                       f"the project minimum is {float(min_effective_dpi):g} dpi.",
        })
    if cropped >= CROP_LOSS_WARN:
        warnings.append({
            "code": "large_crop_loss", "severity": "warning",
            "message": f"The crop keeps {100 * (1 - cropped):.0f}% of the image "
                       f"({100 * cropped:.0f}% removed).",
        })
    return {
        "effective_dpi": round(dpi, 1) if dpi is not None else None,
        "min_dpi": float(min_effective_dpi),
        "below_min": bool(dpi is not None and dpi + 1e-6 < float(min_effective_dpi)),
        "source_pixels": [int(round(source_w)), int(round(source_h))],
        "visible_pixels": [int(round(visible_w)), int(round(visible_h))],
        "cropped_fraction": round(cropped, 4),
        "large_crop": bool(cropped >= CROP_LOSS_WARN),
        "crop_box": crop_box,
        "fit": fit,
        "aspect": normalize_aspect(aspect),
        "focus": focus_pair,
        "target_width_mm": float(target_width_mm),
        "warnings": warnings,
    }


def binding_css(bindings: dict[str, dict[str, Any]]) -> str:
    """Generate the one figure CSS block for cover/crop bindings; never inline styles."""
    rules: list[str] = []
    for figure_id in sorted(bindings):
        entry = bindings.get(figure_id)
        if not isinstance(entry, dict) or entry.get("fit") != "cover":
            continue
        pair = parse_aspect(entry.get("aspect"))
        ratio = aspect_css(entry.get("aspect"))
        if pair is None or ratio is None or not FIG_ID_RE.match(figure_id):
            continue
        focus = entry.get("focus")
        if not (isinstance(focus, (list, tuple)) and len(focus) == 2 and all(
                _number(v) and 0.0 <= float(v) <= 1.0 for v in focus)):
            focus = [0.5, 0.5]
        rules.append(
            f'[data-pdfm-figure="{figure_id}"] img {{ object-fit: cover; '
            f'object-position: {format_percent(focus[0])} {format_percent(focus[1])}; '
            f'aspect-ratio: {ratio}; }}'
        )
    return "\n".join(rules)


def safe_project_path(project: Any, rel: str) -> Path | None:
    """Return the project path for a safe project-relative reference, or None."""
    if not isinstance(rel, str):
        return None
    value = rel.strip().replace("\\", "/")
    if not value or value.startswith(("/", "#")) or WINDOWS_ABS_RE.match(value) or SCHEME_RE.match(value):
        return None
    normalized = posix(Path(value).as_posix())
    parts = normalized.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    root = project.root.resolve()
    target = (project.root / normalized).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return project.root / normalized


def validate_record(record: dict[str, Any], project: Any | None = None) -> list[dict[str, Any]]:
    """Validate a normalized record and return issue records (errors and warnings)."""
    issues: list[dict[str, Any]] = []
    if record.get("schema") != FIGURES_SCHEMA:
        issues.append(_issue("figure_record_schema_invalid",
                             f"Unsupported figure record schema '{record.get('schema')}'; expected {FIGURES_SCHEMA}."))
    entries = record.get("figures")
    if not isinstance(entries, list):
        issues.append(_issue("figure_record_invalid", "The figure record has no 'figures' list."))
        return issues
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            issues.append(_issue("figure_record_invalid", f"figures[{index}] must be an object."))
            continue
        figure_id = entry.get("id")
        if not isinstance(figure_id, str) or not FIG_ID_RE.match(figure_id):
            issues.append(_issue("figure_id_invalid",
                                 f"figures[{index}].id must match {FIG_ID_RE.pattern}, got {figure_id!r}.",
                                 figure=str(figure_id) if figure_id is not None else None))
            continue
        if figure_id in seen:
            issues.append(_issue("figure_id_duplicate", f"Figure id '{figure_id}' is bound more than once.",
                                 figure=figure_id))
        seen.add(figure_id)
        revision = entry.get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            issues.append(_issue("figure_revision_invalid",
                                 f"Figure '{figure_id}' needs an integer revision >= 1.", figure=figure_id))
        if "asset" in entry and entry.get("asset") is not None:
            asset = entry.get("asset")
            if not isinstance(asset, str) or safe_project_path_for(asset, project) is False:
                issues.append(_issue("figure_asset_invalid",
                                     f"Figure '{figure_id}' asset must be a project-relative path, got {asset!r}.",
                                     figure=figure_id))
        if "fit" in entry and entry.get("fit") not in FITS:
            issues.append(_issue("figure_fit_invalid",
                                 f"Figure '{figure_id}' fit must be one of {', '.join(FITS)}.", figure=figure_id))
        if "aspect" in entry and entry.get("aspect") is not None and parse_aspect(entry.get("aspect")) is None:
            issues.append(_issue("figure_aspect_invalid",
                                 f"Figure '{figure_id}' aspect must be a ratio like '3:2', a positive number "
                                 f"or [w, h], got {entry.get('aspect')!r}.", figure=figure_id))
        if entry.get("fit") == "cover" and parse_aspect(entry.get("aspect")) is None:
            issues.append(_issue("figure_aspect_missing",
                                 f"Figure '{figure_id}' uses fit 'cover' without an explicit aspect; no crop box.",
                                 figure=figure_id, severity="warning",
                                 hint="Add an aspect such as '3:2' to the binding."))
        if "focus" in entry:
            focus = entry.get("focus")
            if not (isinstance(focus, list) and len(focus) == 2 and all(_number(v) and 0.0 <= float(v) <= 1.0 for v in focus)):
                issues.append(_issue("figure_focus_invalid",
                                     f"Figure '{figure_id}' focus must be two numbers in [0, 1].", figure=figure_id))
        if "intent" in entry and entry.get("intent") not in INTENTS:
            issues.append(_issue("figure_intent_invalid",
                                 f"Figure '{figure_id}' intent must be one of {', '.join(INTENTS)}.", figure=figure_id))
        if "status" in entry and entry.get("status") not in STATUSES:
            issues.append(_issue("figure_status_invalid",
                                 f"Figure '{figure_id}' status must be one of {', '.join(STATUSES)}.",
                                 figure=figure_id))
        if "locked" in entry and not isinstance(entry.get("locked"), bool):
            issues.append(_issue("figure_locked_invalid", f"Figure '{figure_id}' locked must be a boolean.",
                                 figure=figure_id))
        for flag in ("required",):
            if flag in entry and not isinstance(entry.get(flag), bool):
                issues.append(_issue("figure_field_invalid",
                                     f"Figure '{figure_id}' {flag} must be a boolean.", figure=figure_id))
        for text_field in ("purpose", "alt", "caption", "reason"):
            if text_field in entry and not isinstance(entry.get(text_field), str):
                issues.append(_issue("figure_field_invalid",
                                     f"Figure '{figure_id}' {text_field} must be a string.", figure=figure_id))
        source = entry.get("source")
        if source is not None:
            if not isinstance(source, dict) or not str(source.get("kind") or "").strip():
                issues.append(_issue("figure_source_invalid",
                                     f"Figure '{figure_id}' source must be an object with a non-empty kind.",
                                     figure=figure_id))
            else:
                if source.get("kind") not in SOURCE_KINDS:
                    issues.append(_issue("figure_source_invalid",
                                         f"Figure '{figure_id}' source kind '{source.get('kind')}' is not registered.",
                                         figure=figure_id))
                for key in ("rights", "license", "attribution", "ref"):
                    if key in source and not isinstance(source.get(key), str):
                        issues.append(_issue("figure_source_invalid",
                                             f"Figure '{figure_id}' source.{key} must be a string.", figure=figure_id))
        plan = entry.get("plan")
        if plan is not None:
            issues.extend(_validate_plan(plan, figure_id))
        history = entry.get("history")
        if history is not None:
            if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
                issues.append(_issue("figure_history_invalid",
                                     f"Figure '{figure_id}' history must be a list of objects.", figure=figure_id))
        originals = entry.get("originals")
        if originals is not None:
            if not isinstance(originals, list):
                issues.append(_issue("figure_originals_invalid",
                                     f"Figure '{figure_id}' originals must be a list of project-relative paths.",
                                     figure=figure_id))
            else:
                for item in originals:
                    if not isinstance(item, str) or safe_project_path_for(item, project) is False:
                        issues.append(_issue("figure_originals_invalid",
                                             f"Figure '{figure_id}' original '{item}' must stay inside the project.",
                                             figure=figure_id))
    return issues


def _validate_plan(plan: Any, figure_id: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(plan, dict):
        return [_issue("figure_plan_invalid", f"Figure '{figure_id}' plan must be an object.", figure=figure_id)]
    if "question" in plan and not isinstance(plan.get("question"), str):
        issues.append(_issue("figure_plan_invalid", f"Figure '{figure_id}' plan.question must be a string.",
                             figure=figure_id))
    if "claim" in plan and not isinstance(plan.get("claim"), str):
        issues.append(_issue("figure_plan_invalid", f"Figure '{figure_id}' plan.claim must be a string.",
                             figure=figure_id))
    for key in ("required_details", "exclusions"):
        if key in plan and not (isinstance(plan.get(key), list) and all(isinstance(v, str) for v in plan.get(key))):
            issues.append(_issue("figure_plan_invalid",
                                 f"Figure '{figure_id}' plan.{key} must be a list of strings.", figure=figure_id))
    if "aspect_ratio" in plan and plan.get("aspect_ratio") is not None \
            and aspect_ratio_value(plan.get("aspect_ratio")) is None:
        issues.append(_issue("figure_plan_invalid",
                             f"Figure '{figure_id}' plan.aspect_ratio must be positive or [w, h].", figure=figure_id))
    if "essential" in plan and not isinstance(plan.get("essential"), bool):
        issues.append(_issue("figure_plan_invalid", f"Figure '{figure_id}' plan.essential must be a boolean.",
                             figure=figure_id))
    if "intent" in plan and plan.get("intent") not in INTENTS:
        issues.append(_issue("figure_plan_invalid",
                             f"Figure '{figure_id}' plan.intent must be one of {', '.join(INTENTS)}.",
                             figure=figure_id))
    if "chart" in plan and not isinstance(plan.get("chart"), dict):
        issues.append(_issue("figure_plan_invalid", f"Figure '{figure_id}' plan.chart must be an object.",
                             figure=figure_id))
    return issues


def safe_project_path_for(value: Any, project: Any | None) -> bool | None:
    """Return whether a value is a safe project-relative path without needing a project."""
    if not isinstance(value, str):
        return False
    text = value.strip().replace("\\", "/")
    if not text or text.startswith(("/", "#")) or WINDOWS_ABS_RE.match(text) or SCHEME_RE.match(text):
        return False
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return True


def read_record(project: Any, *, strict: bool = True) -> dict[str, Any]:
    """Read and normalize `assets/figures.json`; fail with a stable code when invalid."""
    path = record_path(project)
    if not path.is_file():
        return empty_record()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail("figures_invalid", f"assets/{FIGURES_FILE} cannot be read: {exc}",
             hint="Rewrite the record with the asset command or restore it from backup.")
    record = normalize_record(raw)
    issues = validate_record(record, project=project)
    errors = [item for item in issues if item["severity"] == "error"]
    if strict and errors:
        fail("figures_invalid", f"assets/{FIGURES_FILE}: {errors[0]['message']}", details={"issues": issues})
    return record


def load_bindings(project: Any) -> dict[str, dict[str, Any]]:
    """Return bindings keyed by figure id, validating the record strictly."""
    record = read_record(project, strict=True)
    return {entry["id"]: entry for entry in record["figures"]}


def serialize_record(record: dict[str, Any]) -> str:
    """Return the canonical on-disk JSON for a figure record."""
    entries = record.get("figures", [])
    if isinstance(entries, list):
        entries = sorted(entries, key=lambda item: str(item.get("id", "")) if isinstance(item, dict) else "")
    payload = {"schema": FIGURES_SCHEMA, "figures": entries}
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def write_record(project: Any, record: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically replace `assets/figures.json` (temporary file then os.replace)."""
    normalized = normalize_record(record)
    issues = validate_record(normalized, project=project)
    errors = [item for item in issues if item.get("severity") == "error"]
    if errors:
        fail("figures_invalid", f"assets/{FIGURES_FILE}: {errors[0]['message']}", details={"issues": issues})
    path = record_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".tmp-{os.getpid()}")
    try:
        temp.write_text(serialize_record(normalized), encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass
    return normalized


def stable_figure_id(section_id: str, ordinal: int, explicit: str | None = None) -> str:
    """Return the stable id of one figure placement.

    Explicit ids come from the figure's `data-figure-id` attribute; legacy
    content without one gets a placement id independent of page and filename.
    """
    if explicit is not None and str(explicit).strip():
        value = str(explicit).strip()
        if not FIG_ID_RE.match(value):
            fail("figure_id_invalid", f"Figure id '{value}' must match {FIG_ID_RE.pattern}.",
                 hint="Use lowercase letters, digits and hyphens, e.g. 'ch2-port-view'.")
        return value
    return f"{section_id}-fig-{ordinal}"


def normalize_plan(raw: dict[str, Any] | None, *, default_intent: str = "factual") -> dict[str, Any]:
    """Return a complete plan with the fields the brief requires."""
    data = dict(raw or {})
    intent = str(data.get("intent") or default_intent)
    if intent not in INTENTS:
        intent = default_intent if default_intent in INTENTS else "factual"
    essential = data.get("essential")
    if essential is None:
        essential = data.get("required", True)
    required_details = data.get("required_details")
    if required_details is None:
        required_details = list(DEFAULT_REQUIRED.get(intent, []))
    else:
        required_details = [str(item) for item in required_details]
    exclusions = data.get("exclusions")
    exclusions = [str(item) for item in exclusions] if isinstance(exclusions, list) else []
    aspect = aspect_ratio_value(data.get("aspect_ratio"))
    subject = data.get("subject")
    view = data.get("view")
    for token in required_details:
        low = token.strip().lower()
        if low.startswith("model:") and not subject:
            subject = token.split(":", 1)[1].strip()
        elif low.startswith("view:") and not view:
            view = token.split(":", 1)[1].strip()
    purpose = str(data.get("purpose") or data.get("question") or "").strip()
    plan: dict[str, Any] = {
        "purpose": purpose,
        "question": str(data.get("question") or purpose).strip(),
        "claim": str(data.get("claim") or data.get("assertion") or "").strip(),
        "required_details": required_details,
        "exclusions": exclusions,
        "aspect_ratio": aspect,
        "essential": bool(essential),
        "intent": intent,
    }
    if subject:
        plan["subject"] = str(subject)
    if view:
        plan["view"] = str(view)
    if data.get("ambiguous"):
        plan["ambiguous"] = True
    if isinstance(data.get("chart"), dict):
        plan["chart"] = dict(data["chart"])
    if isinstance(data.get("crop"), dict):
        plan["crop"] = dict(data["crop"])
    if data.get("fit"):
        plan["fit"] = str(data["fit"])
    if isinstance(data.get("focus"), list):
        plan["focus"] = list(data["focus"])
    return plan


def build_plan(figure: dict[str, Any], binding: dict[str, Any] | None) -> dict[str, Any]:
    """Combine the content context with binding overrides into one figure plan."""
    entry = binding or {}
    bplan = entry.get("plan") if isinstance(entry.get("plan"), dict) else {}
    intent = bplan.get("intent") or entry.get("intent") or figure.get("intent_hint") or "factual"
    purpose = entry.get("purpose") or bplan.get("purpose") or figure.get("caption") or figure.get("alt") \
        or figure.get("id") or "Figure"
    claim = bplan.get("claim") or figure.get("claim") or figure.get("caption") or ""
    merged: dict[str, Any] = {
        "intent": intent,
        "purpose": purpose,
        "question": bplan.get("question") or purpose,
        "claim": claim,
    }
    for key in ("required_details", "exclusions", "aspect_ratio", "subject", "view", "ambiguous", "chart",
                "crop", "fit", "focus"):
        if key in bplan:
            merged[key] = bplan[key]
    for key in ("required_details", "exclusions", "aspect_ratio", "subject", "view", "ambiguous", "chart",
                "crop", "fit", "focus"):
        if key not in merged and key in entry:
            merged[key] = entry[key]
    if "aspect_ratio" not in merged and figure.get("aspect_ratio") is not None:
        merged["aspect_ratio"] = figure.get("aspect_ratio")
    if "essential" in bplan:
        merged["essential"] = bplan["essential"]
    elif isinstance(entry.get("required"), bool):
        merged["essential"] = entry["required"]
    elif figure.get("essential") is not None:
        merged["essential"] = figure.get("essential")
    else:
        merged["essential"] = True
    return normalize_plan(merged, default_intent=intent)


def format_focus(focus: Any) -> str | None:
    if isinstance(focus, list) and len(focus) == 2 and all(_number(v) for v in focus):
        left = f"{float(focus[0]):.3f}".rstrip("0").rstrip(".")
        top = f"{float(focus[1]):.3f}".rstrip("0").rstrip(".")
        return f"{left or '0'},{top or '0'}"
    return None


def binding_summary(entry: dict[str, Any]) -> dict[str, Any]:
    """Return the manifest-sized summary of one binding (history and originals stay in the record)."""
    source = entry.get("source") if isinstance(entry.get("source"), dict) else None
    return {
        "revision": entry.get("revision"),
        "asset": entry.get("asset"),
        "locked": bool(entry.get("locked", False)),
        "status": entry.get("status") or "draft",
        "fit": entry.get("fit") or "contain",
        "focus": entry.get("focus") or [0.5, 0.5],
        "aspect": normalize_aspect(entry.get("aspect")) if entry.get("aspect") is not None else None,
        "source": dict(source) if source else None,
        "purpose": entry.get("purpose"),
        "intent": entry.get("intent"),
        "required": entry.get("required"),
        "reason": entry.get("reason"),
        "alt": entry.get("alt"),
        "caption": entry.get("caption"),
    }


def image_dimensions(path: Path) -> tuple[int | None, int | None]:
    """Read pixel dimensions for a raster image or the viewBox ratio source of an SVG."""
    if not path.is_file():
        return None, None
    suffix = path.suffix.lower()
    if suffix == ".svg":
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:20000]
        except OSError:
            return None, None
        match = SVG_VIEWBOX_RE.search(text)
        if match:
            width = float(match.group(3))
            height = float(match.group(4))
            if width > 0 and height > 0:
                return int(round(width)), int(round(height))
        return None, None
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:  # noqa: BLE001 - malformed or unsupported image
        return None, None


def asset_aspect(path: Path) -> float | None:
    width, height = image_dimensions(path)
    if width and height:
        return round(width / height, 6)
    return None


def read_policy(project: Any) -> dict[str, Any]:
    """Return the offline-safe figure policy from `project.json` (all enhancements off by default)."""
    raw = project.data.get("figures")
    raw = raw if isinstance(raw, dict) else {}
    collections = raw.get("collections")
    collections = [str(item) for item in collections] if isinstance(collections, list) else []
    try:
        min_dpi = float(raw.get("min_effective_dpi", DEFAULT_FIGURE_POLICY["min_effective_dpi"]))
    except (TypeError, ValueError):
        min_dpi = float(DEFAULT_FIGURE_POLICY["min_effective_dpi"])
    try:
        target_mm = float(raw.get("target_width_mm", DEFAULT_FIGURE_POLICY["target_width_mm"]))
    except (TypeError, ValueError):
        target_mm = float(DEFAULT_FIGURE_POLICY["target_width_mm"])
    return {
        "external_search": bool(raw.get("external_search", False)),
        "generation": bool(raw.get("generation", False)),
        "collections": collections,
        "min_effective_dpi": min_dpi,
        "target_width_mm": target_mm,
    }


def attach_geometry(project: Any, measurements: Any, html_sha256: str) -> dict[str, Any]:
    """Record the rendered page and bounds of figures for preview.

    Called by the render pipeline once the DOM measurements and page map are
    known. The file is tied to the built HTML digest so the builder only shows
    geometry that belongs to the current document; the page is recomputed on
    every render and never stored in `assets/figures.json`.
    """
    items = measurements.get("figures", []) if isinstance(measurements, dict) else measurements
    entries: list[dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        figure_id = item.get("id")
        if not isinstance(figure_id, str) or not figure_id.strip():
            continue
        page = item.get("page")
        page = int(page) if isinstance(page, int) and not isinstance(page, bool) and page >= 1 else None
        bounds = item.get("bounds")
        if isinstance(bounds, dict):
            try:
                bounds = [bounds.get("x", 0.0), bounds.get("y", 0.0), bounds.get("width", 0.0),
                          bounds.get("height", 0.0)]
            except Exception:  # noqa: BLE001
                bounds = None
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(_number(v) for v in bounds):
            clean_bounds = [round(float(v), 2) for v in bounds]
        else:
            clean_bounds = None
        entries.append({"id": figure_id.strip(), "page": page, "bounds": clean_bounds})
    payload = {"schema": GEOMETRY_SCHEMA, "html_sha256": html_sha256, "figures": entries}
    path = geometry_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"schema": GEOMETRY_SCHEMA, "path": project.rel(path), "count": len(entries),
            "html_sha256": html_sha256}


def load_geometry(project: Any, html_sha256: str) -> dict[str, dict[str, Any]]:
    """Return figure geometry only when it was measured for this exact HTML digest."""
    path = geometry_path(project)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict) or payload.get("html_sha256") != html_sha256:
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in payload.get("figures", []):
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            result[item["id"]] = {"page": item.get("page"), "bounds": item.get("bounds")}
    return result


def plan_figures(project: Any, section: str | None = None) -> list[dict[str, Any]]:
    """Compute the planning record for every figure placement without writing anything."""
    from . import builder

    built = builder.build(project, write=False)
    figures = built.get("figures", [])
    if section:
        figures = [item for item in figures if item.get("section") == section or item.get("id") == section]
    return [{
        "id": item["id"],
        "section": item["section"],
        "ordinal": item["ordinal"],
        "intent": item["intent"],
        "purpose": item["purpose"],
        "required": item["required"],
        "plan": item["plan"],
        "asset": item.get("asset"),
        "binding": item.get("binding"),
    } for item in figures]


def inventory(project: Any, section: str | None = None) -> dict[str, Any]:
    """Return the read-only figure inventory, resolved bindings and record issues."""
    from . import builder

    built = builder.build(project, write=False)
    figures = built.get("figures", [])
    content_issues = [item for item in built.get("content_issues", [])
                      if str(item.get("code", "")).startswith("figure")]
    record = read_record(project, strict=True)
    issues = list(validate_record(record, project=project))
    known = {item["id"] for item in figures}
    orphans = [entry["id"] for entry in record["figures"] if entry.get("id") not in known]
    for entry in record["figures"]:
        if entry.get("id") in known:
            asset = entry.get("asset")
            if asset and safe_project_path(project, asset) is not None \
                    and not (project.root / asset).is_file():
                issues.append(_issue("figure_asset_missing",
                                     f"Figure '{entry['id']}' asset '{asset}' does not exist.",
                                     figure=entry["id"],
                                     severity="error" if entry.get("locked") else "warning",
                                     hint="Restore the file or select a replacement."))
    if section:
        figures = [item for item in figures if item.get("section") == section or item.get("id") == section]
    return {
        "schema": FIGURES_SCHEMA,
        "record": project.rel(record_path(project)) if record_path(project).is_file() else None,
        "figures": figures,
        "orphans": orphans,
        "issues": content_issues + issues,
    }


def match_project(project: Any, section: str | None = None,
                  vision_responses: dict[str, Any] | None = None) -> dict[str, Any]:
    """Plan, match and store figure selections; see :mod:`pdfm.figure_match`."""
    from . import figure_match

    return figure_match.match_project(project, section=section, vision_responses=vision_responses)
