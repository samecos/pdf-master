# -*- coding: utf-8 -*-
"""Regression and machine-acceptance tests for Wave-4 formula, chart, gate, geometry and beautify fixes.

Run from the repository root:
    python -B -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_style_wave4.py" -v
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import fitz
from PIL import Image

SCRIPTS = Path(__file__).resolve().parent.parent
SKILL_DIR = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import beautify_check  # noqa: E402
import chart_svg  # noqa: E402
import template_tool  # noqa: E402
from pdfm import builder, checks_dom, checks_pdf, checks_static, pipeline, postprocess  # noqa: E402
from pdfm import project as project_mod  # noqa: E402
from pdfm import theme as theme_module  # noqa: E402
from pdfm import tokens as tokens_module  # noqa: E402
from pdfm.browser import open_page  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

STYLES = SKILL_DIR / "templates" / "styles"
BRANDS = SKILL_DIR / "templates" / "brands"
MM = 72.0 / 25.4
W_PT = 210.0 * MM
H_PT = 297.0 * MM

LONG_BODY = (
    "本段用于提供充足的正文内容与真实的段落行数，确保页面在门禁检查中具备正常的版心文本与提取特征。"
    "通过多行连续排版模拟真实长文档章节，验证各类检查在常规排版条件下的稳定表现与抗干扰能力。\n\n"
    "第二段继续补充说明指标口径、统计范围与实施边界，保证章节文本量充足且不存在孤行、寡行或近似空白页风险。\n\n"
)

CHART_DATA = {
    "categories": ["Q1", "Q2", "Q3", "Q4"],
    "series": [
        {"name": "收入", "values": [84.5, 92.1, 88.0, 95.4]},
        {"name": "成本", "values": [60.0, 63.2, 61.5, 70.1]},
    ],
}


def make_project(
    parent: Path,
    name: str,
    content: dict[str, str],
    *,
    style: str = "standard",
    title: str = "第四波门禁验证",
) -> project_mod.Project:
    proj = project_mod.init(name, mode="quick", page_format="A4", directory=str(parent), language="zh-CN")
    proj.data["document"]["title"] = title
    proj.save()
    template_tool.apply_layers(proj, {"style": STYLES / style}, False)
    theme_module.ensure(proj.theme)
    for old in proj.content.glob("*.md"):
        old.unlink()
    for fname, text in content.items():
        (proj.content / fname).write_text(text, encoding="utf-8", newline="\n")
    return project_mod.load(proj.root)


def run_cli(*args: Any, timeout: int = 240) -> tuple[int, dict[str, Any], str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [sys.executable, "-B", *[str(a) for a in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=tempfile.gettempdir(),
        env=env,
        timeout=timeout,
    )
    payload: dict[str, Any] = {}
    if proc.stdout.strip():
        payload = json.loads(proc.stdout)
    return proc.returncode, payload, proc.stderr


def translate_page(doc: fitz.Document, page_number: int, tx: float, ty: float) -> None:
    """Shift a page's content streams in PDF user space via wrapped cm operators."""
    page = doc[page_number - 1]
    page.wrap_contents()
    xrefs = page.get_contents()
    self_xref_pairs: list[tuple[int, bytes]] = []
    for pos, xref in enumerate(xrefs):
        stream = doc.xref_stream(xref)
        prefix = f"q 1 0 0 1 {tx:.3f} {ty:.3f} cm\n".encode("ascii") if pos == 0 else b""
        suffix = b"\nQ\n" if pos == len(xrefs) - 1 else b""
        self_xref_pairs.append((xref, prefix + stream + suffix))
    for xref, data in self_xref_pairs:
        doc.update_stream(xref, data)


def span_bboxes(page: fitz.Page, needle: str) -> list[list[float]]:
    out: list[list[float]] = []
    for block in page.get_text("dict", flags=checks_pdf.ACCURATE_FLAGS).get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines") or []:
            for span in line.get("spans") or []:
                if needle in str(span.get("text") or ""):
                    out.append([float(v) for v in span["bbox"]])
    return out


def default_tok() -> dict[str, Any]:
    return tokens_module.default_tokens()


def _close_doc(doc: fitz.Document) -> None:
    if not doc.is_closed:
        doc.close()


class TmpTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-test-wave4-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


