# -*- coding: utf-8 -*-
"""Regression tests for recheck issues ISSUE-19, ISSUE-20 and ISSUE-21.

Run from the repository root:
    python -B -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_recheck_visuals.py" -v
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import fitz
from PIL import Image
from playwright.sync_api import sync_playwright

SCRIPTS = Path(__file__).resolve().parent.parent
REPO_ROOT = SCRIPTS.parents[2]
EXAMPLE = REPO_ROOT / "examples/evaluation-report"
STYLES_DIR = REPO_ROOT / "skills/pdf-master/templates/styles"
TEMPLATE_ROOT = REPO_ROOT / "skills/pdf-master/templates"

FLOW_PNG_SHA256 = "c0ec367adcc8a0687cd06eee249738357782b537c9b5c6ba266f0abadaa712a7"
CHART_DATA = {
    "categories": ["改造前", "改造后"],
    "series": [{"name": "返工轮次", "values": [4.1, 1.3]}],
}
# Original broken SVG from commit 0671e98 (bar heights 70 and 30 for values 4.1 and 1.3).
WRONG_CHART_SVG = (
    '<svg class="chart-svg" viewBox="0 0 360 180" width="360" height="180" role="img" '
    'aria-label="改造前后返工轮次对比柱状图" data-chart="bar">\n'
    '<rect x="40" y="90" width="50" height="70" fill="#8a9099"></rect>\n'
    '<rect x="120" y="130" width="50" height="30" fill="#1456c8"></rect>\n'
    '<text x="40" y="80" font-size="11" fill="#5b6169">改造前 4.1 轮</text>\n'
    '<text x="120" y="120" font-size="11" fill="#5b6169">改造后 1.3 轮</text>\n'
    '<line x1="30" y1="160" x2="330" y2="160" stroke="#d5d9df" stroke-width="1"></line>\n'
    "</svg>"
)

COVER_TITLE_MAIN = "文档生成系统评估报告"
COVER_TITLE_SECOND = "企业智能文档生成与自动化排版系统建设评估白皮书"
STYLE_IDS = ["standard", "academic", "consulting-decision", "editorial", "swiss-minimal", "technical-deepdive"]
FLOW_STEPS = ["素材输入", "结构确定", "渲染成稿", "交付发布"]


def run_cli(*args: Any, timeout: int = 240) -> tuple[int, dict[str, Any], str]:
    """Run a script CLI with --json and return (exit_code, parsed_receipt, stderr)."""
    cmd = [sys.executable, *[str(a) for a in args]]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(tempfile.gettempdir()), timeout=timeout,
    )
    receipt: dict[str, Any] = {}
    if proc.stdout.strip():
        receipt = json.loads(proc.stdout)
    return proc.returncode, receipt, proc.stderr


def copy_example(dest: Path) -> Path:
    shutil.copytree(EXAMPLE, dest)
    return dest


def launch_browser(playwright: Any) -> Any:
    for kwargs in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
        try:
            return playwright.chromium.launch(headless=True, **kwargs)
        except Exception:  # noqa: BLE001 - try next local browser channel
            continue
    raise RuntimeError("No Chromium-family browser available for visual regression checks.")


def rects_overlap(a: dict[str, float], b: dict[str, float], tolerance: float = 1.0) -> bool:
    overlap_w = min(a["r"], b["r"]) - max(a["l"], b["l"])
    overlap_h = min(a["b"], b["b"]) - max(a["t"], b["t"])
    return overlap_w > tolerance and overlap_h > tolerance


class BarChartProportionsTests(unittest.TestCase):
    """ISSUE-19: example bar chart geometry matches the stated values."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-chart-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.project = copy_example(self.tmp / "sample")
        self.data_path = self.tmp / "bar-data.json"
        self.data_path.write_text(json.dumps(CHART_DATA, ensure_ascii=False), encoding="utf-8")

    def _extract_svg(self) -> str:
        md = (self.project / "content/20-chapter-2.md").read_text(encoding="utf-8")
        match = re.search(r"<svg\b.*?</svg>", md, re.S)
        self.assertIsNotNone(match, "Expected an inline bar SVG in 20-chapter-2.md")
        return match.group(0)

    def test_corrected_svg_passes_independent_geometry_check(self) -> None:
        svg_text = self._extract_svg()
        svg_path = self.tmp / "chart-fixed.svg"
        svg_path.write_text(svg_text, encoding="utf-8")
        code, receipt, err = run_cli(
            SCRIPTS / "chart_svg.py", self.project, "--type", "bar",
            "--data", self.data_path, "--verify", svg_path, "--json",
        )
        self.assertEqual(code, 0, f"{receipt}\n{err}")
        self.assertTrue(receipt.get("ok"), receipt)
        geometry = receipt["geometry"]
        self.assertTrue(geometry["ok"], geometry)
        self.assertLessEqual(geometry["max_error_px"], 1.0, geometry)
        self.assertEqual(geometry["issues"], [])

    def test_bar_heights_baseline_and_labels_match_shared_zero_scale(self) -> None:
        svg_text = self._extract_svg()
        root = ET.fromstring(svg_text)
        self.assertEqual(root.get("data-chart"), "bar")
        self.assertEqual(root.get("role"), "img")
        self.assertTrue(root.get("aria-label"))

        def local(tag: str) -> str:
            return tag.rsplit("}", 1)[-1]

        rects = [el for el in root.iter() if local(el.tag) == "rect"]
        texts = [el for el in root.iter() if local(el.tag) == "text"]
        lines = [el for el in root.iter() if local(el.tag) == "line"]
        self.assertEqual(len(rects), 2)
        self.assertEqual(len(texts), 2)
        bars = [
            (float(r.get("x", "0")), float(r.get("y", "0")), float(r.get("width", "0")), float(r.get("height", "0")))
            for r in rects
        ]
        for _x, y, _w, h in bars:
            self.assertAlmostEqual(y + h, 160.0, delta=0.01, msg="Bars must share baseline y=160")
        self.assertAlmostEqual(bars[0][3], 70.0, delta=1e-6)
        expected_h2 = 1.3 / 4.1 * 70.0
        self.assertAlmostEqual(bars[1][3], expected_h2, delta=0.05)
        self.assertAlmostEqual(bars[1][0], 120.0, delta=1e-6)
        self.assertAlmostEqual(bars[0][0], 40.0, delta=1e-6)
        self.assertTrue(any(float(l.get("y1", "0")) == 160.0 and float(l.get("y2", "0")) == 160.0 for l in lines))

        # Value labels sit above their own bar, leaving a visible gap to the bar top.
        for (_x, y, _w, _h), text_el in zip(bars, texts):
            label_y = float(text_el.get("y", "0"))
            self.assertLessEqual(label_y, y - 8.0, f"Label {text_el.text!r} sits too close to bar top {y}")

        # Rendered SVG label boxes must not overlap bars or each other.
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page(viewport={"width": 760, "height": 380})
            scaled = svg_text.replace('width="360" height="180"', 'width="720" height="360"')
            page.set_content(f'<html><body style="margin:0;padding:10px;background:#fff">{scaled}</body></html>')
            boxes = page.evaluate(
                """() => {
                    const box = e => { const r = e.getBoundingClientRect(); return {l:r.left, r:r.right, t:r.top, b:r.bottom}; };
                    return {bars: [...document.querySelectorAll('rect')].map(box),
                            labels: [...document.querySelectorAll('text')].map(box)};
                }"""
            )
            browser.close()
        self.assertFalse(rects_overlap(boxes["labels"][0], boxes["labels"][1]))
        for label in boxes["labels"]:
            for bar in boxes["bars"]:
                self.assertFalse(rects_overlap(label, bar), f"Label {label} overlaps bar {bar}")

    def test_negative_fixture_original_wrong_svg_still_fails(self) -> None:
        bad_path = self.tmp / "chart-wrong.svg"
        bad_path.write_text(WRONG_CHART_SVG, encoding="utf-8")
        code, receipt, err = run_cli(
            SCRIPTS / "chart_svg.py", self.project, "--type", "bar",
            "--data", self.data_path, "--verify", bad_path, "--json",
        )
        self.assertEqual(code, 1, f"{receipt}\n{err}")
        self.assertFalse(receipt.get("ok"))
        geometry = receipt["geometry"]
        self.assertFalse(geometry["ok"])
        self.assertGreater(geometry["max_error_px"], 7.0)
        self.assertLess(geometry["max_error_px"], 7.2)
        codes = {issue["code"] for issue in geometry["issues"]}
        self.assertIn("chart_geometry_mismatch", codes)


