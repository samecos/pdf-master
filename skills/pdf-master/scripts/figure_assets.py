#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dedicated figure asset command: the only writer of `assets/figures.json`.

Replaces, crops, locks and undoes figure bindings for one figure placement,
returns a before/after comparison (with a side-by-side image) and rebuilds the
whole draft through the library so the report and input record stay current.

    python figure_assets.py <project> list [--json]
    python figure_assets.py <project> show <figure> [--json]
    python figure_assets.py <project> pending [--json]
    python figure_assets.py <project> replace <figure> (--file PATH | --upload ID) [...]
    python figure_assets.py <project> candidate <figure> --candidate ID [...]
    python figure_assets.py <project> crop <figure> [--fit contain|cover] [--focus X,Y] [--aspect 3:2] [...]
    python figure_assets.py <project> lock|unlock <figure> [...]
    python figure_assets.py <project> undo <figure> [...]
    python figure_assets.py <project> request <request-id> [--vision-response FILE] [--confirm] [...]

`--dry-run` never alters the project: it verifies a temporary copy of the
project to report pagination and affected pages before confirmation.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from pdfm import builder, cli, figure_match, figures as figures_module, pagemap, pipeline  # noqa: E402
from pdfm import project as project_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, PdfmError, fail  # noqa: E402
from pdfm.project import Project  # noqa: E402
from preview_server import store as annotation_store  # noqa: E402

TOOL = "figure_assets.py"
ASSET_SCHEMA = "pdf-master-figure-asset/1"
ALLOWED_IMAGE_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MAX_IMAGE_SIDE = 12000
MAX_TEXT = 1000
INTAKE_DIR = "intake"
UPLOAD_RE = re.compile(r"^upload-[0-9a-f]{16,64}\.(png|jpg|webp)$")
ACTIONS = ("replace", "candidate", "crop", "lock", "unlock", "undo")
SIDE_PANEL = (420, 300)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# -- image intake and validation ---------------------------------------------


