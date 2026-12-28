# -*- coding: utf-8 -*-
"""Regression tests for ISSUE-12: model/count contradictions and stale review receipts.

Run from the repository root:
    python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -p "test_recheck_match.py" -v
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import figure_match  # noqa: E402
from pdfm import project as project_mod  # noqa: E402

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "figures" / "choices.json"


def _tiny_png(path: Path, color: tuple[int, int, int] = (10, 120, 40)) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 24), color).save(path, format="PNG")


class Issue12CandidateGateTests(unittest.TestCase):
    """Model and numeric port-count contradictions never auto-approve."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.base_case = cls.fixture["cases"][0]

    def _candidate(self, model: str, ports: int, *, suffix: str = "") -> dict:
        cand = copy.deepcopy(self.base_case["candidates"][0])
        cand["id"] = f"cand-{suffix or f'{model}-{ports}'}"
        cand["model"] = model
        cand["subject"] = model
        cand["view"] = "rear"
        cand["evidence"] = [f"model:{model}", "view:rear", f"ports:{ports}"]
        cand["caption"] = f"{model} rear panel with {ports} ports"
        cand["context"] = f"{model} rear panel {ports} network ports beside power inlet"
        return cand

    def _select_with_truthful_match(self, plan: dict, candidates: list[dict], figure_id: str = "fig-12") -> dict:
        declared: dict[str, list[str]] = {}

        def vision(request: dict) -> dict:
            cid = request["candidate"]["id"]
            return figure_match.make_vision_response(request, "match", visible=list(declared[cid]))

        for cand in candidates:
            declared[cand["id"]] = list(cand["evidence"])
        return figure_match.select_figure(plan, candidates, vision=vision, figure_id=figure_id)

    def test_doc_reproduction_single_candidate_matrix(self) -> None:
        plan = copy.deepcopy(self.base_case["plan"])
        expected_pass = figure_match.select_figure(
            plan, [self._candidate("router-v3", 2)],
            vision=lambda req: figure_match.make_vision_response(req, "match",
                                                                 visible=["model:router-v3", "view:rear", "ports:2"]),
            figure_id="fig-12",
        )
        self.assertEqual(expected_pass["status"], "approved")
        self.assertIsNotNone(expected_pass["selection"])

        cases = [
            ("router-v3", 2, True),
            ("router-v30", 2, False),
            ("router-v3", 20, False),
            ("router-v30", 20, False),
            ("router-v2", 2, False),
        ]
        for model, ports, should_pass in cases:
            with self.subTest(model=model, ports=ports):
                cand = self._candidate(model, ports)
                result = self._select_with_truthful_match(plan, [cand])
                if should_pass:
                    self.assertEqual(result["status"], "approved")
                    self.assertEqual(result["selection"]["id"], cand["id"])
                else:
                    self.assertNotEqual(result["status"], "approved")
                    self.assertIsNone(result["selection"])
                    self.assertTrue(result["rejected"], "rejected list should explain the blocked candidate")

    def test_chinese_claim_and_count_formats(self) -> None:
        plan = copy.deepcopy(self.base_case["plan"])
        plan["claim"] = "端口紧邻电源口"
        plan["required_details"] = ["model:router-v3", "view:rear", "ports:2"]
        good = self._candidate("router-v3", 2, suffix="zh-good")
        good["evidence"] = ["型号:router-v3", "view:rear", "2 个端口"]
        good["caption"] = "背面面板有 2 个端口"
        # Note: canonical model: prefix is also tested below; Chinese port phrase must not contradict 2 ports.
        bad_count = self._candidate("router-v3", 20, suffix="zh-bad-ports")
        bad_count["evidence"] = ["model:router-v3", "view:rear", "端口数量：20"]
        bad_count["caption"] = "背面面板有 20 个端口"

        ok = self._select_with_truthful_match(plan, [good])
        self.assertEqual(ok["status"], "approved")
        blocked = self._select_with_truthful_match(plan, [bad_count])
        self.assertNotEqual(blocked["status"], "approved")
        self.assertIsNone(blocked["selection"])

        for phrase in ("20 ports", "20 network ports", "ports:20", "端口:20", "20 个端口", "twenty ports"):
            with self.subTest(phrase=phrase):
                cand = self._candidate("router-v3", 2, suffix="ev-phrase")
                cand["evidence"] = ["model:router-v3", "view:rear", phrase]
                res = self._select_with_truthful_match(plan, [cand])
                self.assertNotEqual(res["status"], "approved")
                self.assertIsNone(res["selection"])

        for phrase in ("ports:2", "2 ports", "2 个端口", "端口:2", "端口数量：2", "two ports"):
            with self.subTest(good_phrase=phrase):
                cand = self._candidate("router-v3", 2, suffix="ev-good-phrase")
                cand["evidence"] = ["model:router-v3", "view:rear", phrase]
                # Keep visible items as model:/view:/ports: tokens for unambiguous vision evidence.
                res = figure_match.select_figure(
                    plan, [cand],
                    vision=lambda req: figure_match.make_vision_response(
                        req, "match", visible=["model:router-v3", "view:rear", "ports:2"]),
                    figure_id="fig-zh",
                )
                self.assertEqual(res["status"], "approved")

    def test_full_normalized_model_equality(self) -> None:
        for alias in ("Router_V3", "router v3", "ROUTER-V3"):
            cand = self._candidate(alias, 2)
            cand["evidence"] = ["model:router-v3", "view:rear", "ports:2"]
            cand["subject"] = None
            res = figure_match.select_figure(
                self.base_case["plan"], [cand],
                vision=lambda req: figure_match.make_vision_response(req, "match",
                                                                     visible=["model:router-v3", "ports:2"]),
                figure_id="fig-alias",
            )
            self.assertEqual(res["status"], "approved", f"{alias} should normalize to router-v3")

        for wrong in ("router-v30", "router_v30", "router v30", "ROUTER-V30", "v3", "router-v300", "router-v2", "v2"):
            with self.subTest(wrong_model=wrong):
                cand = self._candidate(wrong, 2)
                res = self._select_with_truthful_match(self.base_case["plan"], [cand])
                self.assertNotEqual(res["status"], "approved")
                self.assertIsNone(res["selection"])

    def test_contradictory_metadata_blocks_even_with_higher_rank_or_second_candidate(self) -> None:
        plan = copy.deepcopy(self.base_case["plan"])
        bad = self._candidate("router-v30", 2, suffix="high-rel")
        bad["source"]["kind"] = "user"
        bad["reliability"] = 100.0
        bad["composition_score"] = 0.9999
        good = self._candidate("router-v3", 2, suffix="good")
        result = self._select_with_truthful_match(plan, [bad, good])
        if result["status"] == "approved":
            self.assertEqual(result["selection"]["id"], good["id"])
        else:
            self.assertIsNone(result["selection"])

    def test_missing_required_port_detail_follows_missing_policy_not_contradiction(self) -> None:
        plan = copy.deepcopy(self.base_case["plan"])
        cand = self._candidate("router-v3", 2)
        cand["evidence"] = ["model:router-v3", "view:rear"]
        cand["caption"] = "Rear panel without count evidence"
        cand["context"] = "rear panel"
        res = figure_match.select_figure(
            plan, [cand],
            vision=lambda req: figure_match.make_vision_response(req, "match", visible=["ports:2"]),
            figure_id="fig-missing",
        )
        self.assertEqual(res["status"], "needs_review")
        self.assertIsNone(res["selection"])
        self.assertIn("missing_evidence", res["reason"])
        self.assertIn("ports:2", res["recommended"]["missing"])

    def test_explicit_ports_numeric_field_conflict(self) -> None:
        plan = copy.deepcopy(self.base_case["plan"])
        cand = self._candidate("router-v3", 2)
        cand["ports"] = 20
        res = self._select_with_truthful_match(plan, [cand])
        self.assertNotEqual(res["status"], "approved")
        self.assertIsNone(res["selection"])


