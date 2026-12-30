#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-authoring style pairing: curated bundles, real-PDF preview and receipts.

Subcommands (all support ``--json``):
  catalog    List option whitelists, built-in styles and curated AUTO bundles.
  autopack   Return a validated parameter bundle (``--profile`` or ``--style``).
  preview    Render one choice to PNGs in an isolated temp sandbox + --out dir.
  serve      Start the loopback interactive pairing server (detached by default).
  status     Report server liveness, URL and any saved pairing receipt.
  shutdown   Stop the pairing server recorded in live_preview/pairing/lock.json.
  wait       Block until a pairing receipt exists (exit 0) or timeout (exit 1).
  apply      Apply pairing tokens/overrides/style layer to theme/ and emit content_plan.
  offline    Write a self-contained file:// HTML page with embedded PDF previews.
  parse-code Validate a pasted PDFM1 selection code (CRC32 + closed whitelists).

Ownership boundary: this tool writes only theme tokens/layers (via template_tool
and tokens.save), the marked block in theme/overrides.css, its own receipts under
``<project>/live_preview/pairing/`` and explicit ``--out`` outputs. It never writes
``content/``, ``confirm/``, ``design_spec.md``, ``spec_lock.md`` or ``build/``.
"""

from __future__ import annotations

import json
import argparse
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, console, project as project_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, EXIT_OK, fail  # noqa: E402
from pdfm.paths import posix  # noqa: E402

from pairing_tool import apply as apply_module  # noqa: E402
from pairing_tool import options  # noqa: E402
from pairing_tool import page as page_module  # noqa: E402
from pairing_tool import render as render_module  # noqa: E402
from pairing_tool import server as server_module  # noqa: E402

TOOL = "pairing_tool.py"
READY_TIMEOUT = 15.0
STOP_TIMEOUT = 10.0
DEFAULT_WAIT_TIMEOUT = 900.0


class PairingArgumentParser(argparse.ArgumentParser):
    """ArgumentParser raising PdfmError so --json usage errors emit stdout JSON."""

    def error(self, message: str) -> None:
        fail("pairing_argument_invalid", message)


# ---------------------------------------------------------------------------
# Choice input helpers
# ---------------------------------------------------------------------------

def _load_json_arg(value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError as exc:
        fail("pairing_choice_invalid", f"--choice is not valid JSON: {exc}",
             details={"reason": "json"})


def _apply_set_overrides(raw: dict[str, Any], pairs: list[str] | None) -> dict[str, Any]:
    merged = dict(raw)
    for item in pairs or []:
        if "=" not in item:
            fail("pairing_choice_invalid", f"--set expects field=value, got '{item}'.",
                 details={"reason": "set_format"})
        key, value = item.split("=", 1)
        key = key.strip()
        if key not in options.CHOICE_KEYS:
            fail("pairing_choice_invalid", f"--set field '{key}' is not a known pairing field.",
                 details={"reason": "unknown_field", "field": key})
        if key in ("cover_page", "toc_page", "bookmarks"):
            if value.lower() in ("true", "1", "yes"):
                merged[key] = True
            elif value.lower() in ("false", "0", "no"):
                merged[key] = False
            else:
                fail("pairing_choice_invalid", f"--set {key} expects true or false.",
                     details={"reason": "bool", "field": key})
        elif key == "toc_depth":
            try:
                merged[key] = int(value)
            except ValueError:
                fail("pairing_choice_invalid", "--set toc_depth expects an integer 1..3.",
                     details={"reason": "toc_depth"})
        else:
            merged[key] = value
    return merged


def _resolve_choice_input(
    args: argparse.Namespace,
    project: project_module.Project | None = None,
) -> dict[str, Any]:
    sources = [
        name for name in ("choice", "choice_file", "from_receipt", "code", "profile")
        if getattr(args, name, None)
    ]
    if len(sources) > 1:
        fail("pairing_source_conflict", "Pass only one choice source flag.",
             details={"sources": sources})
    raw: dict[str, Any]
    if getattr(args, "choice", None):
        loaded = _load_json_arg(args.choice)
        if not isinstance(loaded, dict):
            fail("pairing_choice_invalid", "--choice must decode to a JSON object.",
                 details={"reason": "not_object"})
        raw = loaded
    elif getattr(args, "choice_file", None):
        p = Path(args.choice_file).expanduser()
        if not p.is_file():
            fail("pairing_choice_file_missing", f"--choice-file does not exist: {p}")
        try:
            loaded = json.loads(p.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            fail("pairing_choice_invalid", f"--choice-file is not valid JSON: {exc}",
                 details={"reason": "json"})
        if not isinstance(loaded, dict):
            fail("pairing_choice_invalid", "--choice-file must contain a JSON object.",
                 details={"reason": "not_object"})
        raw = loaded
    elif getattr(args, "from_receipt", False):
        if project is None:
            fail("project_required", "--from-receipt requires a project path.")
        receipt = server_module.read_receipt(project)
        if receipt is None:
            fail("pairing_receipt_missing",
                 f"No valid pairing receipt at {server_module.receipt_path(project)}.",
                 hint="Confirm in the pairing page first, or pass --choice / --code / --profile.")
        raw = receipt["choice"]
    elif getattr(args, "code", None):
        parsed = options.parse_code(args.code, expected_session=getattr(args, "expected_session", None))
        raw = parsed["choice"]
    elif getattr(args, "profile", None):
        raw = options.bundle_choice(args.profile)
    else:
        raw = {}
    merged = _apply_set_overrides(raw, getattr(args, "set_pairs", None))
    return options.normalize_choice(merged)


# ---------------------------------------------------------------------------
# Read-only / pure commands
# ---------------------------------------------------------------------------

def cmd_catalog(args: argparse.Namespace) -> int:
    emit(options.catalog_payload(), args.json)
    return EXIT_OK


def cmd_autopack(args: argparse.Namespace) -> int:
    if args.profile and args.style:
        fail("pairing_source_conflict", "Pass either --profile or --style to autopack, not both.")
    profile = args.profile
    if args.style:
        choice = options.bundle_for_style(args.style)
        profile = options.STYLE_TO_BUNDLE.get(args.style)
    else:
        choice = options.bundle_choice(args.profile or "report")
        profile = args.profile or "report"
    choice = _apply_set_overrides(choice, args.set_pairs)
    entry = options.resolve_style_entry(choice["style"])
    reasons = list(options.BUNDLES[profile]["reasons"]) if profile in options.BUNDLES else []
    payload = {
        "ok": True,
        "schema": options.SCHEMA,
        "profile": profile,
        "choice": choice,
        "style": entry,
        "token_overrides": options.token_overrides_for(choice),
        "reasons": reasons,
    }
    emit(payload, args.json)
    return EXIT_OK


def cmd_parse_code(args: argparse.Namespace) -> int:
    text = args.code_text
    if args.file:
        p = Path(args.file).expanduser()
        if not p.is_file():
            fail("pairing_choice_file_missing", f"--file does not exist: {p}")
        try:
            text = p.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            fail("pairing_code_invalid", f"--file is not valid UTF-8 text: {exc}",
                 details={"reason": "format"})
        except OSError as exc:
            fail("pairing_choice_file_missing", f"Could not read --file {p}: {exc}")
    if not text:
        fail("pairing_code_invalid", "Pass a PDFM1 code argument or --file.",
             details={"reason": "missing"})
    parsed = options.parse_code(text, expected_session=args.expected_session)
    parsed["style_entry"] = options.resolve_style_entry(parsed["choice"]["style"])
    parsed["token_overrides"] = options.token_overrides_for(parsed["choice"])
    emit(parsed, args.json)
    return EXIT_OK


# ---------------------------------------------------------------------------
# Preview (CLI, headless one-shot)
# ---------------------------------------------------------------------------

def cmd_preview(args: argparse.Namespace) -> int:
    project = project_module.load(args.project) if args.project else None
    if project is None and not args.out:
        fail("pairing_out_required", "preview without --project requires --out DIR.")
    choice = _resolve_choice_input(args, project)
    ctx = render_module.context_from_project(project, language=args.lang, title=args.title)
    worker = render_module.RenderWorker()
    try:
        entry = worker.render(choice, ctx, include_jpeg=False, timeout=args.timeout)
    finally:
        worker.close()

    base_out = (Path(args.out).expanduser() if args.out else server_module.pairing_dir(project) / "previews").resolve()
    target = base_out / entry["config_hash"][:16]
    target.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    for key, png_bytes in entry["images"].items():
        fp = target / f"{key}.png"
        fp.write_bytes(png_bytes)
        written[key] = posix(fp)
    summary = render_module.summary_receipt(entry)
    summary["files"] = written
    summary["directory"] = posix(target)
    summary["context"] = {k: ctx[k] for k in ("title", "language", "page_format")}
    if project is not None:
        project.record(TOOL, sys.argv[1:], {
            "action": "preview",
            "style": choice["style"],
            "config_hash": entry["config_hash"][:16],
            "pages": entry["meta"]["pages"],
            "type3": entry["meta"]["fonts"]["type3_count"],
        })
    emit(summary, args.json)
    return EXIT_OK


# ---------------------------------------------------------------------------
# Server lifecycle: serve / status / shutdown / wait
# ---------------------------------------------------------------------------

def _browser_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}#token={token}"


def _pid_alive(pid: int) -> bool:
    """Return True when a process with this pid currently exists (Windows-safe)."""
    pid = int(pid)
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _ping_matches(ping: dict[str, Any] | None, *, session_id: str | None, pid: int) -> bool:
    if ping is None or not session_id:
        return False
    return ping.get("session_id") == session_id and ping.get("pid") == pid


def _pid_ended(pid: int, port: int) -> bool:
    """True only when the recorded pid exited and nothing answers on its port."""
    return (not _pid_alive(pid)) and server_module.ping_server(port, timeout=0.5) is None


def _wait_server_gone(pid: int, port: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    consecutive = 0
    while True:
        if _pid_ended(pid, port):
            consecutive += 1
            if consecutive >= 2 or time.monotonic() >= deadline:
                return True
        else:
            consecutive = 0
            if time.monotonic() >= deadline:
                return False
        time.sleep(0.2)


def _terminate_child(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    else:
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


def _require_valid_port(port: int) -> int:
    value = int(port)
    if not (0 <= value <= 65535):
        fail("pairing_port_invalid", "--port must be between 0 and 65535.")
    return value


def _initial_serve_choice(args: argparse.Namespace) -> dict[str, Any]:
    raw = dict(options.bundle_choice(args.profile)) if args.profile else dict(options.DEFAULT_CHOICE)
    style = getattr(args, "style", None)
    if style:
        if style not in options.style_catalog_ids():
            fail("pairing_style_unknown", f"Unknown built-in style preset '{style}'.")
        raw["style"] = style
    return options.normalize_choice(raw)


def _running_lock_info(project: project_module.Project) -> tuple[dict[str, Any] | None, bool]:
    lock = server_module.read_lock(project)
    if not lock:
        return None, False
    pid = int(lock["pid"])
    expected_session = lock.get("session_id")
    if not expected_session or not _pid_alive(pid):
        return lock, False
    ping = server_module.ping_server(int(lock["port"]), timeout=1.0)
    if not _ping_matches(ping, session_id=expected_session, pid=pid):
        return lock, False
    return lock, True


def _start_background(project: project_module.Project, args: argparse.Namespace) -> dict[str, Any]:
    port = _require_valid_port(args.port)
    lock, alive = _running_lock_info(project)
    if lock and alive:
        base_url = str(lock.get("url") or f"http://127.0.0.1:{lock['port']}/")
        token = str(lock.get("token") or "")
        payload = {
            "ok": True,
            "action": "serve",
            "reused": True,
            "pid": lock["pid"],
            "port": lock["port"],
            "base_url": base_url,
            "url": _browser_url(base_url, token) if token else base_url,
            "session_id": lock.get("session_id"),
            "session_tag": lock.get("session_tag"),
            "receipt_path": posix(server_module.receipt_path(project)),
            "lock": posix(server_module.lock_path(project)),
            "idle_seconds": int(lock.get("idle_seconds", args.idle_seconds)),
            "mode": project.mode,
        }
        if not args.no_browser and payload["url"]:
            webbrowser.open(payload["url"], new=1)
        return payload
    if lock and not alive:
        server_module.clear_lock(project, expect_pid=int(lock["pid"]))

    token = os.environ.get(server_module.TOKEN_ENV) or secrets.token_hex(16)
    admin_token = os.environ.get(server_module.ADMIN_TOKEN_ENV) or secrets.token_hex(16)

    # Choose a free port in the parent when port=0 (mirrors preview_server.py).
    chosen_port = port
    if chosen_port == 0:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            chosen_port = int(s.getsockname()[1])

    session_tag = args.session_tag or secrets.token_hex(4)
    if not options.SESSION_TAG_RE.match(session_tag):
        fail("pairing_session_invalid", "--session-tag must match ^[a-z0-9]{4,16}$.")

    entry_script = Path(__file__).resolve()
    child_cmd = [
        sys.executable, "-B", str(entry_script), "serve", str(project.root),
        "--foreground", "--port", str(chosen_port),
        "--idle-seconds", str(int(args.idle_seconds)),
        "--lang", str(args.lang or project.document.get("language") or "zh-CN"),
        "--session-tag", session_tag,
    ]
    if args.profile:
        child_cmd += ["--profile", str(args.profile)]
    if getattr(args, "style", None):
        child_cmd += ["--style", str(args.style)]
    env = dict(os.environ)
    env[server_module.TOKEN_ENV] = token
    env[server_module.ADMIN_TOKEN_ENV] = admin_token
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        # Never inherit caller cwd: a live process locks its cwd on Windows.
        "cwd": tempfile.gettempdir(),
        "env": env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(child_cmd, **popen_kwargs)

    deadline = time.monotonic() + READY_TIMEOUT
    ping: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            server_module.clear_lock(project, expect_pid=proc.pid)
            fail("pairing_start_failed", f"Pairing server exited early (code {proc.returncode}).",
                 hint="Run with --foreground to see the error output.")
        candidate = server_module.ping_server(chosen_port, timeout=1.0)
        if candidate is not None and candidate.get("pid") == proc.pid and proc.poll() is None:
            ping = candidate
            break
        time.sleep(0.1)
    if ping is None:
        _terminate_child(proc)
        server_module.clear_lock(project, expect_pid=proc.pid)
        fail("pairing_start_failed", "Pairing server did not answer /api/ping within 15 seconds.")

    base_url = f"http://127.0.0.1:{chosen_port}/"
    view_url = _browser_url(base_url, token)
    # Parent writes the lock record atomically (mirrors preview_server start_background).
    server_module.write_lock(project, {
        "pid": proc.pid,
        "port": chosen_port,
        "url": base_url,
        "started": datetime.now().astimezone().isoformat(timespec="seconds"),
        "session_id": ping.get("session_id"),
        "session_tag": session_tag,
        "idle_seconds": int(args.idle_seconds),
        "token": token,
        "admin_token": admin_token,
    })
    if not args.no_browser:
        try:
            webbrowser.open(view_url, new=1)
        except Exception:  # noqa: BLE001 - browser open is best effort
            pass

    project.record(TOOL, sys.argv[1:], {
        "action": "serve", "port": chosen_port, "pid": proc.pid, "reused": False,
    })
    return {
        "ok": True,
        "action": "serve",
        "reused": False,
        "pid": proc.pid,
        "port": chosen_port,
        "base_url": base_url,
        "url": view_url,
        "session_id": ping.get("session_id"),
        "session_tag": session_tag,
        "receipt_path": posix(server_module.receipt_path(project)),
        "lock": posix(server_module.lock_path(project)),
        "idle_seconds": int(args.idle_seconds),
        "mode": project.mode,
    }


def _run_foreground(project: project_module.Project, args: argparse.Namespace) -> int:
    token = os.environ.get(server_module.TOKEN_ENV) or secrets.token_hex(16)
    admin_token = os.environ.get(server_module.ADMIN_TOKEN_ENV) or secrets.token_hex(16)
    session_tag = args.session_tag or secrets.token_hex(4)
    if not options.SESSION_TAG_RE.match(session_tag):
        fail("pairing_session_invalid", "--session-tag must match ^[a-z0-9]{4,16}$.")
    initial = _initial_serve_choice(args)
    server = server_module.make_server(
        project,
        port=int(args.port),
        token=token,
        admin_token=admin_token,
        idle_seconds=int(args.idle_seconds),
        lang=args.lang,
        initial_choice=initial,
        session_tag=session_tag,
    )
    if not args.no_browser:
        view_url = _browser_url(server.url, token)
        try:
            webbrowser.open(view_url, new=1)
        except Exception:  # noqa: BLE001
            pass
    if args.json:
        console.note(f"pairing server listening on {server.url}")
    server_module.serve_forever_cleanly(server, write_lock_file=True)
    return EXIT_OK


def cmd_serve(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    _require_valid_port(args.port)
    _initial_serve_choice(args)
    if args.foreground:
        return _run_foreground(project, args)
    payload = _start_background(project, args)
    emit(payload, args.json, human=f"Pairing workbench: {payload['url']}")
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    lock, alive = _running_lock_info(project)
    receipt = server_module.read_receipt(project)
    base_url = (lock or {}).get("url")
    token = (lock or {}).get("token")
    url = _browser_url(str(base_url), str(token)) if (alive and base_url and token) else base_url
    payload: dict[str, Any] = {
        "ok": True,
        "running": alive,
        "pid": lock.get("pid") if lock else None,
        "port": lock.get("port") if lock else None,
        "base_url": base_url,
        "url": url,
        "session_id": (lock or {}).get("session_id"),
        "receipt_path": posix(server_module.receipt_path(project)),
        "has_receipt": receipt is not None,
        "receipt": receipt,
    }
    emit(payload, args.json)
    return EXIT_OK


def cmd_shutdown(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    lock = server_module.read_lock(project)
    if not lock:
        emit({"ok": True, "stopped": False, "note": "no pairing server recorded"}, args.json)
        return EXIT_OK
    pid = int(lock["pid"])
    port = int(lock["port"])
    expected_session = lock.get("session_id")

    if not expected_session:
        if _pid_ended(pid, port):
            server_module.clear_lock(project, expect_pid=pid)
            emit({
                "ok": True, "stopped": False, "forced": False,
                "lock_removed": not server_module.lock_path(project).is_file(),
                "note": "lock had no session_id; stale lock for an exited pid removed",
            }, args.json)
            return EXIT_OK
        emit({
            "ok": True, "stopped": False, "forced": False, "lock_removed": False,
            "note": "lock has no session_id; refusing to signal an unverified process",
        }, args.json)
        return EXIT_OK

    # Initial ping: retry transient timeouts instead of skipping polite shutdown.
    ping: dict[str, Any] | None = None
    for attempt in range(3):
        ping = server_module.ping_server(port, timeout=1.0)
        if ping is not None:
            break
        if attempt < 2:
            time.sleep(0.3)

    if ping is not None and not _ping_matches(ping, session_id=expected_session, pid=pid):
        # Port answers but belongs to another process/session: never signal it.
        cleared = server_module.clear_lock(project, expect_pid=pid)
        project.record(TOOL, sys.argv[1:], {"action": "shutdown", "pid": pid, "forced": False, "result": "foreign_port"}, status="ok")
        emit({
            "ok": True, "stopped": False, "forced": False, "lock_removed": cleared,
            "note": "port or session_id does not match lock; stale lock removed without killing",
        }, args.json)
        return EXIT_OK

    forced = False
    if not _wait_server_gone(pid, port, 0.5):
        origin = f"http://127.0.0.1:{port}"
        polite_deadline = time.monotonic() + STOP_TIMEOUT
        for _attempt in range(3):
            p_now = server_module.ping_server(port, timeout=1.0)
            if p_now is not None and not _ping_matches(p_now, session_id=expected_session, pid=pid):
                break
            refused = False
            try:
                status_code, _payload = server_module.http_request_local(
                    port, "POST", "/api/shutdown", body={},
                    headers={
                        "Origin": origin,
                        "X-Shutdown-Token": str(lock.get("admin_token") or ""),
                    },
                    timeout=3.0,
                )
                # A 4xx answer proves the server is reachable and rejected our admin
                # token; retrying cannot succeed, fall through to verified-pid fallback.
                if 400 <= int(status_code) < 500:
                    refused = True
            except Exception:  # noqa: BLE001 - retry below
                pass
            if refused:
                break
            remaining = polite_deadline - time.monotonic()
            if remaining <= 0 or _wait_server_gone(pid, port, min(4.0, max(0.5, remaining))):
                break

        # Last resort only: re-verify session_id AND pid immediately before signal.
        if not _pid_ended(pid, port):
            p_now = server_module.ping_server(port, timeout=1.0)
            if _ping_matches(p_now, session_id=expected_session, pid=pid) and _pid_alive(pid):
                p_verify = server_module.ping_server(port, timeout=1.0)
                if _ping_matches(p_verify, session_id=expected_session, pid=pid):
                    try:
                        os.kill(pid, signal.SIGTERM)
                        forced = True
                    except OSError:
                        pass
                    _wait_server_gone(pid, port, 3.0)

    if _pid_ended(pid, port):
        server_module.clear_lock(project, expect_pid=pid)
        cleared = not server_module.lock_path(project).is_file()
        project.record(TOOL, sys.argv[1:], {"action": "shutdown", "pid": pid, "forced": forced}, status="ok")
        emit({"ok": True, "stopped": True, "forced": forced, "lock_removed": cleared}, args.json)
        return EXIT_OK

    project.record(TOOL, sys.argv[1:], {"action": "shutdown", "pid": pid, "forced": forced, "result": "still_running"}, status="ok")
    emit({
        "ok": True, "stopped": False, "forced": forced, "lock_removed": False,
        "note": "server still running or identity unverified; lock kept",
    }, args.json)
    return EXIT_OK


def cmd_wait(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    timeout = float(args.timeout)
    if timeout <= 0:
        fail("pairing_timeout_invalid", "--timeout must be a positive number of seconds.")
    since = float(args.since_ts) if args.since_ts is not None else None
    deadline = time.monotonic() + timeout
    session_filter = args.session_id
    round_filter = args.round
    receipt: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        candidate = server_module.read_receipt(project)
        if candidate is not None:
            ok = True
            if session_filter and candidate.get("session_id") != session_filter:
                ok = False
            if round_filter is not None and candidate.get("round") != round_filter:
                ok = False
            if since is not None:
                # Confirm only receipts written or modified after --since-ts epoch seconds.
                try:
                    mtime = server_module.receipt_path(project).stat().st_mtime
                    if mtime < since:
                        ok = False
                except OSError:
                    ok = False
            if ok:
                receipt = candidate
                break
        time.sleep(0.25)

    if receipt is None:
        payload = {
            "ok": False,
            "status": "unconfirmed",
            "reason": "timeout",
            "timeout": timeout,
            "session_id": session_filter,
            "receipt_path": posix(server_module.receipt_path(project)),
        }
        project.record(TOOL, sys.argv[1:], {"action": "wait", "result": "timeout"}, status="timeout")
        emit(payload, args.json, human=f"No pairing confirmation within {timeout:.0f}s; nothing applied.")
        return EXIT_CHECK_FAILED

    project.record(TOOL, sys.argv[1:], {
        "action": "wait", "result": "confirmed",
        "confirmation_code": receipt.get("confirmation_code"),
        "config_hash": str(receipt.get("config_hash", ""))[:16],
    })
    emit({
        "ok": True,
        "status": "confirmed",
        "receipt": receipt,
        "receipt_path": posix(server_module.receipt_path(project)),
    }, args.json, human=f"Pairing confirmed: {receipt.get('confirmation_code')}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# Apply / offline
# ---------------------------------------------------------------------------

def cmd_apply(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    choice = _resolve_choice_input(args, project)
    receipt = apply_module.apply_choice(
        project, choice,
        install_style=not args.no_style_layer,
        write_css=not args.no_css,
        argv=sys.argv[1:],
    )
    emit(receipt, args.json, human=_apply_human(receipt))
    return EXIT_OK


def _apply_human(receipt: dict[str, Any]) -> str:
    lines = [
        f"Applied pairing to: {receipt['project']}",
        f"Style: {receipt['style'].get('name')} ({receipt['style'].get('id')})",
        f"Token changes: {len(receipt['token_changes'])}",
    ]
    for item in receipt["token_changes"][:20]:
        lines.append(f"  {item['path']}: {item['before']} -> {item['after']}")
    cp = receipt["content_plan"]
    lines.append(f"Content plan (Executor authors files): cover={cp['cover']['action']}, toc={cp['toc']['action']} (depth={cp['toc']['depth']})")
    lines.append("Never writes content/, confirm/, design_spec.md or build/.")
    return "\n".join(lines)


def cmd_offline(args: argparse.Namespace) -> int:
    out = Path(args.out).expanduser()
    if out.exists() and out.is_dir():
        fail("pairing_output_invalid", f"--out points to a directory: {out}")
    if out.suffix.lower() != ".html":
        fail("pairing_output_invalid", "--out must end with .html.")
    if out.exists() and not args.force:
        fail("pairing_output_exists", f"Output file already exists: {out}",
             hint="Pass --force to overwrite this previously generated HTML.")
    project = project_module.load(args.project) if args.project else None
    session_tag = args.session_tag or secrets.token_hex(4)
    if not options.SESSION_TAG_RE.match(session_tag):
        fail("pairing_session_invalid", "--session-tag must match ^[a-z0-9]{4,16}$.")
    initial = options.bundle_choice(args.profile) if args.profile else options.bundle_choice("report")
    lang = args.lang or (str(project.document.get("language")) if project else "zh-CN")
    ctx = render_module.context_from_project(project, language=lang, title=args.title)

    samples: dict[str, dict[str, Any]] = {}
    worker = render_module.RenderWorker()
    try:
        for entry in options.builtin_style_entries():
            sid = entry["id"]
            choice = options.bundle_for_style(sid)
            rendered = worker.render(choice, ctx, include_jpeg=True, timeout=args.timeout)
            samples[sid] = {"jpegs": rendered["jpegs"]}
    finally:
        worker.close()
    html_text = page_module.render_offline_page(
        lang=lang,
        session_tag=session_tag,
        samples=samples,
        initial_choice=initial,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8", newline="\n")
    if project is not None:
        project.record(TOOL, sys.argv[1:], {
            "action": "offline", "styles": len(samples), "bytes": out.stat().st_size,
        })
    emit({
        "ok": True,
        "schema": options.SCHEMA,
        "out": posix(out.resolve()),
        "bytes": out.stat().st_size,
        "styles": sorted(samples.keys()),
        "session_tag": session_tag,
        "mode": "offline_static_file",
    }, args.json)
    return EXIT_OK


# ---------------------------------------------------------------------------
# Parser and main
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = PairingArgumentParser(
        prog="pairing_tool.py",
        description="Pre-authoring style pairing: real-PDF preview, AUTO parameter bundles and receipts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_json(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true", help="Emit machine-readable JSON receipt on stdout.")

    def add_choice_flags(p: argparse.ArgumentParser, *, include_from_receipt: bool = False) -> None:
        p.add_argument("--choice", help="JSON object of pairing fields (validated against closed whitelists).")
        p.add_argument("--choice-file", help="Path to a JSON file containing the pairing choice.")
        if include_from_receipt:
            p.add_argument("--from-receipt", action="store_true", help="Use live_preview/pairing/receipt.json.")
        p.add_argument("--code", help="A pasted PDFM1 selection code (CRC32 and whitelist checked).")
        p.add_argument("--expected-session", help="Expected session tag for --code validation.")
        p.add_argument("--profile", help="Curated bundle profile id (see catalog).")
        p.add_argument("--set", dest="set_pairs", action="append", default=[],
                       metavar="FIELD=VALUE", help="Override one choice field after loading it (repeatable).")

    p = sub.add_parser("catalog", help="List option whitelists, built-in styles and bundles.")
    add_json(p)
    p.set_defaults(func=cmd_catalog)

    p = sub.add_parser("autopack", help="Return a curated parameter bundle.")
    p.add_argument("--profile", help="Bundle profile id (report, consulting, academic, technical, editorial, swiss).")
    p.add_argument("--style", help="Built-in style preset id; returns its safe matching bundle.")
    p.add_argument("--set", dest="set_pairs", action="append", default=[], metavar="FIELD=VALUE")
    add_json(p)
    p.set_defaults(func=cmd_autopack)

    p = sub.add_parser("preview", help="Render real PDF preview PNGs for one choice into an out directory.")
    p.add_argument("--project", help="Project directory for context/layers (renders in a temp sandbox, never in project build/).")
    add_choice_flags(p)
    p.add_argument("--out", help="Output parent directory (a <hash> subfolder is created).")
    p.add_argument("--lang", help="Sample content language tag (default: project language or zh-CN).")
    p.add_argument("--title", help="Override cover preview title.")
    p.add_argument("--timeout", type=float, default=120.0, help="Max seconds to wait for render.")
    add_json(p)
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("serve", help="Start loopback pairing server (detached by default).")
    p.add_argument("project", help="Project directory created by pdf_project.py init.")
    p.add_argument("--port", type=int, default=0, help="Port on 127.0.0.1 (0 = pick a free port).")
    p.add_argument("--idle-seconds", type=int, default=server_module.DEFAULT_IDLE_SECONDS,
                   help="Auto-shutdown after this many idle seconds (0 disables idle timeout).")
    p.add_argument("--lang", help="Interface/sample language tag (default: project document.language).")
    p.add_argument("--profile", help="Initial bundle profile loaded into the page.")
    p.add_argument("--style", help="Built-in style preset id for initial choice.style (defaults other fields from --profile or defaults).")
    p.add_argument("--session-tag", help="4-16 lowercase alphanumeric tag for PDFM1 codes (default: random).")
    p.add_argument("--no-browser", action="store_true", help="Do not open the human's default browser.")
    p.add_argument("--foreground", action="store_true", help="Run server in this process (blocking).")
    add_json(p)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("status", help="Report pairing server state and saved receipt.")
    p.add_argument("project", help="Project directory.")
    add_json(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("shutdown", help="Stop the pairing server recorded in lock.json (idempotent).")
    p.add_argument("project", help="Project directory.")
    add_json(p)
    p.set_defaults(func=cmd_shutdown)

    p = sub.add_parser("wait", help="Wait for a pairing receipt; exit 0 on confirm, exit 1 on timeout.")
    p.add_argument("project", help="Project directory.")
    p.add_argument("--timeout", type=float, default=DEFAULT_WAIT_TIMEOUT, help="Max seconds to wait (default 900).")
    p.add_argument("--session-id", help="Only accept a receipt with this session_id.")
    p.add_argument("--round", type=int, default=None, help="Only accept a receipt with this round number.")
    p.add_argument("--since-ts", type=float, default=None,
                   help="Only accept a receipt file modified at or after this Unix epoch timestamp.")
    add_json(p)
    p.set_defaults(func=cmd_wait)

    p = sub.add_parser("apply", help="Apply pairing choice to theme.json / style layer / managed overrides.css block.")
    p.add_argument("project", help="Project directory.")
    add_choice_flags(p, include_from_receipt=True)
    p.add_argument("--no-style-layer", action="store_true", help="Do not apply a style workspace layer; only token/CSS overrides.")
    p.add_argument("--no-css", action="store_true", help="Do not write the managed overrides.css block.")
    add_json(p)
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("offline", help="Generate a self-contained file:// HTML page with embedded PDF page images.")
    p.add_argument("--out", required=True, help="Destination .html file (refuses existing file unless --force).")
    p.add_argument("--project", help="Optional project for document title/language context.")
    p.add_argument("--lang", help="UI and sample language tag.")
    p.add_argument("--title", help="Override cover sample title.")
    p.add_argument("--profile", help="Initial bundle selected in the offline page.")
    p.add_argument("--session-tag", help="4-16 lowercase alphanumeric tag embedded in PDFM1 codes.")
    p.add_argument("--force", action="store_true", help="Allow overwriting an existing generated HTML at --out.")
    p.add_argument("--timeout", type=float, default=180.0, help="Max seconds per style sample render.")
    add_json(p)
    p.set_defaults(func=cmd_offline)

    p = sub.add_parser("parse-code", help="Validate and normalize a pasted PDFM1 selection code.")
    p.add_argument("code_text", nargs="?", help="The PDFM1 selection code line (or text containing one PDFM1 line).")
    p.add_argument("--file", help="Read the code from a UTF-8 text file.")
    p.add_argument("--expected-session", help="Require this session tag in the code.")
    add_json(p)
    p.set_defaults(func=cmd_parse_code)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
