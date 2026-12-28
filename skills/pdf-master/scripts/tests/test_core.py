# -*- coding: utf-8 -*-
"""Core library tests: contracts, page mapping, builder and the publish gate.

Most tests run without a browser; the DOM probe regression class measures real
Chromium layout for inline fragments, SVG and print-viewport resolution.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import builder, checks_dom, checks_pdf, checks_static, frontmatter, markdown, pagemap, pipeline, postprocess, vocabulary  # noqa: E402
from pdfm import project as project_module  # noqa: E402
from pdfm.browser import open_page  # noqa: E402
from pdfm import tokens as tokens_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402


def _project(tmp: str, files: dict[str, str]) -> project_module.Project:
    project = project_module.init("t", directory=tmp)
    for name, text in files.items():
        (project.content / name).write_text(text, encoding="utf-8")
    return project


def _rich_project(tmp: str) -> project_module.Project:
    """A small project with content, an included partial, an asset, a theme layer and a project font."""
    project = _project(tmp, {
        "00-cover.md": "---\nrole: cover\n---\n# 封面\n",
        "10-a.md": "# 章\n\n![图](assets/flow.png)\n\n<!-- pdfm:include note -->\n",
    })
    (project.assets / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nold")
    (project.content / "_partials").mkdir()
    (project.content / "_partials" / "note.md").write_text("片段第一版\n", encoding="utf-8")
    (project.theme / "theme.json").write_text(json.dumps({"color": {"accent": "#1456c8"}}), encoding="utf-8")
    (project.theme / "overrides.css").write_text(".note { color: var(--color-ink); }\n", encoding="utf-8")
    (project.theme / "fonts").mkdir()
    (project.theme / "fonts" / "Brand.ttf").write_bytes(b"font-v1")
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

    def test_inline_svg_blocks_style_foreignobject_and_events(self) -> None:
        cases = {
            '<svg role="img" aria-label="x" viewBox="0 0 10 10"><foreignObject><div>x</div></foreignObject></svg>': "forbidden_svg_child",
            '<svg role="img" aria-label="x" viewBox="0 0 10 10"><style>.x{color:#ff0000}</style><rect width="1" height="1"/></svg>': "forbidden_svg_child",
            '<svg role="img" aria-label="x" viewBox="0 0 10 10"><rect width="1" height="1" style="fill:red"/></svg>': "inline_style",
            '<svg role="img" aria-label="x" viewBox="0 0 10 10"><rect width="1" height="1" onload="alert(1)"/></svg>': "event_attribute",
            '<svg role="img" aria-label="x" viewBox="0 0 10 10"><set attributeName="href" to="javascript:alert(1)"/></svg>': "forbidden_svg_child",
        }
        for html, code in cases.items():
            with self.subTest(html=html):
                codes = {i["code"] for i in vocabulary.validate_html(html)}
                self.assertIn(code, codes)

    def test_inline_svg_reference_rules_and_presentation_attributes(self) -> None:
        bad_refs = [
            '<use href="https://evil.example/x.svg#a"/>',
            '<use xlink:href="https://evil.example/x.svg#a"/>',
            '<a href="javascript:alert(1)"><text x="1" y="5">x</text></a>',
            '<filter id="f"><feImage xlink:href="http://evil.example/a.png"/></filter>',
            '<rect width="2" height="2" fill="url(https://evil.example/p.svg#g)"/>',
        ]
        for inner in bad_refs:
            with self.subTest(inner=inner):
                html = f'<svg role="img" aria-label="x" viewBox="0 0 10 10">{inner}</svg>'
                codes = {i["code"] for i in vocabulary.validate_html(html)}
                self.assertIn("svg_external_reference", codes)

        good = (
            '<svg class="diagram-svg" role="img" aria-label="g" viewBox="0 0 20 20" fill="currentColor" stroke="none" '
            'xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<defs><linearGradient id="grad"><stop offset="0" stop-color="#1456c8"/></linearGradient>'
            '<clipPath id="clip"><rect x="0" y="0" width="10" height="10"/></clipPath></defs>'
            '<g clip-path="url(#clip)" stroke="currentColor" stroke-width="1.5" fill-opacity="0.5" color="inherit">'
            '<rect x="1" y="1" width="5" height="5" fill="url(#grad)" stroke-dasharray="2 1"/></g>'
            '<use href="#shape" xlink:href="#shape"/><text x="1" y="18" font-size="8">t</text></svg>'
        )
        self.assertEqual(vocabulary.validate_html(good), [])
        self.assertEqual(vocabulary.validate_html(
            '<figure class="figure formula"><img class="formula-inline" data-depth="5" src="assets/f.svg" alt="f"></figure>'
        ), [])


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

    def _report(self, project: project_module.Project, **overrides) -> dict:
        """Write a passing report that binds the fake draft to the project's current inputs."""
        report = {
            "status": "passed",
            "complete": True,
            "stages": {"static": {}, "dom": {}, "pdf": {}},
            "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1},
            "inputs": pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None)),
            "environment": {},
        }
        report.update(overrides)
        project.report_path.write_text(json.dumps(report), encoding="utf-8")
        return report

    def test_missing_failing_and_stale_reports_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project_with_draft(tmp)
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_missing")

            self._report(project, status="failed")
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_not_passed")

            self._report(project, pdf={"sha256": "0" * 64, "pages": 1})
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "draft_stale")

            self._report(project, stages={"static": {}, "pdf": {}})  # a partial-stage report is not publishable
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "report_incomplete")

    def test_publish_writes_receipt_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project_with_draft(tmp)
            self._report(project)
            receipt = pipeline.publish(project)
            self.assertTrue((project.exports / "t.pdf").is_file())
            self.assertTrue((project.exports / "t.delivery.json").is_file())
            self.assertTrue((project.root / receipt["backup"]).is_dir())
            self.assertEqual(receipt["pages"], 1)
            self.assertEqual(receipt["inputs"]["source"], builder.resolve_inputs(project)["source"])
            self.assertEqual(receipt["inputs"]["settings"], {"watermark": None})
            staging = project.build / "publish-staging"
            self.assertFalse(staging.exists() and any(staging.iterdir()))


    def test_legacy_report_without_input_evidence_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project_with_draft(tmp)
            self._report(project, inputs=None)
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "inputs_unverified")

            record = pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None))
            record["render"] = "sha256:" + "0" * 64
            self._report(project, inputs=record)
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "inputs_unverified")
            self.assertFalse((project.exports / "t.pdf").exists())


