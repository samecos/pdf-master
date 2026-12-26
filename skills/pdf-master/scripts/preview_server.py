#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional local live preview with annotations for a pdf-master project.

    python preview_server.py <project> [--port 0] [--no-browser] [--json]
    python preview_server.py <project> --foreground [--port 0] [--no-browser] [--json]
    python preview_server.py <project> --shutdown [--json]

By default a detached server is started in the background, its URL is printed
and ``live_preview/lock.json`` records ``{"pid", "port", "url", "started", "token"}``.
The server binds to 127.0.0.1 only and is a convenience for a human reviewer:
it shows ``validation/preview/pages/pNNN.png`` and appends notes to
``live_preview/annotations.jsonl``. It never edits content or documents; read
the notes back with ``check_annotations.py <project>``.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.project import Project, load  # noqa: E402
from preview_server import server as server_module, state as state_module, store  # noqa: E402

TOOL = "preview_server.py"
TOKEN_ENV = "PDFM_PREVIEW_TOKEN"
LOCK_NAME = "lock.json"
READY_TIMEOUT = 10.0
STOP_TIMEOUT = 5.0
_OPENER = urlrequest.build_opener(urlrequest.ProxyHandler({}))


def now_iso() -> str:
    """Return the current local time as an ISO-8601 string."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def lock_path(project: Project) -> Path:
    return project.live_preview / LOCK_NAME


def read_lock(project: Project) -> dict[str, Any] | None:
    """Return the parsed lock record, or ``None`` when missing or unusable."""
    path = lock_path(project)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        pid = int(data.get("pid"))
        port = int(data.get("port"))
    except (TypeError, ValueError):
        return None
    if pid <= 0 or not 0 < port <= 65535:
        return None
    return {
        "pid": pid,
        "port": port,
        "url": str(data.get("url") or f"http://127.0.0.1:{port}/"),
        "started": str(data.get("started") or ""),
        "token": str(data.get("token") or ""),
    }


def write_lock_file(project: Project, pid: int, port: int, started: str, token: str) -> Path:
    """Atomically write ``live_preview/lock.json`` and return its path."""
    project.live_preview.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": int(pid),
        "port": int(port),
        "url": f"http://127.0.0.1:{int(port)}/",
        "started": started,
        "token": token,
    }
    path = lock_path(project)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    return path


def remove_lock(project: Project, expect_pid: int | None = None) -> bool:
    """Remove the lock file when it is ours (or unconditionally when pid is not given)."""
    path = lock_path(project)
    if not path.is_file():
        return False
    if expect_pid is not None:
        info = read_lock(project)
        if info is not None and info["pid"] != expect_pid:
            return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def pid_alive(pid: int) -> bool:
    """Return True when a process with this pid currently exists."""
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
        process_query_limited_information = 0x1000
        still_active = 259
        handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
        if not handle:
            return False
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == still_active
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


def ping(url: str, timeout: float = 0.8) -> dict[str, Any] | None:
    """Return the ``/api/ping`` body when the server answers, else ``None``."""
    try:
        with _OPENER.open(f"{url.rstrip('/')}/api/ping", timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - any network/JSON failure means "not answering"
        return None
    if isinstance(data, dict) and data.get("ok"):
        return data
    return None


def free_port() -> int:
    """Ask the OS for an unused localhost port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def open_browser_url(url: str) -> None:
    """Best-effort default browser launch; failures are ignored on purpose."""
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 - a missing browser must never fail the command
        pass