class Issue12VisionVisibleGateTests(unittest.TestCase):
    """A 'match' verdict with explicitly conflicting visible evidence never auto-approves."""

    @classmethod
    def setUpClass(cls) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.plan = copy.deepcopy(fixture["cases"][0]["plan"])
        cls.cand = copy.deepcopy(fixture["cases"][0]["candidates"][0])

    def _run_visible(self, visible: list[str]) -> dict:
        return figure_match.select_figure(
            self.plan, [copy.deepcopy(self.cand)],
            vision=lambda req: figure_match.make_vision_response(req, "match", visible=visible, missing=[]),
            figure_id="fig-visible",
        )

    def test_explicit_visible_contradictions_override_match_verdict(self) -> None:
        conflicting = [
            ["model:router-v30", "view:rear", "ports:2"],
            ["model:router-v2", "view:rear", "ports:2"],
            ["model:router-v3", "view:rear", "ports:20"],
            ["model:router-v3", "20 ports"],
            ["20 network ports visible", "model:router-v3"],
            ["20 个端口", "model:router-v3"],
            ["端口数量：20", "model:router-v3"],
            ["型号：router-v30", "ports:2"],
            ["view:front", "ports:2"],
            ["front view", "ports:2"],
            ["model router-v30", "2 ports"],
        ]
        for visible in conflicting:
            with self.subTest(visible=visible):
                result = self._run_visible(visible)
                self.assertNotEqual(result["status"], "approved")
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])
                self.assertTrue(any(item["id"] == self.cand["id"] for item in result["rejected"]))

    def test_omissions_and_generic_labels_in_visible_still_allow_match(self) -> None:
        for visible in (["plant"], [], ["rear panel"], ["model:router-v3", "view:rear"]):
            with self.subTest(visible=visible):
                result = self._run_visible(visible)
                self.assertEqual(result["status"], "approved")
                self.assertEqual(result["selection"]["id"], self.cand["id"])

    def test_contradictory_top_candidate_falls_through_to_consistent_candidate(self) -> None:
        first = copy.deepcopy(self.cand)
        first["id"] = "top-vision-liar"
        first["reliability"] = 100.0
        second = copy.deepcopy(self.cand)
        second["id"] = "second-consistent"
        second["reliability"] = 50.0

        def vision(req: dict) -> dict:
            if req["candidate"]["id"] == "top-vision-liar":
                return figure_match.make_vision_response(req, "match", visible=["model:router-v30", "ports:20"])
            return figure_match.make_vision_response(req, "match", visible=["model:router-v3", "ports:2"])

        result = figure_match.select_figure(self.plan, [first, second], vision=vision, figure_id="fig-fallthrough")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(result["selection"]["id"], "second-consistent")
        self.assertTrue(any(item["id"] == "top-vision-liar" for item in result["rejected"]))


