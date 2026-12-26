# -*- coding: utf-8 -*-
"""End-to-end tests for delivery plans and derived PDF outputs.

Every flow test builds a real temporary project, renders real PDFs with the
available browser and reopens the outputs. Test credentials are set only in a
subprocess environment or a short-lived test-process context.

Run with:
    python -m unittest discover -s scripts/tests -t scripts -p "test_delivery.py" -v
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import fitz
from PIL import Image

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import builder, delivery, pipeline, postprocess, project as project_module  # noqa: E402
from pdfm import tokens as tokens_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

REPO_ROOT = SCRIPTS.parent.parent.parent
RENDER = SCRIPTS / "render_pdf.py"
OWNER = "Test-Owner-Secret-4k!"
USER = "Test-User-Secret-8m!"
PHASE = "内部审阅"
SECRET_KEYS = ("PDF_MASTER_OWNER_PASSWORD", "PDF_MASTER_USER_PASSWORD")


@contextmanager
def credentials(owner: str | None, user: str | None):
    """Set the password environment for one test process block, then restore it."""
    saved = {key: os.environ.get(key) for key in SECRET_KEYS}
    try:
        for key, value in zip(SECRET_KEYS, (owner, user)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_render(args: list[str], owner: str | None = None, user: str | None = None):
    env = {key: value for key, value in os.environ.items() if key not in SECRET_KEYS}
    if owner is not None:
        env[SECRET_KEYS[0]] = owner
    if user is not None:
        env[SECRET_KEYS[1]] = user
    completed = subprocess.run(
        [sys.executable, str(RENDER), *args],
        capture_output=True, text=True, encoding="utf-8", cwd=str(REPO_ROOT), env=env,
    )
    payload = None
    if completed.stdout.strip():
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            payload = None
    return completed.returncode, payload, completed.stdout, completed.stderr


def make_pdf(path: Path, pages: int = 2) -> None:
    doc = fitz.open()
    for index in range(pages):
        page = doc.new_page(width=595.28, height=841.89)
        page.insert_text((72, 72), f"Page {index + 1}", fontsize=16, fontname="helv")
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


class WatermarkTests(unittest.TestCase):
    def test_watermark_is_one_rotated_chinese_stamp_on_every_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            make_pdf(source, pages=2)
            output = Path(tmp) / "final.pdf"
            tokens = tokens_module.default_tokens()
            receipt = postprocess.finalize(
                source, output, outline=[], label_ranges=[], ranges=[], tokens=tokens,
                document={"title": "测试", "language": "zh-CN"}, labels=["", ""],
                theme_dir=Path(tmp) / "theme", language="zh-CN", watermark=PHASE,
            )
            self.assertEqual(receipt["watermark"], PHASE)
            self.assertEqual(receipt["watermark_detail"]["angle"], 45.0)
            self.assertEqual(receipt["watermark_detail"]["pages"], 2)
            self.assertEqual(len(receipt["watermark_detail"]["direction"]), 2)
            with fitz.open(output) as doc:
                self.assertEqual(doc.page_count, 2)
                for page in doc:
                    self.assertEqual(page.get_text().count(PHASE), 1)
                    lines = [line for block in page.get_text("dict")["blocks"]
                             for line in block.get("lines", [])]
                    stamped = [line for line in lines
                               if "".join(span["text"] for span in line["spans"]) == PHASE]
                    self.assertEqual(len(stamped), 1)
                    dx, dy = stamped[0]["dir"]
                    self.assertAlmostEqual(dx, receipt["watermark_detail"]["direction"][0], places=5)
                    self.assertAlmostEqual(dy, receipt["watermark_detail"]["direction"][1], places=5)
                    self.assertAlmostEqual(abs(dx), abs(dy), places=3)
                    self.assertGreater(abs(dx), 0.7)

    def test_dark_cover_pages_use_a_lighter_watermark(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, fitz.open() as doc:
            doc.new_page(width=595.28, height=841.89)
            doc.new_page(width=595.28, height=841.89)
            receipt = postprocess._draw_watermark(doc, PHASE, Path(tmp) / "theme", dark_pages={1})
            self.assertEqual(receipt["lightened_pages"], [1])
            colors = []
            for page in doc:
                stamped = [line for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                           if "".join(span["text"] for span in line["spans"]) == PHASE]
                self.assertEqual(len(stamped), 1)
                colors.append(stamped[0]["spans"][0]["color"])
            self.assertNotEqual(colors[0], colors[1])


class SearchableDeliveryVerificationTests(unittest.TestCase):
    def test_structure_tree_and_language_must_survive_derivation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.pdf"
            source = Path(tmp) / "source.pdf"
            make_pdf(raw, pages=1)
            with fitz.open(raw) as doc:
                xref = doc.get_new_xref()
                doc.update_object(xref, "<< /Type /StructTreeRoot >>")
                doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{xref} 0 R")
                doc.xref_set_key(doc.pdf_catalog(), "Lang", "(zh-CN)")
                doc.save(str(source), garbage=4, deflate=True)
            for key, value, expected in (("StructTreeRoot", "null", "tagged"),
                                         ("Lang", "(en-US)", "lang")):
                with self.subTest(check=expected):
                    derived = Path(tmp) / f"derived-{expected}.pdf"
                    with fitz.open(source) as doc:
                        doc.xref_set_key(doc.pdf_catalog(), key, value)
                        doc.save(str(derived), garbage=4, deflate=True)
                    with fitz.open(derived) as doc:
                        with self.assertRaises(PdfmError) as ctx:
                            delivery._verify_searchable(doc, source, "derived.pdf", [])
                    self.assertEqual(ctx.exception.code, "derived_output_invalid")
                    self.assertEqual(ctx.exception.details["check"], expected)


class DeliveryFlowTests(unittest.TestCase):
    def make_project(self, confidentiality: str = "内部资料") -> project_module.Project:
        tmp = tempfile.mkdtemp(prefix="pdf_delivery_test_")
        self.addCleanup(shutil.rmtree, tmp, True)
        project = project_module.init("t", directory=tmp)
        project.document.update({"title": "测试报告", "author": "测试作者", "confidentiality": confidentiality})
        project.save()
        (project.content / "00-cover.md").write_text(
            "---\nrole: cover\n---\n# 报告封面\n\n副标题\n", encoding="utf-8")
        (project.content / "10-a.md").write_text(
            "# 第一章\n\n这是用于测试的可检索短语，报告正文内容。\n\n第二段正文，保持页面非空。\n",
            encoding="utf-8")
        return project

    def write_plan(self, project: project_module.Project, plan: dict) -> Path:
        directory = Path(tempfile.mkdtemp(prefix="pdf_delivery_plan_"))
        self.addCleanup(shutil.rmtree, directory, True)
        path = directory / "plan.json"
        path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        return path

    def test_batch_with_searchable_image_and_zip(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [
                {"name": "report-read.pdf", "format": "searchable-pdf", "watermark": None},
                {"name": "report-image-locked.pdf", "format": "image-pdf", "watermark": PHASE,
                 "dpi": 150, "protection": {"mode": "open-password", "permissions": ["print", "accessibility"]}},
                {"name": "report-pages.zip", "format": "page-images", "watermark": PHASE, "dpi": 150},
            ],
        }
        plan_path = self.write_plan(project, plan)
        code, payload, stdout, stderr = run_render(
            [str(project.root), "--plan", str(plan_path), "--json"], OWNER, USER)
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["ok"])
        batch = project.root / payload["batch"]
        self.assertEqual(sorted(item.name for item in batch.iterdir()),
                         ["delivery.json", "report-image-locked.pdf", "report-pages.zip", "report-read.pdf"])
        self.assertFalse((project.build / "delivery-staging").exists())
        receipt = json.loads((batch / "delivery.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["schema"], "pdf-master-delivery-batch/1")
        self.assertEqual(receipt["batch"], payload["batch"])
        self.assertTrue(receipt["local_project_readable"])
        self.assertIn("remain readable", receipt["notice"])
        self.assertFalse(receipt["confidential"])
        self.assertEqual(receipt["confidentiality_label"], "内部资料")
        self.assertEqual(receipt["inputs"]["source"], builder.resolve_inputs(project)["source"])
        files = {item["name"]: item for item in receipt["files"]}
        self.assertEqual(set(files), {"report-read.pdf", "report-image-locked.pdf", "report-pages.zip"})
        for name, item in files.items():
            self.assertEqual(item["pages"], 2)
            self.assertEqual(item["bytes"], (batch / name).stat().st_size)
            self.assertEqual(item["sha256"], pipeline.sha256(batch / name))
            self.assertEqual(item["verification"]["status"], "passed")
            self.assertEqual(item["inputs"]["source"], receipt["inputs"]["source"])
            self.assertGreater(item["estimated_bytes"], 0)
            self.assertEqual(len(item["draft"]["sha256"]), 64)
            self.assertIn("draft", item)
        self.assertNotEqual(files["report-read.pdf"]["draft"]["sha256"],
                            files["report-image-locked.pdf"]["draft"]["sha256"])
        self.assertEqual(files["report-image-locked.pdf"]["draft"]["sha256"],
                         files["report-pages.zip"]["draft"]["sha256"])
        self.assertEqual(files["report-read.pdf"]["draft"]["settings"], {"watermark": None})
        self.assertEqual(files["report-image-locked.pdf"]["draft"]["settings"], {"watermark": PHASE})
        self.assertTrue(files["report-read.pdf"]["searchable"])
        self.assertFalse(files["report-image-locked.pdf"]["searchable"])
        self.assertFalse(files["report-pages.zip"]["searchable"])
        self.assertTrue(files["report-image-locked.pdf"]["password_required"])
        self.assertFalse(files["report-read.pdf"]["password_required"])
        self.assertIsNone(files["report-read.pdf"]["protection"])
        self.assertIn("tagged", files["report-read.pdf"]["verification"]["checks"])
        self.assertIn("lang", files["report-read.pdf"]["verification"]["checks"])

        with fitz.open(batch / "report-read.pdf") as doc:
            self.assertEqual(doc.page_count, 2)
            text = "".join(page.get_text() for page in doc)
            self.assertIn("可检索短语", text)
            self.assertNotIn(PHASE, text)
            rects = [tuple(round(value, 2) for value in (page.rect.width, page.rect.height)) for page in doc]
            expected_px = []
            for page in doc:
                pix = page.get_pixmap(dpi=150, alpha=False)
                expected_px.append((pix.width, pix.height))

        locked = batch / "report-image-locked.pdf"
        probe = fitz.open(locked)
        self.assertTrue(probe.needs_pass)
        with self.assertRaises(Exception):
            _ = probe[0].rect
        self.assertEqual(probe.authenticate("wrong-password-value"), 0)
        probe.close()
        with fitz.open(locked) as doc:
            self.assertGreater(doc.authenticate(USER), 0)
            self.assertEqual(doc.page_count, 2)
            for index, page in enumerate(doc):
                self.assertEqual(page.get_text().strip(), "")
                self.assertEqual(tuple(round(value, 2) for value in (page.rect.width, page.rect.height)),
                                 rects[index])
                infos = page.get_image_info(xrefs=True)
                self.assertEqual(len(infos), 1)
                self.assertEqual((infos[0]["width"], infos[0]["height"]), expected_px[index])
            self.assertTrue(bool(doc.permissions & fitz.PDF_PERM_PRINT))
            self.assertTrue(bool(doc.permissions & fitz.PDF_PERM_ACCESSIBILITY))
            self.assertFalse(bool(doc.permissions & fitz.PDF_PERM_MODIFY))
            self.assertFalse(bool(doc.permissions & fitz.PDF_PERM_COPY))
        owner_probe = fitz.open(locked)
        self.assertGreater(owner_probe.authenticate(OWNER), 0)
        owner_probe.close()

        with zipfile.ZipFile(batch / "report-pages.zip") as archive:
            self.assertEqual(archive.namelist(), ["page-001.png", "page-002.png"])
            self.assertIsNone(archive.testzip())
            dims = []
            contents = []
            for name in archive.namelist():
                raw = archive.read(name)
                contents.append(raw)
                image = Image.open(io.BytesIO(raw))
                image.load()
                self.assertEqual(image.format, "PNG")
                dims.append(image.size)
            self.assertEqual(dims, expected_px)
            self.assertNotEqual(contents[0], contents[1])

        self.assertNotIn(OWNER, stdout + stderr)
        self.assertNotIn(USER, stdout + stderr)
        receipt_text = (batch / "delivery.json").read_text(encoding="utf-8")
        log_text = (project.validation / "workflow.log").read_text(encoding="utf-8")
        for secret in (OWNER, USER):
            self.assertNotIn(secret, receipt_text)
            self.assertNotIn(secret, log_text)
            for path in batch.iterdir():
                self.assertNotIn(secret.encode("utf-8"), path.read_bytes())

    def test_quick_verify_accepts_short_and_long_watermarks(self) -> None:
        project = self.make_project()
        for watermark in (PHASE, "内部审阅·仅供架构技术评审使用",
                          "Internal architecture review - not for distribution"):
            with self.subTest(watermark=watermark):
                report = pipeline.quick_verify(project, with_preview=False, watermark=watermark)
                self.assertEqual(report["status"], "passed", report.get("errors"))
                self.assertFalse(any(item["code"] == "text_outside_margins"
                                     for item in report.get("errors") or []), report.get("errors"))

    def test_review_verifies_and_shows_options_without_publishing(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [
                {"name": "review-read.pdf", "format": "searchable-pdf", "watermark": None},
                {"name": "review-image.pdf", "format": "image-pdf", "watermark": None, "dpi": 300},
                {"name": "review-pages.zip", "format": "page-images", "watermark": PHASE, "dpi": 150},
            ],
        }
        plan_path = self.write_plan(project, plan)
        code, payload, stdout, stderr = run_render(
            [str(project.root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["review"])
        self.assertFalse(payload["published"])
        options = {item["name"]: item for item in payload["options"]}
        self.assertTrue(options["review-read.pdf"]["searchable"])
        self.assertFalse(options["review-image.pdf"]["searchable"])
        self.assertEqual(options["review-image.pdf"]["dpi"], 300)
        self.assertFalse(options["review-read.pdf"]["password_required"])
        for option in options.values():
            self.assertGreater(option["estimated_bytes"], 0)
            self.assertEqual(option["verification"]["status"], "passed")
            self.assertEqual(option["pages"], 2)
        preview = payload["preview"]
        self.assertTrue((project.root / preview["contact_sheet"]).is_file())
        self.assertTrue((project.root / preview["pages_dir"]).is_dir())
        previews = payload["previews"]
        self.assertEqual(preview, previews[0])
        self.assertEqual([item["watermark"] for item in previews], [None, PHASE])
        self.assertEqual(len({item["contact_sheet"] for item in previews}), 2)
        for item in previews:
            self.assertTrue((project.root / item["contact_sheet"]).is_file(), item)
            self.assertTrue((project.root / item["pages_dir"]).is_dir(), item)
            self.assertEqual(item["pages"], 2)
        self.assertEqual(options["review-pages.zip"]["preview"]["contact_sheet"], previews[1]["contact_sheet"])
        self.assertNotEqual(previews[0]["draft_sha256"], previews[1]["draft_sha256"])
        batches = project.exports / "batches"
        self.assertFalse(batches.exists() and any(batches.iterdir()))
        self.assertFalse((project.build / "delivery-staging").exists())

    def test_failure_on_second_output_leaves_no_partial_batch(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [
                {"name": "one.pdf", "format": "searchable-pdf", "watermark": None},
                {"name": "two.pdf", "format": "image-pdf", "watermark": None, "dpi": 150},
            ],
        }
        original = delivery._build_output
        calls: list[str] = []

        def flaky(output, variant, export_dir, intermediate_dir):
            calls.append(output["name"])
            if output["name"] == "two.pdf":
                raise PdfmError("simulated_failure", "Simulated failure on the second output.")
            return original(output, variant, export_dir, intermediate_dir)

        with credentials(None, None), mock.patch.object(delivery, "_build_output", side_effect=flaky):
            with self.assertRaises(PdfmError) as ctx:
                delivery.deliver(project, plan)
        self.assertEqual(ctx.exception.code, "simulated_failure")
        self.assertEqual(calls, ["one.pdf", "two.pdf"])
        batches = project.exports / "batches"
        self.assertFalse(batches.exists() and any(batches.iterdir()))
        self.assertFalse((project.build / "delivery-staging").exists())
        self.assertFalse(any(project.exports.iterdir()))

    def test_open_password_requires_both_credentials_before_any_output(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [{"name": "locked.pdf", "format": "searchable-pdf", "watermark": None,
                         "protection": {"mode": "open-password", "permissions": ["print"]}}],
        }
        plan_path = self.write_plan(project, plan)
        cases = (
            (None, None, {"PDF_MASTER_OWNER_PASSWORD", "PDF_MASTER_USER_PASSWORD"}),
            (OWNER, None, {"PDF_MASTER_USER_PASSWORD"}),
            (None, USER, {"PDF_MASTER_OWNER_PASSWORD"}),
        )
        for owner, user, missing in cases:
            with self.subTest(owner=owner, user=user):
                code, payload, stdout, stderr = run_render(
                    [str(project.root), "--plan", str(plan_path), "--json"], owner, user)
                self.assertEqual(code, 2, stdout + stderr)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "encryption_password_missing")
                self.assertEqual(set(payload["error"]["details"]["missing"]), missing)
                for secret in (OWNER, USER):
                    self.assertNotIn(secret, stdout + stderr + json.dumps(payload, ensure_ascii=False))
                self.assertFalse((project.exports / "batches").exists())
                self.assertFalse((project.build / "delivery-staging").exists())

    def test_wrong_open_password_is_detected_by_derived_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            make_pdf(source, pages=1)
            encrypted = Path(tmp) / "encrypted.pdf"
            with fitz.open(source) as doc:
                doc.save(str(encrypted), garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
                         owner_pw=OWNER, user_pw=USER, permissions=fitz.PDF_PERM_PRINT)
            wrong = "Different-User-Secret-9z!"
            checks: list[str] = []
            with credentials(OWNER, wrong):
                with self.assertRaises(PdfmError) as ctx:
                    delivery._verify_protected_pdf(
                        encrypted, {"mode": "open-password", "permissions": ["print"]}, "encrypted.pdf", checks)
            error = json.dumps(ctx.exception.to_dict(), ensure_ascii=False)
            self.assertEqual(ctx.exception.code, "derived_output_invalid")
            self.assertEqual(ctx.exception.details["check"], "user_password")
            self.assertNotIn(wrong, error)
            self.assertNotIn(USER, error)

    def test_owner_only_pdf_opens_without_password_and_warns(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [{"name": "owner-only.pdf", "format": "searchable-pdf", "watermark": None,
                         "protection": {"mode": "owner-only", "permissions": ["print", "accessibility"]}}],
        }
        plan_path = self.write_plan(project, plan)
        code, payload, stdout, stderr = run_render(
            [str(project.root), "--plan", str(plan_path), "--json"], OWNER, None)
        self.assertEqual(code, 0, stdout + stderr)
        item = payload["files"][0]
        self.assertFalse(item["password_required"])
        protection = item["protection"]
        self.assertEqual(protection["mode"], "owner-only")
        self.assertFalse(protection["needs_open_password"])
        self.assertFalse(protection["user_password_set"])
        self.assertIn("opens without a password", protection["warning"])
        target = project.root / payload["batch"] / "owner-only.pdf"
        with fitz.open(target) as doc:
            self.assertFalse(doc.needs_pass)
            self.assertEqual(doc.page_count, 2)
            kind, value = doc.xref_get_key(-1, "Encrypt")
            self.assertNotIn(kind, ("null", ""))
            self.assertNotIn(value, ("null", ""))
            self.assertTrue(bool(doc.permissions & fitz.PDF_PERM_PRINT))
            self.assertFalse(bool(doc.permissions & fitz.PDF_PERM_MODIFY))
        probe = fitz.open(target)
        self.assertGreater(probe.authenticate(OWNER), 0)
        probe.close()
        self.assertNotIn(OWNER, stdout + stderr + json.dumps(payload, ensure_ascii=False))

    def test_confidential_requires_password_pdfs_and_rejects_zip(self) -> None:
        project = self.make_project()
        bad_plans = (
            [{"name": "pages.zip", "format": "page-images"},
             {"name": "locked.pdf", "format": "searchable-pdf", "protection": {"mode": "open-password"}}],
            [{"name": "plain.pdf", "format": "searchable-pdf"}],
            [{"name": "owner.pdf", "format": "image-pdf", "protection": {"mode": "owner-only"}}],
        )
        with credentials(OWNER, USER):
            for outputs in bad_plans:
                with self.subTest(outputs=outputs):
                    with self.assertRaises(PdfmError) as ctx:
                        delivery.normalize_plan({"schema": "pdf-master-delivery-plan/1",
                                                 "confidential": True, "outputs": outputs})
                    self.assertEqual(ctx.exception.code, "confidential_delivery_rejected")
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": True,
            "outputs": [{"name": "confidential.pdf", "format": "searchable-pdf", "watermark": PHASE,
                         "protection": {"mode": "open-password", "permissions": ["print"]}}],
        }
        with credentials(OWNER, None):
            with self.assertRaises(PdfmError) as ctx:
                delivery.normalize_plan(plan)
        self.assertEqual(ctx.exception.code, "encryption_password_missing")
        plan_path = self.write_plan(project, plan)
        code, payload, stdout, stderr = run_render(
            [str(project.root), "--plan", str(plan_path), "--json"], OWNER, USER)
        self.assertEqual(code, 0, stdout + stderr)
        receipt = json.loads((project.root / payload["batch"] / "delivery.json").read_text(encoding="utf-8"))
        self.assertTrue(receipt["confidential"])
        self.assertEqual(receipt["confidentiality_label"], "内部资料")
        stored = json.loads((project.root / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["document"]["confidentiality"], "内部资料")
        item = receipt["files"][0]
        self.assertTrue(item["password_required"])
        self.assertEqual(item["protection"]["mode"], "open-password")
        self.assertTrue(item["protection"]["needs_open_password"])

    def test_plan_options_at_wrong_stage_are_rejected(self) -> None:
        schema = "pdf-master-delivery-plan/1"
        cases = (
            ({"schema": schema, "outputs": [{"name": "a.pdf", "format": "searchable-pdf", "dpi": 150}]},
             "delivery_option_invalid"),
            ({"schema": schema, "outputs": [{"name": "a.zip", "format": "page-images",
                                              "protection": {"mode": "open-password"}}]},
             "delivery_option_invalid"),
            ({"schema": schema, "outputs": [{"name": "a.pdf", "format": "searchable-pdf",
                                              "protection": {"mode": "secret"}}]},
             "delivery_option_invalid"),
            ({"schema": schema, "outputs": [{"name": "a.pdf", "format": "searchable-pdf",
                                              "protection": {"mode": "owner-only", "permissions": ["teleport"]}}]},
             "unknown_permission"),
            ({"schema": schema, "outputs": [{"name": "a.pdf", "format": "searchable-pdf"},
                                              {"name": "a.pdf", "format": "image-pdf"}]},
             "delivery_output_invalid"),
            ({"schema": schema, "outputs": [{"name": "a.txt", "format": "searchable-pdf"}]},
             "delivery_output_invalid"),
            ({"schema": schema, "outputs": [{"name": "a.pdf", "format": "searchable-pdf",
                                              "watermark": "   "}]},
             "delivery_option_invalid"),
            ({"schema": schema, "confidential": "yes", "outputs": [{"name": "a.pdf", "format": "searchable-pdf"}]},
             "delivery_plan_invalid"),
            ({"schema": schema, "outputs": []}, "delivery_plan_invalid"),
            ({"schema": "other/1", "outputs": [{"name": "a.pdf", "format": "searchable-pdf"}]},
             "delivery_plan_invalid"),
        )
        for plan, expected in cases:
            with self.subTest(plan=plan):
                with self.assertRaises(PdfmError) as ctx:
                    delivery.normalize_plan(plan)
                self.assertEqual(ctx.exception.code, expected)

    def test_cli_rejects_mixed_stages(self) -> None:
        project = self.make_project()
        cases = (
            [str(project.root), "--plan", "missing.json", "--watermark", "X", "--json"],
            [str(project.root), "--deliver", "--publish-draft", "--json"],
            [str(project.root), "--plan", "missing.json", "--encrypt", "--json"],
            [str(project.root), "--review", "--json"],
            [str(project.root), "--publish-draft", "--watermark", "X", "--json"],
            [str(project.root), "--publish-draft", "--permissions", "print", "--json"],
            [str(project.root), "--draft", "--encrypt", "--json"],
            [str(project.root), "--draft", "--permissions", "print", "--json"],
            [str(project.root), "--draft", "--publish-draft", "--json"],
        )
        for args in cases:
            with self.subTest(args=args):
                code, payload, stdout, stderr = run_render(args)
                self.assertEqual(code, 2, stdout + stderr)
                self.assertEqual(payload["error"]["code"], "conflicting_options")

    def test_legacy_calls_keep_paths_and_receipts(self) -> None:
        project = self.make_project()
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed")
        code, payload, stdout, stderr = run_render([str(project.root), "--publish-draft", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(payload["pdf"], f"exports/{project.slug}.pdf")
        self.assertTrue((project.exports / f"{project.slug}.pdf").is_file())
        self.assertTrue((project.exports / f"{project.slug}.delivery.json").is_file())
        self.assertIn("sha256", payload)
        self.assertIn("backup", payload)
        self.assertIn("inputs", payload)
        self.assertFalse((project.exports / "batches").exists())
        staging = project.build / "publish-staging"
        self.assertFalse(staging.exists() and any(staging.iterdir()))
        code, payload, stdout, stderr = run_render(
            [str(project.root), "--draft", "--watermark", PHASE, "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(payload["pdf"], "build/draft.pdf")
        self.assertEqual(set(payload), {"ok", "pdf", "sha256", "pages", "attempts", "browser",
                                       "outline_entries", "chrome"})
        with fitz.open(project.draft_pdf) as doc:
            self.assertEqual(doc.page_count, 2)
            for page in doc:
                self.assertEqual(page.get_text().count(PHASE), 1)

    def test_multiple_batches_never_overwrite_prior_ones(self) -> None:
        project = self.make_project()
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [{"name": "report-read.pdf", "format": "searchable-pdf", "watermark": None}],
        }
        with credentials(None, None):
            first = delivery.deliver(project, plan)
            first_bytes = (project.root / first["batch"] / "report-read.pdf").read_bytes()
            second = delivery.deliver(project, plan)
        self.assertNotEqual(first["batch"], second["batch"])
        for receipt in (first, second):
            directory = project.root / receipt["batch"]
            self.assertTrue((directory / "report-read.pdf").is_file())
            self.assertTrue((directory / "delivery.json").is_file())
        self.assertEqual((project.root / first["batch"] / "report-read.pdf").read_bytes(), first_bytes)
        self.assertFalse((project.build / "delivery-staging").exists())


if __name__ == "__main__":
    unittest.main()