def start_background(project: Project, port: int, token: str) -> dict[str, Any]:
    """Spawn a detached ``--serve`` child and wait until it answers ``/api/ping``."""
    chosen = port if port > 0 else free_port()
    command = [sys.executable, str(Path(__file__).resolve()), str(project.root), "--serve", "--port", str(chosen)]
    env = dict(os.environ)
    env[TOKEN_ENV] = token
    env["PYTHONUTF8"] = "1"
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        # Never inherit the caller's cwd: on Windows a live process locks its cwd.
        "cwd": tempfile.gettempdir(),
        "env": env,
    }
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    process = subprocess.Popen(command, **options)
    url = f"http://127.0.0.1:{chosen}/"
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline:
        info = ping(url, timeout=0.5)
        if info is not None:
            try:
                pid = int(info.get("pid") or process.pid)
            except (TypeError, ValueError):
                pid = process.pid
            return {"pid": pid, "port": chosen, "url": url}
        code = process.poll()
        if code is not None:
            fail(
                "preview_start_failed",
                f"Preview server exited before becoming ready (exit code {code}).",
                hint="Run with --foreground to see the error, or pass --port 0 for a free port.",
                details={"port": chosen},
            )
        time.sleep(0.1)
    try:
        process.kill()
    except Exception:  # noqa: BLE001 - best-effort cleanup of our own child
        pass
    fail(
        "preview_start_failed",
        f"Preview server did not answer {url} within {READY_TIMEOUT:.0f}s.",
        hint="Run with --foreground to see diagnostics, or pass another --port.",
        details={"port": chosen},
    )


def stop_server(project: Project) -> dict[str, Any]:
    """Stop the server recorded in lock.json; idempotent when nothing is running."""
    info = read_lock(project)
    if info is None:
        if lock_path(project).is_file():
            remove_lock(project)
            return {"stopped": False, "note": "unreadable lock removed"}
        return {"stopped": False, "note": "no live preview recorded"}
    if not (pid_alive(info["pid"]) and ping(info["url"]) is not None):
        remove_lock(project, expect_pid=info["pid"])
        return {"stopped": False, "note": "stale lock removed", "stale_pid": info["pid"], "url": info["url"]}

    request = urlrequest.Request(
        info["url"].rstrip("/") + "/api/shutdown",
        data=b"{}",
        method="POST",
        headers={"Content-Type": "application/json", "X-Preview-Token": info["token"]},
    )
    try:
        with _OPENER.open(request, timeout=2.0) as response:
            response.read()
    except Exception:  # noqa: BLE001 - fall through to the polling check below
        pass

    forced = False
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline and ping(info["url"], timeout=0.4) is not None:
        time.sleep(0.1)
    if ping(info["url"], timeout=0.4) is not None:
        # The server ignored the polite request; terminate the recorded process.
        forced = True
        try:
            os.kill(info["pid"], signal.SIGTERM)
        except OSError:
            pass
        kill_deadline = time.monotonic() + 2.0
        while time.monotonic() < kill_deadline and ping(info["url"], timeout=0.3) is not None:
            time.sleep(0.1)
    remove_lock(project, expect_pid=info["pid"])
    return {"stopped": True, "pid": info["pid"], "url": info["url"], "forced": forced}