class Issue12ReceiptFreshnessTests(unittest.TestCase):
    """Vision receipts bind placement, image, claim, details, exclusions and crop."""

    def setUp(self) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.plan = copy.deepcopy(fixture["cases"][0]["plan"])
        self.plan["claim"] = "端口紧邻电源口"
        self.cand = copy.deepcopy(fixture["cases"][0]["candidates"][0])
        self.cand["sha256"] = hashlib.sha256(b"original-image-bytes").hexdigest()
        self.fid = "sec-10-fig-1"
        self.req1 = figure_match.vision_request(self.plan, self.cand, self.fid)
        self.resp1 = figure_match.make_vision_response(
            self.req1, "match", visible=["model:router-v3", "view:rear", "ports:2"])
        self.fresh_vision = lambda req: figure_match.make_vision_response(
            req, "match", visible=["model:router-v3", "view:rear", "ports:2"])

    def test_receipt_embeds_full_context_digest(self) -> None:
        ctx = self.req1["context"]
        self.assertEqual(ctx["figure_id"], self.fid)
        self.assertEqual(ctx["image_sha256"], self.cand["sha256"])
        self.assertEqual(ctx["claim"], self.plan["claim"])
        self.assertEqual(sorted(ctx["required_details"]), sorted(self.plan["required_details"]))
        self.assertEqual(sorted(ctx["exclusions"]), sorted(self.plan["exclusions"]))
        self.assertIn("crop", ctx)
        self.assertEqual(self.req1["context_sha256"], figure_match.review_context_digest(self.plan, self.cand, self.fid))
        self.assertEqual(self.resp1["context_sha256"], self.req1["context_sha256"])
        self.assertRegex(self.req1["context_sha256"], r"^[0-9a-f]{64}$")

    def test_unchanged_context_receipt_still_approves(self) -> None:
        result = figure_match.select_figure(self.plan, [self.cand], vision=[self.resp1], figure_id=self.fid)
        self.assertEqual(result["status"], "approved")
        self.assertEqual(result["vision"]["context_sha256"], self.req1["context_sha256"])

    def _mutated_plans_and_candidates(self) -> list[tuple[str, dict, dict]]:
        out: list[tuple[str, dict, dict]] = []
        p_claim = copy.deepcopy(self.plan)
        p_claim["claim"] = "端口和电源口分居两侧"
        out.append(("claim", p_claim, copy.deepcopy(self.cand)))

        p_crop = copy.deepcopy(self.plan)
        p_crop["crop"] = {"fit": "cover", "focus": [0.2, 0.8], "aspect": "3:2"}
        out.append(("crop_add", p_crop, copy.deepcopy(self.cand)))

        p_crop2 = copy.deepcopy(self.plan)
        p_crop2["crop"] = {"fit": "contain", "focus": [0.4, 0.6]}
        out.append(("crop_focus_only", p_crop2, copy.deepcopy(self.cand)))

        p_details = copy.deepcopy(self.plan)
        p_details["required_details"] = list(p_details["required_details"]) + ["labels"]
        out.append(("required_details", p_details, copy.deepcopy(self.cand)))

        p_excl = copy.deepcopy(self.plan)
        p_excl["exclusions"] = list(p_excl["exclusions"]) + ["watermark"]
        out.append(("exclusions", p_excl, copy.deepcopy(self.cand)))

        c_img = copy.deepcopy(self.cand)
        c_img["sha256"] = hashlib.sha256(b"different-image-bytes").hexdigest()
        out.append(("image_sha256", copy.deepcopy(self.plan), c_img))
        return out

    def test_each_context_change_invalidates_old_receipt_without_callable_vision(self) -> None:
        for label, plan2, cand2 in self._mutated_plans_and_candidates():
            with self.subTest(change=label, source="list"):
                result = figure_match.select_figure(plan2, [cand2], vision=[self.resp1], figure_id=self.fid)
                self.assertNotEqual(result["status"], "approved")
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])
            with self.subTest(change=label, source="request_id_dict"):
                result = figure_match.select_figure(
                    plan2, [cand2], vision={self.resp1["request_id"]: self.resp1}, figure_id=self.fid)
                self.assertNotEqual(result["status"], "approved")
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])
            with self.subTest(change=label, source="figure_id_dict"):
                result = figure_match.select_figure(
                    plan2, [cand2], vision={self.fid: self.resp1}, figure_id=self.fid)
                self.assertNotEqual(result["status"], "approved")
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])

    def test_old_receipt_even_with_retargeted_request_id_does_not_approve(self) -> None:
        for label, plan2, cand2 in self._mutated_plans_and_candidates():
            with self.subTest(change=label):
                tampered = copy.deepcopy(self.resp1)
                req2 = figure_match.vision_request(plan2, cand2, self.fid)
                tampered["request_id"] = req2["request_id"]
                # Old context_sha256 is left as issued; it must mismatch the new context.
                result = figure_match.select_figure(
                    plan2, [cand2], vision={req2["request_id"]: tampered}, figure_id=self.fid)
                self.assertNotEqual(result["status"], "approved")
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])

    def test_figure_id_only_lookup_without_context_binding_never_approves(self) -> None:
        unbound = {"figure_id": self.fid, "verdict": "match", "visible": ["ports:2"]}
        result = figure_match.select_figure(
            self.plan, [self.cand], vision={self.fid: unbound}, figure_id=self.fid)
        self.assertNotEqual(result["status"], "approved")
        self.assertEqual(result["status"], "needs_review")
        self.assertIsNone(result["selection"])

    def test_stale_claim_with_callable_vision_re_reviews_fresh_context(self) -> None:
        plan2 = copy.deepcopy(self.plan)
        plan2["claim"] = "端口和电源口分居两侧"
        calls: list[dict] = []

        def mock_vision(request: dict) -> dict:
            calls.append(request)
            self.assertEqual(request["claim"], "端口和电源口分居两侧")
            return figure_match.make_vision_response(request, "match",
                                                     visible=["model:router-v3", "view:rear", "ports:2"])

        result = figure_match.select_figure(plan2, [self.cand], vision=mock_vision, figure_id=self.fid)
        self.assertEqual(len(calls), 1, "callable vision must be invoked for the changed claim")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(result["vision"]["context_sha256"], result["vision"]["request"]["context_sha256"])
        self.assertNotEqual(result["vision"]["context_sha256"], self.req1["context_sha256"])
        self.assertEqual(result["vision"]["request"]["claim"], "端口和电源口分居两侧")

        # Fresh re-review returning mismatch/uncertain on the new claim must block approval.
        mismatch = figure_match.select_figure(
            plan2, [self.cand],
            vision=lambda req: figure_match.make_vision_response(req, "mismatch"), figure_id=self.fid)
        self.assertEqual(mismatch["status"], "needs_review")
        self.assertIsNone(mismatch["selection"])

        # Callable returning a canned stale receipt from the old context must not approve.
        stale_callable = figure_match.select_figure(plan2, [self.cand], vision=lambda _req: self.resp1,
                                                    figure_id=self.fid)
        self.assertNotEqual(stale_callable["status"], "approved")
        self.assertEqual(stale_callable["status"], "needs_review")
        self.assertIsNone(stale_callable["selection"])

    def test_stale_crop_with_callable_vision_re_reviews_and_no_vision_defers(self) -> None:
        plan_crop = copy.deepcopy(self.plan)
        plan_crop["crop"] = {"fit": "cover", "focus": [0.25, 0.75]}
        calls: list[dict] = []

        def mock_vision(request: dict) -> dict:
            calls.append(request)
            self.assertEqual(request["crop"], {"fit": "cover", "focus": [0.25, 0.75]})
            return figure_match.make_vision_response(request, "match", visible=["ports:2"])

        result = figure_match.select_figure(plan_crop, [self.cand], vision=mock_vision, figure_id=self.fid)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["status"], "approved")
        self.assertNotEqual(result["vision"]["context_sha256"], self.req1["context_sha256"])
        self.assertEqual(result["selection"]["sha256"], self.cand["sha256"])

        # Stale receipt supplied alongside new claim with vision=None: manual deferral, never approval.
        deferred = figure_match.select_figure(plan_crop, [self.cand], vision=None, figure_id=self.fid)
        self.assertEqual(deferred["status"], "deferred")
        self.assertEqual(deferred["reason"], "vision_unavailable")
        self.assertIsNone(deferred["selection"])

    def test_human_lock_and_vision_error_preserved(self) -> None:
        locked_binding = {"id": self.fid, "asset": "assets/originals/locked.png", "revision": 3,
                          "alt": "locked", "caption": "human lock"}
        result = figure_match.select_figure(
            self.plan, [self.cand],
            vision=lambda _req: (_ for _ in ()).throw(AssertionError("vision should not run for locks")),
            locked=locked_binding, figure_id=self.fid)
        self.assertEqual(result["status"], "locked")
        self.assertTrue(result["locked"])

        def broken(_req: dict) -> dict:
            raise RuntimeError("host capability down")

        errored = figure_match.select_figure(self.plan, [self.cand], vision=broken, figure_id=self.fid)
        self.assertEqual(errored["status"], "needs_review")
        self.assertEqual(errored["reason"], "vision_provider_error")
        self.assertIsNone(errored["selection"])


