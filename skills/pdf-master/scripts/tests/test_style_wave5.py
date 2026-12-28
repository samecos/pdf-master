# -*- coding: utf-8 -*-
"""Wave 5 regression tests: preset routing bridge, theme-spec, Guided lock consistency and static CSS rules.

Covers Wave 5 acceptance:
1. Named built-in preset id resolves via ``list --json`` to an index root and installs
   the workspace so chapter number, header rule and cover bar match ``apply``.
2. After applying a template, ``compile-lock`` writes ``applied_layers`` from actual
   written token paths and no longer lists template-fixed dimensions as unrestricted.
3. Bundle, leaf selection and resume rules have a single owner in ``executor.md``
   so a resumed session continues the established palette, fonts and motif.
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import fitz  # noqa: E402
import template_tool  # noqa: E402
from pdfm import (  # noqa: E402
    builder,
    checks_static,
    paths,
    pipeline,
    project as project_mod,
    spec,
    theme as theme_module,
    theme_spec,
    tokens as tokens_module,
)
from pdfm.errors import PdfmError  # noqa: E402

SKILL_DIR = SCRIPTS.parent
TEMPLATES_DIR = SKILL_DIR / "templates"
STYLES_DIR = TEMPLATES_DIR / "styles"
REFS_DIR = SKILL_DIR / "references"
WORKFLOWS_DIR = SKILL_DIR / "workflows"
BUILTIN_STYLE_IDS = ("academic", "consulting-decision", "editorial", "standard",
                     "swiss-minimal", "technical-deepdive")


def run_cli(script: str, *args: str, timeout: int = 240) -> tuple[int, dict, str]:
    """Run a skill CLI script with ``-B`` and return (returncode, stdout JSON, stderr)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / script), *args],
        cwd=tempfile.gettempdir(),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload, proc.stderr


def fill_spec_baseline(text: str) -> str:
    """Fill empty REQUIRED_FIELDS in a scaffold/spec text with valid sample values."""
    values = {
        "Document Title": "第五波验证白皮书",
        "Primary Language": "zh-CN",
        "Page Format": "A4",
        "Outline Mode": "unrestricted",
        "Required Coverage": "覆盖设计系统与交付门禁两章",
        "Figure Acquisition Path": "unrestricted",
        "Spec Refinement": "false",
        "Running Chrome": "default",
        "Page Labels": "default",
        "Table of Contents": "true",
        "Bookmark Outline": "true",
        "Tagged PDF": "true",
    }
    out_lines = []
    in_sec1 = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_sec1 = line.startswith("## §I")
        if in_sec1:
            m = re.match(r"^-\s+([^:：]+)[:：]\s*(.*)$", line)
            if m and m.group(1).strip() in values and not m.group(2).strip():
                line = f"- {m.group(1).strip()}: {values[m.group(1).strip()]}"
        out_lines.append(line)
    return "\n".join(out_lines) + "\n"


def base_spec_text(extra_sections: str = "") -> str:
    raw = (TEMPLATES_DIR / "scaffolds" / "design_spec.md").read_text(encoding="utf-8")
    filled = fill_spec_baseline(raw)
    return filled + "\n" + extra_sections.strip() + "\n" if extra_sections.strip() else filled


def section_block(lock_text: str, header: str) -> str:
    parts = lock_text.split(f"## {header}\n", 1)
    if len(parts) < 2:
        return ""
    body = parts[1]
    next_idx = body.find("\n## ")
    return body if next_idx == -1 else body[:next_idx]


def builtin_style_root(style_id: str) -> Path:
    entries = template_tool.load_index("style")
    matches = [e for e in entries if e["id"] == style_id and e["scope"] == "builtin"]
    if len(matches) != 1:
        raise AssertionError(f"expected one builtin entry for {style_id}, got {matches}")
    return Path(matches[0]["root"])


class TmpTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def make_project(self, name: str, content: dict[str, str] | None = None,
                     mode: str = "quick"):
        parent = Path(tempfile.mkdtemp(dir=self.tmp))
        proj = project_mod.init(
            name, mode=mode, page_format="A4", directory=str(parent), language="zh-CN")
        if content:
            for old in proj.content.glob("*.md"):
                old.unlink()
            for fname, text in content.items():
                (proj.content / fname).write_text(text, encoding="utf-8", newline="\n")
        return proj


SAMPLE_SECTIONS = {
    "00-cover.md": (
        "---\nrole: cover\ntitle: 网格与秩序白皮书\nsubtitle: 国际主义排版在设计系统中的实践\nkicker: 设计研究\n---\n\n"
    ),
    "01-toc.md": "---\nrole: toc\ntitle: 目录\n---\n",
    "10-grid.md": (
        "---\nrole: chapter\ntitle: 网格与秩序\nsubtitle: 结构由字重与规则线承担\nkicker: 基础\n---\n\n"
        "## 网格基础\n\n" + ("瑞士国际主义排版强调左对齐与清晰的信息层级，通过非对称构图建立阅读节奏。" * 12) + "\n"
    ),
    "20-color.md": (
        "---\nrole: chapter\ntitle: 信号红的使用\nsubtitle: 用单一强调色标记结构位置\nkicker: 色彩\n---\n\n"
        "## 强调纪律\n\n" + ("大面积留白与黑色文字构成主体，信号红只在关键结构位置出现。" * 12) + "\n"
    ),
}


