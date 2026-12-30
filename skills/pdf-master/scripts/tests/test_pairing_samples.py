# -*- coding: utf-8 -*-
"""Regression tests for isolated, topic-neutral style pairing samples."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pairing_tool import options, render  # noqa: E402
from pdfm import frontmatter, project  # noqa: E402


class PairingSampleTests(unittest.TestCase):
    def test_custom_title_has_no_invented_metadata_or_unrelated_sample_topic(self) -> None:
        for lang, title, label, excluded in (
            ("zh-CN", "金星的一天，比一年还长吗？", "排版样张", ("城市治理", "公共交通", "网络韧性")),
            ("en-US", "Venus: A Day and a Year", "Layout preview", ("Urban Governance", "Transit", "resilience")),
        ):
            with self.subTest(language=lang), tempfile.TemporaryDirectory() as td:
                ctx = render.context_from_project(None, language=lang, title=title)
                for field in ("subtitle", "author", "date", "version"):
                    self.assertEqual(ctx[field], "")
                root = Path(td)
                files = render.write_sample_content(root, options.DEFAULT_CHOICE, ctx)
                cover, body = frontmatter.parse((root / files["cover"]).read_text(encoding="utf-8"), files["cover"])
                self.assertEqual(cover["title"], title)
                self.assertEqual(cover["kicker"], label)
                self.assertFalse(cover.get("subtitle"))
                self.assertFalse(body.strip())
                self.assertEqual(len(files), 6)
                sample = "\n".join((root / name).read_text(encoding="utf-8") for name in files.values())
                for word in excluded:
                    self.assertNotIn(word, sample)
                for idx in range(1, 5):
                    text = (root / files[f"chapter{idx}"]).read_text(encoding="utf-8")
                    self.assertIn(label.lower(), text.lower())
                    self.assertEqual(text.count("\n## "), 2)
                    self.assertEqual(text.count("\n### "), 2)
                    self.assertIn("\n| ", text)
                    self.assertIn("\n> ", text)

    def test_project_metadata_survives_without_copying_authored_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            doc = project.init("Pairing", directory=td, language="en")
            fields = dict(title="Night sky", author="A. Reader", date="2026-03-02", version="2.0")
            doc.document.update(fields)
            (doc.content / "10-chapter.md").write_text("# Private chapter\n", encoding="utf-8")
            ctx = render.context_from_project(doc)
            self.assertEqual({k: ctx[k] for k in fields}, fields)
            self.assertFalse(ctx["subtitle"])
            doc.document["subtitle"] = "A field guide"
            ctx = render.context_from_project(doc, title="New title")
            root = Path(td) / "sample"
            files = render.write_sample_content(root, options.DEFAULT_CHOICE, ctx)
            cover, _ = frontmatter.parse((root / files["cover"]).read_text(encoding="utf-8"), files["cover"])
            self.assertEqual(cover["title"], "New title")
            self.assertEqual(cover["subtitle"], "A field guide")
            for name in files.values():
                self.assertNotIn("Private chapter", (root / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