def validate_image_bytes(data: bytes, *, label: str = "image", enforce_size: bool = True) -> dict[str, Any]:
    """Decode an image for real and enforce format, byte and pixel limits."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        fail("figure_image_invalid", f"{label} is empty.")
    data = bytes(data)
    if enforce_size and len(data) > MAX_IMAGE_BYTES:
        fail("figure_image_too_large", f"{label} is {len(data)} bytes; the limit is {MAX_IMAGE_BYTES}.",
             details={"bytes": len(data), "limit": MAX_IMAGE_BYTES})
    try:
        with Image.open(io.BytesIO(data)) as image:
            fmt = str(image.format or "").upper()
            if fmt not in ALLOWED_IMAGE_FORMATS:
                fail("figure_image_unsupported", f"{label} uses unsupported format '{fmt or 'unknown'}'; "
                     "use PNG, JPEG or WebP.")
            if int(getattr(image, "n_frames", 1) or 1) > 1:
                fail("figure_image_unsupported", f"{label} is animated; use a single-frame image.")
            width, height = int(image.width), int(image.height)
            if width <= 0 or height <= 0:
                fail("figure_image_invalid", f"{label} has no pixels.")
            if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                fail("figure_image_too_many_pixels",
                     f"{label} is {width}x{height}px; the limit is {MAX_IMAGE_PIXELS} pixels and "
                     f"{MAX_IMAGE_SIDE}px per side.",
                     details={"width": width, "height": height,
                              "max_pixels": MAX_IMAGE_PIXELS, "max_side": MAX_IMAGE_SIDE})
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except PdfmError:
        raise
    except Exception as exc:  # noqa: BLE001 - any decode failure is an unsafe upload
        fail("figure_image_invalid", f"{label} could not be decoded as an image: {type(exc).__name__}: "
             f"{str(exc)[:120]}")
    return {"format": fmt, "suffix": ALLOWED_IMAGE_FORMATS[fmt], "width": width, "height": height,
            "bytes": len(data), "sha256": sha256_bytes(data)}


def reencode_image_bytes(data: bytes, fmt: str) -> bytes:
    """Re-encode a validated upload to strip metadata and trailing payloads."""
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
        if fmt == "JPEG":
            output = image.convert("RGB")
            buffer = io.BytesIO()
            output.save(buffer, format="JPEG", quality=92)
        elif fmt == "WEBP":
            output = image.convert("RGBA" if has_alpha else "RGB")
            buffer = io.BytesIO()
            output.save(buffer, format="WEBP", quality=92)
        else:
            output = image.convert("RGBA" if has_alpha else "RGB")
            buffer = io.BytesIO()
            output.save(buffer, format="PNG")
    return buffer.getvalue()


def intake_dir(project: Project) -> Path:
    return project.live_preview / INTAKE_DIR


def intake_path(project: Project, upload_id: Any) -> Path | None:
    """Return the intake file path for a server-assigned upload id, or None."""
    if not isinstance(upload_id, str) or not UPLOAD_RE.match(upload_id):
        return None
    folder = intake_dir(project).resolve()
    target = (folder / upload_id).resolve()
    if folder != target.parent:
        return None
    return target


def store_intake_upload(project: Project, data: bytes) -> dict[str, Any]:
    """Validate, re-encode and store a browser upload under a server-assigned name."""
    info = validate_image_bytes(data, label="upload")
    clean = reencode_image_bytes(data, info["format"])
    clean_info = validate_image_bytes(clean, label="normalized upload", enforce_size=False)
    name = f"upload-{secrets.token_hex(8)}{clean_info['suffix']}"
    folder = intake_dir(project)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    temp = folder / (name + ".tmp")
    try:
        temp.write_bytes(clean)
        os.replace(temp, target)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass
    return {"upload": name, "name": name, "width": clean_info["width"], "height": clean_info["height"],
            "bytes": len(clean), "sha256": clean_info["sha256"], "format": clean_info["format"]}


def read_intake_upload(project: Project, upload_id: Any) -> tuple[Path, bytes, dict[str, Any]]:
    path = intake_path(project, upload_id)
    if path is None:
        fail("figure_upload_invalid", f"Upload id {upload_id!r} is not a server-assigned intake name.")
    if not path.is_file():
        fail("figure_upload_missing", f"Upload '{upload_id}' is not in live_preview/{INTAKE_DIR}/.",
             hint="Upload the file again from the preview page.")
    try:
        data = path.read_bytes()
    except OSError as exc:
        fail("figure_upload_invalid", f"Cannot read upload '{upload_id}': {exc}")
    if len(data) > MAX_IMAGE_BYTES:
        fail("figure_image_too_large", f"Upload '{upload_id}' exceeds {MAX_IMAGE_BYTES} bytes.")
    info = validate_image_bytes(data, label=str(upload_id))
    return path, data, info


# -- figure state and values -------------------------------------------------


def _figure_records(project: Project) -> list[dict[str, Any]]:
    built = builder.build(project, write=False)
    return [item for item in built.get("figures", []) if isinstance(item, dict)]


def _find_figure(project: Project, selector: Any, section: str | None = None) -> dict[str, Any]:
    records = _figure_records(project)
    text = str(selector or "").strip()
    matches: list[dict[str, Any]] = []
    for item in records:
        fid = item.get("id")
        sid = item.get("section")
        if text in (fid, f"{sid}/{fid}", f"{sid}:{fid}"):
            if section is None or sid == section:
                matches.append(item)
    if not matches and text:
        for item in records:
            if item.get("id") == text and (section is None or item.get("section") == section):
                matches.append(item)
    if not matches:
        fail("figure_not_found", f"No figure matches '{text}'" + (f" in section '{section}'" if section else "") + ".",
             hint="Run figure_assets.py <project> list --json to see section and figure ids.",
             details={"known": [f"{r.get('section')}/{r.get('id')}" for r in records]})
    return matches[0]


def current_draft_digest(project: Project) -> str:
    """Return the draft digest used by preview requests (draft PDF, else built HTML)."""
    if project.draft_pdf.is_file():
        return sha256_file(project.draft_pdf)
    try:
        manifest = json.loads(project.manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str((manifest.get("build") or {}).get("html_sha256") or "")


def _state_from_entry(figure: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    entry = existing or {}
    source = entry.get("source") if isinstance(entry.get("source"), dict) else None
    return {
        "asset": entry.get("asset") if entry.get("asset") is not None else figure.get("asset"),
        "source": dict(source) if source else None,
        "fit": entry.get("fit") if entry.get("fit") in figures_module.FITS else "contain",
        "focus": list(entry.get("focus")) if isinstance(entry.get("focus"), list) and len(entry.get("focus")) == 2
        else [0.5, 0.5],
        "aspect": figures_module.normalize_aspect(entry.get("aspect")) if entry.get("aspect") is not None else None,
        "caption": entry.get("caption") if "caption" in entry and entry.get("caption") is not None else "",
        "alt": entry.get("alt") if "alt" in entry and entry.get("alt") is not None else "",
        "locked": bool(entry.get("locked", False)),
        "status": str(entry.get("status") or "draft"),
        "revision": int(entry.get("revision") or 0) if isinstance(entry.get("revision"), int) else 0,
    }


def _asset_path(project: Project, asset: Any) -> Path | None:
    if not isinstance(asset, str) or not asset.strip():
        return None
    path = figures_module.safe_project_path(project, asset)
    return path if path is not None and path.is_file() else None


def _state_view(project: Project, figure: dict[str, Any], state: dict[str, Any], policy: dict[str, Any],
                *, image_info: dict[str, Any] | None = None, after_proposal: bool = False) -> dict[str, Any]:
    asset = state.get("asset")
    path = _asset_path(project, asset)
    if image_info is not None:
        width, height = image_info.get("width"), image_info.get("height")
        exists = bool(path is not None or after_proposal)
    elif path is not None:
        width, height = figures_module.image_dimensions(path)
        exists = True
    else:
        width, height, exists = None, None, False
    vector = bool(path is not None and path.suffix.lower() == ".svg") or bool(
        image_info is not None and image_info.get("vector"))
    fit = state.get("fit") if state.get("fit") in figures_module.FITS else "contain"
    focus = state.get("focus")
    if not (isinstance(focus, (list, tuple)) and len(focus) == 2 and all(
            figures_module._number(v) and 0.0 <= float(v) <= 1.0 for v in focus)):
        focus = [0.5, 0.5]
    aspect = figures_module.normalize_aspect(state.get("aspect")) if state.get("aspect") is not None else None
    if vector:
        resolution = figures_module.effective_resolution(
            None, None, fit=fit, aspect=aspect, focus=focus,
            target_width_mm=policy["target_width_mm"], min_effective_dpi=policy["min_effective_dpi"],
        )
        resolution["vector"] = True
    else:
        resolution = figures_module.effective_resolution(
            width, height, fit=fit, aspect=aspect, focus=focus,
            target_width_mm=policy["target_width_mm"], min_effective_dpi=policy["min_effective_dpi"],
        )
    source = state.get("source") if isinstance(state.get("source"), dict) else {}
    caption_override = state.get("caption") if isinstance(state.get("caption"), str) else ""
    alt_override = state.get("alt") if isinstance(state.get("alt"), str) else ""
    effective_caption = caption_override.strip() and caption_override or (figure.get("caption") or "")
    effective_alt = alt_override.strip() and alt_override or (figure.get("alt") or "")
    return {
        "revision": int(state.get("revision") or 0),
        "asset": asset,
        "asset_exists": bool(exists),
        "section": figure.get("section"),
        "ordinal": figure.get("ordinal"),
        "purpose": state.get("purpose") or figure.get("purpose") or "",
        "source": dict(source) if source else None,
        "attribution": str(source.get("attribution") or ""),
        "license": str(source.get("license") or ""),
        "rights": str(source.get("rights") or ""),
        "caption": effective_caption,
        "caption_override": caption_override or None,
        "alt": effective_alt,
        "alt_override": alt_override or None,
        "fit": fit,
        "focus": [float(focus[0]), float(focus[1])],
        "aspect": aspect,
        "locked": bool(state.get("locked", False)),
        "status": str(state.get("status") or "draft"),
        "width": int(width) if width else None,
        "height": int(height) if height else None,
        "aspect_ratio": round(width / height, 6) if width and height else None,
        "vector": vector,
        "effective_resolution": resolution,
        "effective_dpi": resolution.get("effective_dpi"),
        "crop_box": resolution.get("crop_box"),
        "page": figure.get("page"),
        "bounds": figure.get("bounds"),
        "warnings": list(resolution.get("warnings") or []),
    }


def _parse_focus(value: Any) -> list[float]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        parts = list(value)
    elif isinstance(value, str):
        parts = [part for part in re.split(r"[\s,]+", value.strip()) if part]
    else:
        parts = []
    if len(parts) != 2:
        fail("figure_focus_invalid", f"focus must be two numbers in [0, 1], got {value!r}.")
    try:
        left, top = float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        fail("figure_focus_invalid", f"focus must be two numbers in [0, 1], got {value!r}.")
    if not (0.0 <= left <= 1.0 and 0.0 <= top <= 1.0):
        fail("figure_focus_invalid", f"focus must be in [0, 1], got {value!r}.")
    return [left, top]


def _check_text(value: Any, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        fail("figure_field_invalid", f"{field} must be a string.")
    if len(value) > MAX_TEXT:
        fail("figure_field_invalid", f"{field} must be at most {MAX_TEXT} characters.")
    return value.strip()


def _is_evidence(plan: dict[str, Any], required: bool) -> bool:
    intent = str(plan.get("intent") or "factual")
    return bool(required) or intent in ("factual", "data", "procedure")


def _snapshot(entry: dict[str, Any], *, revision: int, action: str, ts: str, request_id: str | None,
              reason: str = "") -> dict[str, Any]:
    source = entry.get("source") if isinstance(entry.get("source"), dict) else None
    focus = entry.get("focus") if isinstance(entry.get("focus"), (list, tuple)) and len(entry.get("focus")) == 2 \
        else [0.5, 0.5]
    snapshot: dict[str, Any] = {
        "revision": revision,
        "ts": ts,
        "action": action,
        "request_id": request_id,
        "asset": entry.get("asset"),
        "fit": entry.get("fit") or "contain",
        "focus": [float(focus[0]), float(focus[1])],
        "aspect": figures_module.normalize_aspect(entry.get("aspect")) if entry.get("aspect") is not None else None,
        "source": dict(source) if source else None,
        "caption": entry.get("caption") if entry.get("caption") is not None else "",
        "alt": entry.get("alt") if entry.get("alt") is not None else "",
        "locked": bool(entry.get("locked", False)),
        "status": str(entry.get("status") or "approved"),
        "reason": reason,
    }
    return snapshot


def _ensure_history(existing: dict[str, Any]) -> list[dict[str, Any]]:
    history = [dict(item) for item in existing.get("history", []) if isinstance(item, dict)] \
        if isinstance(existing.get("history"), list) else []
    revision = int(existing.get("revision") or 1)
    index = None
    for idx, item in enumerate(history):
        if int(item.get("revision") or 0) == revision:
            index = idx
    full = _snapshot(existing, revision=revision, action="existing", ts=now_iso(), request_id=None)
    if index is None:
        history.append(full)
    else:
        previous = history[index]
        merged = dict(previous)
        merged.update(full)
        merged["action"] = str(previous.get("action") or "existing")
        merged["ts"] = str(previous.get("ts") or full["ts"])
        merged["request_id"] = previous.get("request_id")
        merged["reason"] = str(previous.get("reason") or full["reason"])
        history[index] = merged
    return history


# -- proposal building -------------------------------------------------------


def _read_vision(value: Any) -> Any:
    if value is None:
        return None
    if callable(value) or isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        path = Path(value).expanduser()
        if not path.is_file():
            fail("vision_response_invalid", f"Vision response file does not exist: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            fail("vision_response_invalid", f"Cannot read vision responses: {exc}",
                 hint="Pass a JSON list of responses or an object keyed by request_id.")
        if not isinstance(data, (dict, list)):
            fail("vision_response_invalid", "Vision responses must be a list or an object keyed by request_id.")
        return data
    fail("vision_response_invalid", "Vision responses must be a list or an object keyed by request_id.")


def _vision_lookup(vision: Any, request: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None, bool]:
    if vision is None:
        return None, None, False
    response, errored = figure_match._lookup_vision(vision, request)
    if response is None and isinstance(vision, dict) and vision.get("verdict"):
        if figure_match._response_matches_request(vision, request, require_binding=True):
            response = vision
    if errored:
        return None, None, True
    if not isinstance(response, dict):
        return None, None, False
    return figure_match._verdict(response), response, False


def _vision_source_candidate(figure_id: str, asset: str, new_image: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"{figure_id}-replacement",
        "path": asset,
        "sha256": new_image.get("sha256"),
        "width": new_image.get("width"),
        "height": new_image.get("height"),
        "kind": "image",
    }


def build_proposal(project: Project, figure_selector: Any, action: str, options: dict[str, Any],
                   *, request_id: str | None = None) -> dict[str, Any]:
    """Build one proposed binding revision in memory; never writes the project."""
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        fail("figure_action_invalid", f"Unknown figure action '{action}'.", hint="Use one of: " + ", ".join(ACTIONS))
    figure = _find_figure(project, figure_selector, section=options.get("section"))
    figure_id = str(figure["id"])
    bindings = figures_module.load_bindings(project)
    existing = bindings.get(figure_id)
    policy = figures_module.read_policy(project)
    plan = figures_module.normalize_plan(figure.get("plan") or {
        "intent": figure.get("intent"), "essential": figure.get("required"),
        "purpose": figure.get("purpose"), "claim": figure.get("caption"),
    })
    before_state = _state_from_entry(figure, existing)
    before = _state_view(project, figure, before_state, policy)
    state = _state_from_entry(figure, existing)
    state["purpose"] = (existing or {}).get("purpose") or plan.get("purpose") or figure.get("purpose") or ""
    intent = (existing or {}).get("intent") or plan.get("intent") or "factual"
    required = (existing or {}).get("required") if isinstance((existing or {}).get("required"), bool) \
        else bool(plan.get("essential", True))
    new_image: dict[str, Any] | None = None
    new_asset_rel: str | None = None
    review: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    vision_request_payload: dict[str, Any] | None = None
    vision_status = "not_required"
    vision = _read_vision(options.get("vision"))

    if action in ("replace", "candidate"):
        if action == "replace":
            upload = options.get("upload")
            file_value = options.get("file")
            if upload and file_value:
                fail("figure_source_conflict", "Pass either a local --file or a browser upload, not both.")
            if not upload and not file_value:
                fail("figure_file_missing", "replace requires a local --file PATH or a browser --upload ID.",
                     hint="In chat pass a local path; from the preview page upload through the intake API.")
            if upload:
                upload_path, data, info = read_intake_upload(project, upload)
                source = {"kind": "user", "ref": str(upload), "rights": "approved",
                          "license": _check_text(options.get("license"), "license"),
                          "attribution": _check_text(options.get("attribution"), "attribution")}
                origin = "upload"
            else:
                file_path = Path(str(file_value)).expanduser()
                if not file_path.is_absolute():
                    file_path = (Path.cwd() / file_path)
                if not file_path.is_file():
                    fail("figure_file_not_found", f"Replacement file does not exist: {file_path}")
                if file_path.stat().st_size > MAX_IMAGE_BYTES:
                    fail("figure_image_too_large", f"{file_path.name} is {file_path.stat().st_size} bytes; "
                         f"the limit is {MAX_IMAGE_BYTES}.")
                data = file_path.read_bytes()
                info = validate_image_bytes(data, label=file_path.name)
                source = {"kind": "user", "ref": file_path.name, "rights": "approved",
                          "license": _check_text(options.get("license"), "license"),
                          "attribution": _check_text(options.get("attribution"), "attribution")}
                origin = "file"
            before_sha = _asset_file_sha(project, before.get("asset")) if before.get("asset_exists") else None
            same = bool(before_sha and before_sha == info["sha256"])
            if same and before.get("asset"):
                target = str(before["asset"])
                needs_copy = False
            else:
                target = f"assets/originals/{figure_id}-{info['sha256'][:12]}{info['suffix']}"
                needs_copy = not (project.root / target).is_file()
            new_image = {"bytes": data, "suffix": info["suffix"], "sha256": info["sha256"],
                         "width": info["width"], "height": info["height"], "origin": origin,
                         "upload": upload or None, "same_as_current": same, "needs_copy": needs_copy,
                         "vector": False}
            new_asset_rel = target
            state["asset"] = target
            state["source"] = source
            if options.get("attribution") is not None:
                source["attribution"] = _check_text(options.get("attribution"), "attribution")
            if options.get("license") is not None:
                source["license"] = _check_text(options.get("license"), "license")
            state["caption"] = _check_text(options.get("caption"), "caption") if options.get("caption") is not None \
                else str((existing or {}).get("caption") or "")
            state["alt"] = _check_text(options.get("alt"), "alt") if options.get("alt") is not None \
                else str((existing or {}).get("alt") or "")
            state["fit"] = _normalize_fit(options.get("fit"), "contain")
            state["focus"] = _parse_focus(options.get("focus")) if options.get("focus") is not None \
                else list(before_state.get("focus") or [0.5, 0.5])
            if options.get("aspect") is not None:
                aspect = figures_module.normalize_aspect(options.get("aspect"))
                if aspect is None:
                    fail("figure_aspect_invalid", f"aspect must be a ratio like '3:2', a positive number or [w, h], got {options.get('aspect')!r}.")
                state["aspect"] = aspect
            elif before_state.get("aspect"):
                state["aspect"] = before_state["aspect"]
            else:
                state["aspect"] = None
        else:
            candidate_id = options.get("candidate")
            if not isinstance(candidate_id, str) or not candidate_id.strip():
                fail("figure_candidate_missing", "candidate requires --candidate ID.")
            if options.get("upload") or options.get("file"):
                fail("figure_source_conflict", "candidate does not accept a file or upload.")
            candidates = figure_match.collect_local_candidates(project, figure, plan, policy, read_only=True)
            raw = next((item for item in candidates if str(item.get("id")) == candidate_id.strip()), None)
            if raw is None:
                fail("figure_candidate_not_found", f"No local candidate '{candidate_id}' for figure '{figure_id}'.",
                     hint="Run figure_assets.py <project> show <figure> --json to list candidates.",
                     details={"known": [item.get("id") for item in candidates]})
            candidate = figure_match.normalize_candidate(raw)
            verdict = figure_match.evaluate_candidate(candidate, plan, policy)
            if not verdict.get("viable"):
                fail("figure_candidate_rejected", f"Candidate '{candidate_id}' cannot be used: {verdict.get('message')}",
                     details={"reason": verdict.get("code"), "candidate": candidate_id})
            source_path = Path(str(candidate.get("file"))) if candidate.get("file") else None
            if source_path is None and candidate.get("path"):
                candidate_rel = str(candidate.get("path"))
                source_path = figures_module.safe_project_path(project, candidate_rel) or Path(candidate_rel)
            if source_path is None or not source_path.is_file():
                fail("figure_candidate_missing_file", f"Candidate '{candidate_id}' has no readable file.")
            data = source_path.read_bytes()
            if len(data) > MAX_IMAGE_BYTES:
                fail("figure_image_too_large", f"Candidate '{candidate_id}' exceeds {MAX_IMAGE_BYTES} bytes.")
            is_svg = source_path.suffix.lower() == ".svg"
            if is_svg:
                text_low = data.decode("utf-8", "replace").lower()
                if "<svg" not in text_low or "<script" in text_low or "javascript:" in text_low:
                    fail("figure_image_invalid", f"Candidate '{candidate_id}' is not a safe SVG image.")
                width, height = figures_module.image_dimensions(source_path)
                info = {"sha256": sha256_bytes(data), "suffix": ".svg", "width": width, "height": height}
            else:
                info = validate_image_bytes(data, label=source_path.name)
            before_sha = _asset_file_sha(project, before.get("asset")) if before.get("asset_exists") else None
            same = bool(before_sha and before_sha == info["sha256"])
            if same and before.get("asset"):
                target = str(before["asset"])
                needs_copy = False
            else:
                target = f"assets/originals/{figure_id}-{info['sha256'][:12]}{info['suffix']}"
                needs_copy = not (project.root / target).is_file()
            new_image = {"bytes": data, "suffix": info["suffix"], "sha256": info["sha256"],
                         "width": info.get("width"), "height": info.get("height"), "origin": "candidate",
                         "upload": None, "same_as_current": same, "needs_copy": needs_copy,
                         "vector": is_svg}
            new_asset_rel = target
            source = dict(candidate.get("source") or {})
            if options.get("attribution") is not None:
                source["attribution"] = _check_text(options.get("attribution"), "attribution")
            if options.get("license") is not None:
                source["license"] = _check_text(options.get("license"), "license")
            source.setdefault("kind", "collection")
            source["ref"] = str(source.get("ref") or candidate.get("path") or "")
            source["rights"] = str(source.get("rights") or "approved")
            state["asset"] = target
            state["source"] = source
            state["caption"] = _check_text(options.get("caption"), "caption") if options.get("caption") is not None \
                else str((existing or {}).get("caption") or "")
            state["alt"] = _check_text(options.get("alt"), "alt") if options.get("alt") is not None \
                else str((existing or {}).get("alt") or (candidate.get("alt") if options.get("alt") is None else "") or "")
            state["fit"] = _normalize_fit(options.get("fit"), "contain")
            state["focus"] = _parse_focus(options.get("focus")) if options.get("focus") is not None \
                else list(before_state.get("focus") or [0.5, 0.5])
            if options.get("aspect") is not None:
                aspect = figures_module.normalize_aspect(options.get("aspect"))
                if aspect is None:
                    fail("figure_aspect_invalid", f"aspect must be a ratio like '3:2', a positive number or [w, h], got {options.get('aspect')!r}.")
                state["aspect"] = aspect
            elif before_state.get("aspect"):
                state["aspect"] = before_state["aspect"]
            else:
                state["aspect"] = None
        state["locked"] = False if options.get("no_lock") else True
    elif action == "crop":
        if existing is None:
            fail("figure_not_bound", f"Figure '{figure_id}' has no binding to crop; bind or replace it first.")
        state["fit"] = _normalize_fit(options.get("fit"), state.get("fit") or "contain")
        state["focus"] = _parse_focus(options.get("focus")) if options.get("focus") is not None \
            else list(before_state.get("focus") or [0.5, 0.5])
        if options.get("aspect") is not None:
            aspect = figures_module.normalize_aspect(options.get("aspect"))
            if aspect is None:
                fail("figure_aspect_invalid", f"aspect must be a ratio like '3:2', a positive number or [w, h], got {options.get('aspect')!r}.")
            state["aspect"] = aspect
        state["locked"] = False if options.get("no_lock") else True
    elif action in ("lock", "unlock"):
        if existing is None:
            fail("figure_not_bound", f"Figure '{figure_id}' has no binding to {action}.")
        state["locked"] = action == "lock"
    elif action == "undo":
        if existing is None:
            fail("figure_not_bound", f"Figure '{figure_id}' has no binding to undo.")
        history = _ensure_history(existing)
        current_revision = int(existing.get("revision") or 1)
        prior = [item for item in history if isinstance(item, dict) and item.get("asset")
                 and int(item.get("revision") or 0) < current_revision]
        initial = existing.get("initial_snapshot") if isinstance(existing.get("initial_snapshot"), dict) else None
        if initial is not None and not initial.get("asset"):
            initial = None
        if not prior and initial is None:
            fail("figure_undo_unavailable", f"Figure '{figure_id}' has no earlier revision to undo to.",
                 hint="Undo needs at least one previous revision in the binding history.")
        restoring_initial = not prior
        previous = initial if restoring_initial else max(prior, key=lambda item: int(item.get("revision") or 0))
        restored = dict(state)
        for key in ("asset", "fit", "focus", "aspect", "source", "caption", "alt"):
            if key in previous:
                restored[key] = previous[key]
        if isinstance(restored.get("source"), dict):
            restored["source"] = dict(restored["source"])
        if isinstance(restored.get("focus"), list):
            restored["focus"] = list(restored["focus"])
        if restored.get("aspect") is not None:
            restored["aspect"] = figures_module.normalize_aspect(restored["aspect"])
        restored_path = _asset_path(project, restored.get("asset"))
        if restored_path is None:
            fail("figure_asset_missing", f"Previous asset '{restored.get('asset')}' for figure '{figure_id}' is missing.",
                 hint="Restore the original file under assets/ or replace the figure instead.")
        state = restored
        if restoring_initial:
            # Original unbound placement had no caption/alt binding overrides; let HTML supply them verbatim.
            restored["caption"] = str(previous.get("caption_override") or "")
            restored["alt"] = str(previous.get("alt_override") or "")
            state["locked"] = False if options.get("no_lock") else bool(previous.get("locked", False))
        else:
            state["locked"] = False if options.get("no_lock") else True

    # -- fit/aspect common validation and after view -------------------------
    fit = state.get("fit") if state.get("fit") in figures_module.FITS else "contain"
    state["fit"] = fit
    focus = _parse_focus(state.get("focus")) if state.get("focus") is not None else [0.5, 0.5]
    state["focus"] = focus
    aspect = figures_module.normalize_aspect(state.get("aspect")) if state.get("aspect") is not None else None
    state["aspect"] = aspect
    if action in ("replace", "candidate", "crop") and fit == "cover" and aspect is None:
        fail("figure_aspect_missing", f"fit 'cover' for figure '{figure_id}' needs an explicit aspect (for example '3:2').",
             hint="Pass --aspect 3:2 (or set the aspect in the preview crop panel).")
    evidence = _is_evidence({"intent": intent}, required)
    crop_changing = action in ("replace", "candidate", "crop")
    if crop_changing and fit == "cover" and evidence and not options.get("confirm_crop_loss"):
        review.append({"code": "crop_not_allowed_for_evidence", "severity": "error",
                       "message": "Use 'contain' for evidence and screenshots; cropping an evidence figure "
                                  "needs an explicit --confirm-crop-loss confirmation."})

    after_state = dict(state)
    after_state.update({"purpose": state.get("purpose"), "status": "approved",
                        "revision": int((existing or {}).get("revision") or 0) + 1, "locked": state.get("locked", True)})
    image_info = None
    if new_image is not None:
        image_info = {"width": new_image.get("width"), "height": new_image.get("height"),
                      "vector": bool(new_image.get("vector"))}
    after = _state_view(project, figure, after_state, policy, image_info=image_info, after_proposal=True)
    if new_image is None and action == "undo" and after["asset_exists"] is False:
        fail("figure_asset_missing", f"Restored asset '{after.get('asset')}' for figure '{figure_id}' is missing.")
    warnings.extend(after.get("warnings") or [])
    if crop_changing and fit == "cover" and evidence and options.get("confirm_crop_loss") \
            and after["effective_resolution"].get("cropped_fraction", 0) > 0:
        warnings.append({"code": "critical_detail_at_risk", "severity": "warning",
                         "message": "Cropping an evidence figure may remove critical detail; "
                                    "confirm the crop against the source before publishing."})

    # -- caption contradiction review for a new image ------------------------
    if action in ("replace", "candidate") and new_image is not None and not new_image.get("same_as_current"):
        plan_for_vision = dict(plan)
        plan_for_vision["crop"] = {"fit": fit, "focus": focus, "aspect": aspect}
        vision_request_payload = figure_match.vision_request(
            plan_for_vision, _vision_source_candidate(figure_id, new_asset_rel or "", new_image), figure_id=figure_id)
        verdict, response, errored = _vision_lookup(vision, vision_request_payload)
        contradiction = (figure_match._vision_contradiction(response, plan_for_vision)
                         if isinstance(response, dict) and verdict == "match" else None)
        if contradiction is not None:
            code, message = contradiction
            vision_status = "mismatch"
            review.append({"code": code, "severity": "error", "message": message})
        elif errored:
            vision_status = "error"
            review.append({"code": "vision_provider_error", "severity": "error",
                           "message": "The vision provider failed; the replacement needs review."})
        elif verdict == "match":
            vision_status = "match"
        elif verdict in ("mismatch", "uncertain"):
            vision_status = verdict
            review.append({"code": f"vision_{verdict}", "severity": "error",
                           "message": f"Vision verdict for the replacement is '{verdict}'; "
                                      "the replacement needs review."})
        elif options.get("confirm"):
            vision_status = "human_confirmed"
        else:
            vision_status = "required"
            review.append({"code": "caption_contradiction_unverified", "severity": "error",
                           "message": "The command cannot see the new image. Answer the vision request "
                                      "with --vision-response FILE, or confirm as a human with --confirm."})
    if new_image is not None and new_image.get("same_as_current") and vision_request_payload is None:
        vision_status = "not_required"

    # -- binding entry, history and originals --------------------------------
    new_revision = int((existing or {}).get("revision") or 0) + 1
    source = state.get("source") if isinstance(state.get("source"), dict) else None
    entry: dict[str, Any] = {
        "id": figure_id,
        "revision": new_revision,
        "purpose": str(state.get("purpose") or ""),
        "intent": str(intent),
        "required": bool(required),
        "asset": state.get("asset"),
        "fit": fit,
        "focus": [float(focus[0]), float(focus[1])],
        "alt": str(state.get("alt") or ""),
        "caption": str(state.get("caption") or ""),
        "status": "approved",
        "locked": bool(state.get("locked", True)),
        "reason": f"Manual {action}" + (f" (request {request_id})" if request_id else ""),
        "plan": plan,
    }
    if source is not None:
        entry["source"] = dict(source)
    if aspect is not None:
        entry["aspect"] = aspect
    if request_id:
        entry["request_id"] = request_id
    history = _ensure_history(existing) if existing else []
    entry["history"] = history
    originals: list[str] = []
    if existing and isinstance(existing.get("originals"), list):
        originals.extend(str(item) for item in existing["originals"] if isinstance(item, str))
    if existing and existing.get("asset") and str(existing["asset"]) not in originals:
        originals.append(str(existing["asset"]))
    if entry.get("asset") and str(entry["asset"]) not in originals:
        originals.append(str(entry["asset"]))
    if existing and existing.get("initial_snapshot") and isinstance(existing.get("initial_snapshot"), dict):
        entry["initial_snapshot"] = json.loads(json.dumps(existing["initial_snapshot"], ensure_ascii=False))
    elif existing is None and action != "undo":
        original_source = before_state.get("source") if isinstance(before_state.get("source"), dict) else None
        initial_snapshot = _snapshot({
            "asset": before_state.get("asset"),
            "fit": before_state.get("fit") or "contain",
            "focus": before_state.get("focus") or [0.5, 0.5],
            "aspect": before_state.get("aspect"),
            "source": original_source,
            "caption": figure.get("caption") or "",
            "alt": figure.get("alt") or "",
            "locked": bool(before_state.get("locked", False)),
            "status": "approved",
        }, revision=0, action="initial", ts=now_iso(), request_id=None,
            reason="Original unbound placement snapshot")
        initial_snapshot["asset_sha256"] = _asset_file_sha(project, before_state.get("asset"))
        initial_snapshot["attribution"] = str((original_source or {}).get("attribution") or "")
        initial_snapshot["license"] = str((original_source or {}).get("license") or "")
        initial_snapshot["caption_override"] = ""
        initial_snapshot["alt_override"] = ""
        entry["initial_snapshot"] = initial_snapshot
    entry["originals"] = originals
    snapshot = _snapshot(entry, revision=new_revision, action=action, ts=now_iso(), request_id=request_id,
                        reason=entry["reason"])
    # _snapshot only keeps state fields; append it to the already-normalized history.
    history = [dict(item) for item in history]
    history.append(snapshot)
    entry["history"] = history

    if review:
        status = "needs_review"
    else:
        status = "ready"
    proposal: dict[str, Any] = {
        "action": action,
        "request_id": request_id,
        "figure_id": figure_id,
        "section": figure.get("section"),
        "status": status,
        "review_reasons": review,
        "warnings": _dedupe_warnings(warnings),
        "vision_request": vision_request_payload,
        "vision_status": vision_status,
        "before": before,
        "after": after,
        "proposed_binding": entry,
        "proposed_revision": new_revision,
        "new_asset_rel": new_asset_rel,
        "new_image": new_image,
        "evidence": evidence,
        "_figure": figure,
        "_existing": existing,
        "_before_source": _asset_path(project, before.get("asset")),
        "_after_source": _proposal_after_source(project, new_image, after),
        "_policy": policy,
    }
    return proposal


def _dedupe_warnings(warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in warnings:
        code = str(item.get("code") or "")
        if code and code in seen:
            continue
        if code:
            seen.add(code)
        result.append(item)
    return result


def _normalize_fit(value: Any, default: str) -> str:
    if value is None:
        return default
    fit = str(value).strip().lower()
    if fit not in figures_module.FITS:
        fail("figure_fit_invalid", f"fit must be one of {', '.join(figures_module.FITS)}, got {value!r}.")
    return fit


def _asset_file_sha(project: Project, asset: Any) -> str | None:
    path = _asset_path(project, asset)
    if path is None:
        return None
    try:
        return sha256_file(path)
    except OSError:
        return None


def _proposal_after_source(project: Project, new_image: dict[str, Any] | None,
                           after: dict[str, Any]) -> Any:
    if new_image is not None and not new_image.get("same_as_current") and new_image.get("needs_copy", True):
        return new_image.get("bytes")
    path = _asset_path(project, after.get("asset"))
    if path is not None:
        return path
    if new_image is not None:
        return new_image.get("bytes")
    return None


# -- comparison and side-by-side image ---------------------------------------


def _comparison(proposal: dict[str, Any]) -> dict[str, Any]:
    before, after = proposal["before"], proposal["after"]
    def change(b: Any, a: Any) -> dict[str, Any]:
        return {"from": b, "to": a, "changed": b != a}
    before_res = before.get("effective_resolution") or {}
    after_res = after.get("effective_resolution") or {}
    return {
        "figure_id": proposal["figure_id"],
        "section": proposal["section"],
        "purpose": after.get("purpose") or before.get("purpose") or "",
        "before": before,
        "after": after,
        "changes": {
            "asset": change(before.get("asset"), after.get("asset")),
            "caption": change(before.get("caption"), after.get("caption")),
            "alt": change(before.get("alt"), after.get("alt")),
            "attribution": change(before.get("attribution"), after.get("attribution")),
            "license": change(before.get("license"), after.get("license")),
            "source": change(before.get("source"), after.get("source")),
            "effective_resolution": {
                "from_dpi": before_res.get("effective_dpi"),
                "to_dpi": after_res.get("effective_dpi"),
                "min_dpi": after_res.get("min_dpi"),
                "changed": before_res.get("effective_dpi") != after_res.get("effective_dpi"),
                "below_min": bool(after_res.get("below_min")),
                "warnings": list(after_res.get("warnings") or []),
            },
            "aspect": change(before.get("aspect"), after.get("aspect")),
            "crop": {
                "from": {"fit": before.get("fit"), "focus": before.get("focus"),
                         "aspect": before.get("aspect"), "crop_box": before.get("crop_box")},
                "to": {"fit": after.get("fit"), "focus": after.get("focus"),
                       "aspect": after.get("aspect"), "crop_box": after.get("crop_box")},
                "changed": any(before.get(k) != after.get(k) for k in ("fit", "focus", "aspect")),
            },
            "locked": change(before.get("locked"), after.get("locked")),
            "pagination": "see pagination",
        },
        "review_reasons": list(proposal.get("review_reasons") or []),
        "warnings": list(proposal.get("warnings") or []),
        "vision_request": proposal.get("vision_request"),
        "vision_status": proposal.get("vision_status"),
    }


def _open_rgb(source: Any) -> Image.Image | None:
    if source is None:
        return None
    try:
        if isinstance(source, (bytes, bytearray)):
            image = Image.open(io.BytesIO(bytes(source)))
        else:
            path = Path(source)
            if not path.is_file():
                return None
            image = Image.open(path)
        image.load()
        if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "#ffffff")
            background.paste(rgba, mask=rgba.split()[-1])
            return background
        return image.convert("RGB")
    except Exception:  # noqa: BLE001 - a broken old asset still gets a placeholder panel
        return None


def _panel(source: Any, fit: str, focus: Any, aspect: Any, size: tuple[int, int]) -> Image.Image:
    width, height = size
    box = Image.new("RGB", size, "#eef0f3")
    image = _open_rgb(source)
    if image is None:
        return box
    focus_pair = focus if isinstance(focus, (list, tuple)) and len(focus) == 2 else [0.5, 0.5]
    pair = figures_module.parse_aspect(aspect) if fit == "cover" else None
    if fit == "cover" and pair is not None:
        target_ratio = pair[0] / pair[1]
        src_w, src_h = image.size
        source_ratio = src_w / src_h
        if source_ratio > target_ratio + 1e-9:
            visible_w, visible_h = src_h * target_ratio, float(src_h)
        elif source_ratio < target_ratio - 1e-9:
            visible_w, visible_h = float(src_w), src_w / target_ratio
        else:
            visible_w, visible_h = float(src_w), float(src_h)
        left = float(focus_pair[0]) * (src_w - visible_w)
        top = float(focus_pair[1]) * (src_h - visible_h)
        crop = image.crop((int(round(left)), int(round(top)),
                           int(round(left + visible_w)), int(round(top + visible_h))))
        try:
            resample = Image.Resampling.LANCZOS
        except AttributeError:  # pragma: no cover - old Pillow
            resample = Image.LANCZOS
        return crop.resize(size, resample)
    # contain: preserve aspect ratio inside the panel
    ratio = min(width / image.width, height / image.height)
    resized = image.resize((max(1, int(round(image.width * ratio))),
                            max(1, int(round(image.height * ratio)))),
                           getattr(Image, "Resampling", Image).LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS)
    left = (width - resized.width) // 2
    top = (height - resized.height) // 2
    box.paste(resized, (left, top))
    return box


def compose_side_by_side(project: Project, proposal: dict[str, Any]) -> Image.Image:
    panel_w, panel_h = SIDE_PANEL
    gap, header, footer = 16, 26, 28
    canvas = Image.new("RGB", (panel_w * 2 + gap * 3, panel_h + header + footer), "#ffffff")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.load_default()
    except Exception:  # noqa: BLE001
        font = None
    before, after = proposal["before"], proposal["after"]
    before_panel = _panel(proposal.get("_before_source"), before.get("fit") or "contain",
                          before.get("focus"), before.get("aspect"), SIDE_PANEL)
    after_panel = _panel(proposal.get("_after_source"), after.get("fit") or "contain",
                         after.get("focus"), after.get("aspect"), SIDE_PANEL)
    canvas.paste(before_panel, (gap, header))
    canvas.paste(after_panel, (gap * 2 + panel_w, header))
    left_label = f"Before: {before.get('asset') or 'no image'}"
    right_label = f"After: {after.get('asset') or 'no image'}"
    if font is not None:
        draw.text((gap, 6), left_label[:90], fill="#30343a", font=font)
        draw.text((gap * 2 + panel_w, 6), right_label[:90], fill="#30343a", font=font)
        footer_text = (f"{proposal['figure_id']} / {proposal['action']} · "
                       f"dpi {before.get('effective_dpi')} -> {after.get('effective_dpi')} · "
                       f"fit {before.get('fit')} -> {after.get('fit')} · focus {after.get('focus')}")
        draw.text((gap, header + panel_h + 6), footer_text[:150], fill="#59606b", font=font)
    return canvas


def side_by_side_png(project: Project, proposal: dict[str, Any]) -> bytes:
    buffer = io.BytesIO()
    compose_side_by_side(project, proposal).save(buffer, format="PNG")
    return buffer.getvalue()


def write_side_by_side(project: Project, proposal: dict[str, Any], output_dir: Any = None) -> Path:
    if output_dir:
        folder = Path(str(output_dir)).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
    else:
        folder = Path(tempfile.mkdtemp(prefix="pdfm-figure-compare-"))
    target = folder / f"comparison-{proposal['figure_id']}.png"
    compose_side_by_side(project, proposal).save(target, format="PNG")
    return target


# -- pagination and copy verification ----------------------------------------


def _draft_fingerprints(pdf_path: Path) -> list[str] | None:
    if not pdf_path.is_file():
        return None
    try:
        import fitz

        fingerprints: list[str] = []
        with fitz.open(pdf_path) as doc:
            for index in range(doc.page_count):
                page = doc[index]
                pixmap = page.get_pixmap(dpi=36)
                digest = hashlib.sha256()
                digest.update(page.get_text().encode("utf-8", "replace"))
                digest.update(pixmap.samples)
                fingerprints.append(digest.hexdigest())
        return fingerprints
    except Exception:  # noqa: BLE001 - pagination comparison is best effort
        return None


def _render_info(project: Project) -> dict[str, Any]:
    info: dict[str, Any] = {"pages": None, "page_map": {}, "labels": [], "outline": [],
                            "manifest": None, "fingerprints": None}
    if project.draft_pdf.is_file():
        try:
            import fitz

            with fitz.open(project.draft_pdf) as doc:
                info["pages"] = doc.page_count
        except Exception:  # noqa: BLE001
            pass
    render_path = project.validation / "render.json"
    if render_path.is_file():
        try:
            render = json.loads(render_path.read_text(encoding="utf-8"))
            info["pages"] = render.get("pages", info["pages"])
            info["page_map"] = render.get("page_map") if isinstance(render.get("page_map"), dict) else {}
            info["labels"] = render.get("labels") if isinstance(render.get("labels"), list) else []
            info["outline"] = render.get("outline") if isinstance(render.get("outline"), list) else []
        except (OSError, json.JSONDecodeError):
            pass
    if project.manifest_path.is_file():
        try:
            manifest = json.loads(project.manifest_path.read_text(encoding="utf-8"))
            info["manifest"] = manifest if isinstance(manifest, dict) else None
        except (OSError, json.JSONDecodeError):
            info["manifest"] = None
    info["fingerprints"] = _draft_fingerprints(project.draft_pdf)
    return info


def _figure_page(info: dict[str, Any], figure_id: str) -> int | None:
    manifest = info.get("manifest") if isinstance(info.get("manifest"), dict) else None
    for item in (manifest or {}).get("figures", []) or []:
        if isinstance(item, dict) and item.get("id") == figure_id:
            page = item.get("page")
            if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
                return page
    return None


def _section_range(info: dict[str, Any], section_id: str | None) -> list[int] | None:
    manifest = info.get("manifest") if isinstance(info.get("manifest"), dict) else None
    page_map = info.get("page_map") or {}
    pages = info.get("pages")
    if not manifest or not section_id or not isinstance(pages, int) or pages <= 0:
        return None
    try:
        ranges = pagemap.section_pages(manifest.get("sections") or [], page_map, pages)
    except Exception:  # noqa: BLE001
        return None
    for entry in ranges:
        section = entry.get("section") or {}
        if section.get("id") == section_id:
            return [int(entry["start"]), int(entry["end"])]
    return None


def _pagination(proposal: dict[str, Any], before_info: dict[str, Any], after_info: dict[str, Any] | None,
                *, verified: bool, error: dict[str, Any] | None = None) -> dict[str, Any]:
    figure_id = proposal["figure_id"]
    section_id = proposal.get("section")
    before_pages = before_info.get("pages")
    after_pages = (after_info or {}).get("pages")
    before_fp = before_info.get("fingerprints") or []
    after_fp = (after_info or {}).get("fingerprints") or []
    changed: list[int] = []
    added: list[int] = []
    removed: list[int] = []
    if verified and after_info is not None:
        for index in range(max(len(before_fp), len(after_fp))):
            number = index + 1
            if index >= len(before_fp):
                added.append(number)
            elif index >= len(after_fp):
                removed.append(number)
            elif before_fp[index] != after_fp[index]:
                changed.append(number)
    old_page = proposal["before"].get("page")
    new_page = _figure_page(after_info, figure_id) if (verified and after_info) else None
    affected = set(changed) | set(added) | set(removed)
    if verified:
        for page in (old_page, new_page):
            if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
                affected.add(page)
    section_after = _section_range(after_info or {}, section_id) if verified and after_info else None
    result: dict[str, Any] = {
        "before_pages": before_pages,
        "after_pages": after_pages if verified else None,
        "page_delta": (after_pages - before_pages) if verified and isinstance(before_pages, int) and isinstance(after_pages, int) else None,
        "changed_pages": sorted(changed) if verified else [],
        "added_pages": sorted(added) if verified else [],
        "removed_pages": sorted(removed) if verified else [],
        "affected_pages": sorted(affected) if verified else [],
        "figure_page_before": old_page,
        "figure_page_after": new_page,
        "section_pages_before": _section_range(before_info, section_id),
        "section_pages_after": section_after,
        "verified": bool(verified),
        "page_map": ((after_info or {}).get("page_map") or {}) if verified else {},
        "labels": ((after_info or {}).get("labels") or []) if verified else (before_info.get("labels") or []),
        "outline": ((after_info or {}).get("outline") or []) if verified else (before_info.get("outline") or []),
    }
    if error:
        result["error"] = error
    return result


def _copy_project(project: Project) -> tuple[Path, Project]:
    temp_root = Path(tempfile.mkdtemp(prefix="pdfm-figure-verify-"))
    ignore = shutil.ignore_patterns("build", "validation", "exports", "backup", "live_preview")
    shutil.copytree(project.root, temp_root, ignore=ignore, dirs_exist_ok=True)
    data = json.loads((temp_root / project_module.PROJECT_FILE).read_text(encoding="utf-8"))
    copy_project = Project(root=temp_root.resolve(), data=data)
    return temp_root, copy_project


def _verify_proposal_copy(project: Project, proposal: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Apply the proposal in a temporary copy and verify it; the real project is untouched."""
    temp_root: Path | None = None
    try:
        temp_root, copy_project = _copy_project(project)
        new_image = proposal.get("new_image")
        target_rel = proposal.get("new_asset_rel")
        if new_image is not None and target_rel:
            target = copy_project.root / target_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file() or sha256_file(target) != new_image.get("sha256"):
                temp = target.with_name(target.name + ".tmp")
                temp.write_bytes(new_image["bytes"])
                os.replace(temp, target)
        record = figures_module.read_record(copy_project, strict=True)
        entries = [item for item in record.get("figures", []) if item.get("id") != proposal["figure_id"]]
        entries.append(proposal["proposed_binding"])
        figures_module.write_record(copy_project, {"schema": figures_module.FIGURES_SCHEMA, "figures": entries})
        report = pipeline.quick_verify(copy_project, with_preview=False)
        after_info = _render_info(copy_project)
        verification = {"ok": report.get("status") == "passed", "status": report.get("status"),
                        "failed_step": report.get("failed_step"),
                        "errors": list(report.get("errors") or [])[:10],
                        "summary": report.get("summary")}
        return verification, after_info
    except PdfmError as exc:
        return {"ok": False, "status": "failed", "error": {"code": exc.code, "message": exc.message}}, None
    except Exception as exc:  # noqa: BLE001 - copy verification must never break the preview
        return {"ok": False, "status": "failed",
                "error": {"code": "figure_verify_failed", "message": f"{type(exc).__name__}: {exc}"}}, None
    finally:
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)