class Wave5RoutingContractTests(TmpTestCase):
    """Prompt and workflow contract checks (single owner, pointers elsewhere)."""

    def test_routing_section6_owns_three_way_classification(self) -> None:
        text = (WORKFLOWS_DIR / "routing.md").read_text(encoding="utf-8")
        sec6 = text.split("## 6. Template Selection Boundary", 1)[1]
        for phrase in ("Vague aesthetic words", "Explicit built-in style preset id",
                       "Custom visual requirements", 'list --kind style --json', 'entry["root"]',
                       'scope == "builtin"', "apply-template-workspace", "template_root_not_registered"):
            self.assertIn(phrase, sec6)
        flat = re.sub(r"\s+", " ", sec6)
        self.assertIn("Never pass the bare id", flat)
        self.assertIn("never pass a bare name", flat)

    def test_profiles_and_strategist_point_to_routing_not_copies(self) -> None:
        qg = (WORKFLOWS_DIR / "profiles" / "quick-generate.md").read_text(encoding="utf-8")
        self.assertIn("../routing.md", qg)
        self.assertNotIn("No exact root", qg)
        self.assertIn("apply right after `init`", qg)
        self.assertIn("before authoring sections", qg)

        gen = (WORKFLOWS_DIR / "generate-pdf.md").read_text(encoding="utf-8")
        self.assertIn("./routing.md", gen)
        self.assertNotIn("only the mode/style leaves the lock names", gen)

        st = (REFS_DIR / "strategist.md").read_text(encoding="utf-8")
        self.assertIn("../workflows/routing.md", st)
        self.assertNotIn("`standard`, `editorial`, `swiss-minimal`", st)

        idx = (REFS_DIR / "visual-styles" / "_index.md").read_text(encoding="utf-8")
        self.assertIn("../../workflows/routing.md", idx)
        self.assertNotIn("A bare style word from the user", idx)

    def test_executor_single_source_for_bundle_leaves_and_resume(self) -> None:
        ex = (REFS_DIR / "executor.md").read_text(encoding="utf-8")
        bundle = ex.split("## Executor Reference Bundle", 1)[1].split("## 1.", 1)[0]
        self.assertIn("custom", bundle)
        self.assertIn("theme/theme.json", bundle)
        self.assertIn("1–2 completed", bundle)
        self.assertIn("README.md", bundle)
        self.assertIn("applied_layers", bundle)
        self.assertIn("theme-spec", bundle)

        for rel in ("generate-pdf.md", "stages/resume-execute.md", "profiles/quick-generate.md"):
            doc = (WORKFLOWS_DIR / rel).read_text(encoding="utf-8")
            self.assertIn("executor.md", doc, rel)
            self.assertNotIn("only the mode/style leaves the lock names", doc, rel)
        resume = (WORKFLOWS_DIR / "stages" / "resume-execute.md").read_text(encoding="utf-8")
        self.assertNotIn("components.md", resume)
        self.assertIn("applied_layers", resume)

        fr = (WORKFLOWS_DIR / "governance" / "failure-recovery.md").read_text(encoding="utf-8")
        fresh_row = next(line for line in fr.splitlines() if "Fresh, resumed, compacted" in line)
        self.assertIn("theme/theme.json", fresh_row)
        self.assertIn("executor.md", fresh_row)

        ao = (REFS_DIR / "artifact-ownership.md").read_text(encoding="utf-8")
        resume_row = next(line for line in ao.splitlines() if "resumed in a new session" in line)
        self.assertIn("failure-recovery.md", resume_row)
        self.assertNotIn("next-commands", resume_row)

    def test_complementary_style_and_ownership_convergence(self) -> None:
        idx = (REFS_DIR / "visual-styles" / "_index.md").read_text(encoding="utf-8")
        self.assertNotIn("A third", idx)
        self.assertNotIn("for the cover and chapter openers", idx)
        self.assertIn("executor.md", idx)

        ex = (REFS_DIR / "executor.md").read_text(encoding="utf-8")
        sec24 = ex.split("### 2.4 Visual Restraint", 1)[1].split("## 3.", 1)[0]
        self.assertIn("Complementary style", sec24)
        self.assertIn("overrides.css", sec24)
        self.assertIn("var(--…)", sec24)

        ss = (REFS_DIR / "shared-standards.md").read_text(encoding="utf-8")
        sec4 = ss.split("## 4. Theme Rules", 1)[1].split("## 5.", 1)[0]
        self.assertIn("artifact-ownership.md", sec4)
        self.assertIn("overrides.css", sec4)
        self.assertIn("project-specific need (local to this document rather than reusable across documents)", re.sub(r"\s+", " ", sec4))
        self.assertIn("data-role", sec4)
        self.assertIn("data-variant", sec4)
        self.assertIn("data-break", sec4)
        self.assertIn("data-pdfm-section", sec4)
        self.assertIn("theme-spec", sec4)
        self.assertIn("artifact-ownership.md", ex)
        self.assertIn("theme-spec", ex)

    def test_quick_generate_visual_review_handoff_landed(self) -> None:
        qg = (WORKFLOWS_DIR / "profiles" / "quick-generate.md").read_text(encoding="utf-8")
        self.assertIn("[`visual-review.md` §4]", qg)
        self.assertIn("[`visual-review.md` §1]", qg)
        self.assertIn("captionless `plate`", qg)
        self.assertNotIn("a figure without a caption, inconsistent polarity", qg)

    def test_new_english_rules_have_no_unquoted_cjk(self) -> None:
        cjk = re.compile(r"[一-鿿]")
        for rel in ("workflows/routing.md", "references/executor.md", "references/strategist.md",
                    "references/visual-styles/_index.md"):
            text = (SKILL_DIR / rel).read_text(encoding="utf-8")
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
            text = re.sub(r"```.*?```", "", text, flags=re.S)
            text = re.sub(r"`[^`\n]*`", "", text)
            text = text.replace('"第 X 页"', "")
            self.assertIsNone(cjk.search(text), f"unquoted CJK found in {rel}")


