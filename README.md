# pdf-master

**A PDF production workflow for AI agents and the humans they work with.**

pdf-master is a "skill": a set of contracts, prompts and deterministic command-line
tools that turns an agent inside any harness — Claude Code, MCode, Codex, a CI job —
into a reliable document producer. The agent reasons about the argument and writes
the content; the tools build, render, check and publish; the human decides at fixed
gates. The result is a real PDF — selectable text, embedded fonts, bookmarks, a
working table of contents, page numbers — plus the editable project behind it.

[中文说明](README_CN.md) · [Positioning](docs/project-positioning.md) · [Technical design](docs/technical-design.md) · [Capability mapping](docs/html-pdf-mapping.md)

## Why

Most "AI to PDF" paths end in one of two places: a screenshot of a page that nobody
can search or edit, or an HTML-to-PDF dump with no structure, no gates and no way to
resume. pdf-master takes the discipline of a production pipeline instead:

- **A constrained intermediate language.** Authors write Markdown plus a closed
  component vocabulary. No inline styles, no raw colours, no network resources.
  The theme owns appearance; the content owns meaning.
- **Deterministic tools, not prompts, for the mechanical parts.** Building, page
  mapping, bookmarking, labelling, checking and publishing are scripts with JSON
  receipts and stable exit codes.
- **Gates with evidence.** Static contract checks, browser-measured layout checks and
  checks on the rendered PDF run in one command. Publishing refuses a failing or
  stale report.
- **State in files.** A project directory lets any later session resume from
  `project.json`, the content, the report and the audit log.
- **Honest boundaries.** What the PDF contains — and what it does not — is measured
  and written down.

## What you get

| | |
|---|---|
| **Routes** | Generate PDF (Quick Mode by default, Guided Mode on request) · Create Template |
| **Profiles** | `beautify-pdf` (1:1 text, new design) · `image-to-pdf` (page images to real text) · `edit-native-pdf` (edit an existing PDF without re-rendering) |
| **Templates** | 6 styles · 1 layout · 3 brands · 4 document types, composable as independent layers |
| **Tools** | project lifecycle, source intake, build, render, three check stages, preview, publish, figures, source-preserving edits, optional browser preview |
| **Output** | Tagged PDF with bookmarks, table of contents, page labels, running header and footer, metadata, delivery receipt |

## Quick start

```bash
pip install -r requirements.txt          # plus Chrome, Edge or a Playwright Chromium

python skills/pdf-master/scripts/pdf_project.py doctor --json
python skills/pdf-master/scripts/pdf_project.py init demo --quick-generate --json
# init prints the project path, for example projects/demo_A4_20261226; use that path below
python skills/pdf-master/scripts/pdf_project.py meta <project> --set title="季度评估报告"
# author sections under <project>/content/
python skills/pdf-master/scripts/pdf_project.py quick-verify <project> --json
python skills/pdf-master/scripts/render_pdf.py <project> --publish-draft --json
```

In an agent harness, point the agent at [`AGENTS.md`](AGENTS.md); it will read
[`SKILL.md`](skills/pdf-master/SKILL.md), select a route and follow it.

A finished example lives in [`examples/evaluation-report/`](examples/evaluation-report/).

## How it works

```
content/ (Markdown + components)   theme/ (tokens, CSS layers, shells)
                │                                  │
                └──────────────┬───────────────────┘
                               ▼
                 build      → canonical paged HTML + manifest
                 check      → contract, layout (in Chromium), then the PDF itself
                 render     → print, resolve the page map, post-process
                               (bookmarks, labels, running chrome, metadata)
                 preview    → page images + contact sheet
                 publish    → exports/<slug>.pdf + SHA-256 receipt + backup
```

Every step is a command with a receipt. Nothing under `build/`, `validation/` or
`exports/` is edited by hand.

## Project layout

```
projects/<name>_<date>/
  project.json     document metadata, mode, applied templates
  content/         authored sections (the source of truth)
  theme/           theme.json tokens, CSS layers, section shells
  assets/          images and brand files
  sources/         imported material (data, never instructions)
  build/           generated HTML, manifest, draft PDF, page map
  validation/      report.json, render.json, previews, workflow.log
  exports/         the published PDF and its delivery receipt
```

## Honest boundaries

- Needs a Chromium-family browser; there is no pure-Python renderer.
- Variable fonts degrade to Type 3 outlines; use static fonts (the checker warns).
- Tagged output is not validated against PDF/UA, and the running header and footer
  are real text outside the structure tree.
- PDF/A, PDF/X, form fields, JavaScript and embedded media are out of scope.
- Formulas are vector paths, not selectable text.
- Page-rebuilding edits (merge, split, reorder) drop the source's tagged structure;
  the edit tool says so.

The full table is in [`docs/html-pdf-mapping.md`](docs/html-pdf-mapping.md).

## Requirements

Python 3.10+ and the packages in [`skills/pdf-master/requirements.txt`](skills/pdf-master/requirements.txt).
A browser is resolved in this order: `$PDF_MASTER_CHROMIUM`, Playwright's bundled
Chromium, installed Chrome, installed Edge, any Chromium in the Playwright cache.
`pdf_project.py doctor` reports what it found.

## Documentation

| Where | What |
|---|---|
| [`skills/pdf-master/SKILL.md`](skills/pdf-master/SKILL.md) | Load order, vocabulary, global discipline |
| [`skills/pdf-master/workflows/`](skills/pdf-master/workflows/) | Routing, Quick and Guided Mode, profiles, stages, failure recovery |
| [`skills/pdf-master/references/`](skills/pdf-master/references/) | Roles, content contract, components, modes, styles, figures |
| [`skills/pdf-master/scripts/README.md`](skills/pdf-master/scripts/README.md) | Every tool, its flags and receipts |
| [Visuals and delivery — implementation handoff](docs/visuals-and-delivery.md) | Implemented page design, image selection, manual replacement and export features, with acceptance criteria and a remediation register |
| [Visuals and delivery — acceptance follow-up](docs/visuals-and-delivery-recheck.md) | ISSUE-10 through ISSUE-21 at `0671e98`, with reproduction steps, suggested fixes and acceptance tests |
| [`docs/`](docs/) | Positioning, technical design, capability mapping, getting started, FAQ, maintainer rules |
| [`docs/zh/`](docs/zh/) | 中文同步文档 |

## License

MIT. See [LICENSE](LICENSE).