# -- receipts and apply ------------------------------------------------------


def _pending_requests(project: Project) -> list[dict[str, Any]]:
    try:
        items = annotation_store.summary(project).get("pending") or []
    except Exception:  # noqa: BLE001
        return []
    return [item for item in items if item.get("kind") == "figure" and item.get("action")]


def _figure_view(project: Project, figure: dict[str, Any], entry: dict[str, Any] | None,
                 policy: dict[str, Any]) -> dict[str, Any]:
    state = _state_from_entry(figure, entry)
    state["purpose"] = (entry or {}).get("purpose") or figure.get("purpose") or ""
    view = _state_view(project, figure, state, policy)
    view["id"] = figure["id"]
    view["intent"] = (entry or {}).get("intent") or figure.get("intent") or "factual"
    view["required"] = bool((entry or {}).get("required", figure.get("required", True)))
    view["needs_replacement"] = bool(view.get("locked") and not view.get("asset_exists"))
    view["binding"] = figure.get("binding")
    view["plan"] = figure.get("plan")
    return view


def list_figures(project: Project) -> dict[str, Any]:
    """Return the figure listing, including locked files that need a replacement."""
    inventory = figures_module.inventory(project)
    bindings = figures_module.load_bindings(project)
    policy = figures_module.read_policy(project)
    views: list[dict[str, Any]] = []
    for figure in inventory.get("figures", []):
        entry = bindings.get(figure["id"])
        views.append(_figure_view(project, figure, entry, policy))
    locked_missing = [{
        "figure_id": view["id"], "section": view["section"], "asset": view["asset"],
        "message": f"Locked figure '{view['id']}' needs a replacement: {view['asset']} is missing.",
        "needs_replacement": True,
    } for view in views if view.get("needs_replacement")]
    issues: list[dict[str, Any]] = []
    seen_issues: set[tuple[Any, ...]] = set()
    for issue in inventory.get("issues", []):
        if not isinstance(issue, dict):
            continue
        key = (issue.get("code"), issue.get("figure"))
        if key in seen_issues:
            continue
        seen_issues.add(key)
        issues.append(issue)
    return {
        "schema": figures_module.FIGURES_SCHEMA,
        "record": project.rel(figures_module.record_path(project)) if figures_module.record_path(project).is_file() else None,
        "figures": views,
        "locked_missing": locked_missing,
        "issues": issues,
        "orphans": inventory.get("orphans", []),
        "pending_requests": _pending_requests(project),
    }


