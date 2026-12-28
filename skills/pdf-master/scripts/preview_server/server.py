# -*- coding: utf-8 -*-
"""Localhost-only HTTP server behind the optional live preview.

Only ``127.0.0.1`` is bound. The server is read-only towards the project
except for appending annotation lines to ``live_preview/annotations.jsonl``.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlsplit

from pdfm import figures as figures_module
from pdfm.errors import PdfmError
from pdfm.project import Project

from . import page as page_module, state as state_module, store

MAX_BODY = 64 * 1024
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_UPLOAD_PIXELS = 24_000_000
MAX_UPLOAD_SIDE = 12000
MAX_SECTION = 120
MAX_FIGURE_TEXT = 1000
PAGE_NAME_RE = re.compile(r"^p\d{3,}\.png$")
FIGURE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
FIGURE_ACTIONS = ("replace", "candidate", "crop", "lock", "unlock", "undo")
UPLOAD_NAME_RE = re.compile(r"^upload-[0-9a-f]{16,64}\.(png|jpg|webp)$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{3,80}$")
FIGURE_PAYLOAD_KEYS = ("action", "figure_id", "upload", "candidate", "expected_revision", "draft_digest",
                       "request_id", "fit", "focus", "aspect", "caption", "alt", "attribution", "license",
                       "no_lock", "preview_token")
ALLOWED_HOSTS = ("127.0.0.1", "localhost")


def _asset_tool():
    import figure_assets

    return figure_assets


def error_payload(
    code: str,
    message: str,
    hint: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the JSON body for a failed request."""
    error: dict[str, Any] = {"code": code, "message": message}
    if hint:
        error["hint"] = hint
    if details:
        error["details"] = details
    return {"ok": False, "error": error}


def _figure_request_present(payload: dict[str, Any]) -> bool:
    return any(key in payload for key in FIGURE_PAYLOAD_KEYS)


def _preview_context_mismatches(
    preview_context: dict[str, Any],
    *,
    figure_id: str,
    action: str,
    expected_revision: int,
    draft_digest: str,
    source: dict[str, Any],
) -> list[str]:
    """Return the context fields that do not match a stored preview snapshot."""
    mismatches: list[str] = []
    if preview_context.get("figure_id") != figure_id:
        mismatches.append("figure_id")
    if preview_context.get("action") != action:
        mismatches.append("action")
    context_revision = preview_context.get("expected_revision")
    if context_revision is not None and context_revision != expected_revision:
        mismatches.append("expected_revision")
    context_digest = preview_context.get("draft_digest")
    if context_digest and context_digest != draft_digest:
        mismatches.append("draft_digest")
    expected_params = preview_context.get("parameters")
    if isinstance(expected_params, dict):
        actual_params = store.canonical_parameters(action, source)
        for key in sorted(set(expected_params) | set(actual_params)):
            if expected_params.get(key) != actual_params.get(key):
                mismatches.append(f"parameters.{key}")
    return mismatches


