---
description: Generate PDF Route, Guided Mode — constraint-first two-stage confirmation in chat, a single-source design_spec.md, a deterministic spec_lock.md, then the same lean authoring and quick-verify as Quick Mode.
---

# Generate PDF Route — Guided Mode

> Opt-in. Quick Mode is the default; choose Guided Mode only when the user asks for planning, confirmation, an outline review, a constraint board, a spec review, a cross-session split, a visual review or an interactive template choice. The two modes never mix.

## Workflow

```markdown
## [Role Switch: Strategist]
📖 Reading role definition: references/strategist.md
📋 Current task: confirm constraints and author design_spec.md
```

### Step 1: Source Content Processing

1. Run `python3 "${SKILL_DIR}/scripts/pdf_project.py" doctor --json` once.
2. Topic-only or critical factual gaps → [`topic-research`](./stages/topic-research.md).
3. Files, directories or URLs → `pdf_project.py import-sources "<project_path>" <inputs...> --json`. Check `status` and `skipped` reasons.
4. Read the converted Markdown that matters; never read a whole book-length conversion when the relevant part is known.

### Step 2: Project Initialization

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" init <project_name> --guided [--format A4] [--language zh-CN] [--json]
python3 "${SKILL_DIR}/scripts/pdf_project.py" scaffold-spec "<project_path>"
python3 "${SKILL_DIR}/scripts/pdf_project.py" meta "<project_path>" --set title=... --set author=... --set date=... --set version=...
```

`init --guided` creates the same workspace as Quick Mode plus `confirm/`; `scaffold-spec` copies the versioned `design_spec.md` scaffold.

### Step 3: Template Candidate Preparation

List registered workspaces without reading their specs:

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" list --json
```

Keep the list for Stage 1 and preset-id resolution. Never scan `templates/` and never pass a bare name or bare preset id as a root argument to `apply`; resolving a user-named built-in style preset id through this `list` output is governed by [`routing.md`](./routing.md) §6.

### Step 4: Constraint-First Confirmation & Spec Compilation (MANDATORY)

Follow [`strategist.md`](../references/strategist.md) and [`confirm-surface.md`](../references/confirm-surface.md). In chat, unless the user explicitly delegates. When a trigger in [`style-pairing`](./stages/style-pairing.md) §1 fires, run its §§3, 5 alongside the stages below to pre-fill this confirmation — it is a preview and selection surface only, never an extra gate, and `confirm/*.json` still use `surface: "chat"` or `"delegated"`.

**Stage 1 — contract, template and reference document.** Present: document title, primary language, page format, delivery purpose, `free_design` vs `templates` (an ordinary request defaults to `free_design`; explicit template intent, a supplied exact root or a user-named built-in style preset id defaults to `templates` with the resolved preset root from `routing.md` §6 in `template_roots.style`, preselecting only a sole supplied root otherwise), and an optional `reference_doc` path. Seed prose only from facts the user or the sources already state; leave the rest blank. Write `confirm/stage1.json` from the answers.

- If `templates`: run [`apply-template-workspace`](./stages/apply-template-workspace.md) for the confirmed roots and read each installed spec once.
- If a `reference_doc` was supplied: read it once and extract only its explicit constraints.

**Stage 2 — constraint board.** Read `modes/_index.md` and `visual-styles/_index.md` once. Present the dimensions the user *may* restrict — custom requirements and prohibitions, outline mode (`unrestricted` default), page count, figure sources, mode, visual style, colour, typography, components, running chrome, page labels, table of contents, bookmark outline, tagged PDF — with **every unspecified dimension marked Unrestricted**. You may attach up to three index-grounded, non-binding suggestions per open visual dimension; never auto-lock one. Write `confirm/stage2.json`.

- If Stage 2 confirms a built-in style preset id that Stage 1 did not install as a `style` layer (and no adopted pairing installs that preset via `pairing_tool.py apply` below), apply its resolved `entry["root"]` per [`routing.md`](./routing.md) §6 and [`apply-template-workspace`](./stages/apply-template-workspace.md) **before Gate 1** (without `--with-skeleton`) and record its root in `design_spec.md` §II.
- If a style pairing choice was adopted (via [`style-pairing`](./stages/style-pairing.md), never from mere previewing): map only adopted fields per its §5 into the stage whose chat confirmation they belong to (never rewriting an already-confirmed `confirm/stage1.json`) and `design_spec.md`, and run the final `pairing_tool.py apply` after Stage 2 chat confirmation and **before `compile-lock`** (layer ordering and `style` application rules follow [`style-pairing`](./stages/style-pairing.md) §§4–5). Carry its `content_plan` into Step 6 section authoring.