def show_figure(project: Project, selector: Any) -> dict[str, Any]:
    figure = _find_figure(project, selector)
    bindings = figures_module.load_bindings(project)
    entry = bindings.get(figure["id"])
    policy = figures_module.read_policy(project)
    view = _figure_view(project, figure, entry, policy)
    alternatives: list[dict[str, Any]] = []
    try:
        plan = figures_module.normalize_plan(figure.get("plan") or {
            "intent": figure.get("intent"), "essential": figure.get("required"),
            "purpose": figure.get("purpose"), "claim": figure.get("caption"),
        })
        alternatives = figure_match.local_alternatives(project, figure, plan, policy, limit=5)
    except PdfmError:
        alternatives = []
    return {
        "figure": view,
        "binding": entry,
        "alternatives": alternatives,
        "pending_requests": [item for item in _pending_requests(project) if item.get("figure_id") == figure["id"]],
    }


def _base_receipt(project: Project, proposal: dict[str, Any], *, dry_run: bool, applied: bool,
                  status: str) -> dict[str, Any]:
    return {
        "ok": True,
        "schema": ASSET_SCHEMA,
        "tool": TOOL,
        "figure_id": proposal["figure_id"],
        "section": proposal.get("section"),
        "action": proposal["action"],
        "request_id": proposal.get("request_id"),
        "dry_run": bool(dry_run),
        "applied": bool(applied),
        "status": status,
        "revision_before": proposal["before"].get("revision"),
        "revision_after": proposal["proposed_revision"],
        "comparison": _comparison(proposal),
        "pagination": None,
        "side_by_side": None,
        "vision_request": proposal.get("vision_request"),
        "vision_status": proposal.get("vision_status"),
        "warnings": proposal.get("warnings") or [],
        "review_reasons": proposal.get("review_reasons") or [],
        "issues": [],
        "proposed_binding": proposal["proposed_binding"],
        "record": project.rel(figures_module.record_path(project)),
    }


