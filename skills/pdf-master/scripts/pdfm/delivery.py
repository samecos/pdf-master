# -*- coding: utf-8 -*-
"""Delivery plans: format, protection and watermark per named output.

A delivery plan names one or more outputs. Each output chooses a format
(``searchable-pdf``, ``image-pdf`` or ``page-images``), an optional watermark
and, for PDF formats, an optional protection mode. The release sequence is:

1. validate the plan and the environment credentials (before writing a file);
2. verify one private staged draft per distinct watermark (including the
   unmarked choice) from a snapshot of the project's current revision;
3. derive each output in a private staging directory (formats sharing a
   watermark reuse that draft; the watermark is stamped once before
   rasterization);
4. encrypt selected PDFs with AES-256;
5. reopen and validate every derived file separately from the native checks;
6. commit one unique batch directory under ``exports/batches/``.

A failure at any step leaves no batch and removes the staging directory.
Passwords are read only from the environment and never enter receipts, logs,
review records, file names or error messages. ``review=True`` writes per-watermark
previews under ``validation/delivery-preview/<watermark-key>/`` (never touching
``validation/preview/``) and records a review confirmation in
``validation/delivery-review.json`` bound to the input and normalized plan
digests; a later non-review delivery with a mismatched digest fails with
``review_stale`` without creating a batch. Direct delivery when no review record
exists is unchanged.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import fitz

from . import pipeline, postprocess, preview
from .errors import EXIT_CHECK_FAILED, fail
from .project import Project, load as load_project, snapshot

PLAN_SCHEMA = "pdf-master-delivery-plan/1"
BATCH_SCHEMA = "pdf-master-delivery-batch/1"
REVIEW_SCHEMA = "pdf-master-delivery-review/1"
REVIEW_RECORD_SCHEMA = "pdf-master-delivery-review-record/1"
REVIEW_RECORD_NAME = "delivery-review.json"
PREVIEW_DIR_NAME = "delivery-preview"
FORMATS = ("searchable-pdf", "image-pdf", "page-images")
PDF_FORMATS = ("searchable-pdf", "image-pdf")
DPI_PRESETS = (150, 300)
DEFAULT_DPI = 150
DEFAULT_PERMISSIONS = ["print", "accessibility"]
PROTECTION_MODES = ("open-password", "owner-only")
PLAN_KEYS = {"schema", "outputs", "confidential"}
OUTPUT_KEYS = {"name", "format", "watermark", "protection", "dpi"}
PROTECTION_KEYS = {"mode", "permissions"}
RECEIPT_NAME = "delivery.json"
MAX_NAME_LENGTH = 120

LOCAL_NOTICE = (
    "Local project files (content/, assets/, theme/, build/ and validation/) remain readable on this "
    "machine; this batch contains only the delivered files."
)
OWNER_ONLY_WARNING = (
    "No open password is set: the file opens without a password, but editing and extraction follow the "
    "permission flags. Use protection mode 'open-password' to require a password to open."
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def default_plan(project: Project) -> dict[str, Any]:
    """Return the Quick default: one searchable PDF without a password or watermark."""
    return {
        "schema": PLAN_SCHEMA,
        "confidential": False,
        "outputs": [{"name": f"{project.slug}-read.pdf", "format": "searchable-pdf", "watermark": None}],
    }


def load_plan(path: Path) -> dict[str, Any]:
    """Read a delivery plan JSON file."""
    if not path.is_file():
        fail("delivery_plan_missing", f"Delivery plan file does not exist: {path}",
             hint="Pass --plan with a JSON plan file, or --deliver for the Quick default.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail("delivery_plan_invalid", f"Delivery plan is not valid JSON: {exc}",
             hint="Fix the JSON syntax and retry.")


def _plan_invalid(message: str, details: dict[str, Any] | None = None) -> None:
    fail("delivery_plan_invalid", message,
         hint="See skills/pdf-master/scripts/README.md for the delivery plan schema.", details=details)


def _output_invalid(message: str, details: dict[str, Any] | None = None) -> None:
    fail("delivery_output_invalid", message,
         hint="Each output needs a unique safe file name and a supported format.", details=details)


def _option_invalid(message: str, details: dict[str, Any] | None = None) -> None:
    fail("delivery_option_invalid", message, details=details)


def _normalize_name(name: Any, fmt: str) -> str:
    if not isinstance(name, str) or not name or name != name.strip():
        _output_invalid("Output names must be non-empty strings without surrounding whitespace.")
    if (name in (".", "..") or "/" in name or "\\" in name or ":" in name
            or any(ord(ch) < 32 for ch in name) or name.endswith((".", " "))):
        _output_invalid(f"Output name '{name}' must be a plain file name without a path.")
    if len(name) > MAX_NAME_LENGTH:
        _output_invalid(f"Output name '{name}' is longer than {MAX_NAME_LENGTH} characters.")
    if name.lower() == RECEIPT_NAME.lower():
        _output_invalid(f"Output name '{name}' is reserved for the batch receipt.")
    expected = ".zip" if fmt == "page-images" else ".pdf"
    if not name.lower().endswith(expected):
        _output_invalid(f"Output '{name}' needs a {expected} extension for format '{fmt}'.")
    return name


def _normalize_protection(raw: Any, fmt: str, name: str) -> dict[str, Any] | None:
    if raw is None:
        return None
    if fmt not in PDF_FORMATS:
        _option_invalid(f"Output '{name}': protection applies only to PDF formats; remove it from a "
                        f"page-images output.", {"output": name, "format": fmt})
    if not isinstance(raw, dict):
        _option_invalid(f"Output '{name}': protection must be an object or null.", {"output": name})
    unknown = sorted(set(raw) - PROTECTION_KEYS)
    if unknown:
        _option_invalid(f"Output '{name}': unknown protection option(s): {', '.join(unknown)}.",
                        {"output": name, "unknown": unknown})
    mode = raw.get("mode")
    if mode not in PROTECTION_MODES:
        _option_invalid(
            f"Output '{name}': protection.mode must be one of {', '.join(PROTECTION_MODES)}.",
            {"output": name, "mode": mode},
        )
    raw_permissions = raw.get("permissions", DEFAULT_PERMISSIONS)
    if not isinstance(raw_permissions, list) or not raw_permissions:
        _option_invalid(f"Output '{name}': protection.permissions must be a non-empty list.", {"output": name})
    permissions: list[str] = []
    for item in raw_permissions:
        if not isinstance(item, str) or not item.strip():
            _option_invalid(f"Output '{name}': each permission must be a non-empty string.", {"output": name})
        permission = item.strip().lower()
        if permission not in postprocess.PERMISSIONS:
            fail("unknown_permission", f"Unknown PDF permission '{permission}'.",
                 hint="Allowed: " + ", ".join(sorted(postprocess.PERMISSIONS)),
                 details={"output": name, "permission": permission})
        if permission not in permissions:
            permissions.append(permission)
    return {"mode": mode, "permissions": permissions}


def normalize_plan(raw: Any) -> dict[str, Any]:
    """Validate a delivery plan and fill defaults. Never writes anything."""
    if not isinstance(raw, dict):
        _plan_invalid("A delivery plan must be a JSON object.")
    unknown = sorted(set(raw) - PLAN_KEYS)
    if unknown:
        _plan_invalid(f"Unknown delivery plan field(s): {', '.join(unknown)}.", {"unknown": unknown})
    if raw.get("schema") != PLAN_SCHEMA:
        _plan_invalid(f"Delivery plan schema must be '{PLAN_SCHEMA}'.", {"schema": raw.get("schema")})
    confidential = raw.get("confidential", False)
    if not isinstance(confidential, bool):
        _plan_invalid("Plan field 'confidential' must be true or false.")
    raw_outputs = raw.get("outputs")
    if not isinstance(raw_outputs, list) or not raw_outputs:
        _plan_invalid("A delivery plan needs a non-empty 'outputs' list.")
    outputs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_outputs):
        if not isinstance(item, dict):
            _output_invalid(f"Output #{index + 1} must be an object.")
        unknown = sorted(set(item) - OUTPUT_KEYS)
        if unknown:
            _option_invalid(f"Output #{index + 1} has unknown field(s): {', '.join(unknown)}.",
                            {"index": index, "unknown": unknown})
        fmt = item.get("format")
        if fmt not in FORMATS:
            _output_invalid(f"Output #{index + 1}: format must be one of {', '.join(FORMATS)}.",
                            {"index": index, "format": fmt})
        name = _normalize_name(item.get("name"), fmt)
        if name.lower() in seen:
            _output_invalid(f"Duplicate output name '{name}'.", {"name": name})
        seen.add(name.lower())
        watermark = item.get("watermark")
        if watermark is not None:
            if not isinstance(watermark, str) or not watermark.strip():
                _option_invalid(f"Output '{name}': watermark must be a non-empty string or null.",
                                {"output": name})
            if len(watermark) > 200:
                _option_invalid(f"Output '{name}': watermark is longer than 200 characters.",
                                {"output": name})
        if fmt == "searchable-pdf":
            if "dpi" in item and item.get("dpi") is not None:
                _option_invalid(
                    f"Output '{name}': dpi applies only to image-pdf and page-images; a searchable PDF keeps "
                    "the verified draft resolution.", {"output": name, "format": fmt})
            dpi = None
        else:
            dpi = item.get("dpi", DEFAULT_DPI)
            if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi not in DPI_PRESETS:
                _option_invalid(
                    f"Output '{name}': dpi must be one of {', '.join(str(v) for v in DPI_PRESETS)}.",
                    {"output": name, "dpi": dpi})
        protection = _normalize_protection(item.get("protection"), fmt, name)
        outputs.append({"name": name, "format": fmt, "watermark": watermark, "dpi": dpi,
                        "protection": protection})

    if confidential:
        rejected = []
        for output in outputs:
            mode = output["protection"]["mode"] if output["protection"] else None
            if output["format"] not in PDF_FORMATS or mode != "open-password":
                rejected.append({"name": output["name"], "format": output["format"],
                                 "protection_mode": mode})
        if rejected:
            fail(
                "confidential_delivery_rejected",
                "Confidential delivery admits only PDFs verified to require an open password; rejected: "
                + ", ".join(item["name"] for item in rejected) + ".",
                hint="Use format searchable-pdf or image-pdf with protection mode 'open-password' for every "
                     "output, or drop the confidential flag.",
                details={"rejected": rejected},
            )

    requires_owner = any(output["protection"] for output in outputs)
    requires_user = any(output["protection"] and output["protection"]["mode"] == "open-password"
                        for output in outputs)
    if requires_owner:
        # Refuse an incomplete credential choice before writing any output.
        pipeline.encryption_passwords(require_user=requires_user)
    return {"schema": PLAN_SCHEMA, "confidential": confidential, "outputs": outputs}


def _distinct_watermarks(outputs: list[dict[str, Any]]) -> list[str | None]:
    seen: list[str | None] = []
    for output in outputs:
        if output["watermark"] not in seen:
            seen.append(output["watermark"])
    return seen


def _staging_root(project: Project) -> Path:
    parent = project.build / "delivery-staging"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = parent / f"{stamp}-{os.getpid()}"
    index = 2
    while root.exists():
        root = parent / f"{stamp}-{os.getpid()}-{index}"
        index += 1
    return root


def _cleanup_staging(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)
    parent = root.parent
    try:
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


def _check_live_unchanged(project: Project, live_before: dict[str, Any], *, during: bool) -> None:
    current = pipeline._current_inputs(project)
    if current is not None and current["source"] == live_before["source"]:
        return
    changed = pipeline._changed_paths(live_before["files"], current, project)
    details = {"changed": changed[:50], "changed_total": len(changed)}
    if during:
        fail("inputs_changed_during_build", "Project inputs changed while the delivery was being prepared.",
             hint="Nothing was published. Re-run the delivery once the project is stable.", details=details)
    details["next"] = "quick-verify"
    fail("inputs_stale", "Project inputs changed after the last verification.",
         hint="Re-run the delivery once the project is stable.", details=details)


def _verify_variant(project: Project, live: dict[str, Any], watermark: str | None,
                    staging_root: Path) -> dict[str, Any]:
    """Render and verify one staged draft for a distinct watermark choice."""
    settings = pipeline.render_settings(watermark)
    bound = pipeline.bind_inputs(live, settings)
    digest = bound["render"].split(":", 1)[-1][:12]
    variant_root = staging_root / "variants" / digest
    index = 2
    while variant_root.exists():
        variant_root = staging_root / "variants" / f"{digest}-{index}"
        index += 1
    staged_root = variant_root / "project"
    snapshot(project, target=staged_root)
    staged = load_project(staged_root)
    report = pipeline.quick_verify(staged, with_preview=False, watermark=watermark)
    if report.get("status") != "passed":
        errors = [{"code": item.get("code"), "message": item.get("message")}
                  for item in (report.get("errors") or [])[:10]]
        label = f" with watermark '{watermark}'" if watermark else " without a watermark"
        fail(
            "delivery_verify_failed",
            f"Draft verification failed{label} ({len(report.get('errors') or [])} error(s)).",
            hint="Resolve the reported issues and run the delivery again; nothing was published.",
            exit_code=EXIT_CHECK_FAILED,
            details={"watermark": watermark, "failed_step": report.get("failed_step"), "errors": errors},
        )
    record = report.get("inputs")
    if not (isinstance(record, dict) and record.get("source") == live["source"]
            and record.get("render") == bound["render"]):
        fail("inputs_unverified", "The staged draft was not verified against the live project revision.",
             hint="Re-run the delivery once the project is stable.")
    draft = staged.build / "draft.pdf"
    if not draft.is_file():
        fail("draft_missing", "The staged verification produced no draft.")
    render = pipeline.load_render(staged)
    return {
        "watermark": watermark,
        "settings": settings,
        "inputs": bound,
        "variant_dir": variant_root,
        "draft": draft,
        "draft_sha256": pipeline.sha256(draft),
        "pages": int((report.get("pdf") or {}).get("pages") or render["pages"]),
        "labels": render.get("labels") or [],
        "report": staged.report_path,
    }


def _page_pixels(rect: Any, dpi: int) -> tuple[int, int]:
    return (math.ceil(rect.width * dpi / 72.0), math.ceil(rect.height * dpi / 72.0))


def _estimate_bytes(output: dict[str, Any], variant: dict[str, Any]) -> int:
    """Return an approximate output size before generation (checked against actual bytes later)."""
    if output["format"] == "searchable-pdf":
        return variant["draft"].stat().st_size
    dpi = int(output["dpi"])
    with fitz.open(variant["draft"]) as doc:
        pixels = sum(_page_pixels(page.rect, dpi)[0] * _page_pixels(page.rect, dpi)[1] for page in doc)
        pages = doc.page_count
    factor = 0.12 if output["format"] == "image-pdf" else 0.15
    overhead = pages * (4096 if output["format"] == "image-pdf" else 512)
    return int(pixels * factor) + overhead


def _zip_name(page_number: int, pages: int) -> str:
    width = max(3, len(str(pages)))
    return f"page-{page_number:0{width}d}.png"


def _build_image_pdf(source: Path, target: Path, dpi: int) -> dict[str, Any]:
    """Render every verified page onto a new page of equal physical size; no text layer."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open(source) as doc:
        metadata = doc.metadata or {}
        out = fitz.open()
        try:
            for page in doc:
                rect = page.rect
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                new_page = out.new_page(width=rect.width, height=rect.height)
                new_page.insert_image(new_page.rect, stream=pix.tobytes("png"))
            out.set_metadata({
                "title": metadata.get("title") or "",
                "author": metadata.get("author") or "",
                "subject": metadata.get("subject") or "",
                "keywords": metadata.get("keywords") or "",
                "creator": metadata.get("creator") or "pdf-master",
                "producer": f"pdf-master image-only (PyMuPDF {fitz.VersionBind})",
            })
            out.save(str(target), garbage=4, deflate=True)
            pages = out.page_count
        finally:
            out.close()
    return {"dpi": dpi, "pages": pages}


