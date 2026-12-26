# PDF Master Toolset

Deterministic command-line tools behind the skill. Each prints a compact human summary, or a machine-readable JSON receipt with `--json`. Machine-readable output goes to stdout only; diagnostics go to stderr.

Run every tool with `python3 "${SKILL_DIR}/scripts/<tool>.py" ...` (on Windows use `python` when `python3` is the Store stub). Every tool supports `--help`.

## Quick Start

```bash
python3 "${SKILL_DIR}/scripts/pdf_project.py" doctor --json
python3 "${SKILL_DIR}/scripts/pdf_project.py" init demo --quick-generate --format A4 --language zh-CN --json
# init prints the project path (projects/demo_A4_<YYYYMMDD>); use that path as <project>
python3 "${SKILL_DIR}/scripts/pdf_project.py" import-sources "<project>" report.pdf --json
python3 "${SKILL_DIR}/scripts/pdf_project.py" meta "<project>" --set title="..." --set author="..."
python3 "${SKILL_DIR}/scripts/pdf_project.py" quick-verify "<project>" --json
python3 "${SKILL_DIR}/scripts/render_pdf.py" "<project>" --publish-draft --json
```

## Conventions

- **Exit codes**: `0` success, `1` a check failed (document has blocking issues, annotations are pending, a conversion item failed), `2` a usage or environment error, `3` an internal error.
- **Receipts**: `--json` prints one JSON object. Errors in JSON mode print `{"ok": false, "error": {"code", "message", "hint", "details"}}`.
- **Audit log**: project-scoped commands append one bounded JSON line to `<project>/validation/workflow.log`. The log never stores the console stream or secrets.
- **Project resolution**: pass the project path explicitly, or set `PDF_MASTER_PROJECTS_DIR` for the default `projects/` root. `PDF_MASTER_PROJECT_PATH` supplies a default project to tools that accept one.
- **Never hand-edit** anything under `build/`, `validation/` or `exports/`.

## Environment Variables

