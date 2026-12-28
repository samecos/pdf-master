# -*- coding: utf-8 -*-
"""Regression tests for Wave-1 aesthetic CSS fixes (borders, alignment, timeline, steps, callouts, covers, brands).

Run from the repository root:
    python -B -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_style_wave1.py" -v
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import fitz
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

SCRIPTS = Path(__file__).resolve().parent.parent
SKILL_DIR = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import pipeline, project as project_mod  # noqa: E402

STYLES_DIR = SKILL_DIR / "templates" / "styles"
BRANDS_DIR = SKILL_DIR / "templates" / "brands"
CSS_FILES = [
    SKILL_DIR / "scripts" / "pdfm" / "css" / "base.css",
    SKILL_DIR / "scripts" / "pdfm" / "css" / "components.css",
    *[STYLES_DIR / s / "style.css" for s in (
        "standard", "academic", "editorial", "swiss-minimal", "technical-deepdive", "consulting-decision",
    )],
    BRANDS_DIR / "northwind" / "brand.css",
    BRANDS_DIR / "verdant" / "brand.css",
]
STYLE_IDS = ["standard", "academic", "editorial", "swiss-minimal", "technical-deepdive", "consulting-decision"]

COVER_TITLE_MAIN = "文档生成系统评估报告"
COVER_TITLE_LONG = "企业智能文档生成与自动化排版系统建设评估白皮书"
COVER_SUBTITLE_LONG = "面向智能体与人类协作的排版流水线：可靠性、表现力与长期维护"

BORDER_WIDTH_PROPS = {
    "border", "border-top", "border-right", "border-bottom", "border-left",
    "border-width", "border-top-width", "border-right-width", "border-bottom-width", "border-left-width",
    "text-decoration-thickness",
}

MM_TO_PT = 72.0 / 25.4


def run_cli(*args: Any, timeout: int = 240) -> dict[str, Any]:
    """Run a repository script CLI with --json; keep stdout JSON separate from stderr."""
    cmd = [sys.executable, "-B", *[str(a) for a in args]]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(tempfile.gettempdir()), timeout=timeout,
    )
    if proc.returncode != 0:
        raise AssertionError(f"CLI failed ({proc.returncode}): {args}\n{proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def launch_browser(playwright: Any) -> Any:
    for kwargs in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
        try:
            return playwright.chromium.launch(**kwargs)
        except Exception:
            continue
    raise AssertionError("No Chromium browser available for layout assertions")


def setup_project(
    parent: Path,
    name: str,
    *,
    style: str,
    brand: str | None = None,
    content: dict[str, str],
    title: str = "Wave-1 样式回归验证",
) -> Path:
    init_receipt = run_cli(SCRIPTS / "pdf_project.py", "init", name, "--quick-generate", "--dir", str(parent), "--json")
    root = Path(init_receipt["project"])
    apply_args: list[Any] = [SCRIPTS / "template_tool.py", "apply", str(root), "--style", str(STYLES_DIR / style)]
    if brand is not None:
        apply_args += ["--brand", str(BRANDS_DIR / brand)]
    run_cli(*apply_args, "--json")
    for old in (root / "content").glob("*.md"):
        old.unlink()
    for fname, text in content.items():
        (root / "content" / fname).write_text(text, encoding="utf-8")
    pj_path = root / "project.json"
    pj = json.loads(pj_path.read_text(encoding="utf-8"))
    pj["document"]["title"] = title
    pj_path.write_text(json.dumps(pj, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


def parse_css_color(value: str) -> tuple[float, float, float, float]:
    """Parse an rgb()/rgba() computed colour into (r, g, b, a) in 0..1."""
    nums = re.findall(r"[-0-9.]+", value)
    r, g, b = (float(n) / 255.0 for n in nums[:3])
    a = float(nums[3]) if len(nums) > 3 else 1.0
    return r, g, b, a


def rel_luminance(rgb: tuple[float, float, float]) -> float:
    def channel(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: tuple[float, float, float], bg: tuple[float, float, float]) -> float:
    l1, l2 = rel_luminance(fg), rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def horizontal_rule_widths(page: fitz.Page, content_top: float, content_bottom: float) -> set[float]:
    """Collect printed thicknesses (pt) of body horizontal rules, ignoring running chrome."""
    widths: set[float] = set()
    for d in page.get_drawings():
        r = d["rect"]
        if r.y0 < content_top - 2 or r.y1 > content_bottom + 2:
            continue
        stroke_w = d.get("width") or 0.0
        eff_h = r.height if r.height > 0.05 else stroke_w
        if r.width > 80 and eff_h < 4.0 and eff_h > 0.05:
            widths.add(round(eff_h, 2))
    return widths


def page_margin_pt(root: Path, pdf_path: Path) -> tuple[float, float, float, float]:
    theme = json.loads((root / "theme" / "theme.json").read_text(encoding="utf-8"))
    m = theme["page"]["margin"]
    with fitz.open(pdf_path) as doc:
        w_pt = doc[0].rect.width
        h_pt = doc[0].rect.height
    return m["left"] * MM_TO_PT, m["top"] * MM_TO_PT, w_pt - m["right"] * MM_TO_PT, h_pt - m["bottom"] * MM_TO_PT


class BorderPixelGridTests(unittest.TestCase):
    def test_border_widths_are_integer_css_px(self) -> None:
        offenders: list[str] = []
        for path in CSS_FILES:
            css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
            for decl in re.finditer(r"([a-zA-Z-]+)\s*:\s*([^;{}]+);", css):
                prop, val = decl.group(1).strip(), decl.group(2).strip()
                if prop not in BORDER_WIDTH_PROPS:
                    continue
                for num_s, unit in re.findall(r"([0-9]+(?:\.[0-9]+)?)(pt|px)\b", val):
                    num = float(num_s)
                    if num == 0:
                        continue
                    px = num * 4.0 / 3.0 if unit == "pt" else num
                    if abs(px - round(px)) > 1e-6:
                        offenders.append(f"{path.name}: {prop}: {val} ({num_s}{unit} -> {px:.4f}px)")
        self.assertEqual(offenders, [], "Non-integer CSS px border/thickness values are floored by Blink:\n" + "\n".join(offenders))

    def test_base_wrap_and_component_selectors_cleaned(self) -> None:
        base_css = CSS_FILES[0].read_text(encoding="utf-8")
        comp_css = CSS_FILES[1].read_text(encoding="utf-8")
        self.assertNotIn("text-wrap: balance", base_css)
        self.assertNotRegex(comp_css, r"\.callout\[data-kind=[\"']ok[\"']\]")
        self.assertIn("counter(list-item)", comp_css)
        self.assertNotIn("counter(step)", comp_css)
        self.assertNotIn("counter-reset: step", comp_css)


class ChapterHeaderBreakTests(unittest.TestCase):
    def test_tall_figure_does_not_split_chapter_number_from_h1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pdfm-wave1-break-") as tmp_s:
            tmp = Path(tmp_s)
            content = {
                "00-cover.md": f"---\nrole: cover\n---\n\n# {COVER_TITLE_MAIN}\n",
                "01-tall.md": (
                    "---\nrole: chapter\n---\n\n# 高瘦图章首断页保护验证标题\n\n"
                    "本章开篇用一段说明文字引出下方的高瘦全栏示意图，观察章号与标题是否始终同页。\n\n"
                    '<figure class="figure"><img src="assets/tall.png" alt="章首高瘦示意图">'
                    "<figcaption>章首全栏高瘦示意图</figcaption></figure>\n\n"
                    "## 后续分析小节\n\n后续正文段落。\n"
                ),
            }
            root = setup_project(tmp, "tall-fig", style="standard", content=content, title="章首断页测试")
            (root / "assets").mkdir(exist_ok=True)
            img = Image.new("RGB", (2000, 2828), (225, 232, 240))
            draw = ImageDraw.Draw(img)
            draw.rectangle([60, 60, 1940, 2768], outline=(80, 100, 130), width=12)
            img.save(root / "assets" / "tall.png")

            pipeline.render_draft(project_mod.load(root))
            pdf_path = root / "build" / "draft.pdf"
            with fitz.open(pdf_path) as doc:
                num_pages: list[int] = []
                h1_pages: list[int] = []
                for pno in range(len(doc)):
                    page = doc[pno]
                    if "第一章" in page.get_text():
                        num_pages.append(pno)
                    for b in page.get_text("dict").get("blocks", []):
                        if b.get("type") != 0:
                            continue
                        for line in b.get("lines") or []:
                            for span in line.get("spans") or []:
                                if float(span.get("size") or 0) >= 20 and "高瘦图章首" in str(span.get("text") or ""):
                                    h1_pages.append(pno)
            self.assertTrue(num_pages, "Chapter number 第一章 not found in rendered PDF")
            self.assertTrue(h1_pages, "Chapter h1 span (>=20pt) not found in rendered PDF")
            self.assertIn(
                num_pages[0], h1_pages,
                f"Chapter number on page {num_pages[0] + 1} is separated from h1 on pages {[p + 1 for p in h1_pages]}",
            )


class ComponentBehaviorTests(unittest.TestCase):
    """Render one component fixture per style once and assert PDF/DOM behaviour."""

    CHAPTER_MD = """---