def _preview_receipt(project: Project, proposal: dict[str, Any], *, output_dir: Any = None,
                     verify_copy: bool = True, include_image_bytes: bool = False) -> dict[str, Any]:
    before_info = _render_info(project)
    verification: dict[str, Any] | None = None
    after_info: dict[str, Any] | None = None
    verified = False
    error: dict[str, Any] | None = None
    if verify_copy:
        verification, after_info = _verify_proposal_copy(project, proposal)
        verified = after_info is not None and bool(verification.get("ok"))
        if verification.get("error"):
            error = verification["error"]
    review = bool(proposal.get("review_reasons"))
    status = "needs_review" if review else "preview"
    receipt = _base_receipt(project, proposal, dry_run=True, applied=False, status=status)
    receipt["pagination"] = _pagination(proposal, before_info, after_info, verified=verified, error=error)
    if verification is not None:
        receipt["verification"] = verification
    receipt["pages"] = receipt["pagination"].get("after_pages") if after_info else before_info.get("pages")
    receipt["overlay"] = None
    receipt["labels"] = receipt["pagination"].get("labels") or before_info.get("labels") or []
    receipt["outline"] = receipt["pagination"].get("outline") or before_info.get("outline") or []
    receipt["page_map"] = receipt["pagination"].get("page_map") or before_info.get("page_map") or {}
    if include_image_bytes:
        receipt["_image_bytes"] = side_by_side_png(project, proposal)
    else:
        receipt["side_by_side"] = str(write_side_by_side(project, proposal, output_dir))
    return receipt


