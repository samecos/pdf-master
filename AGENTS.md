# AGENTS.md

Project entry point for AI agents in this repository.

**You MUST read [`skills/pdf-master/SKILL.md`](skills/pdf-master/SKILL.md) before any PDF task or repository modification.** It owns the global execution discipline and points to [`skills/pdf-master/workflows/routing.md`](skills/pdf-master/workflows/routing.md) (the sole route selector: Generate PDF with its profiles, and Create Template). After routing, the selected runtime authority owns its steps, gates and commands.

**Repository execution anchor**: resolve the absolute repository root from this file's path and retain the absolute `skills/pdf-master` directory before the first command. Paths in the documentation are repository-relative notation; expand them through those absolute roots, keep the absolute project path returned by `pdf_project.py init`, and never `cd` into the skill or a project. Keep stderr separate when parsing machine-readable stdout (never `2>&1` upstream of a JSON parser). Invoke each tool once per concrete argument set.

## Project Overview

PDF Master turns source material into a real, searchable, tagged PDF with bookmarks, a table of contents, page labels and running chrome — a draft the human can read, approve and keep editing at the source.

- **Two top-level routes, selected silently** ([`routing.md`](skills/pdf-master/workflows/routing.md)):
  - **Generate PDF**: **Quick Mode (default)** ([`quick-generate.md`](skills/pdf-master/workflows/profiles/quick-generate.md)) — one-pass authoring with unrestricted defaults, a single `quick-verify` command and a verified `--publish-draft` delivery; or **Guided Mode (opt-in)** ([`generate-pdf.md`](skills/pdf-master/workflows/generate-pdf.md)) — two-stage constraint-first confirmation, a single-source `design_spec.md`, a deterministic `spec_lock.md`, then the same authoring. Profiles: [`beautify-pdf`](skills/pdf-master/workflows/profiles/beautify-pdf.md) (1:1 text, new design), [`image-to-pdf`](skills/pdf-master/workflows/profiles/image-to-pdf.md) (reconstruct page images as real text, vision host), and the isolated source-preserving [`edit-native-pdf`](skills/pdf-master/workflows/profiles/edit-native-pdf.md) (`pdf_edit.py`, never re-renders).
  - **Create Template** ([`create-template.md`](skills/pdf-master/workflows/create-template.md)): builds reusable `style`, `layout`, `brand` or `deck` workspaces and registers them in the local library.
- **Core contracts**: the content contract in [`shared-standards.md`](skills/pdf-master/references/shared-standards.md), the authoring contract in [`executor.md`](skills/pdf-master/references/executor.md), the component vocabulary in [`components.md`](skills/pdf-master/references/components.md) (machine source: `pdf_project.py components --json`), and the tool contracts in [`scripts/README.md`](skills/pdf-master/scripts/README.md).

## Required Conventions

- **Style rules**: follow [`docs/rules/`](docs/rules/) when editing prompts under `skills/pdf-master/references/`, Python under `skills/pdf-master/scripts/`, or prose.
- **Prompt layers and ownership**: follow [`docs/rules/prompt-layers.md`](docs/rules/prompt-layers.md) and [`docs/rules/ownership.md`](docs/rules/ownership.md) (one owner per cross-file rule, listed in [`docs/rules/rule-owners.md`](docs/rules/rule-owners.md)). Craft and the minimal authoring contract live in prompts; enforced grammar and tool behaviour live in the scripts.
- **Markdown language**: follow [`docs/rules/language.md`](docs/rules/language.md) — one language per file matching its siblings; non-English text in an English file only as quoted content (trigger text, sample values, rendered labels, proper nouns), never as rule wording. Never hard-code the chat reply language.

## Compatibility Boundary

- This repository is a workflow/skill package, not an application scaffold. Do not create `.worktrees/`, CI or mandatory branches unless requested. Tests live only in `skills/pdf-master/scripts/tests/`.
- Never hand-edit generated artifacts (`build/`, `validation/`, `exports/`).
- On conflict with a generic coding skill, [`skills/pdf-master/SKILL.md`](skills/pdf-master/SKILL.md) wins inside this repository.