class InputRecordTests(unittest.TestCase):
    """P0: the builder enumerates the inputs a build actually resolved."""

    def test_record_covers_every_resolved_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _rich_project(tmp)
            record = builder.resolve_inputs(project)
            self.assertEqual(record["schema"], "pdf-master-inputs/1")
            paths = {(entry["kind"], entry["path"]) for entry in record["files"]}
            for expected in (
                ("content", "content/00-cover.md"),
                ("content", "content/10-a.md"),
                ("partial", "content/_partials/note.md"),
                ("theme", "theme/theme.json"),
                ("style", "theme/overrides.css"),
                ("style", "pdfm/css/base.css"),
                ("style", "pdfm/css/components.css"),
                ("shell", "pdfm/shells/cover.html"),
                ("shell", "pdfm/shells/chapter.html"),
                ("font", "theme/fonts/Brand.ttf"),
                ("asset", "assets/flow.png"),
                ("metadata", "project.json"),
            ):
                self.assertIn(expected, paths)
            self.assertEqual(record["source"], builder.source_digest(record["files"]))
            self.assertTrue(all(entry["sha256"] for entry in record["files"]))
            self.assertFalse(project.document_html.exists())  # resolving inputs writes nothing

    def test_record_ignores_logs_previews_and_unselected_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _rich_project(tmp)
            before = builder.resolve_inputs(project)
            (project.validation / "workflow.log").write_text('{"tool": "x"}\n' * 3, encoding="utf-8")
            (project.validation / "preview" / "pages").mkdir(parents=True)
            (project.validation / "preview" / "pages" / "p001.png").write_bytes(b"preview")
            (project.assets / "candidates").mkdir()
            (project.assets / "candidates" / "other.png").write_bytes(b"candidate")
            (project.build / "document.html").write_text("<html></html>", encoding="utf-8")
            self.assertEqual(builder.resolve_inputs(project), before)

    def test_shell_asset_and_css_url_are_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"00-cover.md": "---\nrole: cover\n---\n# 封面\n"})
            (project.assets / "logo.png").write_bytes(b"logo-v1")
            (project.assets / "pattern.png").write_bytes(b"pattern-v1")
            project.data["assets"] = {"logo": "assets/logo.png"}
            (project.theme / "brand.css").write_text(
                ".cover { background-image: url(assets/pattern.png); }\n", encoding="utf-8")
            kinds = {entry["path"]: entry["kind"] for entry in builder.resolve_inputs(project)["files"]}
            self.assertEqual(kinds["assets/logo.png"], "asset")
            self.assertEqual(kinds["assets/pattern.png"], "asset")

    def test_render_settings_change_the_render_digest_only(self) -> None:
        record = {"source": "sha256:" + "0" * 64}
        plain = pipeline.bind_inputs(record, pipeline.render_settings(None))
        marked = pipeline.bind_inputs(record, pipeline.render_settings("内部审阅"))
        self.assertEqual(plain["source"], marked["source"])
        self.assertNotEqual(plain["render"], marked["render"])
        self.assertEqual(plain["settings"], {"watermark": None})
        self.assertEqual(marked["settings"], {"watermark": "内部审阅"})


