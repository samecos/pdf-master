# -*- coding: utf-8 -*-
"""Regression tests for delivery/publish follow-up items 10, 13, 17 and 18.

Covers transactional publication (ISSUE-10), review confirmation binding to
inputs and normalized plan (ISSUE-13), per-output protection credentials
(ISSUE-17) and isolated per-watermark review previews (ISSUE-18).

All runs use disposable temporary copies; repository examples are never edited.

Run with:
    python -B -m unittest discover -s scripts/tests -t scripts -p "test_recheck_delivery.py" -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz
from PIL import Image

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import builder, delivery, pipeline, project as project_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

REPO_ROOT = SCRIPTS.parent.parent.parent
SAMPLE = REPO_ROOT / "examples" / "evaluation-report"
RENDER = SCRIPTS / "render_pdf.py"
PDF_PROJECT = SCRIPTS / "pdf_project.py"
PHASE = "内部审阅"
OWNER = "Recheck-Owner-Secret-71!"
USER = "Recheck-User-Secret-82!"
SECRET_KEYS = ("PDF_MASTER_OWNER_PASSWORD", "PDF_MASTER_USER_PASSWORD")

REVIEW_PLAN = {
    "schema": "pdf-master-delivery-plan/1",
    "outputs": [
        {"name": "read.pdf", "format": "searchable-pdf"},
        {"name": "review.pdf", "format": "searchable-pdf", "watermark": PHASE},
    ],
}

MIXED_PLAN = {
    "schema": "pdf-master-delivery-plan/1",
    "confidential": False,
    "outputs": [
        {"name": "user.pdf", "format": "searchable-pdf", "protection": {"mode": "open-password"}},
        {"name": "owner.pdf", "format": "searchable-pdf", "protection": {"mode": "owner-only"}},
    ],
}


def sha256_file(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cli(script: Path, args: list[str], owner: str | None = None, user: str | None = None) -> tuple[int, dict | None, str, str]:
    env = {key: value for key, value in os.environ.items() if key not in SECRET_KEYS}
    if owner is not None:
        env[SECRET_KEYS[0]] = owner
    if user is not None:
        env[SECRET_KEYS[1]] = user
    completed = subprocess.run(
        [sys.executable, "-B", str(script), *args],
        capture_output=True, text=True, encoding="utf-8", cwd=str(REPO_ROOT), env=env, timeout=300,
    )
    payload = None
    if completed.stdout.strip():
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            payload = None
    return completed.returncode, payload, completed.stdout, completed.stderr


def run_render(args: list[str], owner: str | None = None, user: str | None = None) -> tuple[int, dict | None, str, str]:
    return run_cli(RENDER, args, owner=owner, user=user)


def directory_hashes(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


def batch_listing(project_root: Path) -> list[str]:
    batches = project_root / "exports" / "batches"
    if not batches.is_dir():
        return []
    return sorted(p.name for p in batches.iterdir())


class RecheckBase(unittest.TestCase):
    def make_temp_dir(self, prefix: str = "pdfm_recheck_delivery_") -> Path:
        tmp = Path(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(shutil.rmtree, tmp, True)
        return tmp

    def copy_sample(self) -> Path:
        tmp = self.make_temp_dir("pdfm_recheck_sample_")
        target = tmp / "sample"
        shutil.copytree(SAMPLE, target)
        return target

    def make_small_project(self, with_image: bool = False) -> project_module.Project:
        tmp = self.make_temp_dir()
        project = project_module.init("t", directory=tmp)
        project.document.update({"title": "测试报告", "author": "测试作者", "confidentiality": "内部资料"})
        project.save()
        (project.content / "00-cover.md").write_text(
            "---\nrole: cover\n---\n# 报告封面\n\n副标题\n", encoding="utf-8")
        figure = ""
        if with_image:
            image = Image.new("RGB", (1600, 900), (196, 72, 40))
            image.save(project.assets / "pic.png")
            image.close()
            figure = (
                '\n<figure class="figure" data-size="medium">\n'
                '<img src="assets/pic.png" alt="测试用纯色示意图">\n'
                "<figcaption>测试示意图</figcaption>\n</figure>\n"
            )
        (project.content / "10-a.md").write_text(
            "# 第一章\n\n这是用于测试的可检索短语，报告正文内容。\n\n第二段正文，保持页面非空。\n"
            + figure,
            encoding="utf-8")
        return project

    def write_plan_file(self, plan: dict, directory: Path | None = None, name: str = "plan.json") -> Path:
        folder = directory or self.make_temp_dir("pdfm_recheck_plan_")
        path = folder / name
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def assert_no_staging_left(self, project_root: Path) -> None:
        for relative in ("build/delivery-staging", "build/publish-staging"):
            path = project_root / relative
            self.assertFalse(path.exists() and any(path.iterdir()), f"staging left behind: {path}")

    def assert_published_pdf_unlocked_and_matching(self, pdf_path: Path, receipt_path: Path) -> dict:
        self.assertTrue(pdf_path.is_file())
        self.assertTrue(receipt_path.is_file())
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(receipt["sha256"], sha256_file(pdf_path))
        self.assertEqual(receipt["sha256"], sha256_file(pdf_path.parent.parent / "build" / "draft.pdf"))
        return receipt


class PublishAtomicityTests(RecheckBase):
    """ISSUE-10: failed publication leaves previous PDF, receipt and backup set intact."""

    def prepare_verified_copy(self) -> tuple[Path, Path, Path, Path]:
        project = self.make_small_project()
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))
        target = project.exports / f"{project.slug}.pdf"
        receipt = project.exports / f"{project.slug}.delivery.json"
        code, payload, stdout, stderr = run_render([str(project.root), "--publish-draft", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["ok"])
        self.assert_published_pdf_unlocked_and_matching(target, receipt)
        return project.root, project.root / "content" / "10-a.md", target, receipt

    def edit_and_reverify(self, root: Path, summary: Path) -> None:
        with summary.open("a", encoding="utf-8") as handle:
            handle.write("\n\nRevision B: 本次修订用于测试发布原子性。\n")
        code, payload, stdout, stderr = run_cli(PDF_PROJECT, ["quick-verify", str(root), "--no-preview", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(payload["status"], "passed", payload.get("errors"))

    def test_backup_move_failure_keeps_previous_release_and_retry_adds_one_backup(self) -> None:
        root, summary, target, receipt_path = self.prepare_verified_copy()
        # Pre-existing unrelated backup must never be touched by rollback.
        sentinel = root / "backup" / "pre-existing-sentinel"
        sentinel.mkdir(parents=True, exist_ok=True)
        (sentinel / "marker.txt").write_text("keep", encoding="utf-8")

        self.edit_and_reverify(root, summary)
        pdf_before = target.read_bytes()
        receipt_before = receipt_path.read_bytes()
        backups_before = directory_hashes(root / "backup")

        project = project_module.load(root)
        real_move = shutil.move

        def fail_backup_move(src: str, dst: str, *args: object, **kwargs: object) -> str:
            if Path(dst).parent == root / "backup":
                raise PermissionError(5, "Access is denied")
            return real_move(src, dst, *args, **kwargs)

        with mock.patch.object(pipeline.shutil, "move", side_effect=fail_backup_move):
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
        self.assertEqual(ctx.exception.code, "publish_failed")
        self.assertNotEqual(ctx.exception.exit_code, 0)
        self.assertEqual(target.read_bytes(), pdf_before)
        self.assertEqual(receipt_path.read_bytes(), receipt_before)
        self.assertEqual(directory_hashes(root / "backup"), backups_before)
        self.assert_no_staging_left(root)

        # Retry succeeds and adds exactly one backup.
        before_count = len([p for p in (root / "backup").iterdir()])
        receipt = pipeline.publish(project)
        after_backups = list((root / "backup").iterdir())
        self.assertEqual(len(after_backups), before_count + 1)
        self.assertTrue(sentinel.joinpath("marker.txt").is_file())
        self.assert_published_pdf_unlocked_and_matching(target, receipt_path)
        self.assertEqual(receipt["sha256"], sha256_file(target))
        self.assert_no_staging_left(root)

    def test_receipt_replace_failure_restores_pdf_and_removes_only_new_backup(self) -> None:
        root, summary, target, receipt_path = self.prepare_verified_copy()
        sentinel = root / "backup" / "pre-existing-sentinel"
        sentinel.mkdir(parents=True, exist_ok=True)
        (sentinel / "marker.txt").write_text("keep", encoding="utf-8")

        self.edit_and_reverify(root, summary)
        pdf_before = target.read_bytes()
        receipt_before = receipt_path.read_bytes()
        backups_before = directory_hashes(root / "backup")
        old_sha = json.loads(receipt_before.decode("utf-8"))["sha256"]
        new_draft_sha = sha256_file(root / "build" / "draft.pdf")
        self.assertNotEqual(old_sha, new_draft_sha)

        real_replace = os.replace

        def fail_receipt_replace(src: str | os.PathLike, dst: str | os.PathLike) -> None:
            if Path(dst) == receipt_path:
                raise PermissionError(5, "Access is denied")
            real_replace(src, dst)

        project = project_module.load(root)
        with mock.patch.object(pipeline.os, "replace", side_effect=fail_receipt_replace):
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
        self.assertEqual(ctx.exception.code, "publish_failed")
        self.assertTrue(ctx.exception.details["rolled_back"])
        self.assertEqual(target.read_bytes(), pdf_before)
        self.assertEqual(receipt_path.read_bytes(), receipt_before)
        self.assertEqual(directory_hashes(root / "backup"), backups_before)
        self.assert_no_staging_left(root)

        receipt = pipeline.publish(project)
        self.assertEqual(receipt["sha256"], sha256_file(target))
        self.assertEqual(json.loads(receipt_path.read_text(encoding="utf-8"))["sha256"], sha256_file(target))
        self.assertEqual(len(list((root / "backup").iterdir())),
                         len({p.split("/")[0] for p in backups_before}) + 1)

    def test_pdf_replace_failure_removes_attempt_backup(self) -> None:
        root, summary, target, receipt_path = self.prepare_verified_copy()
        self.edit_and_reverify(root, summary)
        pdf_before = target.read_bytes()
        receipt_before = receipt_path.read_bytes()
        backups_before = directory_hashes(root / "backup")
        real_replace = os.replace

        def fail_pdf_replace(src: str | os.PathLike, dst: str | os.PathLike) -> None:
            if Path(dst) == target:
                raise PermissionError(5, "Access is denied")
            return real_replace(src, dst)

        project = project_module.load(root)
        with mock.patch.object(pipeline.os, "replace", side_effect=fail_pdf_replace):
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
        self.assertEqual(ctx.exception.code, "publish_failed")
        self.assertEqual(target.read_bytes(), pdf_before)
        self.assertEqual(receipt_path.read_bytes(), receipt_before)
        self.assertEqual(directory_hashes(root / "backup"), backups_before)
        self.assert_no_staging_left(root)

    def test_first_publish_receipt_failure_leaves_no_new_pdf_receipt_or_backup(self) -> None:
        project = self.make_small_project()
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))
        target = project.exports / f"{project.slug}.pdf"
        receipt_path = project.exports / f"{project.slug}.delivery.json"
        real_replace = os.replace

        def fail_receipt_replace(src: str | os.PathLike, dst: str | os.PathLike) -> None:
            if Path(dst) == receipt_path:
                raise PermissionError(5, "Access is denied")
            return real_replace(src, dst)

        with mock.patch.object(pipeline.os, "replace", side_effect=fail_receipt_replace):
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
        self.assertEqual(ctx.exception.code, "publish_failed")
        self.assertFalse(target.exists())
        self.assertFalse(receipt_path.exists())
        self.assertFalse(project.backup.exists() and any(project.backup.iterdir()))
        self.assert_no_staging_left(project.root)

    @unittest.skipUnless(sys.platform == "win32", "Windows CRT open handle lock semantics")
    def test_windows_open_receipt_handle_blocks_publish_cli_and_release_retries(self) -> None:
        root, summary, target, receipt_path = self.prepare_verified_copy()
        before_sha = sha256_file(target)
        self.edit_and_reverify(root, summary)
        pdf_bytes_before = target.read_bytes()
        receipt_bytes_before = receipt_path.read_bytes()
        backups_before = sorted(p.name for p in (root / "backup").iterdir())
        backup_hashes_before = directory_hashes(root / "backup")

        handle = open(receipt_path, "rb")
        try:
            code, payload, stdout, stderr = run_render([str(root), "--publish-draft", "--json"])
            self.assertNotEqual(code, 0, stdout + stderr)
            self.assertEqual(code, 2, stdout + stderr)
            self.assertIsNotNone(payload, stdout + stderr)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"]["code"], "publish_failed")
            self.assertEqual(target.read_bytes(), pdf_bytes_before)
            self.assertEqual(receipt_path.read_bytes(), receipt_bytes_before)
            self.assertEqual(sorted(p.name for p in (root / "backup").iterdir()), backups_before)
            self.assertEqual(directory_hashes(root / "backup"), backup_hashes_before)
            self.assert_no_staging_left(root)
        finally:
            handle.close()

        count_after_failed = len(list((root / "backup").iterdir()))
        self.assertEqual(count_after_failed, len(backups_before))
        code, payload, stdout, stderr = run_render([str(root), "--publish-draft", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["ok"])
        receipt = self.assert_published_pdf_unlocked_and_matching(target, receipt_path)
        self.assertEqual(payload["sha256"], receipt["sha256"])
        self.assertNotEqual(receipt["sha256"], before_sha)
        self.assertEqual(len(list((root / "backup").iterdir())), count_after_failed + 1)

        # Stale draft rejection still refuses publication after a successful retry.
        pdf_after = target.read_bytes()
        receipt_after = receipt_path.read_bytes()
        with summary.open("a", encoding="utf-8") as stream:
            stream.write("\n\nUnverified edit after retry.\n")
        code, payload, stdout, stderr = run_render([str(root), "--publish-draft", "--json"])
        self.assertNotEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertIn(payload["error"]["code"], ("inputs_stale", "draft_stale", "inputs_unverified"))
        self.assertEqual(target.read_bytes(), pdf_after)
        self.assertEqual(receipt_path.read_bytes(), receipt_after)


class ReviewBindingTests(RecheckBase):
    """ISSUE-13: confirmation binds reviewed inputs and normalized plan."""

    def assert_stale_refusal(self, root: Path, plan_path: Path, code_expected: str = "review_stale",
                             expect_input: bool | None = None, expect_plan: bool | None = None,
                             owner: str | None = None, user: str | None = None) -> None:
        batches_before = batch_listing(root)
        exports_before = sorted(p.name for p in (root / "exports").iterdir()) if (root / "exports").is_dir() else []
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--json"], owner=owner, user=user)
        self.assertNotEqual(code, 0, stdout + stderr)
        self.assertIsNotNone(payload, stdout + stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], code_expected, stdout + stderr)
        if code_expected == "review_stale":
            details = payload["error"].get("details") or {}
            if expect_input is not None:
                self.assertEqual(details.get("input_changed"), expect_input, stdout + stderr)
            if expect_plan is not None:
                self.assertEqual(details.get("plan_changed"), expect_plan, stdout + stderr)
            self.assertIn("review", payload["error"].get("hint") or "")
        self.assertEqual(batch_listing(root), batches_before, "stale publish created a delivery batch")
        exports_after = sorted(p.name for p in (root / "exports").iterdir()) if (root / "exports").is_dir() else []
        self.assertEqual(exports_after, exports_before)
        self.assert_no_staging_left(root)

    def test_doc_repro_unconfirmed_summary_edit_requires_review_and_publishes_reviewed_version(self) -> None:
        root = self.copy_sample()
        plan_path = self.write_plan_file(REVIEW_PLAN, directory=root.parent, name="review.json")

        code, payload, stdout, stderr = run_cli(PDF_PROJECT, ["quick-verify", str(root), "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(payload["status"], "passed")

        project = project_module.load(root)
        source_before = builder.resolve_inputs(project)["source"]
        code, review_payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(review_payload["ok"])
        self.assertTrue(review_payload["review"])
        self.assertFalse(review_payload["published"])
        self.assertEqual(batch_listing(root), [])
        self.assertTrue((root / "validation" / "delivery-review.json").is_file())

        summary = root / "content" / "02-executive-summary.md"
        marker = "审阅以后新增且尚未确认的测试句。"
        with summary.open("a", encoding="utf-8") as handle:
            handle.write("\n\n" + marker + "\n")
        source_after = builder.resolve_inputs(project)["source"]
        self.assertNotEqual(source_before, source_after)

        # Without re-review, publication fails before creating any batch or export directory.
        self.assert_stale_refusal(root, plan_path, expect_input=True, expect_plan=False)
        self.assertFalse((root / "exports" / "batches").exists() and list((root / "exports" / "batches").iterdir()))

        # A fresh quick-verify alone does not re-confirm the review.
        code, payload, stdout, stderr = run_cli(PDF_PROJECT, ["quick-verify", str(root), "--no-preview", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assert_stale_refusal(root, plan_path, expect_input=True, expect_plan=False)

        # Re-review re-binds, then non-review delivery publishes exactly the reviewed version.
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(batch_listing(root), [])
        code, batch_payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(batch_payload["ok"])
        batch_dir = root / batch_payload["batch"]
        self.assertEqual(sorted(p.name for p in batch_dir.iterdir()),
                         ["delivery.json", "read.pdf", "review.pdf"])
        with fitz.open(batch_dir / "read.pdf") as doc:
            pages_text = [page.get_text() for page in doc]
            self.assertIn(marker, "".join(pages_text))
            self.assertNotIn(PHASE, "".join(pages_text))
            self.assertTrue(any(marker[:6] in text or marker in text for text in pages_text))
        with fitz.open(batch_dir / "review.pdf") as doc:
            full_text = "".join(page.get_text() for page in doc)
            self.assertIn(marker, full_text)
            for page in doc:
                self.assertIn(PHASE, page.get_text())
        record_text = (root / "validation" / "delivery-review.json").read_text(encoding="utf-8")
        record = json.loads(record_text)
        self.assertNotIn("password", record_text.lower())
        self.assertIn("plan_digest", record)
        self.assertIn("input_digest", record)

    def test_image_asset_and_body_changes_each_require_fresh_review(self) -> None:
        project = self.make_small_project(with_image=True)
        root = project.root
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))
        plan = {
            "schema": "pdf-master-delivery-plan/1",
            "outputs": [{"name": "read.pdf", "format": "searchable-pdf"}],
        }
        plan_path = self.write_plan_file(plan)

        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)

        # 1) Image referenced by content changes -> stale review, no batch.
        image_path = project.assets / "pic.png"
        changed = Image.new("RGB", (1600, 900), (30, 120, 210))
        changed.save(image_path)
        changed.close()
        self.assert_stale_refusal(root, plan_path, expect_input=True, expect_plan=False)

        # Re-review binds the new image; changing body text alone then invalidates again.
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        chapter = project.content / "10-a.md"
        chapter.write_text(chapter.read_text(encoding="utf-8") + "\n\n仅修改正文的一段新句子。\n", encoding="utf-8")
        self.assert_stale_refusal(root, plan_path, expect_input=True, expect_plan=False)

        # 2) New file in assets/ (outside candidates/) also invalidates confirmation.
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        extra = project.assets / "extra-figure.png"
        extra.write_bytes(image_path.read_bytes())
        self.assert_stale_refusal(root, plan_path, expect_input=True, expect_plan=False)

        # Unselected candidates under assets/candidates/ do NOT invalidate review.
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        (project.assets / "candidates").mkdir(parents=True, exist_ok=True)
        (project.assets / "candidates" / "other.png").write_bytes(b"candidate bytes")
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(len(batch_listing(root)), 1)

    def test_plan_output_option_changes_require_review_and_never_store_passwords(self) -> None:
        project = self.make_small_project()
        root = project.root
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))
        base_plan = {
            "schema": "pdf-master-delivery-plan/1",
            "confidential": False,
            "outputs": [
                {"name": "read.pdf", "format": "searchable-pdf"},
                {"name": "img.pdf", "format": "image-pdf", "dpi": 150,
                 "protection": {"mode": "open-password", "permissions": ["print", "accessibility"]}},
            ],
        }
        plan_dir = self.make_temp_dir("pdfm_recheck_plan_")
        plan_path = self.write_plan_file(base_plan, directory=plan_dir)

        code, review_payload, stdout, stderr = run_render(
            [str(root), "--plan", str(plan_path), "--review", "--json"], owner=OWNER, user=USER)
        self.assertEqual(code, 0, stdout + stderr)
        self.assertNotIn(OWNER, stdout + stderr)
        self.assertNotIn(USER, stdout + stderr)
        record_path = root / "validation" / "delivery-review.json"
        record_text = record_path.read_text(encoding="utf-8")
        self.assertNotIn(OWNER, record_text)
        self.assertNotIn(USER, record_text)
        record = json.loads(record_text)
        # Plan digest covers normalized plan only, never password values.
        with mock.patch.dict(os.environ, {SECRET_KEYS[0]: OWNER, SECRET_KEYS[1]: USER}):
            normalized = delivery.normalize_plan(base_plan)
        self.assertEqual(record["plan_digest"], delivery._plan_digest(normalized))

        mutations: dict[str, dict] = {}
        renamed = json.loads(json.dumps(base_plan))
        renamed["outputs"][0]["name"] = "renamed.pdf"
        mutations["name"] = renamed
        reformatted = json.loads(json.dumps(base_plan))
        reformatted["outputs"][1] = {"name": "img.pdf", "format": "searchable-pdf",
                                     "protection": {"mode": "open-password", "permissions": ["print", "accessibility"]}}
        mutations["format"] = reformatted
        watermarked = json.loads(json.dumps(base_plan))
        watermarked["outputs"][0]["watermark"] = PHASE
        mutations["watermark"] = watermarked
        redpi = json.loads(json.dumps(base_plan))
        redpi["outputs"][1]["dpi"] = 300
        mutations["dpi"] = redpi
        mode_changed = json.loads(json.dumps(base_plan))
        mode_changed["outputs"][1]["protection"] = {"mode": "owner-only"}
        mutations["protection_mode"] = mode_changed
        perms_changed = json.loads(json.dumps(base_plan))
        perms_changed["outputs"][1]["protection"]["permissions"] = ["print"]
        mutations["protection_permissions"] = perms_changed
        confidential = json.loads(json.dumps(base_plan))
        confidential["confidential"] = True
        confidential["outputs"][0]["protection"] = {"mode": "open-password"}
        mutations["confidential"] = confidential

        for label, mutated in mutations.items():
            with self.subTest(mutation=label):
                self.write_plan_file(mutated, directory=plan_dir)
                self.assert_stale_refusal(root, plan_path, expect_input=False, expect_plan=True,
                                          owner=OWNER, user=USER)

        # Canonical digest ignores whitespace and key ordering in review.json.
        self.write_plan_file(base_plan, directory=plan_dir)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        reordered = {
            "outputs": [{k: o[k] for k in reversed(list(o.keys()))} for o in raw["outputs"]],
            "confidential": raw["confidential"],
            "schema": raw["schema"],
        }
        plan_path.write_text(json.dumps(reordered, ensure_ascii=False), encoding="utf-8")
        code, batch_payload, stdout, stderr = run_render(
            [str(root), "--plan", str(plan_path), "--json"], owner=OWNER, user=USER)
        self.assertEqual(code, 0, stdout + stderr)
        self.assertNotIn(OWNER, stdout + stderr)
        self.assertNotIn(USER, stdout + stderr)
        batch_dir = root / batch_payload["batch"]
        self.assertTrue((batch_dir / "read.pdf").is_file())
        with fitz.open(batch_dir / "img.pdf") as doc:
            self.assertTrue(doc.needs_pass)
            self.assertGreater(doc.authenticate(USER), 0)
        batch_receipt_text = (batch_dir / "delivery.json").read_text(encoding="utf-8")
        self.assertNotIn(OWNER, batch_receipt_text)
        self.assertNotIn(USER, batch_receipt_text)
        log_text = (root / "validation" / "workflow.log").read_text(encoding="utf-8")
        self.assertNotIn(OWNER, log_text)
        self.assertNotIn(USER, log_text)
        self.assertEqual(batch_listing(root), [Path(batch_payload["batch"]).name])

    def test_direct_delivery_paths_without_prior_review_still_work(self) -> None:
        project = self.make_small_project()
        root = project.root
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))

        code, payload, stdout, stderr = run_render([str(root), "--publish-draft", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["ok"])

        code, payload, stdout, stderr = run_render([str(root), "--deliver", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(payload["ok"])
        self.assertFalse((root / "validation" / "delivery-review.json").exists())

        custom_plan = {"schema": "pdf-master-delivery-plan/1",
                       "outputs": [{"name": "direct.pdf", "format": "searchable-pdf"}]}
        plan_path = self.write_plan_file(custom_plan)
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--json"])
        self.assertEqual(code, 0, stdout + stderr)

        # After reviewing a custom plan, a different bare --deliver is guarded until reviewed.
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        batches_before = batch_listing(root)
        code, payload, stdout, stderr = run_render([str(root), "--deliver", "--json"])
        self.assertNotEqual(code, 0)
        self.assertEqual(payload["error"]["code"], "review_stale")
        self.assertEqual(batch_listing(root), batches_before)

        # --deliver --review reviews the Quick default and then --deliver publishes it.
        code, payload, stdout, stderr = run_render([str(root), "--deliver", "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        code, payload, stdout, stderr = run_render([str(root), "--deliver", "--json"])
        self.assertEqual(code, 0, stdout + stderr)


class MixedProtectionTests(RecheckBase):
    """ISSUE-17: mixed open-password and owner-only outputs resolve credentials per output."""

    def test_mixed_plan_both_orders_password_contract_and_no_secret_leaks(self) -> None:
        for reverse_order in (False, True):
            with self.subTest(reverse_order=reverse_order):
                project = self.make_small_project()
                root = project.root
                report = pipeline.quick_verify(project, with_preview=False)
                self.assertEqual(report["status"], "passed", report.get("errors"))
                plan = json.loads(json.dumps(MIXED_PLAN))
                if reverse_order:
                    plan["outputs"] = list(reversed(plan["outputs"]))
                plan_path = self.write_plan_file(plan, name="mixed.json")

                code, payload, stdout, stderr = run_render(
                    [str(root), "--plan", str(plan_path), "--json"], owner=OWNER, user=USER)
                self.assertEqual(code, 0, stdout + stderr)
                self.assertTrue(payload["ok"])
                batch_dir = root / payload["batch"]
                self.assertEqual(sorted(p.name for p in batch_dir.iterdir()),
                                 ["delivery.json", "owner.pdf", "user.pdf"])

                user_pdf = batch_dir / "user.pdf"
                with fitz.open(user_pdf) as doc:
                    self.assertTrue(doc.needs_pass)
                    with self.assertRaises(Exception):
                        _ = doc[0].get_text()
                    self.assertEqual(doc.authenticate("definitely-wrong-password"), 0)
                    self.assertGreater(doc.authenticate(USER), 0)
                    self.assertEqual(doc.page_count, 2)
                    self.assertIn("可检索短语", "".join(page.get_text() for page in doc))
                with fitz.open(user_pdf) as owner_open:
                    self.assertGreater(owner_open.authenticate(OWNER), 0)

                owner_pdf = batch_dir / "owner.pdf"
                with fitz.open(owner_pdf) as doc:
                    self.assertFalse(doc.needs_pass)
                    self.assertIn("可检索短语", "".join(page.get_text() for page in doc))
                    kind, value = doc.xref_get_key(-1, "Encrypt")
                    self.assertNotIn(kind, ("null", ""))
                    self.assertNotIn(value, ("null", ""))
                with fitz.open(owner_pdf) as owner_probe:
                    self.assertGreater(owner_probe.authenticate(OWNER), 0)

                receipt_text = (batch_dir / "delivery.json").read_text(encoding="utf-8")
                log_text = (root / "validation" / "workflow.log").read_text(encoding="utf-8")
                for secret in (OWNER, USER):
                    self.assertNotIn(secret, stdout + stderr)
                    self.assertNotIn(secret, receipt_text)
                    self.assertNotIn(secret, log_text)

    def test_mixed_confidential_rejection_missing_credentials_and_rollback(self) -> None:
        project = self.make_small_project()
        root = project.root
        report = pipeline.quick_verify(project, with_preview=False)
        self.assertEqual(report["status"], "passed", report.get("errors"))

        confidential_plan = json.loads(json.dumps(MIXED_PLAN))
        confidential_plan["confidential"] = True
        confidential_path = self.write_plan_file(confidential_plan, name="confidential.json")
        code, payload, stdout, stderr = run_render(
            [str(root), "--plan", str(confidential_path), "--json"], owner=OWNER, user=USER)
        self.assertEqual(code, 2, stdout + stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "confidential_delivery_rejected")
        self.assertEqual(batch_listing(root), [])

        mixed_path = self.write_plan_file(MIXED_PLAN, name="mixed.json")
        code, payload, stdout, stderr = run_render([str(root), "--plan", str(mixed_path), "--json"],
                                                   owner=OWNER, user=None)
        self.assertEqual(code, 2, stdout + stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "encryption_password_missing")
        self.assertEqual(payload["error"]["details"]["missing"], ["PDF_MASTER_USER_PASSWORD"])
        self.assertEqual(batch_listing(root), [])

        # Later output failing in build aborts the batch and removes staged partial deliverables.
        original_build = delivery._build_output
        calls: list[str] = []

        def fail_second(output: dict, variant: dict, export_dir: Path, intermediate_dir: Path) -> Path:
            calls.append(output["name"])
            target = original_build(output, variant, export_dir, intermediate_dir)
            if len(calls) == 2:
                raise PdfmError("simulated_late_failure", "Simulated failure on the last output.")
            return target

        with mock.patch.dict(os.environ, {SECRET_KEYS[0]: OWNER, SECRET_KEYS[1]: USER}):
            with mock.patch.object(delivery, "_build_output", side_effect=fail_second):
                with self.assertRaises(PdfmError) as ctx:
                    delivery.deliver(project, MIXED_PLAN)
        self.assertEqual(ctx.exception.code, "simulated_late_failure")
        self.assertEqual(calls, ["user.pdf", "owner.pdf"])
        self.assertEqual(batch_listing(root), [])
        self.assertFalse((root / "exports").exists() and any((root / "exports").iterdir()))
        self.assert_no_staging_left(root)


class ReviewPreviewIsolationTests(RecheckBase):
    """ISSUE-18: review previews never overwrite master validation/preview artifacts."""

    def assert_previews_openable(self, root: Path, payload: dict) -> None:
        self.assertEqual(payload["preview"], payload["previews"][0])
        for item in payload["previews"]:
            sheet = root / item["contact_sheet"]
            pages_dir = root / item["pages_dir"]
            self.assertTrue(sheet.is_file(), item)
            self.assertTrue(sheet.relative_to(root).as_posix().startswith("validation/delivery-preview/"))
            self.assertTrue(pages_dir.is_dir())
            with Image.open(sheet) as image:
                image.verify()
            pngs = sorted(pages_dir.glob("p*.png"))
            self.assertEqual(len(pngs), item["pages"])
            self.assertEqual(item["files"], [p.name for p in pngs])
            for png in pngs:
                with Image.open(png) as image:
                    image.verify()
        for option in payload["options"]:
            matching = [p for p in payload["previews"] if p["watermark"] == option["watermark"]]
            self.assertEqual(len(matching), 1)
            self.assertEqual(option["preview"]["contact_sheet"], matching[0]["contact_sheet"])
            self.assertEqual(option["preview"]["pages_dir"], matching[0]["pages_dir"])
            self.assertEqual(option["preview"]["watermark"], option["watermark"])

    def test_watermarked_master_preview_untouched_and_order_independent_sharing(self) -> None:
        root = self.copy_sample()
        code, payload, stdout, stderr = run_cli(
            PDF_PROJECT, ["quick-verify", str(root), "--watermark", PHASE, "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual(payload["status"], "passed", payload.get("errors"))

        master_preview_dir = root / "validation" / "preview"
        self.assertTrue((master_preview_dir / "contact_sheet.png").is_file())
        master_sheet_sha = sha256_file(master_preview_dir / "contact_sheet.png")
        master_hashes_before = directory_hashes(master_preview_dir)
        master_draft = root / "build" / "draft.pdf"
        master_draft_sha = sha256_file(master_draft)
        self.assertTrue(any(item.startswith("pages/") for item in master_hashes_before))

        plan_path = self.write_plan_file(REVIEW_PLAN, directory=root.parent, name="review.json")
        code, first_payload, stdout, stderr = run_render(
            [str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue(first_payload["review"])
        self.assertFalse(first_payload["published"])
        self.assertEqual([p["watermark"] for p in first_payload["previews"]], [None, PHASE])
        self.assert_previews_openable(root, first_payload)
        self.assertEqual(directory_hashes(master_preview_dir), master_hashes_before)
        self.assertEqual(sha256_file(master_preview_dir / "contact_sheet.png"), master_sheet_sha)
        self.assertEqual(sha256_file(master_draft), master_draft_sha)
        self.assertFalse((root / "validation" / "preview" / "variants").exists())
        self.assertEqual(batch_listing(root), [])

        # Swap output order and add a second unmarked output sharing one preview.
        swapped_plan = {
            "schema": "pdf-master-delivery-plan/1",
            "outputs": [
                {"name": "review.pdf", "format": "searchable-pdf", "watermark": PHASE},
                {"name": "read.pdf", "format": "searchable-pdf"},
                {"name": "read-copy.pdf", "format": "searchable-pdf"},
            ],
        }
        self.write_plan_file(swapped_plan, directory=root.parent, name="review.json")
        code, second_payload, stdout, stderr = run_render(
            [str(root), "--plan", str(plan_path), "--review", "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        self.assertEqual([p["watermark"] for p in second_payload["previews"]], [PHASE, None])
        self.assert_previews_openable(root, second_payload)
        self.assertEqual(directory_hashes(master_preview_dir), master_hashes_before)
        self.assertEqual(sha256_file(master_draft), master_draft_sha)
        self.assertEqual(batch_listing(root), [])

        # Identical watermark states share one preview directory, order-independent across runs.
        first_dirs = {p["watermark"]: p["contact_sheet"] for p in first_payload["previews"]}
        second_dirs = {p["watermark"]: p["contact_sheet"] for p in second_payload["previews"]}
        self.assertEqual(first_dirs, second_dirs)
        self.assertEqual(len({p["contact_sheet"] for p in second_payload["previews"]}), 2)
        self.assertEqual(len({p["pages_dir"] for p in second_payload["previews"]}), 2)

        # Publishing the reviewed plan afterwards applies each output's own watermark correctly.
        code, batch_payload, stdout, stderr = run_render([str(root), "--plan", str(plan_path), "--json"])
        self.assertEqual(code, 0, stdout + stderr)
        batch_dir = root / batch_payload["batch"]
        with fitz.open(batch_dir / "read.pdf") as read_doc, fitz.open(batch_dir / "review.pdf") as review_doc:
            self.assertEqual(read_doc.page_count, review_doc.page_count)
            for page in read_doc:
                self.assertNotIn(PHASE, page.get_text())
            for page in review_doc:
                self.assertIn(PHASE, page.get_text())
        # Master preview and master draft remain untouched by batch publication too.
        self.assertEqual(directory_hashes(master_preview_dir), master_hashes_before)
        self.assertEqual(sha256_file(master_draft), master_draft_sha)


if __name__ == "__main__":
    unittest.main()
