# -*- coding: utf-8 -*-
"""Running chrome at forced page boundaries and on shared pages."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import fitz

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import pagemap, pipeline, project, theme, tokens  # noqa: E402


class ChromeOwnershipTests(unittest.TestCase):
    def test_positioned_numbers_after_chromeless_toc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = project.init("chrome", mode="quick", page_format="A4", directory=Path(tmp), language="zh-CN")
            theme.ensure(proj.theme)
            settings = tokens.load(proj.theme)
            settings["numbering"]["chapter"] = "decimal"
            settings["running"].update(header_left="", header_right="{section.title}")
            tokens.save(proj.theme, settings)
            (proj.content / "05-toc.md").write_text(
                "---\nrole: toc\ntitle: 目录\nchrome: none\n---\n", encoding="utf-8")
            titles = ["一天有两种量法", "追踪下一次正午", "换到水星，答案反过来"]
            for index, title in enumerate(titles, start=1):
                (proj.content / f"{index}0-chapter.md").write_text(
                    f"---\nrole: chapter\ntitle: {title}\nkicker: 行星观察\n---\n\n"
                    "用恒星和太阳两种参照物，比较行星的计时周期。\n", encoding="utf-8")
            # A positioned chapter number can be extracted after the kicker and title
            # in the same PDF text block, even though visually it precedes them.
            (proj.theme / "overrides.css").write_text("""
.section[data-role="chapter"] .section-header {
  position: relative;
  padding: var(--space-unit) 0 var(--space-block) calc(var(--space-section) * 2);
}
.section[data-role="chapter"] .section-number {
  position: absolute; left: 0; top: var(--space-unit);
  font: bold var(--fs-cover)/1 var(--font-heading);
}
.section[data-role="chapter"] .section-kicker { margin-bottom: calc(var(--space-unit) * .6); }
""", encoding="utf-8")
            render = pipeline.render_draft(proj)
            self.assertEqual(render["postprocess"]["chrome"]["page_numbers"], [2, 3, 4])
            with fitz.open(proj.draft_pdf) as doc:
                for page, title in zip(doc[1:], titles):
                    header = page.get_text(clip=fitz.Rect(0, 0, page.rect.width, 50))
                    self.assertEqual("".join(header.split()), title)

    def test_forced_and_shared_pages_without_pdf_text(self) -> None:
        sections = [
            {"id": "toc", "chrome": "none"},
            {"id": "a", "break": "odd", "chrome": "none"},
            {"id": "b", "break": "none", "chrome": "default"},
            {"id": "c", "break": "page", "chrome": "default"},
        ]
        page_map = {"toc": 1, "a": 3, "b": 3, "c": 5}
        ranges = pagemap.chrome_ranges(sections, page_map, 6, blank_pages=[2])
        self.assertEqual([(r["section"]["id"], r["start"], r["end"]) for r in ranges],
                         [("a", 3, 3), ("b", 4, 4), ("c", 5, 6)])
        self.assertEqual(ranges[0]["section"]["chrome"], "default")
        self.assertEqual(sections[1]["chrome"], "none")

    def test_unforced_section_can_follow_continuation_or_lead_page(self) -> None:
        sections = [
            {"id": "a", "title": "Alpha"},
            {"id": "b", "title": "Beta", "break": "none"},
            {"id": "c", "title": "Gamma", "break": "none"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((70, 80), "Alpha")
                page = doc.new_page()
                page.insert_text((70, 80), "End of Alpha")
                page.insert_text((70, 230), "Beta")
                doc.new_page().insert_text((70, 80), "Gamma")
                doc.save(path)
            ranges = pagemap.chrome_ranges(sections, {"a": 1, "b": 2, "c": 3}, 3, path)
            self.assertEqual([(r["section"]["id"], r["start"], r["end"]) for r in ranges],
                             [("a", 1, 2), ("c", 3, 3)])


if __name__ == "__main__":
    unittest.main()
