# -*- coding: utf-8 -*-
"""Loopback HTTP server for interactive style pairing.

Security posture (owned here and documented in scripts/README.md):
- binds only ``127.0.0.1`` and disables ``SO_REUSEADDR`` on Windows;
- every request requires an exact non-empty ``Host: <127.0.0.1|localhost>:<port>``;
- every POST additionally requires a non-empty exact ``Origin`` of this server
  (``Origin: null`` from ``file://`` or sandboxed iframes is rejected), rejects
  ``Sec-Fetch-Site: cross-site``, refuses ``Transfer-Encoding``, requires a JSON
  ``Content-Type`` (415 otherwise) and ``Content-Length <= 16 KiB`` (413 over),
  and checks a ``secrets.compare_digest`` capability token header before
  reading or parsing any body;
- shutdown requires a separate admin token that is never exposed to the page;
- responses set a per-response nonce CSP with zero ``unsafe-inline``, deny
  framing and never emit CORS allow headers.
"""

from __future__ import annotations

import hmac
import http.client
import json
import os
import re
import secrets
import socketserver
import threading
import time
from collections import OrderedDict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from pdfm.errors import PdfmError, fail
from pdfm.paths import posix
from pdfm.project import Project

from . import options, page as page_module, render as render_module

MAX_BODY = 16 * 1024
MAX_TRACKED_CONFIGS = 32
PAIRING_SUBDIR = "pairing"
LOCK_NAME = "lock.json"
RECEIPT_NAME = "receipt.json"
EVENTS_NAME = "events.jsonl"
TOKEN_ENV = "PDFM_PAIRING_TOKEN"
ADMIN_TOKEN_ENV = "PDFM_PAIRING_ADMIN_TOKEN"
TOKEN_HEADER = "X-Pairing-Token"
SHUTDOWN_HEADER = "X-Shutdown-Token"
ALLOWED_HOST_NAMES = ("127.0.0.1", "localhost")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
IMG_PATH_RE = re.compile(r"^/preview-img/([0-9a-f]{64})/([a-z0-9]+)\.png$")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
DEFAULT_IDLE_SECONDS = 1800

CONFIRM_BODY_KEYS = {"config_hash", "event_id", "round"}
RESET_BODY_KEYS = {"round"}


def pairing_dir(project: Project) -> Path:
    return project.root / "live_preview" / PAIRING_SUBDIR


def lock_path(project: Project) -> Path:
    return pairing_dir(project) / LOCK_NAME


def receipt_path(project: Project) -> Path:
    return pairing_dir(project) / RECEIPT_NAME


def events_path(project: Project) -> Path:
    return pairing_dir(project) / EVENTS_NAME


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def write_lock(project: Project, payload: dict[str, Any]) -> Path:
    path = lock_path(project)
    _write_json_atomic(path, payload)
    return path


def read_lock(project: Project) -> dict[str, Any] | None:
    path = lock_path(project)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pid = data.get("pid")
    port = data.get("port")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if not isinstance(port, int) or isinstance(port, bool) or not (0 < port <= 65535):
        return None
    return data


def clear_lock(project: Project, *, expect_pid: int | None = None) -> bool:
    """Remove only this tool's lock.json when it belongs to ``expect_pid`` (or any)."""
    path = lock_path(project)
    if not path.is_file():
        return False
    data = read_lock(project)
    if expect_pid is not None and (data is None or int(data.get("pid", -1)) != int(expect_pid)):
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def read_receipt(project: Project) -> dict[str, Any] | None:
    path = receipt_path(project)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != options.RECEIPT_SCHEMA:
        return None
    return data


