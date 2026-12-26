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

from pdfm.project import Project

from . import page as page_module, state as state_module, store

MAX_BODY = 64 * 1024
MAX_SECTION = 120
PAGE_NAME_RE = re.compile(r"^p\d{3,}\.png$")
ALLOWED_HOSTS = ("127.0.0.1", "localhost")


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


def validate_annotation(
    payload: Any, pages: int, sections: list[dict[str, str]]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Validate a ``POST /api/annotations`` body; return ``(fields, error_payload)``."""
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

    note = payload.get("note")
    if not isinstance(note, str):
        return None, error_payload("invalid_note", "note must be a string.")
    note = note.strip()
    if not 1 <= len(note) <= store.MAX_NOTE:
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

    return {"page": page, "section": clean_section, "kind": kind, "note": note}, None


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

    def _read_body(self) -> tuple[bytes | None, dict[str, Any] | None]:
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else 0
        except ValueError:
            return None, error_payload("invalid_request", "Content-Length must be an integer.")
        if length < 0:
            return None, error_payload("invalid_request", "Content-Length must not be negative.")
        if length > MAX_BODY:
            return None, error_payload(
                "payload_too_large",
                f"Request body exceeds {MAX_BODY} bytes.",
                details={"limit": MAX_BODY},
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
        fields, problem = validate_annotation(
            payload,
            len(state_module.page_numbers(self.project)),
            state_module.sections(self.project),
        )
        if problem is not None:
            self._send_json(400, problem)
            return
        record = store.append_annotation(self.project, **fields)
        self._send_json(200, {"ok": True, "id": record["id"]})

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

    def __init__(self, project: Project, port: int = 0, token: str | None = None) -> None:
        self.project = project
        self.token = token or secrets.token_hex(16)
        super().__init__(("127.0.0.1", int(port)), PreviewHandler)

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


def make_server(project: Project, port: int = 0, token: str | None = None) -> PreviewHTTPServer:
    """Create (but do not start) a preview server bound to 127.0.0.1."""
    return PreviewHTTPServer(project, port=port, token=token)
