# -*- coding: utf-8 -*-
"""Tests for figure_assets.py and figure preview requests (package C).

Run from the repository root:
    python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_assets.py" -v
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import figure_assets  # noqa: E402
from pdfm import builder, checks_static, figure_match, figures as figures_module  # noqa: E402
from pdfm import project as project_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402
from preview_server import server as server_module, store  # noqa: E402


def make_png(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, size[0] // 2, size[1] // 2], fill=(235, 120, 40))
    draw.ellipse([size[0] // 3, size[1] // 3, size[0] - 1, size[1] - 1], fill=(245, 220, 70))
    image.save(path, format="PNG")
    return path


def make_project(parent: Path, name: str = "assets-test") -> project_module.Project:
    project = project_module.init(name, directory=parent)
    make_png(project.root / "assets" / "diagram.png", (1000, 750), (30, 90, 160))
    make_png(project.root / "assets" / "photo.png", (800, 600), (60, 140, 80))
    (project.content / "10-a.md").write_text(
        "# 第一章\n\n正文段落一，用于分页测试。\n\n"
        '<figure class="figure" data-figure-id="diagram-one"><img src="assets/diagram.png" '
        'alt="结构示意图"><figcaption>结构示意图说明</figcaption></figure>\n\n正文段落二。\n',
        encoding="utf-8",
    )
    (project.content / "20-b.md").write_text(
        "# 第二章\n\n正文段落三，用于分页测试。\n\n"
        '<figure class="figure" data-figure-id="decor-photo"><img src="assets/photo.png" '
        'alt="装饰照片"><figcaption>装饰照片说明</figcaption></figure>\n',
        encoding="utf-8",
    )
    return project


def fake_quick_verify(project, with_preview: bool = True, watermark=None) -> dict:
    project.validation.mkdir(parents=True, exist_ok=True)
    report = {
        "ok": True,
        "status": "passed",
        "failed_step": None,
        "errors": [],
        "warnings": [],
        "summary": {"errors": 0, "warnings": 0},
        "pdf": project.rel(project.draft_pdf) if project.draft_pdf.is_file() else None,
        "inputs": {"schema": "pdf-master-inputs/1", "source": "a", "render": "b", "settings": "c"},
    }
    project.report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return report


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "figure_assets.py"), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tempfile.gettempdir(), timeout=90,
    )


class FigureAssetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-figure-assets-")
        self.base = Path(self._tmp.name)
        self.project = make_project(self.base / "projects")
        self.portrait = make_png(self.base / "inputs" / "portrait.png", (600, 900), (120, 70, 160))
        self.landscape = make_png(self.base / "inputs" / "landscape.png", (1200, 800), (70, 120, 190))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- helpers -----------------------------------------------------------
    def _assert_error(self, code: str, func, *args, **kwargs) -> PdfmError:
        with self.assertRaises(PdfmError) as ctx:
            func(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        return ctx.exception

    def _apply(self, selector: str, action: str, options: dict, **kwargs) -> dict:
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            return figure_assets.run_action(self.project, selector, action, options, **kwargs)

    # -- listing and validation -------------------------------------------
    def test_list_show_and_preview_state(self) -> None:
        listing = figure_assets.list_figures(self.project)
        self.assertEqual([f["id"] for f in listing["figures"]], ["diagram-one", "decor-photo"])
        self.assertEqual(listing["locked_missing"], [])
        for item in listing["figures"]:
            self.assertEqual(item["revision"], 0)
            self.assertFalse(item["locked"])
            self.assertTrue(item["asset_exists"])
            self.assertEqual(item["fit"], "contain")
            self.assertFalse(item["needs_replacement"])
            self.assertIn("effective_dpi", item)
        shown = figure_assets.show_figure(self.project, "sec-20/decor-photo")
        self.assertEqual(shown["figure"]["id"], "decor-photo")
        self.assertIsNone(shown["binding"])
        self.assertIsInstance(shown["alternatives"], list)
        preview = figure_assets.preview_figures(self.project)
        self.assertEqual([f["id"] for f in preview], ["diagram-one", "decor-photo"])
        self.assertNotIn(str(self.base), json.dumps(preview, ensure_ascii=False))

    def test_validation_errors(self) -> None:
        self._assert_error("figure_action_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "explode", {})
        self._assert_error("figure_not_found", figure_assets.build_proposal,
                           self.project, "missing-id", "lock", {})
        self._assert_error("figure_file_not_found", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace", {"file": str(self.base / "nope.png")})
        bad_text = self.base / "inputs" / "not-image.png"
        bad_text.write_text("not an image", encoding="utf-8")
        self._assert_error("figure_image_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace", {"file": str(bad_text)})
        bmp = self.base / "inputs" / "picture.bmp"
        Image.new("RGB", (20, 20), (1, 2, 3)).save(bmp, format="BMP")
        self._assert_error("figure_image_unsupported", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace", {"file": str(bmp)})
        self._assert_error("figure_aspect_missing", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "fit": "cover", "confirm": True})
        self._assert_error("figure_aspect_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "fit": "cover", "aspect": "zero", "confirm": True})
        self._assert_error("figure_fit_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "fit": "stretch", "confirm": True})
        self._assert_error("figure_focus_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "focus": "1.5,0.5", "confirm": True})
        self._assert_error("figure_source_conflict", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "upload": "upload-0123456789abcdef.png"})
        self._assert_error("figure_upload_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace", {"upload": "../escape.png"})
        self._assert_error("figure_upload_missing", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"upload": "upload-0123456789abcdef.png"})
        self._assert_error("figure_not_bound", figure_assets.build_proposal,
                           self.project, "decor-photo", "crop", {"fit": "contain"})
        self._assert_error("figure_not_bound", figure_assets.build_proposal,
                           self.project, "decor-photo", "undo", {})

    def test_dry_run_requires_review_without_altering_project(self) -> None:
        before_log = (self.project.root / "workflow.log")
        log_text = before_log.read_text(encoding="utf-8") if before_log.is_file() else None
        proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "replace", {"file": str(self.portrait)})
        self.assertEqual(proposal["status"], "needs_review")
        codes = {item["code"] for item in proposal["review_reasons"]}
        self.assertIn("caption_contradiction_unverified", codes)
        self.assertEqual(proposal["vision_status"], "required")
        self.assertIsNotNone(proposal["vision_request"])
        self.assertIn(proposal["figure_id"], proposal["vision_request"]["request_id"])
        binding = proposal["proposed_binding"]
        self.assertEqual(binding["revision"], 1)
        self.assertTrue(binding["asset"].startswith("assets/originals/decor-photo-"))
        self.assertTrue(binding["locked"])
        self.assertFalse((self.project.root / binding["asset"]).exists())
        self.assertFalse((self.project.assets / "figures.json").exists())
        dry = figure_assets.preview_action(
            self.project, "decor-photo", "replace", {"file": str(self.portrait)},
            verify_copy=False, output_dir=self.base / "out")
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["applied"])
        self.assertEqual(dry["status"], "needs_review")
        self.assertEqual(dry["revision_before"], 0)
        self.assertEqual(dry["revision_after"], 1)
        self.assertFalse((self.project.assets / "figures.json").exists())
        self.assertFalse((self.project.root / binding["asset"]).exists())
        after_log = before_log.read_text(encoding="utf-8") if before_log.is_file() else None
        self.assertEqual(log_text, after_log)
        confirmed = figure_assets.preview_action(
            self.project, "decor-photo", "replace", {"file": str(self.portrait), "confirm": True},
            verify_copy=False, output_dir=self.base / "out")
        self.assertEqual(confirmed["status"], "preview")
        self.assertEqual(confirmed["vision_status"], "human_confirmed")
        self.assertEqual(confirmed["review_reasons"], [])
        png = Path(confirmed["side_by_side"])
        self.assertEqual(png.name, "comparison-decor-photo.png")
        self.assertTrue(png.is_file())
        with Image.open(png) as image:
            self.assertEqual(image.format, "PNG")
            self.assertGreater(image.width, image.height)
        changes = confirmed["comparison"]["changes"]
        self.assertTrue(changes["asset"]["changed"])
        self.assertEqual(changes["asset"]["from"], "assets/photo.png")
        self.assertEqual(changes["asset"]["to"], binding["asset"])
        self.assertFalse((self.project.assets / "figures.json").exists())

    def test_vision_response_gating(self) -> None:
        proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "replace", {"file": str(self.portrait)})
        request = proposal["vision_request"]
        mismatch = figure_match.make_vision_response(request, "mismatch", missing=["product label"])
        blocked = figure_assets.build_proposal(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "vision": [mismatch]})
        self.assertEqual(blocked["status"], "needs_review")
        self.assertEqual(blocked["vision_status"], "mismatch")
        self.assertIn("vision_mismatch", {item["code"] for item in blocked["review_reasons"]})
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            receipt = figure_assets.run_action(
                self.project, "decor-photo", "replace",
                {"file": str(self.portrait), "vision": [mismatch]})
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["status"], "needs_review")
        self.assertFalse((self.project.assets / "figures.json").exists())
        match = figure_match.make_vision_response(request, "match", visible=["plant"])
        ok_proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "vision": [match]})
        self.assertEqual(ok_proposal["status"], "ready")
        self.assertEqual(ok_proposal["vision_status"], "match")

        def broken_provider(_request):
            raise RuntimeError("host capability unavailable")

        errored = figure_assets.build_proposal(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "vision": broken_provider})
        self.assertEqual(errored["status"], "needs_review")
        self.assertEqual(errored["vision_status"], "error")
        self.assertIn("vision_provider_error", {item["code"] for item in errored["review_reasons"]})

        wrong_file = self.base / "inputs" / "missing-vision.json"
        self._assert_error("vision_response_invalid", figure_assets.build_proposal,
                           self.project, "decor-photo", "replace",
                           {"file": str(self.portrait), "vision": str(wrong_file)})

    def test_apply_locks_records_history_and_undo_restores(self) -> None:
        receipt = self._apply("decor-photo", "replace",
                              {"file": str(self.portrait), "confirm": True,
                               "attribution": "Photo by Test", "license": "CC0"},
                              output_dir=self.base / "out")
        self.assertTrue(receipt["ok"])
        self.assertTrue(receipt["applied"])
        self.assertEqual(receipt["status"], "applied")
        self.assertEqual(receipt["revision_before"], 0)
        self.assertEqual(receipt["revision_after"], 1)
        self.assertTrue(receipt["verification"]["ok"])
        self.assertTrue(Path(receipt["side_by_side"]).is_file())
        new_asset = receipt["proposed_binding"]["asset"]
        self.assertTrue((self.project.root / new_asset).is_file())
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        self.assertEqual(record["schema"], figures_module.FIGURES_SCHEMA)
        entries = {item["id"]: item for item in record["figures"]}
        self.assertNotIn("diagram-one", entries)
        entry = entries["decor-photo"]
        self.assertEqual(entry["revision"], 1)
        self.assertEqual(entry["asset"], new_asset)
        self.assertEqual(entry["fit"], "contain")
        self.assertEqual(entry["focus"], [0.5, 0.5])
        self.assertTrue(entry["locked"])
        self.assertEqual(entry["status"], "approved")
        self.assertEqual(entry["source"]["kind"], "user")
        self.assertEqual(entry["source"]["ref"], "portrait.png")
        self.assertEqual(entry["source"]["rights"], "approved")
        self.assertEqual(entry["source"]["attribution"], "Photo by Test")
        self.assertEqual(entry["source"]["license"], "CC0")
        self.assertEqual(entry["originals"], [new_asset])
        self.assertEqual([item["revision"] for item in entry["history"]], [1])

        # Crop creates revision 2 with cover fit, aspect and focus.
        crop = self._apply("decor-photo", "crop",
                           {"fit": "cover", "aspect": "3:2", "focus": "0.2,0.8",
                            "confirm_crop_loss": True}, output_dir=self.base / "out")
        self.assertTrue(crop["applied"])
        self.assertEqual(crop["revision_after"], 2)
        codes = {item["code"] for item in crop["warnings"]}
        self.assertIn("large_crop_loss", codes)
        self.assertIn("critical_detail_at_risk", codes)
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        entry = {item["id"]: item for item in record["figures"]}["decor-photo"]
        self.assertEqual(entry["fit"], "cover")
        self.assertEqual(entry["aspect"], "3:2")
        self.assertEqual(entry["focus"], [0.2, 0.8])
        self.assertEqual([item["revision"] for item in entry["history"]], [1, 2])
        res = entry["history"][1]["fit"]
        self.assertEqual(res, "cover")

        manifest = builder.build(self.project)
        html = self.project.document_html.read_text(encoding="utf-8")
        self.assertIn('[data-pdfm-figure="decor-photo"] img { object-fit: cover; '
                      'object-position: 20% 80%; aspect-ratio: 3 / 2; }', html)
        self.assertIn('data-pdfm-figure-fit="cover"', html)
        figure = next(item for item in manifest["figures"] if item["id"] == "decor-photo")
        self.assertEqual(figure["binding"]["revision"], 2)

        # Undo restores the revision-1 layout and keeps the earlier asset.
        undo = self._apply("decor-photo", "undo", {}, output_dir=self.base / "out")
        self.assertTrue(undo["applied"])
        self.assertEqual(undo["revision_after"], 3)
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        entry = {item["id"]: item for item in record["figures"]}["decor-photo"]
        self.assertEqual(entry["revision"], 3)
        self.assertEqual(entry["asset"], new_asset)
        self.assertEqual(entry["fit"], "contain")
        self.assertNotIn("aspect", entry)
        self.assertEqual(entry["focus"], [0.5, 0.5])
        self.assertEqual(entry["source"]["attribution"], "Photo by Test")
        self.assertTrue(entry["locked"])
        self.assertEqual([item["revision"] for item in entry["history"]], [1, 2, 3])

        # Lock/unlock are revisions too, and unlock never alters the asset.
        unlocked = self._apply("decor-photo", "unlock", {}, output_dir=self.base / "out")
        self.assertTrue(unlocked["applied"])
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        entry = {item["id"]: item for item in record["figures"]}["decor-photo"]
        self.assertFalse(entry["locked"])
        self.assertEqual(entry["revision"], 4)

    def test_candidate_selection_and_rejection(self) -> None:
        wide = make_png(self.project.root / "assets" / "originals" / "candidate-wide.png",
                        (1200, 800), (90, 160, 110))
        make_png(self.project.root / "assets" / "originals" / "candidate-small.png",
                 (500, 400), (160, 90, 110))
        shown = figure_assets.show_figure(self.project, "decor-photo")
        alt_ids = [item["id"] for item in shown["alternatives"]]
        self.assertIn("candidate-wide", alt_ids)
        self.assertNotIn("candidate-small", alt_ids)
        proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "candidate",
            {"candidate": "candidate-wide"})
        self.assertEqual(proposal["status"], "needs_review")
        self.assertIn("caption_contradiction_unverified",
                      {item["code"] for item in proposal["review_reasons"]})
        self.assertEqual(proposal["vision_status"], "required")
        binding = proposal["proposed_binding"]
        self.assertEqual(binding["revision"], 1)
        self.assertEqual(binding["source"]["kind"], "user")
        self.assertEqual(binding["source"]["ref"], "assets/originals/candidate-wide.png")
        self.assertEqual(binding["asset"], f"assets/originals/decor-photo-{figure_assets.sha256_file(wide)[:12]}.png")
        self.assertFalse((self.project.root / binding["asset"]).exists())
        self._assert_error("figure_candidate_not_found", figure_assets.build_proposal,
                           self.project, "decor-photo", "candidate", {"candidate": "missing-id"})
        rejected = self._assert_error(
            "figure_candidate_rejected", figure_assets.build_proposal,
            self.project, "decor-photo", "candidate", {"candidate": "candidate-small"})
        self.assertEqual(rejected.details["reason"], "insufficient_resolution")
        self._assert_error("figure_candidate_missing", figure_assets.build_proposal,
                           self.project, "decor-photo", "candidate", {})
        applied = self._apply("decor-photo", "candidate",
                              {"candidate": "candidate-wide", "confirm": True,
                               "attribution": "Local Candidate", "license": "owned"})
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["revision_after"], 1)
        entry = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))["figures"][0]
        self.assertEqual(entry["asset"], binding["asset"])
        self.assertTrue((self.project.root / entry["asset"]).is_file())
        self.assertEqual(entry["source"]["attribution"], "Local Candidate")
        self.assertTrue(entry["locked"])

    def test_evidence_cover_crop_needs_confirmation(self) -> None:
        options = {"file": str(self.landscape), "fit": "cover", "aspect": "3:2",
                   "confirm": True, "focus": "0.5,0.25"}
        proposal = figure_assets.build_proposal(self.project, "diagram-one", "replace", options)
        self.assertEqual(proposal["status"], "needs_review")
        self.assertIn("crop_not_allowed_for_evidence",
                      {item["code"] for item in proposal["review_reasons"]})
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            receipt = figure_assets.run_action(self.project, "diagram-one", "replace", options)
        self.assertFalse(receipt["applied"])
        self.assertFalse((self.project.assets / "figures.json").exists())
        options["confirm_crop_loss"] = True
        allowed = figure_assets.build_proposal(self.project, "diagram-one", "replace", options)
        self.assertEqual(allowed["status"], "ready")
        after = allowed["after"]
        self.assertEqual(after["fit"], "cover")
        self.assertEqual(after["aspect"], "3:2")
        self.assertEqual(after["focus"], [0.5, 0.25])
        # 1200x800 cropped to 3:2 keeps the full 1200 width, 800 tall (ratio already 1.5).
        self.assertAlmostEqual(after["effective_resolution"]["cropped_fraction"], 0.0, places=3)
        self.assertEqual(after["crop_box"], [0.0, 0.0, 1.0, 1.0])

    def test_upload_intake_and_request_apply_once(self) -> None:
        raw = self.portrait.read_bytes()
        info = figure_assets.store_intake_upload(self.project, raw)
        upload = info["upload"]
        self.assertRegex(upload, figure_assets.UPLOAD_RE)
        path = figure_assets.intake_path(self.project, upload)
        self.assertIsNotNone(path)
        self.assertTrue(path.is_file())
        with Image.open(path) as image:
            self.assertEqual(image.size, (600, 900))
        self.assertIsNone(figure_assets.intake_path(self.project, "upload-xyz.png"))
        self.assertIsNone(figure_assets.intake_path(self.project, "../upload-0123456789abcdef.png"))
        try:
            figure_assets.store_intake_upload(self.project, b"")
        except PdfmError as exc:
            self.assertEqual(exc.code, "figure_image_invalid")
        else:
            self.fail("empty upload must fail")

        digest = figure_assets.current_draft_digest(self.project)
        request_id = "req-0123456789abcdef"
        item = store.append_annotation(
            self.project, page=1, section="sec-20", kind="figure", note="replace decor-photo",
            request_id=request_id, figure_id="decor-photo", action="replace",
            expected_revision=0, draft_digest=digest, upload=upload,
            fit="cover", focus="0.5,0.5", aspect="3:2",
        )
        self.assertEqual(item["request_id"], request_id)
        pending = figure_assets.list_figures(self.project)["pending_requests"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["request_id"], request_id)
        self.assertEqual(pending[0]["upload"], upload)

        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            receipt = figure_assets.service_request(
                self.project, request_id,
                {"confirm": True, "confirm_crop_loss": True, "vision": None, "no_lock": False},
                output_dir=self.base / "out")
        self.assertTrue(receipt["applied"])
        self.assertEqual(receipt["status"], "applied")
        self.assertEqual(receipt["request_id"], request_id)
        self.assertEqual(receipt["revision_after"], 1)
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())
        status = store.summary(self.project)
        self.assertEqual(status["pending"], [])
        self.assertEqual(status["applied"], 1)
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            again = figure_assets.service_request(
                self.project, request_id,
                {"confirm": True, "confirm_crop_loss": True, "vision": None, "no_lock": False})
        self.assertTrue(again["ok"])
        self.assertFalse(again["applied"])
        self.assertEqual(again["status"], "already_applied")
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        entry = {item["id"]: item for item in record["figures"]}["decor-photo"]
        self.assertEqual(entry["revision"], 1)
        self.assertEqual(entry["request_id"], request_id)
        self.assertEqual(entry["source"]["kind"], "user")
        self.assertEqual(entry["source"]["ref"], upload)
        self.assertEqual(entry["fit"], "cover")
        self.assertEqual(entry["aspect"], "3:2")

    def test_stale_and_invalid_requests_are_rejected(self) -> None:
        digest = figure_assets.current_draft_digest(self.project)
        store.append_annotation(
            self.project, page=1, section="sec-20", kind="figure", note="lock",
            request_id="req-aaaaaaaaaaaaaaaa", figure_id="decor-photo", action="lock",
            expected_revision=5, draft_digest=digest,
        )
        err = self._assert_error(
            "figure_request_stale", figure_assets.service_request,
            self.project, "req-aaaaaaaaaaaaaaaa", {"vision": None})
        self.assertEqual(err.details["reason"], "revision")
        self.assertEqual(err.details["expected_revision"], 5)
        store.append_annotation(
            self.project, page=1, section="sec-20", kind="figure", note="lock",
            request_id="req-bbbbbbbbbbbbbbbb", figure_id="decor-photo", action="lock",
            expected_revision=0, draft_digest="f" * 64,
        )
        err = self._assert_error(
            "figure_request_stale", figure_assets.service_request,
            self.project, "req-bbbbbbbbbbbbbbbb", {"vision": None})
        self.assertEqual(err.details["reason"], "draft_digest")
        self._assert_error("figure_request_not_found", figure_assets.service_request,
                           self.project, "req-ffffffffffffffff", {"vision": None})
        store.append_annotation(
            self.project, page=1, section="sec-20", kind="note", note="ordinary note",
        )
        ordinary = [item for item in store.summary(self.project)["items"] if item.get("kind") == "note"][0]
        self._assert_error("figure_request_invalid", figure_assets.service_request,
                           self.project, ordinary["id"], {"vision": None})

    def test_missing_locked_file_blocks_and_lists_for_replacement(self) -> None:
        receipt = self._apply("decor-photo", "replace",
                              {"file": str(self.portrait), "confirm": True})
        asset = receipt["proposed_binding"]["asset"]
        (self.project.root / asset).unlink()
        listing = figure_assets.list_figures(self.project)
        missing = listing["locked_missing"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["figure_id"], "decor-photo")
        self.assertTrue(missing[0]["needs_replacement"])
        self.assertIn(asset, missing[0]["message"])
        issues = [item for item in listing["issues"] if item.get("code") == "figure_asset_missing"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].get("severity"), "error")
        view = next(item for item in listing["figures"] if item["id"] == "decor-photo")
        self.assertTrue(view["needs_replacement"])
        self.assertFalse(view["asset_exists"])
        preview = {item["id"]: item for item in figure_assets.preview_figures(self.project)}
        self.assertTrue(preview["decor-photo"]["needs_replacement"])
        manifest = builder.build(self.project, write=False)
        self.assertIn("figure_asset_missing",
                      {item["code"] for item in checks_static.run(self.project, manifest)})
        # Replacing the missing file fixes the listing without touching diagram-one.
        fixed = self._apply("decor-photo", "replace",
                            {"file": str(self.portrait), "confirm": True})
        self.assertTrue(fixed["applied"])
        self.assertEqual(figure_assets.list_figures(self.project)["locked_missing"], [])

    def test_side_by_side_image_and_panel_geometry(self) -> None:
        proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "fit": "cover", "aspect": "1:1",
             "focus": "0.0,1.0", "confirm": True, "confirm_crop_loss": True})
        receipt = figure_assets.preview_action(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "fit": "cover", "aspect": "1:1",
             "focus": "0.0,1.0", "confirm": True, "confirm_crop_loss": True},
            verify_copy=False, include_image_bytes=True)
        raw = receipt["_image_bytes"]
        with Image.open(io.BytesIO(raw)) as image:
            panel_w, panel_h = figure_assets.SIDE_PANEL
            self.assertEqual(image.size, (panel_w * 2 + 16 * 3, panel_h + 26 + 28))
        projected = figure_assets.side_by_side_png(self.project, proposal)
        self.assertTrue(projected.startswith(b"\x89PNG"))
        self.assertEqual(receipt["pagination"]["verified"], False)

    def test_copy_verification_never_touches_real_project(self) -> None:
        def snapshot(root: Path) -> dict[str, int]:
            return {str(path.relative_to(root)): path.stat().st_size
                    for path in root.rglob("*") if path.is_file()}
        before = snapshot(self.project.root)
        seen: dict = {}

        def spy(project, with_preview: bool = True, watermark=None) -> dict:
            seen["root"] = project.root
            record_path = project.assets / "figures.json"
            seen["record_exists"] = record_path.is_file()
            if seen["record_exists"]:
                seen["record"] = json.loads(record_path.read_text(encoding="utf-8"))
            return fake_quick_verify(project, with_preview=with_preview, watermark=watermark)

        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=spy):
            receipt = figure_assets.preview_action(
                self.project, "decor-photo", "replace",
                {"file": str(self.portrait), "confirm": True},
                verify_copy=True, output_dir=self.base / "out")
        self.assertTrue(receipt["dry_run"])
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["status"], "preview")
        self.assertTrue(receipt["verification"]["ok"])
        self.assertNotEqual(seen["root"], self.project.root)
        self.assertTrue(seen["record_exists"])
        self.assertEqual(seen["record"]["figures"][0]["revision"], 1)
        self.assertFalse(seen["root"].exists())
        self.assertFalse((self.project.assets / "figures.json").exists())
        after = snapshot(self.project.root)
        self.assertEqual(before, after)

    def test_shared_image_replacement_survives_reopen_match_and_undo(self) -> None:
        (self.project.content / "20-b.md").write_text(
            "# 第二章\n\n正文段落三，用于分页测试。\n\n"
            '<figure class="figure" data-figure-id="diagram-two"><img src="assets/diagram.png" '
            'alt="第二处结构示意图"><figcaption>第二处结构示意图说明</figcaption></figure>\n',
            encoding="utf-8",
        )
        builder.build(self.project)
        old_digest = figure_assets.current_draft_digest(self.project)
        store.append_annotation(
            self.project, page=1, section="sec-20", kind="figure", note="stale revision",
            request_id="req-cccccccccccccccc", figure_id="diagram-two", action="lock",
            expected_revision=0, draft_digest=old_digest,
        )
        store.append_annotation(
            self.project, page=1, section="sec-20", kind="figure", note="stale draft",
            request_id="req-dddddddddddddddd", figure_id="diagram-two", action="lock",
            expected_revision=2, draft_digest=old_digest,
        )
        replaced = self._apply(
            "diagram-two", "replace",
            {"file": str(self.portrait), "confirm": True, "attribution": "Photo by Test",
             "license": "CC0", "caption": "竖版图注", "alt": "竖版结构图"},
            output_dir=self.base / "out",
        )
        replacement_asset = replaced["proposed_binding"]["asset"]
        first = figure_assets.show_figure(self.project, "diagram-one")["figure"]
        self.assertEqual(first["asset"], "assets/diagram.png")
        self.assertIsNone(figure_assets.show_figure(self.project, "diagram-one")["binding"])

        cropped = self._apply(
            "diagram-two", "crop",
            {"fit": "cover", "aspect": "3:2", "focus": "0.2,0.8", "confirm_crop_loss": True},
            output_dir=self.base / "out",
        )
        self.assertEqual(cropped["revision_after"], 2)
        first_content = self.project.content / "10-a.md"
        first_content.write_text(
            first_content.read_text(encoding="utf-8").replace(
                "正文段落一，用于分页测试。",
                "前文新增内容，用于触发后续图位重新分页。" * 80,
            ),
            encoding="utf-8",
        )
        builder.build(self.project)
        reopened = project_module.load(self.project.root)
        matched = figure_match.match_project(reopened)
        second_match = next(item for item in matched["figures"] if item["figure_id"] == "diagram-two")
        self.assertEqual(second_match["status"], "locked")
        self.assertTrue(second_match["locked"])
        self.assertEqual(second_match["selection"]["path"], replacement_asset)
        first_after_view = figure_assets.show_figure(reopened, "diagram-one")
        first_after = first_after_view["figure"]
        self.assertEqual(first_after["asset"], "assets/diagram.png")
        self.assertIsNone(first_after_view["binding"])
        record = json.loads((reopened.assets / "figures.json").read_text(encoding="utf-8"))
        second = next(item for item in record["figures"] if item["id"] == "diagram-two")
        self.assertEqual(second["focus"], [0.2, 0.8])
        self.assertEqual(second["fit"], "cover")
        self.assertTrue(second["locked"])

        err = self._assert_error(
            "figure_request_stale", figure_assets.service_request,
            reopened, "req-cccccccccccccccc", {"vision": None})
        self.assertEqual(err.details["reason"], "revision")
        err = self._assert_error(
            "figure_request_stale", figure_assets.service_request,
            reopened, "req-dddddddddddddddd", {"vision": None})
        self.assertEqual(err.details["reason"], "draft_digest")

        undo = self._apply("diagram-two", "undo", {}, output_dir=self.base / "out")
        self.assertEqual(undo["revision_after"], 3)
        restored = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        second = next(item for item in restored["figures"] if item["id"] == "diagram-two")
        self.assertEqual(second["asset"], replacement_asset)
        self.assertEqual(second["fit"], "contain")
        self.assertEqual(second["focus"], [0.5, 0.5])
        self.assertNotIn("aspect", second)
        self.assertEqual(second["source"]["attribution"], "Photo by Test")
        self.assertEqual(second["source"]["license"], "CC0")
        self.assertEqual(second["caption"], "竖版图注")
        self.assertEqual(second["alt"], "竖版结构图")
        first_final = figure_assets.show_figure(self.project, "diagram-one")["figure"]
        self.assertEqual(first_final["asset"], "assets/diagram.png")

    def test_pagination_and_copy_verification_in_temp_copy(self) -> None:
        # A copy verification must not mutate the real project; use a fabricated after state.
        receipt = figure_assets.preview_action(
            self.project, "decor-photo", "replace",
            {"file": str(self.portrait), "confirm": True},
            verify_copy=False)
        self.assertFalse((self.project.assets / "figures.json").exists())
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify) as check:
            with mock.patch.object(figure_assets, "_render_info") as render_info:
                render_info.side_effect = [
                    {"pages": 3, "page_map": {"sec-10": 1, "sec-20": 2}, "labels": [],
                     "outline": [], "manifest": None, "fingerprints": ["a", "b", "c"]},
                    {"pages": 4, "page_map": {"sec-10": 1, "sec-20": 3}, "labels": [],
                     "outline": [], "manifest": None, "fingerprints": ["a", "x", "b", "c"]},
                ]
                applied = figure_assets.run_action(
                    self.project, "decor-photo", "replace",
                    {"file": str(self.portrait), "confirm": True})
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["pagination"]["before_pages"], 3)
        self.assertEqual(applied["pagination"]["after_pages"], 4)
        self.assertTrue(applied["pagination"]["verified"])
        self.assertTrue(check.called)
        self.assertTrue(Path(applied["side_by_side"]).is_file())
        # Clean up the temporary comparison image created in the system temp dir.
        with contextlib.suppress(OSError):
            Path(applied["side_by_side"]).unlink()
        with contextlib.suppress(OSError):
            Path(applied["side_by_side"]).parent.rmdir()
        # Exercise the pagination comparison directly with fabricated before/after page data.
        before_info = {"pages": 3, "page_map": {"sec-10": 1, "sec-20": 2}, "labels": [],
                       "outline": [], "manifest": {"figures": [{"id": "decor-photo", "page": 2}]},
                       "fingerprints": ["a", "b", "c"]}
        after_info = {"pages": 4, "page_map": {"sec-10": 1, "sec-20": 3}, "labels": [],
                      "outline": [], "manifest": {"figures": [{"id": "decor-photo", "page": 3}]},
                      "fingerprints": ["a", "x", "b", "c"]}
        proposal = figure_assets.build_proposal(
            self.project, "decor-photo", "replace", {"file": str(self.portrait), "confirm": True})
        proposal["before"]["page"] = 2
        pagination = figure_assets._pagination(proposal, before_info, after_info,
                                               verified=True)
        self.assertEqual(pagination["before_pages"], 3)
        self.assertEqual(pagination["after_pages"], 4)
        self.assertEqual(pagination["page_delta"], 1)
        self.assertEqual(pagination["changed_pages"], [2, 3])
        self.assertEqual(pagination["added_pages"], [4])
        self.assertEqual(pagination["affected_pages"], [2, 3, 4])
        self.assertEqual(pagination["figure_page_before"], 2)
        self.assertEqual(pagination["figure_page_after"], 3)
        self.assertTrue(pagination["verified"])
        self.assertEqual(pagination["page_map"], {"sec-10": 1, "sec-20": 3})

    def test_cli_receipts_and_human_output(self) -> None:
        listed = run_cli(self.project.root, "list", "--json")
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        payload = json.loads(listed.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual([item["id"] for item in payload["figures"]], ["diagram-one", "decor-photo"])
        shown = run_cli(self.project.root, "show", "decor-photo", "--json")
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["figure"]["id"], "decor-photo")
        dry = run_cli(self.project.root, "replace", "decor-photo", "--file", str(self.portrait),
                      "--confirm", "--dry-run", "--no-verify-copy", "--json")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        dry_payload = json.loads(dry.stdout)
        self.assertTrue(dry_payload["dry_run"])
        self.assertFalse(dry_payload["applied"])
        self.assertEqual(dry_payload["status"], "preview")
        self.assertEqual(dry_payload["figure_id"], "decor-photo")
        self.assertFalse((self.project.assets / "figures.json").exists())
        human = run_cli(self.project.root, "list")
        self.assertEqual(human.returncode, 0, human.stdout + human.stderr)
        self.assertIn("decor-photo", human.stdout)
        failed = run_cli(self.project.root, "lock", "no-such-figure", "--json")
        self.assertEqual(failed.returncode, 2)
        error = json.loads(failed.stdout)
        self.assertFalse(error["ok"])
        self.assertEqual(error["error"]["code"], "figure_not_found")


def _http(port: int, method: str, path: str, body: Any = None,
          headers: dict[str, str] | None = None, timeout: float = 15.0) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        response = conn.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        conn.close()


class FigurePreviewServerTests(unittest.TestCase):
    """End-to-end preview page API on a real figure project (browser upload path)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pdfm-figure-preview-http-")
        self.base = Path(self._tmp.name)
        self.project = make_project(self.base / "projects")
        self.portrait = make_png(self.base / "inputs" / "portrait.png", (600, 900), (150, 60, 90))
        self.upload_token = "upload-token-e2e-0123456789"
        self.httpd = server_module.make_server(
            self.project, port=0, token="shutdown-token-e2e", upload_token=self.upload_token)
        self.port = self.httpd.port
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self._tmp.cleanup()

    def _json(self, data: bytes) -> Any:
        return json.loads(data.decode("utf-8"))

    def _upload(self) -> str:
        status, _, data = _http(
            self.port, "POST", "/api/figures/upload", self.portrait.read_bytes(),
            headers={"Content-Type": "image/png", "X-Upload-Token": self.upload_token})
        self.assertEqual(status, 200, data)
        upload = self._json(data)["upload"]
        self.assertRegex(upload, r"^upload-[0-9a-f]{16}\.png$")
        return upload

    def test_page_and_figure_endpoints_round_trip(self) -> None:
        status, headers, data = _http(self.port, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        html = data.decode("utf-8")
        for marker in ('id="figurePanel"', 'id="figureList"', 'id="figureEditor"',
                       'id="figFile"', 'id="figPreviewBtn"', 'id="figRecordBtn"',
                       'id="figLockBtn"', 'id="figUnlockBtn"', 'id="figUndoBtn"',
                       'id="figureOverlay"', 'id="figCompare"'):
            self.assertIn(marker, html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<link", html)

        status, _, data = _http(self.port, "GET", "/api/figures")
        self.assertEqual(status, 200)
        initial = self._json(data)
        self.assertTrue(initial["ok"])
        figures = {item["id"]: item for item in initial["figures"]}
        self.assertEqual(sorted(figures), ["decor-photo", "diagram-one"])
        self.assertEqual(figures["decor-photo"]["revision"], 0)
        self.assertEqual(figures["decor-photo"]["page"], None)
        self.assertEqual(figures["decor-photo"]["bounds"], None)
        self.assertEqual(initial["upload_token"], self.upload_token)
        digest = initial["draft_digest"]

        upload = self._upload()
        preview_body = {
            "figure_id": "decor-photo", "action": "replace", "upload": upload,
            "fit": "cover", "aspect": "3:2", "focus": [0.2, 0.8],
            "caption": "新图注", "alt": "新替代文本",
            "attribution": "Tester", "license": "CC0", "verify": False,
        }
        status, _, data = _http(self.port, "POST", "/api/figures/preview", preview_body)
        self.assertEqual(status, 200, data)
        receipt = self._json(data)
        self.assertTrue(receipt["ok"])
        self.assertTrue(receipt["dry_run"])
        self.assertFalse(receipt["applied"])
        self.assertEqual(receipt["status"], "needs_review")
        self.assertIn("caption_contradiction_unverified",
                      {item["code"] for item in receipt["review_reasons"]})
        self.assertNotIn("_image_bytes", receipt)
        image_url = receipt["image_url"]
        self.assertRegex(image_url, r"^/api/figures/preview/img-[0-9a-f]{16}\.png$")
        self.assertTrue(receipt["comparison"]["changes"]["asset"]["changed"])
        self.assertEqual(receipt["comparison"]["changes"]["asset"]["to"],
                         receipt["proposed_binding"]["asset"])
        self.assertFalse((self.project.assets / "figures.json").exists())
        self.assertTrue((self.project.live_preview / "intake" / upload).is_file())

        status, headers, image = _http(self.port, "GET", image_url)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/png")
        with Image.open(io.BytesIO(image)) as compare:
            panel_w, panel_h = figure_assets.SIDE_PANEL
            self.assertEqual(compare.size, (panel_w * 2 + 16 * 3, panel_h + 26 + 28))
        status, _, _ = _http(self.port, "GET", "/api/figures/preview/img-0000000000000000.png")
        self.assertEqual(status, 404)

        # Invalid preview payloads are rejected without touching the project.
        for payload, code in (
            ({"figure_id": "no-such", "action": "lock"}, "figure_not_found"),
            ({"figure_id": "decor-photo", "action": "explode"}, "invalid_figure_action"),
            ({"figure_id": "decor-photo", "action": "replace"}, "figure_file_missing"),
            ({"figure_id": "decor-photo", "action": "replace", "upload": upload,
              "file": "C:/secret.png"}, "invalid_upload"),
        ):
            with self.subTest(payload=payload):
                status, _, data = _http(self.port, "POST", "/api/figures/preview", payload)
                self.assertEqual(status, 400, data)
                self.assertEqual(self._json(data)["error"]["code"], code)

        # Record the visible request, then apply it once through the figure command path.
        status, _, data = _http(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-20", "kind": "figure", "note": "replace decor-photo",
            "action": "replace", "figure_id": "decor-photo", "expected_revision": 0,
            "draft_digest": digest, "upload": upload, "fit": "cover", "aspect": "3:2",
            "focus": [0.2, 0.8], "caption": "新图注", "alt": "新替代文本",
            "attribution": "Tester", "license": "CC0",
        })
        self.assertEqual(status, 200, data)
        created = self._json(data)
        request_id = created["request_id"]
        self.assertRegex(request_id, r"^req-[0-9a-f]{16}$")
        status, _, data = _http(self.port, "GET", "/api/state")
        pending = self._json(data)["pending"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["request_id"], request_id)
        self.assertEqual(pending[0]["action"], "replace")
        self.assertEqual(pending[0]["focus"], [0.2, 0.8])
        self.assertEqual(pending[0]["aspect"], "3:2")

        status, _, data = _http(self.port, "GET", "/api/figures")
        digest_after = self._json(data)["draft_digest"]
        self.assertEqual(digest, digest_after)
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            applied = figure_assets.service_request(
                self.project, request_id,
                {"confirm": True, "confirm_crop_loss": True, "vision": None, "no_lock": False},
                output_dir=self.base / "out")
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["request_id"], request_id)
        self.assertFalse((self.project.live_preview / "intake" / upload).exists())

        status, _, data = _http(self.port, "GET", "/api/figures")
        figures = {item["id"]: item for item in self._json(data)["figures"]}
        updated = figures["decor-photo"]
        self.assertEqual(updated["revision"], 1)
        self.assertTrue(updated["locked"])
        self.assertEqual(updated["fit"], "cover")
        self.assertEqual(updated["aspect"], "3:2")
        self.assertEqual(updated["focus"], [0.2, 0.8])
        self.assertEqual(updated["caption"], "新图注")
        self.assertEqual(updated["alt"], "新替代文本")
        self.assertEqual(updated["attribution"], "Tester")
        self.assertTrue(updated["asset_exists"])
        self.assertTrue(updated["asset"].startswith("assets/originals/decor-photo-"))
        self.assertEqual(figures["diagram-one"]["revision"], 0)

        # Stale request (old revision) is rejected after the apply.
        status, _, data = _http(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-20", "kind": "figure", "note": "old",
            "action": "lock", "figure_id": "decor-photo", "expected_revision": 0,
            "draft_digest": digest_after,
        })
        self.assertEqual(status, 200, data)
        stale_id = self._json(data)["request_id"]
        with self.assertRaises(PdfmError) as ctx:
            figure_assets.service_request(
                self.project, stale_id, {"vision": None, "confirm": False,
                                         "confirm_crop_loss": False, "no_lock": False})
        self.assertEqual(ctx.exception.code, "figure_request_stale")

        # Unlock through the page API and apply it as revision 2.
        status, _, data = _http(self.port, "POST", "/api/figures/preview", {
            "figure_id": "decor-photo", "action": "unlock", "verify": False})
        self.assertEqual(status, 200, data)
        unlock_receipt = self._json(data)
        self.assertEqual(unlock_receipt["status"], "preview")
        self.assertTrue(unlock_receipt["comparison"]["changes"]["locked"]["changed"])
        self.assertFalse(unlock_receipt["comparison"]["changes"]["locked"]["to"])
        status, _, data = _http(self.port, "POST", "/api/annotations", {
            "page": 1, "section": "sec-20", "kind": "figure", "note": "unlock decor-photo",
            "action": "unlock", "figure_id": "decor-photo", "expected_revision": 1,
            "draft_digest": digest_after,
        })
        self.assertEqual(status, 200, data)
        unlock_id = self._json(data)["request_id"]
        with mock.patch.object(figure_assets.pipeline, "quick_verify", side_effect=fake_quick_verify):
            unlocked = figure_assets.service_request(
                self.project, unlock_id,
                {"vision": None, "confirm": False, "confirm_crop_loss": False, "no_lock": False},
                output_dir=self.base / "out")
        self.assertTrue(unlocked["applied"])
        self.assertEqual(unlocked["revision_after"], 2)
        record = json.loads((self.project.assets / "figures.json").read_text(encoding="utf-8"))
        entry = {item["id"]: item for item in record["figures"]}["decor-photo"]
        self.assertFalse(entry["locked"])
        self.assertEqual(entry["revision"], 2)
        self.assertEqual(entry["asset"], receipt["proposed_binding"]["asset"])


if __name__ == "__main__":
    unittest.main()
