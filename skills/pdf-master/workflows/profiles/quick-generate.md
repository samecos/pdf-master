---
description: Quick Mode (default for Generate PDF) — unified single-pass authoring without a standalone planning stage, unrestricted defaults, single-command quick-verify and verified PDF delivery.
---

# Quick Mode (default)

> **Unified authoring — mental design planning and section writing happen in one uninterrupted pass.** No Strategist, no confirmation stage, no `design_spec.md`, no `spec_lock.md`. Anything the user fixed upfront binds; everything else is yours to decide for the material.

---

## 1. Profile Boundary & Efficiency Discipline

- **Unrestricted by default**: the user's stated constraints bind; everything left unstated starts unrestricted so you design directly without pausing (pause only on user interruption or an unresolved hard prerequisite). Decisions stay in active context — never create `design_spec.md`, `spec_lock.md` or `confirm/` artifacts.
- **Style pairing is opt-in only** ([`style-pairing`](../stages/style-pairing.md)): never open a pairing workbench or ask parameter-pairing questions on an ordinary Quick request. Only a trigger in [`style-pairing`](../stages/style-pairing.md) §1 loads [`style-pairing`](../stages/style-pairing.md); in Quick Mode it writes no `confirm/` receipts, `design_spec.md` or `spec_lock.md` and adds no planning gate.
- **Production defaults** (explicit user instructions always win): table of contents on, bookmark outline on, tagged PDF on, running header and footer on, page labels per the tokens, encryption off.
- **Stay fast on workflow overhead, never skimp on document craft**:
  - Do **not** preload `plan-core.md`, `visual-review.md`, `template-designer.md` or `executor-figures.md` before the first section; load them only when triggered. Keep `shared-standards.md`, `components.md` and `executor.md` resident.
  - Batch independent file reads and shell commands. Do not read Python sources or tool documentation beyond `scripts/README.md` when a CLI `--help` or `--json` receipt already answers the question. Invest the saved turns in structure, evidence and clean typography.

---

## 2. Source Intake & Light Asset Prep

1. **Environment**: run `python3 "${SKILL_DIR}/scripts/pdf_project.py" doctor --json` once. If a dependency or the browser is missing, state it and stop.
2. **Source intake**:
   - Topic-only or critical factual gaps → [`topic-research`](../stages/topic-research.md) (gaps only).
   - PDF / Office / XLSX / PPTX / HTML / URL / TXT / Markdown → `python3 "${SKILL_DIR}/scripts/pdf_project.py" import-sources "<project>" <inputs...> --json`. CSV/TSV/Markdown can also be read directly.