class StaleInputTests(unittest.TestCase):
    """P0 acceptance: no input change may reach an already verified draft unnoticed."""

    def _verified(self, tmp: str) -> project_module.Project:
        project = _rich_project(tmp)
        project.draft_pdf.write_bytes(b"%PDF-1.7\nfake draft\n")
        report = {
            "status": "passed",
            "complete": True,
            "stages": {"static": {}, "dom": {}, "pdf": {}},
            "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1},
            "inputs": pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None)),
            "environment": {},
        }
        project.report_path.write_text(json.dumps(report), encoding="utf-8")
        return project

    def _refused(self, project: project_module.Project, released: bool = False) -> PdfmError:
        with self.assertRaises(PdfmError) as ctx:
            pipeline.publish(project)
        self.assertEqual(ctx.exception.code, "inputs_stale")
        self.assertEqual(ctx.exception.details["next"], "quick-verify")
        if not released:
            self.assertFalse((project.exports / "t.pdf").exists())
        return ctx.exception

    def _changed(self, error: PdfmError) -> list:
        return [(item["path"], item["change"]) for item in error.details["changed"]]

    def test_same_name_replacement_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.assets / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nnew")
            self.assertEqual(self._changed(self._refused(project)), [("assets/flow.png", "modified")])

    def test_deletion_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.assets / "flow.png").unlink()
            self.assertEqual(self._changed(self._refused(project)), [("assets/flow.png", "missing")])

    def test_included_paragraph_edit_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.content / "_partials" / "note.md").write_text("片段第二版\n", encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("content/_partials/note.md", "modified")])

    def test_paragraph_and_crop_edits_block_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            path = project.content / "10-a.md"
            body = path.read_text(encoding="utf-8")
            path.write_text(body.replace(
                "![图](assets/flow.png)",
                '<figure class="figure" data-size="small"><img src="assets/flow.png" alt="图"></figure>'),
                encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("content/10-a.md", "modified")])

    def test_theme_and_metadata_changes_block_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.theme / "theme.json").write_text(json.dumps({"color": {"accent": "#0b6e55"}}), encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("theme/theme.json", "modified")])
            (project.theme / "theme.json").write_text(json.dumps({"color": {"accent": "#1456c8"}}), encoding="utf-8")
            recorded = json.loads(project.report_path.read_text(encoding="utf-8"))["inputs"]["source"]
            self.assertEqual(builder.resolve_inputs(project)["source"], recorded)
            project.data["document"]["title"] = "新标题"
            project.save()
            self.assertEqual(self._changed(self._refused(project)), [("project.json", "modified")])

    def test_figure_binding_crop_change_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            bindings = project.assets / "figures.json"
            bindings.write_text(json.dumps([{"id": "ch1-flow", "revision": 1, "fit": "contain",
                                             "focus": [0.5, 0.5]}]), encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("assets/figures.json", "added")])
            report = json.loads(project.report_path.read_text(encoding="utf-8"))
            report["inputs"] = pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None))
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            bindings.write_text(json.dumps([{"id": "ch1-flow", "revision": 2, "fit": "cover",
                                             "focus": [0.2, 0.8]}]), encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("assets/figures.json", "modified")])

    def test_new_input_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.content / "20-b.md").write_text("# 第二章\n", encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("content/20-b.md", "added")])

    def test_project_without_theme_file_reports_only_real_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {"10-a.md": "# 章\n\n正文\n"})
            project.draft_pdf.write_bytes(b"%PDF-1.7\nfake draft\n")
            report = {
                "status": "passed",
                "complete": True,
                "stages": {"static": {}, "dom": {}, "pdf": {}},
                "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1},
                "inputs": pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None)),
            }
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            self.assertFalse((project.theme / "theme.json").exists())
            (project.content / "10-b.md").write_text("# 重复编号\n", encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [(".", "unresolved")])

    def test_project_that_no_longer_resolves_is_reported_as_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.content / "10-a.md").write_text("正文没有标题\n", encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [("content/10-a.md", "modified")])
            (project.content / "10-a.md").write_text("# 章\n\n![图](assets/flow.png)\n\n<!-- pdfm:include note -->\n",
                                                     encoding="utf-8")
            (project.content / "10-b.md").write_text("# 重复编号\n", encoding="utf-8")
            self.assertEqual(self._changed(self._refused(project)), [(".", "unresolved")])

    def test_log_append_and_unselected_candidate_do_not_block_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            record = json.loads(project.report_path.read_text(encoding="utf-8"))["inputs"]
            with (project.validation / "workflow.log").open("a", encoding="utf-8") as handle:
                handle.write('{"tool": "render_pdf.py"}\n')
            (project.assets / "candidates").mkdir()
            (project.assets / "candidates" / "other.png").write_bytes(b"candidate")
            receipt = pipeline.publish(project)
            self.assertEqual(receipt["inputs"]["source"], record["source"])
            self.assertEqual(receipt["inputs"]["render"], record["render"])
            self.assertTrue((project.exports / "t.pdf").is_file())

    def test_conflict_leaves_the_previous_release_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            first = pipeline.publish(project)
            published = (project.exports / "t.pdf").read_bytes()
            receipt_path = project.exports / "t.delivery.json"
            receipt_before = receipt_path.read_text(encoding="utf-8")
            (project.assets / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nnew")
            error = self._refused(project, released=True)
            self.assertEqual(self._changed(error), [("assets/flow.png", "modified")])
            self.assertEqual((project.exports / "t.pdf").read_bytes(), published)
            self.assertEqual(receipt_path.read_text(encoding="utf-8"), receipt_before)
            self.assertEqual([p.name for p in project.backup.iterdir()], [Path(first["backup"]).name])

    def test_reverification_binds_backup_and_receipt_to_the_new_revision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._verified(tmp)
            (project.assets / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nnew")
            report = json.loads(project.report_path.read_text(encoding="utf-8"))
            record = builder.resolve_inputs(project)
            report["inputs"] = pipeline.bind_inputs(record, pipeline.render_settings(None))
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            receipt = pipeline.publish(project)
            digest = builder.file_digest(project.assets / "flow.png")
            self.assertEqual(receipt["assets"], [{"path": "assets/flow.png", "sha256": digest}])
            self.assertEqual(receipt["inputs"]["source"], record["source"])
            self.assertEqual(builder.file_digest(project.root / receipt["backup"] / "assets" / "flow.png"), digest)
            (project.assets / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nnewer")
            with self.assertRaises(PdfmError) as ctx:
                pipeline.publish(project)
            self.assertEqual(ctx.exception.code, "inputs_stale")


class InputBindingTests(unittest.TestCase):
    """A check alone cannot attach new source evidence to an old rendering."""

    def test_input_issues_track_the_build_and_the_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _rich_project(tmp)
            manifest = builder.build(project)
            render = {"inputs": pipeline.bind_inputs(manifest["inputs"], pipeline.render_settings(None))}
            self.assertEqual(pipeline.input_issues(project, manifest, render), [])
            (project.assets / "flow.png").write_bytes(b"new")
            issues = pipeline.input_issues(project, manifest, render)
            self.assertEqual([issue["code"] for issue in issues], ["inputs_stale"])
            self.assertEqual(issues[0]["changed"], [{"kind": "asset", "path": "assets/flow.png", "change": "modified"}])
            legacy = {key: value for key, value in manifest.items() if key != "inputs"}
            self.assertEqual([i["code"] for i in pipeline.input_issues(project, legacy, render)], ["inputs_unverified"])
            self.assertEqual([i["code"] for i in pipeline.input_issues(project, manifest, {})], ["inputs_unverified"])
            other = {"inputs": pipeline.bind_inputs({"source": "sha256:" + "0" * 64}, pipeline.render_settings(None))}
            self.assertEqual([i["code"] for i in pipeline.input_issues(project, manifest, other)], ["inputs_stale"])

    def test_inputs_status_and_stage_follow_the_inputs(self) -> None:
        import pdf_project

        with tempfile.TemporaryDirectory() as tmp:
            project = _rich_project(tmp)
            builder.build(project)
            project.draft_pdf.write_bytes(b"%PDF-1.7\nfake draft\n")
            report = {
                "status": "passed",
                "complete": True,
                "stages": {"static": {}, "dom": {}, "pdf": {}},
                "pdf": {"sha256": pipeline.sha256(project.draft_pdf), "pages": 1},
                "inputs": pipeline.bind_inputs(builder.resolve_inputs(project), pipeline.render_settings(None)),
            }
            project.report_path.write_text(json.dumps(report), encoding="utf-8")
            self.assertEqual(pipeline.inputs_status(project, report)["state"], "current")
            self.assertEqual(pdf_project.detect_stage(project), "publish")
            (project.assets / "flow.png").write_bytes(b"new")
            status = pipeline.inputs_status(project, report)
            self.assertEqual(status["state"], "stale")
            self.assertEqual([item["path"] for item in status["changed"]], ["assets/flow.png"])
            self.assertEqual(pdf_project.detect_stage(project), "verify")
            payload = pdf_project.next_commands(project)
            self.assertEqual(payload["stage"], "verify")
            self.assertEqual(payload["inputs"]["state"], "stale")
            self.assertIn("assets/flow.png", " ".join(payload["notes"]))
            self.assertEqual(pipeline.inputs_status(project, None)["state"], "unverified")
            self.assertEqual(pipeline.inputs_status(project, {"status": "passed"})["state"], "unverified")


class BlockIssueTests(unittest.TestCase):
    """Package A: captions, split blocks and title breaks measured on the rendered PDF."""

    def _pdf(self, path: Path, pages: list[list[tuple[str, str]]]) -> None:
        """Write a PDF whose pages carry ``(text, mode)`` blocks; mode 'lines' keeps one block per entry."""
        import fitz

        doc = fitz.open()
        for blocks in pages:
            page = doc.new_page(width=595, height=842)
            y = 70
            for block in blocks:
                text, mode = (block, "line") if isinstance(block, str) else block
                if mode == "lines":
                    page.insert_textbox(fitz.Rect(60, y, 540, y + 120), text, fontsize=14, fontname="china-s")
                    y += 130
                else:
                    page.insert_text((60, y), text, fontsize=12, fontname="china-s")
                    y += 30
        doc.save(str(path))
        doc.close()

    def _issues(self, tmp: str, html: str, pages: list[list[tuple[str, str]]]) -> list[dict]:
        import fitz

        root = Path(tmp)
        (root / "document.html").write_text(f"<!doctype html><html><body><main>{html}</main></body></html>",
                                            encoding="utf-8")
        self._pdf(root / "draft.pdf", pages)
        with fitz.open(root / "draft.pdf") as doc:
            page_text = [checks_pdf._normalize(page.get_text()) for page in doc]
            return checks_pdf._block_issues(doc, page_text, root / "document.html")

    def test_figure_context_and_short_sequence_splits_are_reported(self) -> None:
        html = ('<p>下面这张示意图展示了当前流程中信息流的走向。</p>'
                '<figure class="figure"><img src="../assets/x.png" alt="图"><figcaption>图 1　现有流程</figcaption></figure>'
                '<ol class="steps"><li>第一步导入素材</li><li>第二步完成结构设计</li><li>第三步构建并质检</li></ol>')
        pages = [["下面这张示意图展示了当前流程中信息流的走向。"], ["图 1　现有流程", "第一步导入素材", "第二步完成结构设计"],
                 ["第三步构建并质检"]]
        with tempfile.TemporaryDirectory() as tmp:
            issues = self._issues(tmp, html, pages)
        codes = {record["code"]: record for record in issues}
        self.assertEqual(set(codes), {"figure_context_split", "sequence_split"})
        self.assertEqual(codes["figure_context_split"]["severity"], "warning")
        self.assertEqual(codes["sequence_split"]["severity"], "warning")

    def test_missing_caption_is_an_error(self) -> None:
        html = '<figure class="figure"><img src="../assets/x.png" alt="图"><figcaption>图 9　并不存在的图注</figcaption></figure>'
        with tempfile.TemporaryDirectory() as tmp:
            issues = self._issues(tmp, html, [["正文"]])
        self.assertEqual([(r["code"], r["severity"]) for r in issues], [("caption_text_missing", "error")])

    def test_table_continuation_needs_its_header(self) -> None:
        html = ('<table class="table"><thead><tr><th scope="col">类别</th><th scope="col">数量</th></tr></thead>'
                '<tbody><tr><td>第一类</td><td>10</td></tr><tr><td>第二类</td><td>20</td></tr>'
                '<tr><td>第三类</td><td>30</td></tr></tbody></table>')
        with self.subTest("header missing on the continuation page"):
            pages = [["类别 数量", "第一类 10", "第二类 20"], ["第三类 30"]]
            with tempfile.TemporaryDirectory() as tmp:
                codes = [r["code"] for r in self._issues(tmp, html, pages)]
            self.assertEqual(codes, ["table_header_not_repeated"])
        with self.subTest("header repeated"):
            pages = [["类别 数量", "第一类 10", "第二类 20"], ["类别 数量", "第三类 30"]]
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self._issues(tmp, html, pages), [])

    def test_single_character_last_title_line_is_reported(self) -> None:
        html = '<h1 class="section-title cover-title">面向智能体与人类协作的文档生成系统评估报告</h1>'
        with self.subTest("orphan last character"):
            pages = [[("面向智能体与人类协作的文档生\n成系统评估报\n告", "lines")]]
            with tempfile.TemporaryDirectory() as tmp:
                issues = self._issues(tmp, html, pages)
            self.assertEqual([(r["code"], r["severity"]) for r in issues], [("title_last_line_short", "warning")])
        with self.subTest("balanced title"):
            pages = [[("面向智能体与人类协作的\n文档生成系统评估报告", "lines")]]
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self._issues(tmp, html, pages), [])

    def test_blocks_kept_together_produce_no_issues(self) -> None:
        html = ('<p>下面这张示意图展示了当前流程中信息流的走向。</p>'
                '<figure class="figure"><img src="../assets/x.png" alt="图"><figcaption>图 1　现有流程</figcaption></figure>'
                '<ol class="steps"><li>第一步导入素材</li><li>第二步完成结构设计</li></ol>')
        pages = [["下面这张示意图展示了当前流程中信息流的走向。", "图 1　现有流程", "第一步导入素材", "第二步完成结构设计"]]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._issues(tmp, html, pages), [])