class Wave5SpecLockTests(TmpTestCase):
    """Machine-enforced spec §III validation and applied_layers lock generation."""

    def test_canonical_keys_aliases_custom_and_no_note_keys(self) -> None:
        proj = self.make_project("canon", mode="guided")
        (proj.root / spec.SPEC_FILE).write_text(base_spec_text(
            "## §III Visual Direction\n- Visual Style: swiss-minimal\n- visual_style: editorial\n"
        ), encoding="utf-8", newline="\n")
        # Duplicate canonical field (Visual Style + visual_style) must fail.
        with self.assertRaises(PdfmError) as ctx:
            spec.compile_lock(proj)
        self.assertEqual(ctx.exception.code, "spec_invalid")

        (proj.root / spec.SPEC_FILE).write_text(base_spec_text(
            "## §III Visual Direction\n- visual_style: editorial\n- color_scheme: warm neutrals\n"
            "- mode: narrative\n"
        ), encoding="utf-8", newline="\n")
        spec.compile_lock(proj)
        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        self.assertIn("- III.Visual Style: editorial", lock)
        self.assertIn("- III.Color Scheme: warm neutrals", lock)
        self.assertIn("- III.Mode: narrative", lock)
        self.assertNotIn("III.visual_style", lock)
        self.assertNotIn("III.color_scheme", lock)
        self.assertNotIn("III.note", lock)
        unr = section_block(lock, "unrestricted")
        unr_lines = [l.strip() for l in unr.splitlines() if l.strip()]
        self.assertNotIn("- Mode", unr_lines)  # Mode is locked above
        self.assertNotIn("- Color Scheme", unr_lines)

        # custom + notes
        (proj.root / spec.SPEC_FILE).write_text(base_spec_text(
            "## §III Visual Direction\n- Visual Style: custom: warm archival paper with serif display\n"
            "- Style Notes: hairline rules and generous margins\n"
        ), encoding="utf-8", newline="\n")
        spec.compile_lock(proj)
        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        self.assertIn("- III.Visual Style: custom: warm archival paper with serif display", lock)
        self.assertIn("- III.Style Notes: hairline rules and generous margins", lock)
        self.assertNotIn("III.note1", lock)

    def test_rejects_misspelled_ids_unknown_keys_bare_bullets_and_empty_via_cli(self) -> None:
        proj = self.make_project("bad-iii", mode="guided")
        bad_cases = [
            "- Visual Style: swss-minmial",
            "- Visual Style: neon-brutalist",
            "- Mode: pyramd",
            "- Color Scheme:",
            "- Visual Style:",
            "- swss-minmial",
            "- Visual Style: standard\n- unknown_field: x",
        ]
        for case in bad_cases:
            with self.subTest(case=case):
                (proj.root / spec.SPEC_FILE).write_text(
                    base_spec_text("## §III Visual Direction\n" + case),
                    encoding="utf-8", newline="\n")
                rc, payload, _ = run_cli("pdf_project.py", "compile-lock", str(proj.root), "--json")
                self.assertEqual(rc, 2, payload)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "spec_invalid")
                self.assertTrue(payload["error"]["details"]["problems"])

    def test_color_only_lock_leaves_mode_and_visual_style_unrestricted(self) -> None:
        proj = self.make_project("color-only", mode="guided")
        (proj.root / spec.SPEC_FILE).write_text(base_spec_text(
            "## §III Visual Direction\n- Color Scheme: warm neutrals with navy accent\n"
        ), encoding="utf-8", newline="\n")
        receipt = spec.compile_lock(proj)
        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        self.assertIn("- III.Color Scheme: warm neutrals with navy accent", lock)
        self.assertIn("Mode", receipt["unrestricted"])
        self.assertIn("Visual Style", receipt["unrestricted"])
        self.assertNotIn("Color Scheme", receipt["unrestricted"])
        self.assertNotIn("Visual Direction", receipt["unrestricted"])
        unr = section_block(lock, "unrestricted")
        unr_lines = [l.strip() for l in unr.splitlines() if l.strip()]
        self.assertIn("- Mode", unr_lines)
        self.assertIn("- Visual Style", unr_lines)
        self.assertNotIn("Visual Direction", unr)

    def test_applied_layers_from_actual_values_withholds_fixed_and_never_writes_theme(self) -> None:
        proj = self.make_project("guided-applied", mode="guided")
        swiss = builtin_style_root("swiss-minimal")
        layout = TEMPLATES_DIR / "layouts" / "standard"
        template_tool.apply_layers(proj, {"style": swiss, "layout": layout}, False)
        # Deliberate fake stage2.json to prove compile-lock never reads confirm/*.json.
        (proj.root / "confirm").mkdir(exist_ok=True)
        (proj.root / "confirm" / "stage2.json").write_text(
            json.dumps({"restricted": {"visual_style": "academic", "mode": "showcase"}}),
            encoding="utf-8", newline="\n")

        theme_before = {str(p.relative_to(proj.theme)): p.read_bytes()
                        for p in proj.theme.rglob("*") if p.is_file()}
        (proj.root / spec.SPEC_FILE).write_text(base_spec_text(), encoding="utf-8", newline="\n")
        rc, receipt, _ = run_cli("pdf_project.py", "compile-lock", str(proj.root), "--json")
        self.assertEqual(rc, 0, receipt)
        self.assertTrue(receipt["ok"])
        theme_after = {str(p.relative_to(proj.theme)): p.read_bytes()
                       for p in proj.theme.rglob("*") if p.is_file()}
        self.assertEqual(theme_before, theme_after, "compile-lock must never modify theme/")

        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        self.assertIn(f"schema: {spec.LOCK_SCHEMA}", lock)
        applied_sec = section_block(lock, "applied_layers")
        self.assertLess(lock.index("## forbidden"), lock.index("## applied_layers"))
        self.assertIn("kind: style", applied_sec)
        self.assertIn("kind: layout", applied_sec)
        self.assertIn("id: swiss-minimal", applied_sec)
        self.assertIn("theme/style.css", applied_sec)

        manifest_applied = json.loads((proj.theme / "applied.json").read_text(encoding="utf-8"))
        for kind in ("style", "layout"):
            expected_tokens = set(manifest_applied["layers"][kind]["values"].keys())
            self.assertTrue(expected_tokens)
            # Every exact written token path appears in the applied_layers block.
            for token_path in expected_tokens:
                self.assertIn(token_path, applied_sec)
            # Make sure unrelated tokens owned by the kind are NOT claimed when not written.
        # No coarse page/typography freedom left once layout/style wrote those tokens:
        for fixed_label in ("Page Geometry", "Typography System"):
            self.assertNotIn(f"- {fixed_label}", section_block(lock, "unrestricted"))
            self.assertIn(fixed_label, receipt["applied_fixed_unrestricted"])
        # Mode and Visual Style were not restricted by user or colour only:
        self.assertIn("Mode", receipt["unrestricted"])
        self.assertIn("Visual Style", receipt["unrestricted"])
        self.assertNotIn("academic", lock)
        self.assertNotIn("showcase", lock)
        # test_core invariant: no phantom "- (none)" before ## forbidden's unrestricted slice
        self.assertNotIn("- (none)", lock.split("## forbidden")[0].split("## unrestricted")[1])

    def test_applied_layer_partial_tokens_use_values_keys_not_previous_or_owned_scope(self) -> None:
        # Craft a minimal custom layout workspace inside TMP writing only page.margin.top.
        ws = self.tmp / "partial-layout"
        (ws / "roster").mkdir(parents=True)
        (ws / "roster" / "chapter.html").write_text(
            '<header><h1 class="section-title" id="{{ id }}">{{ title }}</h1></header>'
            '<div class="section-body">{{ body }}</div>',
            encoding="utf-8", newline="\n")
        (ws / "layout.json").write_text(json.dumps({
            "schema": "pdf-master-layout/1", "id": "partial-layout", "name": "Partial",
            "summary": "only page.margin.top", "version": "1.0.0",
            "tokens": {"page": {"margin": {"top": 30}}},
        }), encoding="utf-8", newline="\n")
        proj = self.make_project("partial-proj", mode="guided")
        template_tool.apply_layers(proj, {"layout": ws}, False)
        spec_text = base_spec_text()
        (proj.root / spec.SPEC_FILE).write_text(spec_text, encoding="utf-8", newline="\n")
        spec.compile_lock(proj)
        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        applied_sec = section_block(lock, "applied_layers")
        self.assertIn("page.margin.top", applied_sec)
        self.assertNotIn("page.format", applied_sec)  # not written by this layer -> not claimed
        unr = section_block(lock, "unrestricted")
        self.assertNotIn("- Page Geometry", unr)  # page.* written -> geometry fixed by template
        self.assertIn("- Typography System", unr)  # typography untouched by layout -> stays free
        self.assertIn("- Color Scheme", unr)

    def test_scaffold_spec_compiles_cleanly_and_reference_matches_schema(self) -> None:
        proj = self.make_project("scaffold-proj", mode="guided")
        rc, sc, _ = run_cli("pdf_project.py", "scaffold-spec", str(proj.root), "--json")
        self.assertEqual(rc, 0, sc)
        raw = (proj.root / spec.SPEC_FILE).read_text(encoding="utf-8")
        self.assertIn("## §III Visual Direction", raw)  # commented example present
        (proj.root / spec.SPEC_FILE).write_text(fill_spec_baseline(raw), encoding="utf-8", newline="\n")
        rc, receipt, _ = run_cli("pdf_project.py", "compile-lock", str(proj.root), "--json")
        self.assertEqual(rc, 0, receipt)
        lock = (proj.root / spec.LOCK_FILE).read_text(encoding="utf-8")
        self.assertIn("## applied_layers\n- (none)", lock)
        self.assertNotIn("III.Visual Style: swiss-minimal", lock)  # HTML comment not locked
        self.assertIn("Visual Style", receipt["unrestricted"])

        ref = (TEMPLATES_DIR / "scaffolds" / "spec_lock_reference.md").read_text(encoding="utf-8")
        self.assertIn(f"schema: {spec.LOCK_SCHEMA}", ref)
        self.assertIn("- III.Visual Style: swiss-minimal", ref)
        self.assertNotIn("\n- Visual Style\n", "\n" + section_block(ref, "unrestricted"))

    def test_mode_ids_pinned_to_modes_index_and_builtin_style_ids_helper(self) -> None:
        idx = (REFS_DIR / "modes" / "_index.md").read_text(encoding="utf-8")
        ids = []
        for line in idx.splitlines():
            m = re.match(r"^\|\s*`([^`]+)`\s*\|", line)
            if m:
                ids.append(m.group(1))
        self.assertEqual(tuple(ids), spec.MODE_IDS)
        for mode_id in spec.MODE_IDS:
            self.assertTrue((REFS_DIR / "modes" / f"{mode_id}.md").is_file(), mode_id)
        self.assertEqual(set(paths.builtin_style_ids()), set(BUILTIN_STYLE_IDS))