3. **Template branch**: decide the branch per [`routing.md`](../routing.md) §6 (the single owner of vague brief cue vs named built-in preset id vs custom/exact-root classification). Vague aesthetic words are brief cues only (free design). For exact workspace root(s) or an explicitly named built-in style preset id, resolve `entry["root"]` via `template_tool.py list --kind style --json` per `routing.md` §6, load [`apply-template-workspace`](../stages/apply-template-workspace.md) and run its read-only preflight here.
4. **Initialize, apply (when preflighted) & import**:
   ```bash
   python3 "${SKILL_DIR}/scripts/pdf_project.py" init <project_name> --quick-generate [--format A4] [--language zh-CN] [--json]
   python3 "${SKILL_DIR}/scripts/template_tool.py" apply "<project_path>" [--style "<root>"] [--layout "<root>"] [--brand "<root>"] [--deck "<root>"] [--json]   # only when step 3 preflighted root(s)
   python3 "${SKILL_DIR}/scripts/pdf_project.py" import-sources "<project_path>" <sources...> --json   # only when files exist
   python3 "${SKILL_DIR}/scripts/pdf_project.py" meta "<project_path>" --set title=... --set author=... --set date=... --set version=... [--set confidentiality=...] [--set language=...]
   ```
   When step 3 preflighted root(s), apply right after `init` (Step 2–3 of [`apply-template-workspace`](../stages/apply-template-workspace.md)), then read each installed workspace's `README.md` once and `theme/theme.json` before authoring sections.
   `import-sources` copies sources into `sources/` and converts them to Markdown; check each item's `status` and `skipped` reasons.
   - **Explicit style pairing (only when a §1 trigger fires)**: if [`style-pairing`](../stages/style-pairing.md) §1 triggers, run its §§3–4 Quick path after `init` (and after step 3's preflighted `template_tool.py apply`) and before step 5 and §3 authoring. Follow its §4 layer-ordering rules (which govern `choice.style` installation vs non-`style` roots) and carry `content_plan` (cover / `role: toc` files, empty TOC body, no `pdfm:toc` directive) into §3 authoring, keeping unrestricted dimensions yours.
   - **One-off visual reference PDFs (style/layout inspiration, not content)**: never pass them to `import-sources`. Run
     ```bash
     python3 "${SKILL_DIR}/scripts/pdf_project.py" inspect-reference "<project_path>" <ref1.pdf> [ref2.pdf ...] --json
     ```
     Read each `summary.json` (page size, margins, fonts, dominant colours) and look at `preview/contact_sheet.png` on a vision host. Carry the geometry and rhythm into your design; never carry the reference's wording or numbers.
5. **Pre-asset mental design & selective style absorption (think it through in active context — never write a spec or pause)**:
   Before sourcing images or writing the first section, settle one coherent editorial and visual system (when a style pairing was applied in step 4, its confirmed tokens, `content_plan` and applied style layer already bind those parts):
   - **Mode and style**: when a style workspace was installed above, its README, `style.css` and installed tokens govern appearance (do not re-theme it with a competing style leaf); choose only the communication mode leaf from `modes/_index.md`. In free design, read `modes/_index.md` and `visual-styles/_index.md`, choose one mode and **one lead visual style** (a complementary style, when useful, borrows local treatment only as defined in [`executor.md`](../../references/executor.md) §2.4) and read only those leaf files. Commit to a concrete identity: ground polarity, colour roles, type pairing, surface temperament, one recurring motif.
   - **Geometry**: page format and margins. Adjust `theme/theme.json` only when the material needs it (for example a wider text column for dense tables).
   - **Spine**: what the opening invites the reader to notice, what each chapter proves, what the ending resolves.
   - **Rhythm**: per-section density (anchor, dense, breathing), where figures and tables carry evidence, and where a chapter opener resets the page.
   - **Assets**: which real figures are needed and how each will be produced (table, chart, diagram, photo).

---

## 3. Unified Design & Direct Authoring

Load the Executor bundle, conditional theme inputs and mode/style leaves exactly as owned by [`executor.md`](../../references/executor.md) (Executor Reference Bundle and its leaf-selection rules — Quick Mode has no lock, so unselected dimensions stay unrestricted; on resume follow its resume rule), and run:

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" components --json
```

- **Authoring surface**: one file per section under `<project_path>/content/`, numeric prefixes, frontmatter as in `shared-standards.md` §2.2. Write the argument, not a template of headings.
- **On-demand loads**: charts, formulas and sourced images → [`executor-figures.md`](../../references/executor-figures.md); a section roster that must be planned → `plan-core.md` (rare in Quick Mode).
- **Figure identity and matching**: give every sourced or replaceable figure a stable `data-figure-id`. After the placements exist, inspect them with `pdf_project.py figures "<project_path>" --json`, then run `pdf_project.py match-figures "<project_path>" --json` for offline candidates. Existing human locks win; unresolved essential choices need review. Only `figure_assets.py` applies a proposed binding or a manual replacement to `assets/figures.json`.
- **Early sanity gate (6+ sections)**: write the cover, table of contents, summary and first chapters, then run
  ```bash
  python3 "${SKILL_DIR}/scripts/build_document.py" "<project_path>" --json
  python3 "${SKILL_DIR}/scripts/pdf_check.py" "<project_path>" --stage static --json
  ```
  Resolve systematic issues (repeated contract violations, undersized type, a weak identity) before writing the remaining sections. Documents with five or fewer sections skip the gate.

---

## 4. Single-Command Verify, Bounded Check & Publish

1. **Figures verification**: run [`verify-figures`](../stages/verify-figures.md) when data charts or generated figures exist, including `chart_svg.py --verify`. For sourced or replaceable images, complete the `figures` / `match-figures` review branch from §3 and apply accepted changes through `figure_assets.py`; a preview request is applied once with `figure_assets.py request <request-id>`.
2. **Run single-command `quick-verify`**:
   ```bash
   python3 "${SKILL_DIR}/scripts/pdf_project.py" quick-verify "<project_path>" [--no-preview] [--json]
   ```
   It builds, runs the static and browser-measured checks, renders the draft through the two-pass page-map pipeline, runs the PDF checks and writes `validation/preview/contact_sheet.png`. Read the receipt: `status`, `failed_step`, `errors`, `warnings`, `preview`, `pdf`.
3. **Bounded check & publish (`exports/` holds only final deliverables)**:
   - **`failed_step: static | dom`** — apply the recovery matrix row for the failed step in [`failure-recovery.md`](../governance/failure-recovery.md) and the theme rules in [`shared-standards.md`](../../references/shared-standards.md) §4 in one consolidated pass, then re-run `quick-verify` once. Never patch `build/`.
   - **`failed_step: pdf`** — read the codes: a blank page, a missing heading text, a broken link, a page-label or safe-area violation points at a specific section; fix the source and re-run once.
   - **When `status: passed`** — on a vision host, apply the contact-sheet and full-size page selection rules in [`visual-review.md` §4](../../references/visual-review.md) once: use `validation/preview/contact_sheet.png` only for overall polarity, cover focal point, grid rhythm and obvious gaps, and open full-size pages under `validation/preview/pages/` for suspicious pages, report-flagged pages and a few risk anchors. On a host without vision, say so and rely on the numeric report.
   - **Aesthetic veto gate** — apply the hard veto rules owned by [`visual-review.md` §1](../../references/visual-review.md) and the craft rules in [`executor.md`](../../references/executor.md) (never veto a captionless `plate` or a figure without a caption by itself). Allow **at most ONE dedicated visual-polish pass** after blockers clear (mechanical retries do not consume it). If the report passes with zero errors and the pages read as one designed document, publish immediately — never loop on sub-pixel tweaks.
   - **Publish the exact verified draft**:
     ```bash
     python3 "${SKILL_DIR}/scripts/render_pdf.py" "<project_path>" --publish-draft [--encrypt] [--json]
     ```
     Publishing refuses a failing or stale report. It writes `exports/<slug>.pdf`, a delivery receipt with SHA-256 and a snapshot under `backup/`. If it reports `inputs_stale` or `inputs_unverified`, rerun `quick-verify`; never promote the old draft.
   - **Reviewed multi-output delivery (when requested)**: define the plan using [`scripts/README.md`](../../scripts/README.md), then run `render_pdf.py "<project_path>" --plan delivery-plan.json --review --json`. Show the options and every per-watermark entry in `previews` (isolated under `validation/delivery-preview/`; `preview` remains the first variant for compatibility). ⛔ **BLOCKING** — wait for the author's confirmation, then rerun the same `--plan` without `--review`. Confirmation is bound to the reviewed inputs and normalized plan, so after any content/asset edit or plan change rerun `--review` first (`review_stale` otherwise; see `scripts/README.md` for the contract). `render_pdf.py "<project_path>" --deliver --json` without a plan selects the Quick default of one unmarked, unprotected searchable PDF.
4. **Post-delivery revision**: edit the affected `content/` files (renumber nothing by hand — numbering comes from roles), re-run `quick-verify`, then `--publish-draft` again.

Report the published PDF path and page count, the sources and figures used, material advisories (Type 3 fonts, warnings left in place and why), and anything you chose not to do. On request, archive the as-built structure with `pdf_project.py reconstruct-spec`.
