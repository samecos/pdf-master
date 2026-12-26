# -*- coding: utf-8 -*-
"""End-to-end tests for scripts/pdf_edit.py.

Fixtures are generated in a temporary directory with PyMuPDF; every test drives
the CLI through a real subprocess so receipts, exit codes and stdout-only JSON
are checked the way a harness sees them.

Run with:
    python -m unittest discover -s scripts/tests -t scripts -p "test_pdf_edit.py" -v
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fitz

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
SCRIPT = SCRIPTS_DIR / "pdf_edit.py"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pdfm import postprocess, project as project_module  # noqa: E402

DENG = postprocess.resolve_font_file("DengXian")
OWNER = "Own3r-S3cret-Pw!"
USER = "Us3r-S3cret-Pw!"
SECRET_KEYS = ("PDF_MASTER_OWNER_PASSWORD", "PDF_MASTER_USER_PASSWORD")


def posix(path: Path) -> str:
    return str(path).replace("\\", "/")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_lines(page: fitz.Page) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            rows.append({
                "text": "".join(span["text"] for span in line["spans"]),
                "rect": fitz.Rect(line["bbox"]),
                "dir": tuple(line.get("dir", (1.0, 0.0))),
            })
    return rows


def make_fixture_a(path: Path) -> None:
    """4 pages: headings at 24/15 pt, 11 pt body text, one link, outline, metadata."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Chapter One", fontsize=24, fontname="hebo")
    page.insert_text((72, 110), "Page 1 body text with secret-token-1 and keep-me words", fontsize=11, fontname="helv")
    page.insert_text((72, 126), "Additional filler line for page one median size", fontsize=11, fontname="helv")

    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Section A", fontsize=15, fontname="hebo")
    page.insert_text((72, 110), "Page 2 body text with secret-token-2 and keep-me words", fontsize=11, fontname="helv")
    page.insert_text((72, 126), "Additional filler line for page two median size", fontsize=11, fontname="helv")

    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Chapter Two", fontsize=24, fontname="hebo")
    page.insert_text((72, 110), "Page 3 body text with secret-token-3 and keep-me words", fontsize=11, fontname="helv")
    page.insert_text((72, 126), "Additional filler line for page three median size", fontsize=11, fontname="helv")

    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Long Heading Line One", fontsize=24, fontname="hebo")
    page.insert_text((72, 100), "Long Heading Line Two", fontsize=24, fontname="hebo")
    page.insert_text((72, 150), "Page 4 body text with secret-token-4 and keep-me words", fontsize=11, fontname="helv")
    page.insert_text((72, 166), "Additional filler line for page four median size", fontsize=11, fontname="helv")

    doc[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 140, 240, 158), "uri": "https://example.com/"})
    doc.set_metadata({
        "title": "Source Title", "author": "Source Author", "subject": "Source Subject",
        "keywords": "", "creator": "fixtures", "producer": "tests",
        "creationDate": "", "modDate": "", "trapped": "",
    })
    doc.set_toc([[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


def make_fixture_b(path: Path) -> None:
    """2 pages with its own outline, a B- page label prefix and different metadata."""
    doc = fitz.open()
    for index in (1, 2):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Second doc page {index} text", fontsize=11, fontname="helv")
    doc.set_metadata({"title": "Second Title", "author": "B Author"})
    doc.set_toc([[1, "Beta Chapter", 1]])
    doc.set_page_labels([{"startpage": 0, "prefix": "B-", "style": "D", "firstpagenum": 1}])
    doc.save(str(path), garbage=4, deflate=True)
    doc.close()


class PdfEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="pdf_edit_test_"))
        cls.a = cls.tmp / "four-page.pdf"
        cls.b = cls.tmp / "two-page.pdf"
        make_fixture_a(cls.a)
        make_fixture_b(cls.b)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- helpers ---------------------------------------------------------

    def out(self, name: str) -> Path:
        return self.tmp / name

    def toc_file(self, name: str, data: object) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def run_tool(self, *args: str, env: dict[str, str] | None = None):
        child_env = {k: v for k, v in os.environ.items() if k not in SECRET_KEYS}
        if env:
            child_env.update(env)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=child_env, cwd=str(self.tmp), timeout=180,
        )
        payload = None
        if "--json" in args:
            try:
                payload = json.loads(proc.stdout)
            except json.JSONDecodeError:
                payload = None
        return proc.returncode, payload, proc.stdout, proc.stderr

    def assert_receipt(self, payload, command: str, input_path: Path, output_path: Path | None = None) -> None:
        self.assertIsNotNone(payload)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], command)
        self.assertEqual(payload["input"], posix(input_path))
        self.assertEqual(
            set(payload["preserved"]),
            {"tagged", "links_before", "links_after", "outline_before", "outline_after"},
        )
        self.assertIsInstance(payload["details"], dict)
        self.assertIsInstance(payload["pages"], int)
        if output_path is None:
            self.assertIsNone(payload["output"])
        else:
            self.assertEqual(payload["output"], posix(output_path))
            if output_path.is_dir():
                # split writes a directory of part files; its sha256 covers the parts in order
                self.assertEqual(len(payload["sha256"]), 64)
            else:
                self.assertTrue(output_path.is_file())
                self.assertEqual(payload["sha256"], sha256_file(output_path))

    # -- info ------------------------------------------------------------

    def test_info(self) -> None:
        code, payload, stdout, stderr = self.run_tool("info", str(self.a), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "info", self.a, None)
        self.assertEqual(payload["pages"], 4)
        self.assertEqual(payload["sha256"], sha256_file(self.a))
        self.assertEqual(payload["preserved"], {
            "tagged": False, "links_before": 1, "links_after": 1, "outline_before": 2, "outline_after": 2,
        })
        details = payload["details"]
        self.assertEqual(details["page_sizes"], [{"width": 595.0, "height": 842.0, "pages": 4}])
        self.assertEqual(details["rotations"], {"0": 4})
        self.assertEqual(details["outline_entries"], 2)
        self.assertEqual(details["metadata"]["title"], "Source Title")
        self.assertEqual(details["metadata"]["author"], "Source Author")
        self.assertEqual(details["metadata"]["creator"], "fixtures")
        self.assertEqual(details["metadata"]["producer"], "tests")
        self.assertIs(details["tagged"], False)
        self.assertIs(details["encrypted"], False)
        self.assertIs(details["needs_password"], False)
        self.assertEqual(details["labels"], ["1", "2", "3", "4"])
        self.assertEqual(details["page_label_ranges"], [])
        self.assertEqual(details["size_bytes"], self.a.stat().st_size)
        self.assertEqual(details["links"], 1)
        fonts = {(item["basefont"], item["type"]): item for item in details["fonts"]}
        self.assertIn(("Helvetica", "Type1"), fonts)
        self.assertIn(("Helvetica-Bold", "Type1"), fonts)
        self.assertEqual(fonts[("Helvetica", "Type1")]["pages"], [1, 2, 3, 4])
        self.assertFalse(fonts[("Helvetica", "Type1")]["embedded"])

        # fixture B carries explicit page labels
        code, payload, _, _ = self.run_tool("info", str(self.b), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["labels"], ["B-1", "B-2"])
        self.assertEqual(payload["details"]["page_label_ranges"][0]["prefix"], "B-")
        self.assertEqual(payload["details"]["page_label_ranges"][0]["start_page"], 1)

    def test_info_human_output(self) -> None:
        code, payload, stdout, stderr = self.run_tool("info", str(self.a))
        self.assertEqual(code, 0, stderr)
        self.assertIsNone(payload)
        self.assertIn("info:", stdout)
        self.assertIn("pages: 4", stdout)

    # -- metadata --------------------------------------------------------

    def test_metadata_partial_update(self) -> None:
        out = self.out("meta-partial.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "metadata", str(self.a), "-o", str(out), "--title", "新标题 New Title", "--lang", "zh-CN", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "metadata", self.a, out)
        self.assertEqual(payload["details"]["changed"], ["title", "lang"])
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.metadata["title"], "新标题 New Title")
            self.assertEqual(doc.metadata["author"], "Source Author")
            self.assertEqual(doc.metadata["subject"], "Source Subject")
            self.assertEqual(doc.metadata["creator"], "fixtures")
            self.assertEqual(doc.metadata["producer"], "tests")
            self.assertEqual(doc.xref_get_key(doc.pdf_catalog(), "Lang"), ("string", "zh-CN"))
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
            self.assertEqual(len(doc[0].get_links()), 1)
        finally:
            doc.close()

        # setting only author leaves the original title untouched
        out2 = self.out("meta-author.pdf")
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(out2), "--author", "New Author", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["changed"], ["author"])
        doc = fitz.open(str(out2))
        try:
            self.assertEqual(doc.metadata["author"], "New Author")
            self.assertEqual(doc.metadata["title"], "Source Title")
        finally:
            doc.close()

    def test_metadata_validation(self) -> None:
        none_out = self.out("meta-none.pdf")
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(none_out), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_option")
        self.assertFalse(none_out.exists())
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(self.out("meta-badlang.pdf")),
                                            "--lang", "zh_CN); evil", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_lang")

    # -- output guards ---------------------------------------------------

    def test_write_guards(self) -> None:
        target = self.out("guard-existing.pdf")
        target.write_bytes(b"%PDF-1.4\nplaceholder\n")
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(target), "--title", "X", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "output_exists")
        self.assertEqual(target.read_bytes(), b"%PDF-1.4\nplaceholder\n")
        code, payload, stdout, stderr = self.run_tool(
            "metadata", str(self.a), "-o", str(target), "--title", "X", "--force", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["output"], posix(target))
        self.assertEqual(sha256_file(target), payload["sha256"])
        doc = fitz.open(str(target))
        try:
            self.assertEqual(doc.metadata["title"], "X")
            self.assertEqual(doc.page_count, 4)
        finally:
            doc.close()

        # never overwrite the input, even with --force
        before = sha256_file(self.a)
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(self.a), "--title", "X", "--force", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "output_is_input")
        self.assertEqual(sha256_file(self.a), before)

        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(self.out("guard.txt")), "--title", "X", "--json")
        self.assertEqual(payload["error"]["code"], "invalid_output")
        self.assertFalse(self.out("guard.txt").exists())

        code, payload, _, _ = self.run_tool("metadata", str(self.a), "--title", "X", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_output")

    # -- outline ---------------------------------------------------------

    def test_outline_toc(self) -> None:
        toc = self.toc_file("toc-good.json", [
            {"level": 1, "title": "Intro", "page": 1},
            {"level": 2, "title": "Details", "page": 2},
            {"level": 1, "title": "End", "page": 4},
        ])
        out = self.out("outline-toc.pdf")
        code, payload, stdout, stderr = self.run_tool("outline", str(self.a), "--toc", str(toc), "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "outline", self.a, out)
        self.assertEqual(payload["details"]["source"], "toc")
        self.assertEqual(payload["details"]["entries"], 3)
        self.assertEqual(payload["preserved"]["outline_before"], 2)
        self.assertEqual(payload["preserved"]["outline_after"], 3)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.get_toc(), [[1, "Intro", 1], [2, "Details", 2], [1, "End", 4]])
        finally:
            doc.close()

    def test_outline_invalid_toc(self) -> None:
        cases = [
            ("jump.json", [{"level": 1, "title": "A", "page": 1}, {"level": 3, "title": "B", "page": 2}], "invalid_toc"),
            ("first2.json", [{"level": 2, "title": "A", "page": 1}], "invalid_toc"),
            ("page9.json", [{"level": 1, "title": "A", "page": 9}], "invalid_toc"),
            ("notitle.json", [{"level": 1, "title": "   ", "page": 1}], "invalid_toc"),
            ("page0.json", [{"level": 1, "title": "A", "page": 0}], "invalid_toc"),
            ("obj.json", {"level": 1}, "invalid_toc"),
            ("empty.json", [], "invalid_toc"),
        ]
        for index, (name, data, expected) in enumerate(cases):
            toc = self.toc_file(name, data)
            out = self.out(f"outline-bad-{index}.pdf")
            code, payload, stdout, stderr = self.run_tool("outline", str(self.a), "--toc", str(toc), "-o", str(out), "--json")
            self.assertEqual(code, 2, (name, stdout, stderr))
            self.assertFalse(payload["ok"], name)
            self.assertEqual(payload["error"]["code"], expected, name)
            self.assertFalse(out.exists(), name)

        code, payload, _, _ = self.run_tool("outline", str(self.a), "-o", str(self.out("outline-none.pdf")), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_option")
        good = self.toc_file("toc-both.json", [{"level": 1, "title": "Intro", "page": 1}])
        code, payload, _, _ = self.run_tool("outline", str(self.a), "--toc", str(good), "--auto",
                                            "-o", str(self.out("outline-both.pdf")), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "conflicting_options")
        code, payload, _, _ = self.run_tool("outline", str(self.a), "--toc", str(self.tmp / "missing.json"),
                                            "-o", str(self.out("outline-nf.pdf")), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "toc_not_found")

    def test_outline_auto(self) -> None:
        out = self.out("outline-auto.pdf")
        code, payload, stdout, stderr = self.run_tool("outline", str(self.a), "--auto", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "outline", self.a, out)
        details = payload["details"]
        self.assertEqual(details["source"], "auto")
        self.assertEqual(details["entries"], 4)
        self.assertEqual(details["body_median_size"], 11.0)
        self.assertEqual(details["level1_threshold"], 17.6)
        self.assertEqual(details["level2_threshold"], 14.3)
        self.assertIs(details["truncated"], False)
        self.assertEqual(payload["preserved"]["outline_before"], 2)
        self.assertEqual(payload["preserved"]["outline_after"], 4)
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.get_toc(), [
                [1, "Chapter One", 1],
                [2, "Section A", 2],
                [1, "Chapter Two", 3],
                [1, "Long Heading Line One Long Heading Line Two", 4],
            ])
        finally:
            doc.close()

    # -- page numbers ----------------------------------------------------

    @unittest.skipUnless(DENG is not None, "DengXian static font is not installed")
    def test_page_numbers_default(self) -> None:
        out = self.out("pn-default.pdf")
        code, payload, stdout, stderr = self.run_tool("page-numbers", str(self.a), "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "page-numbers", self.a, out)
        details = payload["details"]
        self.assertEqual(details["font"], "DengXian")
        self.assertTrue(str(details["font_file"]).lower().endswith("deng.ttf"))
        self.assertIs(details["font_fallback"], False)
        self.assertTrue(details["fonts_subset"])
        self.assertEqual(details["numbered_pages"], [1, 2, 3, 4])
        self.assertEqual(details["total"], 4)
        self.assertEqual(details["sample"], "第 1 页 / 共 4 页")
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        self.assertLess(out.stat().st_size, 1_500_000)
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.page_count, 4)
            for index in range(4):
                page = doc[index]
                expected = f"第 {index + 1} 页 / 共 4 页"
                text = page.get_text()
                self.assertIn(expected, text)
                self.assertIn(f"Page {index + 1} body text with secret-token-{index + 1}", text)
                hits = [row for row in page_lines(page) if expected in row["text"]]
                self.assertTrue(hits, f"page {index + 1} stamp must be extractable text")
                rect = hits[0]["rect"]
                self.assertGreater(rect.y0, page.rect.height * 0.85)
                self.assertLess(rect.y1, page.rect.height)
                self.assertAlmostEqual((rect.x0 + rect.x1) / 2, page.rect.width / 2, delta=6.0)
            self.assertEqual(len(doc[0].get_links()), 1)
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
        finally:
            doc.close()

    def test_page_numbers_skip_start_header(self) -> None:
        out = self.out("pn-header.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "page-numbers", str(self.a), "-o", str(out), "--pattern", "Page {page} of {pages}",
            "--position", "header-center", "--skip", "1", "--start", "1", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        details = payload["details"]
        self.assertEqual(details["numbered_pages"], [2, 3, 4])
        self.assertEqual(details["total"], 3)
        self.assertEqual(details["sample"], "Page 1 of 3")
        self.assertEqual(details["skip"], [1])
        doc = fitz.open(str(out))
        try:
            self.assertNotIn("Page 1 of", doc[0].get_text())
            for index, expected in ((1, "Page 1 of 3"), (2, "Page 2 of 3"), (3, "Page 3 of 3")):
                page = doc[index]
                self.assertIn(expected, page.get_text())
                hits = [row for row in page_lines(page) if expected in row["text"]]
                self.assertTrue(hits)
                self.assertLess(hits[0]["rect"].y1, 80.0)
        finally:
            doc.close()

        # --start controls both the first number and the reported total
        out2 = self.out("pn-start5.pdf")
        code, payload, _, _ = self.run_tool(
            "page-numbers", str(self.a), "-o", str(out2), "--pattern", "{page}/{pages}", "--skip", "1",
            "--start", "5", "--position", "footer-right", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["numbered_pages"], [2, 3, 4])
        self.assertEqual(payload["details"]["total"], 7)
        self.assertEqual(payload["details"]["sample"], "5/7")
        doc = fitz.open(str(out2))
        try:
            self.assertIn("5/7", doc[1].get_text())
            self.assertIn("7/7", doc[3].get_text())
            hits = [row for row in page_lines(doc[1]) if "5/7" in row["text"]]
            self.assertTrue(hits)
            self.assertGreater(hits[0]["rect"].x1, 595 - 60)
            self.assertGreater(hits[0]["rect"].y0, 842 * 0.85)
        finally:
            doc.close()

    def test_page_numbers_font_fallback_and_failures(self) -> None:
        # ASCII text with an unknown family falls back to the built-in Helvetica
        out = self.out("pn-fallback.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "page-numbers", str(self.a), "-o", str(out), "--pattern", "Page {page}",
            "--font", "Definitely No Such Font 404", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["details"]["font"], "helv")
        self.assertIs(payload["details"]["font_fallback"], True)
        self.assertIsNone(payload["details"]["font_file"])
        doc = fitz.open(str(out))
        try:
            self.assertIn("Page 4", doc[3].get_text())
        finally:
            doc.close()

        # CJK text without any static font available must fail with font_not_found
        bad_out = self.out("pn-fontfail.pdf")
        code, payload, _, _ = self.run_tool(
            "page-numbers", str(self.a), "-o", str(bad_out), "--font", "Definitely No Such Font 404", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "font_not_found")
        self.assertFalse(bad_out.exists())

        cases = [
            (("--skip", "9"), "invalid_page_range"),
            (("--pattern", "Page {nope}"), "invalid_pattern"),
            (("--pattern", "Page {page"), "invalid_pattern"),
            (("--start", "-1"), "invalid_argument"),
            (("--size", "0"), "invalid_argument"),
        ]
        for index, (extra, expected) in enumerate(cases):
            out_i = self.out(f"pn-bad-{index}.pdf")
            code, payload, _, _ = self.run_tool("page-numbers", str(self.a), "-o", str(out_i), *extra, "--json")
            self.assertEqual(code, 2, extra)
            self.assertEqual(payload["error"]["code"], expected, extra)
            self.assertFalse(out_i.exists())
        code, payload, _, _ = self.run_tool("page-numbers", str(self.a), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_output")

    @unittest.skipUnless(DENG is not None, "DengXian static font is not installed")
    def test_page_numbers_font_file(self) -> None:
        out = self.out("pn-fontfile.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "page-numbers", str(self.a), "-o", str(out), "--font-file", str(DENG),
            "--pattern", "第 {page} 页", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["details"]["font_file"], posix(DENG))
        self.assertTrue(payload["details"]["fonts_subset"])
        doc = fitz.open(str(out))
        try:
            self.assertIn("第 4 页", doc[3].get_text())
            self.assertIn("第 1 页", doc[0].get_text())
        finally:
            doc.close()
        code, payload, _, _ = self.run_tool(
            "page-numbers", str(self.a), "-o", str(self.out("pn-both-fonts.pdf")),
            "--font", "DengXian", "--font-file", str(DENG), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "conflicting_options")
        code, payload, _, _ = self.run_tool(
            "page-numbers", str(self.a), "-o", str(self.out("pn-nofontfile.pdf")),
            "--font-file", str(self.tmp / "missing.ttf"), "--json")
        self.assertEqual(payload["error"]["code"], "font_not_found")

    # -- watermark -------------------------------------------------------

    def test_watermark(self) -> None:
        out = self.out("wm.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "watermark", str(self.a), "-o", str(out), "--text", "机密 CONFIDENTIAL",
            "--size", "48", "--opacity", "0.2", "--angle", "30", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "watermark", self.a, out)
        details = payload["details"]
        self.assertEqual(details["stamped_pages"], 4)
        self.assertTrue(details["fonts_subset"])
        self.assertEqual(details["size"], 48.0)
        self.assertEqual(details["opacity"], 0.2)
        self.assertEqual(details["angle"], 30.0)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        self.assertLess(out.stat().st_size, 1_500_000)
        doc = fitz.open(str(out))
        try:
            for page in doc:
                self.assertIn("CONFIDENTIAL", page.get_text())
            self.assertIn("secret-token-1", doc[0].get_text())
            self.assertEqual(len(doc[0].get_links()), 1)
            marked = [row for row in page_lines(doc[0]) if "CONFIDENTIAL" in row["text"]]
            self.assertTrue(marked)
            self.assertAlmostEqual(marked[0]["dir"][0], 0.866, delta=0.01)
            self.assertAlmostEqual(marked[0]["dir"][1], -0.5, delta=0.01)
        finally:
            doc.close()

        bad = self.out("wm-bad-opacity.pdf")
        code, payload, _, _ = self.run_tool("watermark", str(self.a), "-o", str(bad), "--text", "X",
                                            "--opacity", "0", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_argument")
        self.assertFalse(bad.exists())
        code, payload, _, _ = self.run_tool("watermark", str(self.a), "-o", str(self.out("wm-notext.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "invalid_text")
        code, payload, _, _ = self.run_tool("watermark", str(self.a), "-o", str(self.out("wm-badcolor.pdf")),
                                            "--text", "X", "--color", "red", "--json")
        self.assertEqual(payload["error"]["code"], "invalid_argument")

    # -- merge -----------------------------------------------------------

    def test_merge(self) -> None:
        out = self.out("merged.pdf")
        code, payload, stdout, stderr = self.run_tool("merge", str(self.a), str(self.b), "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "merge", self.a, out)
        self.assertEqual(payload["pages"], 6)
        self.assertEqual(payload["preserved"], {
            "tagged": False, "links_before": 1, "links_after": 1, "outline_before": 3, "outline_after": 3,
        })
        details = payload["details"]
        self.assertEqual(details["inputs"], [posix(self.a), posix(self.b)])
        self.assertEqual(details["page_map"], [
            {"input": posix(self.a), "pages": 4, "start": 1, "end": 4},
            {"input": posix(self.b), "pages": 2, "start": 5, "end": 6},
        ])
        self.assertEqual(details["page_labels"], "merged")
        self.assertEqual(details["metadata_source"], posix(self.a))
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.page_count, 6)
            self.assertEqual(doc.get_toc(), [
                [1, "Alpha Chapter", 1], [2, "Alpha Section", 2], [1, "Beta Chapter", 5],
            ])
            self.assertIn("Page 1 body text", doc[0].get_text())
            self.assertIn("Page 4 body text", doc[3].get_text())
            self.assertIn("Second doc page 1 text", doc[4].get_text())
            self.assertIn("Second doc page 2 text", doc[5].get_text())
            self.assertEqual([page.get_label() for page in doc], ["1", "2", "3", "4", "B-1", "B-2"])
            self.assertEqual(len(doc[0].get_links()), 1)
            self.assertEqual(doc.metadata["title"], "Source Title")
        finally:
            doc.close()

        # the output may never be one of the inputs
        before_b = sha256_file(self.b)
        code, payload, _, _ = self.run_tool("merge", str(self.a), str(self.b), "-o", str(self.b), "--force", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "output_is_input")
        self.assertEqual(sha256_file(self.b), before_b)
        code, payload, _, _ = self.run_tool("merge", str(self.a), "-o", str(self.out("merged-single.pdf")), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_option")

    # -- split -----------------------------------------------------------

    def test_split_every(self) -> None:
        outdir = self.out("split-every")
        code, payload, stdout, stderr = self.run_tool(
            "split", str(self.a), "-o", str(outdir), "--every", "2", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "split", self.a, outdir)
        self.assertEqual(payload["pages"], 4)
        details = payload["details"]
        self.assertEqual(details["mode"], "every")
        self.assertEqual(details["part_count"], 2)
        self.assertEqual(sorted(p.name for p in outdir.iterdir()), ["part-001.pdf", "part-002.pdf"])
        parts = details["parts"]
        self.assertEqual([part["path"] for part in parts],
                         [posix(outdir / "part-001.pdf"), posix(outdir / "part-002.pdf")])
        self.assertEqual([part["pages"] for part in parts], [2, 2])
        self.assertEqual(payload["sha256"], hashlib.sha256(Path(parts[0]["path"]).read_bytes()
                                                        + Path(parts[1]["path"]).read_bytes()).hexdigest())
        self.assertEqual(payload["preserved"]["links_before"], 1)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_before"], 2)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        doc = fitz.open(str(outdir / "part-001.pdf"))
        try:
            self.assertEqual(doc.page_count, 2)
            self.assertIn("Page 1 body text", doc[0].get_text())
            self.assertIn("Page 2 body text", doc[1].get_text())
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
            self.assertEqual(len(doc[0].get_links()), 1)
            self.assertEqual(doc.metadata["title"], "Source Title")
        finally:
            doc.close()
        doc = fitz.open(str(outdir / "part-002.pdf"))
        try:
            self.assertEqual(doc.page_count, 2)
            self.assertIn("Page 3 body text", doc[0].get_text())
            self.assertIn("Page 4 body text", doc[1].get_text())
            self.assertEqual(doc.get_toc(), [])
            self.assertEqual(len(doc[0].get_links()), 0)
        finally:
            doc.close()

        # existing part files need --force
        before = sha256_file(outdir / "part-001.pdf")
        code, payload, _, _ = self.run_tool("split", str(self.a), "-o", str(outdir), "--every", "2", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "output_exists")
        self.assertEqual(sha256_file(outdir / "part-001.pdf"), before)
        code, payload, _, _ = self.run_tool("split", str(self.a), "-o", str(outdir), "--every", "2", "--force", "--json")
        self.assertEqual(code, 0)

    def test_split_ranges_and_guards(self) -> None:
        outdir = self.out("split-ranges")
        code, payload, stdout, stderr = self.run_tool(
            "split", str(self.a), "-o", str(outdir), "--ranges", "1-1,2-4", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        details = payload["details"]
        self.assertEqual(details["mode"], "ranges")
        self.assertEqual([part["pages"] for part in details["parts"]], [1, 3])
        self.assertEqual(payload["pages"], 4)
        doc = fitz.open(str(outdir / "part-001.pdf"))
        try:
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1]])
            self.assertIn("Page 1 body text", doc[0].get_text())
        finally:
            doc.close()
        doc = fitz.open(str(outdir / "part-002.pdf"))
        try:
            self.assertEqual(doc.page_count, 3)
            self.assertEqual(doc.get_toc(), [[1, "Alpha Section", 1]])
            self.assertIn("Page 2 body text", doc[0].get_text())
            self.assertIn("Page 4 body text", doc[2].get_text())
        finally:
            doc.close()

        code, payload, _, _ = self.run_tool("split", str(self.a), "-o", str(self.out("split-both")),
                                            "--ranges", "1-2", "--every", "2", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "conflicting_options")

        as_file = self.out("split-as-file")
        as_file.write_bytes(b"plain file")
        code, payload, _, _ = self.run_tool("split", str(self.a), "-o", str(as_file), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_output")

        code, payload, _, _ = self.run_tool("split", str(self.a), "-o", str(self.out("split-bad-range")),
                                            "--ranges", "2-9", "--json")
        self.assertEqual(payload["error"]["code"], "invalid_page_range")

        # a part file that would overwrite the input is refused
        collide = self.out("split-collide")
        collide.mkdir()
        shutil.copyfile(self.a, collide / "part-001.pdf")
        code, payload, _, _ = self.run_tool(
            "split", str(collide / "part-001.pdf"), "-o", str(collide), "--every", "2", "--force", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "output_is_input")
        self.assertEqual(sha256_file(collide / "part-001.pdf"), sha256_file(self.a))

        code, payload, _, _ = self.run_tool("split", str(self.a), "--json")
        self.assertEqual(payload["error"]["code"], "missing_output")

    # -- extract / delete / reorder / rotate ------------------------------

    def test_extract(self) -> None:
        out = self.out("extract-2-3.pdf")
        code, payload, stdout, stderr = self.run_tool("extract", str(self.a), "--pages", "2-3", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "extract", self.a, out)
        self.assertEqual(payload["pages"], 2)
        self.assertEqual(payload["preserved"], {
            "tagged": False, "links_before": 1, "links_after": 0, "outline_before": 2, "outline_after": 1,
        })
        self.assertEqual(payload["details"]["selected_pages"], [2, 3])
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.page_count, 2)
            self.assertIn("Page 2 body text", doc[0].get_text())
            self.assertIn("Page 3 body text", doc[1].get_text())
            self.assertEqual(doc.get_toc(), [[1, "Alpha Section", 1]])
            self.assertEqual(doc.metadata["title"], "Source Title")
        finally:
            doc.close()

        out2 = self.out("extract-1-3.pdf")
        code, payload, _, _ = self.run_tool("extract", str(self.a), "--pages", "1,3", "-o", str(out2), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["selected_pages"], [1, 3])
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 1)
        doc = fitz.open(str(out2))
        try:
            self.assertIn("Page 1 body text", doc[0].get_text())
            self.assertIn("Page 3 body text", doc[1].get_text())
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1]])
            self.assertEqual(len(doc[0].get_links()), 1)
        finally:
            doc.close()

        code, payload, _, _ = self.run_tool("extract", str(self.a), "--pages", "5", "-o", str(self.out("extract-bad.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "invalid_page_range")
        self.assertFalse(self.out("extract-bad.pdf").exists())
        code, payload, _, _ = self.run_tool("extract", str(self.a), "-o", str(self.out("extract-nopages.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "missing_option")

    def test_delete(self) -> None:
        out = self.out("delete-2-3.pdf")
        code, payload, stdout, stderr = self.run_tool("delete", str(self.a), "--pages", "2-3", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "delete", self.a, out)
        self.assertEqual(payload["pages"], 2)
        self.assertEqual(payload["details"]["deleted_pages"], [2, 3])
        self.assertEqual(payload["details"]["remaining_pages"], [1, 4])
        self.assertEqual(payload["preserved"], {
            "tagged": False, "links_before": 1, "links_after": 1, "outline_before": 2, "outline_after": 1,
        })
        doc = fitz.open(str(out))
        try:
            self.assertEqual(doc.page_count, 2)
            self.assertIn("Page 1 body text", doc[0].get_text())
            self.assertIn("Page 4 body text", doc[1].get_text())
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1]])
            self.assertEqual(len(doc[0].get_links()), 1)
        finally:
            doc.close()

        all_out = self.out("delete-all.pdf")
        code, payload, _, _ = self.run_tool("delete", str(self.a), "--pages", "1-4", "-o", str(all_out), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "cannot_delete_all_pages")
        self.assertFalse(all_out.exists())
        code, payload, _, _ = self.run_tool("delete", str(self.a), "--pages", "9", "-o", str(self.out("delete-9.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "invalid_page_range")

    def test_reorder(self) -> None:
        out = self.out("reorder-3124.pdf")
        code, payload, stdout, stderr = self.run_tool("reorder", str(self.a), "--order", "3,1,2,4", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "reorder", self.a, out)
        self.assertEqual(payload["pages"], 4)
        self.assertEqual(payload["details"]["order"], [3, 1, 2, 4])
        self.assertEqual(payload["preserved"]["outline_before"], 2)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        doc = fitz.open(str(out))
        try:
            for index, source_page in enumerate([3, 1, 2, 4]):
                self.assertIn(f"Page {source_page} body text", doc[index].get_text())
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 2], [2, "Alpha Section", 3]])
            self.assertEqual(len(doc[1].get_links()), 1)
        finally:
            doc.close()

        for index, bad_order in enumerate(["3,1,2", "1,1,2,4", "a,b,c,d", "1,2,3,5"]):
            bad_out = self.out(f"reorder-bad-{index}.pdf")
            code, payload, _, _ = self.run_tool("reorder", str(self.a), "--order", bad_order, "-o", str(bad_out), "--json")
            self.assertEqual(code, 2, bad_order)
            self.assertEqual(payload["error"]["code"], "invalid_order", bad_order)
            self.assertFalse(bad_out.exists(), bad_order)
        code, payload, _, _ = self.run_tool("reorder", str(self.a), "-o", str(self.out("reorder-noorder.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "missing_option")

    def test_rotate(self) -> None:
        out = self.out("rotate-90.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "rotate", str(self.a), "--pages", "1-2", "--angle", "90", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "rotate", self.a, out)
        self.assertEqual(payload["details"]["angle"], 90)
        self.assertEqual(payload["details"]["pages"], [{"page": 1, "rotation": 90}, {"page": 2, "rotation": 90}])
        self.assertEqual(payload["preserved"], {
            "tagged": False, "links_before": 1, "links_after": 1, "outline_before": 2, "outline_after": 2,
        })
        doc = fitz.open(str(out))
        try:
            self.assertEqual([page.rotation for page in doc], [90, 90, 0, 0])
            self.assertEqual(tuple(doc[0].mediabox), (0.0, 0.0, 595.0, 842.0))  # content untouched, only /Rotate changed
            self.assertEqual((round(doc[0].rect.width), round(doc[0].rect.height)), (842, 595))
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
            self.assertEqual(len(doc[0].get_links()), 1)
            self.assertIn("Page 1 body text", doc[0].get_text())
        finally:
            doc.close()

        out2 = self.out("rotate-neg.pdf")
        code, payload, _, _ = self.run_tool("rotate", str(self.a), "--pages", "1", "--angle", "-90", "-o", str(out2), "--json")
        self.assertEqual(code, 0)
        doc = fitz.open(str(out2))
        try:
            self.assertEqual([page.rotation for page in doc], [270, 0, 0, 0])
        finally:
            doc.close()

        code, payload, _, _ = self.run_tool("rotate", str(self.a), "--pages", "1", "--angle", "45",
                                            "-o", str(self.out("rotate-45.pdf")), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_angle")
        self.assertFalse(self.out("rotate-45.pdf").exists())
        code, payload, _, _ = self.run_tool("rotate", str(self.a), "--pages", "1", "-o", str(self.out("rotate-noangle.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "missing_option")

    # -- redact ----------------------------------------------------------

    def test_redact_dry_run_and_apply(self) -> None:
        code, payload, stdout, stderr = self.run_tool(
            "redact", str(self.a), "--search", "secret-token-2", "--dry-run", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "redact", self.a, None)
        self.assertEqual(payload["sha256"], sha256_file(self.a))
        self.assertTrue(payload["details"]["dry_run"])
        self.assertEqual(payload["details"]["count"], 1)
        match = payload["details"]["matches"][0]
        self.assertEqual(match["page"], 2)
        self.assertEqual(match["match"], "secret-token-2")
        self.assertIn("secret-token-2", match["snippet"])
        self.assertEqual(len(match["rect"]), 4)
        self.assertLess(match["rect"][0], match["rect"][2])
        self.assertLess(match["rect"][1], match["rect"][3])

        out = self.out("redact-page2.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "redact", str(self.a), "--search", "secret-token-2", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "redact", self.a, out)
        self.assertEqual(payload["details"]["count"], 1)
        self.assertEqual(payload["details"]["remaining_matches"], 0)
        self.assertEqual(payload["preserved"]["links_before"], 1)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        doc = fitz.open(str(out))
        try:
            page2 = doc[1].get_text()
            self.assertNotIn("secret-token", page2)
            self.assertIn("Page 2 body text with", page2)
            self.assertIn("and keep-me words", page2)
            self.assertIn("secret-token-1", doc[0].get_text())
            self.assertIn("secret-token-3", doc[2].get_text())
            self.assertEqual(len(list(doc[1].annots() or [])), 0)  # redaction marks were applied, not left behind
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
        finally:
            doc.close()

    def test_redact_regex_pages_and_links(self) -> None:
        out = self.out("redact-regex.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "redact", str(self.a), "--search", r"secret-token-[34]", "--regex", "--pages", "3-4",
            "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "redact", self.a, out)
        self.assertEqual(payload["details"]["count"], 2)
        self.assertEqual(payload["details"]["pages"], [3, 4])
        self.assertEqual([item["page"] for item in payload["details"]["matches"]], [3, 4])
        self.assertEqual(payload["details"]["remaining_matches"], 0)
        doc = fitz.open(str(out))
        try:
            self.assertNotIn("secret-token-3", doc[2].get_text())
            self.assertNotIn("secret-token-4", doc[3].get_text())
            self.assertIn("secret-token-1", doc[0].get_text())
            self.assertIn("secret-token-2", doc[1].get_text())
            self.assertIn("Additional filler line for page three", doc[2].get_text())
        finally:
            doc.close()

        # redacting page-1 body text leaves the page-1 link and the outline in place
        out2 = self.out("redact-page1.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "redact", str(self.a), "--search", "Page 1 body", "-o", str(out2), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["details"]["count"], 1)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        doc = fitz.open(str(out2))
        try:
            self.assertNotIn("Page 1 body", doc[0].get_text())
            self.assertIn("secret-token-1", doc[0].get_text())
            self.assertEqual(len(doc[0].get_links()), 1)
        finally:
            doc.close()

    def test_redact_failures(self) -> None:
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--search", "zzz-not-present", "--dry-run", "--json")
        self.assertEqual(code, 1)
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error"]["code"], "no_matches")
        missing = self.out("redact-none.pdf")
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--search", "zzz-not-present", "-o", str(missing), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "no_matches")
        self.assertFalse(missing.exists())
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--search", "secret-token-1", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "missing_output")
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--search", "(", "--regex", "--dry-run", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_regex")
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--dry-run", "--json")
        self.assertEqual(payload["error"]["code"], "missing_option")
        code, payload, _, _ = self.run_tool("redact", str(self.a), "--search", "secret-token-1", "--pages", "9",
                                            "--dry-run", "--json")
        self.assertEqual(payload["error"]["code"], "invalid_page_range")

    # -- labels ----------------------------------------------------------

    def test_labels(self) -> None:
        out = self.out("labels-roman.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "labels", str(self.a), "--ranges", "1-2:r,3-:D", "-o", str(out), "--json")
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "labels", self.a, out)
        self.assertEqual(payload["details"]["labels"], ["i", "ii", "1", "2"])
        self.assertEqual(payload["details"]["ranges"], [
            {"start": 1, "end": 2, "prefix": "", "style": "r"},
            {"start": 3, "end": 4, "prefix": "", "style": "D"},
        ])
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        doc = fitz.open(str(out))
        try:
            self.assertEqual([page.get_label() for page in doc], ["i", "ii", "1", "2"])
            stored = doc.get_page_labels()
            self.assertEqual([item["startpage"] for item in stored], [0, 2])
            self.assertEqual([item["style"] for item in stored], ["r", "D"])
        finally:
            doc.close()

        out2 = self.out("labels-prefix.pdf")
        code, payload, _, _ = self.run_tool("labels", str(self.a), "--ranges", "1-:Cover-:R", "-o", str(out2), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["labels"], ["Cover-I", "Cover-II", "Cover-III", "Cover-IV"])

        out3 = self.out("labels-letters.pdf")
        code, payload, _, _ = self.run_tool("labels", str(self.a), "--ranges", "1-2:A,3-:a", "-o", str(out3), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(payload["details"]["labels"], ["A", "B", "a", "b"])
        code, info_payload, _, _ = self.run_tool("info", str(out3), "--json")
        self.assertEqual(info_payload["details"]["labels"], ["A", "B", "a", "b"])

    def test_labels_validation(self) -> None:
        cases = [
            ("1-2:第:D", "non_ascii_prefix"),
            ("1-2:r,4-:D", "invalid_ranges"),
            ("1-2:r", "invalid_ranges"),
            ("1-9:D", "invalid_ranges"),
            ("1-:q", "invalid_style"),
            ("1-2", "invalid_ranges"),
            ("", "missing_option"),
        ]
        for index, (spec, expected) in enumerate(cases):
            out = self.out(f"labels-bad-{index}.pdf")
            code, payload, _, _ = self.run_tool("labels", str(self.a), "--ranges", spec, "-o", str(out), "--json")
            self.assertEqual(code, 2, spec)
            self.assertEqual(payload["error"]["code"], expected, spec)
            self.assertFalse(out.exists(), spec)
        code, payload, _, _ = self.run_tool("labels", str(self.a), "-o", str(self.out("labels-nospec.pdf")), "--json")
        self.assertEqual(payload["error"]["code"], "missing_option")

    # -- encrypt / decrypt -------------------------------------------------

    def test_encrypt_and_decrypt(self) -> None:
        out = self.out("enc-both.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "encrypt", str(self.a), "-o", str(out), "--permissions", "print,copy", "--json",
            env={"PDF_MASTER_OWNER_PASSWORD": OWNER, "PDF_MASTER_USER_PASSWORD": USER})
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "encrypt", self.a, out)
        details = payload["details"]
        self.assertEqual(details["encryption"], "AES-256")
        self.assertEqual(details["permissions"], ["print", "copy"])
        self.assertEqual(details["permission_flags"], int(fitz.PDF_PERM_PRINT | fitz.PDF_PERM_COPY))
        self.assertIs(details["owner_password_set"], True)
        self.assertIs(details["user_password_set"], True)
        self.assertIs(details["verified_encrypted"], True)
        self.assertIs(details["needs_user_password"], True)
        self.assertIs(details["owner_password_verified"], True)
        self.assertEqual(payload["preserved"]["links_after"], 1)
        self.assertEqual(payload["preserved"]["outline_after"], 2)
        for secret in (OWNER, USER):
            self.assertNotIn(secret, stdout)
            self.assertNotIn(secret, stderr)
            self.assertNotIn(secret, json.dumps(payload, ensure_ascii=False))
        doc = fitz.open(str(out))
        try:
            self.assertTrue(doc.is_encrypted)
            self.assertTrue(doc.needs_pass)
            self.assertGreater(doc.authenticate(USER), 0)
            self.assertEqual(doc.page_count, 4)
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
            self.assertEqual(len(doc[0].get_links()), 1)
            self.assertIn("secret-token-1", doc[0].get_text())
        finally:
            doc.close()

        # decrypt with the owner password
        dec = self.out("dec-owner.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "decrypt", str(out), "-o", str(dec), "--json", env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 0, stderr + stdout)
        self.assert_receipt(payload, "decrypt", out, dec)
        self.assertEqual(payload["details"]["authenticated_as"], "owner")
        self.assertIs(payload["details"]["encrypted_before"], True)
        self.assertIs(payload["details"]["encrypted_after"], False)
        for secret in (OWNER, USER):
            self.assertNotIn(secret, stdout)
            self.assertNotIn(secret, json.dumps(payload, ensure_ascii=False))
        doc = fitz.open(str(dec))
        try:
            self.assertFalse(doc.is_encrypted)
            self.assertEqual(doc.xref_get_key(-1, "Encrypt")[0], "null")
            self.assertEqual(doc.page_count, 4)
            self.assertEqual(doc.get_toc(), [[1, "Alpha Chapter", 1], [2, "Alpha Section", 2]])
            self.assertIn("secret-token-1", doc[0].get_text())
        finally:
            doc.close()

        # decrypt with the user password
        dec2 = self.out("dec-user.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "decrypt", str(out), "-o", str(dec2), "--json", env={"PDF_MASTER_USER_PASSWORD": USER})
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["details"]["authenticated_as"], "user")
        self.assertIs(payload["details"]["encrypted_after"], False)
        self.assertNotIn(USER, stdout + json.dumps(payload, ensure_ascii=False))
        doc = fitz.open(str(dec2))
        try:
            self.assertFalse(doc.is_encrypted)
            self.assertEqual(doc.page_count, 4)
        finally:
            doc.close()

    def test_encrypt_owner_only_and_encrypted_input_guard(self) -> None:
        out = self.out("enc-owner-only.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "encrypt", str(self.a), "-o", str(out), "--json", env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 0, stderr + stdout)
        self.assertIs(payload["details"]["verified_encrypted"], True)
        self.assertIs(payload["details"]["needs_user_password"], False)
        self.assertIs(payload["details"]["user_password_set"], False)
        self.assertEqual(payload["details"]["permissions"], ["print", "accessibility"])
        self.assertNotIn(OWNER, stdout + stderr)

        # empty user password: opens without a password, but the file is still encrypted
        doc = fitz.open(str(out))
        try:
            self.assertTrue(doc.needs_pass == 0)
            self.assertNotEqual(doc.xref_get_key(-1, "Encrypt")[0], "null")
            self.assertEqual(doc.page_count, 4)
            self.assertEqual(len(doc.get_toc()), 2)
        finally:
            doc.close()
        code, info_payload, _, _ = self.run_tool("info", str(out), "--json")
        self.assertEqual(code, 0)
        self.assertIs(info_payload["details"]["encrypted"], True)
        self.assertIs(info_payload["details"]["needs_password"], False)
        self.assertIn("AES", str(info_payload["details"]["encryption_info"]))

        # editing commands refuse encrypted inputs
        blocked = self.out("enc-blocked.pdf")
        code, payload, _, _ = self.run_tool("metadata", str(out), "-o", str(blocked), "--title", "T", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "pdf_encrypted")
        self.assertFalse(blocked.exists())
        code, payload, _, _ = self.run_tool("extract", str(out), "--pages", "1", "-o", str(blocked), "--json")
        self.assertEqual(payload["error"]["code"], "pdf_encrypted")

        # owner password authenticates and removes encryption
        dec = self.out("dec-owner-only.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "decrypt", str(out), "-o", str(dec), "--json", env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 0, stderr + stdout)
        self.assertEqual(payload["details"]["authenticated_as"], "owner")
        self.assertIs(payload["details"]["encrypted_after"], False)
        doc = fitz.open(str(dec))
        try:
            self.assertEqual(doc.xref_get_key(-1, "Encrypt")[0], "null")
            self.assertEqual(doc.page_count, 4)
            self.assertIn("secret-token-1", doc[0].get_text())
        finally:
            doc.close()

        # a non-matching password is rejected for an already-openable encrypted file
        code, payload, _, _ = self.run_tool(
            "decrypt", str(out), "-o", str(self.out("dec-wrong-owneronly.pdf")), "--json",
            env={"PDF_MASTER_OWNER_PASSWORD": "Wrong-Password-123"})
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_password")

    def test_encrypt_failures(self) -> None:
        out = self.out("enc-nopw.pdf")
        code, payload, stdout, stderr = self.run_tool("encrypt", str(self.a), "-o", str(out), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "encryption_password_missing")
        self.assertFalse(out.exists())

        code, payload, _, _ = self.run_tool(
            "encrypt", str(self.a), "-o", str(out), "--permissions", "print,teleport", "--json",
            env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "unknown_permission")
        self.assertFalse(out.exists())

        # encrypting an already encrypted input is refused
        encrypted = self.out("enc-for-reencrypt.pdf")
        code, payload, _, _ = self.run_tool(
            "encrypt", str(self.a), "-o", str(encrypted), "--json", env={"PDF_MASTER_OWNER_PASSWORD": OWNER, "PDF_MASTER_USER_PASSWORD": USER})
        self.assertEqual(code, 0)
        code, payload, _, _ = self.run_tool(
            "encrypt", str(encrypted), "-o", str(self.out("enc-twice.pdf")), "--json",
            env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "pdf_encrypted")
        self.assertFalse(self.out("enc-twice.pdf").exists())

    def test_encrypt_rejects_password_on_cli(self) -> None:
        out = self.out("enc-cli-pw.pdf")
        code, payload, stdout, stderr = self.run_tool(
            "encrypt", str(self.a), "-o", str(out), "--owner-password", "CliSecret123", "--json")
        self.assertNotEqual(code, 0)
        self.assertIsNone(payload)
        self.assertFalse(out.exists())
        self.assertNotIn("CliSecret123", stdout)

    def test_decrypt_failures(self) -> None:
        # not encrypted
        out = self.out("dec-plain.pdf")
        code, payload, _, _ = self.run_tool("decrypt", str(self.a), "-o", str(out), "--json",
                                            env={"PDF_MASTER_OWNER_PASSWORD": OWNER})
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "not_encrypted")
        self.assertFalse(out.exists())

        encrypted = self.out("enc-for-decrypt-fail.pdf")
        code, _, _, _ = self.run_tool(
            "encrypt", str(self.a), "-o", str(encrypted), "--json",
            env={"PDF_MASTER_OWNER_PASSWORD": OWNER, "PDF_MASTER_USER_PASSWORD": USER})
        self.assertEqual(code, 0)
        code, payload, _, _ = self.run_tool("decrypt", str(encrypted), "-o", str(out), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "password_missing")
        self.assertFalse(out.exists())
        wrong = "Totally-Wrong-Pw-987"
        code, payload, stdout, stderr = self.run_tool(
            "decrypt", str(encrypted), "-o", str(out), "--json", env={"PDF_MASTER_OWNER_PASSWORD": wrong})
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "invalid_password")
        self.assertNotIn(wrong, stdout + stderr + json.dumps(payload, ensure_ascii=False))
        self.assertFalse(out.exists())
        code, payload, _, _ = self.run_tool(
            "decrypt", str(self.a), "-o", str(out), "--password", "x", "--json")
        self.assertNotEqual(code, 0)
        self.assertFalse(out.exists())

    # -- audit log and bad inputs ------------------------------------------

    def test_project_audit_log(self) -> None:
        project = project_module.init("Audit", directory=self.tmp)
        pdf = project.build / "draft.pdf"
        shutil.copyfile(self.a, pdf)
        out = project.exports / "meta.pdf"
        code, payload, stdout, stderr = self.run_tool("metadata", str(pdf), "-o", str(out), "--title", "Audited", "--json")
        self.assertEqual(code, 0, stderr + stdout)
        log_path = project.validation / "workflow.log"
        self.assertTrue(log_path.is_file())
        entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[-1]["tool"], "pdf_edit.py")
        self.assertEqual(entries[-1]["status"], "ok")
        self.assertEqual(entries[-1]["argv"][0], "metadata")
        self.assertEqual(entries[-1]["outcome"]["command"], "metadata")
        self.assertEqual(entries[-1]["outcome"]["output"], posix(out))
        self.assertEqual(entries[-1]["outcome"]["pages"], 4)
        self.assertEqual(entries[-1]["outcome"]["sha256"], sha256_file(out))

        # a failing command is logged with status error
        code, payload, _, _ = self.run_tool("metadata", str(pdf), "-o", str(project.exports / "none.pdf"), "--json")
        self.assertEqual(code, 2)
        entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[-1]["status"], "error")
        self.assertEqual(entries[-1]["outcome"]["error"], "missing_option")

        # an input outside any project is not logged
        outside = self.out("audit-outside.pdf")
        code, payload, _, _ = self.run_tool("metadata", str(self.a), "-o", str(outside), "--title", "Outside", "--json")
        self.assertEqual(code, 0)
        self.assertFalse((self.tmp / "validation").exists())
        entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(entries), 2)

    def test_bad_inputs(self) -> None:
        code, payload, _, _ = self.run_tool("info", str(self.tmp / "nope.pdf"), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "input_not_found")
        broken = self.tmp / "broken.pdf"
        broken.write_bytes(b"this is not a pdf at all")
        code, payload, _, _ = self.run_tool("info", str(broken), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["error"]["code"], "pdf_invalid")
        code, payload, _, _ = self.run_tool("rotate", str(self.a), "--pages", "1", "--angle", "90",
                                            "-o", str(self.tmp / "missing" / "out.pdf"), "--json")
        self.assertEqual(code, 0)
        self.assertTrue((self.tmp / "missing" / "out.pdf").is_file())


if __name__ == "__main__":
    unittest.main()
