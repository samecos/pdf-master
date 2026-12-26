# -*- coding: utf-8 -*-
"""Tests for the optional live-preview server and annotation checker.

The HTTP tests start the server in-process on an ephemeral port in a thread.
The CLI tests drive the real entry scripts through subprocess so exit codes
and JSON receipts are checked exactly as a harness would see them.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from PIL import Image

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import project as project_module  # noqa: E402
from preview_server import page as page_module, server as server_module, state as state_module, store  # noqa: E402

MANIFEST_SECTIONS = [
    {"id": "sec-01", "title": '封面 <Cover> & "引号"', "role": "cover"},
    {"id": "sec-02", "title": "第一章 概览", "role": "chapter"},
]


def make_project(parent: Path, name: str, *, previews: bool = True, draft: bool = True) -> project_module.Project:
    """Create a temp project with a fake manifest, optional PNG pages and a fake draft PDF."""
    project = project_module.init(name, directory=parent)
    project.manifest_path.write_text(
        json.dumps({"schema": "pdf-master-manifest/1", "sections": MANIFEST_SECTIONS}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if previews:
        pages_dir = project.validation / "preview" / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        for index, color in enumerate(((190, 40, 40), (40, 110, 190)), start=1):
            Image.new("RGB", (24, 32), color).save(pages_dir / f"p{index:03d}.png")
    if draft:
        project.draft_pdf.write_bytes(b"%PDF-1.4\n% fake draft for tests\n")
    return project


def run_script(script: str, *args: Any, timeout: float = 60.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tempfile.gettempdir(), timeout=timeout,
    )


def http_request(
    port: int, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None, timeout: float = 5.0
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


def parse_json(data: bytes) -> Any:
    return json.loads(data.decode("utf-8"))


class PreviewServerTests(unittest.TestCase):
    """Exercise routes of one in-process server against one temp project."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="pdfm-preview-server-")
        cls.project = make_project(Path(cls.tmp.name), "Preview Demo")
        cls.token = "test-token-0123456789"
        cls.httpd = server_module.make_server(cls.project, port=0, token=cls.token)
        cls.port = cls.httpd.port
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        cls.thread.start()
        # A real PNG one directory above pages/: path traversal must never reach it.
        (cls.project.validation / "preview" / "secret.png").write_bytes(b"TOP-SECRET-OUTSIDE-PAGES")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def setUp(self) -> None:
        annotations = store.annotations_path(self.project)
        if annotations.exists():
            annotations.unlink()

    # -- basics ---------------------------------------------------------
    def test_01_ping(self) -> None:
        status, _, data = http_request(self.port, "GET", "/api/ping")
        self.assertEqual(status, 200)
        self.assertEqual(parse_json(data), {"ok": True, "pid": os.getpid()})

    def test_02_state_initial(self) -> None:
        status, _, data = http_request(self.port, "GET", "/api/state")
        self.assertEqual(status, 200)
        body = parse_json(data)
        self.assertEqual(set(body), {"ok", "project", "pages", "sections", "pending", "has_draft"})
        self.assertIs(body["ok"], True)
        self.assertEqual(body["project"], "Preview Demo")
        self.assertEqual(body["pages"], 2)
        self.assertEqual(body["sections"], MANIFEST_SECTIONS)
        self.assertEqual(body["pending"], [])
        self.assertIs(body["has_draft"], True)

    def test_03_index_page(self) -> None:
        status, headers, data = http_request(self.port, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        text = data.decode("utf-8")
        # viewer wiring
        self.assertIn("/pages/p001.png", text)
        self.assertIn("/draft.pdf", text)
        self.assertIn('id="prevBtn"', text)
        self.assertIn('id="nextBtn"', text)
        self.assertIn('id="pageInput"', text)
        self.assertIn('id="annotForm"', text)
        # sections come from build/manifest.json, escaped
        self.assertIn('value="sec-01"', text)
        self.assertIn('value="sec-02"', text)
        self.assertIn("第一章 概览", text)
        self.assertNotIn("<Cover>", text)
        self.assertIn("封面 &lt;Cover&gt; &amp; &quot;引号&quot;", text)
        # kinds
        for kind in ("wording", "data", "layout", "style", "figure", "other"):
            self.assertIn(f'value="{kind}"', text)
        # self-contained page: inline CSS/JS, no CDN, no external fonts
        self.assertIn("<style>", text)
        self.assertIn("<script>", text)
        self.assertNotIn("http://", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("@import", text)
        self.assertNotIn("@font-face", text)
        self.assertNotIn("<link", text)
        # preview hint is present but hidden while pages exist
        self.assertIn("pdf_preview.py", text)
        self.assertIn('id="emptyHint" hidden', text)

    def test_04_static_routes(self) -> None:
        pages_dir = self.project.validation / "preview" / "pages"
        status, headers, data = http_request(self.port, "GET", "/pages/p001.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/png")
        self.assertEqual(data, (pages_dir / "p001.png").read_bytes())

        status, _, data = http_request(self.port, "GET", "/pages/p002.png")
        self.assertEqual(status, 200)
        self.assertEqual(data, (pages_dir / "p002.png").read_bytes())

        status, _, _ = http_request(self.port, "GET", "/pages/p003.png")
        self.assertEqual(status, 404)

        status, headers, data = http_request(self.port, "GET", "/draft.pdf")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/pdf")
        self.assertEqual(data, self.project.draft_pdf.read_bytes())

        status, _, data = http_request(self.port, "GET", "/api/unknown")
        self.assertEqual(status, 404)
        self.assertIs(parse_json(data)["ok"], False)

        status, _, _ = http_request(self.port, "GET", "/nope")
        self.assertEqual(status, 404)

    # -- POST /api/annotations -----------------------------------------
    def test_05_post_annotation_valid(self) -> None:
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 2, "section": "sec-02", "kind": "wording", "note": "把标题改短一点",
        })
        self.assertEqual(status, 200)
        first = parse_json(data)
        self.assertIs(first["ok"], True)
        self.assertRegex(first["id"], r"^ann-[0-9a-f]{8}$")

        lines = store.annotations_path(self.project).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(record["id"], first["id"])
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["page"], 2)
        self.assertEqual(record["section"], "sec-02")
        self.assertEqual(record["kind"], "wording")
        self.assertEqual(record["note"], "把标题改短一点")
        self.assertTrue(record["ts"])

        # section may be null and the note is trimmed
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 1, "section": None, "kind": "layout", "note": "  整页留白偏多\n第二段需收紧  ",
        })
        self.assertEqual(status, 200)
        second = parse_json(data)
        self.assertNotEqual(second["id"], first["id"])

        status, _, data = http_request(self.port, "GET", "/api/state")
        body = parse_json(data)
        self.assertEqual([item["id"] for item in body["pending"]], [first["id"], second["id"]])
        for item in body["pending"]:
            self.assertEqual(set(item), {"id", "page", "section", "kind", "note", "ts"})
        self.assertIsNone(body["pending"][1]["section"])
        self.assertEqual(body["pending"][1]["note"], "整页留白偏多\n第二段需收紧")

        # annotations are append-only JSON lines
        lines = store.annotations_path(self.project).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)

    def test_06_post_annotation_invalid(self) -> None:
        cases = [
            ({"page": 0, "section": None, "kind": "wording", "note": "x"}, "page_out_of_range"),
            ({"page": 3, "section": None, "kind": "wording", "note": "x"}, "page_out_of_range"),
            ({"page": -1, "section": None, "kind": "wording", "note": "x"}, "page_out_of_range"),
            ({"page": "1", "section": None, "kind": "wording", "note": "x"}, "invalid_page"),
            ({"page": 1.5, "section": None, "kind": "wording", "note": "x"}, "invalid_page"),
            ({"page": True, "section": None, "kind": "wording", "note": "x"}, "invalid_page"),
            ({"section": None, "kind": "wording", "note": "x"}, "invalid_page"),
            ({"page": 1, "section": None, "kind": "tone", "note": "x"}, "invalid_kind"),
            ({"page": 1, "section": None, "kind": None, "note": "x"}, "invalid_kind"),
            ({"page": 1, "section": None, "kind": "wording", "note": ""}, "invalid_note"),
            ({"page": 1, "section": None, "kind": "wording", "note": "   \n\t "}, "invalid_note"),
            ({"page": 1, "section": None, "kind": "wording", "note": "x" * 2001}, "invalid_note"),
            ({"page": 1, "section": None, "kind": "wording", "note": 5}, "invalid_note"),
            ({"page": 1, "section": None, "kind": "wording"}, "invalid_note"),
            ({"page": 1, "section": "sec-99", "kind": "wording", "note": "x"}, "invalid_section"),
            ({"page": 1, "section": 7, "kind": "wording", "note": "x"}, "invalid_section"),
            ([1, 2, 3], "invalid_payload"),
            ("text", "invalid_payload"),
            (b"null", "invalid_payload"),
        ]
        for payload, code in cases:
            with self.subTest(payload=payload if isinstance(payload, dict) else repr(payload)):
                status, _, data = http_request(self.port, "POST", "/api/annotations", payload)
                body = parse_json(data)
                self.assertEqual(status, 400)
                self.assertIs(body["ok"], False)
                self.assertEqual(body["error"]["code"], code)
                self.assertTrue(body["error"]["message"])

        # malformed and empty bodies
        status, _, data = http_request(self.port, "POST", "/api/annotations", b"{not json")
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "invalid_json")

        status, _, data = http_request(self.port, "POST", "/api/annotations", b"")
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "invalid_json")

        # oversized body is rejected before parsing
        big = json.dumps({"page": 1, "section": None, "kind": "other", "note": "x" * 70000}).encode("utf-8")
        status, _, data = http_request(self.port, "POST", "/api/annotations", big)
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "payload_too_large")

        # nothing was written and nothing is pending
        self.assertFalse(store.annotations_path(self.project).exists())
        status, _, data = http_request(self.port, "GET", "/api/state")
        self.assertEqual(parse_json(data)["pending"], [])

        # the maximum length itself is accepted (boundary check)
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 1, "section": None, "kind": "other", "note": "y" * 2000,
        })
        self.assertEqual(status, 200)

    def test_07_cross_origin_and_token_guards(self) -> None:
        # A foreign Origin header cannot post annotations.
        status, _, data = http_request(
            self.port, "POST", "/api/annotations",
            {"page": 1, "section": None, "kind": "other", "note": "csrf"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(parse_json(data)["error"]["code"], "forbidden_origin")
        self.assertFalse(store.annotations_path(self.project).exists())

        # Shutdown requires the token from lock.json.
        status, _, data = http_request(self.port, "POST", "/api/shutdown", {})
        self.assertEqual(status, 403)
        self.assertEqual(parse_json(data)["error"]["code"], "forbidden")
        status, _, _ = http_request(
            self.port, "POST", "/api/shutdown", {}, headers={"X-Preview-Token": "wrong-token"}
        )
        self.assertEqual(status, 403)
        # Server is still alive after the rejected attempts.
        status, _, _ = http_request(self.port, "GET", "/api/ping")
        self.assertEqual(status, 200)

    def test_08_path_traversal(self) -> None:
        paths = [
            "/pages/../secret.png",
            "/pages/../../build/manifest.json",
            "/pages/../../project.json",
            "/pages/..%2f..%2fproject.json",
            "/pages/%2e%2e/%2e%2e/project.json",
            "/pages/..%5c..%5cproject.json",
            "/pages/%2e%2e%5csecret.png",
            "/pages/./p001.png",
            "/pages/p001.png%00.txt",
            "/pages/p001.png/../../x",
            "/pages/",
            "/pages/p999.png",
            "/pages/secret.png",
            "/../project.json",
        ]
        for path in paths:
            with self.subTest(path=path):
                status, _, data = http_request(self.port, "GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"TOP-SECRET", data)
                self.assertNotIn(b"pdf-master-manifest", data)
                self.assertNotIn(b'"schema"', data)

    def test_09_annotation_note_is_escaped_in_page(self) -> None:
        nasty = "<script>alert('xss')</script><img src=x onerror=alert(1)> & done"
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-01", "kind": "other", "note": nasty,
        })
        self.assertEqual(status, 200)
        ann_id = parse_json(data)["id"]

        status, _, data = http_request(self.port, "GET", "/")
        self.assertEqual(status, 200)
        text = data.decode("utf-8")
        self.assertNotIn("<script>alert", text)
        self.assertNotIn("<img src=x", text)
        self.assertIn("&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;", text)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", text)
        self.assertIn(ann_id, text)
        self.assertIn('id="pendingCount">1<', text)

    # -- projects without previews / draft ------------------------------
    def test_10_project_without_previews_or_draft(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-empty-") as tmp:
            project = make_project(Path(tmp), "Empty Demo", previews=False, draft=False)
            httpd = server_module.make_server(project, port=0, token="t-empty")
            thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            try:
                status, _, data = http_request(httpd.port, "GET", "/api/state")
                body = parse_json(data)
                self.assertEqual(status, 200)
                self.assertEqual(body["pages"], 0)
                self.assertIs(body["has_draft"], False)
                self.assertEqual(body["pending"], [])

                status, _, data = http_request(httpd.port, "GET", "/")
                text = data.decode("utf-8")
                self.assertIn("pdf_preview.py", text)
                self.assertIn('id="emptyHint">', text)
                self.assertNotIn('id="emptyHint" hidden', text)
                self.assertNotIn("/pages/p001.png", text)

                status, _, data = http_request(httpd.port, "GET", "/draft.pdf")
                self.assertEqual(status, 404)

                status, _, data = http_request(httpd.port, "GET", "/pages/p001.png")
                self.assertEqual(status, 404)

                # page upper bound is unknown, so any positive page is accepted
                status, _, data = http_request(httpd.port, "POST", "/api/annotations", {
                    "page": 7, "section": None, "kind": "wording", "note": "预览尚未生成",
                })
                self.assertEqual(status, 200)
                status, _, _ = http_request(httpd.port, "POST", "/api/annotations", {
                    "page": 0, "section": None, "kind": "wording", "note": "x",
                })
                self.assertEqual(status, 400)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=5)

    # -- check_annotations.py ------------------------------------------
    def test_11_check_annotations_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-cli-") as tmp:
            project = make_project(Path(tmp), "Check Demo")
            root = str(project.root)

            # nothing recorded yet → exit 0
            result = run_script("check_annotations.py", root, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(parse_json(result.stdout.encode("utf-8")),
                             {"ok": True, "pending": [], "applied": 0, "total": 0})

            first = store.append_annotation(project, page=1, section="sec-01", kind="wording", note="标题语气再正式些")
            second = store.append_annotation(project, page=2, section=None, kind="data", note="第二页数字与来源不一致\n请核对")

            # two pending → exit 1, order preserved, exact public fields
            result = run_script("check_annotations.py", root, "--json")
            self.assertEqual(result.returncode, 1, result.stderr)
            body = json.loads(result.stdout)
            self.assertIs(body["ok"], True)
            self.assertEqual(body["applied"], 0)
            self.assertEqual(body["total"], 2)
            self.assertEqual([item["id"] for item in body["pending"]], [first["id"], second["id"]])
            self.assertEqual(set(body["pending"][0]), {"id", "page", "section", "kind", "note", "ts"})
            self.assertEqual(body["pending"][1]["note"], "第二页数字与来源不一致\n请核对")

            # human mode prints ids, notes and the count
            human = run_script("check_annotations.py", root)
            self.assertEqual(human.returncode, 1)
            self.assertIn(first["id"], human.stdout)
            self.assertIn(second["id"], human.stdout)
            self.assertIn("标题语气再正式些", human.stdout)
            self.assertIn("Pending: 2", human.stdout)

            # unknown id fails with annotation_not_found (exit 2) and writes nothing
            before = store.annotations_path(project).read_text(encoding="utf-8")
            result = run_script("check_annotations.py", root, "--json", "--mark-applied", first["id"], "ann-deadbeef")
            self.assertEqual(result.returncode, 2)
            body = json.loads(result.stdout)
            self.assertIs(body["ok"], False)
            self.assertEqual(body["error"]["code"], "annotation_not_found")
            self.assertEqual(store.annotations_path(project).read_text(encoding="utf-8"), before)

            # marking one leaves one pending → exit 1
            result = run_script("check_annotations.py", root, "--json", "--mark-applied", first["id"])
            self.assertEqual(result.returncode, 1, result.stderr)
            body = json.loads(result.stdout)
            self.assertEqual(body["applied"], 1)
            self.assertEqual(body["total"], 2)
            self.assertEqual([item["id"] for item in body["pending"]], [second["id"]])
            self.assertEqual(body.get("marked_applied"), [first["id"]])
            lines = store.annotations_path(project).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            update = json.loads(lines[2])
            self.assertEqual(update["id"], first["id"])
            self.assertEqual(update["status"], "applied")
            self.assertIn("ts", update)

            # marking the last one → exit 0
            result = run_script("check_annotations.py", root, "--json", "--mark-applied", second["id"])
            self.assertEqual(result.returncode, 0, result.stderr)
            body = json.loads(result.stdout)
            self.assertEqual(body["pending"], [])
            self.assertEqual(body["applied"], 2)
            self.assertEqual(body["total"], 2)

            # re-marking an applied id is a no-op
            result = run_script("check_annotations.py", root, "--json", "--mark-applied", second["id"])
            self.assertEqual(result.returncode, 0)
            body = json.loads(result.stdout)
            self.assertEqual(body["applied"], 2)
            self.assertNotIn("marked_applied", body)

            # a corrupt line is skipped instead of breaking the reader
            with store.annotations_path(project).open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("not json at all\n")
            result = run_script("check_annotations.py", root, "--json")
            self.assertEqual(result.returncode, 0)
            body = json.loads(result.stdout)
            self.assertEqual(body["total"], 2)
            self.assertEqual(body["applied"], 2)

            # missing project is a structured error, exit 2
            result = run_script("check_annotations.py", str(Path(tmp) / "missing"), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["error"]["code"], "project_not_found")


class ShutdownCliTests(unittest.TestCase):
    """--shutdown against an in-process server recorded in lock.json."""

    def test_shutdown_stops_server_and_removes_lock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-stop-") as tmp:
            project = make_project(Path(tmp), "Shutdown Demo")
            httpd = server_module.make_server(project, port=0, token="shutdown-token")
            port = httpd.port
            thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            try:
                lock = project.live_preview / "lock.json"
                lock.write_text(json.dumps({
                    "pid": os.getpid(),
                    "port": port,
                    "url": f"http://127.0.0.1:{port}/",
                    "started": "2026-01-01T00:00:00+00:00",
                    "token": "shutdown-token",
                }), encoding="utf-8")

                result = run_script("preview_server.py", str(project.root), "--shutdown", "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                body = json.loads(result.stdout)
                self.assertIs(body["ok"], True)
                self.assertIs(body["stopped"], True)
                self.assertEqual(body["pid"], os.getpid())
                self.assertEqual(body["url"], f"http://127.0.0.1:{port}/")
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
                self.assertFalse(lock.exists())

                # Second --shutdown is an idempotent no-op.
                result = run_script("preview_server.py", str(project.root), "--shutdown", "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                body = json.loads(result.stdout)
                self.assertIs(body["stopped"], False)
                self.assertEqual(body["note"], "no live preview recorded")

                # A stale lock (dead port) is cleaned without failing.
                lock.write_text(json.dumps({
                    "pid": os.getpid(), "port": port, "url": f"http://127.0.0.1:{port}/",
                    "started": "2026-01-01T00:00:00+00:00", "token": "shutdown-token",
                }), encoding="utf-8")
                httpd.server_close()
                with self.assertRaises(OSError):
                    http_request(port, "GET", "/api/ping", timeout=1.0)
                result = run_script("preview_server.py", str(project.root), "--shutdown", "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                body = json.loads(result.stdout)
                self.assertIs(body["stopped"], False)
                self.assertEqual(body["note"], "stale lock removed")
                self.assertFalse(lock.exists())
            finally:
                httpd.server_close()


class BackgroundLifecycleTests(unittest.TestCase):
    """End-to-end: detached background start, reuse of the live server, shutdown."""

    def test_background_start_reuse_and_shutdown(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-bg-") as tmp:
            project = make_project(Path(tmp), "Background Demo")
            lock = project.live_preview / "lock.json"
            try:
                result = run_script("preview_server.py", str(project.root), "--no-browser", "--json")
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                body = json.loads(result.stdout)
                self.assertIs(body["ok"], True)
                self.assertIs(body["reused"], False)
                url, port, pid = body["url"], body["port"], body["pid"]
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                self.assertGreater(port, 0)
                self.assertEqual(url, f"http://127.0.0.1:{port}/")

                self.assertTrue(lock.is_file())
                locked = json.loads(lock.read_text(encoding="utf-8"))
                for key in ("pid", "port", "url", "started", "token"):
                    self.assertIn(key, locked)
                self.assertEqual(locked["pid"], pid)
                self.assertEqual(locked["port"], port)
                self.assertEqual(locked["url"], url)

                status, _, data = http_request(port, "GET", "/api/ping")
                self.assertEqual(status, 200)
                self.assertEqual(parse_json(data), {"ok": True, "pid": pid})
                status, _, data = http_request(port, "GET", "/api/state")
                state = parse_json(data)
                self.assertIs(state["ok"], True)
                self.assertEqual(state["pages"], 2)
                self.assertIs(state["has_draft"], True)

                # a second start must reuse the running server, not spawn another
                result2 = run_script("preview_server.py", str(project.root), "--no-browser", "--json")
                self.assertEqual(result2.returncode, 0, result2.stderr + result2.stdout)
                body2 = json.loads(result2.stdout)
                self.assertIs(body2["reused"], True)
                self.assertEqual((body2["url"], body2["port"], body2["pid"]), (url, port, pid))

                # annotations posted to the background server show up in state
                status, _, data = http_request(port, "POST", "/api/annotations", {
                    "page": 1, "section": "sec-01", "kind": "wording", "note": "后台服务批注",
                })
                self.assertEqual(status, 200)
                status, _, data = http_request(port, "GET", "/api/state")
                self.assertEqual(len(parse_json(data)["pending"]), 1)

                # shutdown stops the detached process and clears the lock
                result3 = run_script("preview_server.py", str(project.root), "--shutdown", "--json")
                self.assertEqual(result3.returncode, 0, result3.stderr + result3.stdout)
                body3 = json.loads(result3.stdout)
                self.assertIs(body3["ok"], True)
                self.assertIs(body3["stopped"], True)
                self.assertEqual(body3["pid"], pid)
                self.assertFalse(lock.exists())
                with self.assertRaises(OSError):
                    http_request(port, "GET", "/api/ping", timeout=1.0)
            finally:
                # never leave an orphaned server behind, even if an assertion failed
                if lock.is_file():
                    try:
                        info = json.loads(lock.read_text(encoding="utf-8"))
                        os.kill(int(info["pid"]), signal.SIGTERM)
                    except Exception:  # noqa: BLE001 - already gone
                        pass


class PageRenderUnitTests(unittest.TestCase):
    """Pure unit checks for page rendering and validation helpers."""

    def test_no_manifest_gives_empty_sections_and_null_section_allowed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-unit-") as tmp:
            project = project_module.init("Unit Demo", directory=Path(tmp))
            self.assertEqual(state_module.sections(project), [])
            self.assertEqual(state_module.page_numbers(project), [])
            fields, problem = server_module.validate_annotation(
                {"page": 4, "section": "anything", "kind": "figure", "note": "  ok  "}, 0, []
            )
            self.assertIsNone(problem)
            self.assertEqual(fields, {"page": 4, "section": "anything", "kind": "figure", "note": "ok"})

    def test_page_count_ignores_non_matching_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-preview-unit2-") as tmp:
            project = make_project(Path(tmp), "Count Demo")
            pages_dir = project.validation / "preview" / "pages"
            (pages_dir / "p010.png").write_bytes(b"x")
            (pages_dir / "notes.txt").write_text("ignore", encoding="utf-8")
            (pages_dir / "p11.png").write_bytes(b"x")
            self.assertEqual(state_module.page_numbers(project), [1, 2, 10])
            html_text = page_module.render_page(state_module.collect_state(project))
            self.assertIn("Count Demo", html_text)


def _png_bytes(size=(32, 24), color=(20, 120, 200), fmt="PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


class FigureRoutesTests(unittest.TestCase):
    """Exercise the figure endpoints of the preview server."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="pdfm-preview-figures-")
        cls.project = make_project(Path(cls.tmp.name), "Figure Routes")
        cls.upload_token = "upload-token-test-0123456789"
        cls.httpd = server_module.make_server(
            cls.project, port=0, token="shutdown-token", upload_token=cls.upload_token)
        cls.port = cls.httpd.port
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def tearDown(self) -> None:
        intake = self.project.live_preview / "intake"
        if intake.is_dir():
            for item in intake.iterdir():
                if item.is_file():
                    item.unlink()
            try:
                intake.rmdir()
            except OSError:
                pass

    def test_figures_state_and_preview_route(self) -> None:
        status, _, data = http_request(self.port, "GET", "/api/figures")
        self.assertEqual(status, 200)
        body = parse_json(data)
        self.assertIs(body["ok"], True)
        self.assertEqual(set(body),
                         {"ok", "figures", "draft_digest", "preview_dpi", "upload_token", "upload_limits"})
        self.assertEqual(body["figures"], [])
        self.assertEqual(body["draft_digest"],
                         hashlib.sha256(self.project.draft_pdf.read_bytes()).hexdigest())
        self.assertIsInstance(body["preview_dpi"], int)
        self.assertGreater(body["preview_dpi"], 0)
        self.assertEqual(body["upload_token"], self.upload_token)
        self.assertEqual(set(body["upload_limits"]),
                         {"max_bytes", "max_pixels", "max_side", "formats"})
        self.assertEqual(body["upload_limits"]["formats"], ["PNG", "JPEG", "WEBP"])

        status, _, _ = http_request(self.port, "GET", "/api/figures/preview/x.png")
        self.assertEqual(status, 404)

    def test_upload_guards_and_validation(self) -> None:
        raw = _png_bytes()
        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", raw, headers={"Content-Type": "image/png"})
        self.assertEqual(status, 403)
        self.assertEqual(parse_json(data)["error"]["code"], "forbidden_upload_token")

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", raw,
            headers={"Content-Type": "image/png", "X-Upload-Token": "wrong-token"})
        self.assertEqual(status, 403)
        self.assertEqual(parse_json(data)["error"]["code"], "forbidden_upload_token")

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", raw,
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token,
                     "Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(parse_json(data)["error"]["code"], "forbidden_origin")

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", raw,
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 200)
        body = parse_json(data)
        self.assertIs(body["ok"], True)
        self.assertRegex(body["upload"], r"^upload-[0-9a-f]{16}\.png$")
        self.assertEqual((body["width"], body["height"]), (32, 24))
        self.assertEqual(body["format"], "PNG")
        stored = self.project.live_preview / "intake" / body["upload"]
        self.assertTrue(stored.is_file())
        self.assertTrue(stored.read_bytes().startswith(b"\x89PNG"))

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", b"",
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "upload_invalid_image")

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", b"not an image",
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "figure_image_invalid")

        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", _png_bytes(fmt="BMP"),
            headers={"Content-Type": "image/bmp", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 400)
        self.assertEqual(parse_json(data)["error"]["code"], "figure_image_unsupported")

        # A body above the upload limit is rejected before parsing.
        with mock.patch.object(server_module, "MAX_UPLOAD_BYTES", 64):
            status, _, data = http_request(
                self.port, "POST", "/api/figures/upload", raw,
                headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 413)
        self.assertEqual(parse_json(data)["error"]["code"], "upload_too_large")

        # Only the valid upload was stored; its id can be referenced by a request.
        stored_names = sorted(item.name for item in (self.project.live_preview / "intake").iterdir())
        self.assertEqual(len(stored_names), 1)
        self.assertEqual(stored_names[0], body["upload"])

    def test_figure_request_round_trip(self) -> None:
        annotations = store.annotations_path(self.project)
        if annotations.exists():
            annotations.unlink()
        status, _, data = http_request(
            self.port, "POST", "/api/figures/upload", _png_bytes(),
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 200)
        upload = parse_json(data)["upload"]
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-01", "kind": "figure",
            "note": "replace figure",
        })
        # A plain figure-kind note without figure fields stays an ordinary note.
        self.assertEqual(status, 200)
        self.assertNotIn("request_id", parse_json(data))
        status, _, data = http_request(self.port, "GET", "/api/state")
        body = parse_json(data)
        self.assertEqual(set(body), {"ok", "project", "pages", "sections", "pending", "has_draft"})
        self.assertEqual([item["note"] for item in body["pending"]], ["replace figure"])
        self.assertEqual(set(body["pending"][0]), {"id", "page", "section", "kind", "note", "ts"})

        # The fake project has no buildable figures, so a figure request is rejected.
        status, _, data = http_request(self.port, "GET", "/api/figures")
        digest = parse_json(data)["draft_digest"]
        status, _, data = http_request(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-01", "kind": "figure", "note": "",
            "action": "replace", "figure_id": "decor-photo", "expected_revision": 0,
            "draft_digest": digest, "upload": upload, "fit": "cover",
            "focus": [0.25, 0.75], "aspect": "3:2",
        })
        self.assertEqual(status, 400)
        error = parse_json(data)["error"]
        self.assertEqual(error["code"], "invalid_figure")
        self.assertIn("decor-photo", json.dumps(error, ensure_ascii=False))


class FigureRequestValidationTests(unittest.TestCase):
    """Pure validation checks for figure requests posted from the preview page."""

    FIGURES = [
        {"id": "diagram-one", "revision": 0, "section": "sec-10"},
        {"id": "decor-photo", "revision": 2, "section": "sec-20"},
    ]

    def validate(self, **overrides: Any):
        payload: dict[str, Any] = {
            "page": 1, "section": "sec-20", "kind": "figure", "note": "",
            "action": "replace", "figure_id": "decor-photo",
            "upload": "upload-0123456789abcdef.png",
        }
        payload.update(overrides)
        return server_module.validate_annotation(
            payload, 3, [], figures=self.FIGURES, draft_digest="digest-abc",
            upload_lookup=lambda name: name == "upload-0123456789abcdef.png",
        )

    def test_defaults_and_options(self) -> None:
        fields, problem = self.validate()
        self.assertIsNone(problem)
        assert fields is not None
        self.assertEqual(fields["page"], 1)
        self.assertEqual(fields["section"], "sec-20")
        self.assertEqual(fields["kind"], "figure")
        self.assertEqual(fields["note"], "replace decor-photo")
        self.assertEqual(fields["action"], "replace")
        self.assertEqual(fields["figure_id"], "decor-photo")
        self.assertEqual(fields["expected_revision"], 2)
        self.assertEqual(fields["draft_digest"], "digest-abc")
        self.assertRegex(fields["request_id"], r"^req-[0-9a-f]{16}$")
        self.assertEqual(fields["upload"], "upload-0123456789abcdef.png")

        fields, problem = self.validate(
            request_id="req-custom-01", expected_revision=0, draft_digest="my-digest",
            fit="cover", focus="0.25, 0.75", aspect="3:2",
            caption=" 标题 ", alt=" alt ", attribution=" Photo ", license=" CC0 ",
            note="  custom  ",
        )
        self.assertIsNone(problem)
        assert fields is not None
        self.assertEqual(fields["request_id"], "req-custom-01")
        self.assertEqual(fields["expected_revision"], 0)
        self.assertEqual(fields["draft_digest"], "my-digest")
        self.assertEqual(fields["fit"], "cover")
        self.assertEqual(fields["focus"], [0.25, 0.75])
        self.assertEqual(fields["aspect"], "3:2")
        self.assertEqual((fields["caption"], fields["alt"], fields["attribution"], fields["license"]),
                         ("标题", "alt", "Photo", "CC0"))
        self.assertEqual(fields["note"], "custom")

        for action in ("crop", "lock", "unlock", "undo"):
            overrides: dict[str, Any] = {"action": action}
            if action == "crop":
                overrides.update({"fit": "cover", "aspect": "1:1"})
            fields, problem = self.validate(**overrides)
            self.assertIsNone(problem, action)
            assert fields is not None
            self.assertEqual(fields["action"], action)
            if action != "replace":
                self.assertNotIn("upload", fields)

        fields, problem = self.validate(
            action="candidate", candidate="decor-photo-candidate-1",
            upload=None, fit="contain")
        self.assertIsNone(problem)
        assert fields is not None
        self.assertEqual(fields["candidate"], "decor-photo-candidate-1")
        self.assertNotIn("upload", fields)

    def test_invalid_figure_requests(self) -> None:
        cases = [
            ({"action": "explode"}, "invalid_figure_action"),
            ({"action": None}, "invalid_figure_action"),
            ({"figure_id": "no-such-figure"}, "invalid_figure"),
            ({"figure_id": "Bad_ID"}, "invalid_figure"),
            ({"expected_revision": -1}, "invalid_figure_revision"),
            ({"expected_revision": True}, "invalid_figure_revision"),
            ({"expected_revision": "2"}, "invalid_figure_revision"),
            ({"draft_digest": "has space"}, "invalid_draft_digest"),
            ({"draft_digest": "x" * 129}, "invalid_draft_digest"),
            ({"request_id": "bad id"}, "invalid_request_id"),
            ({"request_id": "x"}, "invalid_request_id"),
            ({"file": "C:/Users/secret.png"}, "invalid_upload"),
            ({"path": "assets/photo.png"}, "invalid_upload"),
            ({"upload": "photo.png"}, "invalid_upload"),
            ({"upload": "upload-0000000000000000.png"}, "invalid_upload"),
            ({"action": "candidate", "candidate": "../escape"}, "invalid_candidate"),
            ({"fit": "stretch"}, "invalid_fit"),
            ({"focus": "0.5"}, "invalid_focus"),
            ({"focus": [1.5, 0.5]}, "invalid_focus"),
            ({"focus": [True, 0.5]}, "invalid_focus"),
            ({"aspect": "zero"}, "invalid_aspect"),
            ({"caption": "x" * 1001}, "invalid_figure_field"),
            ({"alt": 5}, "invalid_figure_field"),
            ({"attribution": ["a"]}, "invalid_figure_field"),
            ({"license": "x" * 1001}, "invalid_figure_field"),
            ({"note": "x" * 2001}, "invalid_note"),
        ]
        for overrides, code in cases:
            with self.subTest(overrides=overrides):
                _fields, problem = self.validate(**overrides)
                self.assertIsNotNone(problem)
                assert problem is not None
                self.assertEqual(problem["error"]["code"], code)

        # Figure fields on a non-figure kind are rejected.
        payload = {"page": 1, "section": "sec-20", "kind": "wording", "note": "x",
                   "action": "lock", "figure_id": "decor-photo"}
        _fields, problem = server_module.validate_annotation(
            payload, 3, [], figures=self.FIGURES, draft_digest="digest-abc")
        self.assertIsNotNone(problem)
        assert problem is not None
        self.assertEqual(problem["error"]["code"], "invalid_figure_request")

        # Without a figures list the id regex is the only check; unknown ids pass validation.
        fields, problem = server_module.validate_annotation(
            {"page": 1, "section": None, "kind": "figure", "note": "",
             "action": "lock", "figure_id": "unknown-figure"},
            0, [], figures=None, draft_digest="digest-abc")
        self.assertIsNone(problem)
        assert fields is not None
        self.assertEqual(fields["figure_id"], "unknown-figure")
        self.assertEqual(fields["expected_revision"], 0)


if __name__ == "__main__":
    unittest.main()
