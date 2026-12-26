# -*- coding: utf-8 -*-
"""Figure planning, candidate matching, ranking and selection policy.

Implements the selection rules of the visual-assets brief: plan before
retrieval, prefer an existing human lock, then user originals and extracted
source images, then approved local collections; reject contradictions, unknown
rights on external assets and insufficient resolution before ranking; rank by
subject match, context, source reliability and composition in that order; and
defer to human review when vision is unavailable or the claim is ambiguous.

Nothing in this module performs network I/O. External search and illustration
generation are project choices that are off by default; when enabled the module
only returns request payloads (approved terms or an illustration brief) for the
host to execute.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from . import figures as figures_module
from .errors import fail

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg")
SOURCE_RELIABILITY = {
    "locked": 100.0,
    "user": 90.0,
    "chart_svg": 85.0,
    "source_extract": 80.0,
    "collection": 60.0,
    "host": 50.0,
    "external": 35.0,
    "generated": 10.0,
}
APPROVED_RIGHTS = {
    "approved", "owned", "licensed", "public-domain", "public domain", "cc0", "cc-by", "cc-by-sa",
    "internal", "generated", "project-data",
}
UNKNOWN_RIGHTS = {"", "unknown", "unverified", "none", "unclear"}
WRITING_RIGHTS_KINDS = {"external", "host", "collection"}
FALLBACKS = {
    "factual": "request_evidence",
    "data": "table",
    "procedure": "flag_missing_steps",
    "concept": "typography_or_simple_diagram",
}
TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


# -- normalization and helpers -------------------------------------------------

def norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold())


def tokens(value: Any) -> list[str]:
    return TOKEN_RE.findall(norm(value))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    base = dict(figures_module.DEFAULT_FIGURE_POLICY)
    if isinstance(policy, dict):
        if "external_search" in policy:
            base["external_search"] = bool(policy["external_search"])
        if "generation" in policy:
            base["generation"] = bool(policy["generation"])
        if "collections" in policy and isinstance(policy["collections"], list):
            base["collections"] = [str(item) for item in policy["collections"]]
        for key in ("min_effective_dpi", "target_width_mm"):
            if key in policy and _is_number(policy[key]) and float(policy[key]) > 0:
                base[key] = float(policy[key])
    return base


def normalize_candidate(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    candidate = dict(raw)
    candidate["id"] = str(candidate.get("id") or f"candidate-{index}")
    source = candidate.get("source")
    if not isinstance(source, dict):
        source = {}
    source = dict(source)
    source["kind"] = str(source.get("kind") or "collection").strip().lower()
    source["ref"] = str(source.get("ref") or candidate.get("ref") or candidate.get("path") or "")
    source["rights"] = str(source.get("rights") or "").strip()
    source["license"] = str(source.get("license") or "").strip()
    source["attribution"] = str(source.get("attribution") or "").strip()
    candidate["source"] = source
    candidate["kind"] = str(candidate.get("kind") or "photo").strip().lower()
    for key in ("evidence", "details", "steps", "tags", "conflicts"):
        value = candidate.get(key)
        if value is None:
            candidate[key] = []
        elif isinstance(value, str):
            candidate[key] = [value]
        else:
            candidate[key] = [str(item) for item in value] if isinstance(value, list) else []
    for key in ("width", "height"):
        value = candidate.get(key)
        if _is_number(value) and float(value) > 0:
            candidate[key] = int(round(float(value)))
        else:
            candidate[key] = None
    path = candidate.get("path")
    file_path: Path | None = None
    if isinstance(path, str) and path.strip():
        file_path = Path(path)
        if not file_path.is_absolute():
            file_path = None
    if file_path is not None and file_path.is_file():
        if candidate.get("width") is None or candidate.get("height") is None:
            width, height = figures_module.image_dimensions(file_path)
            candidate["width"] = candidate.get("width") or width
            candidate["height"] = candidate.get("height") or height
        if not candidate.get("sha256"):
            candidate["sha256"] = _sha256_file(file_path)
    if candidate.get("width") and candidate.get("height"):
        candidate.setdefault("aspect", round(candidate["width"] / candidate["height"], 6))
    candidate.setdefault("aspect", None)
    candidate.setdefault("sha256", None)
    candidate.setdefault("visual_hash", None)
    return candidate


def _candidate_text(candidate: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("subject", "model", "version", "view", "title", "caption", "context", "description", "alt"):
        value = candidate.get(key)
        if value:
            parts.append(str(value))
    for key in ("tags", "evidence", "details", "steps"):
        parts.extend(str(item) for item in candidate.get(key) or [])
    return norm(" ".join(parts))


def _evidence_set(candidate: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for key in ("evidence", "details", "tags"):
        for item in candidate.get(key) or []:
            values.add(norm(item))
    for item in candidate.get("steps") or []:
        values.add(f"step:{norm(item)}")
        values.add(norm(item))
    return values


def _evidence_text(candidate: dict[str, Any]) -> str:
    return norm(" | ".join(sorted(_evidence_set(candidate))))


def requirement_matched(requirement: str, candidate: dict[str, Any]) -> bool:
    req = norm(requirement)
    if not req:
        return True
    evidence = _evidence_set(candidate)
    text = _evidence_text(candidate)
    if req in evidence or req in text:
        return True
    if req.startswith("step:"):
        step = req.split(":", 1)[1].strip()
        steps = {norm(item) for item in candidate.get("steps") or []}
        return step in steps or f"step:{step}" in evidence
    if req.startswith("model:"):
        expected = req.split(":", 1)[1].strip()
        actual = norm(candidate.get("model") or candidate.get("subject") or "")
        return bool(actual) and (expected in actual or actual in expected)
    if req.startswith("view:"):
        expected = req.split(":", 1)[1].strip()
        return norm(candidate.get("view") or "") == expected
    if req in ("identity", "subject"):
        return bool(candidate.get("model") or candidate.get("subject"))
    if req in ("viewpoint", "view"):
        return bool(candidate.get("view"))
    if req == "source":
        source = candidate.get("source") or {}
        return bool(source.get("kind") and source.get("ref"))
    if req == "geometry":
        if candidate.get("geometry_ok") is True:
            return True
        return "geometry" in evidence
    if req in ("labels", "units"):
        value = candidate.get(req)
        if value:
            return True
        return req in evidence
    return False


def candidate_dimensions(candidate: dict[str, Any]) -> tuple[int | None, int | None]:
    width, height = candidate.get("width"), candidate.get("height")
    if not (isinstance(width, int) and isinstance(height, int)):
        path = candidate.get("_file")
        if path:
            width, height = figures_module.image_dimensions(Path(path))
    return width, height


def _is_vector(candidate: dict[str, Any]) -> bool:
    if candidate.get("vector") is True:
        return True
    if candidate.get("kind") in ("chart", "table", "vector_diagram", "diagram"):
        return True
    path = str(candidate.get("path") or candidate.get("_file") or "").lower()
    return path.endswith(".svg")


def _contradiction(candidate: dict[str, Any], plan: dict[str, Any]) -> tuple[str, str] | None:
    subject = norm(plan.get("subject") or "")
    view = norm(plan.get("view") or "")
    cand_subject = norm(candidate.get("subject") or candidate.get("model") or "")
    cand_model = norm(candidate.get("model") or "")
    cand_view = norm(candidate.get("view") or "")
    if subject and (cand_subject or cand_model):
        actual = cand_subject or cand_model
        if subject not in actual and actual not in subject:
            return ("subject_contradiction",
                    f"Candidate shows '{actual or cand_model}' but the brief requires '{subject}'.")
    if view and cand_view and cand_view != view:
        return ("wrong_view", f"Candidate shows the '{cand_view}' view but the brief requires '{view}'.")
    for requirement in plan.get("required_details") or []:
        low = norm(requirement)
        if low.startswith("model:"):
            expected = low.split(":", 1)[1].strip()
            actual = cand_model or cand_subject
            if actual and expected not in actual and actual not in expected:
                return ("subject_contradiction",
                        f"Candidate shows model '{actual}' but the brief requires '{expected}'.")
        if low.startswith("view:"):
            expected = low.split(":", 1)[1].strip()
            if cand_view and cand_view != expected:
                return ("wrong_view",
                        f"Candidate shows the '{cand_view}' view but the brief requires '{expected}'.")
        if low.startswith("version:"):
            expected = low.split(":", 1)[1].strip()
            actual = norm(candidate.get("version") or "")
            if actual and actual != expected:
                return ("wrong_version",
                        f"Candidate has version '{actual}' but the brief requires '{expected}'.")
    text = _candidate_text(candidate)
    for exclusion in plan.get("exclusions") or []:
        token = norm(exclusion)
        if not token:
            continue
        if ":" in token:
            field, value = token.split(":", 1)
            field = field.strip()
            value = value.strip()
            actual = ""
            if field in ("model", "version", "view", "kind", "subject", "status"):
                actual = norm(candidate.get(field) or (candidate.get("model") if field == "model" else ""))
            if actual and (actual == value or value in actual):
                return ("excluded_contradiction",
                        f"Candidate matches excluded '{exclusion}'.")
            if field in ("tag", "evidence", "detail"):
                merged = _evidence_set(candidate) | {norm(item) for item in candidate.get("tags") or []}
                if any(value in item or item in value for item in merged if item):
                    return ("excluded_contradiction",
                            f"Candidate matches excluded '{exclusion}'.")
        elif token in text:
            return ("excluded_contradiction", f"Candidate matches excluded '{exclusion}'.")
    for conflict in candidate.get("conflicts") or []:
        token = norm(conflict)
        plan_text = norm(" ".join([str(plan.get("purpose") or ""), str(plan.get("claim") or ""),
                                   str(plan.get("subject") or ""), " ".join(plan.get("required_details") or [])]))
        if token and token in plan_text:
            return ("declared_conflict", f"Candidate declares a conflict with '{conflict}'.")
    return None


def evaluate_candidate(candidate: dict[str, Any], plan: dict[str, Any],
                       policy: dict[str, Any]) -> dict[str, Any]:
    """Decide whether a candidate is viable and collect blocking flags."""
    intent = plan.get("intent", "factual")
    source = candidate.get("source") or {}
    source_kind = source.get("kind", "collection")
    kind = candidate.get("kind", "photo")
    flags: list[str] = []

    def reject(code: str, message: str) -> dict[str, Any]:
        return {"viable": False, "code": code, "message": message, "flags": []}

    if source_kind in ("external", "host") and not policy["external_search"]:
        return reject("external_disabled", "External search is disabled for this project (offline default).")
    if (source_kind == "generated" or candidate.get("synthetic")) and not policy["generation"]:
        return reject("generation_disabled", "Illustration generation is disabled for this project (offline default).")
    rights = norm(source.get("rights"))
    if source_kind in WRITING_RIGHTS_KINDS or source_kind in ("external", "host"):
        if rights in UNKNOWN_RIGHTS or rights not in APPROVED_RIGHTS:
            return reject("unknown_rights",
                          f"Usage rights for the external asset are '{source.get('rights') or 'unknown'}', not approved.")

    synthetic = source_kind == "generated" or bool(candidate.get("synthetic")) or kind in ("illustration", "render")
    if intent in ("factual", "procedure"):
        if synthetic:
            return reject("synthetic_not_documentation",
                          "Generated or synthetic imagery cannot stand as documentation for this claim.")
        allowed = ("photo", "image", "screenshot") if intent == "factual" else ("screenshot", "vector_diagram",
                                                                                "diagram", "photo", "image")
        if kind not in allowed:
            return reject("wrong_media_type", f"A '{kind}' asset does not fit the {intent} rule.")
    if intent == "procedure":
        if candidate.get("invented_controls"):
            return reject("invented_controls", "Candidate invents interface controls that are not in the source.")
        required_steps = [norm(item).split(":", 1)[1] for item in plan.get("required_details") or []
                          if norm(item).startswith("step:")]
        steps = {norm(item) for item in candidate.get("steps") or []}
        evidence = _evidence_set(candidate)
        missing_steps = [step for step in required_steps
                         if step not in steps and f"step:{step}" not in evidence and step not in evidence]
        missing_steps.extend(str(item) for item in candidate.get("missing_steps") or [])
        if missing_steps:
            flags.append("missing_steps")
            candidate["_missing_steps"] = missing_steps
    if intent == "data":
        if kind not in ("chart", "table"):
            return reject("wrong_media_type", f"A '{kind}' asset is not a chart or verified table.")
        if kind == "table":
            flags.append("fallback_only")
        else:
            generator = str(candidate.get("generator") or source_kind)
            if generator != "chart_svg" and source_kind != "chart_svg":
                return reject("chart_unverified", "Chart was not generated through chart_svg.py.")
            if candidate.get("geometry_ok") is False:
                return reject("chart_geometry_mismatch", "Chart geometry does not match the input values.")
            if candidate.get("geometry_ok") is not True:
                flags.append("geometry_unverified")
    if intent == "concept":
        if synthetic and source_kind == "generated":
            if not source.get("license") or not source.get("attribution"):
                flags.append("missing_provenance")
    contradiction = _contradiction(candidate, plan)
    if contradiction:
        return reject(contradiction[0], contradiction[1])
    if not _is_vector(candidate):
        width, height = candidate_dimensions(candidate)
        if width and height:
            target_mm = float(plan.get("target_width_mm") or policy.get("target_width_mm") or 120.0)
            min_dpi = float(plan.get("min_effective_dpi") or policy.get("min_effective_dpi") or 150.0)
            dpi = width / (target_mm / 25.4)
            if dpi + 1e-6 < min_dpi:
                return reject("insufficient_resolution",
                              f"{width}x{height}px gives {dpi:.0f} dpi at {target_mm:g}mm wide; "
                              f"at least {min_dpi:.0f} dpi is required.")
    required = plan.get("required_details") or []
    missing = [req for req in required if not requirement_matched(req, candidate)]
    if missing:
        flags.append("missing_evidence")
        candidate["_missing_details"] = missing
    if plan.get("subject") and not (candidate.get("model") or candidate.get("subject")):
        flags.append("missing_identity")
    if source_kind == "external" and not (source.get("license") or source.get("attribution")):
        flags.append("missing_provenance")
    return {"viable": True, "code": None, "message": None, "flags": flags}


def score_candidate(candidate: dict[str, Any], plan: dict[str, Any],
                    policy: dict[str, Any]) -> dict[str, Any]:
    """Return the four ranking components and a readable reason."""
    plan_subject = norm(plan.get("subject") or "")
    cand_identity = norm(candidate.get("subject") or candidate.get("model") or "")
    if plan_subject:
        identity = 1.0 if cand_identity and (plan_subject in cand_identity or cand_identity in plan_subject) else 0.0
    else:
        identity = 0.5
    required = plan.get("required_details") or []
    if required:
        matched = [req for req in required if requirement_matched(req, candidate)]
        coverage = len(matched) / len(required)
        detail_phrase = f"{len(matched)}/{len(required)} required details"
    else:
        coverage = 1.0
        detail_phrase = "no required details"
    subject_score = round(0.5 * identity + 0.5 * coverage, 4)
    plan_tokens = set(tokens(" ".join([str(plan.get("purpose") or ""), str(plan.get("claim") or ""),
                                       str(plan.get("subject") or ""), " ".join(required)])))
    cand_tokens = set(tokens(_candidate_text(candidate)))
    if plan_tokens:
        overlap = len(plan_tokens & cand_tokens)
        context_score = round(min(1.0, overlap / max(1, len(plan_tokens))), 4)
    else:
        context_score = 0.0
    source_kind = (candidate.get("source") or {}).get("kind", "collection")
    override = candidate.get("reliability")
    if _is_number(override):
        reliability = float(override)
    else:
        reliability = float(SOURCE_RELIABILITY.get(source_kind, 20.0))
    comp_override = candidate.get("composition_score")
    target_aspect = figures_module.aspect_ratio_value(plan.get("aspect_ratio"))
    cand_aspect = candidate.get("aspect")
    if not cand_aspect:
        width, height = candidate_dimensions(candidate)
        cand_aspect = round(width / height, 6) if width and height else None
    if _is_number(comp_override):
        composition = float(comp_override)
        comp_phrase = f"composition {composition:.2f}"
    elif target_aspect and cand_aspect:
        composition = round(max(0.0, 1.0 - abs(float(cand_aspect) - target_aspect) /
                                max(float(cand_aspect), target_aspect)), 4)
        comp_phrase = f"aspect {float(cand_aspect):.2f} vs {target_aspect:.2f}"
    else:
        composition = 0.5
        comp_phrase = "aspect unspecified"
    reasons = [
        f"subject {subject_score:.2f} (identity {identity:.2f}, {detail_phrase})",
        f"context {context_score:.2f}",
        f"source {source_kind} reliability {reliability:.0f}",
        f"composition {composition:.2f} ({comp_phrase})",
    ]
    return {
        "subject": subject_score,
        "context": context_score,
        "reliability": reliability,
        "composition": composition,
        "identity": identity,
        "coverage": coverage,
        "reason": "; ".join(reasons),
    }


def candidate_summary(candidate: dict[str, Any], scores: dict[str, Any], flags: list[str]) -> dict[str, Any]:
    source = candidate.get("source") or {}
    path = candidate.get("path")
    if not path and candidate.get("_file"):
        path = candidate["_file"]
    return {
        "id": candidate["id"],
        "path": path,
        "file": candidate.get("_file"),
        "kind": candidate.get("kind"),
        "model": candidate.get("model"),
        "subject": candidate.get("subject"),
        "view": candidate.get("view"),
        "source": dict(source),
        "license": source.get("license", ""),
        "attribution": source.get("attribution", ""),
        "rights": source.get("rights", ""),
        "alt": candidate.get("alt"),
        "caption": candidate.get("caption"),
        "page": candidate.get("page"),
        "width": candidate.get("width"),
        "height": candidate.get("height"),
        "aspect": candidate.get("aspect"),
        "sha256": candidate.get("sha256"),
        "scores": {key: scores[key] for key in ("subject", "context", "reliability", "composition")
                   if key in scores},
        "reason": scores.get("reason", ""),
        "flags": list(flags),
        "missing": list(candidate.get("_missing_details") or []),
        "missing_steps": list(candidate.get("_missing_steps") or []),
    }


def _score_key(candidate: dict[str, Any], scores: dict[str, Any], flags: list[str]) -> tuple:
    fallback_rank = 1 if "fallback_only" in flags else 0
    return (
        fallback_rank,
        -scores["subject"],
        -scores["context"],
        -scores["reliability"],
        -scores["composition"],
        candidate["id"],
    )


def _dedupe_key(candidate: dict[str, Any]) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    if candidate.get("sha256"):
        keys.add(("sha", str(candidate["sha256"])))
    if candidate.get("visual_hash"):
        keys.add(("visual", str(candidate["visual_hash"])))
    if candidate.get("duplicate_of"):
        keys.add(("id", str(candidate["duplicate_of"])))
    if candidate.get("path"):
        keys.add(("path", str(candidate["path"]).replace("\\", "/")))
    return keys


# -- vision request/response contract ------------------------------------------

def vision_request(plan: dict[str, Any], candidate: dict[str, Any],
                   figure_id: str | None = None) -> dict[str, Any]:
    """Build the crop-inspection request a vision-capable host answers."""
    fid = str(figure_id or plan.get("figure_id") or "figure")
    digest = candidate.get("sha256") or hashlib.sha256(
        f"{candidate.get('id')}:{candidate.get('path') or candidate.get('_file') or ''}".encode("utf-8")
    ).hexdigest()
    request_id = f"{fid}:{candidate.get('id')}:{str(digest)[:12]}"
    crop = plan.get("crop")
    if isinstance(crop, dict):
        clean_crop = dict(crop)
    else:
        clean_crop = {"fit": "contain", "focus": [0.5, 0.5]}
    return {
        "request_id": request_id,
        "figure_id": fid,
        "intent": plan.get("intent", "factual"),
        "question": plan.get("question") or plan.get("purpose") or "",
        "purpose": plan.get("purpose") or "",
        "claim": plan.get("claim") or "",
        "required_details": list(plan.get("required_details") or []),
        "exclusions": list(plan.get("exclusions") or []),
        "aspect_ratio": plan.get("aspect_ratio"),
        "candidate": {
            "id": candidate.get("id"),
            "path": candidate.get("path") or candidate.get("_file"),
            "sha256": candidate.get("sha256"),
            "width": candidate.get("width"),
            "height": candidate.get("height"),
            "kind": candidate.get("kind"),
        },
        "crop": clean_crop,
        "prompt": ("Inspect the actual cropped image and answer whether it satisfies the purpose, claim, "
                   "required details and exclusions. Reply with verdict 'match', 'mismatch' or 'uncertain', "
                   "and list visible and missing details."),
    }


def make_vision_response(request: dict[str, Any], verdict: str, *, visible: list[str] | None = None,
                         missing: list[str] | None = None, notes: str = "",
                         confidence: float | None = None) -> dict[str, Any]:
    """Stub helper producing a response in the documented shape (used by tests and hosts)."""
    clean = norm(verdict)
    if clean not in ("match", "mismatch", "uncertain"):
        clean = "uncertain"
    response: dict[str, Any] = {
        "request_id": request.get("request_id"),
        "figure_id": request.get("figure_id"),
        "verdict": clean,
        "visible": list(visible or []),
        "missing": list(missing or []),
        "notes": notes,
    }
    if confidence is not None:
        response["confidence"] = float(confidence)
    return response


def _lookup_vision(vision: Any, request: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """Return (response, provider_errored)."""
    if callable(vision):
        try:
            return vision(request), False
        except Exception:  # noqa: BLE001 - a failing host capability must not approve anything
            return None, True
    if isinstance(vision, dict):
        response = vision.get(request["request_id"])
        if response is None:
            candidate = vision.get(request["figure_id"])
            if isinstance(candidate, dict) and candidate.get("verdict"):
                response = candidate
        return response if isinstance(response, dict) else None, False
    if isinstance(vision, list):
        for item in vision:
            if isinstance(item, dict) and item.get("request_id") == request["request_id"]:
                return item, False
        return None, False
    return None, False


def _verdict(response: dict[str, Any] | None) -> str:
    if not isinstance(response, dict):
        return "uncertain"
    value = norm(response.get("verdict"))
    return value if value in ("match", "mismatch", "uncertain") else "uncertain"


def _blockers(flags: list[str], plan: dict[str, Any]) -> list[str]:
    allowed = {"missing_evidence", "missing_identity", "missing_steps", "geometry_unverified",
               "missing_provenance", "ambiguous_claim", "ambiguous_tie"}
    blockers = [flag for flag in flags if flag in allowed]
    if plan.get("ambiguous"):
        blockers.append("ambiguous_claim")
    return sorted(set(blockers))


# -- selection -----------------------------------------------------------------

def locked_result(plan: dict[str, Any], binding: dict[str, Any], figure_id: str | None = None) -> dict[str, Any]:
    """Return the selection result of an existing human lock (highest preference)."""
    fid = str(figure_id or binding.get("id") or plan.get("figure_id") or "figure")
    source = binding.get("source") if isinstance(binding.get("source"), dict) else {
        "kind": "user", "ref": binding.get("asset") or "", "rights": "approved", "license": "", "attribution": ""}
    summary = {
        "id": fid,
        "path": binding.get("asset"),
        "file": None,
        "kind": "locked",
        "model": None,
        "subject": None,
        "view": None,
        "source": dict(source),
        "license": source.get("license", ""),
        "attribution": source.get("attribution", ""),
        "rights": source.get("rights", ""),
        "alt": binding.get("alt"),
        "caption": binding.get("caption"),
        "page": None,
        "width": None,
        "height": None,
        "aspect": None,
        "sha256": None,
        "scores": {},
        "reason": f"Human lock, revision {binding.get('revision')}.",
        "flags": ["locked"],
        "missing": [],
        "missing_steps": [],
    }
    return {
        "figure_id": fid,
        "status": "locked",
        "locked": True,
        "recommended": summary,
        "selection": summary,
        "alternatives": [],
        "rejected": [],
        "vision": {"available": False, "status": "not_required", "request": None},
        "fallback": FALLBACKS.get(plan.get("intent", "factual")),
        "omission": None,
        "reason": summary["reason"],
        "rule": {"intent": plan.get("intent", "factual"), "fallback": FALLBACKS.get(plan.get("intent", "factual"))},
    }


def select_figure(plan: dict[str, Any], candidates: list[dict[str, Any]], *,
                  policy: dict[str, Any] | None = None, vision: Any = None,
                  figure_id: str | None = None, locked: dict[str, Any] | None = None) -> dict[str, Any]:
    """Rank candidates for one figure and decide whether it may be auto-approved."""
    policy = normalize_policy(policy)
    plan = figures_module.normalize_plan(plan)
    fid = str(figure_id or plan.get("figure_id") or "figure")
    if locked:
        return locked_result(plan, locked, figure_id=fid)
    intent = plan.get("intent", "factual")
    fallback = FALLBACKS.get(intent, "request_evidence")
    rejected: list[dict[str, Any]] = []
    viable_scored: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []

    normalized = [normalize_candidate(raw, index) for index, raw in enumerate(candidates or [])]
    for candidate in normalized:
        verdict = evaluate_candidate(candidate, plan, policy)
        if not verdict["viable"]:
            rejected.append({"id": candidate["id"], "code": verdict["code"], "reason": verdict["message"]})
            continue
        scores = score_candidate(candidate, plan, policy)
        viable_scored.append((candidate, scores, verdict["flags"]))

    viable_scored.sort(key=lambda item: _score_key(item[0], item[1], item[2]))
    all_viable_ids = {item[0]["id"] for item in viable_scored}
    seen: dict[tuple[str, str], str] = {}
    ranked: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []
    for candidate, scores, flags in viable_scored:
        target = candidate.get("duplicate_of")
        if target and target in all_viable_ids and target != candidate["id"]:
            rejected.append({"id": candidate["id"], "code": "duplicate",
                             "reason": f"Duplicate of '{target}'."})
            continue
        keys = _dedupe_key(candidate)
        duplicate_of = next((seen[key] for key in keys if key in seen), None)
        if duplicate_of:
            rejected.append({"id": candidate["id"], "code": "duplicate",
                             "reason": f"Duplicate of '{duplicate_of}'."})
            continue
        for key in keys:
            seen[key] = candidate["id"]
        ranked.append((candidate, scores, flags))

    def summary(item: tuple[dict[str, Any], dict[str, Any], list[str]]) -> dict[str, Any]:
        return candidate_summary(item[0], item[1], item[2])

    top = ranked[0] if ranked else None
    blockers: list[str] = []
    if top is not None:
        blockers = _blockers(top[2], plan)
        if len(ranked) > 1:
            first_key = _score_key(*ranked[0])[:-1]
            second_key = _score_key(*ranked[1])[:-1]
            if first_key == second_key:
                blockers.append("ambiguous_tie")
                blockers = sorted(set(blockers))
    selected: dict[str, Any] | None = None
    vision_info: dict[str, Any] = {"available": vision is not None, "status": "not_run", "request": None}
    reason = ""
    omission: dict[str, Any] | None = None
    status = ""

    if top is None:
        if plan.get("essential", True):
            status = "needs_review"
            reason = "no_viable_candidate"
        else:
            status = "omitted"
            reason = "no_viable_candidate"
            omission = {"figure_id": fid, "optional": True, "reason": reason, "fallback": fallback}
        return _result(fid, status, None, None, [], rejected, vision_info, fallback, omission, reason, locked=False)

    if not plan.get("essential", True) and blockers:
        status = "omitted"
        reason = ",".join(blockers)
        omission = {"figure_id": fid, "optional": True, "reason": reason, "fallback": fallback}
        return _result(fid, status, None, None, [], rejected, vision_info, fallback, omission, reason, locked=False)

    if blockers:
        status = "needs_review"
        reason = ",".join(blockers)
        vision_info["request"] = vision_request(plan, top[0], fid)
        alternatives = [summary(item) for item in ranked[1:4]]
        return _result(fid, status, summary(top), None, alternatives, rejected, vision_info, fallback,
                       None, reason, locked=False)

    request = vision_request(plan, top[0], fid)
    if vision is None:
        status = "deferred"
        reason = "vision_unavailable"
        vision_info = {
            "available": False,
            "status": "unavailable",
            "request": request,
            "note": "Vision is unavailable in this host; the selection is deferred for human review rather than approved.",
        }
        alternatives = [summary(item) for item in ranked[1:4]]
        return _result(fid, status, summary(top), None, alternatives, rejected, vision_info, fallback,
                       None, reason, locked=False)

    chosen = None
    for index, item in enumerate(ranked):
        candidate = item[0]
        candidate_flags = item[2]
        top_candidate = index == 0
        if _blockers(candidate_flags, plan):
            continue
        candidate_request = vision_request(plan, candidate, fid)
        response, errored = _lookup_vision(vision, candidate_request)
        if errored:
            status = "needs_review"
            reason = "vision_provider_error"
            vision_info = {"available": True, "status": "error", "request": candidate_request}
            approved = None
            break
        if response is None:
            status = "needs_review"
            reason = "vision_response_missing"
            vision_info = {"available": True, "status": "response_missing", "request": candidate_request}
            approved = None
            break
        verdict = _verdict(response)
        if verdict == "match":
            chosen = item
            status = "approved"
            reason = "vision match"
            vision_info = {"available": True, "status": "matched", "request": candidate_request,
                           "verdict": "match"}
            break
        if verdict == "mismatch":
            rejected.append({"id": candidate["id"], "code": "vision_mismatch",
                             "reason": "Vision inspection reported a mismatch with the brief."})
            if top_candidate:
                vision_info = {"available": True, "status": "mismatch", "request": candidate_request,
                               "verdict": "mismatch"}
            continue
        status = "needs_review"
        reason = "vision_uncertain"
        vision_info = {"available": True, "status": "uncertain", "request": candidate_request,
                       "verdict": verdict}
        approved = None
        break
    else:
        status = "needs_review"
        reason = "vision_mismatch"
        approved = None

    if status == "approved" and chosen is not None:
        selected = summary(chosen)
        recommended = selected
        alternatives = [summary(item) for item in ranked if item[0]["id"] != chosen[0]["id"]][:3]
        return _result(fid, status, recommended, selected, alternatives, rejected, vision_info, fallback,
                       None, reason, locked=False)

    recommended_summary = summary(top) if status != "needs_review" or top is not None else None
    alternatives = [summary(item) for item in ranked[1:4]]
    return _result(fid, status or "needs_review", recommended_summary, None, alternatives, rejected,
                   vision_info, fallback, None, reason or "needs_review", locked=False)


def _result(fid: str, status: str, recommended: dict[str, Any] | None, selected: dict[str, Any] | None,
            alternatives: list[dict[str, Any]], rejected: list[dict[str, Any]], vision_info: dict[str, Any],
            fallback: str | None, omission: dict[str, Any] | None, reason: str, *, locked: bool) -> dict[str, Any]:
    return {
        "figure_id": fid,
        "status": status,
        "locked": locked,
        "recommended": recommended,
        "selection": selected,
        "alternatives": alternatives[:3],
        "rejected": rejected,
        "vision": vision_info,
        "fallback": fallback,
        "omission": omission,
        "reason": reason,
        "rule": {"intent": "locked" if locked else None, "fallback": fallback},
    }


# -- local candidate collection ------------------------------------------------

def _infer_kind(name: str) -> str:
    low = name.lower()
    if "screenshot" in low or "screen" in low:
        return "screenshot"
    if "diagram" in low or "chart" in low:
        return "diagram"
    if "illus" in low:
        return "illustration"
    return "photo"


def _candidate_from_file(project: Any, path: Path, *, candidate_id: str, source_kind: str,
                         source_ref: str, metadata: dict[str, Any] | None = None,
                         rights: str = "approved", license_text: str = "", attribution: str = "") -> dict[str, Any] | None:
    try:
        path.resolve().relative_to(project.root.resolve())
    except ValueError:
        return None
    if not path.is_file():
        return None
    meta = dict(metadata or {})
    width, height = figures_module.image_dimensions(path)
    sha = _sha256_file(path)
    rel = project.rel(path)
    source = meta.get("source") if isinstance(meta.get("source"), dict) else {}
    source = dict(source)
    source.setdefault("kind", source_kind)
    source.setdefault("ref", source_ref or rel)
    source.setdefault("rights", rights)
    source.setdefault("license", license_text)
    source.setdefault("attribution", attribution)
    candidate: dict[str, Any] = {
        "id": candidate_id,
        "path": rel,
        "_file": str(path.resolve()),
        "kind": meta.get("kind") or _infer_kind(path.name),
        "source": source,
        "width": meta.get("width") or width,
        "height": meta.get("height") or height,
        "sha256": meta.get("sha256") or sha,
        "caption": meta.get("caption") or "",
        "context": meta.get("context") or "",
        "alt": meta.get("alt") or "",
        "page": meta.get("page"),
    }
    for key in ("subject", "model", "version", "view", "title", "description", "tags", "evidence", "details",
                "steps", "invented_controls", "generator", "geometry_ok", "visual_hash", "duplicate_of",
                "composition_score", "reliability", "synthetic", "vector", "conflicts", "missing_steps"):
        if key in meta:
            candidate[key] = meta[key]
    return candidate


def _slug_id(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "candidate"


def _read_manifest_entries(project: Any, base_dir: Path, default_source_kind: str,
                           default_rights: str, index_name: str = "collection.json") -> list[dict[str, Any]]:
    index_path = base_dir / index_name
    if not index_path.is_file():
        return []
    try:
        payload = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = payload.get("candidates", []) if isinstance(payload, dict) else payload
    return [item for item in entries if isinstance(item, dict)] if isinstance(entries, list) else []


def _load_collection(project: Any, rel_dir: str) -> list[dict[str, Any]]:
    base = figures_module.safe_project_path(project, rel_dir)
    if base is None or not base.is_dir():
        return []
    candidates: list[dict[str, Any]] = []
    entries = _read_manifest_entries(project, base, "collection", "approved")
    used_ids: set[str] = set()
    if entries:
        for index, entry in enumerate(entries):
            filename = entry.get("file") or entry.get("path")
            if not isinstance(filename, str):
                continue
            target = figures_module.safe_project_path(project, f"{rel_dir.rstrip('/')}/{filename.lstrip('/')}")
            if target is None:
                continue
            candidate_id = str(entry.get("id") or _slug_id(target.stem))
            counter = 2
            base_id = candidate_id
            while candidate_id in used_ids:
                candidate_id = f"{base_id}-{counter}"
                counter += 1
            used_ids.add(candidate_id)
            candidate = _candidate_from_file(
                project, target, candidate_id=candidate_id, source_kind="collection",
                source_ref=f"{rel_dir.rstrip('/')}/{filename.lstrip('/')}", metadata=entry,
                rights=str(entry.get("rights") or "approved"),
                license_text=str(entry.get("license") or ""), attribution=str(entry.get("attribution") or ""),
            )
            if candidate is not None:
                candidates.append(candidate)
        return candidates
    for path in sorted(base.iterdir()):
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
            candidate = _candidate_from_file(
                project, path, candidate_id=_slug_id(path.stem), source_kind="collection",
                source_ref=project.rel(path), rights="approved",
            )
            if candidate is not None and candidate["id"] not in used_ids:
                used_ids.add(candidate["id"])
                candidates.append(candidate)
    return candidates


def _source_extract_candidates(project: Any) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    if not project.sources.is_dir():
        return candidates
    for manifest_path in sorted(project.sources.glob("*.manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict):
            continue
        stem = manifest_path.name[: -len(".manifest.json")]
        assets_dir = project.sources / f"{stem}_files"
        for entry in manifest.get("assets", []) or []:
            if not isinstance(entry, dict):
                continue
            filename = entry.get("file")
            if not isinstance(filename, str):
                continue
            target = assets_dir / filename
            if not target.is_file():
                continue
            page = entry.get("source_page") or entry.get("page")
            metadata = {
                "kind": "photo",
                "caption": entry.get("caption") or "",
                "context": entry.get("context") or entry.get("caption") or "",
                "page": page,
                "width": entry.get("width"),
                "height": entry.get("height"),
            }
            candidate = _candidate_from_file(
                project, target, candidate_id=f"source-{_slug_id(stem)}-{_slug_id(target.stem)}",
                source_kind="source_extract", source_ref=f"sources/{stem} p.{page}" if page else f"sources/{stem}",
                metadata=metadata, rights="approved", license_text="", attribution="",
            )
            if candidate is not None:
                candidates.append(candidate)
    return candidates


def _user_original_candidates(project: Any, existing_paths: set[str]) -> list[dict[str, Any]]:
    originals = project.assets / "originals"
    if not originals.is_dir():
        return []
    entries = _read_manifest_entries(project, originals, "user", "approved", index_name="manifest.json")
    candidates: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    if entries:
        for entry in entries:
            filename = entry.get("file") or entry.get("path")
            if not isinstance(filename, str):
                continue
            target = figures_module.safe_project_path(project, f"assets/originals/{filename.lstrip('/')}")
            if target is None:
                continue
            candidate_id = str(entry.get("id") or _slug_id(target.stem))
            base_id = candidate_id
            counter = 2
            while candidate_id in used_ids:
                candidate_id = f"{base_id}-{counter}"
                counter += 1
            used_ids.add(candidate_id)
            candidate = _candidate_from_file(
                project, target, candidate_id=candidate_id, source_kind="user",
                source_ref=str(entry.get("ref") or project.rel(target)), metadata=entry,
                rights=str(entry.get("rights") or "approved"),
                license_text=str(entry.get("license") or ""), attribution=str(entry.get("attribution") or ""),
            )
            if candidate is not None and candidate["path"] not in existing_paths:
                existing_paths.add(candidate["path"])
                candidates.append(candidate)
        return candidates
    for path in sorted(originals.iterdir()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        rel = project.rel(path)
        if rel in existing_paths:
            continue
        candidate = _candidate_from_file(
            project, path, candidate_id=_slug_id(path.stem), source_kind="user",
            source_ref=rel, rights="approved", license_text="user-supplied", attribution="",
        )
        if candidate is not None and candidate["id"] not in used_ids:
            used_ids.add(candidate["id"])
            existing_paths.add(rel)
            candidates.append(candidate)
    return candidates


def _generate_chart_candidate(project: Any, figure_id: str, chart: dict[str, Any]) -> dict[str, Any] | None:
    """Generate a chart through chart_svg.py when the plan carries a data specification."""
    kind = str(chart.get("type") or "bar")
    data = chart.get("data")
    if not isinstance(data, dict):
        return None
    try:
        import importlib

        chart_svg = importlib.import_module("chart_svg")
    except ImportError:
        return None
    out = chart.get("out") or f"assets/charts/{_slug_id(figure_id)}.svg"
    try:
        receipt = chart_svg.generate(
            project, kind, data,
            title=str(chart.get("title") or ""),
            out=out,
            width=float(chart.get("width", 360.0)),
            height=float(chart.get("height", 220.0)),
            value_labels=bool(chart.get("value_labels", False)),
            show_legend=bool(chart.get("show_legend", True)),
        )
    except Exception:  # noqa: BLE001 - invalid data leaves the figure without a chart candidate
        return None
    path = project.root / receipt["path"]
    if not path.is_file():
        return None
    geometry = receipt.get("geometry") or {}
    return {
        "id": f"chart-{_slug_id(figure_id)}",
        "path": receipt["path"],
        "_file": str(path.resolve()),
        "kind": "chart",
        "generator": "chart_svg",
        "geometry_ok": bool(geometry.get("ok")),
        "source": {
            "kind": "chart_svg",
            "ref": receipt["path"],
            "rights": "project-data",
            "license": "project-owned",
            "attribution": "",
        },
        "width": int(round(float(chart.get("width", 360.0)))),
        "height": int(round(float(chart.get("height", 220.0)))),
        "vector": True,
        "caption": str(chart.get("caption") or chart.get("title") or ""),
        "context": str(chart.get("context") or chart.get("title") or ""),
        "evidence": ["labels", "units", "scale", "geometry"],
        "sha256": _sha256_file(path),
        "aspect": round(float(chart.get("width", 360.0)) / max(1.0, float(chart.get("height", 220.0))), 6),
    }


def collect_local_candidates(project: Any, figure: dict[str, Any], plan: dict[str, Any],
                             policy: dict[str, Any], *, read_only: bool = False) -> list[dict[str, Any]]:
    """Gather local, offline candidates in preference order of their source."""
    existing_paths: set[str] = set()
    candidates: list[dict[str, Any]] = []
    binding = figure.get("binding") if isinstance(figure.get("binding"), dict) else None
    if binding and binding.get("asset"):
        asset_rel = str(binding["asset"])
        target = figures_module.safe_project_path(project, asset_rel)
        if target is not None and target.is_file():
            source_kind = ((binding.get("source") or {}).get("kind") if isinstance(binding.get("source"), dict) else None) \
                or "user"
            metadata = {"kind": "photo", "caption": binding.get("caption") or "",
                        "context": "", "alt": binding.get("alt") or ""}
            candidate = _candidate_from_file(
                project, target, candidate_id=_slug_id(f"binding-{figure['id']}"),
                source_kind=str(source_kind), source_ref=asset_rel, metadata=metadata, rights="approved",
                license_text=str(((binding.get("source") or {}).get("license") or "") if isinstance(binding.get("source"), dict) else ""),
                attribution=str(((binding.get("source") or {}).get("attribution") or "") if isinstance(binding.get("source"), dict) else ""),
            )
            if candidate is not None:
                existing_paths.add(candidate["path"])
                candidates.append(candidate)
    for candidate in _user_original_candidates(project, existing_paths):
        candidates.append(candidate)
    for candidate in _source_extract_candidates(project):
        if candidate["path"] in existing_paths:
            continue
        existing_paths.add(candidate["path"])
        candidates.append(candidate)
    for rel_dir in policy.get("collections", []):
        for candidate in _load_collection(project, rel_dir):
            if candidate["path"] in existing_paths:
                continue
            existing_paths.add(candidate["path"])
            candidates.append(candidate)
    chart_spec = plan.get("chart")
    if isinstance(chart_spec, dict) and not read_only:
        chart_candidate = _generate_chart_candidate(project, figure["id"], chart_spec)
        if chart_candidate is not None:
            candidates.append(chart_candidate)
    for index, candidate in enumerate(candidates):
        if not candidate.get("id"):
            candidate["id"] = f"{figure['id']}-candidate-{index + 1}"
    return candidates


def local_alternatives(project: Any, figure: dict[str, Any], plan: dict[str, Any],
                       policy: dict[str, Any], *, limit: int = 5) -> list[dict[str, Any]]:
    """Return viable local candidates ranked for display, without writing any project file."""
    policy = normalize_policy(policy)
    plan = figures_module.normalize_plan(plan)
    ranked: list[tuple[tuple, dict[str, Any]]] = []
    for index, raw in enumerate(collect_local_candidates(project, figure, plan, policy, read_only=True)):
        candidate = normalize_candidate(raw, index)
        verdict = evaluate_candidate(candidate, plan, policy)
        if not verdict.get("viable"):
            continue
        scores = score_candidate(candidate, plan, policy)
        flags = list(verdict.get("flags") or [])
        summary = candidate_summary(candidate, scores, flags)
        ranked.append((_score_key(candidate, scores, flags), summary))
    ranked.sort(key=lambda item: item[0])
    return [summary for _key, summary in ranked[:max(0, int(limit))]]


def external_requests_for(plan: dict[str, Any], policy: dict[str, Any], figure_id: str) -> list[dict[str, Any]]:
    """Return host-executable requests; never file contents, URLs from sources or automatic uploads."""
    requests: list[dict[str, Any]] = []
    words = []
    for item in [plan.get("purpose"), plan.get("claim"), *list(plan.get("required_details") or [])]:
        for token in tokens(item):
            if token not in words:
                words.append(token)
    query = " ".join(words[:16])
    if policy.get("external_search") and query:
        requests.append({"kind": "search", "figure_id": figure_id, "query": query,
                         "upload_files": False, "note": "Approved search terms only; the host performs the request."})
    if policy.get("generation") and plan.get("intent") == "concept":
        requests.append({
            "kind": "illustration",
            "figure_id": figure_id,
            "brief": {
                "purpose": plan.get("purpose") or "",
                "claim": plan.get("claim") or "",
                "aspect_ratio": plan.get("aspect_ratio"),
                "palette": "document theme tokens",
                "viewpoint": "consistent with the document",
                "reserve_live_text": True,
                "illustration": True,
            },
            "upload_files": False,
            "note": "Illustration brief only; generated material is recorded as illustration.",
        })
    return requests


def _store_selected(project: Any, figure_id: str, selection: dict[str, Any]) -> str:
    """Copy an approved candidate into assets/originals so rebuilds need no retrieval."""
    path_value = selection.get("path") or selection.get("file")
    if not path_value:
        return ""
    source = Path(path_value)
    if not source.is_absolute():
        source = project.root / str(path_value)
    if not source.is_file():
        return str(path_value)
    if selection.get("kind") == "chart" or (selection.get("source") or {}).get("kind") == "chart_svg":
        return project.rel(source)
    digest = selection.get("sha256") or _sha256_file(source) or ""
    suffix = source.suffix.lower() or ".png"
    target_dir = project.assets / "originals"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{figure_id}-{digest[:12]}{suffix}"
    counter = 2
    while target.is_file() and _sha256_file(target) != (digest or _sha256_file(source)):
        target = target_dir / f"{figure_id}-{digest[:12]}-{counter}{suffix}"
        counter += 1
    if not target.is_file():
        shutil.copyfile(source, target)
    return project.rel(target)


def _proposed_binding(plan: dict[str, Any], selection: dict[str, Any], figure_id: str,
                      existing: dict[str, Any] | None, stored: str) -> dict[str, Any]:
    entry = existing or {}
    previous_revision = entry.get("revision") if isinstance(entry.get("revision"), int) else 0
    revision = previous_revision + 1
    source = selection.get("source") if isinstance(selection.get("source"), dict) else {
        "kind": "user", "ref": stored, "rights": "approved", "license": "", "attribution": ""}
    history = [item for item in entry.get("history", []) if isinstance(item, dict)] if isinstance(
        entry.get("history"), list) else []
    history.append({
        "revision": revision,
        "action": "auto_select",
        "asset": stored,
        "reason": selection.get("reason") or "",
        "source": dict(source),
    })
    originals = [item for item in entry.get("originals", [])] if isinstance(entry.get("originals"), list) else []
    if stored and stored not in originals:
        originals.append(stored)
    return {
        "id": figure_id,
        "revision": revision,
        "purpose": plan.get("purpose") or "",
        "intent": plan.get("intent") or "factual",
        "required": bool(plan.get("essential", True)),
        "asset": stored,
        "source": dict(source),
        "fit": "cover" if plan.get("intent") == "concept" else "contain",
        "focus": [0.5, 0.5],
        "alt": selection.get("alt") or plan.get("purpose") or "",
        "caption": selection.get("caption") or plan.get("claim") or plan.get("purpose") or "",
        "status": "approved",
        "locked": False,
        "reason": selection.get("reason") or "",
        "plan": plan,
        "history": history,
        "originals": originals,
    }


def match_project(project: Any, section: str | None = None,
                  vision_responses: Any = None) -> dict[str, Any]:
    """Plan, match and store local selections for every figure; never writes the binding record."""
    from . import builder

    policy = figures_module.read_policy(project)
    built = builder.build(project, write=False)
    figure_records = built.get("figures", [])
    if section:
        figure_records = [item for item in figure_records
                          if item.get("section") == section or item.get("id") == section]
    record = figures_module.read_record(project, strict=False)
    entries = {entry.get("id"): entry for entry in record.get("figures", []) if isinstance(entry, dict)}
    vision: Any = None
    if vision_responses is not None:
        if isinstance(vision_responses, list):
            vision = {item.get("request_id"): item for item in vision_responses if isinstance(item, dict)}
        elif isinstance(vision_responses, dict):
            vision = vision_responses
        else:
            fail("vision_response_invalid", "Vision responses must be a list or an object keyed by request_id.")
    results: list[dict[str, Any]] = []
    omissions: list[dict[str, Any]] = []
    external_requests: list[dict[str, Any]] = []
    for figure in figure_records:
        figure_id = figure["id"]
        plan = figures_module.normalize_plan(figure.get("plan") or {"intent": figure.get("intent"),
                                                                   "essential": figure.get("required", True),
                                                                   "purpose": figure.get("purpose")})
        binding = figure.get("binding") if isinstance(figure.get("binding"), dict) else None
        existing_entry = entries.get(figure_id)
        if binding and binding.get("locked"):
            result = locked_result(plan, binding, figure_id=figure_id)
        else:
            candidates = collect_local_candidates(project, figure, plan, policy)
            result = select_figure(plan, candidates, policy=policy, vision=vision, figure_id=figure_id)
            if result["status"] == "approved" and result.get("selection"):
                selection = result["selection"]
                stored = _store_selected(project, figure_id, selection)
                if stored:
                    selection["path"] = stored
                    selection["stored"] = stored
                    result["stored"] = stored
                    result["proposed_binding"] = _proposed_binding(plan, selection, figure_id,
                                                                   existing_entry, stored)
            if result["status"] not in ("approved", "locked"):
                external_requests.extend(external_requests_for(plan, policy, figure_id))
        result["plan"] = plan
        result["rule"] = {"intent": plan.get("intent", "factual"),
                          "fallback": result.get("fallback") or FALLBACKS.get(plan.get("intent", "factual"))}
        if result.get("omission"):
            omissions.append(result["omission"])
        results.append(result)
    counts: dict[str, int] = {"total": len(results), "approved": 0, "deferred": 0, "needs_review": 0,
                              "omitted": 0, "locked": 0}
    for result in results:
        status = result["status"]
        if status in counts:
            counts[status] += 1
    return {
        "schema": figures_module.FIGURES_SCHEMA,
        "offline": not (policy.get("external_search") or policy.get("generation")),
        "policy": policy,
        "vision": {"available": vision is not None},
        "figures": results,
        "omissions": omissions,
        "external_requests": external_requests,
        "network_calls": 0,
        "summary": counts,
    }