role: chapter
---

# 组件与排印回归章节

## 步骤与时间线

<ol class="steps" start="9">
<li>第九步：核对输入契约是否完整。</li>
<li>第十步：执行批量渲染与回归检查。</li>
<li>第十一步：归档交付物与校验回执。</li>
</ol>

<ol class="steps">
<li>另一组步骤重新开始。</li>
<li>第二步保持独立编号。</li>
</ol>

<div class="timeline">
<div class="timeline-item" data-state="done"><p>阶段一：需求与样本收集已完成。</p></div>
<div class="timeline-item" data-state="current"><p>阶段二：正在执行排版流水线验证。</p></div>
<div class="timeline-item"><p>阶段三：交付与复盘计划。</p></div>
</div>

## 表格与提示框

| 项目 | 数值 | 状态 |
| :--- | ---: | :---: |
| 标准交付 | 1280 | 稳定 |
| 加速交付 | 960 | 观察 |

<table class="table">
<thead><tr><th>普通表头</th><th data-align="right">右对齐</th><th data-align="center">居中</th><th class="num">数字列</th></tr></thead>
<tbody><tr><td class="text-right">工具类右</td><td data-align="center">居中格</td><td class="text-center">类居中</td><td class="num">42</td></tr></tbody>
</table>

<div class="callout" data-kind="warn"><p class="callout-title">回款周期拉长的风险</p><p>部分大客户账期延长，短期现金流承压。</p></div>
<div class="callout" data-kind="quote"><p class="callout-title">引用提示</p><p>真正决定长期竞争力的不是单次交付速度。</p></div>
<div class="callout" data-kind="key"><p class="callout-title">核心结论</p><p>标准化交付显著提升毛利率。</p></div>