class DomRecordTests(unittest.TestCase):
    """Package A: measured clipping and overlap become blocking issues."""

    def test_clipped_and_overlapping_text_become_errors(self) -> None:
        findings = [
            {"code": "text_clipped", "section": {"index": 1}, "selector": "div:nth-of-type(1)", "tag": "div", "value": 14},
            {"code": "text_overlap", "section": {"index": 1}, "selector": "p:nth-of-type(1) | p:nth-of-type(2)",
             "tag": "p", "value": 320},
        ]
        issues = checks_dom._records(findings, {1: {"id": "sec-10"}})
        self.assertEqual([record["code"] for record in issues], ["text_clipped", "text_overlap"])
        self.assertTrue(all(record["severity"] == "error" and record["section"] == "sec-10" for record in issues))
        self.assertIn("14px", issues[0]["message"])
        self.assertIn("320px", issues[1]["message"])


class DomProbeRegressionTests(unittest.TestCase):
    """Browser regressions for line fragments, SVG and print-width measurements."""

    def _probe(self, body: str, width: int = 460) -> list[dict]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "document.html"
            path.write_text(
                "<!doctype html><html><head><meta charset='utf-8'><style>"
                "body{margin:0}.section-body{font-family:Arial,sans-serif;font-size:16px;line-height:24px;"
                f"width:{width}px}}p{{margin:0 0 24px}}code{{overflow-wrap:anywhere}}"
                "</style></head><body><main class='document'><section data-pdfm-section='1' data-role='chapter'>"
                f"<div class='section-body'>{body}</div></section></main></body></html>",
                encoding="utf-8",
            )
            with open_page(path, print_media=True,
                           viewport={"width": width + 40, "height": 900}) as (page, _spec):
                return page.evaluate(checks_dom.PROBE_JS, {"minDpi": 150, "pageContentPx": 900})

    def test_wrapped_inline_elements_do_not_overlap(self) -> None:
        body = (
            "<p>PrismaDesk 在桌面端确立了保守的默认安全姿态：启动即处于 "
            "<code>RoleMode::ControllerOnly</code>——<strong>零入站 UDP 监听、零信令宿主注册、零局域网信标广播</strong>"
            "（仅被动监听发现包）。只有在显式传入 <code>--enable-host</code>、<code>--smoke-host</code>、"
            "<code>--console-host</code>、<code>--install-service</code> 或于设置页手动开启时，才启用桌面宿主接受入站连接，"
            "且 <code>--controller-only</code> 始终具有最高优先级。<a href='#later'>跨行链接文本也需要按行片段测量</a>"
            "后续正文继续折行，确保多个行内元素分布在不同行。</p>"
        )
        findings = self._probe(body)
        self.assertEqual([item for item in findings if item["code"] == "text_overlap"], [])

    def test_physical_text_overlap_is_still_reported(self) -> None:
        body = ("<p>第一段正文用于建立正常的文本行框。</p>"
                "<p style='position:relative;margin-top:-48px'>第二段正文通过负边距与第一段真实叠压。</p>")
        findings = self._probe(body)
        self.assertTrue(any(item["code"] == "text_overlap" for item in findings), findings)

    def test_svg_text_is_exempt_but_html_overflow_is_reported(self) -> None:
        body = (
            "<figure><svg class='diagram-svg' role='img' aria-label='流程' viewBox='0 0 640 215' "
            "style='width:640px;height:215px'><text x='20' y='40'>正常绘制在 viewBox 内的文字</text></svg></figure>"
            "<pre style='white-space:nowrap'>unbroken HTML content that is deliberately far wider than its containing block "
            "and must still trigger the content overflow check</pre>"
        )
        findings = self._probe(body, width=700)
        self.assertFalse(any(item["code"] == "content_overflow" and item["tag"] == "text" for item in findings))
        self.assertTrue(any(item["code"] == "content_overflow" and item["tag"] == "pre" for item in findings), findings)

    def test_dom_run_uses_print_content_width_for_image_dpi(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {
                "10-a.md": "# 章\n\n"
                           '<figure class="figure" data-size="full"><img src="assets/high.png" alt="高分辨率图">'
                           "<figcaption>高分辨率图</figcaption></figure>\n\n"
                           '<figure class="figure" data-size="full"><img src="assets/low.png" alt="低分辨率图">'
                           "<figcaption>低分辨率图</figcaption></figure>\n",
            })
            Image.new("RGB", (1800, 840), (20, 40, 60)).save(project.assets / "high.png")
            Image.new("RGB", (500, 234), (60, 40, 20)).save(project.assets / "low.png")
            # A full-column style stretches both images to the content width, so the
            # 500 px image renders at ~73 dpi and must still be an error.
            (project.theme / "overrides.css").write_text(
                'figure[data-size="full"] img { width: 100%; }\n', encoding="utf-8")
            manifest = builder.build(project)
            with mock.patch.object(checks_dom, "open_page", wraps=checks_dom.open_page) as opened:
                issues = checks_dom.run(project, manifest)
            viewport = opened.call_args.kwargs["viewport"]
            tokens = tokens_module.load(project.theme)
            width_mm, height_mm = tokens_module.content_box_mm(tokens)
            self.assertEqual(viewport, {"width": round(width_mm * 96 / 25.4),
                                        "height": round(height_mm * 96 / 25.4)})
            self.assertGreaterEqual(round(1800 / (viewport["width"] / 96)), 250)
            self.assertFalse(any(item["code"] == "image_resolution_warning" for item in issues), issues)
            self.assertEqual(sum(item["code"] == "image_low_resolution" for item in issues), 1, issues)