class Issue12MatchFiguresCliTests(unittest.TestCase):
    """End-to-end CLI checks on disposable temporary projects."""

    def _project(self, tmp: str) -> project_mod.Project:
        project = project_mod.init("issue12-cli", directory=tmp)
        (project.content / "10-a.md").write_text(
            "# Ports\n\nPorts sit beside the power inlet.\n\n"
            '<figure class="figure"><img src="assets/fallback.png" alt="Rear panel">'
            "<figcaption>Rear panel</figcaption></figure>\n",
            encoding="utf-8",
        )
        _tiny_png(project.assets / "fallback.png")
        collection = project.assets / "collections" / "local"
        _tiny_png(collection / "rear.png", (10, 200, 10))
        index = {
            "candidates": [{
                "id": "good-rear", "file": "rear.png", "kind": "photo", "model": "router-v3", "view": "rear",
                "subject": "router-v3", "width": 1600, "height": 1067,
                "evidence": ["model:router-v3", "view:rear", "ports:2"],
                "context": "rear panel network ports beside the power inlet",
                "caption": "Rear panel with two ports", "alt": "Rear panel",
                "rights": "approved", "license": "CC-BY", "attribution": "Local Archive",
            }]
        }
        (collection / "collection.json").write_text(json.dumps(index), encoding="utf-8")
        record = {
            "schema": "pdf-master-figures/1",
            "figures": [{
                "id": "sec-10-fig-1", "revision": 1, "intent": "factual", "status": "draft",
                "purpose": "Identify the two rear network ports",
                "plan": {
                    "claim": "端口紧邻电源口",
                    "required_details": ["model:router-v3", "view:rear", "ports:2"],
                    "exclusions": ["model:router-v2", "view:front"], "aspect_ratio": 1.5, "essential": True,
                    "subject": "router-v3", "view": "rear",
                },
            }],
        }
        (project.assets / "figures.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        project.data["figures"] = {"collections": ["assets/collections/local"]}
        project.save()
        return project

    def _cli(self, project: project_mod.Project, *extra: str) -> dict:
        argv = [sys.executable, "-B", str(SCRIPTS / "pdf_project.py"), "match-figures",
                str(project.root), "--json", *extra]
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_cli_old_vision_file_does_not_approve_changed_claim_or_crop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._project(tmp)
            first = self._cli(project)
            self.assertEqual(first["summary"]["approved"], 0)
            self.assertEqual(first["figures"][0]["status"], "deferred")
            request1 = first["figures"][0]["vision"]["request"]
            response_path = Path(tmp) / "vision.json"
            response = figure_match.make_vision_response(request1, "match",
                                                        visible=["model:router-v3", "view:rear", "ports:2"])
            response_path.write_text(json.dumps([response]), encoding="utf-8")

            approved = self._cli(project, "--vision-response", str(response_path))
            self.assertEqual(approved["summary"]["approved"], 1)
            self.assertEqual(approved["figures"][0]["status"], "approved")
            self.assertEqual(approved["figures"][0]["proposed_binding"]["plan"]["claim"], "端口紧邻电源口")

            # Change only the claim, keep the same request/figure and reuse the old vision file.
            record_path = project.assets / "figures.json"
            record = json.loads(record_path.read_text(encoding="utf-8"))
            record["figures"][0]["plan"]["claim"] = "端口和电源口分居两侧"
            record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

            stale = self._cli(project, "--vision-response", str(response_path))
            self.assertEqual(stale["summary"]["approved"], 0)
            self.assertNotEqual(stale["figures"][0]["status"], "approved")
            self.assertIn(stale["figures"][0]["status"], ("needs_review", "deferred"))
            self.assertIsNone(stale["figures"][0].get("selection"))

            # Answer the new request freshly: a new claim can be approved with a new receipt.
            new_request = stale["figures"][0]["vision"]["request"]
            self.assertEqual(new_request["claim"], "端口和电源口分居两侧")
            self.assertNotEqual(new_request["context_sha256"], request1["context_sha256"])
            response2_path = Path(tmp) / "vision2.json"
            response2_path.write_text(
                json.dumps([figure_match.make_vision_response(new_request, "match", visible=["ports:2"])]),
                encoding="utf-8")
            reapproved = self._cli(project, "--vision-response", str(response2_path))
            self.assertEqual(reapproved["summary"]["approved"], 1)

            # Change only crop; old receipt file must not approve it.
            record = json.loads(record_path.read_text(encoding="utf-8"))
            record["figures"][0]["plan"]["crop"] = {"fit": "cover", "focus": [0.1, 0.9]}
            record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            stale_crop = self._cli(project, "--vision-response", str(response2_path))
            self.assertEqual(stale_crop["summary"]["approved"], 0)
            self.assertNotEqual(stale_crop["figures"][0]["status"], "approved")
            self.assertIsNone(stale_crop["figures"][0].get("selection"))


class Issue12PartialCropBindingTests(unittest.TestCase):
    """Every parameter written into proposed_binding (fit/focus) is bound by context_sha256."""

    def setUp(self) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.cand = copy.deepcopy(fixture["cases"][0]["candidates"][0])
        self.cand["sha256"] = hashlib.sha256(b"crop-binding-image").hexdigest()
        self.fid = "sec-10-fig-1"
        self.base_plan = {
            "intent": "factual",
            "claim": "端口紧邻电源口",
            "required_details": ["model:router-v3", "view:rear", "ports:2"],
            "subject": "router-v3",
            "view": "rear",
        }
        self.visible = ["model:router-v3", "view:rear", "ports:2"]

    def test_canonical_crop_matches_proposed_binding_across_shapes(self) -> None:
        from pdfm import figures as figures_mod

        shapes = [
            {"crop": {"focus": [0.2, 0.8]}, "fit": "contain"},
            {"crop": {"fit": "cover"}, "focus": [0.1, 0.1]},
            {"crop": {"focus": [0.3, 0.7]}},
            {"crop": {"fit": "cover"}, "fit": "contain"},
            {"fit": "cover", "focus": [0.15, 0.85]},
            {"fit": "contain"},
            {"intent": "concept"},
            {"intent": "concept", "crop": {"focus": [0.6, 0.4]}},
            {},
        ]
        for extra in shapes:
            with self.subTest(extra=extra):
                plan = figures_mod.normalize_plan({**self.base_plan, **extra})
                proposed = figure_match._proposed_binding(plan, {"id": "c", "path": ""}, self.fid, None, "")
                canonical = figure_match._canonical_crop(plan)
                request = figure_match.vision_request(plan, self.cand, self.fid)
                self.assertEqual(canonical["fit"], proposed["fit"])
                self.assertEqual(canonical["focus"], proposed["focus"])
                self.assertEqual(request["crop"]["fit"], proposed["fit"])
                self.assertEqual(request["context"]["crop"]["fit"], proposed["fit"])
                self.assertEqual(request["context"]["crop"]["focus"], proposed["focus"])

    def test_concept_default_fit_is_cover_and_bound_in_context(self) -> None:
        plan = dict(self.base_plan, intent="concept")
        req = figure_match.vision_request(plan, self.cand, self.fid)
        self.assertEqual(req["context"]["crop"], {"fit": "cover", "focus": [0.5, 0.5]})
        self.assertEqual(req["crop"]["fit"], "cover")
        req2 = figure_match.vision_request(dict(plan, intent="factual"), self.cand, self.fid)
        self.assertNotEqual(req["context_sha256"], req2["context_sha256"])

    def test_partial_crop_top_level_fit_focus_changes_invalidate_old_receipt(self) -> None:
        pairs = [
            ({"crop": {"focus": [0.2, 0.8]}, "fit": "contain"},
             {"crop": {"focus": [0.2, 0.8]}, "fit": "cover"}),
            ({"crop": {"fit": "cover"}, "focus": [0.1, 0.1]},
             {"crop": {"fit": "cover"}, "focus": [0.9, 0.9]}),
        ]
        for base_extra, new_extra in pairs:
            plan1 = dict(self.base_plan, **base_extra)
            plan2 = dict(self.base_plan, **new_extra)
            req1 = figure_match.vision_request(plan1, self.cand, self.fid)
            req2 = figure_match.vision_request(plan2, self.cand, self.fid)
            self.assertNotEqual(req1["context_sha256"], req2["context_sha256"])
            self.assertNotEqual(req1["request_id"], req2["request_id"])
            resp1 = figure_match.make_vision_response(req1, "match", visible=self.visible)

            for label, source in (
                ("list", [resp1]),
                ("request_dict", {req1["request_id"]: resp1}),
                ("figure_dict", {self.fid: resp1}),
                ("retargeted", {req2["request_id"]: {**resp1, "request_id": req2["request_id"]}}),
            ):
                with self.subTest(shape=list(base_extra.keys()), source=label):
                    result = figure_match.select_figure(plan2, [self.cand], vision=source, figure_id=self.fid)
                    self.assertNotEqual(result["status"], "approved")
                    self.assertEqual(result["status"], "needs_review")
                    self.assertIsNone(result["selection"])
                    self.assertNotIn("proposed_binding", result)

            calls: list[dict] = []

            def fresh(request: dict) -> dict:
                calls.append(request)
                return figure_match.make_vision_response(request, "match", visible=self.visible)

            reviewed = figure_match.select_figure(plan2, [self.cand], vision=fresh, figure_id=self.fid)
            self.assertEqual(len(calls), 1)
            self.assertEqual(reviewed["status"], "approved")

    def test_cli_partial_crop_top_level_fit_change_not_approved_by_old_receipt(self) -> None:
        cli_helper = Issue12MatchFiguresCliTests("test_cli_old_vision_file_does_not_approve_changed_claim_or_crop")
        with tempfile.TemporaryDirectory() as tmp:
            project = cli_helper._project(tmp)
            record_path = project.assets / "figures.json"
            record = json.loads(record_path.read_text(encoding="utf-8"))
            record["figures"][0]["plan"]["crop"] = {"focus": [0.2, 0.8]}
            record["figures"][0]["plan"]["fit"] = "contain"
            record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

            first = cli_helper._cli(project)
            request1 = first["figures"][0]["vision"]["request"]
            response_path = Path(tmp) / "vision-fit.json"
            response = figure_match.make_vision_response(request1, "match", visible=self.visible)
            response_path.write_text(json.dumps([response]), encoding="utf-8")

            approved = cli_helper._cli(project, "--vision-response", str(response_path))
            self.assertEqual(approved["figures"][0]["status"], "approved")
            binding = approved["figures"][0]["proposed_binding"]
            self.assertEqual(binding["fit"], "contain")
            self.assertEqual(binding["focus"], [0.2, 0.8])

            record = json.loads(record_path.read_text(encoding="utf-8"))
            record["figures"][0]["plan"]["fit"] = "cover"
            record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            stale = cli_helper._cli(project, "--vision-response", str(response_path))
            self.assertEqual(stale["summary"]["approved"], 0)
            self.assertNotEqual(stale["figures"][0]["status"], "approved")
            self.assertIn(stale["figures"][0]["status"], ("needs_review", "deferred"))
            self.assertIsNone(stale["figures"][0].get("selection"))
            self.assertNotIn("proposed_binding", stale["figures"][0])
            self.assertEqual(stale["figures"][0]["vision"]["request"]["crop"]["fit"], "cover")


class Issue12PortCountFormatGateTests(unittest.TestCase):
    """Explicit port-count contradictions in common CN/EN formats override 'match'."""

    @classmethod
    def setUpClass(cls) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.base_case = fixture["cases"][0]
        cls.plan = {
            "claim": "端口紧邻电源口",
            "required_details": ["model:router-v3", "view:rear", "ports:2"],
            "subject": "router-v3",
            "view": "rear",
            "intent": "factual",
        }
        cls.cand = copy.deepcopy(cls.base_case["candidates"][0])
        cls.cand["model"] = "router-v3"
        cls.cand["subject"] = "router-v3"
        cls.cand["view"] = "rear"
        cls.cand["evidence"] = ["model:router-v3", "view:rear", "ports:2"]

    def test_port_count_parsers_cover_reviewed_formats_consistently(self) -> None:
        cases = {
            "20 个网络端口": 20,
            "20个网络端口": 20,
            "20-port panel": 20,
            "ports：20": 20,
            "端口数量 20": 20,
            "20 个以太网端口": 20,
            "20 个以太网 端口": 20,
            "20-port": 20,
            "2 个网络端口": 2,
            "2-port panel": 2,
            "ports：2": 2,
            "端口数量 2": 2,
            "20 ports": 20,
            "ports:20": 20,
            "端口数量：20": 20,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertIn(expected, figure_match._port_counts_in_text(text))
                self.assertEqual(figure_match._parse_port_count_requirement(text), expected)

        for non_count in ("plant", "rear panel", "ports", "network port label", "端口位置"):
            with self.subTest(non_count=non_count):
                self.assertEqual(figure_match._port_counts_in_text(non_count), set())

    def test_conflicting_visible_formats_override_match_verdict(self) -> None:
        conflicting = [
            "20 个网络端口", "20个网络端口", "20-port panel", "ports：20", "端口数量 20",
            "20 个以太网端口", "20-port", "20 network ports", "端口数量：20",
        ]
        for item in conflicting:
            with self.subTest(item=item):
                result = figure_match.select_figure(
                    self.plan, [copy.deepcopy(self.cand)],
                    vision=lambda req, text=item: figure_match.make_vision_response(
                        req, "match", visible=["model:router-v3", "view:rear", text]),
                    figure_id="fig-port-fmt",
                )
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["selection"])
                self.assertEqual(result["vision"]["status"], "mismatch")
                self.assertEqual(result["vision"].get("contradiction"), "vision_port_count_contradiction")

    def test_matching_and_generic_visible_formats_still_approve(self) -> None:
        for item in ("2 个网络端口", "2个网络端口", "2-port panel", "ports：2", "端口数量 2", "2 个以太网端口"):
            with self.subTest(item=item):
                result = figure_match.select_figure(
                    self.plan, [copy.deepcopy(self.cand)],
                    vision=lambda req, text=item: figure_match.make_vision_response(
                        req, "match", visible=["model:router-v3", "view:rear", text]),
                    figure_id="fig-port-fmt-ok",
                )
                self.assertEqual(result["status"], "approved")
                self.assertIsNotNone(result["selection"])

        generic = figure_match.select_figure(
            self.plan, [copy.deepcopy(self.cand)],
            vision=lambda req: figure_match.make_vision_response(
                req, "match", visible=["plant", "rear panel", "ports"]),
            figure_id="fig-port-generic",
        )
        self.assertEqual(generic["status"], "approved")

    def test_candidate_evidence_new_formats_rejected_before_vision(self) -> None:
        for phrase in ("20 个网络端口", "20-port panel", "ports：20", "端口数量 20"):
            with self.subTest(phrase=phrase):
                cand = copy.deepcopy(self.cand)
                cand["evidence"] = ["model:router-v3", "view:rear", phrase]
                result = figure_match.select_figure(
                    self.plan, [cand],
                    vision=lambda req: figure_match.make_vision_response(req, "match", visible=["ports:2"]),
                    figure_id="fig-cand-port-fmt",
                )
                self.assertNotEqual(result["status"], "approved")
                self.assertIsNone(result["selection"])
                self.assertTrue(any(item["code"] == "port_count_contradiction" for item in result["rejected"]))

        for phrase in ("ports：2", "2 个网络端口", "端口数量 2"):
            plan = dict(self.plan, required_details=["model:router-v3", "view:rear", phrase])
            result = figure_match.select_figure(
                plan, [copy.deepcopy(self.cand)],
                vision=lambda req: figure_match.make_vision_response(req, "match", visible=[phrase]),
                figure_id="fig-req-port-fmt",
            )
            self.assertEqual(result["status"], "approved")


class Issue12HardeningGateTests(unittest.TestCase):
    """Edge-case bypasses reported by the second adversarial review."""

    @classmethod
    def setUpClass(cls) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.case = fixture["cases"][0]

    def setUp(self) -> None:
        self.plan = copy.deepcopy(self.case["plan"])
        self.cand = copy.deepcopy(self.case["candidates"][0])

    def _select(self, cand: dict, visible: list[str], plan: dict | None = None) -> dict:
        return figure_match.select_figure(
            plan or self.plan, [cand],
            vision=lambda req: figure_match.make_vision_response(req, "match", visible=visible),
            figure_id="fig-hardening",
        )

    def test_fullwidth_and_particle_model_labels_blocked_in_vision_and_candidate(self) -> None:
        for label in ("model：router-v30", "Model：router-v30", "model 为 router-v30", "型号：router-v30"):
            with self.subTest(vision_label=label):
                result = self._select(copy.deepcopy(self.cand), [label, "view:rear", "ports:2"])
                self.assertNotEqual(result["status"], "approved")
                self.assertIsNone(result["selection"])

            with self.subTest(candidate_label=label):
                cand = copy.deepcopy(self.cand)
                cand["evidence"] = list(cand.get("evidence") or []) + [label]
                result = self._select(cand, ["plant"])
                self.assertNotEqual(result["status"], "approved")
                self.assertIsNone(result["selection"])

        bare = self._select(copy.deepcopy(self.cand), ["router-v30"])
        self.assertNotEqual(bare["status"], "approved")
        control = self._select(copy.deepcopy(self.cand), ["model：router-v3", "view:rear", "ports：2"])
        self.assertEqual(control["status"], "approved")

    def test_conflicting_port_counts_cannot_be_laundered_by_matching_count(self) -> None:
        for evidence_extra, extra_field in ((["ports:20"], {"ports": 2}), (["20 ports"], {}), (["ports:2", "ports:20"], {})):
            with self.subTest(evidence=evidence_extra):
                cand = copy.deepcopy(self.cand)
                cand.update(extra_field)
                base_ev = [item for item in (cand.get("evidence") or []) if "port" not in str(item).lower()]
                cand["evidence"] = base_ev + list(evidence_extra)
                result = self._select(cand, ["plant"])
                self.assertNotEqual(result["status"], "approved")
                self.assertIsNone(result["selection"])
                self.assertTrue(any(r["code"] == "port_count_contradiction" for r in result["rejected"]))

        mixed_visible = self._select(copy.deepcopy(self.cand), ["2 ports beside 20 ports"])
        self.assertNotEqual(mixed_visible["status"], "approved")

    def test_purpose_question_assertion_and_subject_view_bound_in_review_context(self) -> None:
        plan = copy.deepcopy(self.case["plan"])
        plan["claim"] = ""
        plan["purpose"] = "端口紧邻电源口"
        calls: list[str] = []

        def vision(req: dict) -> dict:
            calls.append(req["question"])
            return figure_match.make_vision_response(req, "match", visible=["ports:2"])

        first = figure_match.select_figure(plan, [copy.deepcopy(self.cand)], vision=vision, figure_id="fig-ctx")
        self.assertEqual(first["status"], "approved")
        receipts = {first["vision"]["request"]["request_id"]: figure_match.make_vision_response(
            first["vision"]["request"], "match", visible=["ports:2"])}
        calls.clear()

        changed_purpose = dict(plan, purpose="端口和电源口分居两侧")
        second = figure_match.select_figure(changed_purpose, [copy.deepcopy(self.cand)],
                                            vision=receipts, figure_id="fig-ctx")
        self.assertNotEqual(second["status"], "approved")
        self.assertIsNone(second["selection"])

        calls.clear()
        third = figure_match.select_figure(changed_purpose, [copy.deepcopy(self.cand)],
                                           vision=vision, figure_id="fig-ctx")
        self.assertEqual(len(calls), 1)
        self.assertTrue(third.get("vision"))

        from pdfm import figures as figures_module

        assertion_plan = {"subject": "router-v3", "required_details": ["model:router-v3"], "assertion": "old claim"}
        norm_a = figures_module.normalize_plan(assertion_plan)
        norm_b = figures_module.normalize_plan(dict(assertion_plan, assertion="new claim"))
        self.assertEqual(norm_a["claim"], "old claim")
        self.assertNotEqual(figure_match.review_context_digest(norm_a, self.cand),
                            figure_match.review_context_digest(norm_b, self.cand))

    def test_replace_vision_gate_rejects_unbound_receipt_and_visible_contradiction(self) -> None:
        import shutil
        from unittest import mock

        import figure_assets
        from pdfm import figures as figures_module

        unbound = {"verdict": "match", "visible": ["plant"]}
        request = {"request_id": "fid:cid:abc123:def4567890abcd", "context_sha256": "a" * 64,
                   "figure_id": "fid", "required_details": []}
        _verdict, response, errored = figure_assets._vision_lookup(unbound, request)
        self.assertIsNone(response)
        self.assertFalse(errored)

        bad_plan = figures_module.normalize_plan({
            "intent": "factual", "subject": "router-v3", "view": "rear",
            "required_details": ["model:router-v3", "view:rear", "ports:2"],
            "purpose": "Inspect rear ports",
        })
        project_root = Path(__file__).resolve().parents[4] / "examples" / "evaluation-report"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "sample"
            shutil.copytree(project_root, dest,
                            ignore=shutil.ignore_patterns("build", "validation", "exports"))
            data = json.loads((dest / "project.json").read_text(encoding="utf-8"))
            project = project_mod.Project(root=dest.resolve(), data=data)
            replacement = Path(__file__).resolve().parents[4] / "examples" / "style-covers.png"
            with mock.patch.object(figure_assets.figures_module, "normalize_plan", return_value=bad_plan):
                base = figure_assets.build_proposal(project, "sec-10-fig-1", "replace", {
                    "file": str(replacement), "confirm": True,
                })
                contradictory = figure_match.make_vision_response(
                    base["vision_request"], "match", visible=["model:router-v30"])
                blocked = figure_assets.build_proposal(project, "sec-10-fig-1", "replace", {
                    "file": str(replacement), "vision": [contradictory], "confirm": True,
                })
            self.assertEqual(blocked["status"], "needs_review")
            self.assertEqual(blocked["vision_status"], "mismatch")
            self.assertTrue(any(r["code"] == "vision_subject_contradiction" for r in blocked["review_reasons"]))


if __name__ == "__main__":
    unittest.main()