class FlowchartLabelTests(unittest.TestCase):
    """ISSUE-20: labelled flowchart shows all four steps and missing review location."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-recheck-flow-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_labeled_asset_exists_and_unlabelled_flow_preserved(self) -> None:
        labeled = EXAMPLE / "assets/flow-labeled.png"
        original = EXAMPLE / "assets/flow.png"
        self.assertTrue(labeled.is_file(), "New labelled flowchart asset must exist")
        self.assertTrue(original.is_file(), "Original unlabelled flow.png must be retained")
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), FLOW_PNG_SHA256)

        with Image.open(original) as im_orig, Image.open(labeled) as im_new:
            orig_size = im_orig.size
            self.assertEqual(im_new.size, orig_size, "Labelled asset keeps original dimensions/aspect")
            rgb = im_new.convert("RGB")
            self.assertGreater(len(rgb.getcolors(maxcolors=1_000_000)), 50, "Image must not be blank")
            colors = rgb.getcolors(maxcolors=1_000_000) or []
            # Blue step-box strokes and red missing-review styling are both present.
            blue_pixels = sum(n for n, c in colors if c[2] > 150 and c[0] < 80)
            red_pixels = sum(n for n, c in colors if c[0] > 150 and c[1] < 100 and c[2] < 100)
            self.assertGreater(blue_pixels, 2000, "Expected blue step boxes/arrows")
            self.assertGreater(red_pixels, 2000, "Expected red dashed missing-review indicator")

    def test_markdown_src_caption_and_alt_name_steps_order_and_missing_review(self) -> None:
        md = (EXAMPLE / "content/10-chapter-1.md").read_text(encoding="utf-8")
        figure_match = re.search(r'<figure\b[^>]*>\s*<img\b[^>]*>\s*<figcaption>.*?</figcaption>\s*</figure>', md, re.S)
        self.assertIsNotNone(figure_match)
        block = figure_match.group(0)
        open_tag = re.search(r"<figure\b[^>]*>", block).group(0)
        self.assertEqual(open_tag, '<figure class="figure" data-size="large">')
        self.assertNotIn("data-figure-id", open_tag, "Keep generated figure id convention unchanged")
        self.assertIn('src="assets/flow-labeled.png"', block)
        alt = re.search(r'alt="([^"]+)"', block).group(1)
        caption = re.search(r"<figcaption>(.*?)</figcaption>", block, re.S).group(1)
        for field_name, text in (("alt", alt), ("caption", caption)):
            for step in FLOW_STEPS:
                self.assertIn(step, text, f"{field_name} missing step {step}")
            for marker in ("→", "复核", "缺失"):
                self.assertIn(marker, text, f"{field_name} missing {marker!r}")
            # Order in text follows the sequence 素材输入 -> ... -> 交付发布.
            positions = [text.index(step) for step in FLOW_STEPS]
            self.assertEqual(positions, sorted(positions), f"{field_name} steps out of order")

    def test_default_example_verifies_and_renders_labelled_figure(self) -> None:
        project = copy_example(self.tmp / "sample")
        code, receipt, err = run_cli(SCRIPTS / "pdf_project.py", "quick-verify", project, "--json")
        self.assertEqual(code, 0, f"{receipt}\n{err}")
        self.assertEqual(receipt.get("status"), "passed", receipt)
        self.assertEqual(receipt["summary"]["errors"], 0)
        self.assertEqual(receipt["summary"]["warnings"], 0)

        fcode, freceipt, ferr = run_cli(SCRIPTS / "pdf_project.py", "figures", project, "--json")
        self.assertEqual(fcode, 0, ferr)
        figs = {item["id"]: item for item in freceipt.get("figures", [])}
        self.assertIn("sec-10-fig-1", figs)
        self.assertEqual(figs["sec-10-fig-1"]["asset"], "assets/flow-labeled.png")

        pdf_path = project / receipt["pdf"]["path"]
        with fitz.open(pdf_path) as doc:
            self.assertEqual(len(doc), 9)
            fig_pages = [i for i, page in enumerate(doc) if "素材输入" in page.get_text()]
            self.assertEqual(len(fig_pages), 1, "Expected figure caption on one page")
            idx = fig_pages[0]
            text = doc[idx].get_text()
            for step in FLOW_STEPS:
                self.assertIn(step, text)
            self.assertIn("复核", text)
            self.assertGreaterEqual(len(doc[idx].get_images()), 1, "Flowchart image rendered on caption page")

    def test_replacement_with_original_inputs_and_same_name_still_works(self) -> None:
        # 1. Same-name replacement on the new labelled asset path (input equals current asset).
        p_self = copy_example(self.tmp / "replace-self")
        code, receipt, err = run_cli(
            SCRIPTS / "figure_assets.py", p_self, "replace", "sec-10-fig-1",
            "--file", p_self / "assets/flow-labeled.png", "--confirm", "--json",
        )
        self.assertEqual(code, 0, f"{receipt}\n{err}")
        self.assertTrue(receipt.get("ok"), receipt)
        self.assertEqual(receipt.get("status"), "applied")
        self.assertTrue(receipt.get("verification", {}).get("ok"), receipt.get("verification"))

        # 2. Original replacement inputs from the docs: style-covers.png and original flow.png.
        for label, source in (
            ("style-covers", REPO_ROOT / "examples/style-covers.png"),
            ("orig-flow", EXAMPLE / "assets/flow.png"),
        ):
            target = copy_example(self.tmp / f"replace-{label}")
            code, receipt, err = run_cli(
                SCRIPTS / "figure_assets.py", target, "replace", "sec-10-fig-1",
                "--file", source, "--confirm", "--json",
            )
            self.assertEqual(code, 0, f"{label}: {receipt}\n{err}")
            self.assertTrue(receipt.get("ok"), receipt)
            self.assertEqual(receipt.get("status"), "applied")
            self.assertTrue(receipt.get("verification", {}).get("ok"), receipt.get("verification"))


class CoverLineBreakTests(unittest.TestCase):
    """ISSUE-21: CJK cover titles break cleanly in all six built-in styles."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-recheck-cover-")
        cls.addClassCleanup(cls._tmp_obj.cleanup)
        cls.tmp = Path(cls._tmp_obj.name)
        cls.builds: dict[tuple[str, str], dict[str, Any]] = {}
        for style_id in STYLE_IDS:
            style_root = STYLES_DIR / style_id
            for label, title in (("main", None), ("second", COVER_TITLE_SECOND)):
                project_dir = copy_example(cls.tmp / f"{style_id}-{label}")
                acode, areceipt, aerr = run_cli(
                    SCRIPTS / "template_tool.py", "apply", project_dir, "--style", style_root, "--json",
                )
                if acode != 0:
                    raise RuntimeError(f"Style apply failed for {style_id}: {areceipt}\n{aerr}")
                expected_title = title or COVER_TITLE_MAIN
                if title is not None:
                    cover_md = project_dir / "content/00-cover.md"
                    raw = cover_md.read_text(encoding="utf-8")
                    updated, count = re.subn(r"^# .*$", f"# {title}", raw, count=1, flags=re.M)
                    if count != 1:
                        raise RuntimeError(f"Cover heading not replaced in {cover_md}")
                    cover_md.write_text(updated, encoding="utf-8")
                    manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
                    manifest["document"]["title"] = title
                    (project_dir / "project.json").write_text(
                        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
                    )
                vcode, vreceipt, verr = run_cli(SCRIPTS / "pdf_project.py", "quick-verify", project_dir, "--json")
                png_path = cls.tmp / f"cover-{style_id}-{label}.png"
                if (project_dir / "build/draft.pdf").is_file():
                    with fitz.open(project_dir / "build/draft.pdf") as doc:
                        doc[0].get_pixmap(dpi=110).save(str(png_path))
                cls.builds[(style_id, label)] = {
                    "dir": project_dir,
                    "expected_title": expected_title,
                    "exit_code": vcode,
                    "receipt": vreceipt,
                    "stderr": verr,
                    "png": png_path,
                }

    @staticmethod
    def _pdf_title_lines(pdf_path: Path) -> tuple[list[str], list[list[float]], tuple[float, float]]:
        with fitz.open(pdf_path) as doc:
            page = doc[0]
            page_w, page_h = page.rect.width, page.rect.height
            lines = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    if not spans:
                        continue
                    max_size = max(s["size"] for s in spans)
                    text = "".join(s["text"] for s in spans).strip()
                    lines.append((max_size, line["bbox"], text))
            if not lines:
                return [], [], (page_w, page_h)
            cover_size = max(item[0] for item in lines)
            title_lines = sorted(
                [item for item in lines if item[0] >= cover_size - 1.0],
                key=lambda item: item[1][1],
            )
            return (
                [item[2] for item in title_lines],
                [[float(v) for v in item[1]] for item in title_lines],
                (page_w, page_h),
            )

    def test_all_styles_main_and_second_titles_pass_quick_verify(self) -> None:
        for (style_id, label), info in self.builds.items():
            with self.subTest(style=style_id, title=label):
                receipt = info["receipt"]
                self.assertEqual(info["exit_code"], 0, f"{receipt}\n{info['stderr']}")
                self.assertEqual(receipt.get("status"), "passed", receipt)
                self.assertEqual(receipt["summary"]["errors"], 0)
                self.assertEqual(receipt["summary"]["warnings"], 0)

    def test_rendered_title_lines_keep_phrases_and_have_no_orphans_or_clipping(self) -> None:
        for (style_id, label), info in self.builds.items():
            with self.subTest(style=style_id, title=label):
                expected = info["expected_title"]
                lines, boxes, (page_w, page_h) = self._pdf_title_lines(info["dir"] / "build/draft.pdf")
                self.assertTrue(lines, "No title lines extracted from cover PDF")
                self.assertEqual("".join(lines), expected, f"Rendered lines do not reconstruct title: {lines}")
                self.assertGreaterEqual(len(lines), 1)

                # Word unit 系统 must never straddle two lines.
                joined = "\n".join(lines)
                self.assertNotIn("系\n统", joined, f"系统 split across lines: {lines}")

                # No single-character final line (and no tiny one/two-char orphan tail on T2).
                self.assertGreaterEqual(len(lines[-1]), 2, f"Single-character orphan line: {lines}")
                if label == "second":
                    self.assertGreaterEqual(len(lines[-1]), 4, f"Too-short orphan tail line: {lines}")
                    self.assertNotIn("自\n动化", joined, f"自动化 split mid-word: {lines}")
                    self.assertNotIn("自动\n化", joined, f"自动化 split mid-word: {lines}")

                if label == "main" and style_id in ("swiss-minimal", "editorial"):
                    self.assertNotEqual(lines, ["文档生成系", "统评估报告"])
                    self.assertEqual(lines, ["文档生成系统", "评估报告"])

                # Bounding boxes stay inside the page and its horizontal safe cover area.
                for x0, y0, x1, y1 in boxes:
                    self.assertGreaterEqual(x0, 24.0)
                    self.assertLessEqual(x1, page_w - 24.0)
                    self.assertGreaterEqual(y0, 0.0)
                    self.assertLess(y1, page_h - 24.0)

    def test_dom_title_box_does_not_overlap_subtitle_meta_or_kicker(self) -> None:
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page(viewport={"width": 794, "height": 1123})
            page.emulate_media(media="print")
            for (style_id, label), info in self.builds.items():
                with self.subTest(style=style_id, title=label):
                    page.goto((info["dir"] / "build/document.html").as_uri())
                    page.evaluate("() => document.fonts.ready")
                    metrics = page.evaluate(
                        """() => {
                            const box = sel => {
                                const e = document.querySelector(sel);
                                if (!e) return null;
                                const r = e.getBoundingClientRect();
                                return {l: r.left, r: r.right, t: r.top, b: r.bottom};
                            };
                            const el = document.querySelector('.section[data-role="cover"] .cover-title');
                            const textNode = el.firstChild;
                            const domLines = [];
                            let cur = null;
                            for (let i = 0; i < textNode.length; i++) {
                                const range = document.createRange();
                                range.setStart(textNode, i);
                                range.setEnd(textNode, i + 1);
                                const r = range.getBoundingClientRect();
                                if (!cur || Math.abs(cur.t - r.top) > 3) {
                                    cur = {t: r.top, str: ''};
                                    domLines.push(cur);
                                }
                                cur.str += textNode.data[i];
                            }
                            return {
                                title: box('.section[data-role="cover"] .cover-title'),
                                sub: box('.cover-subtitle'),
                                meta: box('.cover-meta'),
                                kicker: box('.cover-kicker'),
                                sec: box('.section[data-role="cover"]'),
                                inner: el.innerHTML,
                                lines: domLines.map(x => x.str),
                            };
                        }"""
                    )
                    self.assertNotIn("<wbr", metrics["inner"].lower(), "Fix must not inject string-specific <wbr>")
                    self.assertNotIn("<br", metrics["inner"].lower(), "Fix must not inject hardcoded <br>")
                    self.assertIsNotNone(metrics["sub"], "Example cover subtitle must render")
                    title_box = metrics["title"]
                    for neighbor in ("kicker", "sub", "meta"):
                        other = metrics[neighbor]
                        if other is not None:
                            self.assertFalse(rects_overlap(title_box, other), f"Title overlaps {neighbor}: {metrics}")
                    if metrics["sub"] and metrics["meta"]:
                        self.assertFalse(rects_overlap(metrics["sub"], metrics["meta"]))
                    sec = metrics["sec"]
                    self.assertGreaterEqual(title_box["t"], sec["t"] - 1.0)
                    self.assertLessEqual(title_box["b"], sec["b"] + 1.0)
                    self.assertNotIn("系\n统", "\n".join(metrics["lines"]))
                    self.assertGreaterEqual(len(metrics["lines"][-1]), 2)
            browser.close()

    def test_edited_style_workspaces_validate_cleanly(self) -> None:
        for style_id in ("standard", "consulting-decision", "editorial", "swiss-minimal", "technical-deepdive"):
            code, receipt, err = run_cli(
                SCRIPTS / "template_tool.py", "validate", STYLES_DIR / style_id, "--kind", "style", "--json",
            )
            self.assertEqual(code, 0, f"{style_id}: {receipt}\n{err}")
            self.assertTrue(receipt.get("ok"), receipt)
            self.assertEqual(receipt.get("problems"), [])

    def test_styles_index_lists_all_six_built_in_styles(self) -> None:
        index = json.loads((STYLES_DIR / "styles_index.json").read_text(encoding="utf-8"))
        ids = sorted(entry["id"] for entry in index["entries"])
        self.assertEqual(ids, sorted(STYLE_IDS))
        for entry in index["entries"]:
            self.assertTrue((TEMPLATE_ROOT / entry["root"]).is_dir())


if __name__ == "__main__":
    unittest.main()
