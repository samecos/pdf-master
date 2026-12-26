---
description: Top-level route for building a reusable style, layout, brand or deck workspace and registering it in the local library.
---

# Create Template Workflow

> Build a workspace that future documents reuse. A template is a set of **rules that travel**, not a document. Raw PDFs and finished documents never enter Generate as a template: use Generate PDF with `inspect-reference` for a one-off reference, `edit-native-pdf` when visible pages must stay intact, and this route for recurring reuse.

## Child Workflow Dispatch

Create Template owns intake, confirmation, validation and registration, and dispatches exactly one child based on **what rules should travel**:

| The user needs | Child | Rules that travel |
|---|---|---|
| Identity only (colours, fonts, logo, legal line) | [`create-brand`](./create-template/create-brand.md) | Identity truth; no roster, no geometry |
| A reusable visual direction | [`create-style`](./create-template/create-style.md) | Tokens and component styling; no identity, no geometry |
| Page geometry and section shells | [`create-layout`](./create-template/create-layout.md) | Format, margins, shells; brand-neutral |
| A recurring document type | [`create-deck`](./create-template/create-deck.md) | Numbering, labels, starter roster; no colour or type |

If the request needs two kinds ("our brand, and our proposal structure"), build two workspaces in sequence, each through its own child, and compose them later with `template_tool.py apply`.

## Step 1: Reference Bundle Intake & Analysis

Accept any mix of: existing PDFs (brand guides, past documents), HTML/CSS exports, images (screenshots, logos), text or Markdown briefs, URLs, brand asset folders, or nothing at all. References are inputs to analysis; **never edit them in place**.

### 1A. PDF references (single or multiple)

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" init <template_name> --guided --json
python3 "${SKILL_DIR}/scripts/pdf_project.py" inspect-reference "<project_path>" <ref1.pdf> [ref2.pdf ...] --json
```

For each reference read `analysis/references/<slug>/summary.json` (page size, margins, fonts, dominant colours) and look at `preview/contact_sheet.png` on a vision host. Extract **norms**, not content: geometry, type pairing and scale, colour roles, surface treatment, chrome, page rhythm.

### 1B. Existing HTML or CSS

Read the files once. Map literal values to token roles; note which selectors correspond to vocabulary components. CSS that cannot be expressed with tokens and registered classes is a sign the vocabulary is missing a component — record it as a gap, do not add the class.

### 1C. Image and visual references

Read each image on a vision host. Record what is observable (polarity, type voice, rule weight, motif). Do not infer a font name from a picture; record "serif display, heavy" and let the child choose a static family.

### 1D. Text, documents, websites and asset folders

Read the brief once. A brand asset folder contributes logo files and an explicit palette. A website contributes identity and tone, not layout.

### 1E. No reference material

Proceed from the user's description; the child workflows state what they will assume.

## Step 2: Fact-Based Brief Proposal

Write a short brief with three parts:

1. **Observed facts** — what the references show, each tied to its source.
2. **Proposed rules** — the rules that should travel, grouped by kind, each marked `observed`, `stated by the user`, or `proposed`.
3. **Open questions** — at most three, only where a wrong guess would be expensive.

Never present an invented palette or font as if it were observed.

## Step 3: User Confirmation Gate

⛔ **BLOCKING.** Present the brief and wait. The user confirms, corrects or drops rules. A delegated confirmation ("build it from the references") lets you proceed with `observed` rules and label every `proposed` rule in the workspace README.

## Step 4: Preflight Output + Invoke the Selected Child

Create the workspace in a staging directory outside the library, for example `<project_path>/analysis/template_staging/<id>/` (id: lowercase letters, digits, hyphens), and run the selected child. The child owns the manifest, files and README. Step 6 registers the staged workspace into the local library.

## Step 5: Validate Template Assets

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" validate "<root>" --kind <kind> --json
```

Fix every reported problem. Validation checks the manifest, token validity, CSS hygiene (no hex colours, no `@import`, no network references), shell rendering (exactly one `<h1>`) and skeleton frontmatter.

### Step 5.1: Prototype Review Round

Prove the workspace on a throwaway project before registering it:

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" init <id>-proof --dir <temp_dir> --json
python3 "${SKILL_DIR}/scripts/template_tool.py" apply "<proof_project>" --<kind> "<root>" [--with-skeleton] --json
# author a short representative document, then:
python3 "${SKILL_DIR}/scripts/pdf_project.py" quick-verify "<proof_project>" --json
```

Inspect the contact sheet on a vision host. A template that cannot produce a passing document is not ready.

## Step 6: Register in the Local Library

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" register "<root>" --kind <kind> --json
```

This copies the validated workspace into `templates/local/<kinds>/<id>/` and adds its index entry. Built-in indexes are maintainer-only.

## Step 7: Output Confirmation

Report: kind, id, exact root, the rules that travel, the files included, validation result, and the one-line command that applies it. The root is what the user (or a later session) passes to `template_tool.py apply`; a bare id is never resolved.

## Files Included

- `<kind>.json` manifest
- `<kind>.css` when the workspace styles components
- `README.md` (identity, when to use, do, do not)
- `roster/*.html` (layout), `assets/*` (brand), `skeleton/*.md` (deck)

## Notes

- Never write into `templates/{styles,layouts,brands,decks}/` (built-in); local workspaces live under `templates/local/`.
- Never register a workspace that fails validation.
- A workspace that only works for one document is a document, not a template.