def run_server(
    project: Project,
    port: int,
    token: str,
    *,
    write_lock: bool,
    open_browser: bool,
    json_mode: bool,
) -> int:
    """Bind, announce, and serve until interrupted or shut down via the API."""
    try:
        httpd = server_module.make_server(project, port=port, token=token)
    except OSError as exc:
        fail(
            "preview_bind_failed",
            f"Cannot listen on 127.0.0.1:{port}: {exc}",
            hint="Another process may use that port; pass --port 0 for an ephemeral port.",
        )
    url = httpd.url
    pages = len(state_module.page_numbers(project))
    if write_lock:
        write_lock_file(project, os.getpid(), httpd.port, now_iso(), token)
    payload = {
        "ok": True,
        "url": url,
        "port": httpd.port,
        "pid": os.getpid(),
        "project": project.name,
        "pages": pages,
        "has_draft": state_module.has_draft(project),
    }
    emit(payload, json_mode, human="\n".join([
        f"Live preview: {url}",
        f"Project: {project.name}  Pages: {pages}",
        "Read-only preview for a human reviewer; press Ctrl+C to stop.",
    ]))
    sys.stdout.flush()
    if open_browser:
        open_browser_url(url)
    if os.name != "nt" and hasattr(signal, "SIGTERM"):
        def _terminate(_signum: int, _frame: Any) -> None:
            threading.Thread(target=httpd.shutdown, name="preview-sigterm", daemon=True).start()

        try:
            signal.signal(signal.SIGTERM, _terminate)
        except (ValueError, OSError):
            pass
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        remove_lock(project, expect_pid=os.getpid())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Optional local live preview with annotations for a pdf-master project."
    )
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--port", type=int, default=0, help="Port on 127.0.0.1 (default 0 = ephemeral)")
    parser.add_argument("--foreground", action="store_true", help="Run the server in this process")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the default browser")
    parser.add_argument("--shutdown", action="store_true", help="Stop the server recorded in live_preview/lock.json")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    project = load(args.project)
    if not 0 <= args.port <= 65535:
        fail("invalid_port", f"--port must be between 0 and 65535, got {args.port}.")
    json_mode = bool(args.json)

    if args.shutdown:
        result = stop_server(project)
        project.record(TOOL, sys.argv[1:], {"action": "shutdown", **result})
        payload = {"ok": True, "action": "shutdown", **result}
        if result.get("stopped"):
            human = f"Live preview stopped (pid {result.get('pid')})."
        elif result.get("note") == "stale lock removed":
            human = "No preview server was answering; removed the stale live_preview/lock.json."
        else:
            human = "No live preview is running for this project."
        emit(payload, json_mode, human=human)
        return 0

    if args.serve:
        # Internal: detached child spawned by start_background; the parent writes the lock.
        token = os.environ.get(TOKEN_ENV) or secrets.token_hex(16)
        return run_server(project, args.port, token, write_lock=False, open_browser=False, json_mode=False)

    if args.foreground:
        token = secrets.token_hex(16)
        project.record(TOOL, sys.argv[1:], {"action": "foreground", "port": args.port})
        return run_server(
            project, args.port, token,
            write_lock=True, open_browser=not args.no_browser, json_mode=json_mode,
        )

    existing = read_lock(project)
    if existing is not None and pid_alive(existing["pid"]) and ping(existing["url"]) is not None:
        payload = {
            "ok": True,
            "url": existing["url"],
            "port": existing["port"],
            "pid": existing["pid"],
            "reused": True,
            "lock": project.rel(lock_path(project)),
        }
        project.record(TOOL, sys.argv[1:], {"action": "reuse", "url": existing["url"], "pid": existing["pid"]})
        emit(payload, json_mode, human="\n".join([
            f"Live preview already running: {existing['url']}",
            "Reusing it. Stop it with --shutdown.",
        ]))
        if not args.no_browser:
            open_browser_url(existing["url"])
        return 0

    token = secrets.token_hex(16)
    started_info = start_background(project, args.port, token)
    started = now_iso()
    write_lock_file(project, started_info["pid"], started_info["port"], started, token)
    payload = {
        "ok": True,
        "url": started_info["url"],
        "port": started_info["port"],
        "pid": started_info["pid"],
        "reused": False,
        "started": started,
        "pages": len(state_module.page_numbers(project)),
        "has_draft": state_module.has_draft(project),
        "lock": project.rel(lock_path(project)),
        "annotations": project.rel(store.annotations_path(project)),
    }
    project.record(TOOL, sys.argv[1:], {"action": "start", "url": payload["url"], "pid": payload["pid"]})
    emit(payload, json_mode, human="\n".join([
        f"Live preview: {payload['url']}",
        f"Pages: {payload['pages']}  Draft PDF: {'yes' if payload['has_draft'] else 'no'}",
        "Leave notes in the browser, then run check_annotations.py. Stop with --shutdown.",
    ]))
    if not args.no_browser:
        open_browser_url(payload["url"])
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