def append_event(project: Project, record: dict[str, Any]) -> None:
    path = events_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def http_request_local(
    port: int,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    """Loopback HTTP client that never consults proxy environment variables."""
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        hdrs = dict(headers or {})
        if payload is not None and "Content-Type" not in hdrs:
            hdrs["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            parsed = {"raw": raw[:200].decode("utf-8", errors="replace")}
        return resp.status, parsed if isinstance(parsed, dict) else {"data": parsed}
    finally:
        conn.close()


def ping_server(port: int, timeout: float = 1.0) -> dict[str, Any] | None:
    try:
        status, data = http_request_local(port, "GET", "/api/ping", timeout=timeout)
    except (OSError, http.client.HTTPException):
        return None
    if status == 200 and data.get("ok"):
        return data
    return None


def error_payload(code: str, message: str, hint: str | None = None, details: dict[str, Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if hint:
        err["hint"] = hint
    if details:
        err["details"] = details
    return {"ok": False, "error": err}


def make_confirmation_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))


class PairingHTTPServer(ThreadingHTTPServer):
    """Threading HTTP server owning pairing session state and a RenderWorker."""

    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    block_on_close = False

    def __init__(
        self,
        project: Project,
        port: int = 0,
        *,
        token: str | None = None,
        admin_token: str | None = None,
        idle_seconds: int = DEFAULT_IDLE_SECONDS,
        lang: str | None = None,
        initial_choice: dict[str, Any] | None = None,
        session_tag: str | None = None,
        worker: render_module.RenderWorker | None = None,
    ) -> None:
        self.project = project
        self.token = token or secrets.token_hex(16)
        self.admin_token = admin_token or secrets.token_hex(16)
        self.session_id = f"s-{secrets.token_hex(8)}"
        self.session_tag = session_tag or secrets.token_hex(4)
        self.lang = lang or str(project.document.get("language") or "zh-CN")
        self.idle_seconds = max(0, int(idle_seconds))
        self.last_activity = time.time()
        self.state_lock = threading.RLock()
        self.round = 1
        self.confirmed: dict[str, Any] | None = None
        self.context = render_module.context_from_project(project, language=self.lang)
        self.initial_choice = options.normalize_choice(initial_choice or options.DEFAULT_CHOICE)
        self._owns_worker = worker is None
        self.worker = worker or render_module.RenderWorker()
        self._cache_lock = threading.Lock()
        self.rendered: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.images: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._stopping = threading.Event()
        self._cleaned = False
        self._clean_lock = threading.Lock()
        super().__init__(("127.0.0.1", int(port)), PairingHandler)
        self.port = int(self.server_address[1])
        self.url = f"http://127.0.0.1:{self.port}/"

    def server_bind(self) -> None:
        # Bind without reverse-DNS getfqdn() stalls on Windows.
        socketserver.TCPServer.server_bind(self)
        _host, port = self.server_address[:2]
        self.server_name = "127.0.0.1"
        self.server_port = port

    def touch_activity(self) -> None:
        self.last_activity = time.time()

    def lock_payload(self) -> dict[str, Any]:
        payload = {
            "pid": os.getpid(),
            "port": self.port,
            "url": self.url,
            "started": datetime.now().astimezone().isoformat(timespec="seconds"),
            "session_id": self.session_id,
            "session_tag": self.session_tag,
            "idle_seconds": self.idle_seconds,
            "token": self.token,
            "admin_token": self.admin_token,
        }
        return payload

    def start_idle_watcher(self) -> threading.Thread | None:
        if self.idle_seconds <= 0:
            return None

        def _watch() -> None:
            interval = max(1.0, min(5.0, self.idle_seconds / 4.0))
            while not self._stopping.wait(interval):
                if time.time() - self.last_activity > self.idle_seconds:
                    self._stopping.set()
                    threading.Thread(target=self.shutdown, daemon=True).start()
                    return

        t = threading.Thread(target=_watch, name="pdfm-pairing-idle", daemon=True)
        t.start()
        return t

    def store_render_entry(self, entry: dict[str, Any]) -> None:
        ch = entry["config_hash"]
        with self._cache_lock:
            self.rendered[ch] = entry
            self.rendered.move_to_end(ch)
            while len(self.rendered) > MAX_TRACKED_CONFIGS:
                old_key, _old = self.rendered.popitem(last=False)
                for k in list(self.images.keys()):
                    if k[0] == old_key:
                        self.images.pop(k, None)
            for key, png_bytes in entry["images"].items():
                self.images[(ch, key)] = png_bytes
            while len(self.images) > MAX_TRACKED_CONFIGS * 6:
                self.images.popitem(last=False)

    def get_rendered(self, config_hash: str) -> dict[str, Any] | None:
        with self._cache_lock:
            return self.rendered.get(config_hash)

    def get_image(self, config_hash: str, key: str) -> bytes | None:
        with self._cache_lock:
            return self.images.get((config_hash, key))

    def cleanup(self) -> None:
        with self._clean_lock:
            if self._cleaned:
                return
            self._cleaned = True
        self._stopping.set()
        clear_lock(self.project, expect_pid=os.getpid())
        if self._owns_worker:
            self.worker.close(timeout=8.0)


class PairingHandler(BaseHTTPRequestHandler):
    server_version = "pdfm-pairing/1"
    protocol_version = "HTTP/1.1"

    @property
    def srv(self) -> PairingHTTPServer:
        return self.server  # type: ignore[return-value]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        return

    # -- guards ---------------------------------------------------------
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return False
        return host in {f"{name}:{self.srv.port}" for name in ALLOWED_HOST_NAMES}

    def _origin_ok(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip().lower()
        if not origin:
            return False
        return origin in {f"http://{name}:{self.srv.port}" for name in ALLOWED_HOST_NAMES}

    def _fetch_site_ok(self) -> bool:
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        return site != "cross-site"

    def _token_ok(self, expected: str, header_name: str) -> bool:
        supplied = (self.headers.get(header_name) or "").encode("utf-8")
        return bool(supplied) and hmac.compare_digest(supplied, expected.encode("utf-8"))

    # -- responses ------------------------------------------------------
    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        nonce: str | None = None,
        extra: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        if nonce is not None:
            csp = (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                f"img-src 'self'; connect-src 'self'; font-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
            self.send_header("Content-Security-Policy", csp)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _send_error_json(
        self,
        status: int,
        code: str,
        message: str,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self._send_json(status, error_payload(code, message, hint, details))

    # -- GET ------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._host_ok():
            self._send_error_json(403, "forbidden_host", "Requests must use Host 127.0.0.1:<port> or localhost:<port>.")
            return
        path = unquote(urlsplit(self.path).path)
        if path in ("/", "/index.html"):
            self.srv.touch_activity()
            nonce = secrets.token_urlsafe(18)
            document = page_module.render_live_page(
                nonce=nonce,
                lang=self.srv.lang,
                session_tag=self.srv.session_tag,
                project_title=self.srv.context["title"],
                page_format=self.srv.context["page_format"],
                mode=self.srv.project.mode,
                initial_choice=self.srv.initial_choice,
            )
            self._send(200, document.encode("utf-8"), "text/html; charset=utf-8", nonce=nonce)
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        elif path == "/api/ping":
            self._send_json(200, {"ok": True, "pid": os.getpid(), "session_id": self.srv.session_id})
        elif path == "/api/session":
            self._handle_session_state()
        elif IMG_PATH_RE.match(path):
            m = IMG_PATH_RE.match(path)
            assert m is not None
            data = self.srv.get_image(m.group(1), m.group(2))
            if data is None:
                self._send_error_json(404, "image_not_found", "Preview image is not cached on this server.")
            else:
                self._send(200, data, "image/png")
        elif path.startswith("/api/"):
            self._send_error_json(404, "not_found", f"No API route: {path}")
        else:
            self._send(404, b"Not found.", "text/plain; charset=utf-8")

    def _handle_session_state(self) -> None:
        has_token = self._token_ok(self.srv.token, TOKEN_HEADER)
        payload: dict[str, Any] = {
            "ok": True,
            "session_id": self.srv.session_id,
            "round": self.srv.round,
            "confirmed": self.srv.confirmed is not None,
            "mode": self.srv.project.mode,
        }
        if has_token and self.srv.confirmed is not None:
            payload["receipt"] = self.srv.confirmed
        self._send_json(200, payload)

    # -- POST -----------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        path = unquote(urlsplit(self.path).path)
        if not self._host_ok():
            self._close_and_reject(403, "forbidden_host", "Host header does not match this server.")
            return
        if not self._origin_ok() or not self._fetch_site_ok():
            self._close_and_reject(403, "forbidden_origin", "Cross-origin or Origin-less POST is not accepted.")
            return
        te = (self.headers.get("Transfer-Encoding") or "").strip()
        if te:
            self._close_and_reject(400, "transfer_encoding_rejected", "Transfer-Encoding bodies are not accepted.")
            return
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            self._close_and_reject(411, "content_length_required", "Content-Length header is required.")
            return
        try:
            length = int(raw_len)
        except ValueError:
            self._close_and_reject(400, "content_length_invalid", "Content-Length must be an integer.")
            return
        if length < 0:
            self._close_and_reject(400, "content_length_invalid", "Content-Length must be non-negative.")
            return
        if length > MAX_BODY:
            self._close_and_reject(413, "payload_too_large", f"Request body exceeds {MAX_BODY} bytes.")
            return
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._close_and_reject(415, "unsupported_media_type", "Content-Type must be application/json.")
            return

        # Route-level token guard before reading body.
        if path == "/api/shutdown":
            if not self._token_ok(self.srv.admin_token, SHUTDOWN_HEADER):
                self._close_and_reject(403, "forbidden_shutdown_token", "Valid X-Shutdown-Token header is required.")
                return
        elif path in ("/api/pairing/preview", "/api/pairing/confirm", "/api/pairing/reset"):
            if not self._token_ok(self.srv.token, TOKEN_HEADER):
                self._close_and_reject(403, "forbidden_token", f"Valid {TOKEN_HEADER} header is required.")
                return
        else:
            self._close_and_reject(404, "not_found", f"No route: {path}")
            return

        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") if raw else "{}")
        except (ValueError, UnicodeDecodeError):
            self._send_error_json(400, "pairing_body_invalid", "Request body must be valid UTF-8 JSON.")
            return
        if not isinstance(body, dict):
            self._send_error_json(400, "pairing_body_invalid", "Request JSON body must be an object.")
            return

        try:
            if path == "/api/pairing/preview":
                self._handle_preview(body)
            elif path == "/api/pairing/confirm":
                self._handle_confirm(body)
            elif path == "/api/pairing/reset":
                self._handle_reset(body)
            elif path == "/api/shutdown":
                self._handle_shutdown(body)
            else:
                self._send_error_json(404, "not_found", f"No route: {path}")
        except PdfmError as exc:
            status = 409 if exc.code in ("pairing_not_rendered", "pairing_already_confirmed",
                                        "pairing_stale_round", "pairing_accent_contrast") else 400
            self._send_error_json(status, exc.code, exc.message, exc.hint, exc.details)
        except Exception as exc:  # noqa: BLE001 - render errors reported as structured JSON
            self._send_error_json(500, "pairing_internal_error", f"{type(exc).__name__}: {exc}")

    def _close_and_reject(self, status: int, code: str, message: str) -> None:
        # Reject without reading an unread body; close connection so HTTP/1.1 framing stays clean.
        self.close_connection = True
        self._send_error_json(status, code, message)
        try:
            self.wfile.flush()
        except OSError:
            pass

    def _handle_preview(self, body: dict[str, Any]) -> None:
        self.srv.touch_activity()
        if set(body) - {"choice"}:
            self._send_error_json(400, "pairing_body_invalid", "Preview body accepts only the 'choice' key.",
                                  details={"reason": "unknown_body_field"})
            return
        choice = options.normalize_choice(body.get("choice"))
        context = render_module.context_from_project(self.srv.project, language=self.srv.lang)
        entry = self.srv.worker.render(choice, context, include_jpeg=False)
        self.srv.store_render_entry(entry)
        ch = entry["config_hash"]
        summary = render_module.summary_receipt(entry)
        summary["images"] = {key: f"/preview-img/{ch}/{key}.png" for key in entry["images"]}
        summary["selection_code"] = options.format_code(choice, self.srv.session_tag)
        summary["session_tag"] = self.srv.session_tag
        self._send_json(200, summary)

    def _handle_confirm(self, body: dict[str, Any]) -> None:
        self.srv.touch_activity()
        unknown = sorted(set(body) - CONFIRM_BODY_KEYS)
        if unknown:
            self._send_error_json(400, "pairing_body_invalid",
                                  f"Unexpected confirm body key(s): {', '.join(unknown)}.",
                                  details={"reason": "unknown_body_field", "fields": unknown})
            return
        config_hash = body.get("config_hash")
        event_id = body.get("event_id")
        round_no = body.get("round", self.srv.round)
        if not isinstance(config_hash, str) or not HASH_RE.match(config_hash):
            self._send_error_json(400, "pairing_body_invalid", "config_hash must be a 64-char lowercase hex string.",
                                  details={"reason": "config_hash"})
            return
        if not isinstance(event_id, str) or not EVENT_ID_RE.match(event_id):
            self._send_error_json(400, "pairing_body_invalid",
                                  "event_id must match ^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$.",
                                  details={"reason": "event_id"})
            return
        if type(round_no) is not int:
            self._send_error_json(400, "pairing_body_invalid", "round must be an integer.",
                                  details={"reason": "round"})
            return

        rp = posix(receipt_path(self.srv.project))
        with self.srv.state_lock:
            if self.srv.confirmed is not None:
                if self.srv.confirmed.get("event_id") == event_id:
                    self._send_json(200, {
                        "ok": True, "receipt": self.srv.confirmed, "idempotent": True, "receipt_path": rp,
                    })
                    return
                self._send_error_json(409, "pairing_already_confirmed",
                                      "This round is already confirmed; reopen a new round to revise.",
                                      details={"confirmation_code": self.srv.confirmed.get("confirmation_code")})
                return
            if round_no != self.srv.round:
                self._send_error_json(409, "pairing_stale_round",
                                      f"Round {round_no} is stale; current round is {self.srv.round}.",
                                      details={"current_round": self.srv.round})
                return
            entry = self.srv.get_rendered(config_hash)
            if entry is None:
                self._send_error_json(409, "pairing_not_rendered",
                                      "Confirm requires a config_hash rendered by this server session.",
                                      hint="Click preview for this combination first, then confirm.",
                                      details={"config_hash": config_hash})
                return

            meta = entry["meta"]
            receipt = {
                "schema": options.RECEIPT_SCHEMA,
                "ok": True,
                "project": posix(self.srv.project.root),
                "project_mode": self.srv.project.mode,
                "session_id": self.srv.session_id,
                "session_tag": self.srv.session_tag,
                "round": self.srv.round,
                "event_id": event_id,
                "confirmed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "confirmation_code": make_confirmation_code(),
                "config_hash": config_hash,
                "choice": entry["choice"],
                "style": {k: entry["style"].get(k) for k in ("id", "name", "root", "current_style_id") if entry["style"].get(k) is not None},
                "token_changes_preview": entry["token_changes"],
                "css_rules": entry["css_rules"],
                "content_plan": entry["content_plan"],
                "selection_code": options.format_code(entry["choice"], self.srv.session_tag),
                "preview_meta": {
                    "pages": meta["pages"],
                    "selected_pages": meta["selected_pages"],
                    "printed_labels": meta["printed_labels"],
                    "fonts": meta["fonts"],
                    "static": meta["static"],
                },
            }
            _write_json_atomic(receipt_path(self.srv.project), receipt)
            self.srv.confirmed = receipt
            try:
                append_event(self.srv.project, {"type": "confirmed", "receipt": receipt})
            except OSError:
                # Diagnostic log failure must never split disk receipt, memory state and HTTP 200.
                pass

        self._send_json(200, {"ok": True, "receipt": receipt, "idempotent": False, "receipt_path": rp})

    def _handle_reset(self, body: dict[str, Any]) -> None:
        self.srv.touch_activity()
        if set(body) - RESET_BODY_KEYS:
            self._send_error_json(400, "pairing_body_invalid", "Reset body accepts only 'round'.")
            return
        with self.srv.state_lock:
            round_no = body.get("round", self.srv.round)
            if round_no != self.srv.round:
                self._send_error_json(409, "pairing_stale_round", "Reset round does not match current round.",
                                      details={"current_round": self.srv.round})
                return
            self.srv.round += 1
            self.srv.confirmed = None
            try:
                append_event(self.srv.project, {
                    "type": "reopened",
                    "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "round": self.srv.round,
                    "session_id": self.srv.session_id,
                })
            except OSError:
                pass
        self._send_json(200, {"ok": True, "round": self.srv.round})

    def _handle_shutdown(self, body: dict[str, Any]) -> None:
        self._send_json(200, {"ok": True, "stopping": True})
        try:
            self.wfile.flush()
        except OSError:
            pass
        self.srv._stopping.set()
        threading.Thread(target=self.srv.shutdown, daemon=True).start()


def make_server(
    project: Project,
    port: int = 0,
    *,
    token: str | None = None,
    admin_token: str | None = None,
    idle_seconds: int = DEFAULT_IDLE_SECONDS,
    lang: str | None = None,
    initial_choice: dict[str, Any] | None = None,
    session_tag: str | None = None,
    worker: render_module.RenderWorker | None = None,
) -> PairingHTTPServer:
    """Factory mirroring preview_server.make_server for in-process tests."""
    return PairingHTTPServer(
        project,
        port=port,
        token=token,
        admin_token=admin_token,
        idle_seconds=idle_seconds,
        lang=lang,
        initial_choice=initial_choice,
        session_tag=session_tag,
        worker=worker,
    )


def serve_forever_cleanly(server: PairingHTTPServer, *, write_lock_file: bool = True) -> None:
    """Run ``server.serve_forever`` and always clean worker and lock on exit."""
    try:
        server.start_idle_watcher()
        if write_lock_file:
            write_lock(server.project, server.lock_payload())
        server.serve_forever(poll_interval=0.1)
    finally:
        server.cleanup()
        server.server_close()
