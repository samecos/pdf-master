# -*- coding: utf-8 -*-
"""Tests for source_to_md.py and the source_to_md package (no network access).

Fixtures (PDF, XLSX, PPTX, HTML, CSV, TXT, PNG) are built programmatically in a
temporary directory. The CLI entry script is loaded from disk (the package of
the same name owns `import source_to_md`) and its main() is called in-process.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

FENCE = chr(96) * 3
BS = chr(92)
NL = chr(10)


def _load_cli_module():
    spec = importlib.util.spec_from_file_location("source_to_md_cli", SCRIPTS_DIR / "source_to_md.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CLI = _load_cli_module()

HTML_DOC = """<!doctype html>
<html><head><meta charset="utf-8"><title>Ignored Title</title>
<style>p { color: red; }</style><script>alert('x')</script></head>
<body>
<nav>Site navigation</nav>
<h1>Guide Title</h1>
<p>Intro with <strong>bold</strong> text.</p>
<p># not a heading</p>
<ul><li>First</li><li>Second</li></ul>
<footer>Footer junk</footer>
<aside>Aside junk</aside>
</body></html>
"""


def run_cli(argv):
    """Run the CLI entry in-process; return (exit_code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = CLI.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def run_json(argv):
    code, out, err = run_cli([*argv, "--json"])
    return code, json.loads(out), err


def make_image_bytes(size=(300, 200), color=(200, 30, 30)):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def make_pdf(path: Path):
    """Two-page PDF: heading, paragraph, forged-looking lines, list items, table, image."""
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 80), "Big Title", fontsize=28, fontname="helv")
    page.insert_text((72, 120), "Body paragraph text here about things.", fontsize=11, fontname="helv")
    page.insert_text((72, 145), "# not a heading", fontsize=11, fontname="helv")
    page.insert_text((72, 170), "- first bullet item", fontsize=11, fontname="helv")
    page.insert_image(fitz.Rect(72, 195, 372, 395), stream=make_image_bytes())
    x0, y0, cw, rh = 72, 420, 120, 22
    rows = [["Name", "Score", "Note"], ["Alice", "90", "a|b"], ["Bob", "80", ""]]
    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            rect = fitz.Rect(
                x0 + column_index * cw, y0 + row_index * rh,
                x0 + (column_index + 1) * cw, y0 + (row_index + 1) * rh,
            )
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            if value:
                page.insert_text((rect.x0 + 4, rect.y0 + 15), value, fontsize=10, fontname="helv")
    page.insert_text((72, 515), "1. first numbered item", fontsize=11, fontname="helv")
    page.insert_text((72, 540), FENCE + "code fence attempt", fontsize=11, fontname="helv")
    second = document.new_page()
    second.insert_text((72, 80), "Second Section", fontsize=15, fontname="helv")
    second.insert_text((72, 120), "Another paragraph.", fontsize=11, fontname="helv")
    second.insert_image(fitz.Rect(72, 200, 122, 240), stream=make_image_bytes(size=(50, 40)))
    document.save(str(path))
    document.close()


def make_simple_pdf(path: Path, text: str):
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 90), text, fontsize=12, fontname="helv")
    document.save(str(path))
    document.close()


def make_xlsx(path: Path):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sales"
    sheet.append(["Item", "Qty", "Date"])
    sheet.append(["Pen", 3, date(2024, 1, 2)])
    sheet.append(["Book", 2.5, datetime(2024, 1, 3, 10, 30)])
    sheet.append(["Total", "=B2+B3", None])
    workbook.create_sheet("Empty")
    workbook.save(str(path))
    workbook.close()


def make_pptx(path: Path):
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Quarterly Review"
    frame = slide.placeholders[1].text_frame
    frame.text = "First point"
    frame.add_paragraph().text = "Second point"
    slide.notes_slide.notes_text_frame.text = "Speaker note text"
    second = presentation.slides.add_slide(presentation.slide_layouts[5])
    second.shapes.title.text = "Data"
    table = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "H1"
    table.cell(0, 1).text = "H2"
    table.cell(1, 0).text = "a"
    table.cell(1, 1).text = "b"
    presentation.save(str(path))


class SourceToMdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="pdfm_source_to_md_test_"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.fixtures = cls.tmp / "fixtures"
        cls.fixtures.mkdir()
        cls.pdf = cls.fixtures / "report.pdf"
        make_pdf(cls.pdf)
        cls.html = cls.fixtures / "page.html"
        cls.html.write_text(HTML_DOC, encoding="utf-8")
        cls.csv = cls.fixtures / "data.csv"
        cls.csv.write_text(
            'name,qty,note' + NL + '"Widget, small",4,"a|b"' + NL + 'Gadget,10,ok' + NL, encoding="utf-8"
        )
        cls.xlsx = cls.fixtures / "book.xlsx"
        make_xlsx(cls.xlsx)
        cls.pptx = cls.fixtures / "deck.pptx"
        make_pptx(cls.pptx)
        cls.binary = cls.fixtures / "raw.bin"
        cls.binary.write_bytes(b"\x00\x01\x02binary")
        cls.small_text = cls.fixtures / "small.txt"
        cls.small_text.write_text("hello", encoding="utf-8")

    def out_dir(self, name: str) -> Path:
        return self.tmp / "out" / name

    def convert(self, name: str, inputs):
        out_dir = self.out_dir(name)
        code, receipt, _err = run_json([*[str(i) for i in inputs], "-o", str(out_dir)])
        return out_dir, code, receipt

    # -- PDF ---------------------------------------------------------------

    def test_pdf_conversion(self):
        out_dir, code, receipt = self.convert("pdf", [self.pdf])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        self.assertEqual(set(receipt.keys()), {"ok", "out_dir", "items"})
        self.assertEqual(receipt["out_dir"], str(out_dir))
        self.assertEqual(len(receipt["items"]), 1)
        item = receipt["items"][0]
        self.assertEqual(
            list(item.keys()),
            ["source", "markdown", "assets_dir", "manifest", "status", "pages", "chars", "images", "warnings"],
        )
        self.assertEqual(item["source"], str(self.pdf))
        self.assertEqual(item["status"], "converted")
        self.assertEqual(item["pages"], 2)
        self.assertEqual(item["images"], 1)
        self.assertEqual(item["warnings"], [])
        md_path = Path(item["markdown"])
        self.assertEqual(md_path, out_dir / "report.md")
        self.assertEqual(Path(item["assets_dir"]), out_dir / "report_files")
        self.assertEqual(Path(item["manifest"]), out_dir / "report.manifest.json")

        text = md_path.read_text(encoding="utf-8")
        self.assertEqual(item["chars"], len(text))
        self.assertTrue(text.startswith("<!-- page 1 -->"))
        self.assertIn("# Big Title", text)
        self.assertIn("## Second Section", text)
        paragraph_block = (
            "Body paragraph text here about things." + NL + NL
            + BS + "# not a heading" + NL + NL
            + "- first bullet item"
        )
        self.assertIn(paragraph_block, text)
        self.assertNotIn(NL + "# not a heading", text)
        self.assertIn("1. first numbered item", text)
        self.assertIn(BS + FENCE + "code fence attempt", text)
        self.assertIn("![first bullet item](report_files/image_1.png)", text)
        self.assertIn("| Name | Score | Note |", text)
        self.assertIn("| --- | --- | --- |", text)
        self.assertIn("| Alice | 90 | a" + BS + "|b |", text)
        self.assertIn("| Bob | 80 |  |", text)
        self.assertIn("<!-- page 2 -->", text)
        self.assertIn("Another paragraph.", text)
        # Reading order on page 1.
        markers = [
            "# Big Title", "Body paragraph text", BS + "# not a heading", "- first bullet item",
            "![first bullet item]", "| Name | Score | Note |", "1. first numbered item", "code fence attempt",
            "<!-- page 2 -->", "## Second Section",
        ]
        positions = [text.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        # Table cell text appears once (as table), not duplicated as body text.
        self.assertEqual(text.count("Alice"), 1)

        image = out_dir / "report_files" / "image_1.png"
        self.assertTrue(image.is_file())
        self.assertEqual([p.name for p in (out_dir / "report_files").iterdir()], ["image_1.png"])

        manifest = json.loads((out_dir / "report.manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "pdf-master-source/1")
        self.assertEqual(manifest["type"], "pdf")
        self.assertEqual(manifest["pages"], 2)
        self.assertEqual(manifest["images"], 1)
        self.assertEqual(manifest["chars"], len(text))
        self.assertEqual(manifest["pages_without_text"], [])
        self.assertEqual(manifest["assets"][0]["file"], "image_1.png")
        self.assertEqual(manifest["assets"][0]["page"], 1)
        asset = manifest["assets"][0]
        self.assertEqual(asset["source_page"], 1)
        self.assertEqual(len(asset["bbox"]), 4)
        self.assertIsInstance(asset["caption"], str)
        self.assertIsInstance(asset["context"], str)
        self.assertEqual(manifest["source_path"], os.path.abspath(str(self.pdf)))

    def test_pdf_image_records_caption_and_context_for_figures(self):
        import fitz

        path = self.fixtures / "captioned.pdf"
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 80), "System Overview", fontsize=18, fontname="helv")
        page.insert_text((72, 105), "The camera board is mounted behind the front panel.", fontsize=11, fontname="helv")
        page.insert_image(fitz.Rect(72, 125, 372, 325), stream=make_image_bytes(size=(300, 200)))
        page.insert_text((72, 350), "Figure 1: Camera board layout", fontsize=10, fontname="helv")
        document.save(str(path))
        document.close()

        out_dir, code, receipt = self.convert("pdf_caption", [path])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        manifest = json.loads((out_dir / "captioned.manifest.json").read_text(encoding="utf-8"))
        asset = manifest["assets"][0]
        self.assertEqual(asset["caption"], "Figure 1: Camera board layout")
        self.assertIn("camera board", asset["context"])
        self.assertEqual(asset["source_page"], 1)
        self.assertEqual(len(asset["bbox"]), 4)
        # Extracted assets remain documented in markdown exactly as before.
        text = (out_dir / "captioned.md").read_text(encoding="utf-8")
        self.assertIn("![Figure 1: Camera board layout](captioned_files/image_1.png)", text)

    def test_pdf_rerun_is_idempotent(self):
        out_dir = self.out_dir("pdf_rerun")
        first_code, first, _ = run_json([str(self.pdf), "-o", str(out_dir)])
        first_text = Path(first["items"][0]["markdown"]).read_text(encoding="utf-8")
        first_manifest = Path(first["items"][0]["manifest"]).read_text(encoding="utf-8")
        second_code, second, _ = run_json([str(self.pdf), "-o", str(out_dir)])
        self.assertEqual((first_code, second_code), (0, 0))
        self.assertEqual(second["items"][0]["markdown"], first["items"][0]["markdown"])
        self.assertEqual(Path(second["items"][0]["markdown"]).read_text(encoding="utf-8"), first_text)
        self.assertEqual(Path(second["items"][0]["manifest"]).read_text(encoding="utf-8"), first_manifest)
        names = sorted(p.name for p in out_dir.iterdir())
        self.assertEqual(names, ["report.manifest.json", "report.md", "report_files"])

    def test_pdf_page_without_text_warns_but_succeeds(self):
        blank = self.fixtures / "blank.pdf"
        import fitz

        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 90), "Only page text", fontsize=12, fontname="helv")
        document.new_page()
        document.save(str(blank))
        document.close()
        _out_dir, code, receipt = self.convert("blank", [blank])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertEqual(item["pages"], 2)
        self.assertEqual(item["images"], 0)
        self.assertIsNone(item["assets_dir"])
        self.assertTrue(any("page 2" in warning for warning in item["warnings"]))
        manifest = json.loads(Path(item["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["pages_without_text"], [2])
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        self.assertIn("<!-- page 2 -->", text)
        self.assertIn("Only page text", text)

    # -- Office ------------------------------------------------------------

    def test_xlsx_conversion(self):
        out_dir, code, receipt = self.convert("xlsx", [self.xlsx])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertEqual(item["pages"], 2)
        self.assertIsNone(item["assets_dir"])
        self.assertEqual(Path(item["manifest"]), out_dir / "book.manifest.json")
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        self.assertEqual(item["source"], str(self.xlsx))
        self.assertEqual(Path(item["markdown"]), out_dir / "book.md")
        expected = NL.join([
            "## Sales",
            "",
            "| Item | Qty | Date |",
            "| --- | --- | --- |",
            "| Pen | 3 | 2024-01-02 |",
            "| Book | 2.5 | 2024-01-03T10:30:00 |",
            "| Total |  |  |",
            "",
            "## Empty",
            "",
            "_(empty sheet)_",
            "",
        ])
        self.assertEqual(text, expected)
        self.assertNotIn("=B2+B3", text)
        self.assertEqual(item["chars"], len(text))

    def test_xlsx_row_cap_warns(self):
        from openpyxl import Workbook

        path = self.fixtures / "long.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "T"
        sheet.append(["H"])
        for index in range(6):
            sheet.append(["row" + str(index)])
        workbook.save(str(path))
        workbook.close()
        out_dir = self.out_dir("xlsx_cap")
        with mock.patch("source_to_md.office.MAX_SHEET_ROWS", 3):
            code, receipt, _ = run_json([str(path), "-o", str(out_dir)])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertTrue(any("truncated at 3 rows" in warning for warning in item["warnings"]))
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        self.assertIn("| row0 |", text)
        self.assertIn("| row1 |", text)
        self.assertNotIn("row2", text)

    def test_pptx_conversion(self):
        out_dir, code, receipt = self.convert("pptx", [self.pptx])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertEqual(item["pages"], 2)
        self.assertEqual(Path(item["manifest"]), out_dir / "deck.manifest.json")
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        self.assertEqual(Path(item["markdown"]), out_dir / "deck.md")
        self.assertIn("## Slide 1 — Quarterly Review", text)
        self.assertIn("- First point", text)
        self.assertIn("- Second point", text)
        self.assertIn("<!-- notes -->", text)
        self.assertIn("Speaker note text", text)
        self.assertIn("## Slide 2 — Data", text)
        self.assertIn("| H1 | H2 |", text)
        self.assertIn("| --- | --- |", text)
        self.assertIn("| a | b |", text)
        self.assertLess(text.index("<!-- notes -->"), text.index("Speaker note text"))
        self.assertLess(text.index("Speaker note text"), text.index("## Slide 2"))

    def test_docx_without_python_docx_is_skipped(self):
        path = self.fixtures / "draft.docx"
        path.write_bytes(b"not a real docx, only a dependency probe")
        if importlib.util.find_spec("docx") is not None:
            self.skipTest("python-docx is installed in this environment")
        _out_dir, code, receipt = self.convert("docx", [path])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "skipped")
        self.assertEqual(item["reason"], "dependency_missing")
        self.assertIsNone(item["markdown"])
        self.assertIsNone(item["manifest"])
        self.assertIsNone(item["assets_dir"])
        self.assertTrue(any("pip install python-docx" in warning for warning in item["warnings"]))

    # -- HTML / text / tables ---------------------------------------------

    def test_html_conversion_drops_chrome_and_escapes_text(self):
        _out_dir, code, receipt = self.convert("html", [self.html])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertEqual(item["source"], str(self.html))
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        self.assertIn("# Guide Title", text)
        self.assertIn("**bold**", text)
        self.assertIn(BS + "# not a heading", text)
        self.assertIn("- First", text)
        self.assertIn("- Second", text)
        for dropped in ("Site navigation", "Footer junk", "Aside junk", "alert(", "color: red", "Ignored Title"):
            self.assertNotIn(dropped, text)
        self.assertEqual(item["chars"], len(text))

    def test_csv_becomes_pipe_table(self):
        _out_dir, code, receipt = self.convert("csv", [self.csv])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertIsNone(item["pages"])
        text = Path(item["markdown"]).read_text(encoding="utf-8")
        expected = NL.join([
            "| name | qty | note |",
            "| --- | --- | --- |",
            "| Widget, small | 4 | a" + BS + "|b |",
            "| Gadget | 10 | ok |",
            "",
        ])
        self.assertEqual(text, expected)

    def test_tsv_becomes_pipe_table(self):
        path = self.fixtures / "data.tsv"
        path.write_text("a" + chr(9) + "b" + NL + "1" + chr(9) + "2" + NL, encoding="utf-8")
        _out_dir, code, receipt = self.convert("tsv", [path])
        self.assertEqual(code, 0)
        text = Path(receipt["items"][0]["markdown"]).read_text(encoding="utf-8")
        self.assertEqual(text, "| a | b |" + NL + "| --- | --- |" + NL + "| 1 | 2 |" + NL)

    def test_txt_copy_strips_bom_and_normalizes_newlines(self):
        path = self.fixtures / "notes.txt"
        path.write_bytes(b"\xef\xbb\xbfLine one\r\nLine two\r\n")
        out_dir, code, receipt = self.convert("txt", [path])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertIsNone(item["pages"])
        self.assertEqual(Path(item["manifest"]), out_dir / "notes.manifest.json")
        self.assertEqual(Path(item["markdown"]).read_text(encoding="utf-8"), "Line one" + NL + "Line two" + NL)
        self.assertEqual(item["chars"], len("Line one" + NL + "Line two" + NL))

    # -- images / unsupported / failures -----------------------------------

    # -- overwrite safety ---------------------------------------------------

    def test_existing_unowned_markdown_is_never_overwritten(self):
        source = self.fixtures / "memo.txt"
        source.write_text("hello\n", encoding="utf-8")
        out_dir = self.fixtures / "guard_out"
        out_dir.mkdir(exist_ok=True)
        (out_dir / "memo.md").write_text("USER FILE\n", encoding="utf-8")
        code, receipt, _err = run_json([str(source), "-o", str(out_dir)])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "converted")
        self.assertEqual(Path(item["markdown"]), out_dir / "memo_2.md")
        self.assertEqual((out_dir / "memo.md").read_text(encoding="utf-8"), "USER FILE\n")
        again, receipt_again, _err = run_json([str(source), "-o", str(out_dir)])
        self.assertEqual(again, 0)
        self.assertEqual(Path(receipt_again["items"][0]["markdown"]), out_dir / "memo_2.md")

    def test_markdown_input_in_place_is_left_untouched(self):
        source = self.fixtures / "keep.md"
        source.write_bytes(b"\xef\xbb\xbf# Title\r\n\r\nBody\r\n")
        before = source.read_bytes()
        code, receipt, _err = run_json([str(source), "-o", str(self.fixtures)])
        self.assertEqual(code, 0)
        item = receipt["items"][0]
        self.assertEqual(item["status"], "copied")
        self.assertEqual(Path(item["markdown"]).resolve(), source.resolve())
        self.assertEqual(source.read_bytes(), before)

    def test_image_is_copied_with_vision_manifest(self):
        path = self.fixtures / "photo.png"
        path.write_bytes(make_image_bytes(size=(24, 24)))
        out_dir, code, receipt = self.convert("image", [path])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "copied")
        self.assertIsNone(item["markdown"])
        self.assertIsNone(item["assets_dir"])
        self.assertEqual(item["images"], 1)
        self.assertEqual(item["chars"], 0)
        copied = out_dir / "photo.png"
        self.assertTrue(copied.is_file())
        self.assertEqual(copied.read_bytes(), path.read_bytes())
        manifest_path = Path(item["manifest"])
        self.assertEqual(manifest_path, out_dir / "photo.manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertTrue(manifest["requires_vision"])
        self.assertIn("vision", manifest["note"])
        self.assertEqual(manifest["copied_file"], str(copied))

    def test_unsupported_type_is_skipped_not_failed(self):
        path = self.binary
        _out_dir, code, receipt = self.convert("unsupported", [path, self.csv])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        self.assertEqual([item["status"] for item in receipt["items"]], ["skipped", "converted"])
        skipped = receipt["items"][0]
        self.assertEqual(
            list(skipped.keys()),
            ["source", "markdown", "assets_dir", "manifest", "status", "reason", "pages", "chars", "images", "warnings"],
        )
        self.assertEqual(skipped["reason"], "unsupported_type")
        self.assertIsNone(skipped["markdown"])
        self.assertIsNone(skipped["assets_dir"])
        self.assertIsNone(skipped["manifest"])
        self.assertIsNone(skipped["pages"])
        self.assertEqual(skipped["chars"], 0)
        self.assertEqual(skipped["images"], 0)

    def test_missing_input_fails_run(self):
        out_dir = self.out_dir("missing")
        missing = self.tmp / "does_not_exist.pdf"
        code, receipt, _ = run_json([str(missing), "-o", str(out_dir)])
        self.assertEqual(code, 1)
        self.assertFalse(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertEqual(item["reason"], "not_found")
        self.assertEqual(item["source"], str(missing))
        self.assertIsNone(item["markdown"])
        self.assertFalse(missing.exists())

    def test_non_http_url_is_rejected(self):
        out_dir = self.out_dir("ftp")
        code, receipt, _ = run_json(["ftp://example.invalid/file.pdf", "-o", str(out_dir)])
        self.assertEqual(code, 1)
        self.assertFalse(receipt["ok"])
        self.assertEqual(receipt["items"][0]["status"], "failed")
        self.assertEqual(receipt["items"][0]["reason"], "unsupported_url")

    def test_oversized_input_is_refused(self):
        path = self.small_text
        out_dir = self.out_dir("oversized")
        with mock.patch("source_to_md.runner.MAX_INPUT_BYTES", 4):
            code, receipt, _ = run_json([str(path), "-o", str(out_dir)])
        self.assertEqual(code, 1)
        self.assertFalse(receipt["ok"])
        item = receipt["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertEqual(item["reason"], "input_too_large")
        self.assertTrue(any("limit is" in warning for warning in item["warnings"]))
        self.assertIsNone(item["markdown"])
        self.assertFalse((out_dir / "small.md").exists())

    # -- naming / inputs ---------------------------------------------------

    def test_collision_safe_naming_in_one_run(self):
        dir_a = self.fixtures / "collision_a"
        dir_b = self.fixtures / "collision_b"
        dir_a.mkdir(exist_ok=True)
        dir_b.mkdir(exist_ok=True)
        first = dir_a / "report.pdf"
        second = dir_b / "report.pdf"
        make_pdf(first)
        make_simple_pdf(second, "Second document body")
        out_dir, code, receipt = self.convert("collision", [first, second])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        first_item, second_item = receipt["items"]
        self.assertEqual(Path(first_item["markdown"]), out_dir / "report.md")
        self.assertEqual(Path(first_item["assets_dir"]), out_dir / "report_files")
        self.assertEqual(Path(second_item["markdown"]), out_dir / "report_2.md")
        self.assertIsNone(second_item["assets_dir"])
        self.assertEqual(Path(second_item["manifest"]), out_dir / "report_2.manifest.json")
        self.assertIn("Second document body", (out_dir / "report_2.md").read_text(encoding="utf-8"))
        self.assertIn("# Big Title", (out_dir / "report.md").read_text(encoding="utf-8"))

        # Re-running regenerates the same files in place.
        _code2, receipt2, _ = run_json([str(first), str(second), "-o", str(out_dir)])
        self.assertEqual(
            [item["markdown"] for item in receipt2["items"]],
            [str(out_dir / "report.md"), str(out_dir / "report_2.md")],
        )
        self.assertEqual(sorted(p.name for p in out_dir.iterdir()), [
            "report.manifest.json", "report.md", "report_2.manifest.json", "report_2.md", "report_files",
        ])

    def test_collision_detected_across_runs_via_manifest(self):
        dir_a = self.fixtures / "cross_a"
        dir_b = self.fixtures / "cross_b"
        dir_a.mkdir(exist_ok=True)
        dir_b.mkdir(exist_ok=True)
        with_image = dir_a / "brief.pdf"
        plain = dir_b / "brief.pdf"
        make_pdf(with_image)
        make_simple_pdf(plain, "Other brief")
        out_dir = self.out_dir("cross_run")
        _c1, receipt1, _ = run_json([str(plain), "-o", str(out_dir)])
        self.assertEqual(Path(receipt1["items"][0]["markdown"]), out_dir / "brief.md")
        _c2, receipt2, _ = run_json([str(with_image), "-o", str(out_dir)])
        item = receipt2["items"][0]
        self.assertEqual(Path(item["markdown"]), out_dir / "brief_2.md")
        self.assertEqual(Path(item["assets_dir"]), out_dir / "brief_2_files")
        self.assertEqual(Path(item["manifest"]), out_dir / "brief_2.manifest.json")
        self.assertIn("Other brief", (out_dir / "brief.md").read_text(encoding="utf-8"))
        self.assertIn("# Big Title", (out_dir / "brief_2.md").read_text(encoding="utf-8"))

    def test_directory_is_expanded_non_recursively_sorted_skipping_underscores(self):
        folder = self.tmp / "batch"
        folder.mkdir()
        (folder / "b_notes.txt").write_text("beta", encoding="utf-8")
        (folder / "a_data.csv").write_text("h" + NL + "v" + NL, encoding="utf-8")
        (folder / "_draft.txt").write_text("skip me", encoding="utf-8")
        (folder / "c.manifest.json").write_text("{}", encoding="utf-8")
        (folder / "nested").mkdir()
        (folder / "nested" / "deep.txt").write_text("not expanded", encoding="utf-8")
        out_dir, code, receipt = self.convert("batch", [folder])
        self.assertEqual(code, 0)
        self.assertTrue(receipt["ok"])
        self.assertEqual(
            [item["source"] for item in receipt["items"]],
            [str(folder / "a_data.csv"), str(folder / "b_notes.txt")],
        )
        self.assertEqual([item["status"] for item in receipt["items"]], ["converted", "converted"])
        self.assertFalse((out_dir / "deep.md").exists())

    def test_default_out_dir_is_first_input_directory(self):
        folder = self.tmp / "defaults"
        folder.mkdir()
        source = folder / "input.csv"
        source.write_text("a,b" + NL + "1,2" + NL, encoding="utf-8")
        code, receipt, _ = run_json([str(source)])
        self.assertEqual(code, 0)
        self.assertEqual(Path(receipt["out_dir"]), folder.resolve())
        self.assertEqual(Path(receipt["items"][0]["markdown"]), folder.resolve() / "input.md")
        self.assertTrue((folder / "input.md").is_file())

    def test_human_mode_prints_one_line_per_item(self):
        out_dir = self.out_dir("human")
        code, out, _err = run_cli([str(self.csv), str(self.binary), "-o", str(out_dir)])
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("converted"))
        self.assertIn("data.md", lines[0])
        self.assertTrue(lines[1].startswith("skipped"))
        self.assertIn("unsupported_type", lines[1])
        self.assertIn("1 converted, 0 copied, 1 skipped, 0 failed", lines[2])


if __name__ == "__main__":
    unittest.main()