def _write_new_asset(project: Project, proposal: dict[str, Any]) -> None:
    new_image = proposal.get("new_image")
    target_rel = proposal.get("new_asset_rel")
    if not new_image or not target_rel:
        return
    target = project.root / target_rel
    if target.is_file() and sha256_file(target) == new_image.get("sha256"):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + f".tmp-{os.getpid()}")
    try:
        temp.write_bytes(new_image["bytes"])
        os.replace(temp, target)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def _cleanup_upload(project: Project, proposal: dict[str, Any]) -> None:
    new_image = proposal.get("new_image") or {}
    upload = new_image.get("upload")
    if new_image.get("origin") != "upload" or not upload:
        return
    path = intake_path(project, upload)
    if path is not None and path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
    folder = intake_dir(project)
    try:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def _rebuild_recovery(project: Project, figure_id: str) -> dict[str, str]:
    return {
        "undo_command": f"python figure_assets.py {project.root} undo {figure_id} --confirm --json",
        "rebuild_command": f"python pdf_project.py quick-verify {project.root} --json",
        "message": (
            "The new binding is already saved, but the rebuilt draft failed verification and was not "
            "published. Undo the binding change with undo_command, or fix the image size/crop and run rebuild_command."
        ),
    }


def apply_proposal(project: Project, proposal: dict[str, Any], *, output_dir: Any = None,
                   annotation_id: str | None = None) -> dict[str, Any]:
    """Write the proposed revision atomically, rebuild the draft and report pagination."""
    before_info = _render_info(project)
    if proposal.get("review_reasons"):
        receipt = _base_receipt(project, proposal, dry_run=False, applied=False, status="needs_review")
        receipt["pagination"] = _pagination(proposal, before_info, None, verified=False)
        receipt["side_by_side"] = str(write_side_by_side(project, proposal, output_dir))
        receipt["pages"] = before_info.get("pages")
        receipt["labels"] = before_info.get("labels") or []
        receipt["outline"] = before_info.get("outline") or []
        receipt["page_map"] = before_info.get("page_map") or {}
        if annotation_id:
            receipt["annotation_id"] = annotation_id
        return receipt
    _write_new_asset(project, proposal)
    record = figures_module.read_record(project, strict=True)
    entries = [item for item in record.get("figures", []) if item.get("id") != proposal["figure_id"]]
    entries.append(proposal["proposed_binding"])
    figures_module.write_record(project, {"schema": figures_module.FIGURES_SCHEMA, "figures": entries})
    recovery = _rebuild_recovery(project, proposal["figure_id"])
    try:
        report = pipeline.quick_verify(project, with_preview=True)
    except PdfmError as exc:
        fail("figure_rebuild_failed",
             f"Figure '{proposal['figure_id']}' was written as revision {proposal['proposed_revision']} "
             f"but the draft rebuild failed: {exc.message}",
             hint=recovery["message"],
             exit_code=EXIT_CHECK_FAILED,
             details={"figure_id": proposal["figure_id"], "version": proposal["proposed_revision"],
                      "revision": proposal["proposed_revision"], "binding_written": True,
                      "status": "rebuild_failed", "cause": exc.code, "recovery": recovery})
    except Exception as exc:  # noqa: BLE001 - rebuild exceptions after binding write need recovery context
        fail("figure_rebuild_failed",
             f"Figure '{proposal['figure_id']}' was written as revision {proposal['proposed_revision']} "
             f"but the draft rebuild raised {type(exc).__name__}: {exc}",
             hint=recovery["message"],
             exit_code=EXIT_CHECK_FAILED,
             details={"figure_id": proposal["figure_id"], "version": proposal["proposed_revision"],
                      "revision": proposal["proposed_revision"], "binding_written": True,
                      "status": "rebuild_failed", "recovery": recovery})
    verified_ok = report.get("status") == "passed"
    verification = {
        "ok": verified_ok,
        "status": report.get("status"),
        "failed_step": report.get("failed_step"),
        "errors": list(report.get("errors") or [])[:10],
        "warnings_count": len(report.get("warnings") or []),
        "summary": report.get("summary"),
        "pdf": report.get("pdf"),
        "report": project.rel(project.report_path),
        "inputs": {key: (report.get("inputs") or {}).get(key)
                   for key in ("schema", "source", "render", "settings")}
        if isinstance(report.get("inputs"), dict) else None,
    }
    if not verified_ok:
        error_codes = [str(item.get("code")) for item in verification["errors"]
                       if isinstance(item, dict) and item.get("code")]
        error_info = {
            "code": "figure_rebuild_failed",
            "message": f"Binding revision {proposal['proposed_revision']} was written, but draft rebuild "
                       f"failed at step {verification.get('failed_step') or 'verify'}; pagination is unverified.",
            "hint": recovery["message"],
            "verification_codes": error_codes[:10],
        }
        receipt = _base_receipt(project, proposal, dry_run=False, applied=False, status="rebuild_failed")
        receipt["ok"] = False
        receipt["binding_written"] = True
        receipt["version"] = proposal["proposed_revision"]
        receipt["pagination"] = _pagination(proposal, before_info, None, verified=False, error=error_info)
        receipt["side_by_side"] = str(write_side_by_side(project, proposal, output_dir))
        receipt["pages"] = None
        receipt["labels"] = receipt["pagination"].get("labels") or []
        receipt["outline"] = receipt["pagination"].get("outline") or []
        receipt["page_map"] = {}
        receipt["verification"] = verification
        receipt["figure"] = None
        receipt["error"] = error_info
        receipt["hint"] = recovery["message"]
        receipt["recovery"] = recovery
        if annotation_id:
            receipt["annotation_id"] = annotation_id
        if receipt["side_by_side"]:
            receipt["evidence"] = {"side_by_side": receipt["side_by_side"]}
        return receipt
    _cleanup_upload(project, proposal)
    after_info = _render_info(project)
    pagination_verified = bool(verification.get("ok")) and after_info.get("pages") is not None
    receipt = _base_receipt(project, proposal, dry_run=False, applied=True, status="applied")
    receipt["binding_written"] = True
    receipt["version"] = proposal["proposed_revision"]
    receipt["pagination"] = _pagination(proposal, before_info, after_info, verified=pagination_verified)
    receipt["side_by_side"] = str(write_side_by_side(project, proposal, output_dir))
    receipt["pages"] = receipt["pagination"].get("after_pages")
    receipt["labels"] = receipt["pagination"].get("labels") or []
    receipt["outline"] = receipt["pagination"].get("outline") or []
    receipt["page_map"] = receipt["pagination"].get("page_map") or {}
    receipt["verification"] = verification
    manifest_figures = ((after_info.get("manifest") or {}).get("figures") or []) if isinstance(after_info.get("manifest"), dict) else []
    receipt["figure"] = next((item for item in manifest_figures
                              if isinstance(item, dict) and item.get("id") == proposal["figure_id"]), None)
    if annotation_id:
        receipt["annotation_id"] = annotation_id
    if receipt["side_by_side"]:
        receipt["evidence"] = {"side_by_side": receipt["side_by_side"]}
    return receipt