class PdfSafeAreaRegressionTests(unittest.TestCase):
    def test_long_watermarks_are_exempt_but_same_text_body_overflow_is_not(self) -> None:
        import fitz

        tokens = tokens_module.default_tokens()
        width_pt, height_pt = 210 * checks_pdf.MM_TO_PT, 297 * checks_pdf.MM_TO_PT
        for text in ("内部审阅·仅供架构技术评审使用", "Internal architecture review - not for distribution"):
            with self.subTest(watermark=text), tempfile.TemporaryDirectory() as tmp:
                doc = fitz.open()
                self.addCleanup(doc.close)
                page = doc.new_page(width=width_pt, height=height_pt)
                detail = postprocess._draw_watermark(doc, text, Path(tmp) / "theme")
                render = {"postprocess": {"watermark": text, "watermark_detail": detail}}
                issues = checks_pdf._safe_area_issues(
                    doc, {1: {"id": "sec-10", "role": "chapter"}}, tokens, width_pt, height_pt, render)
                self.assertEqual([item for item in issues if item["code"] == "text_outside_margins"], [])
                page.insert_text((2, 100), text, fontsize=12, fontname="china-s")
                issues = checks_pdf._safe_area_issues(
                    doc, {1: {"id": "sec-10", "role": "chapter"}}, tokens, width_pt, height_pt, render)
                outside = [item for item in issues if item["code"] == "text_outside_margins"]
                self.assertEqual(len(outside), 1, issues)
                self.assertEqual(outside[0]["severity"], "error")


