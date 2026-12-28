# -*- coding: utf-8 -*-
"""Regression tests for Wave-3 aesthetic fixes (page physics, labels, running chrome, bookmarks, watermark, template layers).

Run from the repository root:
    python -B -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_style_wave3.py" -v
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
from typing import Any
from unittest import mock

import fitz

SCRIPTS = Path(__file__).resolve().parent.parent
SKILL_DIR = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import template_tool  # noqa: E402
from pdfm import builder, checks_pdf, checks_static, pagemap, pipeline, postprocess  # noqa: E402
from pdfm import project as project_mod  # noqa: E402
from pdfm import tokens as tokens_module  # noqa: E402
from pdfm import theme as theme_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

TEMPLATES = SKILL_DIR / "templates"
STYLES = TEMPLATES / "styles"
BRANDS = TEMPLATES / "brands"
DECKS = TEMPLATES / "decks"
LAYOUTS = TEMPLATES / "layouts"

MM_TO_PT = 72 / 25.4
FILLER = ("这一段用于填充正文，验证物理分页、页码体制与页眉页脚归属在连续排版下的真实表现。"
          "横线与正文版心保持严格对齐，书签落点指向对应标题首行。\n\n")


def make_project(
    parent: Path,
    name: str,
    content: dict[str, str],
    *,
    style: str | None = "standard",
    brand: str | None = None,
    title: str = "第三波分页与导航验证",
) -> project_mod.Project:
    proj = project_mod.init(name, mode="quick", page_format="A4", directory=parent, language="zh-CN")
    proj.data["document"]["title"] = title
    proj.save()
    roots: dict[str, Path] = {}
    if style is not None:
        roots["style"] = STYLES / style
    if brand is not None:
        roots["brand"] = BRANDS / brand
    if roots:
        template_tool.apply_layers(proj, roots, False)
    theme_module.ensure(proj.theme)
    for old in proj.content.glob("*.md"):
        old.unlink()
    for fname, text in content.items():
        (proj.content / fname).write_text(text, encoding="utf-8")
    return project_mod.load(proj.root)


def patch_theme(proj: project_mod.Project, **updates: Any) -> project_mod.Project:
    path = proj.theme / "theme.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for section_key, section_updates in updates.items():
        data.setdefault(section_key, {}).update(section_updates)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return project_mod.load(proj.root)


def run_cli_json(*args: Any, timeout: int = 180) -> tuple[int, dict[str, Any], str]:
    cmd = [sys.executable, "-B", *[str(a) for a in args]]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tempfile.gettempdir(), env=env, timeout=timeout,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload, proc.stderr


def header_footer_spans(page: fitz.Page, tokens: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    geom = postprocess.chrome_geometry(tokens, page.rect.height)
    size = float(tokens["running"]["size"])
    header: list[dict[str, Any]] = []
    footer: list[dict[str, Any]] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines") or []:
            direction = line.get("dir") or (1.0, 0.0)
            if float(direction[0]) < 0.99 or abs(float(direction[1])) > 0.01:
                continue
            for span in line.get("spans") or []:
                if not str(span.get("text") or "").strip() or abs(float(span.get("size", 0)) - size) > 0.5:
                    continue
                oy = float(span["origin"][1])
                if abs(oy - geom["header_y"]) <= 1.0:
                    header.append(span)
                elif abs(oy - geom["footer_y"]) <= 1.0:
                    footer.append(span)
    return header, footer


def chrome_horizontal_lines(page: fitz.Page, tokens: dict[str, Any]) -> list[tuple[float, float, float]]:
    geom = postprocess.chrome_geometry(tokens, page.rect.height)
    out: list[tuple[float, float, float]] = []
    for drawing in page.get_drawings():
        r = drawing["rect"]
        if r.width < 100 or r.height > 2.0:
            continue
        cy = (r.y0 + r.y1) / 2.0
        if abs(cy - geom["header_rule_y"]) <= 2.0 or abs(cy - geom["footer_rule_y"]) <= 2.0:
            out.append((r.x0, r.x1, cy))
    return out


class LabelRegimeAndNumsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tokens = tokens_module.with_derived(tokens_module.default_tokens())

    def test_label_none_counts_but_hides_and_inherit_resumes(self) -> None:
        sections = [
            {"id": "s1", "role": "chapter", "label": "inherit"},
            {"id": "s2", "role": "chapter", "label": "inherit"},
            {"id": "s3", "role": "chapter", "label": "none"},
            {"id": "s4", "role": "chapter", "label": "none"},
            {"id": "s5", "role": "chapter", "label": "inherit"},
            {"id": "s6", "role": "chapter", "label": "inherit"},
        ]
        page_map = {"s1": 1, "s2": 2, "s3": 3, "s4": 4, "s5": 5, "s6": 6}
        regimes = pagemap.label_regimes(sections, self.tokens)
        self.assertEqual(regimes[1]["key"], regimes[2]["key"])
        self.assertEqual(regimes[2]["key"], regimes[4]["key"])
        self.assertEqual(regimes[2]["style"], "none")
        labels = pagemap.page_labels(sections, self.tokens, page_map, 6)
        self.assertEqual(labels, ["1", "2", "", "", "5", "6"])

    def test_nums_ranges_unique_startpage_and_exact_get_label(self) -> None:
        sections = [
            {"id": "a", "role": "frontmatter", "label": "roman"},
            {"id": "b", "role": "chapter", "label": "decimal"},
            {"id": "c", "role": "chapter", "label": "none"},
            {"id": "d", "role": "chapter", "label": "decimal"},
            {"id": "e", "role": "chapter", "label": "none"},
        ]
        # b and c share page 4; ranges must never duplicate startpage 3.
        page_map = {"a": 1, "b": 3, "c": 4, "d": 6, "e": 9}
        ranges = pagemap.pymupdf_label_ranges(sections, self.tokens, page_map)
        starts = [r["startpage"] for r in ranges]
        self.assertEqual(starts[0], 0)
        self.assertEqual(starts, sorted(set(starts)))
        self.assertTrue(all(r.get("style") != "None" and r.get("style") is not None for r in ranges))
        self.assertTrue(all(r["style"] == "" for r in ranges if not r.get("style")))
        expected = pagemap.page_labels(sections, self.tokens, page_map, 11)

        doc = fitz.open()
        for _ in range(11):
            doc.new_page(width=595.28, height=841.89)
        doc.set_page_labels(ranges)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "labels.pdf"
            doc.save(str(out), garbage=4, deflate=True, clean=True)
            doc.close()
            with fitz.open(out) as saved:
                self.assertEqual([saved[i].get_label() for i in range(saved.page_count)], expected)
                kind, val = saved.xref_get_key(saved.pdf_catalog(), "PageLabels")
                raw_obj = saved.xref_object(int(val.split()[0])) if kind == "xref" else val
                self.assertNotIn("/None", raw_obj)
                self.assertIn("<<>>", raw_obj)

    def test_token_style_none_uses_clean_pdf_label_dict(self) -> None:
        tokens = copy_tokens_with_page_labels(self.tokens, [{"role": "chapter", "style": "none"}])
        sections = [{"id": "c1", "role": "chapter", "label": "inherit"}]
        ranges = pagemap.pymupdf_label_ranges(sections, tokens, {"c1": 1}, page_count=2)
        self.assertTrue(ranges)
        for r in ranges:
            self.assertEqual(r["style"], "")

    def test_explicit_roman_and_decimal_still_restart(self) -> None:
        sections = [
            {"id": "a", "role": "chapter", "label": "decimal"},
            {"id": "b", "role": "chapter", "label": "roman"},
            {"id": "c", "role": "chapter", "label": "roman"},
            {"id": "d", "role": "chapter", "label": "decimal"},
        ]
        labels = pagemap.page_labels(sections, self.tokens, {"a": 1, "b": 2, "c": 3, "d": 4}, 4)
        self.assertEqual(labels, ["1", "i", "ii", "1"])
        # On a role without a page_labels token rule, inherit continues the active regime;
        # on a role with a rule (chapter), inherit returns to that rule's regime.
        mixed = [
            {"id": "m1", "role": "chapter", "label": "roman"},
            {"id": "m2", "role": "no_such_rule_role", "label": "inherit"},
            {"id": "m3", "role": "chapter", "label": "inherit"},
        ]
        mixed_labels = pagemap.page_labels(mixed, self.tokens, {"m1": 1, "m2": 2, "m3": 3}, 3)
        self.assertEqual(mixed_labels, ["i", "ii", "1"])

    def test_odd_blank_helpers_forward_only_and_exact_recovery(self) -> None:
        sections = [
            {"id": "s1", "break": "page"},
            {"id": "s2", "break": "odd"},
            {"id": "s3", "break": "odd"},
            {"id": "s4", "break": "odd"},
        ]
        base = {"s1": 1, "s2": 2, "s3": 3, "s4": 4}
        blanks = pagemap.odd_blank_sections(sections, base)
        # s2 base 2 -> insert at 2 -> lands 3; s3 base 3+1=4 -> insert -> lands 5; s4 base 4+2=6 -> insert -> lands 7.
        self.assertEqual(blanks, ["s2", "s3", "s4"])
        current = {"s1": 1, "s2": 3, "s3": 5, "s4": 7}
        self.assertEqual(pagemap.recover_base_starts(sections, current, blanks), base)
        self.assertEqual(pagemap.odd_blank_sections(sections, pagemap.recover_base_starts(sections, current, blanks)), blanks)


def copy_tokens_with_page_labels(tokens: dict[str, Any], page_labels: list[dict[str, Any]]) -> dict[str, Any]:
    cloned = json.loads(json.dumps(tokens))
    cloned["page_labels"] = page_labels
    return cloned


class FillAndChromeGeometryTests(unittest.TestCase):
    def test_fill_segment_dropping_and_dash_handling(self) -> None:
        fill = postprocess._fill
        self.assertEqual(fill("第 {page_label} 页", {}, {}, ""), "")
        self.assertEqual(fill("第 {page_label} 页", {}, {}, "5"), "第 5 页")
        self.assertEqual(fill("{section.number} – {section.title}", {}, {"number": "", "title": "概述"}, ""), "概述")
        self.assertEqual(fill("{section.number} – {section.title}", {}, {"number": "", "title": ""}, ""), "")
        self.assertEqual(fill("{section.number} — {section.title}", {}, {"number": "1", "title": ""}, ""), "1")
        self.assertEqual(
            fill("{document.version} | 内部评审 · {section.title}", {"version": ""}, {"title": ""}, ""),
            "内部评审",
        )
        self.assertEqual(
            fill("{document.version} | 内部评审 · {section.title}", {"version": "v2.0"}, {"title": ""}, ""),
            "v2.0 | 内部评审",
        )
        self.assertEqual(
            fill("© Northwind Labs · {document.confidentiality}", {"confidentiality": ""}, {}, ""),
            "© Northwind Labs",
        )
        self.assertEqual(fill("ISO 9001-2015 · {section.title}", {}, {"title": ""}, ""), "ISO 9001-2015")
        self.assertEqual(fill("{section.title}", {}, {"title": "甲 · 乙"}, ""), "甲 · 乙")
        self.assertEqual(fill("{page_label}", {}, {}, ""), "")

    def test_effective_margins_gutter_alignment(self) -> None:
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        tokens["page"]["margin"] = {"top": 20, "right": 16, "bottom": 20, "left": 16}
        tokens["page"]["gutter"] = 6
        odd = tokens_module.effective_margins_mm(tokens, 3)
        even = tokens_module.effective_margins_mm(tokens, 2)
        self.assertEqual((odd["left"], odd["right"]), (22.0, 16.0))
        self.assertEqual((even["left"], even["right"]), (16.0, 22.0))
        cover = tokens_module.effective_margins_mm(tokens, 1, "cover")
        self.assertEqual((cover["left"], cover["right"]), (0.0, 0.0))
        css = tokens_module.page_css(tokens)
        self.assertIn("@page :left { margin-left: 16mm; margin-right: 22mm; }", css)
        self.assertIn("@page :right { margin-left: 22mm; margin-right: 16mm; }", css)

    def test_chrome_geometry_rules_hug_baselines_and_stay_on_sheet(self) -> None:
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        h = 841.89
        geom = postprocess.chrome_geometry(tokens, h)
        self.assertAlmostEqual(geom["header_y"], tokens["page"]["margin"]["top"] * MM_TO_PT / 2, places=3)
        self.assertAlmostEqual(geom["footer_y"], h - tokens["page"]["margin"]["bottom"] * MM_TO_PT / 2, places=3)
        self.assertTrue(0 < geom["header_y"] < geom["header_rule_y"] < 62)
        self.assertTrue(h - 60 < geom["footer_rule_y"] < geom["footer_y"] < h)
        tokens["page"]["margin"]["top"] = 0
        tokens["page"]["margin"]["bottom"] = 0
        clamped = postprocess.chrome_geometry(tokens, h)
        self.assertGreater(clamped["header_y"], 6)
        self.assertGreater(clamped["header_rule_y"], clamped["header_y"])
        self.assertLess(clamped["header_rule_y"], h)
        self.assertLess(clamped["footer_rule_y"], clamped["footer_y"])
        self.assertLess(clamped["footer_y"], h - 2)


class OutlineLevelAndDestinationTests(unittest.TestCase):
    def test_outline_entries_normalize_levels_and_keep_three_columns(self) -> None:
        headings = [
            {"id": "h1", "level": 1, "title": "一", "role": "chapter"},
            {"id": "h2", "level": 3, "title": "三跳", "role": "chapter"},
            {"id": "h3", "level": 4, "title": "四跳", "role": "chapter"},
            {"id": "h4", "level": 2, "title": "二", "role": "chapter"},
            {"id": "h5", "level": 5, "title": "五", "role": "chapter"},
        ]
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        tokens["outline"]["depth"] = 5
        rows = pagemap.outline_entries(headings, tokens, {"h1": 2, "h2": 2, "h3": 2, "h4": 3, "h5": 3})
        self.assertEqual([r[0] for r in rows], [1, 2, 3, 2, 3])
        self.assertTrue(all(len(r) == 3 for r in rows))

    def test_precise_outline_and_finalize_land_on_distinct_heading_lines(self) -> None:
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        top_pt = tokens["page"]["margin"]["top"] * MM_TO_PT
        src = fitz.open()
        page = src.new_page(width=595.28, height=841.89)
        page.insert_text((60, top_pt + 30), "Duplicate Section Heading", fontsize=16)
        page.insert_text((60, top_pt + 130), "Duplicate Section Heading", fontsize=16)
        page.insert_text((60, top_pt + 230), "Another Distinct Heading", fontsize=16)
        with tempfile.TemporaryDirectory() as tmp:
            raw_path = Path(tmp) / "raw.pdf"
            out_path = Path(tmp) / "draft.pdf"
            src.save(str(raw_path))
            src.close()
            ohead = [
                {"id": "h1", "text": "Duplicate Section Heading", "role": "chapter"},
                {"id": "h2", "text": "Duplicate Section Heading", "role": "chapter"},
                {"id": "h3", "text": "Another Distinct Heading", "role": "chapter"},
                {"id": "h4", "text": "Missing Heading Text", "role": "chapter"},
            ]
            orows = [[1, "Duplicate Section Heading", 1], [3, "Duplicate Section Heading", 1],
                     [2, "Another Distinct Heading", 1], [2, "Missing Heading Text", 1]]
            orows_norm = pagemap.normalize_outline_levels([r[0] for r in orows])
            rows3 = [[lv, r[1], r[2]] for lv, r in zip(orows_norm, orows)]
            dest_rows, fallback = postprocess.precise_outline(raw_path, ohead, rows3, {}, tokens)
            self.assertEqual(fallback, [3])
            receipt = postprocess.finalize(
                raw_path, out_path, outline=dest_rows, label_ranges=[], ranges=[],
                tokens=tokens, document={"title": "T", "language": "zh-CN"}, labels=[""],
                theme_dir=Path(tmp), language="zh-CN",
            )
            self.assertEqual(receipt["outline_entries"], 4)
            with fitz.open(out_path) as saved:
                toc_full = saved.get_toc(simple=False)
                self.assertEqual(saved.get_toc(), rows3)
                y_values = [round(float(r[3]["to"].y), 1) for r in toc_full[:3]]
                self.assertEqual(len(set(y_values)), 3)
                # Sort by y: heading 1 at top_pt+30-16 (bbox y0), heading 2 lower, heading 3 lowest.
                self.assertTrue(y_values[0] < y_values[1] < y_values[2])
                lines = [l for b in saved[0].get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]]
                line_y0s = sorted(round(float(l["bbox"][1]), 1) for l in lines)
                self.assertTrue(all(round(yv, 1) in line_y0s or any(abs(yv - ly) < 1.0 for ly in line_y0s)
                                    for yv in y_values[:3]))

    def test_finalize_wraps_invalid_outline_valueerror_as_pdfmerror(self) -> None:
        tokens = tokens_module.with_derived(tokens_module.default_tokens())
        with tempfile.TemporaryDirectory() as tmp:
            src = fitz.open()
            src.new_page(width=595.28, height=841.89)
            raw_path = Path(tmp) / "raw.pdf"
            src.save(str(raw_path))
            src.close()
            with self.assertRaises(PdfmError) as ctx:
                postprocess.finalize(
                    raw_path, Path(tmp) / "out.pdf",
                    outline=[[1, "甲", 1], [3, "跳级", 1]],
                    label_ranges=[], ranges=[], tokens=tokens,
                    document={"title": "T"}, labels=[""], theme_dir=Path(tmp), language="zh-CN",
                )
            self.assertEqual(ctx.exception.code, "outline_invalid")


class TemplateLayerWave3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def _cover_project(self, name: str) -> project_mod.Project:
        return make_project(self.tmp, name, {
            "00-cover.md": "---\nrole: cover\n---\n# 品牌封面\n\n",
            "10-a.md": "# 第一章\n\n正文内容充足，用于检查品牌切换与撤层。\n",
        }, style=None)

    def test_01_northwind_to_neutral_removes_logo_everywhere_via_cli(self) -> None:
        proj = self._cover_project("brand-switch")
        rc, body, _ = run_cli_json(SCRIPTS / "template_tool.py", "apply", proj.root,
                                   "--brand", str(BRANDS / "northwind"), "--json")
        self.assertEqual(rc, 0, body)
        self.assertTrue(body["ok"])
        proj = project_mod.load(proj.root)
        builder.build(proj)
        html_before = proj.document_html.read_text(encoding="utf-8")
        self.assertIn('<img class="cover-logo"', html_before)
        self.assertTrue((proj.assets / "brand" / "logo.svg").is_file())

        rc, body, _ = run_cli_json(SCRIPTS / "template_tool.py", "apply", proj.root,
                                   "--brand", str(BRANDS / "neutral"), "--json")
        self.assertEqual(rc, 0, body)
        proj = project_mod.load(proj.root)
        self.assertNotIn("logo", (proj.data.get("assets") or {}))
        self.assertFalse((proj.assets / "brand" / "logo.svg").exists())
        builder.build(proj)
        html_after = proj.document_html.read_text(encoding="utf-8")
        self.assertNotIn('<img class="cover-logo"', html_after)
        self.assertNotIn('src="../assets/brand/logo.svg"', html_after)
        raw_theme = json.loads((proj.theme / "theme.json").read_text(encoding="utf-8"))
        self.assertEqual(raw_theme["running"]["footer_left"], "{document.confidentiality}")
        applied = json.loads((proj.theme / "applied.json").read_text(encoding="utf-8"))
        self.assertEqual(applied["layers"]["brand"]["id"], "neutral")
        self.assertEqual(proj.data["templates"]["brand"]["id"], "neutral")

    def test_02_cross_call_precedence_matches_single_apply(self) -> None:
        ws = {"style": STYLES / "swiss-minimal", "brand": BRANDS / "verdant", "deck": DECKS / "report"}
        once = self._cover_project("once")
        template_tool.apply_layers(once, dict(ws), False)
        once_bytes = (once.theme / "theme.json").read_bytes()
        orders = [
            ["brand", "style", "deck"],
            ["deck", "brand", "style"],
            ["style", "deck", "brand"],
        ]
        for index, order in enumerate(orders):
            p = self._cover_project(f"seq-{index}")
            for kind in order:
                template_tool.apply_layers(p, {kind: ws[kind]}, False)
            self.assertEqual((p.theme / "theme.json").read_bytes(), once_bytes, order)

    def test_03_remove_cli_and_user_edits_preserved(self) -> None:
        proj = self._cover_project("remove-edit")
        template_tool.apply_layers(proj, {"brand": BRANDS / "northwind"}, False)
        proj = project_mod.load(proj.root)
        tj_path = proj.theme / "theme.json"
        tj = json.loads(tj_path.read_text(encoding="utf-8"))
        tj["running"]["footer_left"] = "手改保密声明"
        tj_path.write_text(json.dumps(tj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

        rc, body, _ = run_cli_json(SCRIPTS / "template_tool.py", "apply", proj.root, "--remove", "brand", "--json")
        self.assertEqual(rc, 0, body)
        self.assertEqual(body["removed"], ["brand"])
        self.assertEqual(body["applied"], [])
        proj = project_mod.load(proj.root)
        self.assertIsNone(proj.data["templates"]["brand"])
        self.assertFalse((proj.theme / "brand.css").exists())
        tj_after = json.loads(tj_path.read_text(encoding="utf-8"))
        self.assertEqual(tj_after["running"]["footer_left"], "手改保密声明")
        self.assertEqual(tj_after["running"]["font"], "DengXian")

    def test_04_chain_same_kind_then_remove_restores_initial_baseline(self) -> None:
        proj = self._cover_project("chain-base")
        initial_bytes = (proj.theme / "theme.json").read_bytes()
        template_tool.apply_layers(proj, {"brand": BRANDS / "northwind"}, False)
        template_tool.apply_layers(proj, {"brand": BRANDS / "verdant"}, False)
        template_tool.apply_layers(proj, {}, False, remove=["brand"])
        self.assertEqual((proj.theme / "theme.json").read_bytes(), initial_bytes)

    def test_05_retained_layer_replays_after_staging_directory_deleted(self) -> None:
        staging_brand = self.tmp / "staging-brand"
        shutil.copytree(BRANDS / "verdant", staging_brand)
        proj = self._cover_project("staging-gone")
        template_tool.apply_layers(proj, {"brand": staging_brand}, False)
        accent_before = json.loads((proj.theme / "theme.json").read_text(encoding="utf-8"))["color"]["accent"]
        shutil.rmtree(staging_brand)
        # Apply another kind afterwards: brand is retained purely from applied.json values.
        template_tool.apply_layers(proj, {"style": STYLES / "standard"}, False)
        raw_after = json.loads((proj.theme / "theme.json").read_text(encoding="utf-8"))
        self.assertEqual(raw_after["color"]["accent"], accent_before)
        self.assertEqual(raw_after["running"]["footer_left"], "© Verdant Advisory · {document.confidentiality}")

    def test_06_layout_switch_cleans_only_registered_stale_shells(self) -> None:
        proj = self._cover_project("layout-clean")
        template_tool.apply_layers(proj, {"layout": LAYOUTS / "standard"}, False)
        self.assertEqual(len(list((proj.theme / "layout").glob("*.html"))), 7)
        # An unmanaged file in theme/layout/ that no layer installed must survive.
        unmanaged = proj.theme / "layout" / "user-note.html"
        unmanaged.write_text("<!-- user kept -->", encoding="utf-8")

        mini = self.tmp / "mini-layout"
        (mini / "roster").mkdir(parents=True)
        (mini / "roster" / "chapter.html").write_text(
            '<header><h1 class="section-title" id="{{ id }}">{{ title }}</h1></header>'
            '<div class="section-body">{{ body }}</div>',
            encoding="utf-8",
        )
        (mini / "layout.json").write_text(json.dumps({
            "schema": "pdf-master-layout/1", "id": "mini-layout", "name": "Mini", "summary": "仅章壳",
            "version": "1.0.0", "tokens": {"page": {"format": "Letter"}}, "roster": ["chapter"],
        }, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
        template_tool.apply_layers(proj, {"layout": mini}, False)
        remaining = sorted(p.name for p in (proj.theme / "layout").glob("*.html"))
        self.assertEqual(remaining, ["chapter.html", "user-note.html"])
        self.assertEqual(theme_module.shell_path(proj.theme, "cover"), theme_module.SHELLS_DIR / "cover.html")
        self.assertTrue(unmanaged.is_file())

        template_tool.apply_layers(proj, {}, False, remove=["layout"])
        remaining_after = sorted(p.name for p in (proj.theme / "layout").glob("*.html"))
        self.assertEqual(remaining_after, ["user-note.html"])
        proj = project_mod.load(proj.root)
        self.assertEqual(json.loads((proj.theme / "theme.json").read_text(encoding="utf-8"))["page"]["format"], "A4")

    def test_07_with_skeleton_conflict_cli_atomic_zero_writes(self) -> None:
        proj = make_project(self.tmp, "skeleton-atomic", {"02-executive-summary.md": "保留我的内容"}, style=None)
        before_theme = (proj.theme / "theme.json").read_bytes()
        before_proj = (proj.root / "project.json").read_bytes()
        before_theme_entries = sorted(p.name for p in proj.theme.iterdir())
        before_content = {p.name: p.read_bytes() for p in proj.content.iterdir()}

        rc, body, _ = run_cli_json(SCRIPTS / "template_tool.py", "apply", proj.root,
                                   "--style", str(STYLES / "swiss-minimal"),
                                   "--deck", str(DECKS / "report"),
                                   "--with-skeleton", "--json")
        self.assertEqual(rc, 2, body)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "skeleton_conflict")
        self.assertIn("content/02-executive-summary.md", body["error"]["details"]["conflicts"])
        self.assertEqual((proj.theme / "theme.json").read_bytes(), before_theme)
        self.assertEqual((proj.root / "project.json").read_bytes(), before_proj)
        self.assertEqual(sorted(p.name for p in proj.theme.iterdir()), before_theme_entries)
        self.assertEqual({p.name: p.read_bytes() for p in proj.content.iterdir()}, before_content)

    def test_08_top_level_running_only_allowed_for_brand(self) -> None:
        rogue = self.tmp / "rogue-style"
        rogue.mkdir()
        manifest = {
            "schema": "pdf-master-style/1", "id": "rogue-run", "name": "R", "summary": "x",
            "tokens": {}, "running": {"font": "Arial"},
        }
        (rogue / "style.json").write_text(json.dumps(manifest), encoding="utf-8")
        result = template_tool.validate_workspace("style", rogue, template_tool._read_manifest("style", rogue))
        self.assertFalse(result["ok"])
        self.assertTrue(any("top-level running" in p for p in result["problems"]))

    def test_09_static_cross_none_restart_warning_and_clean_inherit(self) -> None:
        proj = make_project(self.tmp, "static-restart", {
            "10-a.md": "---\nrole: chapter\ntitle: 甲章\n---\n# 甲章\n\n正文甲。\n",
            "15-n.md": "---\nrole: chapter\nlabel: none\ntitle: 插页\n---\n# 插页\n\n插页内容。\n",
            "20-b.md": "---\nrole: chapter\nlabel: decimal\ntitle: 乙章\n---\n# 乙章\n\n正文乙。\n",
        }, style="standard")
        manifest = builder.build(proj)
        found = [i for i in checks_static.run(proj, manifest) if i["code"] == "page_label_restart"]
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]["severity"], "warning")
        self.assertEqual(found[0]["section"], "sec-20")

        content_b = proj.content / "20-b.md"
        content_b.write_text("---\nrole: chapter\nlabel: inherit\ntitle: 乙章\n---\n# 乙章\n\n正文乙。\n", encoding="utf-8")
        proj = project_mod.load(proj.root)
        manifest = builder.build(proj)
        found_clean = [i for i in checks_static.run(proj, manifest) if i["code"] == "page_label_restart"]
        self.assertEqual(found_clean, [])


class Wave3EndToEndAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls.tmp_obj.name)
        cls.project = make_project(cls.tmp, "wave3-main", {
            "00-cover.md": "---\nrole: cover\n---\n# 封面\n\n副标题\n",
            "01-toc.md": "---\nrole: toc\ntitle: 目录\n---\n",
            "02-front.md": "---\nrole: frontmatter\nlabel: none\ntitle: 前置说明\n---\n# 前置说明\n\n" + FILLER * 3,
            "10-ch1.md": "---\nrole: chapter\ntitle: 首章甲\n---\n# 首章甲\n\n" + FILLER * 2,
            "20-ch2.md": "---\nrole: chapter\nbreak: odd\ntitle: 奇页章乙\n---\n# 奇页章乙\n\n## 乙下第一节\n\n" + FILLER,
            "25-mid.md": "---\nrole: chapter\nbreak: none\ntitle: 同页续节丙\n---\n# 同页续节丙\n\n" + FILLER,
            "26-none.md": "---\nrole: chapter\nlabel: none\ntitle: 无码插节丁\n---\n# 无码插节丁\n\n" + FILLER * 18,
            "30-ch3.md": "---\nrole: chapter\nbreak: odd\ntitle: 恢复章戊\n---\n# 恢复章戊\n\n" + FILLER,
            "35-tail-none.md": "---\nrole: chapter\nbreak: none\nchrome: none\ntitle: 尾接无眉节\n---\n# 尾接无眉节\n\n" + FILLER,
            "40-own-none.md": "---\nrole: chapter\nbreak: page\nchrome: none\ntitle: 整页无眉节\n---\n# 整页无眉节\n\n" + FILLER,
            "50-ch5.md": "---\nrole: chapter\ntitle: 末章己\n---\n# 末章己\n\n"
                         + "## 己上小节甲\n\n" + FILLER
                         + "\n## 己上小节乙（同页相邻二级标题书签落点必须彼此区分，不能全部叠在页顶三十六点处）\n\n"
                         + FILLER
                         + "\n## 己上小节丙\n\n" + FILLER * 2,
        }, style="standard")
        cls.project = patch_theme(
            cls.project,
            page={"gutter": 6},
            running={"mirror": True, "font": "Times New Roman"},
        )
        cls.report = pipeline.quick_verify(cls.project, with_preview=False)
        cls.render = json.loads((cls.project.validation / "render.json").read_text(encoding="utf-8"))

        cls.wm_project = make_project(cls.tmp, "wave3-watermark", {
            "00-cover.md": "---\nrole: cover\n---\n# 深色封面\n\n副标题\n",
            "10-dark.md": "---\nrole: chapter\nvariant: dark\ntitle: 暗底章节\n---\n# 暗底章节\n\n" + FILLER * 8,
            "15-half-dark.md": "---\nrole: chapter\nvariant: dark\ntitle: 半页暗底短节\n---\n# 半页暗底短节\n\n" + FILLER * 2,
            "20-light.md": "---\nrole: chapter\ntitle: 白底章节\n---\n# 白底章节\n\n" + FILLER * 3,
        }, style="technical-deepdive")
        cls.wm_render = pipeline.render_draft(cls.wm_project, watermark="内部审阅")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def test_01_quick_verify_passed_cleanly(self) -> None:
        self.assertEqual(self.report["status"], "passed", self.report["errors"][:5])
        self.assertEqual(self.report["summary"]["errors"], 0)
        self.assertEqual(self.report["summary"]["warnings"], 0, self.report["warnings"][:5])
        self.assertEqual(self.report["failed_step"], None)

    def test_02_acceptance_odd_sections_land_on_physical_odd_pages(self) -> None:
        manifest = builder.load_manifest(self.project)
        sections = {s["id"]: s for s in manifest["sections"]}
        page_map = self.render["page_map"]
        odd_sections = [s for s in sections.values() if s["break"] == "odd"]
        self.assertGreaterEqual(len(odd_sections), 2)
        blank_pages = set(self.render["blank_pages"])
        self.assertTrue(blank_pages)
        with fitz.open(self.project.draft_pdf) as doc:
            for s in odd_sections:
                page_no = page_map[s["id"]]
                self.assertEqual(page_no % 2, 1, f"{s['title']} must start on odd physical page, got {page_no}")
                self.assertIn(s["title"], doc[page_no - 1].get_text())
            # Inserted blanks carry no chrome and sit immediately before their odd target.
            for bp in blank_pages:
                self.assertEqual(bp % 2, 0)
                self.assertNotIn(bp, [p for p in page_map.values()])
            self.assertTrue(all((bp + 1) % 2 == 1 for bp in blank_pages))
            # No code path is unstable: blank membership recorded matches page_map and is idempotent.
            self.assertEqual(self.render["pages"], doc.page_count)

        # Exemption is bound strictly to render["blank_pages"] (Chromium emits pattern-tile
        # coordinates outside mediabox on every page, so raw get_drawings() is never empty).
        import re as _re
        tokens = tokens_module.load(self.project.theme)
        normal_issues = checks_pdf.run(self.project.draft_pdf, manifest, self.render, tokens)
        normal_codes = [i["code"] for i in normal_issues]
        self.assertNotIn("blank_page", normal_codes, normal_issues[:3])
        with fitz.open(self.project.draft_pdf) as doc:
            for bp in blank_pages:
                page = doc[bp - 1]
                self.assertFalse(page.get_text().strip())
                self.assertFalse(page.get_images(full=True))
                for d in page.get_drawings():
                    inter = d["rect"] & page.rect
                    if inter.is_empty or inter.width <= 0.01 or inter.height <= 0.01:
                        continue
                    fill = d.get("fill")
                    is_white_bg = fill is not None and all(abs(c - 1.0) < 0.01 for c in fill) and d.get("color") is None
                    self.assertTrue(is_white_bg, f"visible non-background drawing on inserted blank p{bp}: {d}")

        # Marking a content-bearing page as an inserted blank is caught by the stray-content guard.
        content_page = int(page_map[next(sid for sid, s in sections.items() if s["title"] == "首章甲")])
        spoofed = {**self.render, "blank_pages": [content_page]}
        spoof_issues = checks_pdf.run(self.project.draft_pdf, manifest, spoofed, tokens)
        spoof_blank = [i for i in spoof_issues if i["code"] == "blank_page"]
        self.assertTrue(any("inserted break: odd" in i["message"] and _re.search(rf"\b{content_page}\b", i["message"])
                            for i in spoof_blank), spoof_blank)
        # Unrecorded pages never enter the inserted-verso branch.
        unmarked = {**self.render, "blank_pages": []}
        unmarked_issues = checks_pdf.run(self.project.draft_pdf, manifest, unmarked, tokens)
        self.assertFalse(any(i["code"] == "blank_page" and "inserted break: odd" in i["message"]
                             for i in unmarked_issues))

    def test_03_acceptance_labels_continuous_and_nums_clean(self) -> None:
        labels = self.render["labels"]
        self.assertEqual(len(labels), self.render["pages"])
        with fitz.open(self.project.draft_pdf) as doc:
            actual = [doc[i].get_label() for i in range(doc.page_count)]
            self.assertEqual(actual, labels)
            non_empty = [x for x in actual if x]
            self.assertTrue(non_empty)
            self.assertEqual(len(non_empty), len(set(non_empty)), "page labels must never repeat")
            # Every non-empty label is a decimal string; physical page delta equals numeric delta (none pages count, stay hidden).
            numbered = [(idx + 1, int(lbl)) for idx, lbl in enumerate(actual) if lbl]
            for (p1, n1), (p2, n2) in zip(numbered, numbered[1:]):
                self.assertEqual(n2 - n1, p2 - p1, f"label jump between physical pages {p1} and {p2}")
            # Hidden label pages carry no printed page-number footer either.
            tokens = tokens_module.load(self.project.theme)
            for idx, lbl in enumerate(actual):
                if lbl == "":
                    _, footer = header_footer_spans(doc[idx], tokens)
                    for span in footer:
                        self.assertNotRegex(str(span["text"]).strip(), r"^\d+$")
            # Raw /Nums has no /None style name and strictly increasing keys.
            cat = doc.pdf_catalog()
            _, target = doc.xref_get_key(cat, "PageLabels")
            if doc.xref_get_key(cat, "PageLabels")[0] == "xref":
                target = doc.xref_object(int(target.split()[0]))
            self.assertNotIn("/None", target)
            starts = [item["startpage"] for item in doc.get_page_labels()]
            self.assertEqual(starts, sorted(set(starts)))
            self.assertEqual(starts[0], 0)

    def test_04_acceptance_break_none_chrome_unique_ownership(self) -> None:
        manifest = builder.load_manifest(self.project)
        by_title = {s["title"]: s for s in manifest["sections"]}
        pm = self.render["page_map"]
        tokens = tokens_module.load(self.project.theme)
        chrome_pages = set(self.render["postprocess"]["chrome"]["page_numbers"])

        p_bc = pm[by_title["奇页章乙"]["id"]]
        self.assertEqual(pm[by_title["同页续节丙"]["id"]], p_bc, "fixture expects B and C to share one page")
        p_ef = pm[by_title["恢复章戊"]["id"]]
        self.assertEqual(pm[by_title["尾接无眉节"]["id"]], p_ef)
        p_own = pm[by_title["整页无眉节"]["id"]]
        self.assertNotIn(p_own, [pm[by_title["末章己"]["id"]]])

        self.assertIn(p_bc, chrome_pages)
        self.assertIn(p_ef, chrome_pages)
        self.assertNotIn(p_own, chrome_pages)
        self.assertTrue(set(self.render["blank_pages"]).isdisjoint(chrome_pages))

        with fitz.open(self.project.draft_pdf) as doc:
            # Shared B+C page: chrome belongs to the first body block's section (B), never C or duplicated.
            h_spans, _ = header_footer_spans(doc[p_bc - 1], tokens)
            joined = "".join(str(s["text"]) for s in h_spans)
            self.assertIn("奇页章乙", joined)
            self.assertNotIn("同页续节丙", joined)
            rules = chrome_horizontal_lines(doc[p_bc - 1], tokens)
            self.assertEqual(len({round(r[2], 1) for r in rules}), len(rules))

            # E + break:none chrome:none F share a page: F must NOT erase E's header, footer and rules.
            h_ef, f_ef = header_footer_spans(doc[p_ef - 1], tokens)
            self.assertIn("恢复章戊", "".join(str(s["text"]) for s in h_ef))
            self.assertNotIn("尾接无眉节", "".join(str(s["text"]) for s in h_ef))
            self.assertTrue(any(str(s["text"]).strip().isdigit() for s in f_ef), "page number survives next to chrome:none")
            self.assertTrue(chrome_horizontal_lines(doc[p_ef - 1], tokens))

            # Page fully owned by a chrome:none section carries no chrome at all.
            self.assertEqual(header_footer_spans(doc[p_own - 1], tokens), ([], []))
            self.assertEqual(chrome_horizontal_lines(doc[p_own - 1], tokens), [])

    def test_05_acceptance_chrome_gutter_rules_baseline_and_companion(self) -> None:
        tokens = tokens_module.load(self.project.theme)
        chrome_pages = self.render["postprocess"]["chrome"]["page_numbers"]
        self.assertTrue(chrome_pages)
        with fitz.open(self.project.draft_pdf) as doc:
            for n in chrome_pages:
                page = doc[n - 1]
                eff = tokens_module.effective_margins_mm(tokens, n)
                L = eff["left"] * MM_TO_PT
                R = page.rect.width - eff["right"] * MM_TO_PT
                geom = postprocess.chrome_geometry(tokens, page.rect.height)
                for x0, x1, _ in chrome_horizontal_lines(page, tokens):
                    self.assertAlmostEqual(x0, L, delta=0.5)
                    self.assertAlmostEqual(x1, R, delta=0.5)
                h_spans, f_spans = header_footer_spans(page, tokens)
                for span in h_spans + f_spans:
                    self.assertGreaterEqual(span["bbox"][0], L - 1.5)
                    self.assertLessEqual(span["bbox"][2], R + 1.5)
                if h_spans:
                    span_bottom = max(float(s["bbox"][3]) for s in h_spans)
                    self.assertGreater(geom["header_rule_y"], span_bottom)
                    self.assertLess(geom["header_rule_y"] - span_bottom, 6.0)
                # CJK runs use the companion SimSun, never implicit Droid Sans Fallback.
                for span in h_spans:
                    if any("一" <= ch <= "鿿" for ch in str(span["text"])):
                        self.assertIn("SimSun", str(span["font"]))
                # Every chrome rule is drawn in color.rule (not the darker running ink).
                rule_hex = str(tokens["color"]["rule"]).lstrip("#")
                expected_rgb = tuple(int(rule_hex[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
                for d in page.get_drawings():
                    r = d["rect"]
                    if r.width > 100 and r.height < 2 and abs(((r.y0 + r.y1) / 2) - geom["header_rule_y"]) <= 2:
                        col = d.get("color")
                        self.assertIsNotNone(col)
                        for got_c, exp_c in zip(col, expected_rgb):
                            self.assertAlmostEqual(got_c, exp_c, delta=0.02)

            fonts = {f[3] for p in doc for f in p.get_fonts(full=True)}
            self.assertFalse(any("Droid" in name for name in fonts), fonts)

        receipt_chrome = self.render["postprocess"]["chrome"]
        self.assertEqual(receipt_chrome["font"], "Times New Roman")
        self.assertTrue({"Times New Roman", "SimSun"}.issubset(set(receipt_chrome["fonts"])), receipt_chrome["fonts"])

    def test_06_acceptance_bookmarks_land_on_heading_first_line_and_distinct(self) -> None:
        manifest = builder.load_manifest(self.project)
        tokens = tokens_module.load(self.project.theme)
        with fitz.open(self.project.draft_pdf) as doc:
            toc_full = doc.get_toc(simple=False)
            self.assertTrue(toc_full)
            self.assertEqual([list(r) for r in doc.get_toc()], self.render["outline"])
            self.assertEqual(self.render["postprocess"]["outline_fallback"], [])
            ohead = pagemap.outline_headings(manifest["headings"], tokens, self.render["page_map"])
            self.assertEqual(len(toc_full), len(ohead))
            used: dict[int, set[float]] = {}
            pairs: list[tuple[int, float]] = []
            for row, heading in zip(toc_full, ohead):
                page_no = int(row[2])
                self.assertEqual(page_no, self.render["page_map"][heading["id"]])
                dest = row[3]
                self.assertEqual(dest["kind"], fitz.LINK_GOTO)
                to = dest["to"]
                ty = float(to.y)
                pairs.append((page_no, round(ty, 1)))
                page = doc[page_no - 1]
                geom = postprocess.chrome_geometry(tokens, page.rect.height)
                used_set = used.setdefault(page_no, set())
                bbox = postprocess.find_heading_bbox(
                    page, str(heading["text"]), used_set,
                    top_pt=0.0, bottom_pt=page.rect.height,
                    header_base=geom["header_y"], footer_base=geom["footer_y"],
                    exclude_chrome=heading.get("role") not in ("cover", "fullbleed"),
                )
                self.assertIsNotNone(bbox, f"heading {heading['text']} not found on page {page_no}")
                assert bbox is not None
                self.assertGreaterEqual(ty, bbox[1] - 1.0)
                self.assertLessEqual(ty, bbox[3])
                used_set.add(round(bbox[1], 1))
            # Same-page h2 bookmark destinations never share one coordinate.
            h2_pairs = [(page_no, round(float(row[3]["to"].y), 1))
                        for row, heading, (page_no, _) in zip(toc_full, ohead, pairs) if heading["level"] == 2]
            by_page: dict[int, list[float]] = {}
            for page_no, ty in h2_pairs:
                by_page.setdefault(page_no, []).append(ty)
            multi_pages = [p for p, ys in by_page.items() if len(ys) >= 2]
            self.assertTrue(multi_pages)
            for page_no, ys in by_page.items():
                self.assertEqual(len(ys), len(set(ys)), f"duplicate bookmark y on page {page_no}")

    def test_07_watermark_dark_pages_use_neutral_light_color(self) -> None:
        detail = self.wm_render["postprocess"]["watermark_detail"]
        manifest = builder.load_manifest(self.wm_project)
        pm = self.wm_render["page_map"]
        dark_sec = next(s for s in manifest["sections"] if s["title"] == "暗底章节")
        half_dark_sec = next(s for s in manifest["sections"] if s["title"] == "半页暗底短节")
        light_sec = next(s for s in manifest["sections"] if s["title"] == "白底章节")
        cover_sec = next(s for s in manifest["sections"] if s["role"] == "cover")
        lightened = set(detail["lightened_pages"])
        self.assertIn(pm[cover_sec["id"]], lightened)
        self.assertIn(pm[dark_sec["id"]], lightened)
        # Half-dark page whose central watermark band is white keeps dark red (median luminance rule).
        self.assertNotIn(pm[half_dark_sec["id"]], lightened)
        self.assertNotIn(pm[light_sec["id"]], lightened)

        with fitz.open(self.wm_project.draft_pdf) as doc:
            span_colors: dict[int, set[int]] = {}
            check_pages = sorted(lightened | {pm[half_dark_sec["id"]], pm[light_sec["id"]]})
            for page_no in check_pages:
                colors: set[int] = set()
                for block in doc[page_no - 1].get_text("dict")["blocks"]:
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines") or []:
                        if abs(float((line.get("dir") or (1, 0))[1])) < 0.01:
                            continue
                        for s in line.get("spans") or []:
                            if "内部审阅" in str(s["text"]):
                                colors.add(int(s["color"]))
                span_colors[page_no] = colors
            for page_no in sorted(lightened):
                self.assertTrue(span_colors.get(page_no), f"no watermark spans found on dark page {page_no}")
                for c in span_colors[page_no]:
                    r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
                    self.assertLessEqual(max(r, g, b) - min(r, g, b), 2, f"non-neutral color on p{page_no}: {c:#x}")
                    self.assertGreaterEqual(min(r, g, b), 225)
            for page_no in (pm[half_dark_sec["id"]], pm[light_sec["id"]]):
                dark_colors = span_colors[page_no]
                self.assertTrue(dark_colors, f"no watermark spans found on light page {page_no}")
                for c in dark_colors:
                    r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
                    self.assertGreater(r, g + 40, f"light page {page_no} keeps red watermark, not light grey")

    def test_08_chrome_overlap_reported_as_pdf_error(self) -> None:
        proj = make_project(self.tmp, "chrome-collision", {
            "00-cover.md": "---\nrole: cover\n---\n# 封面\n\n副标题\n",
            "10-a.md": "# 第一章\n\n" + FILLER * 2,
        }, style="standard")
        proj = patch_theme(proj, running={
            "header_left": "左侧超长页眉文字用于触发左右页眉槽位叠印预算检查一二三四五六七八九十",
            "header_right": "右侧超长页眉文字同样足够长以保证两侧槽位发生真实横向重叠甲乙丙丁戊己庚辛壬癸",
        })
        report = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_step"], "pdf")
        overlaps = [e for e in report["errors"] if e["code"] == "chrome_overlap"]
        self.assertTrue(overlaps, report["errors"][:5])
        self.assertTrue(all(e["severity"] == "error" for e in overlaps))
        saved = json.loads(proj.report_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "failed")

    def test_09_heading_skip_static_error_and_bypass_render_safe(self) -> None:
        proj = make_project(self.tmp, "heading-skip", {
            "10-a.md": "# 跳级测试章\n\n### 直接三级标题\n\n正文段落充足内容以避免其他空页问题出现。\n",
        }, style="standard")
        report = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_step"], "static")
        skips = [e for e in report["errors"] if e["code"] == "heading_level_skip"]
        self.assertTrue(skips)
        self.assertIn("h1 to h3", skips[0]["message"])
        self.assertEqual(json.loads(proj.report_path.read_text(encoding="utf-8"))["status"], "failed")

        # Bypassing static checks (render_pdf.py --draft path) must never crash set_toc with ValueError.
        proj = project_mod.load(proj.root)
        render = pipeline.render_draft(proj)
        with fitz.open(proj.draft_pdf) as doc:
            levels = [r[0] for r in doc.get_toc()]
            self.assertTrue(levels)
            self.assertEqual(levels[0], 1)
            self.assertTrue(all(levels[i] <= levels[i - 1] + 1 for i in range(1, len(levels))))
            self.assertEqual(doc.get_toc(), render["outline"])

    def test_10_quick_verify_exception_writes_failed_report_and_reraises(self) -> None:
        proj = make_project(self.tmp, "report-reraise", {
            "00-cover.md": "---\nrole: cover\n---\n# 封面\n\n",
            "10-a.md": "# 第一章\n\n正文内容充足，确保测试报告落盘。\n",
        }, style="standard")
        report = pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(report["status"], "passed", report["errors"][:3])

        with mock.patch.object(pipeline, "render_draft", side_effect=ValueError("synthetic postprocess failure")):
            with self.assertRaises(ValueError):
                pipeline.quick_verify(proj, with_preview=False)
        saved = json.loads(proj.report_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "failed")
        self.assertIsNone(saved["inputs"])
        self.assertEqual(saved["errors"][0]["code"], "postprocess_exception")

        with mock.patch.object(pipeline, "render_draft",
                               side_effect=PdfmError("pagemap_unstable", "synthetic pagination failure")):
            with self.assertRaises(PdfmError) as ctx:
                pipeline.quick_verify(proj, with_preview=False)
        self.assertEqual(ctx.exception.code, "pagemap_unstable")
        saved2 = json.loads(proj.report_path.read_text(encoding="utf-8"))
        self.assertEqual(saved2["status"], "failed")
        self.assertEqual(saved2["errors"][0]["code"], "pagemap_unstable")


if __name__ == "__main__":
    unittest.main()