class Wave4ChartGateAcceptanceTests(TmpTestCase):
    """Acceptance 1: 3.19pt chart text is intercepted and <img> SVG overflow warns."""

    def _generate_charts(self, work: Path) -> tuple[project_mod.Project, str, str]:
        host = make_project(work, "chartgen", {"10-a.md": "# 图表数据章\n\n" + LONG_BODY})
        data_path = host.root / "chart_data.json"
        data_path.write_text(json.dumps(CHART_DATA, ensure_ascii=False), encoding="utf-8", newline="\n")
        rc_w, rec_w, err_w = run_cli(
            SCRIPTS / "chart_svg.py", host.root, "--type", "line", "--data", data_path,
            "--title", "wide-trend", "--width", "960", "--height", "540", "--json",
        )
        self.assertEqual(rc_w, 0, err_w)
        rc_s, rec_s, err_s = run_cli(
            SCRIPTS / "chart_svg.py", host.root, "--type", "line", "--data", data_path,
            "--title", "std-trend", "--json",
        )
        self.assertEqual(rc_s, 0, err_s)
        return host, rec_w["path"], rec_s["path"]

    def test_1_generation_and_verify_intercept_3_19pt_labels(self) -> None:
        host, wide_rel, std_rel = self._generate_charts(self.tmp / "gen")
        data_path = host.root / "chart_data.json"

        rc, receipt, _ = run_cli(
            SCRIPTS / "chart_svg.py", host.root, "--type", "line", "--data", data_path,
            "--verify", wide_rel, "--data-size", "medium", "--json",
        )
        self.assertEqual(rc, 1, receipt)
        self.assertFalse(receipt["ok"])
        geometry = receipt["geometry"]
        self.assertFalse(geometry["ok"])
        codes = {item.get("code") for item in geometry["issues"]}
        self.assertIn("chart_text_too_small", codes)
        small_pts = [item["font_pt"] for item in geometry["issues"] if item.get("code") == "chart_text_too_small"]
        self.assertTrue(any(abs(pt - 3.19) < 0.03 for pt in small_pts), small_pts)

        guarded_rel = "assets/charts/guarded.svg"
        rc_g, err_payload, _ = run_cli(
            SCRIPTS / "chart_svg.py", host.root, "--type", "line", "--data", data_path,
            "--width", "960", "--height", "540", "--out", guarded_rel,
            "--data-size", "medium", "--json",
        )
        self.assertEqual(rc_g, 2, err_payload)
        self.assertEqual((err_payload.get("error") or {}).get("code"), "chart_text_too_small")
        self.assertFalse((host.root / guarded_rel).exists(), "Rejected chart must not be written to disk.")

        rc_ok, ok_payload, _ = run_cli(
            SCRIPTS / "chart_svg.py", host.root, "--type", "line", "--data", data_path,
            "--verify", std_rel, "--data-size", "medium", "--json",
        )
        self.assertEqual(rc_ok, 0, ok_payload)
        self.assertTrue(ok_payload["ok"])
        self.assertEqual(ok_payload["geometry"]["issues"], [])

    def test_2_pdf_layer_blocks_img_wide_chart_and_passes_default_chart(self) -> None:
        host, wide_rel, std_rel = self._generate_charts(self.tmp / "pdf")

        proj_wide = make_project(self.tmp / "pdf", "imgwide", {
            "10-a.md": "# 第一章 趋势\n\n" + LONG_BODY +
                       f'<figure class="figure" data-size="medium"><img src="{wide_rel}" alt="趋势图">'
                       "<figcaption>宽画布趋势图</figcaption></figure>\n",
        })
        (proj_wide.root / wide_rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(host.root / wide_rel, proj_wide.root / wide_rel)
        qv_bad = pipeline.quick_verify(proj_wide, with_preview=False)
        self.assertEqual(qv_bad["status"], "failed", qv_bad)
        self.assertEqual(qv_bad["failed_step"], "pdf", qv_bad)
        tiny = [e for e in qv_bad["errors"] if e["code"] == "font_too_small"]
        self.assertTrue(tiny, qv_bad["errors"])
        self.assertTrue(all(e["severity"] == "error" for e in tiny))
        self.assertIn("below the 6pt floor", tiny[0]["message"])

        proj_std = make_project(self.tmp / "pdf", "imgstd", {
            "10-a.md": "# 第一章 趋势\n\n" + LONG_BODY +
                       f'<figure class="figure" data-size="medium"><img src="{std_rel}" alt="标准趋势图">'
                       "<figcaption>标准趋势图</figcaption></figure>\n",
        })
        (proj_std.root / std_rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(host.root / std_rel, proj_std.root / std_rel)
        qv_ok = pipeline.quick_verify(proj_std, with_preview=False)
        self.assertEqual(qv_ok["status"], "passed", qv_ok)
        self.assertEqual(qv_ok["summary"]["errors"], 0)
        self.assertEqual(qv_ok["summary"]["warnings"], 0)

    def test_3_dom_layer_blocks_inline_scaled_svg_text(self) -> None:
        host, wide_rel, _ = self._generate_charts(self.tmp / "dom")
        raw_svg = (host.root / wide_rel).read_text(encoding="utf-8")
        self.assertNotIn(" id=", raw_svg)
        proj = make_project(self.tmp / "dom", "inlinewide", {
            "10-a.md": "# 第一章 趋势\n\n" + LONG_BODY +
                       f'<figure class="figure" data-size="medium">{raw_svg}'
                       "<figcaption>内联缩放趋势</figcaption></figure>\n",
        })
        qv = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(qv["status"], "failed", qv)
        self.assertEqual(qv["failed_step"], "dom", qv)
        tiny = [e for e in qv["errors"] if e["code"] == "font_too_small"]
        self.assertTrue(tiny, qv["errors"])
        self.assertTrue(all(e["severity"] == "error" for e in tiny))

    def test_4_img_svg_outside_viewbox_text_warns_without_blocking(self) -> None:
        bad_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="120" viewBox="0 0 300 120">'
            '<rect x="0" y="0" width="300" height="120" fill="#ffffff"/>'
            '<text x="330" y="60" font-size="14" fill="#222222">RightOverflowTextSample</text>'
            "</svg>"
        )
        proj = make_project(self.tmp / "svgwarn", "svgwarn", {
            "10-a.md": "# 第一章 趋势\n\n" + LONG_BODY +
                       '<figure class="figure" data-size="full"><img src="assets/badview.svg" alt="示意图"></figure>\n',
        })
        (proj.root / "assets" / "badview.svg").write_text(bad_svg, encoding="utf-8", newline="\n")
        qv = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(qv["status"], "passed", qv)
        self.assertEqual(qv["errors"], [])
        svg_warnings = [w for w in qv["warnings"] if w["code"] == "svg_text_outside_viewbox"]
        self.assertEqual(len(svg_warnings), 1, qv["warnings"])
        self.assertEqual(svg_warnings[0]["severity"], "warning")


class Wave4InlineSvgIdAcceptanceTests(TmpTestCase):
    """Acceptance 2: two inline copies of the same chart SVG never collide on id."""

    def test_1_two_identical_inline_charts_pass_full_quick_verify(self) -> None:
        host = make_project(self.tmp / "host", "charthost", {"10-a.md": "# 图表章\n\n" + LONG_BODY})
        receipt = chart_svg.generate(host, "line", CHART_DATA, title="std-trend",
                                     out="assets/charts/std-trend.svg")
        self.assertTrue(receipt["geometry"]["ok"])
        raw_svg = (host.root / receipt["path"]).read_text(encoding="utf-8")
        self.assertNotIn('id="', raw_svg)
        self.assertIn("data-chart-part", raw_svg)

        proj = make_project(self.tmp / "dup", "inlinedup", {
            "10-a.md": "# 第一章 趋势\n\n" + LONG_BODY +
                       f'<figure class="figure">{raw_svg}<figcaption>内联趋势甲</figcaption></figure>\n',
            "20-b.md": "# 第二章 对照\n\n" + LONG_BODY +
                       f'<figure class="figure">{raw_svg}<figcaption>内联趋势乙</figcaption></figure>\n',
        })
        manifest = builder.build(proj)
        static_issues = checks_static.run(proj, manifest)
        self.assertEqual([i for i in static_issues if i["code"] == "duplicate_id"], [], static_issues)
        self.assertFalse([i for i in static_issues if i["severity"] == "error"], static_issues)

        qv = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(qv["status"], "passed", qv)
        self.assertEqual(qv["summary"]["errors"], 0)
        self.assertEqual(qv["summary"]["warnings"], 0)

    def test_2_handwritten_duplicate_ids_still_report_error(self) -> None:
        proj = make_project(self.tmp / "neg", "handdup", {
            "10-a.md": "# 第一章 锚点\n\n" + LONG_BODY +
                       '<p id="shared-anchor">第一段自定义锚点。</p>\n\n'
                       '<p id="shared-anchor">第二段重复了同一个自定义锚点。</p>\n',
        })
        manifest = builder.build(proj)
        issues = checks_static.run(proj, manifest)
        dups = [i for i in issues if i["code"] == "duplicate_id"]
        self.assertTrue(dups, issues)
        self.assertTrue(all(d["severity"] == "error" for d in dups))


class Wave4WidowWatermarkAcceptanceTests(TmpTestCase):
    """Acceptance 3: widow/orphan findings match with and without watermark and stay warnings."""

    def _build_widow_orphan_pdf(self, kind: str) -> fitz.Document:
        tok = default_tok()
        eff = tokens_module.effective_margins_mm(tok, 1, "chapter")
        top_pt = eff["top"] * MM
        bot_pt = H_PT - eff["bottom"] * MM
        body_sz = float(tok["typography"]["body"]["size"])
        geom = postprocess.chrome_geometry(tok, H_PT)
        doc = fitz.open()
        doc.new_page(width=W_PT, height=H_PT)
        doc.new_page(width=W_PT, height=H_PT)
        doc[0].insert_text((60, geom["header_y"]), "章标题页眉", fontsize=float(tok["running"]["size"]), fontname="china-s")
        doc[0].insert_text((280, geom["footer_y"]), "1", fontsize=float(tok["running"]["size"]), fontname="china-s")
        doc[1].insert_text((60, geom["header_y"]), "下一页页眉文字", fontsize=float(tok["running"]["size"]), fontname="china-s")
        if kind == "widow":
            doc[0].insert_textbox(fitz.Rect(60, top_pt + 10, 540, top_pt + 70),
                                  "前段第一行内容排布\n前段第二行内容排布", fontsize=body_sz, fontname="china-s")
            doc[0].insert_textbox(fitz.Rect(60, bot_pt - 48, 540, bot_pt - 2),
                                  "末段跨页首行甲在这里\n末段跨页次行乙在这里", fontsize=body_sz, fontname="china-s")
            doc[1].insert_text((60, top_pt + 11), "末段最后一行残句。", fontsize=body_sz, fontname="china-s")
            doc[1].insert_textbox(fitz.Rect(60, top_pt + 40, 540, top_pt + 100),
                                  "后续段落第一行正常内容\n后续段落第二行正常内容", fontsize=body_sz, fontname="china-s")
        else:
            doc[0].insert_textbox(fitz.Rect(60, top_pt + 10, 540, top_pt + 70),
                                  "前段第一行内容排布\n前段第二行内容排布", fontsize=body_sz, fontname="china-s")
            doc[0].insert_text((60, bot_pt - 5), "寡行首行恰好落在页底边沿上方一行。", fontsize=body_sz, fontname="china-s")
            doc[1].insert_textbox(fitz.Rect(60, top_pt + 2, 540, top_pt + 60),
                                  "寡行次行承接在下一页顶部第一行\n寡行第三行继续承接排版内容", fontsize=body_sz, fontname="china-s")
        return doc

    def test_1_widow_and_orphan_unit_identical_and_warning(self) -> None:
        tok = default_tok()
        section = {"id": "sec-10", "role": "chapter", "title": "测试章", "number": "第一章", "kicker": ""}
        manifest = {"sections": [section], "headings": []}
        page_secs = {1: [section], 2: [section]}
        html_none = self.tmp / "no-tables.html"
        html_none.write_text("<!doctype html><html><body></body></html>", encoding="utf-8", newline="\n")

        for kind, expected_code in (("widow", "suspected_widow"), ("orphan", "suspected_orphan")):
            with self.subTest(kind=kind):
                doc = self._build_widow_orphan_pdf(kind)
                self.addCleanup(_close_doc, doc)
                plain = checks_pdf._widow_orphan_issues(doc, manifest, tok, {}, html_none, page_secs)
                self.assertTrue(plain, "Positive fixture must trigger the widow/orphan heuristic.")
                detail = postprocess._draw_watermark(doc, "内部审阅", self.tmp / "theme")
                render_wm = {"postprocess": {"watermark": "内部审阅", "watermark_detail": detail}}
                marked = checks_pdf._widow_orphan_issues(doc, manifest, tok, render_wm, html_none, page_secs)

                key = lambda rows: [(r["code"], r["severity"], r["message"], r.get("section")) for r in rows]
                self.assertEqual(key(plain), key(marked))
                self.assertEqual({r["code"] for r in plain}, {expected_code})
                self.assertTrue(all(r["severity"] == "warning" for r in plain))
                self.assertFalse([r for r in marked if r["severity"] == "error"])

    def test_2_full_checks_pdf_run_widow_subset_matches_with_watermark(self) -> None:
        tok = default_tok()
        manifest = {
            "page": {"width_mm": 210, "height_mm": 297},
            "sections": [{"id": "sec-10", "role": "chapter", "title": "测试章", "number": "第一章", "kicker": ""}],
            "headings": [],
            "toc": [],
        }
        collected: dict[bool, list[tuple[str, str, str]]] = {}
        for is_wm in (False, True):
            subdir = self.tmp / ("wm" if is_wm else "plain")
            subdir.mkdir(parents=True)
            (subdir / "document.html").write_text("<!doctype html><html><body></body></html>",
                                                 encoding="utf-8", newline="\n")
            doc = self._build_widow_orphan_pdf("widow")
            render: dict[str, Any] = {
                "page_map": {"sec-10": 1}, "labels": ["1", "2"], "outline": [],
                "blank_pages": [], "postprocess": {},
            }
            if is_wm:
                detail = postprocess._draw_watermark(doc, "内部审阅", subdir / "theme")
                render["postprocess"] = {"watermark": "内部审阅", "watermark_detail": detail}
            pdf_path = subdir / "draft.pdf"
            doc.save(str(pdf_path))
            doc.close()
            issues = checks_pdf.run(pdf_path, manifest, render, tok)
            collected[is_wm] = sorted(
                (i["code"], i["severity"], i["message"]) for i in issues
                if i["code"] in ("suspected_widow", "suspected_orphan")
            )
        self.assertTrue(collected[False])
        self.assertEqual(collected[False], collected[True])
        self.assertTrue(all(row[1] == "warning" for row in collected[False]))


class Wave4SafeAreaAndPaperTests(TmpTestCase):
    """Acceptance 4: cover/fullbleed off-paper text blocked; logical bbox false positive gone."""

    def test_1_cover_and_fullbleed_off_paper_text_detected(self) -> None:
        tok = default_tok()
        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        for _ in range(3):
            doc.new_page(width=W_PT, height=H_PT)
        doc[0].insert_text((360, 200), "CoverOffPaperTokenNoBreak", fontsize=12, fontname="helv")
        doc[1].insert_text((80, 50), "FullbleedTopOffPaperText", fontsize=12, fontname="helv")
        doc[2].insert_text((80, 160), "CleanCoverTitleStaysInsidePaper", fontsize=14, fontname="helv")

        translate_page(doc, 1, 140.0, 0.0)
        translate_page(doc, 2, 0.0, 46.0)

        b1 = span_bboxes(doc[0], "CoverOffPaper")
        b2 = span_bboxes(doc[1], "FullbleedTop")
        self.assertTrue(b1 and max(bb[2] for bb in b1) > W_PT + 1.5, b1)
        self.assertTrue(b2 and min(bb[1] for bb in b2) < -1.5 and max(bb[3] for bb in b2) > 0.0, b2)

        detail = postprocess._draw_watermark(doc, "内部审阅", self.tmp / "theme")
        render = {"postprocess": {"watermark": "内部审阅", "watermark_detail": detail}}
        sop = {
            1: {"id": "sec-00", "role": "cover"},
            2: {"id": "sec-05", "role": "fullbleed"},
            3: {"id": "sec-06", "role": "cover"},
        }
        issues = checks_pdf._safe_area_issues(doc, sop, tok, W_PT, H_PT, render)
        paper = [i for i in issues if i["code"] == "text_outside_paper"]
        self.assertEqual(len(paper), 2, issues)
        self.assertEqual({p.get("section") for p in paper}, {"sec-00", "sec-05"})
        self.assertTrue(all(p["severity"] == "error" for p in paper))
        self.assertFalse([i for i in issues if i["code"] == "text_outside_margins"], issues)

    def test_2_quick_verify_pdf_stage_fails_off_paper_cover(self) -> None:
        proj = make_project(self.tmp / "covpipe", "covpipe", {
            "00-cover.md": "---\nrole: cover\ntitle: 封面标题\ntoc: false\n---\n",
            "10-a.md": "# 第一章 正文\n\n" + LONG_BODY,
        })
        render = pipeline.render_draft(proj)
        tokens = tokens_module.load(proj.theme)
        manifest = json.loads(proj.manifest_path.read_text(encoding="utf-8"))

        # Sanity: untouched cover passes checks_pdf with no paper issue.
        clean_issues = checks_pdf.run(proj.draft_pdf, dict(manifest, toc_page_numbers=True), render, tokens)
        self.assertFalse([i for i in clean_issues if i["code"] == "text_outside_paper"], clean_issues)

        # Push real rendered cover title glyphs off the left paper edge via PDF cm translation.
        doc = fitz.open(str(proj.draft_pdf))
        page0 = doc[0]
        title_boxes = span_bboxes(page0, "封面标题")
        if not title_boxes:
            text_lines = [s for b in page0.get_text("dict", flags=checks_pdf.ACCURATE_FLAGS)["blocks"]
                          if b.get("type") == 0 for l in b["lines"] for s in l["spans"]]
            self.assertTrue(text_lines)
            min_x0 = min(float(s["bbox"][0]) for s in text_lines)
            shift_x = -(min_x0 + 40.0)
        else:
            shift_x = -(min(bb[0] for bb in title_boxes) + 40.0)
        translate_page(doc, 1, shift_x, 0.0)
        out_boxes = span_bboxes(doc[0], "封面标题")
        if not out_boxes:
            out_boxes = [[float(s["bbox"][0]), float(s["bbox"][1]), float(s["bbox"][2]), float(s["bbox"][3])]
                         for b in doc[0].get_text("dict", flags=checks_pdf.ACCURATE_FLAGS)["blocks"]
                         if b.get("type") == 0 for l in b["lines"] for s in l["spans"]]
        self.assertTrue(out_boxes and min(bb[0] for bb in out_boxes) < -1.5, out_boxes)
        doc.save(str(self.tmp / "shifted.pdf"))
        doc.close()
        shutil.copy2(self.tmp / "shifted.pdf", proj.draft_pdf)

        with mock.patch.object(pipeline, "render_draft", return_value=render):
            qv = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(qv["status"], "failed", qv)
        self.assertEqual(qv["failed_step"], "pdf", qv)
        paper_errors = [e for e in qv["errors"] if e["code"] == "text_outside_paper"]
        self.assertEqual(len(paper_errors), 1, qv["errors"])
        self.assertEqual(paper_errors[0]["severity"], "error")

    def test_3_accurate_ink_bbox_removes_logical_bbox_false_positive(self) -> None:
        tok = default_tok()
        top_pt = tokens_module.effective_margins_mm(tok, 1, "chapter")["top"] * MM
        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        page = doc.new_page(width=W_PT, height=H_PT)
        page.insert_text((60, 88.75), "Top Margin Tight Heading", fontsize=36, fontname="helv")
        logical_y0 = float(page.get_text("dict")["blocks"][0]["bbox"][1])
        accurate_y0 = float(page.get_text("dict", flags=checks_pdf.ACCURATE_FLAGS)["blocks"][0]["bbox"][1])
        self.assertLess(logical_y0, top_pt - 1.5, (logical_y0, top_pt))
        self.assertGreaterEqual(accurate_y0, top_pt - 1.5, (accurate_y0, top_pt))

        sop = {1: {"id": "sec-10", "role": "chapter"}}
        issues = checks_pdf._safe_area_issues(doc, sop, tok, W_PT, H_PT, {})
        self.assertEqual([i for i in issues if i["code"] == "text_outside_margins"], [], issues)

    def test_4_pdf_font_floor_6pt_exempts_superscript_and_accepts_6_12pt(self) -> None:
        tok = default_tok()
        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        page = doc.new_page(width=W_PT, height=H_PT)
        page.insert_text((60, 120), "Tiny", fontsize=5.8, fontname="helv")
        page.insert_text((120, 120), "Sub floor ok", fontsize=6.12, fontname="helv")
        page.insert_htmlbox(fitz.Rect(60, 150, 220, 190), "E=mc<sup>2</sup>",
                            css="* { font-family: sans-serif; font-size: 10pt; }")
        flags = [int(s["flags"]) for b in page.get_text("dict")["blocks"] if b.get("type") == 0
                 for l in b["lines"] for s in l["spans"]]
        sup_flag = int(getattr(fitz, "TEXT_FONT_SUPERSCRIPT", 1))
        self.assertTrue(any(f & sup_flag for f in flags), flags)

        issues = checks_pdf._pdf_font_small_issues(doc, {1: {"id": "sec-1", "role": "chapter"}}, tok, {})
        self.assertEqual(len(issues), 1, issues)
        self.assertEqual(issues[0]["code"], "font_too_small")
        self.assertEqual(issues[0]["severity"], "error")
        self.assertIn("1 text span(s)", issues[0]["message"])


class Wave4BeautifyRoundtripTests(TmpTestCase):
    """Acceptance 5: own PDF import-sources roundtrip, code # comments, furniture masking."""

    def test_1_own_pdf_roundtrip_passes_unchanged(self) -> None:
        base = self.tmp / "rt"
        base.mkdir()
        proj = make_project(base, "roundtrip", {
            "00-cover.md": (
                "---\nrole: cover\ntitle: 2026年度智能制造升级评估报告\n"
                "subtitle: 产线数字化改造一期复盘\nkicker: ANNUAL ASSESSMENT\ntoc: false\n---\n"
            ),
            "01-toc.md": "---\nrole: toc\ntitle: 目录\ntoc: false\n---\n",
            "10-chapter-1.md": (
                "---\nrole: chapter\nkicker: 总体表现\nsubtitle: 核心指标与产线运行概览\n---\n"
                "# 背景与现状\n\n"
                "本章汇总 2026 年第一季度的产线运行数据，整体良率达到 92.4%，周转倍数达到 3.4×。全年预算投入为 1,280 万元，较 2025 年增加 18%。\n\n"
                '<div class="kpi-row">\n'
                '  <div class="kpi"><p class="kpi-value">92.4%</p><p class="kpi-label">综合良率</p><p class="kpi-delta">同比提升 3.4pt</p></div>\n'
                '  <div class="kpi"><p class="kpi-value">3.4×</p><p class="kpi-label">周转倍数</p><p class="kpi-delta">环比改善 0.6</p></div>\n'
                '  <div class="kpi"><p class="kpi-value">1280</p><p class="kpi-label">预算投入（万元）</p></div>\n'
                "</div>\n\n"
                "## 关键指标对比\n\n"
                "| 指标 | 2025 年 | 2026 年 | 变化 |\n"
                "| :--- | ---: | ---: | ---: |\n"
                "| 综合良率 | 89.0% | 92.4% | +3.4pt |\n"
                "| 交付周期（天） | 14 | 11 | -21.4% |\n"
                "| 单位能耗 | 1.18 | 0.96 | -18.6% |\n\n"
                "#### 数据采集口径\n\n"
                "统计周期为 2026 年 1 月至 3 月，覆盖 12 条产线、3 个厂区，剔除停机检修时段共 46 小时。\n\n"
                "##### 异常样本处理\n\n"
                "对偏离均值超过 3 倍标准差的 7 个批次单独复核，保留原始记录备查。\n\n"
                "###### 复核签批流程\n\n"
                "复核结果由质量委员会在 5 个工作日内完成签批，归档编号前缀为 QA-2026。\n\n"
                '<blockquote class="pull">质量是制造体系的生命线，任何效率提升都不能以牺牲良率为代价。</blockquote>\n'
            ),
            "20-chapter-2.md": (
                "---\nrole: chapter\nkicker: 实施路径\n---\n"
                "# 实施路线图\n\n"
                "二期改造计划在 2027 年 6 月底前完成，首批投入 640 万元，覆盖 8 条产线。\n\n"
                "### 部署步骤\n\n"
                "```bash\n# 初始化环境\nexport APP_ENV=production\npython -m pip install -r requirements.txt  # 安装依赖\n# 启动服务\n./run.sh --port 8080\n```\n\n"
                "部署完成后进行 72 小时连续压测，确认可用性不低于 99.95%。\n"
            ),
        })
        proj.document.update({
            "title": "2026年度智能制造升级评估报告", "subtitle": "产线数字化改造一期复盘",
            "author": "战略与运营部", "date": "2026-12-28", "version": "v1.0",
            "confidentiality": "内部资料", "language": "zh-CN",
        })
        proj.save()
        before_hashes = {p.name: p.read_bytes() for p in sorted(proj.content.glob("*.md"))}
        render = pipeline.render_draft(proj)
        self.assertGreaterEqual(render["pages"], 4)

        inbox = base / "inbox"
        inbox.mkdir()
        shutil.copy2(proj.draft_pdf, inbox / "report.pdf")
        rc_imp, imp_json, imp_err = run_cli(
            SCRIPTS / "pdf_project.py", "import-sources", proj.root, inbox / "report.pdf", "--json",
        )
        self.assertEqual(rc_imp, 0, (imp_json, imp_err))
        after_hashes = {p.name: p.read_bytes() for p in sorted(proj.content.glob("*.md"))}
        self.assertEqual(before_hashes, after_hashes, "import-sources must not rewrite authored content/*.md.")

        rc_bc, bc, bc_err = run_cli(
            SCRIPTS / "beautify_check.py", proj.root, "--source", "sources/report.md", "--json",
        )
        self.assertEqual(rc_bc, 0, (bc, bc_err))
        self.assertTrue(bc["ok"], bc)
        self.assertEqual(bc["problems"], [], bc)
        self.assertEqual(bc["source_headings"], bc["built_headings"])
        self.assertEqual(bc["source_chars"], bc["built_chars"])
        self.assertAlmostEqual(bc["char_ratio"], 1.0)
        self.assertGreaterEqual(bc["distinct_numbers"], 25)

        imported_md = (proj.sources / "report.md").read_text(encoding="utf-8")
        self.assertIn("8080", imported_md)
        imported_headings = [line for line in imported_md.splitlines() if line.startswith("#")]
        self.assertFalse(any("初始化环境" in line or "安装依赖" in line or "启动服务" in line
                             for line in imported_headings), imported_headings)

    def _beautify_cli_fixture(self, html: str, md: str, sub: str) -> tuple[int, dict[str, Any]]:
        root = self.tmp / sub
        for rel in ("analysis", "validation", "build", "sources"):
            (root / rel).mkdir(parents=True, exist_ok=True)
        (root / "project.json").write_text(json.dumps({
            "schema": "pdf-master-project/1", "name": sub, "slug": sub,
            "created": "2026-12-28T00:00:00+08:00", "mode": "quick", "page": {"format": "A4"},
            "document": {"title": sub, "language": "zh-CN"},
            "templates": {"style": None, "layout": None, "brand": None, "deck": None},
            "confirmation": {"surface": "none", "stage1": None, "stage2": None},
        }, ensure_ascii=False), encoding="utf-8", newline="\n")
        (root / "build" / "document.html").write_text(html, encoding="utf-8", newline="\n")
        (root / "sources" / "src.md").write_text(md, encoding="utf-8", newline="\n")
        rc, payload, err = run_cli(SCRIPTS / "beautify_check.py", root, "--source", "sources/src.md", "--json")
        self.assertIsInstance(payload, dict, err)
        return rc, payload

    def test_2_code_fence_hash_comments_not_headings_but_numbers_checked(self) -> None:
        md = (
            "# 脚本说明\n\n"
            "运行下面脚本完成环境初始化与服务启动，默认超时为 30 秒，具体端口见 \\# 配置文件说明。\n\n"
            "部署过程会自动检查依赖版本与网络连通性，确保生产实例可以稳定对外提供服务。\n\n"
            "运维手册同时记录了回滚步骤与告警阈值，便于值班同学快速处置异常。\n\n"
            "```bash\n# 初始化环境\nexport APP_ENV=production\npython run.py --timeout 8080\n```\n"
        )
        html = (
            "<section><h1>脚本说明</h1>"
            "<p>运行下面脚本完成环境初始化与服务启动，默认超时为 30 秒，具体端口见 # 配置文件说明。</p>"
            "<p>部署过程会自动检查依赖版本与网络连通性，确保生产实例可以稳定对外提供服务。</p>"
            "<p>运维手册同时记录了回滚步骤与告警阈值，便于值班同学快速处置异常。</p>"
            "<pre class='code'><code># 初始化环境\nexport APP_ENV=production\npython run.py --timeout 8080\n</code></pre></section>"
        )
        rc, clean = self._beautify_cli_fixture(html, md, "fence-clean")
        self.assertEqual(rc, 0, clean)
        self.assertTrue(clean["ok"], clean)
        self.assertEqual(clean["source_headings"], 1)
        self.assertEqual(clean["built_headings"], 1)
        self.assertEqual(clean["problems"], [])

        broken_html = html.replace("--timeout 8080", "--timeout", 1)
        rc_b, broken = self._beautify_cli_fixture(broken_html, md, "fence-broken")
        self.assertEqual(rc_b, 1, broken)
        self.assertFalse(broken["ok"])
        codes = [p["code"] for p in broken["problems"]]
        self.assertEqual(codes, ["numbers_missing"], broken["problems"])
        self.assertEqual(broken["problems"][0]["values"], {"8080": 1})

    def test_3_deleted_body_numbers_cannot_be_masked_by_cover_meta(self) -> None:
        md = "# 年度规划\n\n预算 640 万元，2026 年投产，分 3 期执行。\n"
        html_unmodified = (
            '<section><p class="section-number">3</p><h1>年度规划</h1>'
            "<p>预算 640 万元，2026 年投产，分 3 期执行。</p><p class=\"cover-meta\">2026</p></section>"
        )
        html_attacked = (
            '<section><p class="section-number">3</p><h1>年度规划</h1>'
            '<p>预算 640 万元， 年投产，分 期执行。</p><p class="cover-meta">2026</p></section>'
        )
        rc_ok, ok_payload = self._beautify_cli_fixture(html_unmodified, md, "attack-unmodified")
        self.assertEqual(rc_ok, 0, ok_payload)
        self.assertTrue(ok_payload["ok"], ok_payload)

        rc_bad, bad_payload = self._beautify_cli_fixture(html_attacked, md, "attack-mutated")
        self.assertEqual(rc_bad, 1, bad_payload)
        self.assertFalse(bad_payload["ok"])
        missing = [p for p in bad_payload["problems"] if p["code"] == "numbers_missing"]
        self.assertEqual(len(missing), 1, bad_payload["problems"])
        self.assertEqual(missing[0]["values"], {"2026": 1, "3": 1})

        extra_report = beautify_check.compare(
            beautify_check.read_source("增长率保持在合理区间。\n"),
            beautify_check.read_built("<section><p>增长率保持在合理区间，新增产能 999 万吨。</p></section>"),
            0.8, 1.2,
        )
        extra_codes = [p["code"] for p in extra_report["problems"]]
        self.assertIn("numbers_extra", extra_codes, extra_report)


class Wave4PdfGateUnitTests(TmpTestCase):
    """Domain-3 PDF checker contracts: chapter split, heading text, tables, DPI, emptiness."""

    def test_1_chapter_header_split_shared_page_and_running_header_number(self) -> None:
        tok = default_tok()
        body_sz = float(tok["typography"]["body"]["size"])
        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        for _ in range(3):
            doc.new_page(width=W_PT, height=H_PT)
        doc[0].insert_text((60, 200), "第一章", fontsize=body_sz, fontname="china-s")
        doc[1].insert_text((60, 150), "标题甲", fontsize=20, fontname="china-s")
        man = {"sections": [
            {"id": "s1", "role": "chapter", "title": "标题甲", "number": "第一章", "kicker": ""},
            {"id": "s2", "role": "chapter", "title": "标题乙", "number": "第二章", "kicker": ""},
        ], "headings": []}
        iss1 = checks_pdf._chapter_header_split_issues(
            checks_pdf._PageIndex(doc, tok, {}), man, {"s1": 2, "s2": 3}, {})
        self.assertEqual([(i["code"], i["severity"]) for i in iss1], [("chapter_header_split", "error")], iss1)
        self.assertEqual(iss1[0].get("section"), "s1")

        # Shared page: section 2 number and h1 both on page 2 -> section 2 must not be flagged.
        doc[1].insert_text((60, 400), "第二章", fontsize=body_sz, fontname="china-s")
        doc[1].insert_text((60, 450), "标题乙", fontsize=20, fontname="china-s")
        doc[1].insert_text((60, 600), "共享页后续正文内容保持同页归属。", fontsize=body_sz, fontname="china-s")
        iss2 = checks_pdf._chapter_header_split_issues(
            checks_pdf._PageIndex(doc, tok, {}), man, {"s1": 2, "s2": 2}, {})
        self.assertEqual([i.get("section") for i in iss2], ["s1"], iss2)

        # Number appears only on the running header baseline of the previous page -> not body flow.
        doc3 = fitz.open()
        self.addCleanup(_close_doc, doc3)
        doc3.new_page(width=W_PT, height=H_PT)
        doc3.new_page(width=W_PT, height=H_PT)
        geom = postprocess.chrome_geometry(tok, H_PT)
        doc3[0].insert_text((60, geom["header_y"]), "第三章", fontsize=float(tok["running"]["size"]), fontname="china-s")
        doc3[0].insert_text((60, 300), "上一章正文收尾内容完整补充文字。", fontsize=body_sz, fontname="china-s")
        doc3[1].insert_text((60, 150), "标题丙", fontsize=20, fontname="china-s")
        man3 = {"sections": [{"id": "s3", "role": "chapter", "title": "标题丙", "number": "第三章", "kicker": ""}],
                "headings": []}
        iss3 = checks_pdf._chapter_header_split_issues(
            checks_pdf._PageIndex(doc3, tok, {}), man3, {"s3": 2}, {})
        self.assertEqual(iss3, [])

        # Cross-block wrapped h1 on page 2 (two separate insert_text calls) still locates h1 top
        doc4 = fitz.open()
        self.addCleanup(_close_doc, doc4)
        doc4.new_page(width=W_PT, height=H_PT)
        doc4.new_page(width=W_PT, height=H_PT)
        doc4[0].insert_text((60, 220), "第四章", fontsize=body_sz, fontname="china-s")
        doc4[1].insert_text((60, 150), "标题丁第一部分", fontsize=20, fontname="china-s")
        doc4[1].insert_text((60, 185), "与第二部分", fontsize=20, fontname="china-s")
        man4 = {"sections": [{"id": "s4", "role": "chapter", "title": "标题丁第一部分与第二部分",
                              "number": "第四章", "kicker": ""}], "headings": []}
        iss4 = checks_pdf._chapter_header_split_issues(
            checks_pdf._PageIndex(doc4, tok, {}), man4, {"s4": 2}, {})
        self.assertEqual([(x["code"], x["severity"]) for x in iss4], [("chapter_header_split", "error")], iss4)

    def test_2_heading_text_missing_not_masked_by_header_and_handles_wraps(self) -> None:
        tok = default_tok()
        body_sz = float(tok["typography"]["body"]["size"])
        geom = postprocess.chrome_geometry(tok, H_PT)
        man = {"sections": [{"id": "s1", "role": "chapter", "title": "现状与问题"}],
               "headings": [{"id": "h-1", "section": "s1", "text": "现状与问题", "level": 1}]}

        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        page = doc.new_page(width=W_PT, height=H_PT)
        page.insert_text((60, geom["header_y"]), "现状与问题", fontsize=float(tok["running"]["size"]), fontname="china-s")
        page.insert_text((60, 200), "这里是正文段落，包含与标题不同的具体内容描述文字。", fontsize=body_sz, fontname="china-s")
        hm1 = checks_pdf._heading_missing_issues(checks_pdf._PageIndex(doc, tok, {}), man, {"h-1": 1, "s1": 1}, tok)
        self.assertEqual([(x["code"], x["severity"]) for x in hm1], [("heading_text_missing", "error")], hm1)

        # Each line emitted as its own PDF block (real Chromium print output for wrapped headings)
        doc2 = fitz.open()
        self.addCleanup(_close_doc, doc2)
        q1 = doc2.new_page(width=W_PT, height=H_PT)
        q1.insert_text((60, 110), "现状与问", fontsize=14, fontname="china-s")
        q1.insert_text((60, 134), "题", fontsize=14, fontname="china-s")
        q1.insert_text((60, 250), "后续正文内容保持正常段落字号便于中位数估计稳定可靠。", fontsize=body_sz, fontname="china-s")
        hm2 = checks_pdf._heading_missing_issues(checks_pdf._PageIndex(doc2, tok, {}), man, {"h-1": 1, "s1": 1}, tok)
        self.assertEqual(hm2, [])

        # Single-block wrapped textbox variant stays compatible too
        doc3 = fitz.open()
        self.addCleanup(_close_doc, doc3)
        q3 = doc3.new_page(width=W_PT, height=H_PT)
        q3.insert_textbox(fitz.Rect(60, 100, 140, 160), "现状与问\n题", fontsize=14, fontname="china-s")
        q3.insert_text((60, 250), "后续正文内容保持正常段落字号便于中位数估计稳定可靠。", fontsize=body_sz, fontname="china-s")
        hm3 = checks_pdf._heading_missing_issues(checks_pdf._PageIndex(doc3, tok, {}), man, {"h-1": 1, "s1": 1}, tok)
        self.assertEqual(hm3, [])

    def _run_block_issues(
        self, html: str, pages: list[list[tuple[float, float, str, int]]],
        page_map: dict[str, int] | None = None, sections: list[dict[str, Any]] | None = None,
    ) -> list[tuple[str, str]]:
        root = self.tmp / f"blk-{len(list(self.tmp.glob('blk-*')))}"
        root.mkdir(parents=True)
        (root / "document.html").write_text(f"<!doctype html><html><body>{html}</body></html>",
                                            encoding="utf-8", newline="\n")
        tok = default_tok()
        doc = fitz.open()
        for ops in pages:
            page = doc.new_page(width=595, height=842)
            for x, y, text, rot in ops:
                page.insert_text((x, y), text, fontsize=11, fontname="china-s", rotate=rot)
        pdf_path = root / "draft.pdf"
        doc.save(str(pdf_path))
        doc.close()
        with fitz.open(str(pdf_path)) as saved:
            page_text = [checks_pdf._normalize(p.get_text()) for p in saved]
            got = checks_pdf._block_issues(saved, page_text, root / "document.html",
                                          page_map=page_map, sections=sections, tokens=tok)
        return [(g["code"], g["severity"]) for g in got]

    def test_3_table_header_bounds_cross_row_and_unreliable_warning(self) -> None:
        g1_html = (
            '<section data-pdfm-section="1"><h1>目录</h1><p>类别 数量 第一类 10</p><p>第二类 20</p></section>'
            '<section data-pdfm-section="2"><table class="table"><thead><tr><th>类别</th><th>数量</th></tr></thead>'
            '<tbody><tr><td>第一类</td><td>10</td></tr><tr><td>第二类</td><td>20</td></tr></tbody></table></section>'
        )
        g1_pages = [
            [(60, 100, "目录", 0), (60, 124, "类别 数量", 0), (60, 148, "第一类 10", 0), (60, 172, "第二类 20", 0)],
            [(60, 100, "正文过渡页与表格无关的内容填充行", 0)],
            [(60, 100, "类别", 0), (200, 100, "数量", 0), (60, 122, "第一类", 0), (200, 122, "10", 0)],
            [(60, 100, "第二类", 0), (200, 100, "20", 0)],
        ]
        self.assertEqual(self._run_block_issues(g1_html, g1_pages), [])
        bounded = self._run_block_issues(
            g1_html, g1_pages, page_map={"sec-a": 1, "sec-b": 3}, sections=[{"id": "sec-a"}, {"id": "sec-b"}])
        self.assertEqual(bounded, [("table_header_not_repeated", "error")])

        g2_html = (
            '<table class="table"><thead><tr><th scope="col">类别</th><th scope="col">数量</th></tr></thead>'
            '<tbody><tr><td>第一类</td><td>10</td></tr><tr><td>第二类</td><td>20</td></tr>'
            '<tr><td>第三类</td><td>30</td></tr></tbody></table>'
        )
        cross_pages = [
            [(60, 100, "类别", 0), (200, 100, "数量", 0), (60, 122, "第一类", 0), (200, 122, "10", 0),
             (60, 144, "第二类", 0), (200, 144, "20", 0)],
            [(60, 520, "类别", 0), (60, 700, "数量", 0), (60, 120, "第三类", 0), (200, 120, "30", 0)],
        ]
        self.assertEqual(self._run_block_issues(g2_html, cross_pages),
                         [("table_header_not_repeated", "error")])

        rotated_pages = [
            [(200, 600, "类别 数量", 90), (260, 600, "第一类 10", 90), (320, 600, "第二类 20", 90)],
            [(260, 600, "第三类 30", 90)],
        ]
        self.assertEqual(self._run_block_issues(g2_html, rotated_pages),
                         [("table_header_not_repeated", "warning")])

    def test_4_real_image_dpi_uses_transform_modulus_and_bleed_scope(self) -> None:
        tok = default_tok()
        img830 = self.tmp / "stock830.png"
        img400 = self.tmp / "lowres400.png"
        img1000 = self.tmp / "wide1000.png"
        Image.new("RGB", (830, 1200), (40, 40, 40)).save(img830)
        Image.new("RGB", (400, 600), (90, 20, 20)).save(img400)
        Image.new("RGB", (1000, 400), (10, 60, 120)).save(img1000)

        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        for _ in range(4):
            doc.new_page(width=W_PT, height=H_PT)
        doc[0].insert_image(fitz.Rect(66, 80, 66 + 462.21, 80 + 462.21 * 1200 / 830), filename=str(img830))
        doc[1].insert_image(fitz.Rect(50, 80, 50 + 462.21, 80 + 462.21 * 600 / 400), filename=str(img400))
        doc[2].insert_image(fitz.Rect(80, 120, 80 + 200, 120 + 150), filename=str(img830))
        # Page 4: 1000x400 px image drawn at 500x200pt then rotated 90 deg via cm:
        # bbox becomes 200pt wide x 500pt high, but transform modulus stays 500pt x 200pt.
        doc[3].insert_image(fitz.Rect(50, 100, 550, 300), filename=str(img1000))
        conts = doc[3].get_contents()
        streams = [(xref, doc.xref_stream(xref)) for xref in conts]
        for pos, (xref, stream) in enumerate(streams):
            prefix = b"q 0 1 -1 0 -400 0 cm\n" if pos == 0 else b""
            suffix = b"\nQ\n" if pos == len(streams) - 1 else b""
            doc.update_stream(xref, prefix + stream + suffix)

        saved_path = self.tmp / "dpi-four-pages.pdf"
        doc.save(str(saved_path))
        doc.close()
        with fitz.open(str(saved_path)) as reopened:
            info4 = reopened[3].get_image_info(xrefs=True)[0]
            tr = info4["transform"]
            mod_w = (float(tr[0]) ** 2 + float(tr[1]) ** 2) ** 0.5
            self.assertAlmostEqual(mod_w, 500.0, delta=1.0)
            self.assertAlmostEqual(float(info4["bbox"][2] - info4["bbox"][0]), 200.0, delta=1.0)

            sop = {
                1: {"id": "c1", "role": "cover"}, 2: {"id": "c2", "role": "cover"},
                3: {"id": "ch", "role": "chapter"}, 4: {"id": "c4", "role": "cover"},
            }
            issues = checks_pdf._image_dpi_issues(reopened, sop, tok, W_PT, H_PT, {})
        by_sec = {(i.get("section"), i["code"]): i["severity"] for i in issues}
        self.assertEqual(len(issues), 3, issues)
        self.assertEqual(by_sec.get(("c1", "image_resolution_warning")), "warning")
        self.assertEqual(by_sec.get(("c2", "image_low_resolution")), "error")
        # Modulus math gives 1000px/(500pt/72) = 144 dpi (warning); bbox width math would claim 360 dpi.
        self.assertEqual(by_sec.get(("c4", "image_resolution_warning")), "warning")
        self.assertFalse(any(i.get("section") == "ch" for i in issues), issues)

    def test_5_blank_near_empty_image_only_and_plate_exemptions_ignore_watermark(self) -> None:
        tok = default_tok()
        body_sz = float(tok["typography"]["body"]["size"])
        geom = postprocess.chrome_geometry(tok, H_PT)
        rsize = float(tok["running"]["size"])
        sections = [
            {"id": "s1", "role": "chapter", "title": "空白验证章", "number": "", "kicker": ""},
            {"id": "s2", "role": "chapter", "title": "章号页验证", "number": "第二章", "kicker": ""},
            {"id": "s3", "role": "chapter", "title": "普通截图", "number": "第三章", "kicker": ""},
            {"id": "s4", "role": "chapter", "title": "图版展示", "number": "第四章", "kicker": ""},
            {"id": "s5", "role": "fullbleed", "title": "满版海报", "number": "", "kicker": ""},
        ]
        manifest = {"sections": sections, "headings": []}
        html = (
            '<section data-pdfm-section="1"><h1>空白验证章</h1></section>'
            '<section data-pdfm-section="2"><h1>章号页验证</h1></section>'
            '<section data-pdfm-section="3"><figure class="figure"><img src="../assets/x.png" alt="截图"></figure></section>'
            '<section data-pdfm-section="4"><figure class="figure plate"><img src="../assets/x.png" alt="图版"></figure></section>'
            '<section data-pdfm-section="5"></section>'
        )
        html_path = self.tmp / "content.html"
        html_path.write_text(f"<!doctype html><html><body>{html}</body></html>", encoding="utf-8", newline="\n")
        img_path = self.tmp / "shot.png"
        Image.new("RGB", (700, 1000), (30, 60, 90)).save(img_path)

        doc = fitz.open()
        self.addCleanup(_close_doc, doc)
        for n in range(1, 6):
            doc.new_page(width=W_PT, height=H_PT)
            page = doc[n - 1]
            sec = sections[n - 1]
            eff = tokens_module.effective_margins_mm(tok, n, sec["role"])
            left, right = eff["left"] * MM, W_PT - eff["right"] * MM
            top, bottom = eff["top"] * MM, H_PT - eff["bottom"] * MM
            if sec["role"] != "fullbleed":
                page.insert_text((60, geom["header_y"]), "运行页眉文字", fontsize=rsize, fontname="china-s")
                page.insert_text((280, geom["footer_y"]), str(n), fontsize=rsize, fontname="china-s")
                page.draw_line((left, geom["header_rule_y"]), (right, geom["header_rule_y"]), width=0.4)
                page.draw_line((left, geom["footer_rule_y"]), (right, geom["footer_rule_y"]), width=0.4)
                page.draw_rect(fitz.Rect(left, top, right, bottom), color=None, fill=(1, 1, 1))
            if n == 2:
                page.insert_text((left, top + 30), "第二章", fontsize=body_sz, fontname="china-s")
            elif n in (3, 4):
                cb_w, cb_h = right - left, bottom - top
                page.insert_image(fitz.Rect(left, top, left + cb_w * 0.96, top + cb_h * 0.96),
                                  filename=str(img_path), keep_proportion=False)
                page.insert_text((left + 10, top + 20), sec["title"], fontsize=body_sz, fontname="china-s")
            elif n == 5:
                page.insert_image(fitz.Rect(left, top, right, bottom), filename=str(img_path), keep_proportion=False)
                page.insert_text((left + 10, top + 40), "满版海报", fontsize=body_sz, fontname="china-s")

        def run_content(render: dict[str, Any]) -> list[tuple[str, str, Any]]:
            idx = checks_pdf._PageIndex(doc, tok, render)
            page_secs = {n: [sections[n - 1]] for n in range(1, 6)}
            got = checks_pdf._page_content_issues(doc, manifest, tok, render, html_path, idx, page_secs)
            return sorted((g["code"], g["severity"], g.get("section")) for g in got)

        plain = run_content({})
        detail = postprocess._draw_watermark(doc, "内部审阅", self.tmp / "theme")
        marked = run_content({"postprocess": {"watermark": "内部审阅", "watermark_detail": detail}})
        self.assertEqual(plain, marked, (plain, marked))

        pairs = {(c, s) for c, s, _ in plain}
        self.assertEqual(pairs, {
            ("blank_page", "error"),
            ("near_empty_page", "error"),
            ("image_only_page", "error"),
        }, plain)
        by_code = {c: sec_id for c, _, sec_id in plain}
        self.assertEqual(by_code["blank_page"], "s1")
        self.assertEqual(by_code["near_empty_page"], "s2")
        self.assertEqual(by_code["image_only_page"], "s3")


class Wave4DomContrastAndSeverityTests(TmpTestCase):
    """Domain-3 DOM contracts: exact compositing, contrast_uncertain, SVG text, overlap severity."""

    def _probe(self, body: str, svg_xml: dict[str, str] | None = None, extra_files: dict[str, str] | None = None) -> list[dict[str, Any]]:
        doc_root = self.tmp / f"dom-{len(list(self.tmp.glob('dom-*')))}"
        doc_root.mkdir(parents=True)
        for rel, text in (extra_files or {}).items():
            target = doc_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        for src in (svg_xml or {}):
            target = doc_root / src
            if not target.is_file() and src in svg_xml:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(svg_xml[src], encoding="utf-8", newline="\n")
        html_path = doc_root / "document.html"
        html_path.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            "body{margin:0;background:#ffffff;color:#222222}"
            ".section-body{font-family:Arial,sans-serif;font-size:14px;line-height:24px;width:600px}"
            "p{margin:0 0 16px}.note{font-size:8.5pt}"
            "</style></head><body><main class='document'><section data-pdfm-section='1' data-role='chapter'>"
            f"<div class='section-body'>{body}</div></section></main></body></html>",
            encoding="utf-8", newline="\n",
        )
        cfg = {"minDpi": 150, "pageContentPx": 900, "svgImgXml": svg_xml or {}}
        with open_page(html_path, print_media=True, viewport={"width": 640, "height": 900}) as (page, _spec):
            raw = page.evaluate(checks_dom.PROBE_JS, cfg)
        return checks_dom._records(raw, {1: {"id": "sec-1", "role": "chapter"}})

    def test_1_contrast_svg_text_clip_and_small_text_rules(self) -> None:
        bad_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="120" viewBox="0 0 300 120">'
            '<rect x="0" y="0" width="300" height="120" fill="#ffffff"/>'
            '<text x="330" y="60" font-size="14" fill="#222222">RightOverflowTextSample</text>'
            "</svg>"
        )
        body = (
            '<p style="color:#ffffff;background-color:rgba(20,23,28,0.9)">White text on dark card background stays legible.</p>'
            '<p style="color:#767676;opacity:0.75">Muted paragraph with opacity on white background.</p>'
            '<div style="color:#ffffff;background-image:linear-gradient(90deg,#000000,#ffffff);padding:8px">Gradient low text</div>'
            '<div style="color:#ffffff;background-image:linear-gradient(90deg,#111111,#333333);padding:8px">Gradient high text</div>'
            '<p class="note">脚注说明文字 <sub>下标</sub> 与正文。</p>'
            '<svg viewBox="0 0 200 60" width="200" height="60"><text x="-30" y="30" font-size="14" fill="#222222">ClippedLeftSvgLabel</text></svg>'
            '<svg viewBox="0 0 960 540" width="200" height="112"><text x="30" y="60" font-size="11.3" fill="#222222">ScaledInlineSvgTinyLabel</text></svg>'
            '<svg viewBox="0 0 200 80" width="200" height="80"><rect x="0" y="0" width="200" height="80" fill="#ffffff"/>'
            '<text x="20" y="40" font-size="16" fill="#ffffff">WhiteOnWhiteSvgText</text></svg>'
            '<img src="assets/badview.svg" width="300" height="120">'
        )
        issues = self._probe(body, {"assets/badview.svg": bad_svg})

        lows = [i for i in issues if i["code"] == "low_contrast"]
        self.assertEqual(len(lows), 2, issues)
        self.assertTrue(all(i["severity"] == "error" for i in lows))
        low_values = sorted(float(m.group(1)) for i in lows
                            for m in [re.search(r"Contrast ratio ([0-9.]+)", i["message"])] if m)
        self.assertAlmostEqual(low_values[0], 1.0, delta=0.05)
        self.assertAlmostEqual(low_values[1], 2.88, delta=0.05)

        uncertain = [i for i in issues if i["code"] == "contrast_uncertain"]
        self.assertEqual(len(uncertain), 1, issues)
        self.assertEqual(uncertain[0]["severity"], "warning")

        small = [i for i in issues if i["code"] == "font_too_small"]
        self.assertEqual(len(small), 1, small)
        self.assertEqual(small[0]["severity"], "error")
        m_small = re.search(r"renders at ([0-9.]+)pt", small[0]["message"])
        self.assertIsNotNone(m_small, small[0]["message"])
        self.assertLess(float(m_small.group(1)), 6.0)

        clipped = [i for i in issues if i["code"] == "text_clipped"]
        self.assertEqual(len(clipped), 1, clipped)
        self.assertEqual(clipped[0]["severity"], "error")
        self.assertFalse([i for i in issues if i["code"] == "overflow_x"], issues)

        svg_warn = [i for i in issues if i["code"] == "svg_text_outside_viewbox"]
        self.assertEqual(len(svg_warn), 1, issues)
        self.assertEqual(svg_warn[0]["severity"], "warning")
        self.assertFalse([i for i in issues if i["code"] == "image_broken"], issues)

    def test_2_absolute_overlap_warns_while_flow_overlap_errors(self) -> None:
        abs_body = (
            '<div style="position:relative;height:140px">'
            '<p style="position:absolute;left:0;top:0;margin:0;width:240px">第一段绝对定位文字用于重叠检查甲。</p>'
            '<p style="position:absolute;left:20px;top:4px;margin:0;width:240px">第二段绝对定位文字用于重叠检查乙。</p>'
            "</div>"
        )
        abs_issues = [i for i in self._probe(abs_body) if i["code"] == "text_overlap"]
        self.assertTrue(abs_issues, abs_issues)
        self.assertTrue(all(i["severity"] == "warning" for i in abs_issues), abs_issues)

        flow_body = (
            '<div><p style="margin:0">正常文档流段落用于建立第一行文本框位置。</p>'
            '<p style="position:relative;margin-top:-36px">负边距文档流段落真实压在前一段文字上方。</p></div>'
        )
        flow_issues = [i for i in self._probe(flow_body) if i["code"] == "text_overlap"]
        self.assertTrue(flow_issues, flow_issues)
        self.assertTrue(all(i["severity"] == "error" for i in flow_issues), flow_issues)


