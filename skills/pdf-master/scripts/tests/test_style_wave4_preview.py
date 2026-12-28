# -*- coding: utf-8 -*-
"""Wave 4 preview draft-hash binding and partial-sheet isolation tests.

Uses PyMuPDF-generated PDFs only (no browser required).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz
from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import preview  # noqa: E402
from pdfm import project as project_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_pdf(path: Path, pages: int, marker: str) -> Path:
    doc = fitz.open()
    try:
        for n in range(1, pages + 1):
            page = doc.new_page(width=595.28, height=841.89)
            fill = (0.85, 0.2, 0.2) if marker == "B" else (0.15, 0.35, 0.75)
            page.draw_rect(fitz.Rect(0, 0, 595.28, 80), color=None, fill=fill)
            page.insert_text((40, 50), f"{marker}-{n}", fontsize=26, color=(1, 1, 1))
            page.insert_text((40, 120), f"Body text {marker} page {n} for wave 4 preview tests.", fontsize=11)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def labels_for(count: int) -> list[str]:
    return [str(i) for i in range(1, count + 1)]


class PreviewBindingAndPartialTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-w4-preview-test-")
        self.base = Path(self._tmp.name)
        self.project = project_module.init("preview-w4", directory=self.base)
        self.pdf_a = make_pdf(self.base / "a.pdf", 5, "A")
        self.pdf_b = make_pdf(self.base / "b.pdf", 5, "B")
        self.pages_dir = self.project.validation / "preview" / "pages"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def build(self, **kwargs):
        labels_drawn: list[str] = []
        original = ImageDraw.ImageDraw.text

        def spy(draw_self, xy, text, *args, **kw):
            labels_drawn.append(str(text))
            return original(draw_self, xy, text, *args, **kw)

        with mock.patch.object(ImageDraw.ImageDraw, "text", spy):
            receipt = preview.build(self.project, **kwargs)
        return receipt, labels_drawn

    def test_full_receipt_binding_and_state_sidecar(self) -> None:
        receipt, _ = self.build(pdf_path=self.pdf_a, labels=labels_for(5))
        self.assertEqual(receipt["draft_sha256"], sha256_file(self.pdf_a))
        self.assertEqual(receipt["total_pages"], 5)
        self.assertIs(receipt["partial"], False)
        self.assertIs(receipt["contact_sheet_current"], True)
        self.assertIsNone(receipt["partial_contact_sheet"])
        self.assertTrue(receipt["contact_sheet"].endswith("contact_sheet.png"))
        self.assertEqual(receipt["files"], [f"p{i:03d}.png" for i in range(1, 6)])
        state_path = self.project.validation / "preview" / "preview_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["schema"], preview.PREVIEW_STATE_SCHEMA)
        self.assertEqual(state["page_sources"]["p001.png"], receipt["draft_sha256"])

    def test_partial_never_overwrites_full_sheet_or_deletes_pages(self) -> None:
        self.build(pdf_path=self.pdf_a, labels=labels_for(5))
        full_sheet = self.project.validation / "preview" / "contact_sheet.png"
        full_sha_before = sha256_file(full_sheet)
        receipt, drawn = self.build(pdf_path=self.pdf_b, pages="3", labels=labels_for(5))
        self.assertEqual(sha256_file(full_sheet), full_sha_before)
        self.assertIs(receipt["partial"], True)
        self.assertEqual(receipt["pages"], 1)
        self.assertEqual(receipt["total_pages"], 5)
        self.assertEqual(receipt["draft_sha256"], sha256_file(self.pdf_b))
        self.assertIs(receipt["contact_sheet_current"], False)
        self.assertTrue(receipt["contact_sheet"].endswith("contact_sheet.partial.png"))
        self.assertEqual(receipt["partial_contact_sheet"], receipt["contact_sheet"])
        self.assertTrue((self.project.root / receipt["contact_sheet"]).is_file())
        self.assertEqual(drawn, ["3 / 5"])
        self.assertEqual(receipt["stale_files"], ["p001.png", "p002.png", "p004.png", "p005.png"])
        for name in receipt["stale_files"]:
            self.assertNotIn("/", name)
            self.assertNotIn("\\", name)
            self.assertTrue((self.pages_dir / name).is_file())

    def test_partial_same_draft_keeps_pages_current(self) -> None:
        self.build(pdf_path=self.pdf_a, labels=labels_for(5))
        receipt, drawn = self.build(pdf_path=self.pdf_a, pages="2", labels=labels_for(5))
        self.assertEqual(receipt["stale_files"], [])
        self.assertIs(receipt["contact_sheet_current"], True)
        self.assertEqual(drawn, ["2 / 5"])

    def test_preview_never_unlinks_files(self) -> None:
        with mock.patch.object(Path, "unlink", side_effect=AssertionError("preview must not unlink")):
            self.build(pdf_path=self.pdf_a, labels=labels_for(5))
            self.build(pdf_path=self.pdf_b, pages="1-2", labels=labels_for(5))
            self.build(pdf_path=self.pdf_a, labels=labels_for(5))

    def test_invalid_pages_raise_preview_pages_invalid_and_empty_iterable_renders_nothing(self) -> None:
        for spec in ("abc", "99", "4-2", "-3", ""):
            with self.subTest(spec=spec):
                with self.assertRaises(PdfmError) as ctx:
                    preview.build(self.project, pdf_path=self.pdf_a, pages=spec)
                self.assertEqual(ctx.exception.code, "preview_pages_invalid")
                self.assertEqual(ctx.exception.exit_code, 2)
        self.assertEqual(preview.render_pages(self.pdf_a, self.base / "empty", pages=[]), [])
        self.assertEqual(preview.parse_pages(None, 5), None)

    def test_corrupt_state_and_external_sheet_clobber_not_trusted(self) -> None:
        self.build(pdf_path=self.pdf_a, labels=labels_for(5))
        preview_dir = self.project.validation / "preview"
        state_path = preview_dir / "preview_state.json"
        state_path.write_text("{broken", encoding="utf-8")
        receipt, _ = self.build(pdf_path=self.pdf_a, pages="2", labels=labels_for(5))
        self.assertIs(receipt["contact_sheet_current"], False)
        self.assertEqual(len(receipt["stale_files"]), 4)
        # Rebuild clean full state, then clobber contact_sheet.png bytes externally.
        self.build(pdf_path=self.pdf_a, labels=labels_for(5))
        (preview_dir / "contact_sheet.png").write_bytes(b"not the recorded sheet")
        receipt2, _ = self.build(pdf_path=self.pdf_a, pages="2", labels=labels_for(5))
        self.assertIs(receipt2["contact_sheet_current"], False)

    def test_pdf_preview_cli_json_receipts_and_exit_codes(self) -> None:
        import shutil

        shutil.copy2(self.pdf_a, self.project.draft_pdf)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        script = SCRIPTS / "pdf_preview.py"
        full_proc = subprocess.run(
            [sys.executable, "-B", str(script), str(self.project.root), "--json"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(self.base), env=env, timeout=120,
        )
        self.assertEqual(full_proc.returncode, 0, full_proc.stderr)
        full_body = json.loads(full_proc.stdout)
        self.assertIs(full_body["ok"], True)
        self.assertIs(full_body["partial"], False)
        self.assertEqual(full_body["draft_sha256"], sha256_file(self.pdf_a))

        partial_proc = subprocess.run(
            [sys.executable, "-B", str(script), str(self.project.root), "--pages", "3", "--json"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(self.base), env=env, timeout=120,
        )
        self.assertEqual(partial_proc.returncode, 0, partial_proc.stderr)
        partial_body = json.loads(partial_proc.stdout)
        self.assertIs(partial_body["partial"], True)
        self.assertTrue(partial_body["contact_sheet"].endswith("contact_sheet.partial.png"))
        self.assertIs(partial_body["contact_sheet_current"], True)
        self.assertEqual(partial_body["stale_files"], [])

        bad_proc = subprocess.run(
            [sys.executable, "-B", str(script), str(self.project.root), "--pages", "abc", "--json"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(self.base), env=env, timeout=120,
        )
        self.assertEqual(bad_proc.returncode, 2)
        bad_body = json.loads(bad_proc.stdout)
        self.assertIs(bad_body["ok"], False)
        self.assertEqual(bad_body["error"]["code"], "preview_pages_invalid")


if __name__ == "__main__":
    unittest.main()