<p>段内引用图说明文字 <img src="assets/wide.png" alt="段内内联图"> 后接补充说明。</p>

<img src="assets/wide.png" alt="超宽内联测试图">

<figure class="figure" data-size="small"><img src="assets/wide.png" alt="小尺寸图"><figcaption>窄图图注对照组</figcaption></figure>
<figure class="figure text-center" data-size="small"><img src="assets/wide.png" alt="居中图"><figcaption>居中图注测试文字</figcaption></figure>
"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-wave1-comp-")
        cls.tmp = Path(cls.tmp_obj.name)
        cls.roots: dict[str, Path] = {}
        jobs = []
        for st in STYLE_IDS:
            jobs.append(st)
        with ThreadPoolExecutor(max_workers=3) as pool:
            for st, root in zip(STYLE_IDS, pool.map(cls._build_one, jobs)):
                cls.roots[st] = root

    @classmethod
    def _build_one(cls, st: str) -> Path:
        content = {
            "00-cover.md": f"---\nrole: cover\nsubtitle: {COVER_SUBTITLE_LONG}\n---\n\n# {COVER_TITLE_MAIN}\n",
            "01-main.md": cls.CHAPTER_MD,
        }
        root = setup_project(cls.tmp / st, f"comp-{st}", style=st, content=content)
        (root / "assets").mkdir(exist_ok=True)
        wide = Image.new("RGB", (2400, 600), (205, 216, 230))
        wide.save(root / "assets" / "wide.png")
        pipeline.render_draft(project_mod.load(root))
        return root

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def _dom_metrics(self, styles: list[str]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            try:
                page = browser.new_page(viewport={"width": 1200, "height": 1600})
                for st in styles:
                    html = self.roots[st] / "build" / "document.html"
                    page.goto(html.as_uri())
                    page.wait_for_timeout(120)
                    out[st] = page.evaluate(
                        """() => {
                        const q = (s) => document.querySelector(s);
                        const cs = (el, pseudo = null) => getComputedStyle(el, pseudo);
                        const ink = cs(document.documentElement).getPropertyValue('--color-ink').trim();
                        const hexToRgb = (hex) => {
                          const h = hex.replace('#', '');
                          const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16);
                          return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
                        };
                        const inkRgb = ink.startsWith('#') ? hexToRgb(ink) : ink;
                        const warnVar = cs(document.documentElement).getPropertyValue('--color-warn').trim();
                        const warnRgb = warnVar.startsWith('#') ? hexToRgb(warnVar) : warnVar;
                        const rect = (el) => { const r = el.getBoundingClientRect(); return {x: r.x, w: r.width, cx: r.x + r.width / 2}; };
                        const tds = [...document.querySelectorAll('table.table td, table.table th')].map(c => ({t: c.textContent.trim(), a: cs(c).textAlign}));
                        const bareImg = q('.section-body > img');
                        const smallImg = q('figure[data-size="small"] img');
                        const normFig = q('figure.figure:not(.text-center)');
                        const normImg = normFig.querySelector('img');
                        const ctrFig = q('figure.figure.text-center');
                        const ctrImg = ctrFig.querySelector('img');
                        const ctrCap = ctrFig.querySelector('figcaption');
                        const warnCo = q('.callout[data-kind="warn"]');
                        const quoteCo = q('.callout[data-kind="quote"]');
                        const keyCo = q('.callout[data-kind="key"]');
                        const h1 = q('h1.section-title');
                        const header = q('.section-header');
                        const stepsOl = q('ol.steps');
                        const firstLi = stepsOl.querySelector('li');
                        const badgeW = parseFloat(cs(firstLi, '::before').width);
                        const badgeH = parseFloat(cs(firstLi, '::before').height);
                        const badgeLh = parseFloat(cs(firstLi, '::before').lineHeight);
                        const liPadL = parseFloat(cs(firstLi).paddingLeft);
                        return {
                          inkRgb, warnRgb,
                          bodyBg: cs(document.body).backgroundColor,
                          titleWrap: cs(h1).getPropertyValue('text-wrap') || cs(h1).textWrap,
                          headerBreakInside: cs(header).breakInside,
                          numBreakAfter: q('.section-number') ? cs(q('.section-number')).breakAfter : null,
                          tds,
                          bareImgW: rect(bareImg).w, bodyW: rect(q('.section-body')).w,
                          inlineImgWs: [...document.querySelectorAll('.section-body p img')].map(im => rect(im).w),
                          smallImgW: rect(smallImg).w,
                          normImgCx: rect(normImg).cx, normFigCx: rect(normFig).cx,
                          ctrImgCx: rect(ctrImg).cx, ctrFigCx: rect(ctrFig).cx,
                          ctrCapAlign: cs(ctrCap).textAlign,
                          normCapAlign: cs(normFig.querySelector('figcaption')).textAlign,
                          warnTitleColor: cs(warnCo.querySelector('.callout-title')).color,
                          quoteFontStyle: cs(quoteCo).fontStyle,
                          quoteTitleColor: cs(quoteCo.querySelector('.callout-title')).color,
                          keyBg: cs(keyCo).backgroundColor,
                          nonKeyBorderBottomW: parseFloat(cs(warnCo).borderBottomWidth),
                          h2BorderTopW: parseFloat(cs(q('h2')).borderTopWidth),
                          h2PaddingTop: parseFloat(cs(q('h2')).paddingTop),
                        badgeW, badgeH, badgeLh, liPadL,
                        };
                        }"""
                    )
            finally:
                browser.close()
        return out

    def test_table_alignment_specificity(self) -> None:
        data = self._dom_metrics(["standard", "swiss-minimal"])
        for st, m in data.items():
            amap = {row["t"]: row["a"] for row in m["tds"]}
            with self.subTest(style=st):
                self.assertEqual(amap["1280"], "right")   # pipe table ---:
                self.assertEqual(amap["稳定"], "center")   # pipe table :---:
                self.assertEqual(amap["右对齐"], "right")  # explicit data-align on th
                self.assertEqual(amap["居中"], "center")   # th[data-align="center"] over base left
                self.assertEqual(amap["数字列"], "right")  # th.num over base left
                self.assertEqual(amap["工具类右"], "right")
                self.assertEqual(amap["居中格"], "center")
                self.assertEqual(amap["类居中"], "center")
                self.assertEqual(amap["42"], "right")

    def test_figure_centering_and_inline_image_limit(self) -> None:
        data = self._dom_metrics(STYLE_IDS)
        for st, m in data.items():
            with self.subTest(style=st):
                self.assertLessEqual(m["bareImgW"], m["bodyW"] + 1.0, "bare inline image exceeds section-body width")
                self.assertTrue(m["inlineImgWs"], "expected at least one inline <img> inside a text paragraph")
                for w in m["inlineImgWs"]:
                    self.assertLessEqual(w, m["bodyW"] + 1.0, "in-paragraph inline image exceeds column width")
                self.assertLess(m["smallImgW"], m["bodyW"] * 0.42, "data-size=small image was overridden to full width")
                self.assertAlmostEqual(m["ctrImgCx"], m["ctrFigCx"], delta=1.0)
                self.assertEqual(m["ctrCapAlign"], "center")
                if st == "academic":
                    self.assertAlmostEqual(m["normImgCx"], m["normFigCx"], delta=1.5)
                    self.assertEqual(m["normCapAlign"], "center")
                else:
                    self.assertLess(m["normImgCx"], m["normFigCx"] - 10, f"{st} default figure should stay left-aligned")
                    self.assertEqual(m["normCapAlign"], "left")

    def test_timeline_dots_unclipped_concentric_and_swiss_squares(self) -> None:
        for st in STYLE_IDS:
            root = self.roots[st]
            pdf_path = root / "build" / "draft.pdf"
            ml, top, _, _ = page_margin_pt(root, pdf_path)
            with fitz.open(pdf_path) as doc:
                target_page = None
                for pno in range(len(doc)):
                    if "阶段一" in doc[pno].get_text():
                        target_page = doc[pno]
                        break
                self.assertIsNotNone(target_page, f"{st}: timeline page not found")
                dots, halos = [], []
                for d in target_page.get_drawings():
                    r = d["rect"]
                    if abs(r.width - r.height) < 0.4 and 5.4 <= r.width <= 6.6 and r.x0 < ml + 40:
                        dots.append(d)
                    elif abs(r.width - r.height) < 0.4 and 9.0 <= r.width <= 11.0 and r.x0 < ml + 40:
                        halos.append(d)
                self.assertEqual(len(dots), 3, f"{st}: expected 3 whole timeline dots of 6pt, got {len(dots)}")
                self.assertTrue(halos, f"{st}: current-state halo missing or wrong size")
                dot_cxs = [(d["rect"].x0 + d["rect"].x1) / 2 for d in dots]
                for d in dots:
                    self.assertGreaterEqual(
                        d["rect"].x0 - ml, 2.0,
                        f"{st}: timeline dot crosses left content edge ({d['rect'].x0 - ml:.2f}pt from margin)",
                    )
                for h in halos:
                    self.assertGreaterEqual(h["rect"].x0 - ml, 0.5, f"{st}: halo is clipped by section scissor")
                self.assertLess(max(dot_cxs) - min(dot_cxs), 0.2, f"{st}: dots are not collinear")

                # Vertical track bar centre must coincide with dot centres.
                track_cxs = []
                for d in target_page.get_drawings():
                    r = d["rect"]
                    if r.width <= 2.5 and r.height > 20 and ml + 2 <= r.x0 <= ml + 12:
                        track_cxs.append((r.x0 + r.x1) / 2)
                self.assertTrue(track_cxs, f"{st}: vertical track not found")
                for tcx in track_cxs:
                    self.assertAlmostEqual(tcx, dot_cxs[0], delta=0.25)
                if st == "swiss-minimal":
                    for d in dots:
                        self.assertTrue(all(it[0] == "re" for it in d["items"]), "swiss timeline node must be square")
                else:
                    self.assertTrue(any(it[0] == "c" for it in dots[0]["items"]), f"{st}: timeline node must be round")

    def test_steps_start_attribute_and_badge_geometry(self) -> None:
        for st in ("standard", "academic"):
            root = self.roots[st]
            pdf_path = root / "build" / "draft.pdf"
            with fitz.open(pdf_path) as doc:
                found: dict[str, list[tuple[float, float, float]]] = {}
                ones: list[tuple[float, float]] = []
                for pno in range(len(doc)):
                    for w in doc[pno].get_text("words"):
                        txt = w[4]
                        if txt in ("9", "10", "11"):
                            found.setdefault(txt, []).append((round(w[0], 1), round(w[2], 1), round(w[1], 1)))
                        elif txt == "1":
                            ones.append((round(w[0], 1), round(w[1], 1)))
                for n in ("9", "10", "11"):
                    self.assertIn(n, found, f"{st}: steps badge {n} not rendered (start=9 ignored?)")
                y9 = min(y for _, _, y in found["9"])
                y10_cands = [y for _, _, y in found["10"] if y > y9]
                y11_cands = [y for _, _, y in found["11"] if y > y9]
                self.assertTrue(y10_cands and y11_cands, f"{st}: badges 9/10/11 not stacked vertically: {found}")
                y10 = min(y10_cands)
                y11 = min(y for y in y11_cands if y > y10)
                self.assertLess(y9, y10)
                self.assertLess(y10, y11)
                xs9 = [(x0 + x1) / 2 for x0, x1, y in found["9"] if abs(y - y9) < 2]
                xs10 = [(x0 + x1) / 2 for x0, x1, y in found["10"] if abs(y - y10) < 2]
                self.assertAlmostEqual(xs9[0], xs10[0], delta=1.2, msg="one- and two-digit badges must share the same centre x")
                restart_ones = [(x, y) for x, y in ones if y > y11]
                self.assertTrue(restart_ones, f"{st}: second steps list did not restart at 1 below badge 11")
        data = self._dom_metrics(["standard"])
        m = data["standard"]
        self.assertAlmostEqual(m["badgeH"], m["badgeLh"], delta=1.0, msg="badge line-height must match box height for vertical centring")
        self.assertGreater(m["liPadL"] - m["badgeW"], 6.0, "gap between badge and text too narrow")

    def test_callout_cascade_and_quote_non_italic(self) -> None:
        data = self._dom_metrics(["standard", "swiss-minimal", "academic", "editorial"])
        # Default/free theme keeps semantic kind title colour.
        self.assertEqual(data["standard"]["warnTitleColor"], data["standard"]["warnRgb"])
        # Swiss: red bar is on .callout, titles close to ink, quote never italic.
        sw = data["swiss-minimal"]
        self.assertEqual(sw["warnTitleColor"], sw["inkRgb"])
        self.assertEqual(sw["quoteTitleColor"], sw["inkRgb"])
        self.assertEqual(sw["quoteFontStyle"], "normal")
        # Academic: hairline remark blocks, Kai titles in ink, normal style.
        ac = data["academic"]
        self.assertEqual(ac["warnTitleColor"], ac["inkRgb"])
        self.assertEqual(ac["quoteFontStyle"], "normal")
        # Editorial: non-key loses bottom border, key keeps accent-soft fill, titles in ink.
        ed = data["editorial"]
        self.assertEqual(ed["nonKeyBorderBottomW"], 0.0)
        self.assertNotIn(ed["keyBg"], ("rgba(0, 0, 0, 0)", "transparent"))
        self.assertEqual(ed["warnTitleColor"], ed["inkRgb"])

    def test_three_line_and_base_table_line_widths(self) -> None:
        for st in ("academic", "standard"):
            root = self.roots[st]
            pdf_path = root / "build" / "draft.pdf"
            theme = json.loads((root / "theme" / "theme.json").read_text(encoding="utf-8"))
            top = theme["page"]["margin"]["top"] * MM_TO_PT
            with fitz.open(pdf_path) as doc:
                widths: set[float] = set()
                for pno in range(len(doc)):
                    if "普通表头" in doc[pno].get_text():
                        bottom = doc[pno].rect.height - theme["page"]["margin"]["bottom"] * MM_TO_PT
                        widths |= horizontal_rule_widths(doc[pno], top, bottom)
            self.assertTrue({0.75, 1.5}.issubset(widths), f"{st}: expected 0.75 and 1.5pt table rules, got {sorted(widths)}")
            self.assertTrue(widths.issubset({0.75, 1.5, 2.25, 3.0}), f"{st}: unexpected quantized rule widths {sorted(widths)}")

    def test_surface_header_wrap_swiss_h2_and_consulting_header(self) -> None:
        data = self._dom_metrics(STYLE_IDS)
        for st, m in data.items():
            with self.subTest(style=st):
                self.assertEqual(m["headerBreakInside"], "avoid")
                self.assertEqual(m["titleWrap"], "pretty")
                if m["numBreakAfter"] is not None:
                    self.assertEqual(m["numBreakAfter"], "avoid")
        # editorial surface is warm paper (#fbf8f3), not hard-coded white, and covers page margins too.
        self.assertNotEqual(data["editorial"]["bodyBg"], "rgb(255, 255, 255)")
        self.assertEqual(data["editorial"]["bodyBg"], "rgb(251, 248, 243)")
        ed_pdf = self.roots["editorial"] / "build" / "draft.pdf"
        with fitz.open(ed_pdf) as doc:
            page = doc[1]
            pix = page.get_pixmap(dpi=72)
            corner_i = 4 * pix.stride + 4 * pix.n
            corner_rgb = tuple(pix.samples[corner_i : corner_i + 3])
            self.assertNotEqual(corner_rgb, (255, 255, 255), "editorial paper tint must reach page margins via @page background")
            self.assertGreater(corner_rgb[0], 240)
        self.assertEqual(data["swiss-minimal"]["h2BorderTopW"], 0.0)
        self.assertGreater(data["swiss-minimal"]["h2PaddingTop"], 0.0)


class CoverSubtitleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-wave1-sub-")
        cls.tmp = Path(cls.tmp_obj.name)

        def job(st: str) -> tuple[str, Path]:
            content = {
                "00-cover.md": (
                    f"---\nrole: cover\nsubtitle: {COVER_SUBTITLE_LONG}\nkicker: 2026 年度技术白皮书\n---\n\n# {COVER_TITLE_LONG}\n"
                )
            }
            root = setup_project(cls.tmp / st, f"cov-{st}", style=st, content=content)
            pipeline.render_draft(project_mod.load(root))
            return st, root / "build" / "draft.pdf"

        with ThreadPoolExecutor(max_workers=3) as pool:
            cls.pdfs = dict(pool.map(job, STYLE_IDS))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def test_long_subtitle_has_no_two_char_tail(self) -> None:
        for st, pdf_path in self.pdfs.items():
            with self.subTest(style=st), fitz.open(pdf_path) as doc:
                lines = []
                for b in doc[0].get_text("dict").get("blocks", []):
                    if b.get("type") != 0:
                        continue
                    for line in b.get("lines") or []:
                        spans = [s for s in (line.get("spans") or []) if s.get("text")]
                        if not spans:
                            continue
                        size = float(spans[0]["size"])
                        text = "".join(str(s["text"]) for s in spans).strip()
                        y0 = min(float(s["bbox"][1]) for s in spans)
                        x0 = min(float(s["bbox"][0]) for s in spans)
                        lines.append((y0, x0, size, text))
                sub_lines = [t for _, _, size, t in sorted(lines) if 11.0 <= size <= 14.5 and "2026" not in t]
                self.assertTrue(sub_lines, f"{st}: cover subtitle lines not found")
                joined = "".join(sub_lines)
                self.assertEqual(joined, COVER_SUBTITLE_LONG, f"{st}: subtitle characters lost or reordered: {sub_lines}")
                self.assertGreaterEqual(len(sub_lines[-1]), 3, f"{st}: subtitle has a short last line: {sub_lines[-1]!r}")
                self.assertNotEqual(sub_lines[-1], "维护", f"{st}: 2-character tail 维护 still present: {sub_lines}")


class BrandCoverMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-wave1-brand-")
        cls.tmp = Path(cls.tmp_obj.name)
        cls.combos = [
            ("northwind", "technical-deepdive"),
            ("northwind", "editorial"),
            ("verdant", "technical-deepdive"),
            ("verdant", "editorial"),
            ("northwind", "standard"),
            ("verdant", "standard"),
        ]

        def job(pair: tuple[str, str]) -> tuple[str, dict[str, Any]]:
            brand, st = pair
            key = f"{brand}+{st}"
            root = setup_project(
                cls.tmp / key.replace("+", "-"),
                f"{brand}-{st}",
                style=st,
                brand=brand,
                content={"00-cover.md": f"---\nrole: cover\nsubtitle: {COVER_SUBTITLE_LONG}\nkicker: 2026 年度联合报告\n---\n\n# {COVER_TITLE_MAIN}\n"},
            )
            receipt = pipeline.quick_verify(project_mod.load(root))
            return key, {"root": root, "receipt": receipt}

        with ThreadPoolExecutor(max_workers=3) as pool:
            cls.results = dict(pool.map(job, cls.combos))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def test_brand_combos_pass_quick_verify_and_kicker_contrast(self) -> None:
        dom_by_key: dict[str, dict[str, Any]] = {}
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            try:
                page = browser.new_page(viewport={"width": 1200, "height": 1600})
                for key, info in self.results.items():
                    page.goto((info["root"] / "build" / "document.html").as_uri())
                    page.wait_for_timeout(120)
                    dom_by_key[key] = page.evaluate(
                        """() => {
                        const k = document.querySelector('.cover-kicker');
                        const s = document.querySelector('.section[data-role="cover"]');
                        const logo = document.querySelector('.cover-logo');
                        return {
                          kickerColor: getComputedStyle(k).color,
                          coverBg: getComputedStyle(s).backgroundColor,
                          logoBg: getComputedStyle(logo).backgroundColor,
                        };
                        }"""
                    )
            finally:
                browser.close()

        for key, info in self.results.items():
            receipt = info["receipt"]
            summary = receipt.get("summary", {})
            with self.subTest(combo=key):
                self.assertEqual(receipt.get("status"), "passed", f"{key}: {receipt.get('errors')} {receipt.get('warnings')}")
                self.assertEqual(summary.get("errors"), 0)
                self.assertEqual(summary.get("warnings"), 0)
                m = dom_by_key[key]
                kc = parse_css_color(m["kickerColor"])
                bg = parse_css_color(m["coverBg"])
                ratio = contrast_ratio(kc[:3], bg[:3])
                self.assertGreaterEqual(ratio, 4.5, f"{key}: kicker contrast {ratio:.2f} < 4.5")
                logo_c = parse_css_color(m["logoBg"])
                self.assertGreater(logo_c[3], 0.5, f"{key}: cover logo badge background missing")

    def test_brand_workspaces_validate_cleanly(self) -> None:
        for brand in ("northwind", "verdant"):
            with self.subTest(brand=brand):
                receipt = run_cli(
                    SCRIPTS / "template_tool.py", "validate", str(BRANDS_DIR / brand), "--kind", "brand", "--json",
                )
                self.assertTrue(receipt.get("ok"), receipt)
                self.assertEqual(receipt.get("problems", []), [])


if __name__ == "__main__":
    unittest.main()