class Wave4TokenContrastTests(TmpTestCase):
    """Semantic token contrast pair on_accent/accent validation and hex-order guard."""

    def test_1_on_accent_pair_rejected_and_builtin_palettes_pass(self) -> None:
        bad = tokens_module.with_derived(tokens_module.default_tokens())
        bad["color"]["on_accent"] = "#ffffff"
        bad["color"]["accent"] = "#dddddd"
        with self.assertRaises(PdfmError) as ctx:
            tokens_module.validate(bad)
        self.assertEqual(ctx.exception.code, "theme_invalid")

        not_hex = tokens_module.with_derived(tokens_module.default_tokens())
        not_hex["color"]["on_accent"] = "blue"
        with self.assertRaises(PdfmError) as ctx_hex:
            tokens_module.validate(not_hex)
        self.assertEqual(ctx_hex.exception.code, "theme_invalid")
        self.assertIn("#RRGGBB", ctx_hex.exception.message)

        checked_styles = 0
        for sdir in sorted(STYLES.iterdir()):
            if not (sdir / "style.json").is_file():
                continue
            proj = project_mod.init(sdir.name, mode="quick", page_format="A4",
                                    directory=str(self.tmp / f"s-{sdir.name}"), language="zh-CN")
            template_tool.apply_layers(proj, {"style": sdir}, False)
            theme_module.ensure(proj.theme)
            tokens_module.validate(tokens_module.load(proj.theme))
            checked_styles += 1
        self.assertGreaterEqual(checked_styles, 6)

        checked_brands = 0
        for bdir in sorted(BRANDS.iterdir()):
            if not (bdir / "brand.json").is_file():
                continue
            proj = project_mod.init(bdir.name, mode="quick", page_format="A4",
                                    directory=str(self.tmp / f"b-{bdir.name}"), language="zh-CN")
            template_tool.apply_layers(proj, {"brand": bdir}, False)
            theme_module.ensure(proj.theme)
            tokens_module.validate(tokens_module.load(proj.theme))
            checked_brands += 1
        self.assertGreaterEqual(checked_brands, 3)


if __name__ == "__main__":
    unittest.main()