def preview_action(project: Project, figure_selector: Any, action: str, options: dict[str, Any],
                   *, request_id: str | None = None, output_dir: Any = None, verify_copy: bool = True,
                   include_image_bytes: bool = False) -> dict[str, Any]:
    proposal = build_proposal(project, figure_selector, action, options, request_id=request_id)
    return _preview_receipt(project, proposal, output_dir=output_dir, verify_copy=verify_copy,
                            include_image_bytes=include_image_bytes)


def run_action(project: Project, figure_selector: Any, action: str, options: dict[str, Any],
               *, request_id: str | None = None, dry_run: bool = False, output_dir: Any = None,
               verify_copy: bool = True, annotation_id: str | None = None) -> dict[str, Any]:
    proposal = build_proposal(project, figure_selector, action, options, request_id=request_id)
    if dry_run:
        return _preview_receipt(project, proposal, output_dir=output_dir, verify_copy=verify_copy)
    return apply_proposal(project, proposal, output_dir=output_dir, annotation_id=annotation_id)


# -- preview requests --------------------------------------------------------


def _find_request(project: Project, request_ref: Any) -> dict[str, Any] | None:
    text = str(request_ref or "").strip()
    try:
        items = annotation_store.summary(project).get("items") or []
    except Exception:  # noqa: BLE001
        items = []
    for item in items:
        if isinstance(item, dict) and (item.get("request_id") == text or item.get("id") == text):
            return item
    return None


def _applied_request_in_history(project: Project, request_id: str) -> dict[str, Any] | None:
    try:
        record = figures_module.read_record(project, strict=True)
    except PdfmError:
        return None
    for entry in record.get("figures", []):
        if not isinstance(entry, dict):
            continue
        if entry.get("request_id") == request_id:
            return entry
        for item in entry.get("history", []) if isinstance(entry.get("history"), list) else []:
            if isinstance(item, dict) and item.get("request_id") == request_id:
                return entry
    return None


def _already_applied(project: Project, request_id: str, item: dict[str, Any] | None = None,
                     entry: dict[str, Any] | None = None) -> dict[str, Any]:
    figure_id = (item or {}).get("figure_id") or (entry or {}).get("id")
    revision = int((entry or {}).get("revision") or (item or {}).get("expected_revision") or 0) or None
    return {
        "ok": True,
        "schema": ASSET_SCHEMA,
        "tool": TOOL,
        "figure_id": figure_id,
        "section": (item or {}).get("section") or (entry or {}).get("section"),
        "action": (item or {}).get("action"),
        "request_id": request_id,
        "dry_run": False,
        "applied": False,
        "binding_written": False,
        "status": "already_applied",
        "message": f"Request '{request_id}' was already applied; nothing changed.",
        "revision_before": revision,
        "revision_after": revision,
        "version": revision,
        "annotation_id": (item or {}).get("id"),
    }


def request_options(item: dict[str, Any], cli_options: dict[str, Any]) -> dict[str, Any]:
    if "no_lock" in item and not isinstance(item["no_lock"], bool):
        fail("figure_request_invalid", "Recorded figure request no_lock must be a boolean.",
             details={"no_lock": item.get("no_lock")})
    item_no_lock = item.get("no_lock", False)
    options: dict[str, Any] = {
        "section": item.get("section"),
        "upload": item.get("upload"),
        "candidate": item.get("candidate"),
        "fit": item.get("fit"),
        "focus": item.get("focus"),
        "aspect": item.get("aspect"),
        "caption": item.get("caption"),
        "alt": item.get("alt"),
        "attribution": item.get("attribution"),
        "license": item.get("license"),
        "vision": cli_options.get("vision"),
        "confirm": bool(cli_options.get("confirm")),
        "confirm_crop_loss": bool(cli_options.get("confirm_crop_loss")),
        "no_lock": True if cli_options.get("no_lock") else bool(item_no_lock),
        "file": None,
    }
    return options


def _validate_request_context(item: dict[str, Any], action: str) -> None:
    """Reject a stored request whose fields disagree with its recorded preview context."""
    request_id = item.get("request_id") or item.get("id")
    ctx = item.get("preview_context")
    if ctx is None and not item.get("preview_token"):
        return
    mismatches: list[str] = []
    if ctx is None:
        return
    if not isinstance(ctx, dict):
        fail("figure_request_invalid", f"Request '{request_id}' preview_context must be an object.",
             details={"reason": "preview_context_type", "request_id": request_id})
    if ctx.get("figure_id") != item.get("figure_id"):
        mismatches.append("figure_id")
    if ctx.get("action") != action:
        mismatches.append("action")
    if ctx.get("expected_revision") is not None and item.get("expected_revision") is not None \
            and ctx.get("expected_revision") != item.get("expected_revision"):
        mismatches.append("expected_revision")
    if ctx.get("draft_digest") and item.get("draft_digest") and ctx.get("draft_digest") != item.get("draft_digest"):
        mismatches.append("draft_digest")
    expected_params = ctx.get("parameters")
    if isinstance(expected_params, dict):
        actual_params = annotation_store.canonical_parameters(action, item)
        for key in sorted(set(expected_params) | set(actual_params)):
            if expected_params.get(key) != actual_params.get(key):
                mismatches.append(f"parameters.{key}")
    if mismatches:
        fail("figure_request_invalid",
             f"Request '{request_id}' fields do not match its recorded preview context: {', '.join(mismatches)}.",
             hint="Record a fresh request from a preview of the intended figure.",
             details={"reason": "preview_context_mismatch", "mismatches": mismatches,
                      "request_id": request_id})


def service_request(project: Project, request_ref: Any, options: dict[str, Any], *, dry_run: bool = False,
                    output_dir: Any = None, verify_copy: bool = True) -> dict[str, Any]:
    """Apply one recorded preview figure request at most once, rejecting stale requests."""
    text = str(request_ref or "").strip()
    if not text:
        fail("figure_request_not_found", "A request id is required.")
    item = _find_request(project, text)
    applied_entry = _applied_request_in_history(project, text)
    if applied_entry is not None:
        if item is not None and item.get("status") != "applied" and not dry_run:
            try:
                annotation_store.mark_applied(project, [str(item["id"])])
            except PdfmError:
                pass
        return _already_applied(project, text, item, applied_entry)
    if item is None:
        fail("figure_request_not_found", f"No preview figure request '{text}' was recorded.",
             hint="Run check_annotations.py <project> --json to list pending annotations.")
    if item.get("kind") != "figure" or not item.get("action"):
        fail("figure_request_invalid", f"Annotation '{text}' is not a figure request.")
    if item.get("status") == "applied":
        return _already_applied(project, item.get("request_id") or text, item)
    request_id = str(item.get("request_id") or item.get("id"))
    if _applied_request_in_history(project, request_id) is not None:
        if not dry_run:
            try:
                annotation_store.mark_applied(project, [str(item["id"])])
            except PdfmError:
                pass
        return _already_applied(project, request_id, item)
    figure_selector = item.get("figure_id")
    if not isinstance(figure_selector, str) or not figure_selector.strip():
        fail("figure_request_invalid", f"Annotation '{text}' has no figure id.")
    figure = _find_figure(project, figure_selector, section=item.get("section"))
    bindings = figures_module.load_bindings(project)
    existing = bindings.get(figure["id"])
    current_revision = int(existing.get("revision") or 0) if existing else 0
    expected_revision = item.get("expected_revision")
    if isinstance(expected_revision, int) and not isinstance(expected_revision, bool) \
            and expected_revision != current_revision:
        fail("figure_request_stale",
             f"Request '{request_id}' expected figure revision {expected_revision}, but the binding is at "
             f"revision {current_revision}.",
             hint="Reload the preview, inspect the current figure and record a fresh request.",
             details={"reason": "revision", "expected_revision": expected_revision,
                      "current_revision": current_revision, "figure_id": figure["id"]})
    expected_digest = item.get("draft_digest")
    current_digest = current_draft_digest(project)
    if isinstance(expected_digest, str) and expected_digest and expected_digest != current_digest:
        fail("figure_request_stale",
             f"Request '{request_id}' was recorded against a different draft digest.",
             hint="Reload the preview after the rebuild and record a fresh request.",
             details={"reason": "draft_digest", "expected_draft_digest": expected_digest,
                      "current_draft_digest": current_digest, "figure_id": figure["id"]})
    action = str(item.get("action") or "").strip().lower()
    if action not in ACTIONS:
        fail("figure_action_invalid", f"Request '{request_id}' has unknown action '{action}'.")
    if "no_lock" in item and not isinstance(item["no_lock"], bool):
        fail("figure_request_invalid", f"Request '{request_id}' no_lock must be a boolean.",
             details={"reason": "no_lock_type", "no_lock": item.get("no_lock")})
    _validate_request_context(item, action)
    request_opts = request_options(item, options)
    if action == "replace" and not request_opts.get("upload"):
        fail("figure_upload_missing", f"Request '{request_id}' has no uploaded file.",
             hint="Record the request again after uploading through the preview intake API.")
    proposal = build_proposal(project, figure["id"], action, request_opts, request_id=request_id)
    if dry_run:
        return _preview_receipt(project, proposal, output_dir=output_dir, verify_copy=verify_copy)
    receipt = apply_proposal(project, proposal, output_dir=output_dir, annotation_id=str(item.get("id")))
    if receipt.get("applied"):
        try:
            annotation_store.mark_applied(project, [str(item["id"])])
        except PdfmError:
            pass
    return receipt


# -- preview state for the server -------------------------------------------