def validate_annotation(
    payload: Any, pages: int, sections: list[dict[str, str]],
    figures: list[dict[str, Any]] | None = None, draft_digest: str | None = None,
    upload_lookup: Any = None, preview_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Validate a ``POST /api/annotations`` body; return ``(fields, error_payload)``.

    Old notes keep their exact field set. A ``kind: "figure"`` request adds the
    figure id, expected revision, draft digest, request id and action options.
    """
    if not isinstance(payload, dict):
        return None, error_payload("invalid_payload", "Request body must be a JSON object.")

    page = payload.get("page")
    if isinstance(page, bool) or not isinstance(page, int):
        return None, error_payload("invalid_page", "page must be an integer.", details={"page": page})
    if page < 1 or (pages > 0 and page > pages):
        limit = f"1..{pages}" if pages > 0 else ">= 1"
        return None, error_payload(
            "page_out_of_range",
            f"page {page} is outside {limit}.",
            details={"page": page, "pages": pages},
        )

    kind = payload.get("kind")
    if not isinstance(kind, str) or kind not in store.KINDS:
        return None, error_payload(
            "invalid_kind",
            "kind must be one of: " + ", ".join(store.KINDS) + ".",
            details={"kind": kind},
        )

    figure_fields = _figure_request_present(payload)
    is_figure_request = kind == "figure" and figure_fields
    note = payload.get("note", "" if is_figure_request else None)
    if not isinstance(note, str):
        return None, error_payload("invalid_note", "note must be a string.")
    note = note.strip()
    if is_figure_request:
        if len(note) > store.MAX_NOTE:
            return None, error_payload("invalid_note", f"note must be at most {store.MAX_NOTE} characters.")
    elif not 1 <= len(note) <= store.MAX_NOTE:
        return None, error_payload(
            "invalid_note",
            f"note must be 1-{store.MAX_NOTE} characters after trimming (got {len(note)}).",
            details={"length": len(note), "max": store.MAX_NOTE},
        )

    section = payload.get("section")
    if section is None:
        clean_section: str | None = None
    elif isinstance(section, str):
        clean_section = section.strip() or None
    else:
        return None, error_payload("invalid_section", "section must be a string or null.")
    if clean_section is not None:
        known = {item["id"] for item in sections}
        if known and clean_section not in known:
            return None, error_payload(
                "invalid_section",
                f"Unknown section '{clean_section}'.",
                details={"section": clean_section, "known": sorted(known)},
            )
        if len(clean_section) > MAX_SECTION:
            return None, error_payload(
                "invalid_section",
                f"section must be at most {MAX_SECTION} characters.",
                details={"length": len(clean_section)},
            )

    if figure_fields and kind != "figure":
        return None, error_payload("invalid_figure_request", "Figure request fields require kind 'figure'.")
    if not is_figure_request:
        return {"page": page, "section": clean_section, "kind": kind, "note": note}, None

    action = payload.get("action")
    if not isinstance(action, str) or action.strip().lower() not in FIGURE_ACTIONS:
        return None, error_payload("invalid_figure_action",
                                   "action must be one of: " + ", ".join(FIGURE_ACTIONS) + ".",
                                   details={"action": action})
    action = action.strip().lower()
    figure_id = payload.get("figure_id")
    if not isinstance(figure_id, str) or not FIGURE_ID_RE.match(figure_id.strip()):
        return None, error_payload("invalid_figure", "figure_id must be a known figure id.",
                                   details={"figure_id": figure_id})
    figure_id = figure_id.strip()
    figure_entry: dict[str, Any] | None = None
    if figures is not None:
        known_figures = {str(item.get("id")): item for item in figures if isinstance(item, dict)}
        if figure_id not in known_figures:
            return None, error_payload("invalid_figure", f"Unknown figure '{figure_id}'.",
                                       details={"figure_id": figure_id, "known": sorted(known_figures)})
        figure_entry = known_figures[figure_id]
    current_revision = int((figure_entry or {}).get("revision") or 0)
    expected_revision = payload.get("expected_revision")
    if expected_revision is None:
        expected_revision = current_revision
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
        return None, error_payload("invalid_figure_revision", "expected_revision must be an integer >= 0.",
                                   details={"expected_revision": expected_revision})
    digest = payload.get("draft_digest")
    if digest is None or digest == "":
        digest = str(draft_digest or "")
    if not isinstance(digest, str) or len(digest) > 128 or any(ch.isspace() for ch in digest):
        return None, error_payload("invalid_draft_digest", "draft_digest must be a non-empty digest string.",
                                   details={"draft_digest": digest})
    request_id = payload.get("request_id")
    if request_id is None or request_id == "":
        request_id = f"req-{secrets.token_hex(8)}"
    if not isinstance(request_id, str) or not REQUEST_ID_RE.match(request_id):
        return None, error_payload("invalid_request_id", "request_id must be 4-80 safe characters.",
                                   details={"request_id": request_id})
    if "file" in payload or "path" in payload:
        return None, error_payload("invalid_upload",
                                   "Browser figure requests use a server-assigned upload id, not file paths.")

    extras: dict[str, Any] = {"action": action, "figure_id": figure_id,
                              "expected_revision": expected_revision, "draft_digest": digest,
                              "request_id": request_id}
    if action == "replace":
        upload = payload.get("upload")
        if not isinstance(upload, str) or not UPLOAD_NAME_RE.match(upload):
            return None, error_payload("invalid_upload",
                                       "replace needs a server-assigned upload id from /api/figures/upload.",
                                       details={"upload": upload})
        if upload_lookup is not None and not upload_lookup(upload):
            return None, error_payload("invalid_upload", f"Upload '{upload}' was not found in the intake.",
                                       details={"upload": upload})
        extras["upload"] = upload
    if action == "candidate":
        candidate = payload.get("candidate")
        if not isinstance(candidate, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$", candidate):
            return None, error_payload("invalid_candidate", "candidate must be a candidate id from /api/figures.",
                                       details={"candidate": candidate})
        extras["candidate"] = candidate
    if action in ("replace", "candidate", "crop"):
        fit = payload.get("fit")
        if fit is not None:
            if not isinstance(fit, str) or fit.strip().lower() not in figures_module.FITS:
                return None, error_payload("invalid_fit", "fit must be 'contain' or 'cover'.", details={"fit": fit})
            extras["fit"] = fit.strip().lower()
        focus = payload.get("focus")
        if focus is not None:
            if isinstance(focus, str):
                parts = [part for part in re.split(r"[\s,]+", focus.strip()) if part]
            elif isinstance(focus, (list, tuple)) and len(focus) == 2:
                parts = list(focus)
            else:
                parts = []
            try:
                pair = [float(parts[0]), float(parts[1])] if len(parts) == 2 else []
            except (TypeError, ValueError):
                pair = []
            if len(pair) != 2 or any(isinstance(v, bool) for v in parts) or not all(0.0 <= v <= 1.0 for v in pair):
                return None, error_payload("invalid_focus", "focus must be two numbers in [0, 1].", details={"focus": focus})
            extras["focus"] = pair
        aspect = payload.get("aspect")
        if aspect is not None:
            normalized = figures_module.normalize_aspect(aspect)
            if normalized is None:
                return None, error_payload("invalid_aspect",
                                           "aspect must be '3:2', a positive number or [w, h].",
                                           details={"aspect": aspect})
            extras["aspect"] = normalized
    if action in ("replace", "candidate"):
        for key in ("caption", "alt", "attribution", "license"):
            if key in payload and payload[key] is not None:
                value = payload[key]
                if not isinstance(value, str) or len(value) > MAX_FIGURE_TEXT:
                    return None, error_payload("invalid_figure_field",
                                               f"{key} must be a string of at most {MAX_FIGURE_TEXT} characters.",
                                               details={"field": key})
                extras[key] = value.strip()
    if "no_lock" in payload:
        if not isinstance(payload["no_lock"], bool):
            return None, error_payload("invalid_no_lock", "no_lock must be a boolean.",
                                       details={"no_lock": payload["no_lock"]})
        extras["no_lock"] = payload["no_lock"]
    preview_token = payload.get("preview_token")
    if preview_token is not None:
        if not isinstance(preview_token, str) or not preview_token.strip():
            return None, error_payload("invalid_preview_token", "preview_token must be a non-empty string.")
        preview_token = preview_token.strip()
        if preview_context is None:
            return None, error_payload(
                "preview_not_found",
                "Unknown or expired preview_token; run the figure preview again.",
                hint="Run a fresh preview and record the result without switching targets.",
            )
        mismatches = _preview_context_mismatches(
            preview_context,
            figure_id=figure_id,
            action=action,
            expected_revision=expected_revision,
            draft_digest=digest,
            source=payload,
        )
        if mismatches:
            return None, error_payload(
                "preview_context_mismatch",
                "Recorded target or parameters do not match the preview identified by preview_token.",
                hint="Run a fresh preview for the intended figure and record that preview.",
                details={"mismatches": mismatches, "preview_token": preview_token},
            )
        extras["preview_token"] = preview_token
        extras["preview_context"] = preview_context
    if not note:
        note = f"{action} {figure_id}"[:store.MAX_NOTE]
    fields: dict[str, Any] = {"page": page, "section": clean_section, "kind": kind, "note": note}
    fields.update(extras)
    return fields, None


class PreviewHandler(BaseHTTPRequestHandler):
    """Serve the page, previews and annotation API; reject anything else."""

    server_version = "pdfm-preview/1.0"
    server: "PreviewHTTPServer"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        """Stay quiet: stdout/stderr belong to the receipt, never to request logs."""

    @property
    def project(self) -> Project:
        return self.server.project

    # -- guards ---------------------------------------------------------
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return True
        return host in {f"{name}:{self.server.port}" for name in ALLOWED_HOSTS}

    def _origin_ok(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip().lower()
        if not origin:
            return True
        return origin in {f"http://{name}:{self.server.port}" for name in ALLOWED_HOSTS}

    # -- responses ------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _send_error(
        self, status: int, code: str, message: str, hint: str | None = None, details: dict[str, Any] | None = None
    ) -> None:
        self._send_json(status, error_payload(code, message, hint, details))

    def _send_text(self, status: int, text: str) -> None:
        self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    # -- routes ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._host_ok():
            self._send_error(403, "forbidden_host", "Requests must address 127.0.0.1 or localhost.")
            return
        path = unquote(urlsplit(self.path).path)
        if path in ("/", "/index.html"):
            document = page_module.render_page(state_module.collect_state(self.project))
            self._send(200, document.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/state":
            self._send_json(200, state_module.collect_state(self.project))
        elif path == "/api/ping":
            self._send_json(200, {"ok": True, "pid": os.getpid()})
        elif path == "/api/figures":
            self._figures_state()
        elif path.startswith("/api/figures/preview/") and path.endswith(".png"):
            self._serve_figure_preview(path[len("/api/figures/preview/"):-4])
        elif path == "/draft.pdf":
            self._serve_draft()
        elif path.startswith("/pages/"):
            self._serve_page(path[len("/pages/"):])
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        elif path.startswith("/api/"):
            self._send_error(404, "not_found", f"No API route: {path}")
        else:
            self._send_text(404, "Not found.")

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        if not self._host_ok() or not self._origin_ok():
            self._send_error(403, "forbidden_origin", "Cross-origin POST requests are not accepted.")
            return
        path = unquote(urlsplit(self.path).path)
        if path == "/api/annotations":
            self._create_annotation()
        elif path == "/api/figures/upload":
            self._upload_figure_file()
        elif path == "/api/figures/preview":
            self._preview_figure()
        elif path == "/api/shutdown":
            self._shutdown()
        elif path.startswith("/api/"):
            self._send_error(404, "not_found", f"No API route: {path}")
        else:
            self._send_text(404, "Not found.")

    # -- handlers -------------------------------------------------------
    def _serve_draft(self) -> None:
        pdf = self.project.draft_pdf
        if not pdf.is_file():
            self._send_text(404, "No build/draft.pdf yet. Run pdf_project.py quick-verify first.")
            return
        self._send(200, pdf.read_bytes(), "application/pdf", {"Content-Disposition": 'inline; filename="draft.pdf"'})

    def _serve_page(self, name: str) -> None:
        directory = state_module.pages_dir(self.project).resolve()
        if not PAGE_NAME_RE.match(name):
            self._send_text(404, "Not found.")
            return
        target = (directory / name).resolve()
        if directory not in target.parents or not target.is_file():
            self._send_text(404, "Not found.")
            return
        self._send(200, target.read_bytes(), "image/png")

    def _read_body(self, limit: int = MAX_BODY,
                   too_large_code: str = "payload_too_large") -> tuple[bytes | None, dict[str, Any] | None]:
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else 0
        except ValueError:
            return None, error_payload("invalid_request", "Content-Length must be an integer.")
        if length < 0:
            return None, error_payload("invalid_request", "Content-Length must not be negative.")
        if length > limit:
            return None, error_payload(
                too_large_code,
                f"Request body exceeds {limit} bytes.",
                details={"limit": limit},
            )
        return (self.rfile.read(length) if length else b""), None

    def _create_annotation(self) -> None:
        body, problem = self._read_body()
        if problem is not None:
            self._send_json(400, problem)
            return
        if not body:
            self._send_error(400, "invalid_json", "Request body is empty; send a JSON object.")
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_error(400, "invalid_json", f"Request body is not valid JSON: {exc}")
            return
        asset_tool = _asset_tool()
        figures_state = state_module.figures(self.project)

        def upload_lookup(name: str) -> bool:
            path = asset_tool.intake_path(self.project, name)
            return path is not None and path.is_file()

        preview_token = payload.get("preview_token") if isinstance(payload, dict) else None
        preview_context = (
            self.server.get_preview_context(preview_token.strip())
            if isinstance(preview_token, str) and preview_token.strip()
            else None
        )
        fields, problem = validate_annotation(
            payload,
            len(state_module.page_numbers(self.project)),
            state_module.sections(self.project),
            figures=figures_state,
            draft_digest=state_module.draft_digest(self.project),
            upload_lookup=upload_lookup,
            preview_context=preview_context,
        )
        if problem is not None:
            self._send_json(400, problem)
            return
        record = store.append_annotation(self.project, **fields)
        response: dict[str, Any] = {"ok": True, "id": record["id"]}
        if record.get("request_id"):
            response["request_id"] = record["request_id"]
        self._send_json(200, response)

    # -- figure asset endpoints -----------------------------------------
    def _figures_state(self) -> None:
        self._send_json(200, {
            "ok": True,
            "figures": state_module.figures(self.project),
            "draft_digest": state_module.draft_digest(self.project),
            "preview_dpi": state_module.page_dpi(),
            "upload_token": self.server.upload_token,
            "upload_limits": {
                "max_bytes": MAX_UPLOAD_BYTES,
                "max_pixels": MAX_UPLOAD_PIXELS,
                "max_side": MAX_UPLOAD_SIDE,
                "formats": ["PNG", "JPEG", "WEBP"],
            },
        })

    def _serve_figure_preview(self, name: str) -> None:
        payload = self.server.previews.get(name)
        if not isinstance(payload, (bytes, bytearray)):
            self._send_text(404, "Not found.")
            return
        self._send(200, bytes(payload), "image/png")

    def _upload_figure_file(self) -> None:
        token = (self.headers.get("X-Upload-Token") or "").encode("utf-8")
        if not secrets.compare_digest(token, self.server.upload_token.encode("utf-8")):
            self._send_error(403, "forbidden_upload_token", "Missing or invalid X-Upload-Token header.")
            return
        body, problem = self._read_body(limit=MAX_UPLOAD_BYTES, too_large_code="upload_too_large")
        if problem is not None:
            code = problem.get("error", {}).get("code")
            self._send_json(413 if code == "upload_too_large" else 400, problem)
            return
        if not body:
            self._send_error(400, "upload_invalid_image", "Upload body is empty.")
            return
        asset_tool = _asset_tool()
        try:
            info = asset_tool.store_intake_upload(self.project, body)
        except PdfmError as exc:
            status = 413 if exc.code in ("figure_image_too_large", "figure_image_too_many_pixels") else 400
            self._send_error(status, exc.code, exc.message, hint=getattr(exc, "hint", None),
                             details=getattr(exc, "details", None))
            return
        self._send_json(200, {
            "ok": True,
            **info,
            "limits": {"max_bytes": MAX_UPLOAD_BYTES, "max_pixels": MAX_UPLOAD_PIXELS,
                       "max_side": MAX_UPLOAD_SIDE},
        })

    def _preview_figure(self) -> None:
        body, problem = self._read_body()
        if problem is not None:
            self._send_json(400, problem)
            return
        if not body:
            self._send_error(400, "invalid_json", "Request body is empty; send a JSON object.")
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_error(400, "invalid_json", f"Request body is not valid JSON: {exc}")
            return
        if not isinstance(payload, dict):
            self._send_error(400, "invalid_payload", "Request body must be a JSON object.")
            return
        if "file" in payload or "path" in payload:
            self._send_error(400, "invalid_upload",
                             "The preview page uses a server-assigned upload id, not file paths.")
            return
        if "no_lock" in payload and not isinstance(payload["no_lock"], bool):
            self._send_error(400, "invalid_no_lock", "no_lock must be a boolean.",
                             details={"no_lock": payload["no_lock"]})
            return
        figure_id = payload.get("figure_id")
        action = payload.get("action")
        if not isinstance(figure_id, str) or not figure_id.strip():
            self._send_error(400, "invalid_figure", "figure_id is required.")
            return
        if not isinstance(action, str) or action.strip().lower() not in FIGURE_ACTIONS:
            self._send_error(400, "invalid_figure_action",
                             "action must be one of: " + ", ".join(FIGURE_ACTIONS) + ".")
            return
        action_norm = action.strip().lower()
        no_lock_value = payload.get("no_lock", False)
        options = {key: payload.get(key) for key in
                   ("upload", "candidate", "fit", "focus", "aspect", "caption", "alt",
                    "attribution", "license")}
        options["no_lock"] = no_lock_value
        verify = payload.get("verify", True)
        draft_digest = state_module.draft_digest(self.project)
        asset_tool = _asset_tool()
        try:
            receipt = asset_tool.preview_action(
                self.project, figure_id.strip(), action_norm, options,
                verify_copy=bool(verify), include_image_bytes=True,
            )
        except PdfmError as exc:
            self._send_error(400, exc.code, exc.message, hint=getattr(exc, "hint", None),
                             details=getattr(exc, "details", None))
            return
        image_bytes = receipt.pop("_image_bytes", None)
        if isinstance(image_bytes, (bytes, bytearray)):
            token = f"img-{secrets.token_hex(8)}"
            self.server.store_preview(token, bytes(image_bytes))
            receipt["image_url"] = f"/api/figures/preview/{token}.png"
        else:
            receipt["image_url"] = None
        preview_token = f"pv-{secrets.token_hex(12)}"
        context = {
            "preview_token": preview_token,
            "figure_id": figure_id.strip(),
            "action": action_norm,
            "expected_revision": int(receipt.get("revision_before") or 0),
            "draft_digest": draft_digest,
            "parameters": store.canonical_parameters(action_norm, options),
        }
        self.server.store_preview_context(preview_token, context)
        receipt["preview_token"] = preview_token
        self._send_json(200, receipt)

    def _shutdown(self) -> None:
        token = (self.headers.get("X-Preview-Token") or "").encode("utf-8")
        if not secrets.compare_digest(token, self.server.token.encode("utf-8")):
            self._send_error(403, "forbidden", "Missing or invalid X-Preview-Token header.")
            return
        self._send_json(200, {"ok": True, "stopping": True})
        try:
            self.wfile.flush()
        except OSError:
            pass
        threading.Thread(target=self.server.shutdown, name="preview-shutdown", daemon=True).start()


class PreviewHTTPServer(ThreadingHTTPServer):
    """Threaded localhost server bound to 127.0.0.1 with an explicit shutdown token."""

    daemon_threads = True
    # On Windows SO_REUSEADDR lets two processes share a port; refuse that.
    allow_reuse_address = os.name != "nt"

    def __init__(
        self,
        project: Project,
        port: int = 0,
        token: str | None = None,
        upload_token: str | None = None,
    ) -> None:
        self.project = project
        self.token = token or secrets.token_hex(16)
        self.upload_token = upload_token or secrets.token_hex(16)
        self.previews: dict[str, bytes] = {}
        self.preview_contexts: dict[str, dict[str, Any]] = {}
        self._previews_lock = threading.Lock()
        super().__init__(("127.0.0.1", int(port)), PreviewHandler)

    def store_preview(self, token: str, payload: bytes) -> None:
        """Keep a bounded number of in-memory comparison images for the page."""
        with self._previews_lock:
            self.previews[token] = bytes(payload)
            while len(self.previews) > 16:
                oldest = next(iter(self.previews))
                self.previews.pop(oldest, None)

    def store_preview_context(self, token: str, context: dict[str, Any]) -> None:
        """Keep a bounded map of preview tokens to immutable preview contexts."""
        with self._previews_lock:
            self.preview_contexts[token] = dict(context)
            while len(self.preview_contexts) > 64:
                oldest = next(iter(self.preview_contexts))
                self.preview_contexts.pop(oldest, None)

    def get_preview_context(self, token: str) -> dict[str, Any] | None:
        """Return the stored context for ``token`` without removing it."""
        with self._previews_lock:
            context = self.preview_contexts.get(token)
            return dict(context) if isinstance(context, dict) else None

    def server_bind(self) -> None:
        # Skip HTTPServer's socket.getfqdn() lookup: this server is IP-literal only.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"


def make_server(
    project: Project,
    port: int = 0,
    token: str | None = None,
    upload_token: str | None = None,
) -> PreviewHTTPServer:
    """Create (but do not start) a preview server bound to 127.0.0.1."""
    return PreviewHTTPServer(project, port=port, token=token, upload_token=upload_token)