def _build_page_images(source: Path, target: Path, dpi: int) -> dict[str, Any]:
    """Package one zero-padded PNG per verified page into a ZIP."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open(source) as doc:
        pages = doc.page_count
        names = [_zip_name(number, pages) for number in range(1, pages + 1)]
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for page_number, page in enumerate(doc, start=1):
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                archive.writestr(_zip_name(page_number, pages), pix.tobytes("png"))
    return {"dpi": dpi, "pages": pages, "entries": names}


def _build_output(output: dict[str, Any], variant: dict[str, Any], export_dir: Path,
                  intermediate_dir: Path) -> Path:
    """Write one derived file into the staging export directory."""
    target = export_dir / output["name"]
    fmt = output["format"]
    protection = output["protection"]
    require_user = bool(protection and protection["mode"] == "open-password")
    owner_pw: str | None = None
    user_pw: str | None = None
    if protection:
        owner_pw, user_pw = pipeline.encryption_passwords(require_user=require_user)
        if not require_user:
            # owner-only always has an empty open password, never an ambient user password.
            user_pw = ""
    if fmt == "searchable-pdf":
        if protection:
            pipeline.encrypt_pdf(variant["draft"], target, permissions=protection["permissions"],
                                 require_user=require_user, owner_pw=owner_pw, user_pw=user_pw)
        else:
            shutil.copy2(variant["draft"], target)
        return target
    if fmt == "image-pdf":
        working = target if not protection else intermediate_dir / output["name"]
        _build_image_pdf(variant["draft"], working, int(output["dpi"]))
        if protection:
            pipeline.encrypt_pdf(working, target, permissions=protection["permissions"],
                                 require_user=require_user, owner_pw=owner_pw, user_pw=user_pw)
        return target
    _build_page_images(variant["draft"], target, int(output["dpi"]))
    return target


def _require(condition: bool, name: str, check: str, message: str, *, page: int | None = None) -> None:
    if condition:
        return
    details: dict[str, Any] = {"output": name, "check": check}
    if page is not None:
        details["page"] = page
    fail("derived_output_invalid", f"Derived output '{name}' failed verification: {message}",
         hint="Nothing was published; the staged batch was discarded.", exit_code=EXIT_CHECK_FAILED,
         details=details)


def _trailer_encrypted(doc: Any) -> bool:
    """True when the trailer carries /Encrypt.

    PyMuPDF reports ``is_encrypted`` as False for owner-only encryption (empty
    user password) even though the file is still encrypted.
    """
    try:
        kind, value = doc.xref_get_key(-1, "Encrypt")
        if kind not in ("null", "") and value not in ("null", ""):
            return True
    except Exception:  # noqa: BLE001 - malformed trailer
        pass
    return bool(getattr(doc, "is_encrypted", False))


def _protection_receipt(protection: dict[str, Any] | None) -> dict[str, Any] | None:
    if not protection:
        return None
    mode = protection["mode"]
    return {
        "mode": mode,
        "permissions": list(protection["permissions"]),
        "owner_password_set": True,
        "user_password_set": mode == "open-password",
        "needs_open_password": mode == "open-password",
        "warning": OWNER_ONLY_WARNING if mode == "owner-only" else None,
    }


def _verify_protected_pdf(path: Path, protection: dict[str, Any] | None, name: str,
                          checks: list[str]) -> tuple[Any, dict[str, Any] | None]:
    """Reopen a PDF, verify its protection contract and return an authenticated handle."""
    if not protection:
        doc = fitz.open(path)
        if _trailer_encrypted(doc):
            doc.close()
            _require(False, name, "unencrypted", "Unprotected output is unexpectedly encrypted.")
        checks.append("unencrypted")
        return doc, None

    owner = os.environ.get("PDF_MASTER_OWNER_PASSWORD") or ""
    user = os.environ.get("PDF_MASTER_USER_PASSWORD") or ""
    mode = protection["mode"]
    probe = fitz.open(path)
    try:
        encrypted = _trailer_encrypted(probe)
        needs_open = bool(probe.needs_pass)
        without_password_blocked = False
        if needs_open:
            try:
                _ = probe[0].rect
            except Exception:  # noqa: BLE001 - expected for an open-password PDF
                without_password_blocked = True
        else:
            try:
                _ = probe[0].rect
                without_password_blocked = False
            except Exception:  # noqa: BLE001 - unexpected
                without_password_blocked = True
    finally:
        probe.close()
    _require(encrypted, name, "encryption", "The PDF carries no /Encrypt trailer.")
    checks.append("encrypted")
    if mode == "open-password":
        _require(needs_open, name, "open_password",
                 "The PDF opens without a password; an open password was required.")
        _require(without_password_blocked, name, "open_password",
                 "Page content is readable without the open password.")
        checks.append("open_password")
        wrong = fitz.open(path)
        try:
            rejected = wrong.authenticate("pdf-master-wrong-password-probe") == 0
        finally:
            wrong.close()
        _require(rejected, name, "wrong_password", "An incorrect password was accepted.")
        checks.append("wrong_password")
        user_probe = fitz.open(path)
        try:
            user_ok = user_probe.authenticate(user) > 0
        finally:
            user_probe.close()
        _require(user_ok, name, "user_password", "The configured user password does not open the PDF.")
        owner_probe = fitz.open(path)
        try:
            owner_ok = owner_probe.authenticate(owner) > 0
        finally:
            owner_probe.close()
        _require(owner_ok, name, "owner_password", "The configured owner password does not open the PDF.")
        checks.extend(["user_password", "owner_password"])
        doc = fitz.open(path)
        _require(bool(doc.needs_pass) and doc.authenticate(user) > 0, name, "reopen",
                 "The PDF could not be reopened with its user password.")
        checks.append("reopen")
    else:
        _require(not needs_open, name, "owner_only_open",
                 "An owner-only PDF unexpectedly requires an open password.")
        doc = fitz.open(path)
        owner_probe = fitz.open(path)
        try:
            owner_ok = owner_probe.authenticate(owner) > 0
        finally:
            owner_probe.close()
        _require(owner_ok, name, "owner_password", "The configured owner password does not open the PDF.")
        checks.extend(["owner_only_open", "owner_password"])

    permissions = int(doc.permissions)
    for permission in postprocess.PERMISSIONS:
        granted = bool(permissions & pipeline.permission_flags([permission]))
        expected = permission in protection["permissions"]
        if granted != expected:
            doc.close()
            _require(False, name, "permissions",
                     f"Permission '{permission}' is {'granted' if granted else 'not granted'} but was "
                     f"expected to be {'granted' if expected else 'not granted'}.")
    checks.append("permissions")
    return doc, _protection_receipt(protection)


def _verify_searchable(doc: Any, source_path: Path, name: str, checks: list[str]) -> None:
    with fitz.open(source_path) as source:
        _require(doc.page_count == source.page_count, name, "page_count",
                 f"Expected {source.page_count} pages, found {doc.page_count}.")
        checks.append("page_count")
        for index in range(source.page_count):
            page = doc[index]
            original = source[index]
            _require(abs(page.rect.width - original.rect.width) <= 0.5
                     and abs(page.rect.height - original.rect.height) <= 0.5,
                     name, "geometry", "Page size differs from the verified draft.", page=index + 1)
            _require(page.get_text() == original.get_text(), name, "text",
                     "Extractable text differs from the verified draft.", page=index + 1)
        checks.extend(["geometry", "text"])
        _require(any(page.get_text().strip() for page in doc), name, "searchable",
                 "No searchable text was extracted.")
        checks.append("searchable")
        _require(doc.get_toc() == source.get_toc(), name, "outline",
                 "Bookmark outline differs from the verified draft.")
        checks.append("outline")
        _require(doc.get_page_labels() == source.get_page_labels(), name, "page_labels",
                 "Page labels differ from the verified draft.")
        checks.append("page_labels")
        links_now = sum(len(page.get_links()) for page in doc)
        links_src = sum(len(page.get_links()) for page in source)
        _require(links_now == links_src, name, "links",
                 f"Link count differs from the verified draft ({links_now} vs {links_src}).")
        checks.append("links")
        source_catalog = source.pdf_catalog()
        derived_catalog = doc.pdf_catalog()
        source_tagged = source.xref_get_key(source_catalog, "StructTreeRoot")
        if source_tagged[0] != "null":
            derived_tagged = doc.xref_get_key(derived_catalog, "StructTreeRoot")
            _require(derived_tagged[0] != "null", name, "tagged",
                     "The structure tree was lost while deriving the searchable PDF.")
            checks.append("tagged")
        source_lang = source.xref_get_key(source_catalog, "Lang")
        if source_lang[0] != "null":
            derived_lang = doc.xref_get_key(derived_catalog, "Lang")
            _require(derived_lang == source_lang, name, "lang",
                     f"Document language differs from the verified draft ({source_lang[1]!r}).")
            checks.append("lang")
        not_embedded = [font[3] for page in doc for font in page.get_fonts(full=True)
                        if font[1] == "n/a" and font[2] != "Type3"]
        _require(not not_embedded, name, "fonts", "Derived PDF has a font that is not embedded.")
        checks.append("fonts")


def _verify_image_pdf(doc: Any, source_path: Path, dpi: int, name: str, checks: list[str]) -> None:
    with fitz.open(source_path) as source:
        _require(doc.page_count == source.page_count, name, "page_count",
                 f"Expected {source.page_count} pages, found {doc.page_count}.")
        checks.append("page_count")
        for index in range(source.page_count):
            number = index + 1
            page = doc[index]
            original = source[index]
            _require(abs(page.rect.width - original.rect.width) <= 0.1
                     and abs(page.rect.height - original.rect.height) <= 0.1,
                     name, "geometry", "Page size differs from the verified draft.", page=number)
            _require(not page.get_text().strip(), name, "no_text",
                     "The image-only page contains extractable text.", page=number)
            blocks = page.get_text("dict").get("blocks", [])
            _require(not any(block.get("type") == 0 for block in blocks), name, "no_text",
                     "The image-only page contains a text block.", page=number)
            _require(not page.get_fonts(full=True), name, "no_text",
                     "The image-only page references fonts.", page=number)
            infos = page.get_image_info(xrefs=True)
            _require(len(infos) == 1, name, "image_layer",
                     f"Expected one page image, found {len(infos)}.", page=number)
            info = infos[0]
            bbox = fitz.Rect(info["bbox"])
            _require(abs(bbox.x0) <= 0.5 and abs(bbox.y0) <= 0.5
                     and abs(bbox.x1 - page.rect.width) <= 0.5
                     and abs(bbox.y1 - page.rect.height) <= 0.5,
                     name, "geometry", "The page image does not fill the page.", page=number)
            xref = int(info.get("xref") or 0)
            _require(xref > 0, name, "image_layer", "The page image has no xref.", page=number)
            stored = fitz.Pixmap(doc, xref)
            expected = original.get_pixmap(dpi=dpi, alpha=False)
            _require(stored.width == expected.width and stored.height == expected.height,
                     name, "image_resolution",
                     f"Expected {expected.width}x{expected.height} px at {dpi} dpi, "
                     f"found {stored.width}x{stored.height}.", page=number)
            _require(stored.n == expected.n and stored.samples == expected.samples, name, "image_pixels",
                     "The page image differs from the verified rendering.", page=number)
        checks.extend(["geometry", "no_text", "image_layer", "image_resolution", "image_pixels"])


def _verify_page_images(path: Path, source_path: Path, dpi: int, name: str, checks: list[str]) -> None:
    from PIL import Image

    with fitz.open(source_path) as source:
        pages = source.page_count
        expected_names = [_zip_name(number, pages) for number in range(1, pages + 1)]
        try:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                _require(names == expected_names, name, "entries",
                         f"Expected {len(expected_names)} zero-padded entries in page order, "
                         f"found {len(names)}.", page=None)
                _require(archive.testzip() is None, name, "archive", "The ZIP archive is corrupt.")
                checks.extend(["entries", "archive"])
                for index in range(pages):
                    number = index + 1
                    raw = archive.read(expected_names[index])
                    try:
                        image = Image.open(io.BytesIO(raw))
                        image.load()
                        fmt = image.format
                        rgb = image.convert("RGB")
                    except Exception as exc:  # noqa: BLE001 - undecodable entry
                        _require(False, name, "png_decode", f"Entry is not a readable image: {exc}", page=number)
                    _require(fmt == "PNG", name, "png_format",
                             "Page image is not a PNG.", page=number)
                    expected = source[index].get_pixmap(dpi=dpi, alpha=False)
                    _require(rgb.size == (expected.width, expected.height), name, "png_dimensions",
                             f"Expected {expected.width}x{expected.height} px at {dpi} dpi, got "
                             f"{rgb.size[0]}x{rgb.size[1]}.", page=number)
                    _require(rgb.tobytes() == expected.samples, name, "png_pixels",
                             "Page image differs from the verified rendering.", page=number)
                checks.extend(["png_format", "png_dimensions", "png_pixels"])
        except zipfile.BadZipFile as exc:
            _require(False, name, "archive", f"Not a ZIP archive: {exc}")


def _verify_output(output: dict[str, Any], target: Path, variant: dict[str, Any]) -> dict[str, Any]:
    """Validate one derived file separately from the native draft checks."""
    name = output["name"]
    checks: list[str] = []
    protection_receipt: dict[str, Any] | None = None
    if output["format"] == "page-images":
        _verify_page_images(target, variant["draft"], int(output["dpi"]), name, checks)
    else:
        doc, protection_receipt = _verify_protected_pdf(target, output["protection"], name, checks)
        try:
            if output["format"] == "searchable-pdf":
                _verify_searchable(doc, variant["draft"], name, checks)
            else:
                _verify_image_pdf(doc, variant["draft"], int(output["dpi"]), name, checks)
        finally:
            doc.close()
    return {
        "status": "passed",
        "checks": checks,
        "protection": protection_receipt,
    }


def _file_receipt(output: dict[str, Any], target: Path, variant: dict[str, Any], project: Project,
                  batch_dir: Path, verification: dict[str, Any], estimated: int) -> dict[str, Any]:
    actual = target.stat().st_size
    if estimated > 0:
        ratio = round(actual / estimated, 2)
        estimate_status = "within" if 0.25 <= (actual / estimated) <= 4.0 else "differs"
    else:
        ratio = None
        estimate_status = "unknown"
    bound = {"schema": variant["inputs"]["schema"], "source": variant["inputs"]["source"],
             "render": variant["inputs"]["render"], "settings": variant["inputs"]["settings"]}
    protection = output["protection"]
    return {
        "name": output["name"],
        "path": project.rel(batch_dir / output["name"]),
        "format": output["format"],
        "searchable": output["format"] == "searchable-pdf",
        "password_required": bool(protection and protection["mode"] == "open-password"),
        "watermark": output["watermark"],
        "dpi": output["dpi"],
        "pages": variant["pages"],
        "sha256": pipeline.sha256(target),
        "bytes": actual,
        "estimated_bytes": estimated,
        "estimate_ratio": ratio,
        "estimate_status": estimate_status,
        "draft": {"sha256": variant["draft_sha256"], "render": variant["inputs"]["render"],
                  "settings": variant["settings"]},
        "inputs": bound,
        "protection": verification.get("protection"),
        "verification": {"status": verification["status"], "checks": verification["checks"]},
    }


def _option_view(output: dict[str, Any], variant: dict[str, Any], estimated: int) -> dict[str, Any]:
    protection = _protection_receipt(output["protection"])
    return {
        "name": output["name"],
        "format": output["format"],
        "searchable": output["format"] == "searchable-pdf",
        "password_required": bool(protection and protection["mode"] == "open-password"),
        "watermark": output["watermark"],
        "dpi": output["dpi"],
        "pages": variant["pages"],
        "estimated_bytes": estimated,
        "protection": protection,
        "draft": {"sha256": variant["draft_sha256"], "render": variant["inputs"]["render"],
                  "settings": variant["settings"]},
        "verification": {"status": "passed", "stage": "draft", "pages": variant["pages"]},
    }


def _commit_directory(source: Path, target: Path) -> None:
    """Move the fully validated staging directory to its final unique batch path.

    The directory rename is the preferred atomic commit. Windows can briefly
    deny renaming a directory whose freshly written files are being scanned
    while individual files stay movable, so after a short bounded retry the
    batch directory is created and each validated file is moved into it; any
    failure removes the new directory so no partial batch remains.
    """
    import time

    for attempt in range(4):
        try:
            os.rename(source, target)
            return
        except PermissionError:
            if attempt == 3:
                break
            time.sleep(0.05 * (2 ** attempt))
    target.mkdir(parents=True)
    try:
        for item in sorted(source.iterdir()):
            os.replace(item, target / item.name)
        shutil.rmtree(source, ignore_errors=True)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _unique_batch(project: Project) -> tuple[str, Path]:
    parent = project.exports / "batches"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_id = f"{stamp}-{os.getpid()}"
    index = 2
    while (parent / batch_id).exists():
        batch_id = f"{stamp}-{os.getpid()}-{index}"
        index += 1
    return batch_id, parent / batch_id


def _review_record_path(project: Project) -> Path:
    return project.validation / REVIEW_RECORD_NAME


def _review_input_digest(project: Project, live: dict[str, Any]) -> str:
    """Digest of reviewed inputs: source digest plus every non-candidate asset file."""
    asset_hashes: dict[str, str] = {}
    assets_root = project.assets
    if assets_root.is_dir():
        for path in sorted(assets_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(assets_root).as_posix()
            if rel.startswith("candidates/"):
                continue
            asset_hashes[f"assets/{rel}"] = pipeline.sha256(path)
    payload = json.dumps({"source": live["source"], "assets": asset_hashes},
                         sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _plan_digest(plan: dict[str, Any]) -> str:
    """Canonical digest of the normalized plan (output names, formats, watermarks, dpi, protection)."""
    payload = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _require_matching_review(project: Project, *, input_digest: str, plan_digest: str) -> None:
    """Refuse unreviewed delivery when a prior review confirmation no longer matches."""
    record_path = _review_record_path(project)
    if not record_path.is_file():
        return
    hint = "Re-run render_pdf.py with the same --plan (or --deliver) and --review to review and confirm this version before publishing."
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        fail("review_stale", "The recorded review confirmation could not be read.", hint=hint,
             details={"next": "review"})
    if not isinstance(record, dict) or record.get("schema") != REVIEW_RECORD_SCHEMA:
        fail("review_stale", "The recorded review confirmation has an unsupported format.", hint=hint,
             details={"next": "review"})
    input_changed = record.get("input_digest") != input_digest
    plan_changed = record.get("plan_digest") != plan_digest
    if input_changed or plan_changed:
        fail(
            "review_stale",
            "Project inputs or the delivery plan changed after review confirmation.",
            hint=hint,
            details={"input_changed": input_changed, "plan_changed": plan_changed, "next": "review"},
        )


def _write_review_record(project: Project, *, input_digest: str, plan_digest: str,
                         source: str, watermarks: list[str | None]) -> Path:
    """Persist the review confirmation without secrets, replacing any older confirmation atomically."""
    record = {
        "schema": REVIEW_RECORD_SCHEMA,
        "reviewed": _now(),
        "input_digest": input_digest,
        "source": source,
        "plan_digest": plan_digest,
        "watermarks": list(watermarks),
    }
    path = _review_record_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
    return path


def _preview_dir_for_watermark(project: Project, watermark: str | None) -> Path:
    """Isolated preview directory per watermark state; identical watermarks share one directory."""
    key = "unmarked" if watermark is None else "wm-" + hashlib.sha256(watermark.encode("utf-8")).hexdigest()[:16]
    return project.validation / PREVIEW_DIR_NAME / key


def deliver(project: Project, raw_plan: dict[str, Any], *, review: bool = False) -> dict[str, Any]:
    """Run a delivery plan: verify drafts, derive and validate outputs, commit one batch.

    When ``review=True``, records a confirmation bound to the reviewed input and
    normalized plan digests. A later non-review delivery is refused with
    ``review_stale`` when a recorded confirmation exists and either digest differs.
    """
    live = pipeline._current_inputs(project)
    if live is None:
        # Re-run resolve_inputs to produce the specific structural failure.
        from . import builder

        builder.resolve_inputs(project)
        fail("inputs_unverified", "The project inputs could not be resolved.")
    plan = normalize_plan(raw_plan)
    input_digest = _review_input_digest(project, live)
    plan_digest = _plan_digest(plan)
    if not review:
        _require_matching_review(project, input_digest=input_digest, plan_digest=plan_digest)
    staging_root = _staging_root(project)
    try:
        variants: dict[str | None, dict[str, Any]] = {}
        for watermark in _distinct_watermarks(plan["outputs"]):
            variants[watermark] = _verify_variant(project, live, watermark, staging_root)
            _check_live_unchanged(project, live, during=True)

        estimates = {output["name"]: _estimate_bytes(output, variants[output["watermark"]])
                     for output in plan["outputs"]}

        if review:
            previews: list[dict[str, Any]] = []
            previews_by_watermark: dict[str | None, dict[str, Any]] = {}
            for watermark in _distinct_watermarks(plan["outputs"]):
                variant = variants[watermark]
                output_dir = _preview_dir_for_watermark(project, watermark)
                receipt = preview.build(project, pdf_path=variant["draft"], labels=variant["labels"],
                                        output_dir=output_dir)
                for stale_name in receipt.get("stale_files") or []:
                    stale_path = output_dir / "pages" / stale_name
                    try:
                        stale_path.unlink()
                    except OSError:
                        pass
                summary = {
                    "contact_sheet": receipt["contact_sheet"],
                    "pages_dir": receipt["pages_dir"],
                    "pages": receipt["pages"],
                    "files": receipt["files"],
                    "dpi": receipt["dpi"],
                    "watermark": watermark,
                    "draft_sha256": variant["draft_sha256"],
                }
                previews.append(summary)
                previews_by_watermark[watermark] = summary
            options = [_option_view(output, variants[output["watermark"]], estimates[output["name"]])
                       for output in plan["outputs"]]
            for option in options:
                summary = previews_by_watermark[option["watermark"]]
                option["preview"] = {key: summary[key] for key in ("contact_sheet", "pages_dir", "watermark")}
            _check_live_unchanged(project, live, during=True)
            current_live = pipeline._current_inputs(project)
            if current_live is None or _review_input_digest(project, current_live) != input_digest:
                fail("inputs_changed_during_build", "Project inputs changed during review.",
                     hint="Re-run --review once the project is stable; nothing was published.")
            record_path = _write_review_record(
                project, input_digest=input_digest, plan_digest=plan_digest,
                source=live["source"], watermarks=_distinct_watermarks(plan["outputs"]))
            return {
                "schema": REVIEW_SCHEMA,
                "review": True,
                "published": False,
                "confidential": plan["confidential"],
                "confidentiality_label": str(project.document.get("confidentiality") or ""),
                "inputs": {"schema": live["schema"], "source": live["source"]},
                "confirmation": {"input_digest": input_digest, "plan_digest": plan_digest},
                "review_record": project.rel(record_path),
                "options": options,
                "preview": previews[0],
                "previews": previews,
                "local_project_readable": True,
                "notice": LOCAL_NOTICE,
                "environment": pipeline.environment(),
            }

        export_dir = staging_root / "export"
        intermediate_dir = staging_root / "intermediate"
        export_dir.mkdir(parents=True, exist_ok=True)
        batch_id, batch_dir = _unique_batch(project)
        receipt_files: list[dict[str, Any]] = []
        for output in plan["outputs"]:
            variant = variants[output["watermark"]]
            target = _build_output(output, variant, export_dir, intermediate_dir)
            verification = _verify_output(output, target, variant)
            receipt_files.append(_file_receipt(output, target, variant, project, batch_dir,
                                               verification, estimates[output["name"]]))
        _check_live_unchanged(project, live, during=False)
        current_live = pipeline._current_inputs(project)
        if current_live is not None:
            _require_matching_review(
                project, input_digest=_review_input_digest(project, current_live), plan_digest=plan_digest)
        total_estimated = sum(item["estimated_bytes"] for item in receipt_files)
        total_bytes = sum(item["bytes"] for item in receipt_files)
        receipt = {
            "schema": BATCH_SCHEMA,
            "published": _now(),
            "batch": project.rel(batch_dir),
            "confidential": plan["confidential"],
            "confidentiality_label": str(project.document.get("confidentiality") or ""),
            "inputs": {"schema": live["schema"], "source": live["source"], "files": live["files"]},
            "assets": [{"path": entry["path"], "sha256": entry["sha256"]}
                       for entry in live["files"] if entry["kind"] == "asset"],
            "files": receipt_files,
            "estimated_bytes": total_estimated,
            "total_bytes": total_bytes,
            "local_project_readable": True,
            "notice": LOCAL_NOTICE,
            "environment": pipeline.environment(),
        }
        (export_dir / RECEIPT_NAME).write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _check_live_unchanged(project, live, during=False)
        project.exports.mkdir(parents=True, exist_ok=True)
        batch_dir.parent.mkdir(parents=True, exist_ok=True)
        if batch_dir.exists():
            fail("batch_conflict", f"Batch directory already exists: {project.rel(batch_dir)}")
        try:
            _commit_directory(export_dir, batch_dir)
        except OSError as exc:
            shutil.rmtree(batch_dir, ignore_errors=True)
            fail("batch_commit_failed", "The validated batch could not be committed to exports/batches/.",
                 hint="Close any viewer scanning the project folder and rerun the delivery; nothing was published.",
                 details={"error": str(exc)[:160]})
        return receipt
    finally:
        _cleanup_staging(staging_root)