def preview_figures(project: Project) -> list[dict[str, Any]]:
    """Return a safe, read-only figure listing for the preview page (never raises)."""
    try:
        records = _figure_records(project)
        bindings = figures_module.load_bindings(project)
        policy = figures_module.read_policy(project)
    except PdfmError:
        return []
    result: list[dict[str, Any]] = []
    for figure in records:
        entry = bindings.get(figure["id"])
        view = _figure_view(project, figure, entry, policy)
        alternatives: list[dict[str, Any]] = []
        try:
            plan = figures_module.normalize_plan(figure.get("plan") or {
                "intent": figure.get("intent"), "essential": figure.get("required"),
                "purpose": figure.get("purpose"), "claim": figure.get("caption"),
            })
            raw_alternatives = figure_match.local_alternatives(project, figure, plan, policy, limit=5)
            for alt in raw_alternatives:
                alternatives.append({
                    "id": alt.get("id"), "kind": alt.get("kind"), "source": alt.get("source"),
                    "caption": alt.get("caption"), "alt": alt.get("alt"),
                    "width": alt.get("width"), "height": alt.get("height"),
                    "aspect": alt.get("aspect"), "scores": alt.get("scores"),
                    "reason": alt.get("reason"), "flags": alt.get("flags"),
                })
        except PdfmError:
            alternatives = []
        result.append({
            "id": view.get("id"), "section": view.get("section"), "ordinal": view.get("ordinal"),
            "purpose": view.get("purpose"), "intent": view.get("intent"), "required": view.get("required"),
            "caption": view.get("caption"), "alt": view.get("alt"),
            "asset": view.get("asset"), "asset_exists": view.get("asset_exists"),
            "revision": view.get("revision"), "locked": view.get("locked"),
            "fit": view.get("fit"), "focus": view.get("focus"), "aspect": view.get("aspect"),
            "source": view.get("source"), "attribution": view.get("attribution"),
            "effective_dpi": view.get("effective_dpi"),
            "width": view.get("width"), "height": view.get("height"),
            "page": view.get("page"), "bounds": view.get("bounds"),
            "needs_replacement": view.get("needs_replacement"),
            "alternatives": alternatives,
        })
    return result


# -- CLI ---------------------------------------------------------------------


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")


def _add_common_mutation(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", action="store_true",
                        help="Compare and verify a temporary copy without altering the project")
    parser.add_argument("--no-verify-copy", action="store_true",
                        help="Skip verifying the temporary copy during a dry run")
    parser.add_argument("--output", metavar="DIR", help="Directory for the side-by-side comparison PNG")
    _add_json(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Replace, crop, lock and undo figure bindings for a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="List figures, bindings, locked replacements needed and pending requests")
    _add_json(p)

    p = sub.add_parser("show", help="Show one figure, its binding, values and alternatives")
    p.add_argument("figure", help="Figure id, or section/id")
    _add_json(p)

    p = sub.add_parser("pending", help="List pending preview figure requests")
    _add_json(p)

    for name in ("replace", "candidate", "crop", "lock", "unlock", "undo"):
        p = sub.add_parser(name, help=f"{name.title()} one figure binding")
        p.add_argument("figure", help="Figure id, or section/id")
        if name == "replace":
            p.add_argument("--file", help="Local image path supplied through the agent")
            p.add_argument("--upload", help="Server-assigned upload id from the preview intake")
        if name == "candidate":
            p.add_argument("--candidate", help="Local candidate id from show --json")
        if name in ("replace", "candidate", "crop"):
            p.add_argument("--fit", help="contain (default) or cover (decorative images)")
            p.add_argument("--focus", help="Focal point as X,Y in [0, 1], e.g. 0.25,0.75")
            p.add_argument("--aspect", help="Crop box aspect: 3:2, a positive number or [w, h]")
        if name in ("replace", "candidate"):
            p.add_argument("--caption", help="Replacement caption override")
            p.add_argument("--alt", help="Replacement alternative text")
            p.add_argument("--attribution", help="Replacement credit/attribution")
            p.add_argument("--license", help="Replacement license text")
        if name in ("replace", "candidate"):
            p.add_argument("--vision-response", metavar="FILE",
                           help="Host vision response JSON (same shape as match-figures)")
            p.add_argument("--confirm", action="store_true",
                           help="Explicit human confirmation of the replacement/caption")
        p.add_argument("--confirm-crop-loss", action="store_true",
                       help="Explicit human confirmation of cropping an evidence figure")
        p.add_argument("--no-lock", action="store_true", help="Do not lock the manual choice")
        _add_common_mutation(p)

    p = sub.add_parser("request", help="Apply one recorded preview figure request at most once")
    p.add_argument("request_id", help="Request id or annotation id from the preview")
    p.add_argument("--vision-response", metavar="FILE",
                   help="Host vision response JSON (same shape as match-figures)")
    p.add_argument("--confirm", action="store_true",
                   help="Explicit human confirmation of the replacement/caption")
    p.add_argument("--confirm-crop-loss", action="store_true",
                   help="Explicit human confirmation of cropping an evidence figure")
    p.add_argument("--no-lock", action="store_true", help="Do not lock the manual choice")
    _add_common_mutation(p)
    return parser


def _human_summary(payload: dict[str, Any]) -> str:
    status = payload.get("status")
    figure_id = payload.get("figure_id") or "-"
    lines = [f"Figure {figure_id}: {status} (action {payload.get('action') or '-'}, "
             f"revision {payload.get('revision_before')} -> {payload.get('revision_after')})"]
    if payload.get("message"):
        lines.append(payload["message"])
    if payload.get("request_id"):
        lines.append(f"Request: {payload['request_id']}")
    comparison = payload.get("comparison")
    if isinstance(comparison, dict):
        changes = comparison.get("changes") or {}
        for key in ("asset", "caption", "alt", "attribution"):
            item = changes.get(key) or {}
            if item.get("changed"):
                lines.append(f"  {key}: {item.get('from')!r} -> {item.get('to')!r}")
        res = changes.get("effective_resolution") or {}
        if res.get("changed") or res.get("below_min"):
            lines.append(f"  effective resolution: {res.get('from_dpi')} dpi -> {res.get('to_dpi')} dpi "
                         f"(min {res.get('min_dpi')})")
    pagination = payload.get("pagination") or {}
    if pagination:
        if pagination.get("verified"):
            lines.append(f"  pages: {pagination.get('before_pages')} -> {pagination.get('after_pages')}; "
                         f"changed {pagination.get('changed_pages')}; affected {pagination.get('affected_pages')}")
        else:
            lines.append(f"  pages: unverified (before {pagination.get('before_pages')}; pagination not verified)")
    if payload.get("hint"):
        lines.append(f"  hint: {payload['hint']}")
    if payload.get("side_by_side"):
        lines.append(f"  side-by-side: {payload['side_by_side']}")
    for reason in payload.get("review_reasons") or []:
        lines.append(f"  needs review: {reason.get('code')}: {reason.get('message')}")
    for warning in payload.get("warnings") or []:
        lines.append(f"  warning: {warning.get('code')}: {warning.get('message')}")
    if payload.get("locked_missing"):
        for item in payload["locked_missing"]:
            lines.append(f"  replacement required: {item.get('figure_id')} ({item.get('asset')})")
    if payload.get("verification"):
        verification = payload["verification"]
        lines.append(f"  verification: {verification.get('status')}")
        if verification.get("error"):
            lines.append(f"  verification error: {verification['error'].get('code')}: "
                         f"{verification['error'].get('message')}")
    return "\n".join(lines)


def main() -> int:
    args = build_parser().parse_args()
    project = project_module.load(args.project)
    command = args.command
    if command == "list":
        payload = {"ok": True, **list_figures(project)}
        project.record(TOOL, sys.argv[1:], {"command": "list", "figures": len(payload["figures"]),
                                            "locked_missing": len(payload["locked_missing"])})
        emit(payload, args.json, human="\n".join(
            [f"Figures: {len(payload['figures'])}  locked needing replacement: "
             f"{len(payload['locked_missing'])}  pending requests: {len(payload['pending_requests'])}"] + [
                f"{item['section']}/{item['id']}: rev {item['revision']} {item['status']} "
                f"asset={item['asset']} locked={item['locked']} "
                f"needs_replacement={item['needs_replacement']}"
                for item in payload["figures"]
            ]))
        return 0
    if command == "show":
        payload = {"ok": True, **show_figure(project, args.figure)}
        project.record(TOOL, sys.argv[1:], {"command": "show", "figure_id": payload["figure"].get("id")})
        figure_view = payload["figure"]
        emit(payload, args.json, human="\n".join([
            f"{figure_view.get('section')}/{figure_view.get('id')}: rev {figure_view.get('revision')} "
            f"{figure_view.get('status')} asset={figure_view.get('asset')} locked={figure_view.get('locked')} "
            f"fit={figure_view.get('fit')} focus={figure_view.get('focus')} aspect={figure_view.get('aspect')} "
            f"effective_dpi={figure_view.get('effective_dpi')}",
            f"Alternatives: {len(payload.get('alternatives') or [])}  "
            f"pending requests: {len(payload.get('pending_requests') or [])}",
        ]))
        return 0
    if command == "pending":
        pending = _pending_requests(project)
        payload = {"ok": True, "pending": pending, "total": len(pending)}
        project.record(TOOL, sys.argv[1:], {"command": "pending", "pending": len(pending)})
        emit(payload, args.json, human="\n".join(
            f"{item.get('request_id')} {item.get('action')} {item.get('figure_id')} (annotation {item.get('id')})"
            for item in pending) or "No pending figure requests.")
        return 0
    options = {
        "file": getattr(args, "file", None),
        "upload": getattr(args, "upload", None),
        "candidate": getattr(args, "candidate", None),
        "fit": getattr(args, "fit", None),
        "focus": getattr(args, "focus", None),
        "aspect": getattr(args, "aspect", None),
        "caption": getattr(args, "caption", None),
        "alt": getattr(args, "alt", None),
        "attribution": getattr(args, "attribution", None),
        "license": getattr(args, "license", None),
        "no_lock": bool(getattr(args, "no_lock", False)),
        "confirm": bool(getattr(args, "confirm", False)),
        "confirm_crop_loss": bool(getattr(args, "confirm_crop_loss", False)),
        "vision": _read_vision(getattr(args, "vision_response", None)),
    }
    if command == "request":
        payload = service_request(project, args.request_id, options, dry_run=bool(args.dry_run),
                                  output_dir=args.output, verify_copy=not bool(args.no_verify_copy))
    else:
        payload = run_action(project, args.figure, command, options, dry_run=bool(args.dry_run),
                             output_dir=args.output, verify_copy=not bool(args.no_verify_copy))
    if not args.dry_run:
        project.record(TOOL, sys.argv[1:], {
            "command": command,
            "figure_id": payload.get("figure_id"),
            "action": payload.get("action") or command,
            "status": payload.get("status"),
            "applied": bool(payload.get("applied")),
            "request_id": payload.get("request_id"),
        })
    emit(payload, args.json, human=_human_summary(payload))
    if payload.get("ok") is False:
        return EXIT_CHECK_FAILED
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
