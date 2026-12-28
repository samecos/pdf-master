# -*- coding: utf-8 -*-
"""Regression tests for Wave-2 aesthetic fixes (CJK bold stack, punctuation @font-face, dark tokens, closed schema, theme fonts).

Run from the repository root:
    python -B -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_style_wave2.py" -v
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import fitz

SCRIPTS = Path(__file__).resolve().parent.parent
SKILL_DIR = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import template_tool  # noqa: E402
from pdfm import browser, builder, checks_dom, pipeline, theme as theme_module, tokens  # noqa: E402
from pdfm import project as project_mod  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

STYLES_DIR = SKILL_DIR / "templates" / "styles"
BRANDS_DIR = SKILL_DIR / "templates" / "brands"
STYLE_IDS = ["standard", "academic", "consulting-decision", "editorial", "swiss-minimal", "technical-deepdive"]
WINDOWS_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"

STRONG_MARKER = "中文真粗体强调效果"
PUNCT_SAMPLE_CHARS = "，。“”‘’…—·《》（）：！？、"


def rel_luminance(rgb: tuple[float, float, float]) -> float:
    def channel(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def rgb_contrast(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    l1, l2 = rel_luminance(a), rel_luminance(b)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def parse_rgb(css_color: str) -> tuple[float, float, float]:
    nums = re.findall(r"[-0-9.]+", css_color)
    return float(nums[0]), float(nums[1]), float(nums[2])


def hex_rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def run_cli(*args: Any, timeout: int = 240) -> dict[str, Any]:
    """Run a repository script CLI with --json; keep stdout JSON separate from stderr."""
    cmd = [sys.executable, "-B", *[str(a) for a in args]]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(tempfile.gettempdir()), env=env, timeout=timeout,
    )
    if proc.returncode != 0:
        raise AssertionError(f"CLI failed ({proc.returncode}): {args}\n{proc.stdout}\n{proc.stderr}")
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def make_project(
    parent: Path,
    name: str,
    *,
    style: str | None = None,
    brand: str | None = None,
    content: dict[str, str],
    overrides_css: str = "",
    title: str = "中文排印与 token 验证",
) -> project_mod.Project:
    proj = project_mod.init(name, mode="quick", page_format="A4", directory=parent, language="zh-CN")
    proj.data["document"]["title"] = title
    proj.save()
    roots: dict[str, Path] = {}
    if style is not None:
        roots["style"] = STYLES_DIR / style
    if brand is not None:
        roots["brand"] = BRANDS_DIR / brand
    if roots:
        template_tool.apply_layers(proj, roots, False)
    theme_module.ensure(proj.theme)
    for old in proj.content.glob("*.md"):
        old.unlink()
    for fname, text in content.items():
        (proj.content / fname).write_text(text, encoding="utf-8")
    if overrides_css:
        overrides = proj.theme / "overrides.css"
        prev = overrides.read_text(encoding="utf-8") if overrides.is_file() else ""
        overrides.write_text(prev + ("\n" if prev else "") + overrides_css + "\n", encoding="utf-8")
    return project_mod.load(proj.root)


def cjk_ink_per_em2(page: fitz.Page, span: dict[str, Any]) -> float:
    pix = page.get_pixmap(dpi=288, clip=fitz.Rect(span["bbox"]), colorspace=fitz.csGRAY, alpha=False)
    dark = sum(1 for b in pix.samples if b < 160)
    n_cjk = max(1, sum(1 for ch in span["text"] if "\u4e00" <= ch <= "\u9fff"))
    return dark / (n_cjk * span["size"] ** 2)


def font_entry_for_span(page: fitz.Page, span_font: str) -> tuple[Any, ...] | None:
    for f in page.get_fonts(full=True):
        basefont = f[3]
        if basefont.split("+", 1)[-1] == span_font or span_font in basefont:
            return f
    return None


class TokenSchemaWave2Tests(unittest.TestCase):
    def test_validate_accepts_defaults_and_with_derived(self) -> None:
        base = tokens.default_tokens()
        tokens.validate(base)
        derived = tokens.with_derived(copy.deepcopy(base))
        tokens.validate(derived)
        css = tokens.css_variables(derived)
        self.assertIn("--color-dark-bg:", css)
        self.assertIn("--font-strong:", css)
        for var in ("--font-body", "--font-heading", "--font-strong"):
            line = next(ln for ln in css.splitlines() if ln.strip().startswith(var + ":"))
            self.assertIn('"Pdfm Punct"', line)
        mono_line = next(ln for ln in css.splitlines() if ln.strip().startswith("--font-mono:"))
        self.assertNotIn("Pdfm Punct", mono_line)

    def test_closed_keys_and_types_raise_theme_invalid(self) -> None:
        bad_cases: list[Any] = [
            {"spacing": {"paragraph_gap": 4}},
            {"typography": {"scale": {"subtitle": 12}}},
            {"typography": {"heading": {"size": 20}}},
            {"typography": {"heading": {"weight": True}}},
            {"typography": {"heading": {"weight": 1250}}},
            {"typography": {"heading": {"family": ""}}},
            {"typography": {"body": {"line_height": 0.5}}},
            {"color": {"brand_tint": "#112233"}},
            {"color": {"surface_alt": "red"}},
            {"color": "red"},
            {"bogus_top": 1},
            {"page": "bad"},
            {"page": {"margin": {"top": "20"}}},
            {"page": {"margin": {"top": 100}}},
            {"page": {"orientation": "diagonal"}},
            {"running": {"header_left": 123}},
            {"running": {"header_left": "{page}"}},
            {"running": {"header_left": "{document.titel}"}},
            {"running": {"footer_center": "{page_label"}},
            {"running": {"footer_center": "extra }}"}},
            {"running": {"color": "#8a9099"}},
            {"running": {"size": 6}},
            {"running": {"size": 12}},
            {"running": {"size": True}},
            {"running": {"rule": "false"}},
            {"running": {"font": "SimSun, serif"}},
            {"running": {"font": ""}},
            {"page_labels": {}},
            {"page_labels": ["x"]},
            {"page_labels": [{"role": "chapter", "style": "D", "prefix": "A-"}]},
            {"page_labels": [{"role": "not_a_role", "style": "D"}]},
            {"page_labels": [{"role": "chapter", "style": "X"}]},
            {"page_labels": [{"role": "chapter", "style": "D", "start": 0}]},
            {"page_labels": [{"role": "chapter", "style": "D", "start": True}]},
            {"page_labels": [{"role": "chapter", "style": "D", "start": "3"}]},
            {"toc": {"depth": 4}},
            {"toc": {"depth": True}},
            {"toc": {"leader": "yes"}},
            {"outline": {"depth": 0}},
            {"outline": {"exclude_roles": ["unknown_role"]}},
            {"cover": {"pad_x": -1}},
            {"figures": {"min_dpi": 10}},
            {"numbering": {"chapter": "letters"}},
            ["not", "a", "dict"],
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(PdfmError) as ctx:
                    tokens.validate(bad)
                self.assertEqual(ctx.exception.code, "theme_invalid")

    def test_unknown_key_error_hint_lists_valid_keys(self) -> None:
        with self.assertRaises(PdfmError) as ctx:
            tokens.validate({"color": {"brand_tint": "#112233"}})
        self.assertIsNotNone(ctx.exception.hint)
        self.assertIn("surface_alt", ctx.exception.hint)

    def test_running_color_checked_against_explicit_surface_alt(self) -> None:
        # #5b6169 is fine on white but < 4.5 on a mid-grey explicit surface_alt.
        self.assertLess(tokens.contrast_ratio("#5b6169", "#b0b0b0"), 4.5)
        self.assertGreaterEqual(tokens.contrast_ratio("#5b6169", "#ffffff"), 4.5)
        with self.assertRaises(PdfmError) as ctx:
            tokens.validate({"color": {"surface_alt": "#b0b0b0"}})
        self.assertEqual(ctx.exception.code, "theme_invalid")
        tokens.validate({"color": {"surface_alt": "#b0b0b0"}, "running": {"color": "#1c1e21"}})

    def test_page_labels_valid_entries_accepted(self) -> None:
        tokens.validate({"page_labels": [
            {"role": "frontmatter", "style": "r", "start": 1},
            {"role": "chapter", "style": "D"},
            {"role": "chapter", "style": "none"},
        ]})


class DerivedTokensAndSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-w2-save-")
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def test_surface_alt_derives_at_four_percent_ink(self) -> None:
        t = tokens.default_tokens()
        t["color"]["ink"] = "#102030"
        for surface in ("#f0f4f8", "#ffffff", "#e8f0e8"):
            t["color"]["surface"] = surface
            derived = tokens.with_derived(copy.deepcopy(t))
            expected = tokens.mix("#102030", surface, 0.04)
            self.assertEqual(derived["color"]["surface_alt"], expected)
            self.assertEqual(derived["cover"]["background"], expected)

    def test_explicit_accent_soft_and_surface_alt_survive_save_load(self) -> None:
        theme_dir = self.tmp / "theme"
        t = tokens.default_tokens()
        t["color"]["accent_soft"] = "#123456"
        t["color"]["surface_alt"] = "#eeeeee"
        tokens.save(theme_dir, t)
        raw = json.loads((theme_dir / "theme.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["color"]["accent_soft"], "#123456")
        self.assertEqual(raw["color"]["surface_alt"], "#eeeeee")

        t2 = tokens.load(theme_dir)
        t2["color"]["surface"] = "#dfe8df"
        tokens.save(theme_dir, t2)
        loaded = tokens.load(theme_dir)
        self.assertEqual(loaded["color"]["accent_soft"], "#123456")
        self.assertEqual(loaded["color"]["surface_alt"], "#eeeeee")

    def test_derived_only_keys_never_written_to_disk(self) -> None:
        theme_dir = self.tmp / "fresh_theme"
        path = theme_module.ensure(theme_dir)
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("width_mm", raw.get("page", {}))
        self.assertNotIn("height_mm", raw.get("page", {}))
        for k in ("surface_alt", "accent_soft", *tokens.DARK_COLOR_KEYS):
            self.assertNotIn(k, raw["color"], k)
        self.assertNotIn("background", raw["cover"])
        self.assertNotIn("ink", raw["cover"])

        loaded = tokens.load(theme_dir)
        self.assertEqual(loaded["color"]["surface_alt"],
                         tokens.mix(loaded["color"]["ink"], loaded["color"]["surface"], 0.04))
        tokens.save(theme_dir, tokens.with_derived(tokens.load(theme_dir)))
        first_bytes = path.read_bytes()
        tokens.save(theme_dir, tokens.load(theme_dir))
        self.assertEqual(first_bytes, path.read_bytes(), "save/load round-trip must be idempotent")
        raw2 = json.loads(path.read_text(encoding="utf-8"))
        for k in tokens.DARK_COLOR_KEYS:
            self.assertNotIn(k, raw2["color"])
        self.assertNotIn("width_mm", raw2["page"])

    def test_save_rejects_unknown_keys_instead_of_silently_dropping(self) -> None:
        with self.assertRaises(PdfmError) as ctx:
            tokens.save(self.tmp / "t", {"color": {"not_a_token": "#123456"}})
        self.assertEqual(ctx.exception.code, "theme_invalid")

    def test_dark_palette_contrast_and_on_accent(self) -> None:
        d = tokens.with_derived(tokens.default_tokens())["color"]
        for fg in ("dark_ink", "dark_muted", "dark_link", "dark_accent", "dark_warn", "dark_risk", "dark_ok"):
            self.assertGreaterEqual(tokens.contrast_ratio(d[fg], d["dark_bg"]), 4.5, fg)
            self.assertGreaterEqual(tokens.contrast_ratio(d[fg], d["dark_panel"]), 4.5, fg)
        self.assertGreaterEqual(tokens.contrast_ratio(d["dark_on_accent"], d["dark_accent"]), 4.5)


class PunctuationFaceTests(unittest.TestCase):
    def test_unicode_range_syntax_and_codepoint_selection(self) -> None:
        css = tokens.punctuation_font_css()
        self.assertIs(css, tokens.punctuation_font_css(), "punctuation font CSS must be cached")
        if not css:
            self.skipTest("No installed static CJK font covers the punctuation ranges")
        self.assertIn('"Pdfm Punct"', css)
        self.assertNotIn("url(", css)
        self.assertIn("local(", css)
        m = re.search(r"unicode-range:\s*([^;]+);", css)
        self.assertIsNotNone(m)
        parts = [p.strip() for p in m.group(1).split(",")]
        self.assertTrue(parts)
        covered: set[int] = set()
        for part in parts:
            self.assertRegex(part, r"^U\+[0-9A-Fa-f]+(-[0-9A-Fa-f]+)?$",
                             f"bad unicode-range token {part!r} (second U+ drops descriptor in Chromium)")
            nums = part[2:].split("-")
            lo = int(nums[0], 16)
            hi = int(nums[1], 16) if len(nums) == 2 else lo
            covered.update(range(lo, hi + 1))
        for cp in (0x201C, 0x201D, 0x2026, 0x3001, 0xFF0C, 0xFF1A, 0xFF1F):
            self.assertIn(cp, covered)
        for cp in (0x201B, 0x41, 0x61, 0x30, 0x2C, 0x28):
            self.assertNotIn(cp, covered, f"codepoint U+{cp:04X} must stay out of the CJK punct split")
        self.assertIn("100 500", css)
        self.assertIn("600 900", css)

    def test_punct_font_prepended_to_heading_and_strong(self) -> None:
        css = tokens.css_variables(tokens.with_derived(tokens.default_tokens()))
        for var in ("--font-body", "--font-heading", "--font-strong"):
            line = next(ln for ln in css.splitlines() if ln.strip().startswith(var + ":"))
            value = line.split(":", 1)[1].strip()
            self.assertTrue(value.startswith('"Pdfm Punct",'), f"{var} must start with Pdfm Punct: {value}")


class FontUrlAndFaceBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-w2-url-")
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def test_rewrite_font_urls_contract(self) -> None:
        cases = {
            'url("theme/fonts/a.ttf")': 'url("../theme/fonts/a.ttf")',
            "url('theme/fonts/a.ttf')": "url('../theme/fonts/a.ttf')",
            "url(theme/fonts/sub/a.ttf)": "url(../theme/fonts/sub/a.ttf)",
            'url("theme\\fonts\\a.ttf")': 'url("../theme/fonts/a.ttf")',
            'url("data:font/ttf;base64,AAAA")': 'url("data:font/ttf;base64,AAAA")',
            'url("https://example.com/a.ttf")': 'url("https://example.com/a.ttf")',
            'url("../theme/fonts/a.ttf")': 'url("../theme/fonts/a.ttf")',
            'url("theme/fonts/../secret.ttf")': 'url("theme/fonts/../secret.ttf")',
            'url("/abs/a.ttf")': 'url("/abs/a.ttf")',
            'url("#grad")': 'url("#grad")',
        }
        for src, expected in cases.items():
            self.assertEqual(builder._rewrite_font_urls(src), expected, src)

    def test_theme_font_face_css_skips_bad_and_vf_and_ttc(self) -> None:
        if not (WINDOWS_FONTS / "Deng.ttf").is_file():
            self.skipTest("Deng.ttf not installed")
        proj = make_project(self.tmp, "faces", content={
            "00-cover.md": "---\nrole: cover\n---\n\n# 字体测试封面\n",
            "10-body.md": "---\nrole: chapter\ntitle: 正文\n---\n\n正文段落。\n",
        })
        fdir = theme_module.fonts_dir(proj.theme)
        fdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WINDOWS_FONTS / "Deng.ttf", fdir / "copy-a.ttf")
        shutil.copy2(WINDOWS_FONTS / "Deng.ttf", fdir / "copy-b.ttf")
        (fdir / "broken.ttf").write_bytes(b"font-v1 not real bytes")
        shutil.copy2(WINDOWS_FONTS / "msyh.ttc", fdir / "coll.ttc")
        if (WINDOWS_FONTS / "NotoSansSC-VF.ttf").is_file():
            shutil.copy2(WINDOWS_FONTS / "NotoSansSC-VF.ttf", fdir / "var.ttf")

        import warnings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            css = builder._theme_font_face_css(proj)
        unclosed = [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)]
        self.assertEqual(unclosed, [], f"font handles leaked on bad files: {unclosed}")
        self.assertIn('font-family: "DengXian"', css)
        self.assertEqual(css.count("font-family:"), 1, "same (family, weight, style) must dedupe to one rule")
        self.assertIn('format("truetype")', css)
        self.assertIn('url("theme/fonts/', css)
        self.assertNotIn("msyh", css)
        self.assertNotIn("Noto", css)
        self.assertNotIn("broken", css)

        # build(write=False) must not touch disk, and overrides.css must come after generated faces.
        before = {p.relative_to(proj.root).as_posix() for p in proj.root.rglob("*")}
        manifest = builder.build(proj, write=False)
        after = {p.relative_to(proj.root).as_posix() for p in proj.root.rglob("*")}
        self.assertEqual(before, after, "build(write=False) must not create or modify files on disk")
        self.assertIn("inputs", manifest)


class DomFontCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-w2-dom-")
        cls.tmp = Path(cls.tmp_obj.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def _font_issues(self, proj: project_mod.Project) -> list[dict[str, Any]]:
        manifest = builder.build(proj)
        issues = checks_dom.run(proj, manifest)
        return [i for i in issues if i["code"] in ("font_face_load_failed", "cjk_bold_ineffective")]

    def test_clean_typography_triggers_neither_check(self) -> None:
        proj = make_project(self.tmp / "clean", "clean", content={
            "00-cover.md": "---\nrole: cover\n---\n\n# 测试封面\n",
            "10-body.md": (
                "---\nrole: chapter\ntitle: 测试章\n---\n\n"
                "正文普通文本包含<strong>强调词语</strong>与中文标点“引号”、省略号……。\n\n"
                "<p class=\"lead\">导语段落也有<strong>强调</strong>与（括号）。</p>\n"
            ),
        })
        self.assertEqual(self._font_issues(proj), [])

    def test_cjk_bold_ineffective_simulated_simsun700_and_weight500(self) -> None:
        proj = make_project(
            self.tmp / "simsun700", "simsun700",
            overrides_css=".lead { font-family: SimSun, serif !important; font-weight: 700 !important; }",
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 测试封面\n",
                "10-body.md": (
                    "---\nrole: chapter\ntitle: 第一章\n---\n\n"
                    '<p class="lead">第一段伪粗汉字测试</p>\n\n<p class="lead">第二段伪粗汉字测试</p>\n'
                ),
                "20-more.md": (
                    "---\nrole: chapter\ntitle: 第二章\n---\n\n"
                    '<p class="lead">另一章节的伪粗汉字测试</p>\n'
                ),
            },
        )
        issues = self._font_issues(proj)
        self.assertEqual(len(issues), 2, f"expected one merged warning per section, got {issues}")
        for it in issues:
            self.assertEqual(it["code"], "cjk_bold_ineffective")
            self.assertEqual(it["severity"], "warning")
        msgs = sorted(it["message"] for it in issues)
        self.assertIn("2 element(s)", msgs[0] + msgs[1])
        self.assertTrue(any("1 element(s)" in m for m in msgs))

        proj500 = make_project(
            self.tmp / "w500", "w500",
            overrides_css=".lead { font-family: SimSun, serif !important; font-weight: 500 !important; }",
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 测试封面\n",
                "10-body.md": "---\nrole: chapter\ntitle: 章节\n---\n\n<p class=\"lead\">字重五百不应当报警</p>\n",
            },
        )
        self.assertEqual(self._font_issues(proj500), [])

    def test_font_face_load_failed_only_for_used_error_faces(self) -> None:
        proj = make_project(
            self.tmp / "badface", "badface",
            overrides_css=(
                '@font-face { font-family: "UsedMissingFace"; src: local("NoSuchFontFamilyAbc123"); }\n'
                '@font-face { font-family: "UnusedMissingFace"; src: local("NoSuchFontFamilyDef456"); }\n'
                '.lead { font-family: "UsedMissingFace", SimSun; }'
            ),
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 封面\n",
                "10-body.md": "---\nrole: chapter\ntitle: 章节\n---\n\n<p class=\"lead\">这句话使用加载失败的字体族</p>\n",
            },
        )
        issues = self._font_issues(proj)
        self.assertEqual(len(issues), 1, issues)
        self.assertEqual(issues[0]["code"], "font_face_load_failed")
        self.assertEqual(issues[0]["severity"], "error")
        self.assertIn("UsedMissingFace", issues[0]["message"])
        self.assertNotIn("UnusedMissingFace", issues[0]["message"])


class Wave2QuickVerifyAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-wave2-styles-")
        cls.tmp = Path(cls.tmp_obj.name)
        cover = "---\nrole: cover\ntitle: 文档生成系统评估报告\nsubtitle: 面向智能体与人类协作的排版流水线\nkicker: 2026 年度排版专项报告\n---\n\n# 文档生成系统评估报告\n"
        toc = "---\nrole: frontmatter\ntitle: 目录\ntoc: false\n---\n\n<!-- pdfm:toc -->\n"
        body1 = (
            "---\nrole: chapter\ntitle: 系统架构与核心机制\nkicker: 架构\n---\n\n"
            f"文档生成系统强调**{STRONG_MARKER}**与西文 Bold 的协同表现，引号“中文弯引号”与‘单引号’、省略号……、破折号——、间隔号·居中、书名号《排版规范》，以及（括号）：冒号；分号，逗号。句号！叹号？问号、顿号混排在同一段里观察全角宽度。\n\n"
            "第二段继续保持正文 400 常规字重，确保中文标点落在全角位置而西文 English words and 123 numbers 留在西文字体中，不产生 Type 3 字体。\n\n"
            "再补一句<strong>（加粗括号）与“粗引号”</strong>确认粗体标点也是全角宽度。\n\n"
            "> 楷体或衬线引用块中的中文内容带有<strong>强调词语</strong>，引号“引用内弯引号”也要正常全角。\n\n"
            "## 二级标题与层次\n\n"
            "| 类别 | 数值 |\n| --- | ---: |\n| 甲类项目 | 12.5% |\n\n"
            '<div class="callout" data-kind="info"><p class="callout-title">信息提示标题</p><p>正文说明包含<strong>重点强调</strong>与“引号”。</p></div>\n\n'
            "```\n代码注释中文：配置项（端口）= 8080；“就绪”状态检查……完成。\ndef foo(a, b): return (a, b)\n```\n"
        )
        dark = (
            "---\nrole: chapter\ntitle: 暗底变体全组件检验\nvariant: dark\n---\n\n"
            "暗底正文段落包含<strong>深色底强调文字</strong>与中文标点“引号”和省略号……。\n\n"
            '<div class="callout" data-kind="info"><p class="callout-title">暗底信息</p><p>暗底信息正文。</p></div>\n\n'
            '<div class="kpi-row" data-cols="2"><div class="kpi"><p class="kpi-value">88%</p><p class="kpi-label">暗底指标</p></div></div>\n'
        )
        contents = {
            "00-cover.md": cover,
            "01-toc.md": toc,
            "10-body.md": body1,
            "20-dark.md": dark,
        }
        roots = {
            st: make_project(cls.tmp / st, f"{st}测试", style=st, content=contents)
            for st in STYLE_IDS
        }

        def verify(item: tuple[str, project_mod.Project]) -> tuple[str, dict[str, Any]]:
            st, proj = item
            return st, pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)

        with ThreadPoolExecutor(max_workers=3) as pool:
            cls.reports = dict(pool.map(verify, roots.items()))
        cls.roots = roots

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def _open_pdf(self, st: str) -> fitz.Document:
        root = self.roots[st].root
        pdf = root / "exports" / "draft.pdf"
        if not pdf.is_file():
            pdf = root / "build" / "draft.pdf"
        return fitz.open(pdf)

    def test_all_six_styles_pass_zero_errors_zero_warnings_zero_type3(self) -> None:
        for st in STYLE_IDS:
            rep = self.reports[st]
            with self.subTest(style=st):
                self.assertEqual(rep.get("status"), "passed", f"{st}: {rep.get('errors')} {rep.get('warnings')}")
                self.assertEqual(rep.get("summary", {}).get("errors"), 0)
                self.assertEqual(rep.get("summary", {}).get("warnings"), 0)
                with self._open_pdf(st) as doc:
                    types = {f[2] for page in doc for f in page.get_fonts(full=True)}
                self.assertNotIn("Type3", types, f"{st}: unexpected Type 3 fonts")
                self.assertEqual(types, {"Type0"}, f"{st}: expected only Type0 fonts, got {types}")

    def test_strong_cjk_embeds_real_bold_subset_with_higher_ink(self) -> None:
        for st in STYLE_IDS:
            with self.subTest(style=st), self._open_pdf(st) as doc:
                found = False
                for page in doc:
                    for b in page.get_text("dict")["blocks"]:
                        for line in b.get("lines", []):
                            spans = line["spans"]
                            for i, s in enumerate(spans):
                                if STRONG_MARKER in s["text"] and i > 0:
                                    found = True
                                    self.assertIn("Bold", s["font"], f"{st}: {s['font']} is not a bold font")
                                    self.assertTrue(s["flags"] & 16, f"{st}: span flags {s['flags']} lack bold bit")
                                    f_entry = font_entry_for_span(page, s["font"])
                                    self.assertIsNotNone(f_entry, f"{st}: no PDF font entry for {s['font']}")
                                    self.assertEqual(f_entry[2], "Type0")
                                    self.assertIn("Bold", f_entry[3])
                                    self.assertIn("+", f_entry[3], f"{st}: strong font {f_entry[3]} is not subsetted")
                                    ratio = cjk_ink_per_em2(page, s) / cjk_ink_per_em2(page, spans[i - 1])
                                    self.assertGreaterEqual(ratio, 1.35, f"{st}: strong/body ink ratio {ratio:.2f} too low")
                self.assertTrue(found, f"{st}: strong marker not found in PDF")

    def test_cjk_punctuation_advances_fullwidth_and_routes_off_latin(self) -> None:
        for st in STYLE_IDS:
            with self.subTest(style=st), self._open_pdf(st) as doc:
                checked = 0
                bold_punct_seen = 0
                for page in list(doc)[1:]:
                    for b in page.get_text("rawdict")["blocks"]:
                        if b.get("type") != 0:
                            continue
                        block_txt = "".join(ch["c"] for l in b.get("lines", []) for s in l["spans"] for ch in s["chars"])
                        if not any(k in block_txt for k in ("中文弯引号", "粗引号", "暗底正文")):
                            continue
                        for l in b.get("lines", []):
                            lchars = [(sp["font"], sp["size"], ch) for sp in l.get("spans", []) for ch in sp["chars"]]
                            han_steps = []
                            for i in range(len(lchars) - 1):
                                _, sz, ch = lchars[i]
                                step = (lchars[i + 1][2]["origin"][0] - ch["origin"][0]) / sz
                                if "\u4e00" <= ch["c"] <= "\u9fff" and 0.5 < step < 1.5:
                                    han_steps.append(step)
                            if not han_steps:
                                continue
                            med = statistics.median(han_steps)
                            for i in range(len(lchars) - 1):
                                font, _, ch = lchars[i]
                                if ch["c"] in PUNCT_SAMPLE_CHARS:
                                    checked += 1
                                    step = (lchars[i + 1][2]["origin"][0] - ch["origin"][0]) / lchars[i][1]
                                    ratio = step / med
                                    self.assertGreaterEqual(ratio, 0.90, f"{st}: {ch['c']} step {step:.3f}em vs Han {med:.3f}em in {font}")
                                    self.assertLessEqual(ratio, 1.10, f"{st}: {ch['c']} step {step:.3f}em vs Han {med:.3f}em")
                                    self.assertIn(font, ("SimSun", "MicrosoftYaHei-Bold", "KaiTi"), f"{st}: {ch['c']} in {font}")
                                    if "Bold" in font:
                                        bold_punct_seen += 1
                self.assertGreaterEqual(checked, 6, f"{st}: too few punctuation glyphs checked")
                self.assertGreater(bold_punct_seen, 0, f"{st}: expected bold punctuation inside strong runs")

    def test_academic_kaiti_quote_embeds_type0_not_type3(self) -> None:
        with self._open_pdf("academic") as doc:
            found_kaiti = False
            for page in doc:
                for f in page.get_fonts(full=True):
                    if "KaiTi" in f[3]:
                        found_kaiti = True
                        self.assertEqual(f[2], "Type0")
                        self.assertEqual(f[1], "ttf")
            self.assertTrue(found_kaiti, "academic KaiTi quote must embed static KaiTi as Type0 ttf")

    def test_dark_variant_uses_derived_dark_tokens_without_self_reference(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser_obj = None
            for kwargs in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
                try:
                    browser_obj = pw.chromium.launch(**kwargs)
                    break
                except Exception:
                    continue
            self.assertIsNotNone(browser_obj, "Chromium not available")
            try:
                page = browser_obj.new_page(viewport={"width": 1200, "height": 1600})
                for st in STYLE_IDS:
                    with self.subTest(style=st):
                        page.goto((self.roots[st].root / "build" / "document.html").as_uri())
                        page.wait_for_timeout(80)
                        metrics = page.evaluate(
                            """() => {
                            const sec = document.querySelector('.section[data-variant="dark"]');
                            if (!sec) return null;
                            const p = sec.querySelector('.section-body p');
                            const s = sec.querySelector('.section-body strong');
                            return {
                              bg: getComputedStyle(sec).backgroundColor,
                              fg: getComputedStyle(p).color,
                              strongColor: s ? getComputedStyle(s).color : null,
                              surfaceVar: getComputedStyle(sec).getPropertyValue('--color-surface').trim(),
                            };
                            }"""
                        )
                        self.assertIsNotNone(metrics)
                        self.assertTrue(metrics["surfaceVar"])
                        self.assertNotIn("var(", metrics["surfaceVar"])
                        ratio = rgb_contrast(parse_rgb(metrics["fg"]), parse_rgb(metrics["bg"]))
                        self.assertGreaterEqual(ratio, 7.0, f"{st}: dark body contrast {ratio:.2f} too low")
                        self.assertLess(rel_luminance(parse_rgb(metrics["bg"])), 0.15)
            finally:
                browser_obj.close()


class ThemeFontsEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-w2-theme-fonts-")
        self.tmp = Path(self.tmp_obj.name)
        if not (WINDOWS_FONTS / "Deng.ttf").is_file():
            self.skipTest("Deng.ttf not installed")

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def _doc_font_statuses(self, proj: project_mod.Project) -> list[dict[str, str]]:
        with browser.open_page(proj.document_html, print_media=True, viewport={"width": 794, "height": 1123}) as (page, _):
            return page.evaluate(
                "() => Array.from(document.fonts).map(f => ({family: f.family, status: f.status, weight: String(f.weight)}))"
            )

    def test_custom_font_url_passes_static_and_embeds(self) -> None:
        proj = make_project(
            self.tmp, "customfont",
            overrides_css=(
                '@font-face { font-family: "Wave2 Private Face"; '
                'src: url("theme/fonts/custom-body.ttf") format("truetype"); font-weight: 400; font-style: normal; }\n'
                '.lead { font-family: "Wave2 Private Face", serif; }'
            ),
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 自定义字体封面\n",
                "10-body.md": (
                    "---\nrole: chapter\ntitle: 自定义字体章\n---\n\n"
                    '<p class="lead">自定义字体验证段落文字</p>\n\n正文<strong>粗体对照</strong>。\n'
                ),
            },
        )
        fdir = theme_module.fonts_dir(proj.theme)
        fdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WINDOWS_FONTS / "Deng.ttf", fdir / "custom-body.ttf")
        (fdir / "broken.ttf").write_bytes(b"not a font")
        if (WINDOWS_FONTS / "NotoSansSC-VF.ttf").is_file():
            shutil.copy2(WINDOWS_FONTS / "NotoSansSC-VF.ttf", fdir / "var.ttf")

        rep = pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)
        self.assertEqual(rep.get("status"), "passed", f"{rep.get('errors')} {rep.get('warnings')}")
        self.assertEqual(rep.get("summary", {}).get("errors"), 0)
        self.assertEqual(rep.get("summary", {}).get("warnings"), 0)

        pdf_path = proj.root / "build" / "draft.pdf"
        with fitz.open(pdf_path) as doc:
            hit = False
            for page in doc:
                for b in page.get_text("dict")["blocks"]:
                    for l in b.get("lines", []):
                        for s in l["spans"]:
                            if "自定义字体验证段落文字" in s["text"]:
                                hit = True
                                self.assertIn("DengXian", s["font"])
                                entry = font_entry_for_span(page, s["font"])
                                self.assertIsNotNone(entry)
                                self.assertEqual(entry[2], "Type0")
                                self.assertEqual(entry[1], "ttf")
            self.assertTrue(hit, "custom font span not found in PDF")

        statuses = self._doc_font_statuses(proj)
        private_faces = [f for f in statuses if f["family"] == "Wave2 Private Face"]
        self.assertTrue(private_faces, statuses)
        self.assertEqual(private_faces[0]["status"], "loaded")

        # Standalone HTML inlines font URLs as data URIs.
        builder.build(project_mod.load(proj.root), standalone=True)
        html = (proj.root / "build" / "document.html").read_text(encoding="utf-8")
        self.assertIn("data:font/ttf;base64,", html)

    def test_auto_generated_font_face_alone_loads_and_embeds(self) -> None:
        proj = make_project(
            self.tmp / "auto", "auto",
            overrides_css='.lead { font-family: "DengXian", serif; }',
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 自动字体\n",
                "10-body.md": "---\nrole: chapter\ntitle: 测试\n---\n\n<p class=\"lead\">自动字体加载验证文字</p>\n",
            },
        )
        fdir = theme_module.fonts_dir(proj.theme)
        fdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WINDOWS_FONTS / "Deng.ttf", fdir / "only-auto.ttf")
        # Deliberately no hand-written @font-face: builder's generated face must be fetched.

        rep = pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)
        self.assertEqual(rep.get("status"), "passed", f"{rep.get('errors')} {rep.get('warnings')}")

        statuses = self._doc_font_statuses(proj)
        deng_faces = [f for f in statuses if f["family"] == "DengXian" and f["status"] == "loaded"]
        self.assertTrue(deng_faces, f"auto-generated DengXian @font-face must be loaded, got {statuses}")

        with fitz.open(proj.root / "build" / "draft.pdf") as doc:
            hit = False
            for page in doc:
                for b in page.get_text("dict")["blocks"]:
                    for l in b.get("lines", []):
                        for s in l["spans"]:
                            if "自动字体加载验证" in s["text"]:
                                hit = True
                                self.assertIn("DengXian", s["font"])
            self.assertTrue(hit)

    def test_broken_local_font_face_fails_quick_verify_as_error(self) -> None:
        proj = make_project(
            self.tmp / "brokenface", "brokenface",
            overrides_css=(
                '@font-face { font-family: "BrokenLocalOnly"; src: local("NoSuchFontFamilyXYZ999"); }\n'
                '.lead { font-family: "BrokenLocalOnly", serif; }'
            ),
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 坏字体封面\n",
                "10-body.md": "---\nrole: chapter\ntitle: 坏字体章\n---\n\n<p class=\"lead\">这句使用损坏字体</p>\n",
            },
        )
        rep = pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)
        self.assertEqual(rep.get("status"), "failed")
        self.assertEqual(rep.get("failed_step"), "dom")
        codes = [(e["code"], e["severity"]) for e in rep.get("errors", [])]
        self.assertIn(("font_face_load_failed", "error"), codes, rep.get("errors"))
        self.assertNotIn("font_face_load_failed", [w["code"] for w in rep.get("warnings", [])])


class TemplateIndexAndWorkspaceTests(unittest.TestCase):
    def test_all_fourteen_builtin_workspaces_validate_cleanly(self) -> None:
        jobs = []
        for kind, sub in (("style", "styles"), ("brand", "brands"), ("layout", "layouts"), ("deck", "decks")):
            base = SKILL_DIR / "templates" / sub
            for ws in sorted(base.iterdir()):
                if ws.is_dir():
                    jobs.append((kind, ws))

        self.assertEqual(len(jobs), 14, f"expected 14 built-in workspaces, got {len(jobs)}")

        def check(job: tuple[str, Path]) -> tuple[str, dict[str, Any]]:
            kind, ws = job
            res = run_cli(SCRIPTS / "template_tool.py", "validate", str(ws), "--kind", kind, "--json")
            return f"{kind}:{ws.name}", res

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = dict(pool.map(check, jobs))
        for key, res in results.items():
            with self.subTest(workspace=key):
                self.assertTrue(res.get("ok"), f"{key}: {res}")
                self.assertEqual(res.get("problems", []), [])

    def test_neutral_brand_apply_and_quick_verify(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="pdfm-w2-neutral-"))
        self.addCleanup(shutil.rmtree, base, True)
        proj = make_project(
            base, "neutralapply",
            style="standard",
            content={
                "00-cover.md": "---\nrole: cover\n---\n\n# 中性品牌封面\n",
                "10-body.md": "---\nrole: chapter\ntitle: 第一章\n---\n\n中性品牌正文包含<strong>强调</strong>。\n",
            },
        )
        res = run_cli(SCRIPTS / "template_tool.py", "apply", str(proj.root),
                      "--brand", str(BRANDS_DIR / "neutral"), "--json")
        if "ok" in res:
            self.assertTrue(res["ok"], res)
        raw = json.loads((proj.root / "theme" / "theme.json").read_text(encoding="utf-8"))
        self.assertNotIn("", raw, "empty tokens must not create an empty-string key")
        for k in tokens.DARK_COLOR_KEYS:
            self.assertNotIn(k, raw["color"])
        self.assertNotIn("width_mm", raw["page"])
        rep = pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)
        self.assertEqual(rep.get("status"), "passed", f"{rep.get('errors')} {rep.get('warnings')}")

    def test_neutral_manifest_tokens_assets_are_objects(self) -> None:
        manifest = json.loads((BRANDS_DIR / "neutral" / "brand.json").read_text(encoding="utf-8"))
        self.assertIsInstance(manifest["tokens"], dict)
        self.assertIsInstance(manifest["assets"], dict)

    def test_styles_index_summaries_match_manifests(self) -> None:
        idx_path = STYLES_DIR / "styles_index.json"
        entries = {e["id"]: e for e in json.loads(idx_path.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual(set(entries), set(STYLE_IDS))
        for sid in STYLE_IDS:
            manifest = json.loads((STYLES_DIR / sid / "style.json").read_text(encoding="utf-8"))
            entry = entries[sid]
            with self.subTest(style=sid):
                self.assertEqual(entry["summary"], manifest["summary"])
                self.assertEqual(entry["name"], manifest["name"])
                self.assertEqual(entry["version"], manifest["version"])
                self.assertEqual(entry["tags"], manifest["tags"])

    def test_academic_and_serif_font_stack_consistency(self) -> None:
        acad = json.loads((STYLES_DIR / "academic" / "style.json").read_text(encoding="utf-8"))
        self.assertEqual(acad["tokens"]["typography"]["heading"]["family"], tokens.FONT_STACKS["heading"])
        self.assertEqual(acad["tokens"]["typography"]["heading"]["weight"], 700)
        self.assertIn("黑体", acad["summary"])

        acad_md = (SKILL_DIR / "references" / "visual-styles" / "academic.md").read_text(encoding="utf-8")
        self.assertIn("bold sans-serif headings", acad_md)
        idx_md = (SKILL_DIR / "references" / "visual-styles" / "_index.md").read_text(encoding="utf-8")
        self.assertIn("bold sans headings", idx_md)

        for var in ("strong", "mono"):
            self.assertIn("Microsoft YaHei", tokens.FONT_STACKS[var])
        self.assertIn("Consolas", tokens.FONT_STACKS["mono"])
        for rel in ("styles/technical-deepdive/style.json",):
            data = json.loads((STYLES_DIR.parent / rel).read_text(encoding="utf-8"))
            self.assertIn("Microsoft YaHei", data["tokens"]["typography"]["mono"]["family"])
        for b in ("northwind", "verdant"):
            bdata = json.loads((BRANDS_DIR / b / "brand.json").read_text(encoding="utf-8"))
            self.assertIn("Microsoft YaHei", bdata["tokens"]["typography"]["mono"]["family"])

        ed = json.loads((STYLES_DIR / "editorial" / "style.json").read_text(encoding="utf-8"))
        self.assertEqual(ed["tokens"]["typography"]["heading"]["weight"], 400)
        self.assertNotIn("STZhongsong", ed["tokens"]["typography"]["heading"]["family"])
        verd = json.loads((BRANDS_DIR / "verdant" / "brand.json").read_text(encoding="utf-8"))
        self.assertEqual(verd["tokens"]["typography"]["heading"]["weight"], 400)
        self.assertNotIn("STZhongsong", verd["tokens"]["typography"]["heading"]["family"])


class BrandStyleTypographyMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="pdfm-wave2-brands-")
        cls.tmp = Path(cls.tmp_obj.name)
        content = {
            "00-cover.md": (
                "---\nrole: cover\ntitle: 文档生成系统评估报告\n"
                "subtitle: 面向智能体与人类协作的排版流水线\nkicker: 2026 年度联合报告\n---\n\n"
                "# 文档生成系统评估报告\n"
            ),
            "10-body.md": (
                "---\nrole: chapter\ntitle: 品牌组合下的中文标题与强调\n---\n\n"
                "正文段落包含<strong>中文粗体强调</strong>与标点“弯引号”、省略号……。\n\n"
                "## 二级标题中文检验\n\n### 三级标题中文检验\n\n"
                "> 引用块内中文<strong>强调</strong>与“引号”。\n\n"
                "| 指标 | 说明 |\n| --- | --- |\n| 通过率 | 中文单元格加粗检验 |\n\n"
                '<div class="callout" data-kind="info"><p class="callout-title">品牌提示标题</p><p>提示正文。</p></div>\n'
            ),
        }
        combos = [(b, s) for b in ("northwind", "verdant") for s in STYLE_IDS]
        roots = {
            (b, s): make_project(cls.tmp / f"{b}-{s}", f"{b}-{s}", style=s, brand=b, content=content)
            for b, s in combos
        }

        def verify(item: tuple[tuple[str, str], project_mod.Project]) -> tuple[tuple[str, str], dict[str, Any]]:
            key, proj = item
            return key, pipeline.quick_verify(project_mod.load(proj.root), with_preview=False)

        with ThreadPoolExecutor(max_workers=3) as pool:
            cls.reports = dict(pool.map(verify, roots.items()))
        cls.roots = roots

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp_obj.cleanup()

    def test_twelve_brand_style_pairs_pass_zero_warnings_and_no_type3(self) -> None:
        for (brand, st), rep in self.reports.items():
            with self.subTest(brand=brand, style=st):
                self.assertEqual(rep.get("status"), "passed", f"{brand}+{st}: {rep.get('errors')} {rep.get('warnings')}")
                self.assertEqual(rep.get("summary", {}).get("errors"), 0)
                self.assertEqual(rep.get("summary", {}).get("warnings"), 0)
                with fitz.open(self.roots[(brand, st)].root / "build" / "draft.pdf") as doc:
                    types = {f[2] for page in doc for f in page.get_fonts(full=True)}
                self.assertNotIn("Type3", types, f"{brand}+{st}: unexpected Type 3 fonts")


if __name__ == "__main__":
    unittest.main()
