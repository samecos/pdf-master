# -*- coding: utf-8 -*-
"""Print regressions for paired technical covers and section-ending notes."""

from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

import fitz

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pairing_tool import apply, options  # noqa: E402
from pdfm import browser, builder, project  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

QUESTION = "金星的一天，比一年还长吗？"


class PairingTypographyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        try:
            chromium, _ = stack.enter_context(browser.open_browser())
        except PdfmError as exc:
            if exc.code not in {"browser_unavailable", "dependency_missing"}:
                raise
            raise unittest.SkipTest(exc.message) from exc
        cls.page = chromium.new_page()
        cls.page.emulate_media(media="print")

    def _cover(self, title: str, lang: str = "zh-CN", **changes: str) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            doc = project.init("Typography", directory=td, language=lang)
            apply.apply_choice(doc, {**options.bundle_choice("technical"), **changes})
            (doc.content / "00-cover.md").write_text(
                f'---\nrole: cover\ntitle: "{title}"\n---\n', encoding="utf-8",
            )
            builder.build(doc)
            self.page.goto(doc.document_html.as_uri())
            self.page.evaluate("() => document.fonts.ready")
            with fitz.open(stream=self.page.pdf(prefer_css_page_size=True), filetype="pdf") as pdf:
                self.assertEqual(len(pdf), 1)
                return [text.strip() for x0, _, x1, _, text, *_ in pdf[0].get_text("blocks")
                        if text.strip()][0].splitlines()

    def test_chinese_title_breaks_after_the_comma_at_each_size(self) -> None:
        for size in options.COVER_SIZE_OPTIONS:
            with self.subTest(size=size):
                self.assertEqual(self._cover(QUESTION, cover_size=size), ["金星的一天，", "比一年还长吗？"])

    def test_unpunctuated_title_still_wraps_without_a_single_character_tail(self) -> None:
        title = "企业智能文档生成与自动化排版系统建设评估白皮书"
        for size in ("preset", "large"):
            with self.subTest(size=size):
                lines = self._cover(title, cover_size=size)
                self.assertEqual("".join(lines), title)
                self.assertGreater(len(lines), 1)
                self.assertGreaterEqual(len(lines[-1]), 2)

    def test_english_and_explicit_wrap_controls(self) -> None:
        self._cover("Measuring a Day on Venus", lang="en-US")
        heading = self.page.locator(".cover-title")
        self.assertEqual(heading.evaluate("el => getComputedStyle(el).wordBreak"), "normal")
        self._cover(QUESTION, cover_wrap="balanced")
        self.assertEqual(heading.evaluate("el => getComputedStyle(el).textWrap"), "balance")
        self.assertEqual(self._cover(QUESTION, cover_wrap="wide"), [QUESTION])
        self.assertEqual(heading.evaluate("el => getComputedStyle(el).maxWidth"), "none")

    def test_only_closing_note_keeps_the_previous_paragraph(self) -> None:
        css = (SCRIPTS / "pdfm/css/components.css").read_text(encoding="utf-8")
        # Leave space for exactly one line on page one.
        html = (
            f'<!doctype html><style>{css}'
            '@page { size: 210pt 180pt; margin: 0; }'
            'body, p { margin: 0; } .section-body > p { font: 12pt/18pt Arial; }</style>'
            '<div class="section-body"><div style="height:159pt">Context</div><p>Prose</p>'
        )
        for tail, expected in (
            ('<p class="note">Note</p>', ["Context", "Prose Note"]),
            ('<p>More</p>', ["Context Prose", "More"]),
            ('<p class="note">Note</p><p>More</p>', ["Context Prose", "Note More"]),
        ):
            with self.subTest(tail=tail):
                self.page.set_content(html + tail + "</div>")
                with fitz.open(stream=self.page.pdf(prefer_css_page_size=True), filetype="pdf") as pdf:
                    self.assertEqual([" ".join(p.get_text().split()) for p in pdf], expected)


if __name__ == "__main__":
    unittest.main()
