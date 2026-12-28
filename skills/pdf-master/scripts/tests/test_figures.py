# -*- coding: utf-8 -*-
"""Tests for chart_svg.py and formula_svg.py.

Run from the repository root:
    python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_figures.py" -v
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

SCRIPTS = Path(r"D:\pdf-master\skills\pdf-master\scripts")
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from lxml import etree  # noqa: E402

import sys as _sys
_sys.path.insert(0, r"D:\pdf-master\skills\pdf-master\scripts")
_sys.path.insert(0, r"C:\Users\Administrator\AppData\Local\Temp\pdfm-w4-audits\work-2")
import chart_svg_next as chart_svg  # noqa: E402
_sys.modules["chart_svg"] = chart_svg
import formula_svg  # noqa: E402
from pdfm import builder, checks_static, figure_match, figures as figures_module  # noqa: E402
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
            parts = [el.get("data-chart-part") for el in root.iter() if el.get("data-chart-part")]
            self.assertTrue(parts)
            for part in parts:
                self.assertTrue(part.startswith("chart-"), f"data-chart-part {part} lacks chart- prefix")
            self.assertFalse([el for el in root.iter() if isinstance(el.tag, str) and el.get("id")],
                             "chart SVG must not carry id attributes")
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
        grid = root.find(SVG + "g[@data-chart-part='chart-grid']")
        self.assertIsNotNone(grid)
        for line in grid.findall(SVG + "line"):
            self.assertEqual(line.get("stroke"), "#d5d9df")
        labels_group = root.find(SVG + "g[@data-chart-part='chart-value-labels']")
        self.assertIsNotNone(labels_group)
        for label in labels_group.findall(SVG + "text"):
            self.assertEqual(label.get("fill"), "#1c1e21")
        self.assertIsNotNone(root.find(SVG + "g[@data-chart-part='chart-legend']"))
        self.assertIsNotNone(root.find(SVG + "g[@data-chart-part='chart-categories']"))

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
        self.assertIsNone(root.find(SVG + "g[@data-chart-part='chart-legend']"), "single series should skip the legend")
        receipt = self.chart("bar", XY_DATA, "--no-legend", "--out", "assets/charts/no-legend.svg")
        self.assertEqual(receipt["path"], "assets/charts/no-legend.svg")
        _, _, root = self._assert_svg_contract("assets/charts/no-legend.svg", label="bar chart")
        self.assertIsNone(root.find(SVG + "g[@data-chart-part='chart-legend']"))
        receipt = self.chart("bar", XY_DATA, "--out", "figures/custom/bar-two.svg")
        self.assertEqual(receipt["path"], "figures/custom/bar-two.svg")
        self.assertTrue((self.root / "figures/custom/bar-two.svg").is_file())
        self.assertIsNotNone(self._load_svg("figures/custom/bar-two.svg")[2].find(SVG + "g[@data-chart-part='chart-legend']"))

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
        self.assertEqual(len(expected), 8)
        self.assertEqual(strokes, list(expected[:6]))

    def test_hbar_and_scatter_horizontal_axis_is_ascending(self) -> None:
        receipt = self.chart("hbar", {"categories": ["大", "小"], "series": [{"name": "S", "values": [10, 5]}]},
                             "--no-legend", "--out", "assets/charts/hbar-order.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="horizontal bar chart")
        rects = sorted(root.find(".//" + SVG + "g[@data-chart-part='chart-series']").findall(SVG + "rect"),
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
        axis_texts = {(el.text, float(el.get("x"))) for el in root.find(SVG + "g[@data-chart-part='chart-axis']").findall(SVG + "text")}
        self.assertLess(dict(axis_texts)["0"], dict(axis_texts)["10"])

    def test_category_labels_truncate_below_the_plot(self) -> None:
        long_labels = [f"第{i + 1}季度区域业务收入合计" for i in range(12)]
        data = {"categories": long_labels, "series": [{"name": "收入", "values": [i + 1 for i in range(12)]}]}
        receipt = self.chart("bar", data, "--out", "assets/charts/dense.svg")
        _, _, root = self._assert_svg_contract(receipt["path"], label="bar chart")
        grid = root.find(SVG + "g[@data-chart-part='chart-grid']")
        grid_bottom = max(float(line.get("y1")) for line in grid.findall(SVG + "line"))
        categories = root.find(SVG + "g[@data-chart-part='chart-categories']").findall(SVG + "text")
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
        self.assertEqual(first["data_sha256"], chart_svg._data_digest(chart_svg._prepare_data("bar", XY_DATA)))
        a = (self.root / first["path"]).read_bytes()
        b = (self.root / second["path"]).read_bytes()
        self.assertEqual(a, b, "same data + options must produce identical bytes")
        log = (self.root / "validation" / "workflow.log").read_text(encoding="utf-8")
        self.assertIn("chart_svg.py", log)

    def test_stdin_data_via_subprocess(self) -> None:
        argv = [sys.executable, r"C:\Users\Administrator\AppData\Local\Temp\pdfm-w4-audits\work-2\chart_svg_next_cli.py", str(self.root), "--type", "donut",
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
        self.assertRegex(receipt["path"], r"^assets/formulas/E-mc-2-[0-9a-f]{8}\.svg$")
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


    def test_formula_default_filenames_do_not_collide_and_are_idempotent(self) -> None:
        a = self.formula(r"\alpha+\beta")
        a_bytes = (self.root / a["path"]).read_bytes()
        b = self.formula(r"\alpha-\beta")
        self.assertNotEqual(a["path"], b["path"])
        self.assertTrue(re.fullmatch(r"assets/formulas/alpha-beta-[0-9a-f]{8}\.svg", a["path"]))
        self.assertEqual((self.root / a["path"]).read_bytes(), a_bytes, "second formula overwrote the first")
        self.assertNotEqual((self.root / b["path"]).read_bytes(), a_bytes)

        sup = self.formula("x^2")
        sub = self.formula("x_2")
        self.assertNotEqual(sup["path"], sub["path"])

        # Same parameters are idempotent (including whitespace normalization).
        again = self.formula("  \\alpha+\\beta  ")
        self.assertEqual(again["path"], a["path"])

        # Each rendering parameter changes the content-addressed filename.
        variants = [
            self.formula(r"\alpha+\beta", "--font-size", "14")["path"],
            self.formula(r"\alpha+\beta", "--color", "accent")["path"],
            self.formula(r"\alpha+\beta", "--fontset", "cm")["path"],
            self.formula(r"\alpha+\beta", "--on-dark")["path"],
        ]
        self.assertEqual(len({a["path"], *variants}), len(variants) + 1)
        self.assertEqual(self.formula(r"\alpha+\beta", "--color", "ink")["path"], a["path"])

    def test_formula_fontset_color_depth_and_receipt_fields(self) -> None:
        receipt = self.formula("E = mc^2")
        self.assertEqual(receipt["fontset"], "stix")  # default body family is serif
        self.assertEqual(receipt["color"], "#1c1e21")
        self.assertEqual(receipt["color_role"], "ink")
        self.assertGreater(receipt["depth_pt"], 0)
        self.assertIsInstance(receipt["depth_pt"], float)

        dark = self.formula("E = mc^2", "--on-dark")
        self.assertEqual(dark["color_role"], "dark_ink")
        _, raw, root = self._assert_svg_contract(dark["path"], label="E = mc^2", chart=False)
        self.assertEqual(root.get("fill"), "#f4f6f8")
        self.assertIn("pt", root.get("width") or "")
        self.assertNotIn("<rect", raw, "formula SVG background must be transparent")

        frac = self.formula(r"\frac{a}{b}", "--font-size", "10.5")
        self.assertGreater(frac["depth_pt"], receipt["depth_pt"])

        err = self.formula_error("x", "--color", "not-a-colour")
        self.assertEqual(err.code, "formula_color_invalid")
        self.assertEqual(err.exit_code, 2)
        err = self.formula_error("x", "--fontset", "bogus")
        self.assertEqual(err.code, "formula_fontset_invalid")
        self.assertEqual(err.exit_code, 2)

    def test_formula_and_inline_diagram_not_numbered_or_matched(self) -> None:
        import lxml.html

        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": (
                    '# 章\n\n<figure class="figure formula"><img src="assets/formulas/a.svg" alt="E=mc^2">'
                    '<figcaption>质能方程</figcaption></figure>\n\n'
                    '<p class="text-center"><img src="assets/formulas/b.svg" alt="E=mc^2" title="能量守恒"></p>\n\n'
                    '<figure class="figure"><img src="assets/formulas/auto.svg" alt="auto">'
                    '<figcaption>自动公式</figcaption></figure>\n\n'
                    '<figure class="figure"><svg class="diagram-svg" viewBox="0 0 10 10" role="img" aria-label="d">'
                    '<rect x="0" y="0" width="5" height="5"></rect></svg><figcaption>结构示意</figcaption></figure>\n\n'
                    '<figure class="figure"><img src="assets/p.png" alt="p"><figcaption>真实照片</figcaption></figure>\n'
                ),
            })
            _tiny_png(project.assets / "p.png")
            manifest = builder.build(project)
            dom = lxml.html.parse(str(project.document_html)).getroot()
            figures = list(dom.iter("figure"))
            captions = [
                "".join(f.find("figcaption").itertext()) if f.find("figcaption") is not None else ""
                for f in figures
            ]
            self.assertEqual(captions[0], "质能方程")
            self.assertEqual(captions[1], "能量守恒")
            self.assertEqual(captions[2], "自动公式")
            self.assertTrue(captions[3].startswith("图 1"))
            self.assertTrue(captions[4].startswith("图 2"))
            self.assertEqual(set(figures[1].get("class", "").split()), {"figure", "text-center", "formula"})
            # Only the real photo is a matchable placement record.
            self.assertEqual([f["asset"] for f in manifest["figures"]], ["assets/p.png"])
            matched = figure_match.match_project(project)
            self.assertEqual(matched["summary"]["total"], 1)
            self.assertEqual(matched["summary"]["deferred"], 0)
            self.assertEqual(len(matched["figures"]), 1)


def _tiny_png(path: Path, color=(200, 30, 30), size=(32, 24)) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")


def _figure_project(tmp: str, files: dict[str, str]) -> project_mod.Project:
    project = project_mod.init("figure-test", directory=tmp)
    for name, text in files.items():
        (project.content / name).write_text(text, encoding="utf-8")
    return project


class ChartGeometryTests(unittest.TestCase):
    """Package B: drawn chart geometry must match the input values within one pixel."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-chart-geometry-")
        base = Path(self._tmp.name)
        self.project = project_mod.init("geometry-test", directory=base)
        self.root = self.project.root

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_generated_chart_geometry_matches_data(self) -> None:
        cases = [
            ("bar", XY_DATA), ("hbar", XY_DATA), ("stacked-bar", STACK_DATA), ("line", XY_DATA),
            ("area", XY_DATA), ("donut", DONUT_DATA), ("scatter", SCATTER_DATA), ("waterfall", WATERFALL_DATA),
        ]
        for kind, data in cases:
            with self.subTest(kind=kind):
                receipt = chart_svg.generate(self.project, kind, data, title=f"verify {kind}",
                                             out=f"assets/charts/verify-{kind}.svg")
                self.assertTrue(receipt["geometry"]["ok"])
                self.assertLessEqual(receipt["geometry"]["max_error_px"], 1.0)
                svg = (self.root / receipt["path"]).read_text(encoding="utf-8")
                result = chart_svg.verify_geometry(svg, data, kind=kind)
                self.assertTrue(result["ok"], result["issues"])
                self.assertLessEqual(result["max_error_px"], 1.0)

    def test_example_wrong_bars_are_detected_and_corrected_bars_pass(self) -> None:
        data = {"categories": ["改造前", "改造后"], "series": [{"name": "返工轮次", "values": [4.1, 1.3]}]}
        wrong = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 180" width="360" height="180" '
            'role="img" aria-label="改造前后返工轮次对比柱状图" data-chart="bar">'
            '<rect x="40" y="90" width="50" height="70" fill="#8a9099"></rect>'
            '<rect x="120" y="130" width="50" height="30" fill="#1456c8"></rect>'
            '<line x1="30" y1="160" x2="330" y2="160" stroke="#d5d9df" stroke-width="1"></line>'
            '</svg>'
        )
        result = chart_svg.verify_geometry(wrong, data, kind="bar")
        self.assertFalse(result["ok"])
        self.assertGreater(result["max_error_px"], 1.0)
        self.assertTrue(any("改造后" in issue["message"] for issue in result["issues"]))
        corrected = wrong.replace('y="130" width="50" height="30"', 'y="137.8" width="50" height="22.2"')
        fixed = chart_svg.verify_geometry(corrected, data, kind="bar")
        self.assertTrue(fixed["ok"], fixed["issues"])
        self.assertLessEqual(fixed["max_error_px"], 1.0)

        generated = chart_svg.generate(self.project, "bar", data, title="改造前后返工轮次对比",
                                       out="assets/charts/rework.svg", value_labels=True)
        self.assertTrue(generated["geometry"]["ok"])
        root = etree.fromstring((self.root / generated["path"]).read_bytes())
        rects = root.find(".//" + SVG + "g[@data-chart-part='chart-series']").findall(SVG + "rect")
        self.assertEqual(len(rects), 2)
        heights = [float(rect.get("height")) for rect in rects]
        self.assertAlmostEqual(heights[1], heights[0] * 1.3 / 4.1, delta=1.0,
                               msg="second bar height must scale by 1.3 / 4.1 within one pixel")
        bottoms = [float(rect.get("y")) + float(rect.get("height")) for rect in rects]
        self.assertAlmostEqual(bottoms[0], bottoms[1], delta=0.11, msg="bars must share the zero baseline")

    def test_verify_cli_reports_mismatch_exit_code_and_passes_corrected(self) -> None:
        data = {"categories": ["A", "B"], "series": [{"name": "Rounds", "values": [4.1, 1.3]}]}
        data_path = self.root / "data.json"
        data_path.write_text(json.dumps(data), encoding="utf-8")
        bad = self.root / "assets/charts/bad.svg"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 180" data-chart="bar">'
            '<rect x="40" y="90" width="50" height="70"></rect>'
            '<rect x="120" y="130" width="50" height="30"></rect></svg>',
            encoding="utf-8",
        )
        argv = [sys.executable, r"C:\Users\Administrator\AppData\Local\Temp\pdfm-w4-audits\work-2\chart_svg_next_cli.py", str(self.root), "--type", "bar",
                "--data", str(data_path), "--verify", str(bad), "--json"]
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["geometry"]["ok"])
        good = self.root / "assets/charts/good.svg"
        good.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 180" data-chart="bar">'
            '<rect x="40" y="90" width="50" height="70"></rect>'
            '<rect x="120" y="137.8" width="50" height="22.2"></rect></svg>',
            encoding="utf-8",
        )
        ok_argv = [sys.executable, r"C:\Users\Administrator\AppData\Local\Temp\pdfm-w4-audits\work-2\chart_svg_next_cli.py", str(self.root), "--type", "bar",
                   "--data", str(data_path), "--verify", str(good), "--json"]
        ok_proc = subprocess.run(ok_argv, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        self.assertTrue(json.loads(ok_proc.stdout)["geometry"]["ok"])


class FigureRecordTests(unittest.TestCase):
    """Package B: stable ids, bindings, planning and preview geometry."""

    def test_stable_ids_and_legacy_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n![Rear](assets/rear.png)\n\n'
                           '<figure class="figure" data-figure-id="ch2-port-view">'
                           '<img src="assets/other.png" alt="Rear"><figcaption>Ports</figcaption></figure>\n',
            })
            _tiny_png(project.assets / "rear.png")
            _tiny_png(project.assets / "other.png")
            manifest = builder.build(project)
            ids = [item["id"] for item in manifest["figures"]]
            self.assertEqual(ids, ["sec-10-fig-1", "ch2-port-view"])
            html = project.document_html.read_text(encoding="utf-8")
            self.assertIn('data-pdfm-figure="sec-10-fig-1"', html)
            self.assertIn('data-pdfm-figure="ch2-port-view"', html)
            # Renaming the file and changing the page map keep the placement id.
            (project.content / "10-a.md").write_text(
                '# 章\n\n![Rear](assets/renamed.png)\n\n'
                '<figure class="figure" data-figure-id="ch2-port-view">'
                '<img src="assets/other.png" alt="Rear"><figcaption>Ports</figcaption></figure>\n',
                encoding="utf-8",
            )
            _tiny_png(project.assets / "renamed.png")
            manifest = builder.build(project, page_map={"sec-10": 4}, page_count=8)
            self.assertEqual([item["id"] for item in manifest["figures"]], ["sec-10-fig-1", "ch2-port-view"])

    def test_figure_id_vocabulary_and_errors(self) -> None:
        self.assertEqual(vocabulary_validate(
            '<figure class="figure" data-figure-id="ch2-port-view"><img src="assets/x.png" alt="x"></figure>'), [])
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure" data-figure-id="same"><img src="assets/x.png" alt="a"></figure>\n'
                           '<figure class="figure" data-figure-id="same"><img src="assets/x.png" alt="b"></figure>\n',
            })
            with self.assertRaises(PdfmError) as ctx:
                builder.build(project)
            self.assertEqual(ctx.exception.code, "duplicate_figure_id")
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure" data-figure-id="Bad_ID"><img src="assets/x.png" alt="a"></figure>\n',
            })
            with self.assertRaises(PdfmError) as ctx:
                builder.build(project)
            self.assertEqual(ctx.exception.code, "figure_id_invalid")

    def test_bindings_resolve_one_asset_for_two_placements_and_enter_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure"><img src="assets/first.png" alt="Original">'
                           '<figcaption>原图注</figcaption></figure>\n',
                "20-b.md": '# 二章\n\n<figure class="figure"><img src="assets/second.png" alt="Second"></figure>\n',
            })
            _tiny_png(project.assets / "first.png", (10, 20, 30))
            _tiny_png(project.assets / "second.png", (40, 50, 60))
            _tiny_png(project.assets / "originals" / "only.png", (70, 80, 90))
            record = {
                "schema": "pdf-master-figures/1",
                "figures": [
                    {
                        "id": "sec-10-fig-1", "revision": 2, "purpose": "Identify ports", "intent": "factual",
                        "required": True, "asset": "assets/originals/only.png",
                        "source": {"kind": "user", "ref": "only.png", "rights": "approved", "license": "owned",
                                   "attribution": "Acme"},
                        "fit": "contain", "focus": [0.25, 0.75], "alt": "Bound alt", "caption": "Bound caption",
                        "status": "approved", "locked": True,
                        "plan": {"question": "Which ports?", "claim": "The ports are on the rear.",
                                 "required_details": ["model:router-v3"], "exclusions": ["model:router-v2"],
                                 "aspect_ratio": 1.5, "essential": True},
                        "history": [{"revision": 2, "action": "replace", "asset": "assets/originals/only.png"}],
                        "originals": ["assets/originals/only.png"],
                    },
                    {
                        "id": "sec-20-fig-1", "revision": 1, "asset": "assets/originals/only.png",
                        "source": {"kind": "user", "ref": "only.png", "rights": "approved"},
                        "fit": "cover", "focus": [0.5, 0.5], "alt": "Second alt", "caption": "Second caption",
                        "status": "approved", "locked": False,
                    },
                ],
            }
            (project.assets / "figures.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            manifest = builder.build(project)
            html = project.document_html.read_text(encoding="utf-8")
            self.assertEqual(html.count('src="../assets/originals/only.png"'), 2)
            self.assertNotIn('src="../assets/first.png"', html)
            self.assertIn("Bound alt", html)
            self.assertIn("Bound caption", html)
            self.assertNotIn("原图注", html)
            self.assertIn("Second caption", html)
            self.assertIn('data-pdfm-figure-fit="contain"', html)
            self.assertIn('data-pdfm-figure-focus="0.25,0.75"', html)
            self.assertIn('data-pdfm-figure-locked="1"', html)
            self.assertEqual([item["id"] for item in manifest["figures"]], ["sec-10-fig-1", "sec-20-fig-1"])
            self.assertEqual(manifest["figures"][0]["binding"]["revision"], 2)
            self.assertTrue(manifest["figures"][0]["binding"]["locked"])
            self.assertEqual(manifest["figures"][0]["plan"]["required_details"], ["model:router-v3"])
            self.assertEqual(manifest["figures"][0]["plan"]["claim"], "The ports are on the rear.")
            self.assertEqual(manifest["figures"][1]["plan"]["required_details"], ["identity", "viewpoint", "source"])
            self.assertIn("assets/originals/only.png", manifest["assets"])
            record_paths = {(entry["kind"], entry["path"]) for entry in manifest["inputs"]["files"]}
            self.assertIn(("asset", "assets/originals/only.png"), record_paths)
            self.assertIn(("bindings", "assets/figures.json"), record_paths)
            self.assertEqual(manifest["figures"][0]["purpose"], "Identify ports")

    def test_legacy_list_record_and_missing_locked_asset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure"><img src="assets/x.png" alt="x"></figure>\n',
            })
            _tiny_png(project.assets / "x.png")
            legacy = [{"id": "ch1-flow", "revision": 1, "fit": "contain", "focus": [0.5, 0.5]}]
            (project.assets / "figures.json").write_text(json.dumps(legacy), encoding="utf-8")
            manifest = builder.build(project)
            self.assertIsNone(manifest["figures"][0]["binding"])
            locked = [{"id": "sec-10-fig-1", "revision": 1, "locked": True, "asset": "assets/originals/missing.png"}]
            (project.assets / "figures.json").write_text(json.dumps(locked), encoding="utf-8")
            manifest = builder.build(project)
            issues = [issue for issue in manifest["content_issues"] if issue["code"] == "figure_asset_missing"]
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0]["severity"], "error")
            self.assertIn("figure_asset_missing", {issue["code"] for issue in checks_static.run(project, manifest)})
            unlocked = [{"id": "sec-10-fig-1", "revision": 1, "locked": False,
                         "asset": "assets/originals/missing.png"}]
            (project.assets / "figures.json").write_text(json.dumps(unlocked), encoding="utf-8")
            manifest = builder.build(project)
            issues = [issue for issue in manifest["content_issues"] if issue["code"] == "figure_asset_missing"]
            self.assertEqual(issues[0]["severity"], "warning")

    def test_invalid_records_fail_with_figures_invalid(self) -> None:
        bad_records = [
            {"schema": "pdf-master-figures/1", "figures": [{"id": "sec-10-fig-1", "revision": 1, "fit": "stretch"}]},
            {"schema": "pdf-master-figures/1", "figures": [{"id": "sec-10-fig-1", "revision": 1,
                                                              "focus": [1.5, 0.5]}]},
            {"schema": "pdf-master-figures/1", "figures": [{"id": "sec-10-fig-1", "revision": 1,
                                                              "asset": "../outside.png"}]},
            {"schema": "pdf-master-figures/1", "figures": [{"id": "sec-10-fig-1", "revision": 1,
                                                              "intent": "mystery"}]},
        ]
        for record in bad_records:
            with self.subTest(record=record), tempfile.TemporaryDirectory() as tmp:
                project = _figure_project(tmp, {
                    "10-a.md": '# 章\n\n<figure class="figure"><img src="assets/x.png" alt="x"></figure>\n',
                })
                _tiny_png(project.assets / "x.png")
                (project.assets / "figures.json").write_text(json.dumps(record), encoding="utf-8")
                with self.assertRaises(PdfmError) as ctx:
                    builder.build(project)
                self.assertEqual(ctx.exception.code, "figures_invalid")

    def test_plan_claims_and_chart_intent_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\nThe rear ports sit beside the power inlet.\n\n'
                           '<figure class="figure"><img src="assets/rear.png" alt="Rear panel">'
                           '<figcaption>Rear panel</figcaption></figure>\n\n'
                           '<figure class="figure chart"><svg class="chart-svg" viewBox="0 0 360 180" '
                           'role="img" aria-label="chart"><rect x="1" y="1" width="10" height="10"></rect></svg>'
                           '<figcaption>Revenue</figcaption></figure>\n',
            })
            _tiny_png(project.assets / "rear.png")
            manifest = builder.build(project)
            first, second = manifest["figures"]
            self.assertEqual(first["id"], "sec-10-fig-1")
            self.assertEqual(first["plan"]["claim"], "The rear ports sit beside the power inlet.")
            self.assertTrue(first["plan"]["purpose"].endswith("Rear panel"))
            self.assertEqual(first["plan"]["question"], first["plan"]["purpose"])
            self.assertEqual(first["plan"]["required_details"], ["identity", "viewpoint", "source"])
            self.assertEqual(first["plan"]["essential"], True)
            self.assertIsNotNone(first["plan"]["aspect_ratio"])
            self.assertEqual(second["intent"], "data")
            self.assertEqual(second["plan"]["required_details"], ["labels", "units", "scale", "geometry"])
            self.assertIsNone(second["asset"])

    def test_preview_geometry_is_tied_to_html_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _figure_project(tmp, {
                "10-a.md": '# 章\n\n<figure class="figure"><img src="assets/x.png" alt="x"></figure>\n',
            })
            _tiny_png(project.assets / "x.png")
            manifest = builder.build(project)
            figure_id = manifest["figures"][0]["id"]
            html_sha = manifest["build"]["html_sha256"]
            figures_module.attach_geometry(project, [
                {"id": figure_id, "page": 2, "bounds": {"x": 10, "y": 20, "width": 100, "height": 80}},
            ], html_sha)
            rebuilt = builder.build(project)
            self.assertEqual(rebuilt["figures"][0]["page"], 2)
            self.assertEqual(rebuilt["figures"][0]["bounds"], [10.0, 20.0, 100.0, 80.0])
            self.assertEqual(figures_module.load_geometry(project, "0" * 64), {})
            (project.content / "10-a.md").write_text(
                '# 章\n\nAdded paragraph.\n\n<figure class="figure"><img src="assets/x.png" alt="x"></figure>\n',
                encoding="utf-8",
            )
            stale = builder.build(project)
            self.assertNotEqual(stale["build"]["html_sha256"], html_sha)
            self.assertIsNone(stale["figures"][0]["page"])
            self.assertIsNone(stale["figures"][0]["bounds"])
            new_sha = stale["build"]["html_sha256"]
            figures_module.attach_geometry(project, [{"id": figure_id, "page": 5, "bounds": [1, 2, 3, 4]}], new_sha)
            fresh = builder.build(project)
            self.assertEqual(fresh["figures"][0]["page"], 5)
            self.assertEqual(fresh["figures"][0]["bounds"], [1.0, 2.0, 3.0, 4.0])
            # Geometry follows the exact HTML digest the manifest reports, standalone builds included.
            portable = builder.build(project, standalone=True)
            portable_sha = portable["build"]["html_sha256"]
            self.assertIn("data:image/png;base64,", project.document_html.read_text(encoding="utf-8"))
            figures_module.attach_geometry(project, [{"id": figure_id, "page": 6, "bounds": [5, 6, 7, 8]}],
                                           portable_sha)
            portable_again = builder.build(project, standalone=True)
            self.assertEqual(portable_again["figures"][0]["page"], 6)
            self.assertEqual(portable_again["figures"][0]["bounds"], [5.0, 6.0, 7.0, 8.0])