class StaticAuthoringWarningTests(unittest.TestCase):
    def test_duplicate_toc_directive_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _project(tmp, {
                "01-toc.md": "---\nrole: toc\n---\n# 目录\n\n<!-- pdfm:toc -->\n",
                "10-a.md": "# 第一章\n\n正文。\n",
            })
            manifest = builder.build(project)
            issues = checks_static.run(project, manifest)
            duplicate = [item for item in issues if item["code"] == "duplicate_toc"]
            self.assertEqual(len(duplicate), 1, issues)
            self.assertEqual(duplicate[0]["severity"], "warning")

    def test_same_role_page_label_restart_warns(self) -> None:
        for first_label, expected in (("decimal", 1), ("inherit", 0)):
            with self.subTest(first_label=first_label), tempfile.TemporaryDirectory() as tmp:
                project = _project(tmp, {
                    "10-a.md": f"---\nlabel: {first_label}\n---\n# 第一章\n\n正文。\n",
                    "20-b.md": "# 第二章\n\n正文。\n",
                })
                manifest = builder.build(project)
                issues = checks_static.run(project, manifest)
                restarts = [item for item in issues if item["code"] == "page_label_restart"]
                self.assertEqual(len(restarts), expected, issues)
                if restarts:
                    self.assertEqual(restarts[0]["section"], "sec-20")
                    self.assertEqual(restarts[0]["severity"], "warning")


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

    def test_every_builtin_workspace_validates(self) -> None:
        import template_tool

        for kind in template_tool.KINDS:
            entries = [entry for entry in template_tool.load_index(kind) if entry["scope"] == "builtin"]
            self.assertTrue(entries, kind)
            for entry in entries:
                with self.subTest(kind=kind, workspace=entry["id"]):
                    root = Path(entry["root"])
                    manifest = template_tool._read_manifest(kind, root)
                    result = template_tool.validate_workspace(kind, root, manifest)
                    self.assertEqual(result["problems"], [], result)
                    self.assertTrue(result["ok"])

    def test_standard_layout_applies_with_and_without_cover_image(self) -> None:
        import template_tool
        from PIL import Image

        style_root = Path(next(entry["root"] for entry in template_tool.load_index("style")
                               if entry["id"] == "technical-deepdive" and entry["scope"] == "builtin"))
        layout_root = Path(next(entry["root"] for entry in template_tool.load_index("layout")
                                if entry["id"] == "standard" and entry["scope"] == "builtin"))
        with tempfile.TemporaryDirectory() as tmp:
            for with_cover in (False, True):
                with self.subTest(with_cover=with_cover):
                    project = _project(str(Path(tmp) / str(with_cover)), {
                        "00-cover.md": "---\nrole: cover\n---\n# 封面\n",
                        "10-a.md": "# 第一章\n\n正文。\n",
                    })
                    receipt = template_tool.apply_layers(
                        project, {"style": style_root, "layout": layout_root}, with_skeleton=False)
                    self.assertTrue(receipt["ok"])
                    if with_cover:
                        Image.new("RGB", (32, 32), (20, 40, 60)).save(project.assets / "cover.png")
                        project.data["assets"] = {"cover_image": "assets/cover.png", "cover_alt": "封面主图"}
                        project.save()
                    builder.build(project)
                    html = project.document_html.read_text(encoding="utf-8")
                    self.assertEqual('class="cover-figure"' in html, with_cover)
                    self.assertEqual('alt="封面主图"' in html, with_cover)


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
