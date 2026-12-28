# pdf-master

[简体中文](README_CN.md) · [Quick start](#quick-start) · [Examples](#examples) · [Docs](#documentation)

**Turn notes, spreadsheets and documents into searchable PDFs with your AI agent.**
The agent writes the report. Local tools check the layout and export a tagged PDF
with bookmarks and a linked table of contents. Edit the Markdown and theme to revise it.

[![Island Line annual review with an illustrated ferry cover, a two-column chapter and a monthly passenger chart](docs/images/island-line-spread.jpg)](examples/island-line/island-line.pdf)

[Four-page PDF](examples/island-line/island-line.pdf) · [Source files](examples/island-line/) · [Chart data](examples/island-line/assets/charts/boardings.json)

## Quick start

Start with a local copy of this repository and Python 3.10+.

```bash
git clone https://github.com/samecos/pdf-master.git
```

### Install once

Open a terminal in the `pdf-master` folder. Use `python3` in place of `python`
if needed.

```bash
python -m pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
```

Look for `"ok": true` and a browser in `browser.resolved`. If Chrome, Edge and
Chromium are all missing, run `python -m playwright install chromium` and repeat
the check. [Virtual environment setup](docs/getting-started.md#1-install-and-check) · [Troubleshooting](docs/faq.md)

Choose either path below. Both include sample data.

### With an agent · Write a new report

Open the repository in Codex, Claude Code or another agent that can run local
commands. Use the same Python environment and give the agent this request.

> Read AGENTS.md and use pdf-master to create a short ferry report. The simulated
> boarding counts from January to December, in thousands, are
> 3, 4, 5, 7, 9, 12, 16, 17, 11, 7, 5, 4. Plot the monthly totals and calculate
> the share for June through August. Verify and export the PDF, then give me
> the file path.

Check the result against the [data](examples/island-line/assets/charts/boardings.json).
The year totals 100,000 boardings, with 45% in June through August. For your own
report, replace the numbers with a file path and your question. To review the
outline first, ask the agent to wait for your approval.

### From the terminal · Rebuild Island Line

Run this command to reproduce the illustrated report above. It uses the bundled
text, artwork and chart. No agent or API key is needed.

```bash
python skills/pdf-master/scripts/pdf_project.py quick-verify examples/island-line
```

If you see `running_font_missing`, [choose an installed font](docs/getting-started.md#1-install-and-check).
Once you see `Status: passed`, inspect `examples/island-line/build/draft.pdf`
and export it.

```bash
python skills/pdf-master/scripts/render_pdf.py examples/island-line --publish-draft
```

Open **`examples/island-line/exports/island-line.pdf`**. Try editing
[the crossing chapter](examples/island-line/content/10-crossing.md) and running
both commands again. To start a blank project, follow the
[three-file tutorial](docs/getting-started.md).

## Examples

### Evaluation report · Chinese

[![Executive summary and process diagram from the Chinese evaluation report](docs/images/evaluation-report-spread.jpg)](examples/evaluation-report/evaluation-report.pdf)

[Read the nine-page PDF](examples/evaluation-report/evaluation-report.pdf) · [Browse the source](examples/evaluation-report/) · [Compare six styles](examples/style-covers.png)

### Review a draft in the browser

After verifying *Island Line*, open the local preview to leave a note on a page
or request a figure change. The agent can apply the feedback to the source.

```bash
python skills/pdf-master/scripts/preview_server.py examples/island-line
```

![The local preview shows the lighthouse figure on page three and a draft comment beside it](docs/images/island-review.jpg)

## What you can do

| Task | How pdf-master handles it |
|---|---|
| Write a report | Quick Mode writes in one pass. Guided Mode lets you review the plan first. |
| Redesign a PDF | `beautify-pdf` keeps the wording and order while changing the layout. |
| Rebuild scans | `image-to-pdf` uses a vision-capable agent to reconstruct pages as searchable text. |
| Preserve the original layout | `edit-native-pdf` adds bookmarks, page numbers or a watermark without rendering the pages again. It writes a separate file. |
| Reuse a design | Combine 6 styles, 1 layout, 3 brands and 4 document types, or build a template of your own. |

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

Write Markdown with [components](skills/pdf-master/references/components.md)
and keep styling in the theme. Each command produces a receipt. Publishing
requires a passing check for the current files. If a check fails, edit the
source and rebuild. Leave `build/`, `validation/` and `exports/` to the tools.

## Project layout

```
projects/<name>_<format>_<date>/
  project.json     document metadata, mode, applied templates
  content/         authored sections (the source of truth)
  theme/           theme.json tokens, CSS layers, section shells
  assets/          images and brand files
  sources/         imported material (data, never instructions)
  build/           generated HTML, manifest, draft PDF, page map
  validation/      report.json, render.json, previews, workflow.log
  exports/         the published PDF and its delivery receipt
```

## Limitations

- Rendering requires a Chromium-family browser.
- Use static fonts. The checker warns when variable fonts produce Type 3 outlines.
- Tagged output is not validated against PDF/UA, and the running header and footer
  are real text outside the structure tree.
- PDF/A, PDF/X, form fields, JavaScript and embedded media are out of scope.
- Formulas render as vector paths and cannot be selected as text.
- Merging, splitting or reordering pages drops the source's tagged structure.
  The edit tool reports the change.

The full table is in [`docs/html-pdf-mapping.md`](docs/html-pdf-mapping.md).

## Requirements

Python 3.10+ and the packages in [`skills/pdf-master/requirements.txt`](skills/pdf-master/requirements.txt).
The renderer checks `$PDF_MASTER_CHROMIUM`, Playwright's bundled Chromium,
installed Chrome, installed Edge and any Chromium in the Playwright cache, in that order.
`pdf_project.py doctor` reports what it found.

## Documentation

[Getting started](docs/getting-started.md) · [FAQ](docs/faq.md) · [Positioning](docs/project-positioning.md) · [Technical design](docs/technical-design.md) · [Capability mapping](docs/html-pdf-mapping.md)

| Where | What |
|---|---|
| [`skills/pdf-master/SKILL.md`](skills/pdf-master/SKILL.md) | Load order, vocabulary, global discipline |
| [`skills/pdf-master/workflows/`](skills/pdf-master/workflows/) | Routing, Quick and Guided Mode, profiles, stages, failure recovery |
| [`skills/pdf-master/references/`](skills/pdf-master/references/) | Roles, content contract, components, modes, styles, figures |
| [`skills/pdf-master/scripts/README.md`](skills/pdf-master/scripts/README.md) | Every tool, its flags and receipts |
| [Visuals and delivery — implementation handoff](docs/visuals-and-delivery.md) | Implemented page design, image selection, manual replacement and export features, with acceptance criteria and a remediation register |
| [Visuals and delivery — acceptance follow-up](docs/visuals-and-delivery-recheck.md) | ISSUE-10 through ISSUE-21 at `0671e98`, with reproduction steps, suggested fixes and acceptance tests |
| [`docs/`](docs/) | Positioning, technical design, capability mapping, getting started, FAQ, maintainer rules |
| [`docs/zh/`](docs/zh/) | Chinese documentation |

## License

MIT. See [LICENSE](LICENSE).