class Wave5CatalogAndWorkspaceTests(TmpTestCase):
    """Index/manifest/catalog consistency, id == dir name and @page lint rules."""

    def test_builtin_catalog_ids_aligned_across_index_leaf_and_manifests(self) -> None:
        index = json.loads((STYLES_DIR / "styles_index.json").read_text(encoding="utf-8"))
        index_ids = sorted(e["id"] for e in index["entries"])
        idx_md = (REFS_DIR / "visual-styles" / "_index.md").read_text(encoding="utf-8")
        md_ids = sorted(m.group(1) for m in re.finditer(r"^\|\s*`([^`]+)`\s*\|", idx_md, re.M))
        manifest_ids = sorted(p.parent.name for p in STYLES_DIR.glob("*/style.json"))
        self.assertEqual(index_ids, sorted(BUILTIN_STYLE_IDS))
        self.assertEqual(md_ids, index_ids)
        self.assertEqual(manifest_ids, index_ids)
        for entry in index["entries"]:
            root = Path(entry["root"])
            if not root.is_absolute():
                root = (TEMPLATES_DIR / entry["root"]).resolve()
            self.assertTrue(root.is_dir(), entry["root"])
            self.assertEqual(root.name, entry["id"])
            self.assertTrue((REFS_DIR / "visual-styles" / f"{entry['id']}.md").is_file())
            manifest = json.loads((root / "style.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["id"], entry["id"])
            self.assertEqual(entry["summary"], manifest["summary"])

    def test_leaf_prose_drops_token_copies_and_keeps_floor_and_chapter_number_facts(self) -> None:
        for leaf in ("standard", "academic", "technical-deepdive", "swiss-minimal", "consulting-decision"):
            text = (REFS_DIR / "visual-styles" / f"{leaf}.md").read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\d+(?:\.\d+)?\s*pt\b", text), f"pt copy left in {leaf}.md")
            self.assertIsNone(re.search(r"\d\.\d+\s+(?:leading|line-height|line height|倍行距)", text),
                              f"leading copy left in {leaf}.md")
        ed = (REFS_DIR / "visual-styles" / "editorial.md").read_text(encoding="utf-8")
        self.assertIn("readability floor", ed)
        self.assertNotIn("11 pt", ed)
        self.assertNotIn("1.85", ed)
        pt_lines = [line for line in ed.splitlines() if re.search(r"\d+(?:\.\d+)?\s*pt\b", line)]
        self.assertEqual(len(pt_lines), 1, pt_lines)
        self.assertIn("Do not shrink", pt_lines[0])

        acad = (REFS_DIR / "visual-styles" / "academic.md").read_text(encoding="utf-8")
        self.assertIn("bold sans-serif headings", acad)
        self.assertIn("numbering.chapter", acad)
        self.assertNotIn("deck or layout", acad)
        acad_readme = (STYLES_DIR / "academic" / "README.md").read_text(encoding="utf-8")
        self.assertIn("numbering.chapter", acad_readme)
        self.assertNotIn("deck 或 layout", acad_readme)

        sw = (REFS_DIR / "visual-styles" / "swiss-minimal.md").read_text(encoding="utf-8")
        self.assertIn("accent-soft", sw)
        self.assertNotIn("links only", sw)
        sw_readme = (STYLES_DIR / "swiss-minimal" / "README.md").read_text(encoding="utf-8")
        self.assertIn("accent-soft", sw_readme)
        self.assertNotIn("封面红杠与链接。", sw_readme)

        idx_md = (REFS_DIR / "visual-styles" / "_index.md").read_text(encoding="utf-8")
        self.assertIn("bold sans headings", idx_md)

    def test_validate_cli_checks_dir_name_and_lint_css_rejects_at_page(self) -> None:
        ws = self.tmp / "renamed-dir"
        ws.mkdir()
        manifest = {
            "schema": "pdf-master-style/1", "id": "proper-id", "name": "P", "summary": "s",
            "tokens": {},
        }
        (ws / "style.json").write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
        (ws / "style.css").write_text(".note { color: var(--color-ink); }\n/* @page is fine in comments */\n",
                                      encoding="utf-8", newline="\n")
        # Default validate_workspace stays lenient on dir name for staging copies, strict on @page.
        default_res = template_tool.validate_workspace("style", ws, manifest)
        self.assertTrue(default_res["ok"], default_res)
        strict_res = template_tool.validate_workspace("style", ws, manifest, check_dir_name=True)
        self.assertFalse(strict_res["ok"])
        self.assertTrue(any("directory name" in p for p in strict_res["problems"]))

        # CLI path: directory name mismatch must exit 1.
        rc, cli_res, _ = run_cli("template_tool.py", "validate", str(ws), "--kind", "style", "--json")
        self.assertEqual(rc, 1, cli_res)
        self.assertFalse(cli_res["ok"])

        # Fix dir name by renaming, then @page must fail _lint_css.
        ws2 = self.tmp / "proper-id"
        ws.rename(ws2)
        rc_ok, ok_res, _ = run_cli("template_tool.py", "validate", str(ws2), "--kind", "style", "--json")
        self.assertEqual(rc_ok, 0, ok_res)
        (ws2 / "style.css").write_text("@page { margin: 10mm; }\n", encoding="utf-8", newline="\n")
        rc_bad, bad_res, _ = run_cli("template_tool.py", "validate", str(ws2), "--kind", "style", "--json")
        self.assertEqual(rc_bad, 1, bad_res)
        self.assertTrue(any("@page" in p for p in bad_res["problems"]), bad_res["problems"])

    def test_register_to_patched_local_dir_and_reindex_guard(self) -> None:
        fake_root = self.tmp / "fake-templates"
        draft = self.tmp / "my-draft-folder"
        draft.mkdir()
        manifest = {
            "schema": "pdf-master-style/1", "id": "draft-style", "name": "Draft", "summary": "s",
            "version": "1.0.0", "tokens": {},
        }
        (draft / "style.json").write_text(json.dumps(manifest), encoding="utf-8", newline="\n")
        (draft / "style.css").write_text(".note { color: var(--color-accent); }\n", encoding="utf-8", newline="\n")

        with mock.patch.object(template_tool, "TEMPLATES_DIR", fake_root):
            with redirect_stdout(io.StringIO()):
                rc = template_tool.cmd_register(type("Args", (), {
                    "workspace": str(draft), "kind": "style", "json": True,
                })())
            self.assertEqual(rc, 0)
            target = fake_root / "local" / "styles" / "draft-style"
            self.assertTrue(target.is_dir())
            entries = template_tool.load_index("style")
            local_entries = [e for e in entries if e["id"] == "draft-style"]
            self.assertEqual(len(local_entries), 1)
            self.assertTrue(Path(local_entries[0]["root"]).is_dir())
            self.assertEqual(Path(local_entries[0]["root"]).name, "draft-style")

            # reindex on fake builtin dir: clean copy works, then id != dir fails and preserves index.
            builtin_dst = fake_root / "styles" / "standard"
            builtin_dst.parent.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copytree(STYLES_DIR / "standard", builtin_dst)
            with redirect_stdout(io.StringIO()):
                rc = template_tool.cmd_reindex(type("Args", (), {"kind": "style", "json": True})())
            self.assertEqual(rc, 0)
            idx_file = builtin_dst.parent / "styles_index.json"
            before_bytes = idx_file.read_bytes()
            idx_data = json.loads(before_bytes.decode("utf-8"))
            self.assertEqual(idx_data["entries"][0]["root"], "styles/standard")

            mismatch = builtin_dst.parent / "wrong-dir-name"
            shutil.copytree(STYLES_DIR / "academic", mismatch)  # id academic != wrong-dir-name
            with redirect_stdout(io.StringIO()), self.assertRaises(PdfmError) as ctx:
                template_tool.cmd_reindex(type("Args", (), {"kind": "style", "json": True})())
            self.assertEqual(ctx.exception.code, "manifest_invalid")
            self.assertEqual(idx_file.read_bytes(), before_bytes)


class Wave5ThemeSpecAndStaticTests(TmpTestCase):
    """theme-spec read-only receipt contract and new checks_static CSS rules."""

    def test_theme_spec_default_cli_contract_and_project_readonly(self) -> None:
        rc, default_spec, _ = run_cli("pdf_project.py", "theme-spec", "--json")
        self.assertEqual(rc, 0, default_spec)
        self.assertTrue(default_spec["ok"])
        self.assertIsNone(default_spec["project"])
        self.assertEqual(default_spec["variable_count"], len(default_spec["css_variables"]))
        self.assertIn("--space-para", default_spec["css_variables"])
        self.assertIn("--color-accent-soft", default_spec["css_variables"])
        self.assertIn("--color-ink-muted", default_spec["css_variables"])
        self.assertNotIn("--space-paragraph", default_spec["css_variables"])
        self.assertEqual(default_spec["layers"]["theme"][-1], "overrides.css")
        self.assertEqual(set(default_spec["shells"]), set(theme_module.SHELL_ROLES))
        cover_classes = default_spec["shells"]["cover"]["classes"]
        for cls in ("cover-kicker", "cover-title", "cover-rule", "cover-figure", "cover-image", "cover-logo"):
            self.assertIn(cls, cover_classes)
        chapter_classes = default_spec["shells"]["chapter"]["classes"]
        for cls in ("section-header", "section-number", "section-title"):
            self.assertIn(cls, chapter_classes)
        sec_el = default_spec["section_element"]
        for attr in ("data-role", "data-variant", "data-break", "data-chrome"):
            self.assertIn(attr, sec_el["attributes"])
        self.assertIn("section--chapter", sec_el["classes"])

        # Project spec after applying a style + editing a token: values match tokens.load, zero writes.
        proj = self.make_project("ts-proj", {"10-a.md": "# 第一章 测试\n\n正文段落内容充足。"})
        template_tool.apply_layers(proj, {"style": builtin_style_root("editorial")}, False)
        before = {str(p.relative_to(proj.root)): p.read_bytes()
                  for p in proj.root.rglob("*") if p.is_file()}
        rc, pspec, _ = run_cli("pdf_project.py", "theme-spec", str(proj.root), "--json")
        self.assertEqual(rc, 0, pspec)
        after = {str(p.relative_to(proj.root)): p.read_bytes()
                 for p in proj.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after, "theme-spec must be strictly read-only")
        self.assertEqual(pspec["applied_layers"]["style"]["id"], "editorial")
        expected_tokens = tokens_module.css_variables(tokens_module.load(proj.theme))
        for key, val in theme_spec.parse_css_variables(expected_tokens).items():
            self.assertEqual(pspec["css_variables"].get(key), val)

        # Installed layout shell wins in shell query path.
        layout = TEMPLATES_DIR / "layouts" / "standard"
        template_tool.apply_layers(proj, {"layout": layout}, False)
        pspec2 = theme_spec.build_theme_spec(project_mod.load(proj.root))
        self.assertIn("theme/layout/chapter.html", pspec2["shells"]["chapter"]["shell"])

    def test_checks_static_theme_css_rules_cover_overrides_and_warnings(self) -> None:
        proj = self.make_project("static-css", {
            "00-cover.md": "---\nrole: cover\ntitle: 测试封面\n---\n\n",
            "10-a.md": "# 第一章\n\n" + ("正文内容足够长以避免空页与近空页误报。" * 10) + "\n",
        })
        ov = proj.theme / "overrides.css"

        def codes():
            manifest = builder.build(proj)
            return [i for i in checks_static.run(proj, manifest)
                    if i["code"] in ("raw_color_in_theme", "page_rule_in_theme", "undefined_css_var")]

        ov.write_text(".a { color: var(--color-ink); padding: var(--space-para); }\n",
                      encoding="utf-8", newline="\n")
        self.assertEqual(codes(), [])

        # Hex in overrides.css is no longer exempt (error), while style.css behaves the same.
        ov.write_text(".a { color: #ff0000; }\n", encoding="utf-8", newline="\n")
        found = codes()
        self.assertTrue(any(i["code"] == "raw_color_in_theme" and i["severity"] == "error"
                            and "overrides.css" in i["message"] for i in found), found)

        # @page rejected in any project layer including overrides; comments ignored.
        ov.write_text(".a { color: var(--color-ink); }\n", encoding="utf-8", newline="\n")
        (proj.theme / "style.css").write_text("@page :left { margin-left: 5mm; }\n", encoding="utf-8", newline="\n")
        found = codes()
        self.assertTrue(any(i["code"] == "page_rule_in_theme" and i["severity"] == "error"
                            for i in found), found)
        self.assertFalse(any(i["code"] == "raw_color_in_theme" for i in found), found)

        # Undefined no-fallback vars warn (non-blocking), fallback and local definitions exempt.
        (proj.theme / "style.css").write_text("", encoding="utf-8", newline="\n")
        ov.write_text(
            ".a { padding: var(--space-paragraph); color: var(--color-ink_muted); }\n"
            ".b { margin: var(--space-para); border-color: var(--custom-missing, var(--color-rule)); }\n"
            ".c { --local-x: 4pt; padding-top: var(--local-x); color: var(--made-up, var(--color-ink)); }\n"
            ".d { color: var(--var-outer, var(--inner-undef)); }\n",
            encoding="utf-8", newline="\n")
        found = codes()
        warn_vars = sorted(
            re.search(r"undefined custom property (\S+) without", i["message"]).group(1)
            for i in found if i["code"] == "undefined_css_var")
        self.assertEqual(warn_vars, ["--color-ink_muted", "--inner-undef", "--space-paragraph"], found)
        for i in found:
            self.assertEqual(i["severity"], "warning", i)

    def test_builtin_styles_produce_no_new_static_issues_when_applied(self) -> None:
        for sid in BUILTIN_STYLE_IDS:
            with self.subTest(style=sid):
                proj = self.make_project(f"clean-{sid}", {
                    "10-a.md": "# 第一章\n\n" + ("章节正文内容充足，避免无关检查项。" * 10) + "\n",
                })
                template_tool.apply_layers(proj, {"style": builtin_style_root(sid)}, False)
                manifest = builder.build(proj)
                found = [i for i in checks_static.run(proj, manifest)
                         if i["code"] in ("raw_color_in_theme", "page_rule_in_theme", "undefined_css_var")]
                self.assertEqual(found, [], f"{sid}: {found}")


class Wave5PresetMotifAcceptanceTests(TmpTestCase):
    """Acceptance ① end-to-end: preset id -> list --json root -> apply CLI matches apply motifs."""

    def _measure_motifs(self, pdf_path: Path, accent_hex: str) -> dict:
        doc = fitz.open(str(pdf_path))
        self.addCleanup(lambda: doc.close() if not doc.is_closed else None)
        # Chapter number span (largest span containing 第 and 章 on chapter pages).
        chap_sizes: list[float] = []
        chap_pages: list[int] = []
        for pno in range(1, len(doc)):
            page = doc[pno]
            d = page.get_text("dict")
            for block in d["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        txt = span["text"].strip()
                        if txt.startswith("第") and "章" in txt and len(txt) <= 4:
                            chap_sizes.append(round(float(span["size"]), 2))
            # Header rule: black stroke or dark-filled wide horizontal line below chapter header.
            drawings = page.get_drawings()
            black_hlines: list[float] = []
            for dr in drawings:
                r = dr["rect"]
                if r.width > 300 and r.height <= 4.5:
                    col = dr.get("color") or dr.get("fill")
                    if col and max(col) < 0.2 and r.y0 > 40 and r.y0 < 450:
                        black_hlines.append(round(float(r.height if r.height > 0 else (dr.get("width") or 0)), 2))
            if black_hlines:
                chap_pages.append(max(black_hlines))

        # Cover red full-width bar: filled rect with accent colour and width > 250pt.
        accent_rgb = tuple(int(accent_hex[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        bars: list[tuple[float, float, float]] = []
        for dr in doc[0].get_drawings():
            f = dr.get("fill")
            r = dr["rect"]
            if f and all(abs(f[k] - accent_rgb[k]) < 0.03 for k in range(3)) and r.width > 200:
                bars.append((round(r.width, 2), round(r.height, 2), round(r.y0, 1)))
        self.assertTrue(chap_sizes, "chapter number span not found")
        self.assertTrue(bars, "cover accent bar not found")
        return {
            "chapter_number_size": max(chap_sizes),
            "header_rule_thickness": max(chap_pages) if chap_pages else 0.0,
            "cover_bar": max(bars, key=lambda b: b[0]),
        }

    def test_named_preset_id_install_matches_direct_apply_pdf_motifs(self) -> None:
        # Resolve "用 swiss-minimal" strictly through routing.md §6 command path (list --json).
        rc, listed, _ = run_cli("template_tool.py", "list", "--kind", "style", "--json")
        self.assertEqual(rc, 0, listed)
        matches = [e for e in listed["entries"] if e["id"] == "swiss-minimal" and e["scope"] == "builtin"]
        self.assertEqual(len(matches), 1, matches)
        preset_root = matches[0]["root"]
        self.assertTrue(Path(preset_root).is_absolute())

        by_id = self.make_project("named-preset", copy.deepcopy(SAMPLE_SECTIONS))
        direct = self.make_project("direct-apply", copy.deepcopy(SAMPLE_SECTIONS))

        # Simulate preflight + apply of apply-template-workspace through real CLI:
        rc_show, show, _ = run_cli("template_tool.py", "show", preset_root, "--kind", "style", "--json")
        self.assertEqual(rc_show, 0, show)
        self.assertTrue(show["ok"])
        rc_apply, applied, _ = run_cli("template_tool.py", "apply", str(by_id.root),
                                       "--style", preset_root, "--json")
        self.assertEqual(rc_apply, 0, applied)
        self.assertTrue(applied["ok"])
        template_tool.apply_layers(direct, {"style": Path(preset_root)}, False)

        # style.css and theme.json must be identical to direct apply.
        self.assertEqual((by_id.theme / "style.css").read_bytes(),
                         (direct.theme / "style.css").read_bytes())
        self.assertEqual((by_id.theme / "theme.json").read_bytes(),
                         (direct.theme / "theme.json").read_bytes())

        by_id.document["title"] = "网格与秩序白皮书"
        by_id.save()
        direct.document["title"] = "网格与秩序白皮书"
        direct.save()
        rep_id = pipeline.quick_verify(by_id, with_preview=False)
        rep_direct = pipeline.quick_verify(direct, with_preview=False)
        self.assertEqual(rep_id["status"], "passed", rep_id.get("errors"))
        self.assertEqual(rep_direct["status"], "passed", rep_direct.get("errors"))

        accent_hex = tokens_module.load(by_id.theme)["color"]["accent"]
        m_id = self._measure_motifs(by_id.draft_pdf, accent_hex)
        m_direct = self._measure_motifs(direct.draft_pdf, accent_hex)
        self.assertEqual(m_id, m_direct, f"preset-id install drifted from direct apply: {m_id} vs {m_direct}")
        # Signature swiss-minimal motifs genuinely present (not free-design 8.5pt / 28mm bar):
        self.assertGreater(m_id["chapter_number_size"], 30.0, m_id)
        self.assertGreaterEqual(m_id["header_rule_thickness"], 2.0, m_id)
        self.assertGreater(m_id["cover_bar"][0], 300.0, m_id)


if __name__ == "__main__":
    unittest.main()
