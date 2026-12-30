---
description: Deterministic selection between PDF Master's two top-level artifact routes and the specialized document profiles.
---

# Routing Rules

Sole route-selection authority for PDF Master. Pick one route (and at most one
profile), then load only its owned runtime authority and triggered supporting files.
On conflict with any route summary elsewhere, this file wins for selection; once
selected, the runtime authority owns execution.

## 1. Routing Discipline

- **Two top-level routes**: **Generate PDF** (create a new document from sources, a
  topic or an existing PDF, plus the source-preserving
  [`edit-native-pdf`](./profiles/edit-native-pdf.md) profile) and **Create Template**
  (build a reusable workspace).
- **No route menus** — dispatch silently. Never ask the user to pick a mode. Ask one
  question only when the intent for an existing PDF is genuinely ambiguous.
- **Preconditions** — honour an explicit route override only when its preconditions
  hold. If a prerequisite is missing, state it and stop that route.

## 2. Top-Level Route Matrix

| Route | Request shape | Authority | Preconditions | Mutation and output |
|---|---|---|---|---|
| **Generate PDF** | Create, write, redesign or deliver a document from sources, a topic or an existing PDF | §3 selects [Quick Mode](./profiles/quick-generate.md) by default, [Guided Mode](./generate-pdf.md) on request, or a specialized profile | Facts available or researchable; a vision host for `image-to-pdf`; a source PDF for `beautify-pdf` / `edit-native-pdf` | Authored sections and theme -> new PDF with bookmarks, labels and running chrome |
| **Create Template** | Build a reusable `style` / `layout` / `brand` / `deck` workspace from PDFs, documents, brand assets, text or a brief | [`create-template`](./create-template.md) | A reusable-template request (references optional) | New portable workspace under `templates/local/`; never edits references in place |

## 3. Generate PDF Profiles and Stages

**Select one runtime silently.** Check native-shell preservation first: when the
request explicitly keeps an existing PDF's visible pages intact, or adds metadata,
bookmarks, page numbers, a watermark, encryption, or merges, splits, rotates,
reorders or redacts pages, select [`edit-native-pdf`](./profiles/edit-native-pdf.md).
Any requested confirmation stays inside that profile, never Guided Mode. Otherwise
Image to PDF always uses Quick Mode, and explicit planning, confirmation or review
overrides Quick Mode even for "generate quickly, but let me review the outline
first". Load only the selected runtime. A trigger in
[`style-pairing`](./stages/style-pairing.md) §1 loads that supporting stage inside the
already-selected runtime — it does not by itself switch Quick Mode to Guided Mode.

| Condition | Behaviour |
|---|---|
| Ordinary sources, a topic alone, fixed constraints ("use a dark blue business style"), one-off visual reference PDFs plus new content, or a compatible exact template root | **Quick Mode (default)** — load [`quick-generate.md`](./profiles/quick-generate.md) directly at any length. Author in one pass without confirmation, spec or lock. Unspecified choices stay unrestricted. |
| Explicit planning or confirmation, a constraint board, outline review, `spec_review`, cross-session `split`, `live-preview`, `visual-review`, or interactive template workspace selection | **Guided Mode** — load [`generate-pdf.md`](./generate-pdf.md): Stage 1 contract and template choice, Stage 2 constraint board (every open dimension defaults to Unrestricted), a single-source `design_spec.md`, deterministic `compile-lock`, then the same lean authoring and `quick-verify`. |
| An existing PDF whose wording, order and coverage must stay 1:1 while layout and styling are redone | [`beautify-pdf`](./profiles/beautify-pdf.md) — Quick Mode with a fidelity inventory. |
| One or more page images or scans to reconstruct as a native PDF with real text | [`image-to-pdf`](./profiles/image-to-pdf.md) — Quick Mode, vision host required. |
| An existing PDF whose visible pages must stay intact | [`edit-native-pdf`](./profiles/edit-native-pdf.md) — isolated source-preserving workspace, never re-renders content. |

Supporting stages load only when their trigger fires:

| Trigger | Load |
|---|---|
| A topic alone or critical factual gaps | [`topic-research`](./stages/topic-research.md) before intake completes |
| An exact template root is supplied or selected, or a built-in style preset id is explicitly named (§6) | [`apply-template-workspace`](./stages/apply-template-workspace.md) |
| Any trigger in [`style-pairing`](./stages/style-pairing.md) §1 fires | [`style-pairing`](./stages/style-pairing.md) |
| Guided Mode, after the Design Spec gate | [`refine-spec`](./stages/refine-spec.md) when `Spec Refinement: true` |
| Guided Mode, resuming an interrupted run | [`resume-execute`](./stages/resume-execute.md) |
| Data charts or generated figures exist | [`verify-figures`](./stages/verify-figures.md) before `quick-verify` |
| An explicit visual-review request | [`visual-review`](./stages/visual-review.md) after `quick-verify`, before publish |
| A preview or annotation request | [`live-preview`](./stages/live-preview.md) |
| Any failure, stop or interruption | [`failure-recovery`](./governance/failure-recovery.md) |

## 4. Template and Existing-PDF Boundary

**Hard rule — no structure grafting**: never graft a template's shells or tokens onto
an existing PDF in place. Run Create Template to build a workspace, then author new
sections from it. The only source-preserving path is `edit-native-pdf`.

- **Existing PDF + new content (three-way boundary)**:
  - Reference one or more PDFs for one-off visual style, layout rhythm or page
    geometry while authoring a fresh document from new content (default for
    redesigns) -> **Generate PDF** via `pdf_project.py inspect-reference` (keep
    reference PDFs out of `sources/`).
  - Explicitly keep one PDF's visible pages intact -> [`edit-native-pdf`](./profiles/edit-native-pdf.md).
  - Build a long-term reusable workspace -> **Create Template**.

