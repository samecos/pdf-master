# -*- coding: utf-8 -*-
"""Regression tests for recheck ISSUE-11, ISSUE-14, ISSUE-15 and ISSUE-16.

All runs operate on disposable copies of ``examples/evaluation-report`` in the
system temp directory; the repository example is never modified.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from PIL import Image

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import figure_assets  # noqa: E402
from pdfm import browser as browser_module, project as project_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402
from preview_server import server as server_module, store  # noqa: E402

REPO_ROOT = SCRIPTS.parents[2]
EXAMPLE = REPO_ROOT / "examples" / "evaluation-report"
STYLE_COVERS = REPO_ROOT / "examples" / "style-covers.png"


def run_script(script: str, *args: Any, timeout: float = 180.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tempfile.gettempdir(), timeout=timeout,
    )


def receipt_from(proc: subprocess.CompletedProcess) -> dict[str, Any]:
    if not proc.stdout.strip():
        raise AssertionError(f"No JSON on stdout (exit {proc.returncode}). stderr: {proc.stderr[-2000:]}")
    return json.loads(proc.stdout)


def copy_example(parent: Path, name: str = "sample") -> Path:
    target = parent / name
    shutil.copytree(
        EXAMPLE, target,
        ignore=shutil.ignore_patterns("build", "validation", "exports", "live_preview", "__pycache__"),
    )
    return target


def quick_verify(project_dir: Path) -> dict[str, Any]:
    proc = run_script("pdf_project.py", "quick-verify", project_dir, "--json")
    body = receipt_from(proc)
    if proc.returncode != 0 or body.get("status") != "passed":
        raise AssertionError(f"quick-verify failed: exit={proc.returncode} body={json.dumps(body)[:1500]}")
    return body


def read_bindings(project_dir: Path) -> dict[str, dict[str, Any]]:
    path = project_dir / "assets" / "figures.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {item["id"]: item for item in data.get("figures", [])}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install_two_flow_figures(project_dir: Path) -> str:
    """Put two placements sharing assets/flow.png with data-figure-id one and two."""
    md_path = project_dir / "content" / "10-chapter-1.md"
    text = md_path.read_text(encoding="utf-8")
    block = (
        '<figure class="figure" data-size="large">\n'
        '<img src="assets/flow.png" alt="原始流程图替代文本">\n'
        '<figcaption>原始流程图说明</figcaption>\n'
        '</figure>'
    )
    one = block.replace('<figure class="figure"', '<figure data-figure-id="one" class="figure"', 1)
    two = block.replace('<figure class="figure"', '<figure data-figure-id="two" class="figure"', 1)
    pattern = re.compile(r'<figure\b[^>]*>.*?</figure>', re.S)
    match = pattern.search(text)
    if match is not None:
        text = text[:match.start()] + one + "\n\n" + two + text[match.end():]
    else:
        text += "\n\n" + one + "\n\n" + two + "\n"
    md_path.write_text(text, encoding="utf-8")
    return hashlib.sha256((project_dir / "assets" / "flow.png").read_bytes()).hexdigest()


def http_json(port: int, method: str, path: str, body: Any = None,
              headers: dict[str, str] | None = None, timeout: float = 120.0) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        payload = None
        hdrs = dict(headers or {})
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data.decode("utf-8")) if data else {}
    finally:
        conn.close()


class Issue14RebuildReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-14-")
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_oversized_replace_fails_exit_and_pagination_but_keeps_binding(self) -> None:
        project_dir = copy_example(self.base, "tall")
        qv = quick_verify(project_dir)
        before_pages = (qv.get("summary") or {}).get("pages") or 9
        draft_before = sha256_file(project_dir / "build" / "draft.pdf")
        tall = self.base / "tall-700x4500.png"
        Image.new("RGB", (700, 4500), (210, 60, 50)).save(tall, format="PNG")

        proc = run_script("figure_assets.py", project_dir, "replace", "sec-10-fig-1",
                          "--file", tall, "--confirm", "--json")
        body = receipt_from(proc)
        self.assertNotEqual(proc.returncode, 0, body)
        self.assertEqual(proc.returncode, 1, body)
        self.assertIs(body["ok"], False)
        self.assertNotEqual(body["status"], "applied")
        self.assertEqual(body["status"], "rebuild_failed")
        self.assertIs(body["applied"], False)
        self.assertIs(body["binding_written"], True)
        self.assertIs(body["verification"]["ok"], False)
        self.assertIsNone(body["verification"]["pdf"])
        pagination = body["pagination"]
        self.assertIs(pagination["verified"], False)
        self.assertIsNone(pagination["after_pages"])
        self.assertIsNone(pagination["page_delta"])
        self.assertEqual(pagination["changed_pages"], [])
        self.assertEqual(pagination["added_pages"], [])
        self.assertEqual(pagination["affected_pages"], [])
        self.assertIsNone(pagination["figure_page_after"])
        self.assertIsNone(pagination["section_pages_after"])
        self.assertEqual(pagination["before_pages"], before_pages)
        self.assertEqual(body["error"]["code"], "figure_rebuild_failed")
        self.assertIn("unbreakable_too_tall", body["error"]["verification_codes"])
        recovery_text = json.dumps(body.get("recovery") or {}, ensure_ascii=False) + str(body.get("hint") or "")
        self.assertIn("undo", recovery_text)
        self.assertIn("sec-10-fig-1", recovery_text)

        bindings = read_bindings(project_dir)
        self.assertEqual(bindings["sec-10-fig-1"]["revision"], 1)
        self.assertEqual(bindings["sec-10-fig-1"]["asset"], body["proposed_binding"]["asset"])
        # Failed rebuild did not publish anything and left the previous draft untouched.
        self.assertEqual(sha256_file(project_dir / "build" / "draft.pdf"), draft_before)
        exports = project_dir / "exports"
        self.assertFalse(exports.is_dir() and list(exports.glob("*.pdf")))

        # The recovery path is real: undo restores a rebuildable draft in a fresh process.
        undo_proc = run_script("figure_assets.py", project_dir, "undo", "sec-10-fig-1", "--confirm", "--json")
        undo = receipt_from(undo_proc)
        self.assertEqual(undo_proc.returncode, 0, undo)
        self.assertTrue(undo["verification"]["ok"])
        self.assertTrue(undo["pagination"]["verified"])

    def test_valid_replace_still_reports_verified_pagination(self) -> None:
        project_dir = copy_example(self.base, "valid")
        quick_verify(project_dir)
        proc = run_script("figure_assets.py", project_dir, "replace", "sec-10-fig-1",
                          "--file", STYLE_COVERS, "--confirm", "--json")
        body = receipt_from(proc)
        self.assertEqual(proc.returncode, 0, body)
        self.assertIs(body["ok"], True)
        self.assertEqual(body["status"], "applied")
        self.assertIs(body["applied"], True)
        self.assertIs(body["binding_written"], True)
        self.assertIs(body["verification"]["ok"], True)
        pagination = body["pagination"]
        self.assertIs(pagination["verified"], True)
        self.assertIsInstance(pagination["after_pages"], int)
        self.assertIsInstance(pagination["page_delta"], int)
        self.assertIsInstance(pagination["affected_pages"], list)
        self.assertTrue(pagination["affected_pages"])
        self.assertTrue(all(isinstance(p, int) for p in pagination["affected_pages"]))


class Issue15InitialSnapshotUndoTests(unittest.TestCase):
    def test_first_replace_reopen_undo_restores_original_and_keeps_twin_untouched(self) -> None:
        import fitz

        with tempfile.TemporaryDirectory(prefix="pdfm-recheck-15-") as tmp:
            project_dir = copy_example(Path(tmp), "undo")
            md10 = (project_dir / "content" / "10-chapter-1.md").read_text(encoding="utf-8")
            original_rel = re.search(r'<figure\b[^>]*>.*?<img[^>]*\bsrc="([^"]+)"', md10, re.S).group(1)
            flow_path = project_dir / original_rel
            flow_sha_before = sha256_file(flow_path)
            # A second placement shares the exact same original asset file.
            extra_md = project_dir / "content" / "20-chapter-2.md"
            extra_md.write_text(
                extra_md.read_text(encoding="utf-8") +
                f'\n\n<figure class="figure" data-figure-id="flow-twin"><img src="{original_rel}" '
                'alt="共用流程原图"><figcaption>共用流程原图说明</figcaption></figure>\n',
                encoding="utf-8",
            )
            quick_verify(project_dir)
            manifest_before = json.loads((project_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            fig_before = next(f for f in manifest_before["figures"] if f["id"] == "sec-10-fig-1")
            self.assertEqual(fig_before["asset"], original_rel)
            self.assertNotIn("sec-10-fig-1", read_bindings(project_dir))

            with fitz.open(project_dir / "build" / "draft.pdf") as doc:
                original_pages = doc.page_count
                page_before = doc[int(fig_before["page"]) - 1]
                images_before = [doc.extract_image(x[0])["image"] for x in page_before.get_images(full=True)]
                text_before = page_before.get_text()

            # Replace in process #1; sec-10-fig-1 had no prior binding entry.
            replace_proc = run_script("figure_assets.py", project_dir, "replace", "sec-10-fig-1",
                                      "--file", STYLE_COVERS, "--caption", "临时替换图注",
                                      "--alt", "临时替代文本", "--confirm", "--json")
            replaced = receipt_from(replace_proc)
            self.assertEqual(replace_proc.returncode, 0, replaced)
            self.assertEqual(replaced["revision_before"], 0)
            self.assertEqual(replaced["revision_after"], 1)
            entry_after_replace = read_bindings(project_dir)["sec-10-fig-1"]
            snapshot = entry_after_replace.get("initial_snapshot")
            self.assertIsInstance(snapshot, dict)
            self.assertEqual(snapshot["asset"], original_rel)
            self.assertEqual(snapshot["asset_sha256"], flow_sha_before)
            self.assertIn("fit", snapshot)
            self.assertIn("focus", snapshot)
            self.assertIn("locked", snapshot)

            # Reopen the project in a brand-new CLI process and undo.
            reopened = project_module.load(project_dir)
            self.assertEqual(reopened.root, project_dir.resolve())
            undo_proc = run_script("figure_assets.py", project_dir, "undo", "sec-10-fig-1", "--confirm", "--json")
            undone = receipt_from(undo_proc)
            self.assertEqual(undo_proc.returncode, 0, undone)
            self.assertIs(undone["ok"], True)
            self.assertEqual(undone["status"], "applied")
            self.assertEqual(undone["revision_before"], 1)
            self.assertEqual(undone["revision_after"], 2)
            self.assertGreater(undone["revision_after"], 1)

            bindings = read_bindings(project_dir)
            restored = bindings["sec-10-fig-1"]
            self.assertEqual(restored["revision"], 2)
            self.assertEqual(restored["asset"], original_rel)
            self.assertEqual(restored["fit"], snapshot["fit"])
            self.assertEqual(restored["focus"], snapshot["focus"])
            self.assertEqual(restored["locked"], snapshot["locked"])
            self.assertEqual(restored["caption"], "")
            self.assertEqual(restored["alt"], "")
            # Twin placement sharing the original image never got bound or rewritten.
            self.assertNotIn("flow-twin", bindings)
            self.assertEqual(sha256_file(flow_path), flow_sha_before)

            manifest_after = json.loads((project_dir / "build" / "manifest.json").read_text(encoding="utf-8"))
            fig_after = next(f for f in manifest_after["figures"] if f["id"] == "sec-10-fig-1")
            twin_after = next(f for f in manifest_after["figures"] if f["id"] == "flow-twin")
            self.assertEqual(fig_after["asset"], original_rel)
            self.assertEqual(fig_after["caption"], fig_before["caption"])
            self.assertEqual(fig_after["alt"], fig_before["alt"])
            self.assertEqual(fig_after["bounds"], fig_before["bounds"])
            self.assertEqual(twin_after["asset"], original_rel)
            with fitz.open(project_dir / "build" / "draft.pdf") as doc:
                self.assertEqual(doc.page_count, original_pages)
                page_after = doc[int(fig_after["page"]) - 1]
                images_after = [doc.extract_image(x[0])["image"] for x in page_after.get_images(full=True)]
                self.assertEqual(page_after.get_text(), text_before)
            self.assertTrue(any(img in images_before for img in images_after))

    def test_undo_without_history_or_snapshot_still_reports_unavailable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-recheck-15b-") as tmp:
            project_dir = copy_example(Path(tmp), "undo-legacy")
            quick_verify(project_dir)
            proc = run_script("figure_assets.py", project_dir, "undo", "sec-10-fig-1", "--confirm", "--json")
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(receipt_from(proc)["error"]["code"], "figure_not_bound")


class RequestConsistencyAndNoLockUnitTests(unittest.TestCase):
    """Store, validation and service_request checks (fast, in-process)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-unit-")
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _small_project(self) -> project_module.Project:
        project = project_module.init("req-unit", directory=self.base)
        img = project.root / "assets" / "pic.png"
        Image.new("RGB", (400, 300), (40, 120, 90)).save(img)
        (project.content / "10-a.md").write_text(
            '# 标题\n\n<figure class="figure" data-figure-id="pic-one"><img src="assets/pic.png" '
            'alt="原图"><figcaption>原图图注</figcaption></figure>\n',
            encoding="utf-8",
        )
        return project

    def test_no_lock_type_validation_on_preview_and_record(self) -> None:
        figures = [{"id": "pic-one", "revision": 0, "section": "sec-10"}]
        for bad in ("true", 1, 0, None, ["yes"]):
            _fields, problem = server_module.validate_annotation(
                {"page": 1, "kind": "figure", "action": "lock", "figure_id": "pic-one", "no_lock": bad},
                3, [], figures=figures, draft_digest="d")
            self.assertIsNotNone(problem, bad)
            self.assertEqual(problem["error"]["code"], "invalid_no_lock")
        for good in (True, False):
            fields, problem = server_module.validate_annotation(
                {"page": 1, "kind": "figure", "action": "replace", "figure_id": "pic-one",
                 "upload": "upload-0123456789abcdef.png", "no_lock": good},
                3, [], figures=figures, draft_digest="d",
                upload_lookup=lambda _name: True)
            self.assertIsNone(problem, problem)
            self.assertEqual(fields["no_lock"], good)

    def test_preview_token_matching_and_mismatches(self) -> None:
        figures = [{"id": "pic-one", "revision": 1, "section": "sec-10"},
                   {"id": "pic-two", "revision": 1, "section": "sec-10"}]
        context = {
            "preview_token": "pv-abcdef0123456789abcdef",
            "figure_id": "pic-two", "action": "replace", "expected_revision": 1,
            "draft_digest": "digest-1",
            "parameters": store.canonical_parameters("replace", {
                "upload": "upload-0123456789abcdef.png", "fit": "contain", "caption": "cap", "no_lock": True,
            }),
        }
        base = {
            "page": 1, "kind": "figure", "action": "replace", "figure_id": "pic-two",
            "upload": "upload-0123456789abcdef.png", "fit": "contain", "caption": "cap",
            "no_lock": True, "expected_revision": 1, "draft_digest": "digest-1",
            "preview_token": context["preview_token"],
        }
        fields, problem = server_module.validate_annotation(
            dict(base), 3, [], figures=figures, draft_digest="digest-1",
            upload_lookup=lambda _n: True, preview_context=context)
        self.assertIsNone(problem, problem)
        self.assertTrue(fields["no_lock"])
        self.assertEqual(fields["preview_context"]["figure_id"], "pic-two")

        # Unknown token, wrong slot, changed caption, flipped no_lock, wrong upload all fail.
        cases = [
            ({**base, "preview_token": "pv-000000000000000000000000"}, None, "preview_not_found"),
            ({**base, "figure_id": "pic-one"}, context, "preview_context_mismatch"),
            ({**base, "caption": "forged"}, context, "preview_context_mismatch"),
            ({**base, "no_lock": False}, context, "preview_context_mismatch"),
            ({**base, "upload": "upload-ffffffffffffffff.png"}, context, "preview_context_mismatch"),
        ]
        for payload, ctx_arg, expected_code in cases:
            _f, problem = server_module.validate_annotation(
                payload, 3, [], figures=figures, draft_digest="digest-1",
                upload_lookup=lambda _n: True, preview_context=ctx_arg,
            )
            self.assertIsNotNone(problem, payload)
            self.assertEqual(problem["error"]["code"], expected_code, payload)

    def test_service_request_no_lock_and_tampered_context(self) -> None:
        project = self._small_project()
        replacement = self.base / "new.png"
        Image.new("RGB", (500, 400), (180, 60, 30)).save(replacement, format="PNG")
        upload_info = figure_assets.store_intake_upload(project, replacement.read_bytes())
        upload_id = upload_info["upload"]

        # 1. Legacy stored request without no_lock defaults to locked=True.
        legacy_id = "req-legacy00000001"
        store.append_annotation(
            project, page=1, section=None, kind="figure", note="legacy", request_id=legacy_id,
            figure_id="pic-one", action="replace", upload=upload_id, caption="legacy cap",
        )
        # 2. Non-boolean no_lock written directly to the store is rejected at apply time.
        bad_id = "req-badnolock000001"
        store.append_annotation(
            project, page=1, section=None, kind="figure", note="bad", request_id=bad_id,
            figure_id="pic-one", action="replace", upload=upload_id, no_lock="yes",
        )
        # 3. Request whose figure_id was tampered away from preview_context is rejected.
        forged_id = "req-forged000000001"
        store.append_annotation(
            project, page=1, section=None, kind="figure", note="forged", request_id=forged_id,
            figure_id="pic-one", action="replace", upload=upload_id, no_lock=True,
            preview_token="pv-abcdef0123456789abcdef",
            preview_context={"figure_id": "some-other-figure", "action": "replace", "parameters": {}},
        )
        with mock.patch.object(figure_assets.pipeline, "quick_verify", return_value={"status": "passed", "errors": [], "warnings": []}):
            with self.assertRaises(PdfmError) as ctx:
                figure_assets.service_request(project, bad_id, {"confirm": True}, verify_copy=False)
            self.assertEqual(ctx.exception.code, "figure_request_invalid")
            with self.assertRaises(PdfmError) as ctx2:
                figure_assets.service_request(project, forged_id, {"confirm": True}, verify_copy=False)
            self.assertEqual(ctx2.exception.code, "figure_request_invalid")
            legacy = figure_assets.service_request(project, legacy_id, {"confirm": True}, verify_copy=False)
            self.assertTrue(legacy["applied"])
            self.assertTrue(read_bindings(project.root)["pic-one"]["locked"])


