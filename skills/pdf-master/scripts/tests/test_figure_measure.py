# -*- coding: utf-8 -*-
"""Figure geometry measured on the rendered PDF."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import figure_measure  # noqa: E402
from pdfm import project as project_module  # noqa: E402


def _png(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


class MeasureFiguresTests(unittest.TestCase):
    def _project(self, tmp: str) -> project_module.Project:
        return project_module.init("t", directory=tmp)

    def _pdf(self, project: project_module.Project, pages: list[list[tuple[str, tuple[float, float, float, float]]]]) -> Path:
        import fitz

        doc = fitz.open()
        for images in pages:
            page = doc.new_page(width=595, height=842)
            for name, rect in images:
                page.insert_image(fitz.Rect(*rect), filename=str(project.root / name))
        target = project.build / "draft.pdf"
        target.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(target))
        doc.close()
        return target

    def test_page_and_bounds_follow_the_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            _png(project.assets / "flow.png", (1200, 520), (200, 40, 40))
            _png(project.assets / "other.png", (1200, 520), (20, 60, 200))
            pdf = self._pdf(project, [
                [("assets/other.png", (50, 60, 450, 233))],
                [("assets/flow.png", (72, 100, 400, 242))],
            ])
            records = [
                {"id": "sec-00-fig-1", "kind": "image", "asset": "assets/other.png", "section": "sec-00"},
                {"id": "sec-10-fig-1", "kind": "image", "asset": "assets/flow.png", "section": "sec-10"},
            ]
            measured = figure_measure.measure_figures(pdf, records, project,
                                                      {"sec-00": (1, 1), "sec-10": (2, 2)})
            self.assertEqual([item["id"] for item in measured], ["sec-00-fig-1", "sec-10-fig-1"])
            self.assertEqual([item["page"] for item in measured], [1, 2])
            for actual, expected in zip(measured[1]["bounds"], [72.0, 100.0, 328.0, 142.0]):
                self.assertAlmostEqual(actual, expected, delta=0.5)

    def test_same_asset_twice_is_matched_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            _png(project.assets / "flow.png", (800, 400), (10, 120, 60))
            pdf = self._pdf(project, [
                [("assets/flow.png", (40, 40, 240, 140))],
                [("assets/flow.png", (300, 500, 560, 630))],
            ])
            records = [
                {"id": "sec-10-fig-1", "kind": "image", "asset": "assets/flow.png", "section": "sec-10"},
                {"id": "sec-10-fig-2", "kind": "image", "asset": "assets/flow.png", "section": "sec-10"},
            ]
            measured = figure_measure.measure_figures(pdf, records, project, {"sec-10": (1, 2)})
            self.assertEqual([(item["page"], item["bounds"][0]) for item in measured], [(1, 40.0), (2, 300.0)])

    def test_cover_crop_is_matched_by_its_box_aspect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            _png(project.assets / "photo.png", (600, 900), (30, 90, 160))
            _png(project.assets / "window.png", (600, 400), (30, 90, 160))  # the visible 3:2 crop
            pdf = self._pdf(project, [[("assets/window.png", (51, 200, 351, 400))]])
            records = [{"id": "sec-20-fig-1", "kind": "image", "asset": "assets/photo.png", "section": "sec-20",
                        "binding": {"fit": "cover", "aspect": "3:2"}}]
            measured = figure_measure.measure_figures(pdf, records, project, {"sec-20": (1, 1)})
            self.assertEqual([item["id"] for item in measured], ["sec-20-fig-1"])
            self.assertEqual(measured[0]["page"], 1)
            for actual, expected in zip(measured[0]["bounds"], [51.0, 200.0, 300.0, 200.0]):
                self.assertAlmostEqual(actual, expected, delta=0.5)

    def test_inline_svg_and_unknown_assets_are_not_measured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            _png(project.assets / "flow.png", (640, 360), (0, 0, 0))
            pdf = self._pdf(project, [[("assets/flow.png", (10, 10, 210, 122.5))]])
            records = [
                {"id": "sec-10-fig-1", "kind": "svg", "asset": None, "section": "sec-10"},
                {"id": "sec-10-fig-2", "kind": "image", "asset": "assets/missing.png", "section": "sec-10"},
            ]
            self.assertEqual(figure_measure.measure_figures(pdf, records, project, {"sec-10": (1, 1)}), [])


if __name__ == "__main__":
    unittest.main()
