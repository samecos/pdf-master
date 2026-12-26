# -*- coding: utf-8 -*-
"""Tests for chart_svg.py and formula_svg.py.

Run from anywhere:
    python -m unittest discover -s D:\pdf-master\skills\pdf-master\scripts\tests ^
        -t D:\pdf-master\skills\pdf-master\scripts -p "test_figures.py" -v
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from lxml import etree  # noqa: E402

import chart_svg  # noqa: E402
import formula_svg  # noqa: E402
from pdfm import project as project_mod  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
SVG = "{" + SVG_NS + "}"
PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
FORBIDDEN_TAGS = ("script", "style", "image", "foreignObject")
URL_RE = re.compile(r"https?://[^\s\"'<>]+")

XY_DATA = {
    "categories": ["Q1", "Q2", "Q3", "Q4"],
    "series": [
        {"name": "收入", "values": [12000, 15000, 9800, 12345.6]},
        {"name": "成本", "values": [7000, 8200, 6500, 9000]},
    ],
}
STACK_DATA = {
    "categories": ["A", "B", "C"],
    "series": [
        {"name": "S1", "values": [10, -4, 6]},
        {"name": "S2", "values": [3, 5, -2]},
    ],
}
DONUT_DATA = {"labels": ["直接", "间接", "其他"], "values": [55, 30, 15]}
SCATTER_DATA = {
    "series": [
        {"name": "组A", "points": [[1, 2.5], [2, 4], [3.5, 6.1]]},
        {"name": "组B", "points": [[1.5, 1], [3, 3.3]]},
    ]
}
WATERFALL_DATA = {"categories": ["期初", "收入", "成本", "其他"], "values": [100, 45, -30, -12]}


class FigureToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="pdfm-test-figures-")
        base = Path(cls._tmp.name)
        cls.inputs = base / "inputs"
        cls.inputs.mkdir(parents=True, exist_ok=True)
        cls.project = project_mod.init("figures-test", directory=base / "projects")
        cls.root = cls.project.root

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    # -- helpers -----------------------------------------------------------

    def _write(self, payload, raw: bool = False) -> Path:
        path = self.inputs / f"data-{uuid.uuid4().hex}.json"
        if raw:
            path.write_text(str(payload), encoding="utf-8")
        else:
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def chart(self, kind: str, data, *extra: str, raw: bool = False) -> dict:
        data_path = self._write(data, raw=raw)
        argv = ["chart_svg.py", str(self.root), "--type", kind, "--data", str(data_path), "--json", *extra]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            code = chart_svg.main()
        self.assertEqual(code, 0, out.getvalue())
        receipt = json.loads(out.getvalue())
        self.assertTrue(receipt["ok"])
        return receipt

    def chart_error(self, kind: str, data, *extra: str, raw: bool = False) -> PdfmError:
        data_path = self._write(data, raw=raw)
        argv = ["chart_svg.py", str(self.root), "--type", kind, "--data", str(data_path), "--json", *extra]
        with mock.patch.object(sys, "argv", argv):
            with self.assertRaises(PdfmError) as ctx:
                chart_svg.main()
        return ctx.exception

    def formula(self, latex: str, *extra: str) -> dict:
        argv = ["formula_svg.py", str(self.root), "--latex", latex, "--json", *extra]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            code = formula_svg.main()
        self.assertEqual(code, 0, out.getvalue())
        receipt = json.loads(out.getvalue())
        self.assertTrue(receipt["ok"])
        return receipt

    def formula_error(self, latex: str, *extra: str) -> PdfmError:
        argv = ["formula_svg.py", str(self.root), "--latex", latex, "--json", *extra]
        with mock.patch.object(sys, "argv", argv):
            with self.assertRaises(PdfmError) as ctx:
                formula_svg.main()
        return ctx.exception

    def _load_svg(self, rel: str):
        path = self.root / rel
        self.assertTrue(path.is_file(), f"missing output: {rel}")
        raw = path.read_text(encoding="utf-8")
        root = etree.fromstring(raw.encode("utf-8"), PARSER)
        return path, raw, root

    def _assert_svg_contract(self, rel: str, *, label: str | None = None, chart: bool = True):
        path, raw, root = self._load_svg(rel)
        self.assertEqual(root.tag, SVG + "svg")
        self.assertTrue((root.get("viewBox") or "").strip(), "viewBox missing")
        self.assertEqual(root.get("role"), "img")
        aria = root.get("aria-label") or ""
        self.assertTrue(aria.strip(), "aria-label missing")
        if label is not None:
            self.assertEqual(aria, label)
        title = root.find(SVG + "title")
        self.assertIsNotNone(title, "root <title> child missing")
        self.assertTrue((title.text or "").strip())
        tags = {etree.QName(el).localname for el in root.iter() if isinstance(el.tag, str)}
        for forbidden in FORBIDDEN_TAGS:
            self.assertNotIn(forbidden, tags)
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            self.assertNotIn("style", el.attrib)
            self.assertNotIn("class", el.attrib)
            for key, value in el.attrib.items():
                local = etree.QName(key).localname
                self.assertNotIn(local, ("href", "src"), f"unexpected reference on <{etree.QName(el).localname}>")
                self.assertFalse(key.startswith("on"), f"event attribute {key}")
                if chart:
                    self.assertIsNone(re.fullmatch(r"-?\d+\.\d{2,}", value),
                                      f"attribute {key}={value} has more than one decimal")
        urls = set(URL_RE.findall(raw))
        self.assertTrue(urls <= {SVG_NS}, f"unexpected URLs: {sorted(urls - {SVG_NS})}")
        self.assertNotIn("xmlns:xlink", raw)
        if chart:
            ids = [el.get("id") for el in root.iter() if el.get("id")]
            self.assertTrue(ids)
            for ident in ids:
                self.assertTrue(ident.startswith("chart-"), f"id {ident} lacks chart- prefix")
            for el in root.iter():
                if el.text and re.search(r"\d\.\d{2,}", el.text):
                    self.fail(f"text {el.text!r} has more than one decimal")
            return path, raw, root
        self.assertFalse([el for el in root.iter() if isinstance(el.tag, str) and el.get("id")],
                         "formula SVG should not carry ids")
        return path, raw, root

    # -- charts ------------------------------------------------------------

    def test_bar_chart_svg_contract_and_theme(self) -> None:
        receipt = self.chart("bar", XY_DATA, "--title", "季度收入与成本", "--value-labels")
        self.assertEqual(receipt["type"], "bar")
        self.assertEqual(receipt["series"], 2)
        self.assertEqual(receipt["categories"], 4)
        self.assertRegex(receipt["data_sha256"], r"^[0-9a-f]{16}$")
        self.assertEqual(receipt["path"], "assets/charts/季度收入与成本.svg")
        self.assertEqual(receipt["bytes"], (self.root / receipt["path"]).stat().st_size)
        _, raw, root = self._assert_svg_contract(receipt["path"], label="季度收入与成本")
        self.assertEqual(root.get("viewBox"), "0 0 360 220")
        self.assertEqual(root.find(SVG + "title").text, "季度收入与成本")
        self.assertNotIn("http://", raw.replace('xmlns="http://www.w3.org/2000/svg"', ""))
        texts = root.findall(".//" + SVG + "text")
        self.assertGreater(len(texts), 0, "bar chart must keep real <text> elements")
        contents = [el.text for el in texts]
        for expected in ("季度收入与成本", "Q1", "收入", "成本", "12,000", "12,345.6"):
            self.assertIn(expected, contents)
        self.assertNotIn("15000", contents, ">= 10000 must use thousands separators")
        rects = root.findall(".//" + SVG + "rect")
        self.assertGreaterEqual(len(rects), 8)
        fills = {el.get("fill") for el in root.iter()} | {el.get("stroke") for el in root.iter()}
        self.assertIn("#1456c8", fills)
        self.assertIn("#0b6e55", fills)  # the default accent_2 token
        self.assertIn("#5b6169", fills)
        self.assertIn("#1c1e21", fills)
        self.assertIn("#d5d9df", fills)
        grid = root.find(SVG + "g[@id='chart-grid']")
        self.assertIsNotNone(grid)
        for line in grid.findall(SVG + "line"):
            self.assertEqual(line.get("stroke"), "#d5d9df")
        labels_group = root.find(SVG + "g[@id='chart-value-labels']")
        self.assertIsNotNone(labels_group)
        for label in labels_group.findall(SVG + "text"):
            self.assertEqual(label.get("fill"), "#1c1e21")
        self.assertIsNotNone(root.find(SVG + "g[@id='chart-legend']"))
        self.assertIsNotNone(root.find(SVG + "g[@id='chart-categories']"))

    def test_every_chart_type_generates_valid_svg(self) -> None:
        cases = [
            ("hbar", XY_DATA, ["--title", "横向对比", "--value-labels"], "rect"),
            ("stacked-bar", STACK_DATA, ["--title", "堆叠", "--value-labels"], "rect"),
            ("line", XY_DATA, ["--value-labels"], "polyline"),
            ("area", XY_DATA, ["--title", "面积"], "polyline"),
            ("donut", DONUT_DATA, ["--title", "占比", "--value-labels"], "path"),
            ("scatter", SCATTER_DATA, ["--value-labels"], "circle"),
            ("waterfall", WATERFALL_DATA, ["--title", "瀑布", "--value-labels"], "rect"),
        ]
        expected_counts = {
            "hbar": (2, 4, "assets/charts/横向对比.svg"),
            "stacked-bar": (2, 3, "assets/charts/堆叠.svg"),
            "line": (2, 4, "assets/charts/line.svg"),
            "area": (2, 4, "assets/charts/面积.svg"),
            "donut": (1, 3, "assets/charts/占比.svg"),
            "scatter": (2, 5, "assets/charts/scatter.svg"),
            "waterfall": (1, 4, "assets/charts/瀑布.svg"),
        }
        for kind, data, extra, marker in cases:
            with self.subTest(kind=kind):
                receipt = self.chart(kind, data, *extra)
                series, categories, rel = expected_counts[kind]
                self.assertEqual(receipt["type"], kind)
                self.assertEqual(receipt["series"], series)
                self.assertEqual(receipt["categories"], categories)
                self.assertEqual(receipt["path"], rel)
                title = extra[extra.index("--title") + 1] if "--title" in extra else None
                _, _, root = self._assert_svg_contract(rel, label=title)
                self.assertGreater(len(root.findall(".//" + SVG + marker)), 0, f"{kind} should draw <{marker}>")
                self.assertGreater(len(root.findall(".//" + SVG + "text")), 0)
        waterfall_path = self.root / "assets/charts/瀑布.svg"
        waterfall_text = [el.text for el in etree.fromstring(waterfall_path.read_bytes(), PARSER).iter(SVG + "text")]
        self.assertIn("合计", waterfall_text)
        self.assertIn("103", waterfall_text, "waterfall must label the running total")
        donut_root = etree.fromstring((self.root / "assets/charts/占比.svg").read_bytes(), PARSER)
        self.assertEqual(len(donut_root.findall(".//" + SVG + "path")), 3)
        self.assertIn("55%", [el.text for el in donut_root.iter(SVG + "text")])

    def test_default_label_and_legend_rules(self) -> None:
        receipt = self.chart("bar", {"categories": ["A", "B"], "series": [{"name": "唯一", "values": [1, 2]}]})
        self.assertEqual(receipt["path"], "assets/charts/bar.svg")
        _, _, root = self._assert_svg_contract("assets/charts/bar.svg", label="bar chart")
        self.assertEqual(root.find(SVG + "title").text, "bar chart")
        self.assertIsNone(root.find(SVG + "g[@id='chart-legend']"), "single series should skip the legend")
        receipt = self.chart("bar", XY_DATA, "--no-legend", "--out", "assets/charts/no-legend.svg")
        self.assertEqual(receipt["path"], "assets/charts/no-legend.svg")
        _, _, root = self._assert_svg_contract("assets/charts/no-legend.svg", label="bar chart")
        self.assertIsNone(root.find(SVG + "g[@id='chart-legend']"))
        receipt = self.chart("bar", XY_DATA, "--out", "figures/custom/bar-two.svg")
        self.assertEqual(receipt["path"], "figures/custom/bar-two.svg")
        self.assertTrue((self.root / "figures/custom/bar-two.svg").is_file())
        self.assertIsNotNone(self._load_svg("figures/custom/bar-two.svg")[2].find(SVG + "g[@id='chart-legend']"))

    def test_series_colour_cycle(self) -> None:
        data = {
            "categories": ["A", "B"],
            "series": [{"name": f"S{i}", "values": [10 - i, 5 + i]} for i in range(6)],
        }
        receipt = self.chart("line", data, "--title", "六系列", "--no-legend")
        _, _, root = self._assert_svg_contract(receipt["path"], label="六系列")
        strokes = [el.get("stroke") for el in root.findall(".//" + SVG + "polyline")]
        tokens = chart_svg.tokens_module.load(self.project.theme)
        expected = chart_svg._palette(tokens)
        self.assertEqual(len(expected), 6)
        self.assertEqual(strokes, list(expected))

    def test_hbar_and_scatter_horizontal_axis_is_ascending(self) -> None:
        receipt = self.chart("hbar", {"categories": ["大", "小"], "series": [{"name": "S", "values": [10, 5]}]},
                             "--no-legend", "--out", "assets/charts/hbar-order.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="horizontal bar chart")
        rects = sorted(root.find(".//" + SVG + "g[@id='chart-series']").findall(SVG + "rect"),
                       key=lambda el: float(el.get("x")))
        first, second = rects[0], rects[1]
        first_end = float(first.get("x")) + float(first.get("width"))
        second_end = float(second.get("x")) + float(second.get("width"))
        self.assertGreater(first_end, second_end, "larger hbar value must reach further right")
        self.assertAlmostEqual(float(first.get("x")), float(second.get("x")), delta=0.2,
                               msg="zero baseline should sit at the left edge for non-negative data")

        receipt = self.chart("scatter", {"series": [{"name": "S", "points": [[0, 0], [10, 0]]}]},
                             "--no-legend", "--out", "assets/charts/scatter-order.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="scatter plot")
        circles = root.findall(".//" + SVG + "circle")
        self.assertEqual(len(circles), 2)
        self.assertLess(float(circles[0].get("cx")), float(circles[1].get("cx")),
                        "scatter x axis must increase left to right")
        axis_texts = {(el.text, float(el.get("x"))) for el in root.find(SVG + "g[@id='chart-axis']").findall(SVG + "text")}
        self.assertLess(dict(axis_texts)["0"], dict(axis_texts)["10"])

    def test_category_labels_truncate_below_the_plot(self) -> None:
        long_labels = [f"第{i + 1}季度区域业务收入合计" for i in range(12)]
        data = {"categories": long_labels, "series": [{"name": "收入", "values": [i + 1 for i in range(12)]}]}
        receipt = self.chart("bar", data, "--out", "assets/charts/dense.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="bar chart")
        grid = root.find(SVG + "g[@id='chart-grid']")
        grid_bottom = max(float(line.get("y1")) for line in grid.findall(SVG + "line"))
        categories = root.find(SVG + "g[@id='chart-categories']").findall(SVG + "text")
        self.assertEqual(len(categories), 12)
        for el in categories:
            self.assertTrue(el.text.endswith("…"), f"long label should be truncated: {el.text!r}")
            self.assertNotIn(el.text, long_labels)
            self.assertGreater(float(el.get("y")), grid_bottom, "category label overlaps the plot")
            self.assertGreaterEqual(float(el.get("x")), 12.0)
            self.assertLessEqual(float(el.get("x")), 348.0)

    def test_data_digest_is_canonical_and_audit_logged(self) -> None:
        first = self.chart("bar", XY_DATA, "--out", "assets/charts/digest-a.svg")
        reordered = {"series": XY_DATA["series"], "categories": XY_DATA["categories"]}
        second = self.chart("bar", reordered, "--out", "assets/charts/digest-b.svg")
        self.assertEqual(first["data_sha256"], second["data_sha256"])
        self.assertEqual(first["data_sha256"], hashlib_digest(XY_DATA))
        a = (self.root / first["path"]).read_bytes()
        b = (self.root / second["path"]).read_bytes()
        self.assertEqual(a, b, "same data + options must produce identical bytes")
        log = (self.root / "validation" / "workflow.log").read_text(encoding="utf-8")
        self.assertIn("chart_svg.py", log)

    def test_stdin_data_via_subprocess(self) -> None:
        argv = [sys.executable, str(SCRIPTS / "chart_svg.py"), str(self.root), "--type", "donut",
                "--data", "-", "--title", "标准输入", "--json"]
        proc = subprocess.run(argv, input=json.dumps(DONUT_DATA, ensure_ascii=False), capture_output=True,
                              text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        receipt = json.loads(proc.stdout)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["type"], "donut")
        self.assertEqual(receipt["path"], "assets/charts/标准输入.svg")
        self._assert_svg_contract(receipt["path"], label="标准输入")
        bad = subprocess.run(argv[:6] + ["-", "--json"], input='{"labels": ["a"], "values": ["x"]}',
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(json.loads(bad.stdout)["error"]["code"], "chart_data_invalid")

    def test_single_slice_donut_draws_full_ring(self) -> None:
        receipt = self.chart("donut", {"labels": ["全部"], "values": [100]}, "--value-labels",
                             "--title", "单一", "--out", "assets/charts/ring.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="单一")
        paths = root.findall(".//" + SVG + "path")
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].get("d").count("A"), 4, "full ring needs two outer and two inner arcs")
        self.assertIn("100%", [el.text for el in root.iter(SVG + "text")])

    def test_number_formatting(self) -> None:
        self.assertEqual(chart_svg._format_number(12345.67), "12,345.7")
        self.assertEqual(chart_svg._format_number(12000), "12,000")
        self.assertEqual(chart_svg._format_number(10000), "10,000")
        self.assertEqual(chart_svg._format_number(9999.94), "9999.9")
        self.assertEqual(chart_svg._format_number(1234.56), "1234.6")
        self.assertEqual(chart_svg._format_number(-12345.6), "-12,345.6")
        self.assertEqual(chart_svg._format_number(0.04), "0")
        self.assertEqual(chart_svg._format_number(-0.0), "0")

    # -- chart validation errors -------------------------------------------

    def test_chart_data_validation_errors(self) -> None:
        cases = [
            ("bar", {"categories": ["A", "B"], "series": [{"name": "x", "values": [1]}]}, "length_mismatch"),
            ("bar", {"categories": ["A"], "series": []}, "series_missing"),
            ("bar", {"categories": [], "series": [{"name": "x", "values": []}]}, "categories_missing"),
            ("bar", {"categories": [f"C{i}" for i in range(13)],
                     "series": [{"name": "x", "values": list(range(13))}]}, "too_many_categories"),
            ("line", {"categories": ["A"], "series": [{"name": "x", "values": [float("nan")]}]}, "value_invalid"),
            ("line", {"categories": ["A"], "series": [{"name": "x", "values": [float("inf")]}]}, "value_invalid"),
            ("line", {"categories": ["A"], "series": [{"name": "x", "values": ["7"]}]}, "value_invalid"),
            ("hbar", {"categories": ["A"], "series": [{"name": "", "values": [1]}]}, "series_name_invalid"),
            ("stacked-bar", [1, 2, 3], "not_object"),
            ("donut", {"labels": [f"S{i}" for i in range(9)], "values": [1] * 9}, "too_many_slices"),
            ("donut", {"labels": ["A", "B"], "values": [5, -1]}, "negative_value"),
            ("donut", {"labels": ["A"], "values": [0]}, "zero_total"),
            ("donut", {"labels": ["A", "B"], "values": [5]}, "length_mismatch"),
            ("donut", {"labels": [], "values": []}, "labels_missing"),
            ("scatter", {"series": [{"name": "x", "points": [[1, "a"]]}]}, "point_invalid"),
            ("scatter", {"series": [{"name": "x", "points": [[1, 2, 3]]}]}, "point_invalid"),
            ("scatter", {"series": [{"name": "x", "points": []}]}, "points_invalid"),
            ("waterfall", {"categories": ["A", "B"], "values": [1]}, "length_mismatch"),
            ("waterfall", {"categories": ["A"], "values": [True]}, "value_invalid"),
        ]
        for kind, data, reason in cases:
            with self.subTest(kind=kind, reason=reason):
                error = self.chart_error(kind, data)
                self.assertIsInstance(error, PdfmError)
                self.assertEqual(error.code, "chart_data_invalid")
                self.assertEqual(error.exit_code, 2)
                self.assertEqual(error.details.get("reason"), reason)
                self.assertTrue(error.message.strip())
        error = self.chart_error("bar", "{not json", raw=True)
        self.assertEqual(error.code, "chart_data_invalid")
        self.assertEqual(error.details.get("reason"), "json_syntax")
        error = self.chart_error("bar", XY_DATA, "--type", "pie")
        self.assertEqual(error.code, "chart_type_unknown")

    def test_output_cannot_escape_project(self) -> None:
        outside = self.root.parent / "escaped.svg"
        for out in ("../escaped.svg", "assets/../../escaped.svg", str(outside)):
            with self.subTest(out=out):
                error = self.chart_error("bar", XY_DATA, "--out", out)
                self.assertEqual(error.code, "output_outside_project")
                self.assertFalse(outside.exists())
        error = self.chart_error("bar", XY_DATA, "--out", "assets")
        self.assertEqual(error.code, "output_is_directory")

    # -- formula -----------------------------------------------------------

    def test_formula_svg_contract_and_receipt(self) -> None:
        receipt = self.formula("E = mc^2")
        self.assertEqual(receipt["path"], "assets/formulas/E-mc-2.svg")
        self.assertEqual(receipt["latex"], "E = mc^2")
        self.assertEqual(receipt["bytes"], (self.root / receipt["path"]).stat().st_size)
        self.assertGreater(receipt["width_pt"], 0)
        self.assertGreater(receipt["height_pt"], 0)
        _, raw, root = self._assert_svg_contract(receipt["path"], label="E = mc^2", chart=False)
        self.assertEqual(root.get("fill"), "#1c1e21")
        self.assertEqual(root.find(SVG + "title").text, "E = mc^2")
        paths = root.findall(".//" + SVG + "path")
        self.assertGreaterEqual(len(paths), 5, "every glyph must be a vector path")
        self.assertFalse(root.findall(".//" + SVG + "text"), "formula glyphs are paths, not selectable text")
        self.assertNotIn("xlink", raw)
        self.assertNotIn("metadata", raw)
        self.assertNotIn("<!--", raw)
        self.assertNotIn("http://www.w3.org/1999/xlink", raw)

        complex_receipt = self.formula(r"\frac{a}{b} + \sqrt{x_i^2}", "--out", "assets/formulas/complex.svg")
        self.assertEqual(complex_receipt["path"], "assets/formulas/complex.svg")
        self.assertEqual(complex_receipt["latex"], r"\frac{a}{b} + \sqrt{x_i^2}")
        _, _, complex_root = self._assert_svg_contract(complex_receipt["path"],
                                                      label=r"\frac{a}{b} + \sqrt{x_i^2}", chart=False)
        self.assertGreater(len(complex_root.findall(".//" + SVG + "path")), 3)
        self.assertGreater(complex_receipt["height_pt"], receipt["height_pt"])
        log = (self.root / "validation" / "workflow.log").read_text(encoding="utf-8")
        self.assertIn("formula_svg.py", log)

    def test_formula_font_size_scales_geometry(self) -> None:
        small = self.formula("a^2 + b^2 = c^2", "--font-size", "10", "--out", "assets/formulas/small.svg")
        large = self.formula("a^2 + b^2 = c^2", "--font-size", "20", "--out", "assets/formulas/large.svg")
        self.assertGreater(large["width_pt"], small["width_pt"] * 1.5)
        self.assertGreater(large["height_pt"], small["height_pt"] * 1.5)
        self._assert_svg_contract(small["path"], label="a^2 + b^2 = c^2", chart=False)
        self._assert_svg_contract(large["path"], label="a^2 + b^2 = c^2", chart=False)

    def test_formula_unsupported_and_guards(self) -> None:
        for latex in (r"\frac{a}{b", r"\notacommand{x}", r"\begin{matrix}a\end{matrix}", "", "   "):
            with self.subTest(latex=latex):
                error = self.formula_error(latex)
                self.assertEqual(error.code, "formula_unsupported")
                self.assertEqual(error.exit_code, 2)
                self.assertTrue(error.message.strip())
        error = self.formula_error("x", "--font-size", "0")
        self.assertEqual(error.code, "formula_font_size_invalid")
        error = self.formula_error("x", "--out", "../escape.svg")
        self.assertEqual(error.code, "output_outside_project")
        self.assertFalse((self.root.parent / "escape.svg").exists())

    def test_formula_error_via_subprocess_is_structured(self) -> None:
        argv = [sys.executable, str(SCRIPTS / "formula_svg.py"), str(self.root), "--latex", r"\frac{a}{b", "--json"]
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 2)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "formula_unsupported")
        self.assertIn("mathtext", payload["error"]["message"])


def hashlib_digest(data) -> str:
    import hashlib

    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


if __name__ == "__main__":
    unittest.main()