**Author the spec.** Write `design_spec.md` from the retained confirmation and the sources: the §I/§II baseline plus only the restricted sections and fields (§III uses the canonical fields of [`strategist.md`](../references/strategist.md) §c — omit unrestricted field lines rather than leaving them empty). Omit every unrestricted visual section and omit §IX unless `Outline Mode: planned`. Place verbatim user prohibitions under `## Forbidden` tagged `(user)`.

⛔ **GATE 1 — active-decision fidelity.** The user confirms that every restricted choice is captured and no fake lock was invented. Repair omissions before compiling.

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" compile-lock "<project_path>" --json
```

⛔ **GATE 2 — lock.** `spec_lock.md` exists and its receipt lists the expected `outline_mode`, locked fields, unrestricted dimensions and forbidden rules. If compilation reports problems, fix `design_spec.md` and recompile; never hand-edit the lock.

When `Spec Refinement: true`, run [`refine-spec`](./stages/refine-spec.md) between Gate 1 and Gate 2.

### Step 5: External Asset Prep (Conditional — Skip Straight to Step 6 If None Needed)

Prepare only the assets the locked spec requires or that you have already decided on: figure briefs, sourced images, chart data. Record where each asset comes from. If a required asset cannot be produced, surface it before authoring.

### Step 6: Lean Unified Authoring (Executor Phase)

```markdown
## [Role Switch: Executor]
📖 Reading role definition: references/executor.md
📋 Current task: author the document under spec_lock.md
```

Load the Executor bundle, conditional spec and theme inputs, and mode/style leaves exactly per [`executor.md`](../references/executor.md) (Executor Reference Bundle and its leaf-selection rules — single owner for what to load from `spec_lock.md`, `theme/` and `content/`), together with `components --json`. Author exactly as in [Quick Mode §3](./profiles/quick-generate.md#3-unified-design--direct-authoring), with these differences:

- Every locked field is binding: literal requirements stay literal, semantic requirements keep facts and intent, `Reference` values are starting sketches.
- Fixed tokens and installed files listed in the lock's `applied_layers` section belong to the installed templates; never override them to pursue a different look.
- Every dimension the lock lists as unrestricted is yours; do not ask.
- A planned roster (§IX) fixes the section list; write it in order without renaming ids.
- If execution exposes a missing required detail, repair `design_spec.md`, recompile the lock, and continue. Never weaken a confirmed value to keep moving.

For an interrupted run, resume with [`resume-execute`](./stages/resume-execute.md).

### Step 7: Single-Command Verify, Bounded Check & Publish

1. **B — figure meaning and placement**: [`verify-figures`](./stages/verify-figures.md) when data charts or generated figures exist, including `chart_svg.py --verify`. For sourced or replaceable images, inspect `pdf_project.py figures` and run `pdf_project.py match-figures`; preserve human locks and resolve required review states. Only `figure_assets.py` writes accepted bindings.
2. Run `pdf_project.py quick-verify "<project_path>" --json` and the bounded check of [Quick Mode §4](./profiles/quick-generate.md#4-single-command-verify-bounded-check--publish).
3. **C — requested replacement or crop**: apply a browser figure request once with `figure_assets.py request <request-id>`, or use the same tool's chat actions with a side-by-side comparison. It rebuilds and verifies the whole draft; stale `expected_revision` / `draft_digest` requests are rejected. Ordinary annotations still follow [`live-preview`](./stages/live-preview.md).
4. An explicit visual-review request → [`visual-review`](./stages/visual-review.md) before publish. A host without vision records `status: "pending"` and supplies the page previews; it does not claim visual acceptance.
5. **D — single verified deliverable**: `render_pdf.py "<project_path>" --publish-draft --json`. An `inputs_stale` or `inputs_unverified` refusal returns to Step 7.2.
6. **D — reviewed delivery plan**: run `render_pdf.py "<project_path>" --plan delivery-plan.json --review --json` and show every watermark variant in `previews`. ⛔ **BLOCKING** — wait for the author's confirmation before running the same `--plan` without `--review`. `--deliver` without a plan selects the Quick default.

### Revision Round (Delivered Project)

A revision that changes a confirmed restriction starts again at Step 4 Stage 2 for that dimension, then recompiles the lock. A revision inside unrestricted dimensions edits `content/` or `theme/`, re-runs `quick-verify` and publishes again. Never edit `spec_lock.md` by hand.