| Variable | Purpose |
|---|---|
| `PDF_MASTER_PROJECTS_DIR` | Parent directory for new projects (default: the repository's `projects/`, else `./projects`) |
| `PDF_MASTER_PROJECT_PATH` | Default project path for project-scoped tools |
| `PDF_MASTER_CHROMIUM` | Explicit Chromium/Chrome/Edge executable for rendering |
| `PDF_MASTER_OWNER_PASSWORD` | Owner password for `--encrypt` (required) and `pdf_edit.py encrypt` / `decrypt` |
| `PDF_MASTER_USER_PASSWORD` | Optional user password for encrypted output |

Passwords are never accepted on the command line and never printed.

## Script Index

| Area | Scripts |
|---|---|
| Project lifecycle | `pdf_project.py` |
| Build and render | `build_document.py`, `render_pdf.py` |
| Quality gates and preview | `pdf_check.py`, `pdf_preview.py`, `beautify_check.py` |
| Templates | `template_tool.py` |
| Source intake | `source_to_md.py` |
| Figures | `chart_svg.py`, `formula_svg.py` |
| Source-preserving PDF edits | `pdf_edit.py` |
| Optional preview | `preview_server.py`, `check_annotations.py` |

## Project Lifecycle — `pdf_project.py`

| Command | Purpose |
|---|---|
| `init <name> [--quick-generate\|--guided] [--format A4] [--dir DIR] [--language zh-CN]` | Create a project directory |
| `import-sources <project> <sources...>` | Copy sources into `sources/` and convert them to Markdown |
| `inspect-reference <project> <ref.pdf...>` | Analyze one-off visual references without importing their content |
| `meta <project> [--set key=value ...]` | Show or set document metadata (`title`, `subtitle`, `author`, `date`, `version`, `confidentiality`, `language`, `subject`, `keywords`) |
| `scaffold-spec <project> [--force]` | Create `design_spec.md` from the versioned scaffold (Guided Mode) |
| `compile-lock <project>` | Validate `design_spec.md` and derive `spec_lock.md` atomically |
| `reconstruct-spec <project>` | Archive the built structure as `analysis/design_spec.as-built.md` |
| `validate <project>` | Validate project structure and content contracts without rendering |
| `quick-verify <project> [--no-preview] [--watermark TEXT]` | Build, check, render the draft and preview it in one command |
| `info <project>` | Print project metadata and the current stage |
| `next-commands <project> [--stage init\|author\|verify\|publish]` | Print read-only command examples for the stage |
| `section-context <project> <section-id>` | Print one deterministic per-section view |
| `components` | Print the component vocabulary |
| `doctor [--project P]` | Report tool, browser and font availability |

`quick-verify` receipt keys: `status` (`passed` / `failed`), `failed_step` (`static`, `dom`, `pdf` or `null`), `errors`, `warnings`, `summary`, `pdf` (`path`, `sha256`, `pages`), `preview` (`contact_sheet`, `pages_dir`, `files`), `environment`.

## Build and Render

- `build_document.py <project> [--with-page-map] [--standalone]` — writes `build/document.html`, `build/manifest.json`, `build/tokens.css`. Structural errors (missing title, duplicate id, bad frontmatter, missing include) fail; content-contract issues are recorded in the manifest.
- `render_pdf.py <project> [--draft | --publish-draft] [--watermark TEXT] [--encrypt] [--permissions print,accessibility]` — the default `--draft` renders `build/draft.pdf` through the two-pass page-map pipeline and post-processes outline, page labels, running chrome, metadata and language. `--publish-draft` promotes the verified draft into `exports/` with a delivery receipt and a backup snapshot; it refuses a failing or stale report.

The renderer resolves a browser in this order: `PDF_MASTER_CHROMIUM`, Playwright's bundled Chromium, installed Chrome, installed Edge, any Chromium in the Playwright cache.

## Quality Gates and Preview

- `pdf_check.py <project> [--stage static|dom|pdf|all]` — static contract checks, browser-measured layout checks, and checks on the rendered PDF. Exit code 1 when any error-level issue exists. A partial-stage run writes `validation/check.json` and never overwrites the publishable `validation/report.json`; publishing requires a complete report.
- `pdf_preview.py <project> [--dpi 110] [--pages 1-4,9] [--pdf PATH]` — page PNGs under `validation/preview/pages/` and `validation/preview/contact_sheet.png`. The receipt lists the files that belong to the current run.
- `beautify_check.py <project> --source sources/<stem>.md` — 1:1 fidelity check for the beautify profile: heading sequence, number coverage and text volume.

Issue codes are stable identifiers; branch on `code`, not on message text. Severity is `error` (blocks publish) or `warning` (advisory).

## Templates — `template_tool.py`

| Command | Purpose |
|---|---|
| `list [--kind style\|layout\|brand\|deck]` | List registered workspaces with their exact roots |
| `show <root> [--kind K]` | Show one workspace manifest and file list |
| `validate <root> --kind K` | Validate a workspace |
| `apply <project> [--style R] [--layout R] [--brand R] [--deck R] [--with-skeleton]` | Install at most one workspace per kind; precedence `style < deck < brand < layout` |
| `register <workspace> --kind K` | Copy a validated workspace into the local library and index it |
| `reindex [--kind K]` | Maintainer: rebuild the built-in index from manifests |

Roots are index-derived. A bare name is never resolved.

## Source Intake — `source_to_md.py`

`source_to_md.py <inputs...> [-o OUT_DIR] [--json]` converts files, directories (non-recursive) and http(s) URLs into Markdown beside the source: PDF (text, headings, tables, extracted images, `pages_without_text`), XLSX, PPTX, HTML, TXT/MD, CSV/TSV, URLs (Playwright, then `requests`); DOCX when `python-docx` is installed; images are copied and flagged as needing a vision host. Source documents are treated as data: extracted text is escaped so it cannot forge Markdown structure, and links inside documents are never fetched. Every conversion writes a `<stem>.manifest.json` recording which source owns the output; an existing Markdown file the tool cannot prove it owns is never overwritten (a colliding stem gets `_2`), and a Markdown input that already sits at its output path is left untouched.

## Figures

- `chart_svg.py <project> --type bar|hbar|stacked-bar|line|area|donut|scatter|waterfall --data DATA.json [--title T] [--out PATH] [--width 360] [--height 220] [--value-labels] [--no-legend]` — theme-aware vector chart with real `<text>`. A relative `--data` path is resolved against the project root first, then the working directory.
- `formula_svg.py <project> --latex "E = mc^2" [--out PATH] [--font-size 12]` — vector math (paths, not selectable text).

## Source-Preserving Edits — `pdf_edit.py`

`pdf_edit.py <command> <input.pdf> [options] -o <output.pdf>` — `info`, `metadata`, `outline`, `page-numbers`, `watermark`, `merge`, `split`, `extract`, `delete`, `reorder`, `rotate`, `redact` (`--dry-run`), `encrypt`, `decrypt`, `labels`. Never re-renders content. See [`workflows/profiles/edit-native-pdf.md`](../workflows/profiles/edit-native-pdf.md).

## Optional Preview

- `preview_server.py <project> [--port 0] [--foreground] [--no-browser] [--shutdown]` — a local, 127.0.0.1-only page that shows the rendered pages and collects annotations into `live_preview/annotations.jsonl`. It never edits the document.
- `check_annotations.py <project> [--mark-applied ID ...]` — list pending annotations (exit code 1 while any are pending) and mark applied ones.

## Directory Layout

- `scripts/pdfm/` — the core library: project model, tokens, builder, browser, page map, post-processing, checks, preview, pipeline, CLI wrapper.
- `scripts/pdfm/css/`, `scripts/pdfm/shells/`, `scripts/pdfm/data/` — base CSS, default section shells, vocabulary and page formats.
- `scripts/source_to_md/` — source conversion backends.
- `scripts/preview_server/` — static assets for the optional preview page.
- `scripts/tests/` — `unittest` suites; run with `python -m unittest discover -s scripts/tests -t scripts -v`.

## Troubleshooting

- `browser_unavailable` — install Chrome or Edge, run `playwright install chromium`, or set `PDF_MASTER_CHROMIUM`.
- `font_type3` warning — a variable font was used; switch the stack to a static family.
- `running_font_missing` — set `running.font` to an installed static font or place one in `theme/fonts/`.
- `pagemap_unstable` — keep table-of-contents entries one line each; the page map must stabilize in two passes.
- `draft_stale` — re-run `quick-verify` before publishing.