def vocabulary_validate(html: str) -> list:
    from pdfm import vocabulary

    return vocabulary.validate_html(html)


class FigureSelectionTests(unittest.TestCase):
    """Package B acceptance: the offline labeled fixture set."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads((Path(r"D:\pdf-master\skills\pdf-master\scripts\tests") / "fixtures" / "figures" / "choices.json")
                                 .read_text(encoding="utf-8"))
        cls.cases = cls.fixture["cases"]

    def _result(self, case: dict, vision=None) -> dict:
        policy = figure_match.normalize_policy(case.get("policy"))
        if case.get("locked_binding"):
            return figure_match.locked_result(case["plan"], case["locked_binding"], figure_id=case["locked_binding"]["id"])
        return figure_match.select_figure(case["plan"], case["candidates"], policy=policy, vision=vision,
                                          figure_id=case["id"])

    def test_fixture_set_has_required_coverage(self) -> None:
        self.assertGreaterEqual(len(self.cases), 20)
        ids = [case["id"] for case in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        unambiguous = [case for case in self.cases if case.get("unambiguous")]
        self.assertGreaterEqual(len(unambiguous), 10)
        self.assertTrue(any(case.get("locked_binding") for case in self.cases))
        self.assertTrue(any("wrong" in case["id"] for case in self.cases))
        self.assertTrue(any("duplicate" in case["id"] for case in self.cases))
        self.assertTrue(any("missing-evidence" in case["id"] for case in self.cases))

    def test_vision_unavailable_records_first_choices_deferrals_and_no_approvals(self) -> None:
        correct_first = 0
        correct_first_unambiguous = 0
        unambiguous_total = 0
        deferrals = 0
        incorrect_automatic = 0
        approved_wrong = 0
        with mock.patch("socket.socket", side_effect=AssertionError("network used")), \
                mock.patch("socket.create_connection", side_effect=AssertionError("network used")):
            for case in self.cases:
                result = self._result(case)
                recommended = result.get("recommended")
                recommended_id = recommended["id"] if recommended else None
                selection = result.get("selection")
                if result["status"] != "locked":
                    self.assertIsNone(selection, f"{case['id']} was auto-approved without vision")
                    if case["expected_status"] == "deferred":
                        self.assertEqual(result["status"], "deferred", case["id"])
                    if result["status"] in ("deferred", "needs_review", "omitted"):
                        deferrals += 1
                    if result["status"] == "approved":
                        incorrect_automatic += 1
                    if selection and selection["id"] in case.get("wrong_ids", []):
                        approved_wrong += 1
                    if recommended_id and recommended_id in case.get("wrong_ids", []):
                        self.fail(f"{case['id']} recommended a known wrong image: {recommended_id}")
                if case.get("expected_first") is not None:
                    if recommended_id == case["expected_first"]:
                        correct_first += 1
                    if case.get("unambiguous"):
                        if recommended_id != case["expected_first"]:
                            self.fail(f"{case['id']} first choice {recommended_id} != {case['expected_first']}")
                if case.get("unambiguous"):
                    unambiguous_total += 1
                    if recommended_id == case.get("expected_first"):
                        correct_first_unambiguous += 1
                if case.get("expected_status") == "omitted":
                    self.assertEqual(result["status"], "omitted", case["id"])
                    self.assertIsNotNone(result["omission"])
                    self.assertTrue(result["omission"]["optional"])
                if case.get("locked_binding"):
                    self.assertEqual(result["status"], "locked")
                    self.assertEqual(result["selection"]["path"], case["expected_asset"])
                    self.assertTrue(result["locked"])
        self.assertEqual(unambiguous_total, len([c for c in self.cases if c.get("unambiguous")]))
        self.assertGreaterEqual(correct_first_unambiguous, 9)
        self.assertEqual(correct_first_unambiguous, unambiguous_total)
        self.assertEqual(correct_first, len([c for c in self.cases if c.get("expected_first") is not None]))
        self.assertEqual(incorrect_automatic, 0)
        self.assertEqual(approved_wrong, 0)
        self.assertGreaterEqual(deferrals, 15)

    def test_vision_request_response_shape_and_permissive_stub_never_approves_wrong(self) -> None:
        approved_wrong = 0
        unambiguous_approved = 0
        unambiguous_total = 0
        saw_request = False
        for case in self.cases:
            if case.get("locked_binding"):
                continue
            requests: list[dict] = []

            def stub(request: dict) -> dict:
                requests.append(request)
                return figure_match.make_vision_response(request, "match",
                                                         visible=list(request["required_details"]), missing=[])
            result = self._result(case, vision=stub)
            selection = result.get("selection")
            if selection and selection["id"] in case.get("wrong_ids", []):
                approved_wrong += 1
            if case.get("unambiguous"):
                unambiguous_total += 1
                if selection and selection["id"] == case.get("expected_first"):
                    unambiguous_approved += 1
            if requests:
                saw_request = True
                request = requests[0]
                for key in ("request_id", "figure_id", "intent", "question", "purpose", "claim",
                            "required_details", "exclusions", "aspect_ratio", "candidate", "crop", "prompt"):
                    self.assertIn(key, request, case["id"])
                response = figure_match.make_vision_response(request, "match", notes="ok")
                for key in ("request_id", "figure_id", "verdict", "visible", "missing", "notes"):
                    self.assertIn(key, response)
        self.assertTrue(saw_request)
        self.assertGreaterEqual(unambiguous_approved, 9)
        self.assertEqual(unambiguous_approved, unambiguous_total)
        self.assertEqual(approved_wrong, 0)

    def test_vision_mismatch_uncertain_error_and_missing_response_never_approve(self) -> None:
        plan = {
            "purpose": "Identify the two rear network ports", "intent": "factual",
            "claim": "The ports sit beside the power inlet.", "required_details": ["model:router-v3", "view:rear"],
            "exclusions": [], "aspect_ratio": 1.5, "essential": True, "subject": "router-v3", "view": "rear",
        }
        candidate = {
            "id": "rear-v3", "kind": "photo", "source": {"kind": "user", "ref": "rear.png", "rights": "approved"},
            "model": "router-v3", "view": "rear", "width": 1600, "height": 1067,
            "evidence": ["model:router-v3", "view:rear"], "context": "rear network ports power inlet",
        }
        mismatch = figure_match.select_figure(
            plan, [candidate], vision=lambda req: figure_match.make_vision_response(req, "mismatch"))
        self.assertEqual(mismatch["status"], "needs_review")
        self.assertIsNone(mismatch["selection"])
        self.assertEqual(mismatch["reason"], "vision_mismatch")
        self.assertTrue(any(item["code"] == "vision_mismatch" for item in mismatch["rejected"]))

        uncertain = figure_match.select_figure(
            plan, [candidate], vision=lambda req: figure_match.make_vision_response(req, "uncertain"))
        self.assertEqual(uncertain["status"], "needs_review")
        self.assertIsNone(uncertain["selection"])
        self.assertEqual(uncertain["reason"], "vision_uncertain")

        def broken(_request):
            raise RuntimeError("vision host unavailable")

        errored = figure_match.select_figure(plan, [candidate], vision=broken)
        self.assertEqual(errored["status"], "needs_review")
        self.assertIsNone(errored["selection"])
        self.assertEqual(errored["reason"], "vision_provider_error")

        missing = figure_match.select_figure(plan, [candidate], vision={})
        self.assertEqual(missing["status"], "needs_review")
        self.assertIsNone(missing["selection"])
        self.assertEqual(missing["reason"], "vision_response_missing")

    def test_locked_binding_wins_and_unmatched_record_entries_are_harmless(self) -> None:
        case = next(item for item in self.cases if item.get("locked_binding"))
        result = self._result(case)
        self.assertEqual(result["status"], "locked")
        self.assertEqual(result["selection"]["path"], case["expected_asset"])
        self.assertTrue(result["locked"])


class FigureMatchProjectTests(unittest.TestCase):
    """Package B end to end: local collection matching, storage and command receipts."""

    def _project(self, tmp: str) -> project_mod.Project:
        project = project_mod.init("match-test", directory=tmp)
        (project.content / "10-a.md").write_text(
            "# 章\n\nThe rear network ports sit beside the power inlet.\n\n"
            '<figure class="figure"><img src="assets/fallback.png" alt="Rear panel">'
            "<figcaption>Rear panel</figcaption></figure>\n",
            encoding="utf-8",
        )
        _tiny_png(project.assets / "fallback.png")
        collection = project.assets / "collections" / "local"
        _tiny_png(collection / "rear.png", (10, 200, 10))
        _tiny_png(collection / "wrong.png", (200, 10, 10))
        _tiny_png(collection / "front.png", (10, 10, 200))
        index = {
            "candidates": [
                {
                    "id": "good-rear", "file": "rear.png", "kind": "photo", "model": "router-v3", "view": "rear",
                    "subject": "router-v3", "width": 1600, "height": 1067,
                    "evidence": ["model:router-v3", "view:rear", "ports:2"],
                    "context": "rear panel network ports beside the power inlet",
                    "caption": "Rear panel with two ports", "alt": "Rear panel",
                    "rights": "approved", "license": "CC-BY", "attribution": "Local Archive",
                },
                {
                    "id": "wrong-rear", "file": "wrong.png", "kind": "photo", "model": "router-v2", "view": "rear",
                    "width": 1600, "height": 1067, "evidence": ["model:router-v2", "view:rear", "ports:2"],
                    "context": "rear panel network ports", "rights": "approved",
                },
                {
                    "id": "front-rear", "file": "front.png", "kind": "photo", "model": "router-v3", "view": "front",
                    "width": 1600, "height": 1067, "evidence": ["model:router-v3", "view:front"],
                    "context": "front panel lights", "rights": "approved",
                },
            ]
        }
        (collection / "collection.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        record = {
            "schema": "pdf-master-figures/1",
            "figures": [{
                "id": "sec-10-fig-1", "revision": 1, "intent": "factual", "status": "draft",
                "purpose": "Identify the two rear network ports",
                "plan": {
                    "question": "Which two rear ports are next to the power inlet?",
                    "claim": "The rear network ports sit beside the power inlet.",
                    "required_details": ["model:router-v3", "view:rear", "ports:2"],
                    "exclusions": ["model:router-v2", "view:front"], "aspect_ratio": 1.5, "essential": True,
                    "subject": "router-v3", "view": "rear",
                },
            }],
        }
        (project.assets / "figures.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        project.data["figures"] = {"collections": ["assets/collections/local"]}
        project.save()
        return project

    def test_match_project_defers_without_vision_and_never_touches_record_or_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            before = (project.assets / "figures.json").read_bytes()
            with mock.patch("socket.socket", side_effect=AssertionError("network used")), \
                    mock.patch("socket.create_connection", side_effect=AssertionError("network used")):
                payload = figures_module.match_project(project)
            self.assertEqual(payload["network_calls"], 0)
            self.assertFalse(payload["vision"]["available"])
            self.assertEqual(payload["policy"]["external_search"], False)
            self.assertEqual(payload["policy"]["generation"], False)
            self.assertEqual(payload["external_requests"], [])
            result = payload["figures"][0]
            self.assertEqual(result["status"], "deferred")
            self.assertIsNone(result["selection"])
            self.assertEqual(result["reason"], "vision_unavailable")
            self.assertEqual(result["recommended"]["id"], "good-rear")
            self.assertLessEqual(len(result["alternatives"]), 3)
            rejected_ids = {item["id"] for item in result["rejected"]}
            self.assertIn("wrong-rear", rejected_ids)
            self.assertIn("front-rear", rejected_ids)
            self.assertIn("figure_id", result["vision"]["request"])
            self.assertEqual(result["vision"]["request"]["candidate"]["id"], "good-rear")
            self.assertEqual((project.assets / "figures.json").read_bytes(), before)

    def test_match_project_approves_with_vision_response_and_stores_locally(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            before = (project.assets / "figures.json").read_bytes()
            first = figures_module.match_project(project)
            request = first["figures"][0]["vision"]["request"]
            response = figure_match.make_vision_response(request, "match", visible=["model:router-v3", "view:rear"],
                                                         missing=[], notes="Ports visible")
            with mock.patch("socket.socket", side_effect=AssertionError("network used")), \
                    mock.patch("socket.create_connection", side_effect=AssertionError("network used")):
                payload = figures_module.match_project(project, vision_responses=[response])
            result = payload["figures"][0]
            self.assertEqual(result["status"], "approved")
            selection = result["selection"]
            self.assertEqual(selection["id"], "good-rear")
            stored = result["stored"]
            self.assertTrue(stored.startswith("assets/originals/sec-10-fig-1-"))
            self.assertTrue((project.root / stored).is_file())
            self.assertEqual(selection["path"], stored)
            proposed = result["proposed_binding"]
            self.assertEqual(proposed["asset"], stored)
            self.assertEqual(proposed["revision"], 2)
            self.assertEqual(proposed["source"]["license"], "CC-BY")
            self.assertEqual(proposed["source"]["attribution"], "Local Archive")
            self.assertEqual(proposed["status"], "approved")
            self.assertFalse(proposed["locked"])
            self.assertEqual(proposed["fit"], "contain")
            self.assertEqual(proposed["focus"], [0.5, 0.5])
            self.assertTrue(proposed["reason"])
            self.assertEqual(proposed["history"][-1]["action"], "auto_select")
            self.assertIn(stored, proposed["originals"])
            self.assertEqual((project.assets / "figures.json").read_bytes(), before,
                             "match_project must not write the binding record")

    def test_locked_binding_is_preferred_and_external_requests_are_payload_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            _tiny_png(project.assets / "originals" / "locked.png")
            record = json.loads((project.assets / "figures.json").read_text(encoding="utf-8"))
            record["figures"][0].update({
                "asset": "assets/originals/locked.png", "locked": True, "status": "approved",
                "source": {"kind": "user", "ref": "locked.png", "rights": "approved", "license": "owned",
                           "attribution": "Human"},
                "fit": "contain", "focus": [0.5, 0.5], "alt": "Locked", "caption": "Locked caption",
            })
            (project.assets / "figures.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            locked = figures_module.match_project(project)
            result = locked["figures"][0]
            self.assertEqual(result["status"], "locked")
            self.assertEqual(result["selection"]["path"], "assets/originals/locked.png")
            self.assertNotIn("proposed_binding", result)

            project.data["figures"] = {
                "collections": ["assets/collections/local"], "external_search": True, "generation": True,
            }
            project.save()
            record["figures"][0]["locked"] = False
            (project.assets / "figures.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            with mock.patch("socket.socket", side_effect=AssertionError("network used")), \
                    mock.patch("socket.create_connection", side_effect=AssertionError("network used")):
                payload = figures_module.match_project(project)
            self.assertEqual(payload["network_calls"], 0)
            self.assertTrue(payload["external_requests"])
            serialized = json.dumps(payload["external_requests"])
            self.assertNotIn(str(project.root), serialized)
            self.assertNotIn("assets/collections", serialized)
            search = next(item for item in payload["external_requests"] if item["kind"] == "search")
            self.assertFalse(search["upload_files"])
            self.assertTrue(search["query"])
            self.assertEqual(payload["figures"][0]["status"], "deferred")

    def test_figures_and_match_figures_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            argv = [sys.executable, str(SCRIPTS / "pdf_project.py"), "figures", str(project.root), "--json"]
            proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            figures_receipt = json.loads(proc.stdout)
            self.assertTrue(figures_receipt["ok"])
            self.assertEqual(len(figures_receipt["figures"]), 1)
            self.assertEqual(figures_receipt["figures"][0]["id"], "sec-10-fig-1")
            self.assertEqual(figures_receipt["record"], "assets/figures.json")
            argv = [sys.executable, str(SCRIPTS / "pdf_project.py"), "match-figures", str(project.root), "--json"]
            proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            match_receipt = json.loads(proc.stdout)
            self.assertTrue(match_receipt["ok"])
            self.assertFalse(match_receipt["vision"]["available"])
            self.assertEqual(match_receipt["summary"]["deferred"], 1)
            self.assertEqual(match_receipt["network_calls"], 0)
            request = match_receipt["figures"][0]["vision"]["request"]
            responses_path = project.root / "validation" / "vision.json"
            responses_path.write_text(json.dumps([figure_match.make_vision_response(request, "match")]),
                                      encoding="utf-8")
            argv = [sys.executable, str(SCRIPTS / "pdf_project.py"), "match-figures", str(project.root),
                    "--vision-response", str(responses_path), "--json"]
            proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = json.loads(proc.stdout)
            self.assertEqual(receipt["summary"]["approved"], 1)
            self.assertTrue(receipt["figures"][0]["proposed_binding"]["asset"].startswith("assets/originals/"))


def hashlib_digest(data) -> str:
    import hashlib

    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


if __name__ == "__main__":
    unittest.main()