class BrowserPreviewRecheckTests(unittest.TestCase):
    """End-to-end browser and HTTP tests against a real preview_server.py subprocess."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._template_tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-template-")
        cls.template_dir = Path(cls._template_tmp.name) / "template"
        cls.template_dir = copy_example(Path(cls._template_tmp.name), "template")
        install_two_flow_figures(cls.template_dir)
        quick_verify(cls.template_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template_tmp.cleanup()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-browser-")
        self.base = Path(self._tmp.name)
        self.project_dir = self.base / "sample"
        shutil.copytree(self.template_dir, self.project_dir)
        self.server_proc = None
        self.server_url = None
        self.server_port = None

    def tearDown(self) -> None:
        try:
            if self.project_dir.is_dir() and (self.project_dir / "live_preview" / "lock.json").is_file():
                run_script("preview_server.py", self.project_dir, "--shutdown", "--json", timeout=30)
        finally:
            self._tmp.cleanup()

    def _start_server(self) -> str:
        proc = run_script("preview_server.py", self.project_dir, "--no-browser", "--port", "0", "--json", timeout=60)
        body = receipt_from(proc)
        self.assertEqual(proc.returncode, 0, body)
        self.assertTrue(body.get("ok"), body)
        self.server_url = body["url"].rstrip("/")
        self.server_port = int(urlsplit(self.server_url).port)
        return self.server_url

    def _stop_server(self) -> None:
        run_script("preview_server.py", self.project_dir, "--shutdown", "--json", timeout=30)
        self.assertFalse((self.project_dir / "live_preview" / "lock.json").is_file())

    @staticmethod
    def _pick_figure(page: Any, figure_id: str) -> None:
        locator = page.locator(
            f'xpath=//button[contains(@class,"figure-pick")][.//strong[normalize-space()="{figure_id}"]]'
        )
        locator.wait_for(state="visible", timeout=30_000)
        locator.click()

    def _upload_and_caption(self, page: Any, caption: str) -> None:
        page.set_input_files("#figFile", str(STYLE_COVERS))
        page.wait_for_function(
            "document.getElementById('figUploadMsg').textContent.indexOf('已上传临时文件') !== -1",
            timeout=60_000,
        )
        page.fill("#figCaption", caption)
        if not page.is_checked("#figVerify"):
            page.check("#figVerify")

    @staticmethod
    def _extract_request_id(page: Any) -> str:
        page.wait_for_function(
            "document.getElementById('figMsg').textContent.indexOf('已记录请求') !== -1",
            timeout=60_000,
        )
        text = page.inner_text("#figMsg")
        match = re.search(r"req-[0-9a-f]{16}", text)
        assert match is not None, text
        return match.group(0)

    def test_issue11_delayed_two_response_cannot_enable_record_for_one(self) -> None:
        self._start_server()
        try:
            with browser_module.open_browser() as (browser, _spec):
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.goto(self.server_url, wait_until="domcontentloaded")
                page.locator(".figure-pick").first.wait_for(state="visible", timeout=30_000)
                page.wait_for_function("document.querySelectorAll('.figure-pick').length >= 2", timeout=30_000)

                self._pick_figure(page, "two")
                self._upload_and_caption(page, "second only race")

                held: list[Any] = []

                def hold_two(route: Any) -> None:
                    data = route.request.post_data_json or {}
                    if not held and data.get("figure_id") == "two" and data.get("action") == "replace":
                        held.append(route)
                    else:
                        route.continue_()

                responses: list[str] = []
                page.on("response", lambda r: responses.append(r.url) if r.url.endswith("/api/figures/preview") and r.status == 200 else None)
                page.route("**/api/figures/preview", hold_two)
                page.click("#figPreviewBtn")
                for _ in range(50):
                    page.wait_for_timeout(100)
                    if held:
                        break
                self.assertEqual(len(held), 1, "preview request for two should have reached the route")

                # Switch to `one` before A's response arrives; also edit parameters.
                self._pick_figure(page, "one")
                self.assertTrue(page.is_disabled("#figRecordBtn"))
                page.fill("#figCaption", "edited after switching to one")
                self.assertTrue(page.is_disabled("#figRecordBtn"))

                # Deliver A late; its response must be ignored completely.
                count_before = len(responses)
                held[0].continue_()
                page.unroute("**/api/figures/preview")
                deadline = 600
                for _ in range(deadline):
                    page.wait_for_timeout(100)
                    if len(responses) > count_before:
                        break
                self.assertGreater(len(responses), count_before, "delayed preview A never finished")
                page.wait_for_timeout(800)
                self.assertTrue(page.is_disabled("#figRecordBtn"), "stale response re-enabled record button")
                self.assertTrue(page.evaluate("document.getElementById('figResult').hidden"))
                self.assertEqual(page_errors, [])

                # Fresh preview for `two`, then record and apply.
                self._pick_figure(page, "two")
                self._upload_and_caption(page, "second only race")
                page.click("#figPreviewBtn")
                page.wait_for_function("!document.getElementById('figRecordBtn').disabled", timeout=120_000)
                self.assertFalse(page.is_disabled("#figRecordBtn"))
                page.click("#figRecordBtn")
                request_id = self._extract_request_id(page)

                records = [
                    json.loads(line) for line in (self.project_dir / "live_preview" / "annotations.jsonl")
                    .read_text(encoding="utf-8").splitlines() if line.strip()
                ]
                recorded = next(r for r in records if r.get("request_id") == request_id)
                self.assertEqual(recorded["figure_id"], "two")
                self.assertEqual(recorded["caption"], "second only race")
                self.assertTrue(str(recorded.get("preview_token", "")).startswith("pv-"))

                apply_proc = run_script("figure_assets.py", self.project_dir, "request", request_id,
                                        "--confirm", "--json")
                applied = receipt_from(apply_proc)
                self.assertEqual(apply_proc.returncode, 0, applied)
                self.assertTrue(applied["applied"])
                self.assertEqual(applied["figure_id"], "two")

                bindings = read_bindings(self.project_dir)
                self.assertIn("two", bindings)
                self.assertNotIn("one", bindings)
                entry = bindings["two"]
                self.assertEqual(entry["caption"], "second only race")
                expected_sha = hashlib.sha256(
                    figure_assets.reencode_image_bytes(STYLE_COVERS.read_bytes(), "PNG")
                ).hexdigest()
                self.assertEqual(sha256_file(self.project_dir / entry["asset"]), expected_sha)
                # Replaying the same request is idempotent.
                record_bytes_before = (self.project_dir / "assets" / "figures.json").read_bytes()
                replay_proc = run_script("figure_assets.py", self.project_dir, "request", request_id,
                                         "--confirm", "--json")
                replay = receipt_from(replay_proc)
                self.assertEqual(replay_proc.returncode, 0, replay)
                self.assertEqual(replay["status"], "already_applied")
                self.assertFalse(replay["applied"])
                self.assertEqual(read_bindings(self.project_dir)["two"]["revision"], entry["revision"])
                self.assertEqual((self.project_dir / "assets" / "figures.json").read_bytes(), record_bytes_before)
        finally:
            self._stop_server()

    def test_issue11_out_of_order_responses_and_forged_http_records_rejected(self) -> None:
        self._start_server()
        try:
            with browser_module.open_browser() as (browser, _spec):
                page = browser.new_page()
                page.goto(self.server_url, wait_until="domcontentloaded")
                page.wait_for_function("document.querySelectorAll('.figure-pick').length >= 2", timeout=30_000)

                self._pick_figure(page, "two")
                self._upload_and_caption(page, "caption A for two")

                held: list[Any] = []
                responses: list[str] = []

                def hold_first(route: Any) -> None:
                    if not held:
                        held.append(route)
                    else:
                        route.continue_()

                page.on("response", lambda r: responses.append(r.url) if r.url.endswith("/api/figures/preview") and r.status == 200 else None)
                page.route("**/api/figures/preview", hold_first)
                page.click("#figPreviewBtn")
                for _ in range(50):
                    page.wait_for_timeout(100)
                    if held:
                        break
                self.assertEqual(len(held), 1)

                # Request B for `one` completes before A's response is released.
                self._pick_figure(page, "one")
                self._upload_and_caption(page, "caption B for one")
                page.click("#figPreviewBtn")
                page.wait_for_function("!document.getElementById('figRecordBtn').disabled", timeout=120_000)
                # Release A now (out-of-order arrival after B).
                before_a = len(responses)
                held[0].continue_()
                page.unroute("**/api/figures/preview")
                for _ in range(600):
                    page.wait_for_timeout(100)
                    if len(responses) > before_a:
                        break
                self.assertGreater(len(responses), before_a)
                page.wait_for_timeout(800)
                # A must not clobber B's preview: record stays enabled and records `one` with B's caption.
                self.assertFalse(page.is_disabled("#figRecordBtn"))
                page.click("#figRecordBtn")
                request_id = self._extract_request_id(page)
                records = [
                    json.loads(line) for line in (self.project_dir / "live_preview" / "annotations.jsonl")
                    .read_text(encoding="utf-8").splitlines() if line.strip()
                ]
                recorded = next(r for r in records if r.get("request_id") == request_id)
                self.assertEqual(recorded["figure_id"], "one")
                self.assertEqual(recorded["caption"], "caption B for one")

            # HTTP-level forged records against the preview token.
            _status, figs = http_json(self.server_port, "GET", "/api/figures")
            upload_token = figs["upload_token"]
            conn = http.client.HTTPConnection("127.0.0.1", self.server_port, timeout=60)
            try:
                body = STYLE_COVERS.read_bytes()
                conn.request("POST", "/api/figures/upload", body=body, headers={
                    "Content-Type": "image/png", "X-Upload-Token": upload_token,
                })
                up_resp = conn.getresponse()
                upload_id = json.loads(up_resp.read().decode("utf-8"))["upload"]
            finally:
                conn.close()

            preview_payload = {
                "figure_id": "one", "action": "replace", "upload": upload_id,
                "fit": "contain", "caption": "preview caption", "no_lock": True, "verify": False,
            }
            status, preview_body = http_json(self.server_port, "POST", "/api/figures/preview", preview_payload)
            self.assertEqual(status, 200, preview_body)
            token = preview_body["preview_token"]
            self.assertTrue(token.startswith("pv-"))

            for forged in (
                {**preview_payload, "figure_id": "two", "preview_token": token},
                {**preview_payload, "caption": "forged caption", "preview_token": token},
                {**preview_payload, "no_lock": False, "preview_token": token},
            ):
                rec_body = {
                    "page": 5, "kind": "figure", "note": "forged",
                    "action": forged["action"], "figure_id": forged["figure_id"],
                    "upload": forged["upload"], "fit": forged["fit"], "caption": forged["caption"],
                    "no_lock": forged["no_lock"], "preview_token": forged["preview_token"],
                    "expected_revision": preview_body["revision_before"],
                    "draft_digest": figs["draft_digest"],
                }
                code, err = http_json(self.server_port, "POST", "/api/annotations", rec_body)
                self.assertEqual(code, 400, err)
                self.assertEqual(err["error"]["code"], "preview_context_mismatch", err)

            # Unknown token and non-boolean no_lock rejected with 4xx.
            code, err = http_json(self.server_port, "POST", "/api/annotations", {
                "page": 5, "kind": "figure", "action": "replace", "figure_id": "one",
                "upload": upload_id, "preview_token": "pv-000000000000000000000000",
            })
            self.assertEqual(code, 400)
            self.assertEqual(err["error"]["code"], "preview_not_found")
            code, err = http_json(self.server_port, "POST", "/api/figures/preview",
                                 {**preview_payload, "no_lock": "true"})
            self.assertEqual(code, 400)
            self.assertEqual(err["error"]["code"], "invalid_no_lock")
            code, err = http_json(self.server_port, "POST", "/api/annotations",
                                 {**preview_payload, "no_lock": 1, "page": 5, "kind": "figure"})
            self.assertEqual(code, 400)
            self.assertEqual(err["error"]["code"], "invalid_no_lock")
        finally:
            self._stop_server()

    def _run_no_lock_case(self, no_lock: bool) -> None:
        self._start_server()
        try:
            with browser_module.open_browser() as (browser, _spec):
                page = browser.new_page()
                page.goto(self.server_url, wait_until="domcontentloaded")
                page.wait_for_function("document.querySelectorAll('.figure-pick').length >= 2", timeout=30_000)
                self._pick_figure(page, "two")
                self._upload_and_caption(page, f"no_lock={no_lock} case")
                page.set_checked("#figNoLock", no_lock)
                page.click("#figPreviewBtn")
                page.wait_for_function("!document.getElementById('figRecordBtn').disabled", timeout=120_000)
                page.click("#figRecordBtn")
                request_id = self._extract_request_id(page)

            # Confirm the annotation store persisted the explicit boolean.
            persisted = None
            for line in (self.project_dir / "live_preview" / "annotations.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    if row.get("request_id") == request_id:
                        persisted = row
            self.assertIsNotNone(persisted)
            self.assertIs(persisted.get("no_lock"), no_lock)

            # Apply through CLI without --no-lock override, then reopen from disk via a fresh process.
            proc = run_script("figure_assets.py", self.project_dir, "request", request_id, "--confirm", "--json")
            applied = receipt_from(proc)
            self.assertEqual(proc.returncode, 0, applied)
            self.assertEqual(applied["figure_id"], "two")
            self.assertTrue(applied["applied"])

            show_proc = run_script("figure_assets.py", self.project_dir, "show", "two", "--json")
            shown = receipt_from(show_proc)
            self.assertEqual(show_proc.returncode, 0, shown)
            expected_locked = not no_lock
            self.assertIs(shown["binding"]["locked"], expected_locked)
            revision = shown["binding"]["revision"]

            again_proc = run_script("figure_assets.py", self.project_dir, "request", request_id, "--confirm", "--json")
            again = receipt_from(again_proc)
            self.assertEqual(again_proc.returncode, 0, again)
            self.assertEqual(again["status"], "already_applied")
            self.assertIs(again["ok"], True)
            self.assertEqual(read_bindings(self.project_dir)["two"]["revision"], revision)
            self.assertIs(read_bindings(self.project_dir)["two"]["locked"], expected_locked)
        finally:
            self._stop_server()

    def test_issue16_no_lock_checked_yields_unlocked_binding(self) -> None:
        self._run_no_lock_case(True)

    def test_issue16_no_lock_unchecked_yields_locked_binding(self) -> None:
        self._run_no_lock_case(False)


if __name__ == "__main__":
    unittest.main()
