# pdf-master

[简体中文](README_CN.md) · [Quick start](#quick-start) · [Agent setup](#agent-harness-guide) · [Examples](#examples) · [Docs](#documentation)

**Turn notes, spreadsheets and documents into searchable PDFs with your AI agent.**
The agent writes the report. Local tools check the layout and export a tagged PDF
with bookmarks and a linked table of contents. Edit the Markdown and theme to revise it.

[![Island Line annual review with an illustrated ferry cover, a two-column chapter and a monthly passenger chart](docs/images/island-line-spread.jpg)](examples/island-line/island-line.pdf)

[Four-page PDF](examples/island-line/island-line.pdf) · [Source files](examples/island-line/) · [Chart data](examples/island-line/assets/charts/boardings.json)

## Quick start

### Let your AI agent install it (Recommended)

Open **Claude Code**, **Codex**, **OpenCode**, **Cursor** or another agent harness
that can run terminal commands. Copy and paste the prompt below so the agent installs
`pdf-master` as a skill, sets up Python dependencies and verifies the browser for you:

```text
Install pdf-master so it works as a skill in this agent harness:
1. Check if we are already inside a pdf-master checkout (containing skills/pdf-master/SKILL.md). If not, clone https://github.com/samecos/pdf-master.git into a clean local directory (or update an existing clone).
2. Install skills/pdf-master (preserving SKILL.md, scripts/, workflows/, references/, templates/, and requirements.txt) into the skill directory used by the current harness (for example ~/.claude/skills/pdf-master, ~/.codex/skills/pdf-master, ~/.config/opencode/skills/pdf-master, ~/.agents/skills/pdf-master, or the project-local equivalent), using a copy or symlink as appropriate.
3. Ensure Python 3.10+ is available (use `python` on Windows if `python3` is unavailable or hits the Store stub). Install dependencies from skills/pdf-master/requirements.txt (using an isolated virtual environment under the skill or repo if system pip is externally managed, and record which Python executable to use).
4. Run `<PYTHON> "<SKILL_DIR>/scripts/pdf_project.py" doctor --json`.
5. If `"ok"` is false or `browser.resolved` is null, run `<PYTHON> -m playwright install chromium` and re-run `doctor --json` until `"ok": true`.
6. Report the installed SKILL_DIR path, the exact Python executable path, the resolved browser, and the available fonts in `fonts.installed_static_families`.
```

### Manual install (Terminal)

Start with a local copy of this repository and Python 3.10+.

```bash
git clone https://github.com/samecos/pdf-master.git
```

Open a terminal in the `pdf-master` folder. Use `python3` in place of `python`
if needed.

```bash
python -m pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
```

Look for `"ok": true` and a browser in `browser.resolved`. If Chrome, Edge and
Chromium are all missing, run `python -m playwright install chromium` and repeat
the check. [Virtual environment setup](docs/getting-started.md#1-install-and-check) · [Troubleshooting](docs/faq.md)

Choose either path below to test your setup. Both include sample data.

### With an agent · Write a new report

In any project folder (once the skill is installed) or inside the cloned
`pdf-master` repository, send the agent this request. Make sure it uses the Python
environment verified by `doctor`.

> Use pdf-master (read AGENTS.md if inside the repo, or SKILL.md from the installed
> skill) to create a short ferry report. The simulated boarding counts from January
> to December, in thousands, are 3, 4, 5, 7, 9, 12, 16, 17, 11, 7, 5, 4. Plot the
> monthly totals and calculate the share for June through August. Verify and export
> the PDF, then give me the file path.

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

## Agent harness guide

`pdf-master` works across agent harnesses (Claude Code, Codex, OpenCode, Cursor,
Windsurf, CI runners) without changing project code:

- **Skill mode vs. repository mode** — When `skills/pdf-master` is installed into
  your harness's skills directory, the agent reads `SKILL.md` and resolves all
  scripts and templates from that `SKILL_DIR` in **any** working folder; new
  projects default to `./projects/` in your workspace (or `$PDF_MASTER_PROJECTS_DIR`).
  When opened inside a cloned `pdf-master` repository, `AGENTS.md` (and `CLAUDE.md`)
  points to `skills/pdf-master/SKILL.md` and projects go under `<repo>/projects/`.
- **Common skill paths** — Harnesses typically discover skills under
  `~/.claude/skills/pdf-master` (Claude Code), `~/.codex/skills/pdf-master` (Codex),
  `~/.config/opencode/skills/pdf-master` (OpenCode), or project-local
  `.claude/skills/pdf-master` / `.agents/skills/pdf-master`.
- **Host capabilities** — Vision-capable hosts inspect `validation/` contact sheets
  and page PNGs; text-only hosts rely on the numeric verification receipt. In
  non-interactive runs, state `"you decide"` or `"no need to ask"` so the agent
  records delegated confirmation instead of waiting at a gate.
- **Credentials** — When encrypting or decrypting a PDF, supply
  `PDF_MASTER_OWNER_PASSWORD` (and `PDF_MASTER_USER_PASSWORD` if needed) via the
  harness environment, never in chat.

Example requests once installed:

- **Guided review first**: *"Use pdf-master in guided mode to build a proposal from `notes.md`; wait for my approval on the outline and design spec."*
- **Beautify an existing PDF**: *"Use pdf-master to beautify `report.pdf` in editorial style while keeping the original wording."*
- **Add bookmarks or watermark without re-rendering**: *"Use pdf-master to add page numbers and a `CONFIDENTIAL` watermark to `draft.pdf` and save a new copy."*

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