## 5. Create Template Child Workflows

Create Template owns the shared contract and dispatches exactly one child workflow
based on **what rules should travel**:

- [`create-brand`](./create-template/create-brand.md): identity truth only.
- [`create-style`](./create-template/create-style.md): reusable visual direction only.
- [`create-layout`](./create-template/create-layout.md): brand-neutral geometry and section shells.
- [`create-deck`](./create-template/create-deck.md): a recurring document type with its starter roster.

## 6. Template Selection Boundary

**Hard rule — index-derived roots only**: template discovery reads only
`templates/{styles,layouts,brands,decks}/*_index.json` and
`templates/local/{styles,layouts,brands,decks}/*_index.json` through
`template_tool.py list`. Never scan directories to build a catalog and never pass a
bare name, preset id or brand/style label as a `<root>` argument to `show`, `validate`
or `apply` (the CLI refuses bare names with `template_root_not_registered`). An
unregistered workspace requires an explicit root, including one returned by Create
Template in this chat.

**Three-way style-input classification** (single owner for every route and profile):
classify what the user said about visual style into exactly one of three cases:

1. **Vague aesthetic words (brief cues)** — aesthetic adjectives or mood phrases that
   do not equal a registered preset's exact `id` or display `name` (for example
   `"make it executive"`, `` `简洁一点` ``, `"clean and modern"`): treat them as a brief
   cue for **free design** (or Guided `free_design`), using
   [`visual-styles/_index.md`](../references/visual-styles/_index.md) as craft guidance.
   Never turn a vague phrase into a path or auto-install a preset.
2. **Explicit built-in style preset id or display name** — the user names a built-in
   style preset's exact `id` or exact display `name` (for example `"use swiss-minimal"`,
   `` `用 swiss-minimal` ``, `` `用瑞士国际主义预设` ``), or explicitly asks to use a
   built-in preset already identified in this chat:
   - Run `python3 "${SKILL_DIR}/scripts/template_tool.py" list --kind style --json`.
   - Match `entry["id"]` (or exact `entry["name"]` when the user gave the display name)
     in `entries`. When both built-in and local entries share an `id`, prefer
     `scope == "builtin"`; if several candidates still tie or the display name is
     ambiguous, ask for the exact root instead of guessing.
   - Take `entry["root"]` (an absolute index-derived root) and run the read-only
     preflight and `apply --style "<root>"` of
     [`apply-template-workspace`](./stages/apply-template-workspace.md). Never pass
     the bare id `swiss-minimal` to `apply`.
   - Installing the workspace (tokens + `style.css` motif) is how a named preset is
     honoured; copying token values or reading a prose leaf in free design is not a
     substitute for the preset's `style.css` motifs.
3. **Custom visual requirements or an explicit exact root** — bespoke colour, type or
   layout briefs that do not name a built-in preset id go to **free design** (in Guided
   `§III`, record custom prose as `custom` or `custom: <behaviour>`). A user-supplied
   exact root (or one returned by Create Template) goes straight to
   [`apply-template-workspace`](./stages/apply-template-workspace.md).

- **Timing (Quick Mode)** — decide the branch and run read-only preflight in the
  template branch; finish `apply` after `init` and before authoring the first
  section, before continuing to theme adjustments or leaf reading.
- **Timing and mode (Guided Mode)**:
  - When the user names a built-in preset id before or at Stage 1, resolve its
    `entry["root"]` from `list --kind style --json`, default Stage 1 to `templates`
    with that root in `template_roots.style`, and apply it after Stage 1 confirmation
    (before Stage 2) like any confirmed root. Never rewrite `confirm/stage1.json` later.
  - When the user first selects a built-in style preset id at Stage 2 (`visual_style`)
    while Stage 1 confirmed `free_design` and installed no `style` layer, apply the
    resolved style root **after Stage 2 confirmation and before Gate 1**, without
    `--with-skeleton` (never overwrite `content/`), and record the root in
    `design_spec.md` §II (for example `- Applied Style Root: <abs_root>`).
    `compile-lock` also records it and its actual written token paths in `spec_lock.md`
    under `## applied_layers`. If a different `style` layer is already installed and
    the user did not ask to replace it, ask before replacing it.
- **Guided Mode, Stage 1 default** — keep `free_design` as the ordinary Stage 1 default
  except for the explicit preset-id / explicit template intent above or a supplied
  exact root.
- **Composition** — apply at most one root per kind (`style`, `deck`, `brand`,
  `layout`), atomically, in the precedence `style < deck < brand < layout`.
- **Chapter-number pairing** — a `style` layer never owns `numbering` (`OWNED_TOKENS`);
  chapter numbers come from `numbering.chapter` in `theme.json` (default `"chinese"`,
  which renders `"第一章"`, or `"decimal"` for bare numerals such as `1`) or from a
  `deck` layer. Set `"decimal"` in `theme.json` when a Swiss or Arabic numeral motif
  needs numeral chapter numbers (`"第1章"` formatting is not a token value).
- **Mode is not a template** — communication `mode` ids (`modes/_index.md`) only select
  prose leaves and never resolve to a template workspace.
- **Style-parameter pairing** — triggers, exclusions and apply timing are owned by
  [`style-pairing`](./stages/style-pairing.md) §§1, 4–5. Its `style` choice accepts
  `"current"` or a built-in preset `id` resolved to `entry["root"]` through the
  index-only rule above (`template_tool.py list --kind style --json`); never pass a
  bare preset id as a workspace root.
