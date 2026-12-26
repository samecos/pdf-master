# -*- coding: utf-8 -*-
"""Core library tests: contracts, page mapping, builder and the publish gate.

No browser is required; rendering is covered by the end-to-end runs.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import builder, checks_static, frontmatter, markdown, pagemap, pipeline, vocabulary  # noqa: E402
from pdfm import project as project_module  # noqa: E402
from pdfm import tokens as tokens_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402


def _project(tmp: str, files: dict[str, str]) -> project_module.Project:
    project = project_module.init("t", directory=tmp)
    for name, text in files.items():
        (project.content / name).write_text(text, encoding="utf-8")
    return project


class FrontmatterTests(unittest.TestCase):
    def test_unknown_key_fails(self) -> None:
        with self.assertRaises(PdfmError) as ctx:
            frontmatter.parse("---\nsubtitel: x\n---\nbody")
        self.assertEqual(ctx.exception.code, "frontmatter_unknown_key")

    def test_defaults_by_role(self) -> None:
        self.assertEqual(frontmatter.defaults("cover")["chrome"], "none")
        self.assertFalse(frontmatter.defaults("cover")["toc"])
        self.assertTrue(frontmatter.defaults("chapter")["toc"])
        self.assertEqual(frontmatter.defaults("fullbleed")["chrome"], "none")

    def test_invalid_choice_fails(self) -> None:
        with self.assertRaises(PdfmError):
            frontmatter.parse("---\nrole: intro\n---\n")


class MarkdownTests(unittest.TestCase):
    def test_heading_ids_and_table_alignment(self) -> None:
        result = markdown.render("## 小节\n\n| a | b |\n|---|---:|\n| 1 | 2 |\n", "sec-10")
        self.assertEqual(result.headings[0]["id"], "sec-10-h2-1")
        self.assertIn('id="sec-10-h2-1"', result.html)
        self.assertIn('data-align="right"', result.html)
        self.assertNotIn("style=", result.html)
        self.assertIn('scope="col"', result.html)

    def test_standalone_image_becomes_figure(self) -> None:
        result = markdown.render('![说明](assets/x.png "图 1 标题")\n', "sec-10")
        self.assertIn("<figure", result.html)
        self.assertIn("<figcaption>图 1 标题</figcaption>", result.html)
        self.assertEqual(result.images, ["assets/x.png"])

    def test_level_one_heading_in_body_fails(self) -> None:
        with self.assertRaises(PdfmError) as ctx:
            markdown.render("# 标题\n\n正文", "sec-10")
        self.assertEqual(ctx.exception.code, "heading_level_invalid")

    def test_directives(self) -> None:
        result = markdown.render("<!-- pdfm:pagebreak -->\n", "sec-10")
        self.assertIn('class="page-break"', result.html)
        self.assertEqual(result.directives, ["pagebreak"])


class VocabularyTests(unittest.TestCase):
    def test_registered_component_passes(self) -> None:
        html = '<div class="callout" data-kind="key"><p class="callout-title">结论</p><p>正文</p></div>'
        self.assertEqual(vocabulary.validate_html(html), [])

    def test_inline_style_and_unknown_class_fail(self) -> None:
        codes = {i["code"] for i in vocabulary.validate_html('<div class="callout" style="color:red">x</div>')}
        self.assertIn("inline_style", codes)
        codes = {i["code"] for i in vocabulary.validate_html('<div class="fancy">x</div>')}
        self.assertIn("unknown_class", codes)

    def test_forbidden_element_and_bad_data_value(self) -> None:
        codes = {i["code"] for i in vocabulary.validate_html("<script>alert(1)</script>")}
        self.assertIn("forbidden_element", codes)
        codes = {i["code"] for i in vocabulary.validate_html('<div class="callout" data-kind="loud">x</div>')}
        self.assertIn("invalid_data_value", codes)

    def test_inline_svg_children_are_not_vocabulary_checked(self) -> None:
        html = ('<svg class="chart-svg" role="img" aria-label="图" viewBox="0 0 10 10">'
                '<rect x="0" y="0" width="5" height="5"></rect><text x="1" y="2">标签</text></svg>')
        self.assertEqual(vocabulary.validate_html(html), [])


class TokenTests(unittest.TestCase):
    def test_defaults_validate_and_project_to_css(self) -> None:
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        tokens_module.validate(tokens)
        css = tokens_module.css_variables(tokens)
        self.assertIn("--color-accent:", css)
        self.assertIn("--fs-body: 10.5pt", css)
        page = tokens_module.page_css(tokens)
        self.assertIn("@page { size: 210.0mm 297.0mm;", page)
        self.assertIn("@page cover { margin: 0; }", page)

    def test_invalid_colour_fails(self) -> None:
        tokens = tokens_module.default_tokens()
        tokens["color"]["accent"] = "blue"
        with self.assertRaises(PdfmError):
            tokens_module.validate(tokens)

    def test_contrast_ratio(self) -> None:
        self.assertEqual(tokens_module.contrast_ratio("#000000", "#ffffff"), 21.0)
        self.assertLess(tokens_module.contrast_ratio("#b7791f", "#f4f6f9"), 4.5)
        self.assertGreaterEqual(tokens_module.contrast_ratio("#8a5a00", "#f4f6f9"), 4.5)


class PageMapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tokens = tokens_module.with_derived(tokens_module.default_tokens())
        self.sections = [
            {"id": "sec-00", "role": "cover", "label": "inherit"},
            {"id": "sec-01", "role": "toc", "label": "inherit"},
            {"id": "sec-02", "role": "frontmatter", "label": "inherit"},
            {"id": "sec-10", "role": "chapter", "label": "inherit"},
            {"id": "sec-20", "role": "chapter", "label": "inherit"},
            {"id": "sec-90", "role": "appendix", "label": "inherit"},
        ]
        self.page_map = {"sec-00": 1, "sec-01": 2, "sec-02": 3, "sec-10": 4, "sec-20": 6, "sec-90": 8}

    def test_labels_continue_across_chapters(self) -> None:
        labels = pagemap.page_labels(self.sections, self.tokens, self.page_map, 9)
        self.assertEqual(labels, ["", "", "i", "1", "2", "3", "4", "5", "6"])

    def test_forced_label_starts_a_new_regime(self) -> None:
        sections = [dict(s) for s in self.sections]
        sections[4]["label"] = "roman"
        labels = pagemap.page_labels(sections, self.tokens, self.page_map, 9)
        self.assertEqual(labels[5], "i")
        self.assertEqual(labels[7], "iii")

    def test_section_pages_handles_two_sections_on_one_page(self) -> None:
        sections = self.sections + [{"id": "sec-99", "role": "colophon", "label": "inherit"}]
        page_map = dict(self.page_map, **{"sec-99": 8})
        ranges = pagemap.section_pages(sections, page_map, 9)
        self.assertEqual([(r["section"]["id"], r["start"], r["end"]) for r in ranges][-2:],
                         [("sec-90", 8, 7), ("sec-99", 8, 9)])

    def test_outline_entries_respect_depth_and_excluded_roles(self) -> None:
        headings = [
            {"id": "sec-00", "level": 1, "title": "封面", "role": "cover"},
            {"id": "sec-10", "level": 1, "title": "第一章", "role": "chapter"},
            {"id": "sec-10-h2-1", "level": 2, "title": "小节", "role": "chapter"},
            {"id": "sec-10-h4-1", "level": 4, "title": "细节", "role": "chapter"},
        ]
        rows = pagemap.outline_entries(headings, self.tokens, {"sec-00": 1, "sec-10": 2, "sec-10-h2-1": 2, "sec-10-h4-1": 3})
        self.assertEqual(rows, [[1, "第一章", 2], [2, "小节", 2]])

    def test_map_from_outline_rejects_mismatch(self) -> None:
        headings = [{"id": "a", "level": 1, "text": "A"}, {"id": "b", "level": 2, "text": "B"}]
        with self.assertRaises(PdfmError):
            pagemap.map_from_outline([[1, "A", 1]], headings)
        with self.assertRaises(PdfmError):
            pagemap.map_from_outline([[1, "A", 1], [3, "B", 2]], headings)
        self.assertEqual(pagemap.map_from_outline([[1, "A", 1], [2, "B", 3]], headings), {"a": 1, "b": 3})


class BuilderTests(unittest.TestCase):
    def test_ids_todo_markers_and_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {
                "00-cover.md": "---\nrole: cover\n---\n# 封面\n",
                "10-a.md": "# 第一章\n\n<!-- pdfm:todo 写正文 -->\n\n正文\n",
                "20-b.md": "---\nrole: appendix\n---\n# 附录\n\n## 小节\n",
            })
            manifest = builder.build(project, probe=True)
            self.assertEqual([s["id"] for s in manifest["sections"]], ["sec-00", "sec-10", "sec-20"])
            self.assertEqual(manifest["sections"][1]["number"], "第一章")
            self.assertEqual(manifest["sections"][2]["number"], "附录 A")
            codes = [i["code"] for i in manifest["content_issues"]]
            self.assertEqual(codes, ["todo_marker_left"])
            html = project.document_html.read_text(encoding="utf-8")
            self.assertIn('<h1 class="section-title cover-title" id="sec-00" data-pdfm-heading="1">', html)
            self.assertNotIn('<section class="pdfm-probe"', html)
            self.assertIn('<section class="pdfm-probe"', (project.build / "document.map.html").read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in manifest["headings"]],
                             ["sec-00", "sec-10", "sec-20", "sec-20-h2-1"])

    def test_asset_paths_are_rewritten_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure"><img src="assets/x.png" alt="图"></figure>\n',
            })
            builder.build(project)
            html = project.document_html.read_text(encoding="utf-8")
            self.assertIn('src="../assets/x.png"', html)
            self.assertNotIn("../../assets", html)

    def test_duplicate_section_id_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": "# A\n", "10-b.md": "# B\n"})
            with self.assertRaises(PdfmError) as ctx:
                builder.build(project)
            self.assertEqual(ctx.exception.code, "duplicate_section_id")

    def test_missing_title_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": "正文没有标题\n"})
            with self.assertRaises(PdfmError) as ctx:
                builder.build(project)
            self.assertEqual(ctx.exception.code, "section_title_missing")

    def test_static_checks_report_missing_asset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": '# 章\n\n![图](assets/missing.png)\n'})
            manifest = builder.build(project)
            codes = {i["code"] for i in checks_static.run(project, manifest)}
            self.assertIn("missing_asset", codes)


class PublishGateTests(unittest.TestCase):
    def _project_with_draft(self, tmp: str) -> project_module.Project:
        project = _project(tmp, {"10-a.md": "# 章\n\n正文\n"})
        project.draft_pdf.write_bytes(b"%PDF-1.7\nfake draft\n")
        return project

    def test_missing_failing_and_stale_reports_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project_with_draft(tmp)
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_missing")

            full_stages = {"static": {}, "dom": {}, "pdf": {}}
            report = {"status": "failed", "complete": True, "stages": full_stages,
                      "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1}}
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_not_passed")

            report["status"] = "passed"
            report["pdf"]["sha256"] = "0" * 64
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "draft_stale")

            report["stages"] = {"static": {}, "pdf": {}}  # a partial-stage report is not publishable
            report["pdf"]["sha256"] = pipeline.sha256(project.draft_pdf)
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_incomplete")

    def test_publish_writes_receipt_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project_with_draft(tmp)
            report = {"status": "passed", "complete": True, "stages": {"static": {}, "dom": {}, "pdf": {}},
                      "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1}, "environment": {}}
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            receipt = pipeline.publish(project)
            self.assertTrue((project.exports / "t.pdf").is_file())
            self.assertTrue((project.exports / "t.delivery.json").is_file())
            self.assertTrue((project.root / receipt["backup"]).is_dir())
            self.assertEqual(receipt["pages"], 1)


class TemplateToolTests(unittest.TestCase):
    def test_index_lists_builtin_workspaces(self) -> None:
        import template_tool

        styles = template_tool.load_index("style")
        self.assertTrue(any(entry["id"] == "standard" for entry in styles))
        self.assertTrue(all(Path(entry["root"]).is_dir() for entry in styles))

    def test_bare_name_is_never_resolved(self) -> None:
        import template_tool

        with self.assertRaises(PdfmError) as ctx:
            template_tool.resolve_root("standard", "style")
        self.assertEqual(ctx.exception.code, "template_root_not_registered")


class AuditRegressionTests(unittest.TestCase):
    """Regressions for the findings of the pre-release audit."""

    def test_asset_outside_project_is_rejected(self) -> None:
        for reference in ("../../outside.png", "/etc/passwd", "assets/../../outside.png"):
            with tempfile.TemporaryDirectory() as tmp:
                project = _project(tmp, {"10-a.md": f"# 章\n\n![图]({reference})\n"})
                with self.assertRaises(PdfmError) as ctx:
                    builder.build(project)
                self.assertEqual(ctx.exception.code, "asset_outside_project")

    def test_partial_check_does_not_overwrite_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": "# 章\n\n正文\n"})
            builder.build(project)
            report = pipeline.run_checks(project, stages=("static",))
            self.assertFalse(report["complete"])
            self.assertFalse(project.report_path.exists())
            self.assertTrue((project.validation / "check.json").is_file())

    def test_spec_rejects_a_bare_language_tag(self) -> None:
        from pdfm import spec

        fields = {name: "x" for name in spec.REQUIRED_FIELDS}
        fields.update({"Primary Language": "zh", "Page Format": "A4", "Outline Mode": "unrestricted",
                       "Spec Refinement": "false", "Table of Contents": "true",
                       "Bookmark Outline": "true", "Tagged PDF": "true"})
        data = {"sections": {"I": {"fields": fields}}, "forbidden": []}
        self.assertTrue(any("Primary Language" in problem for problem in spec.validate_spec(data, None)))
        fields["Primary Language"] = "zh-CN"
        self.assertEqual(spec.validate_spec(data, None), [])

    def test_spec_lock_lists_no_phantom_none(self) -> None:
        from pdfm import spec

        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": "# 章\n"})
            fields = {name: "x" for name in spec.REQUIRED_FIELDS}
            fields.update({"Primary Language": "zh-CN", "Page Format": "A4", "Outline Mode": "unrestricted",
                           "Spec Refinement": "false", "Table of Contents": "true",
                           "Bookmark Outline": "true", "Tagged PDF": "true"})
            lines = ["# T", "", "## §I Project Information"]
            lines += [f"- {key}: {value}" for key, value in fields.items()]
            lines += ["", "## Forbidden", "- 不许使用整页截图 (user)"]
            (project.root / "design_spec.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
            spec.compile_lock(project)
            lock = (project.root / "spec_lock.md").read_text(encoding="utf-8")
            self.assertNotIn("- (none)", lock.split("## forbidden")[0].split("## unrestricted")[1])
            self.assertIn("- 不许使用整页截图 (user)", lock)

    def test_template_ownership_is_enforced(self) -> None:
        import template_tool

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rogue"
            root.mkdir()
            manifest = {"schema": "pdf-master-style/1", "id": "rogue", "name": "Rogue", "summary": "x",
                        "tokens": {"page": {"format": "Letter"}}}
            (root / "style.json").write_text(json.dumps(manifest), encoding="utf-8")
            result = template_tool.validate_workspace("style", root, manifest)
            self.assertFalse(result["ok"])
            self.assertTrue(any("not owned" in problem for problem in result["problems"]))

    def test_caption_numbering_continues_after_a_manual_number(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            body = ('# 章\n\n<figure class="figure"><figcaption>图 3 手工编号</figcaption></figure>\n\n'
                    '<figure class="figure"><figcaption>自动编号</figcaption></figure>\n')
            project = _project(tmp, {"10-a.md": body})
            builder.build(project)
            html = project.document_html.read_text(encoding="utf-8")
            self.assertIn("图 3 手工编号", html)
            self.assertIn("图 4　自动编号", html)

    def test_beautify_numbers_ignore_ordered_list_markers(self) -> None:
        import beautify_check

        source = beautify_check.read_source("1. First step\n2. Second step\n\nRevenue 12.5%\n")
        built = beautify_check.read_built("<ol><li>First step</li><li>Second step</li></ol><p>Revenue 12.5%</p>")
        report = beautify_check.compare(source, built, 0.5, 2.0)
        self.assertTrue(report["ok"], report["problems"])

    def test_running_mirror_default_and_validation(self) -> None:
        tokens = tokens_module.default_tokens()
        self.assertIs(tokens["running"]["mirror"], False)
        tokens["running"]["mirror"] = "yes"
        with self.assertRaises(PdfmError):
            tokens_module.validate(tokens)

    def test_init_flags_are_mutually_exclusive(self) -> None:
        import pdf_project

        with self.assertRaises(SystemExit):
            pdf_project.build_parser().parse_args(["init", "x", "--guided", "--quick-generate"])


if __name__ == "__main__":
    unittest.main()
