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
| `PDF_MASTER_OWNER_PASSWORD` | Owner password for `--encrypt` (required), delivery plan protection (`open-password` and `owner-only`), and `pdf_edit.py encrypt` / `decrypt` |
| `PDF_MASTER_USER_PASSWORD` | User (open) password for encrypted output; optional for legacy `--encrypt` (owner-only), required with the owner password for delivery plan `open-password` protection |

Passwords are never accepted on the command line and never printed.

## Script Index

| Area | Scripts |
|---|---|
| Project lifecycle | `pdf_project.py` |
| Build and render | `build_document.py`, `render_pdf.py` |
| Quality gates and preview | `pdf_check.py`, `pdf_preview.py`, `beautify_check.py` |
| Templates | `template_tool.py` |
| Source intake | `source_to_md.py` |
| Figures | `chart_svg.py`, `formula_svg.py`, `figure_assets.py` |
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
| `next-commands <project> [--stage init\|author\|verify\|publish]` | Print read-only command examples for the stage and the input state (`inputs.state`: `current`, `stale` or `unverified`) |
| `section-context <project> <section-id>` | Print one deterministic per-section view |
| `figures <project> [--section ID]` | List figure placements, resolved bindings and planning records; never writes `assets/figures.json` |
| `match-figures <project> [--section ID] [--vision-response FILE]` | Plan, match and rank local figure candidates offline; returns a `proposed_binding` for the asset command |
| `components` | Print the component vocabulary |
| `doctor [--project P]` | Report tool, browser and font availability |

`quick-verify` receipt keys: `status` (`passed` / `failed`), `failed_step` (`static`, `dom`, `pdf` or `null`), `errors`, `warnings`, `summary`, `pdf` (`path`, `sha256`, `pages`), `preview` (`contact_sheet`, `pages_dir`, `files`), `inputs` (`schema`, `source`, `render`, `settings`, `files`; `null` until a draft was rendered), `environment`.

## Build and Render

The built-in cover shell reads `assets.cover_image` (and the optional `assets.cover_alt`) from `project.json` for an image-led cover; without it the cover is type-led. `template_tool.py apply --brand` writes those slots from a brand workspace; otherwise the agent sets them in `project.json`.

- `build_document.py <project> [--with-page-map] [--standalone]` — writes `build/document.html`, `build/manifest.json`, `build/tokens.css`. Structural errors (missing title, duplicate id, bad frontmatter, missing include) fail; content-contract issues are recorded in the manifest.
- `render_pdf.py <project> [--draft | --publish-draft] [--watermark TEXT] [--encrypt] [--permissions print,accessibility]` — the default `--draft` renders `build/draft.pdf` through the two-pass page-map pipeline and post-processes outline, page labels, running chrome, metadata and language. `--publish-draft` promotes the verified draft into `exports/` with a delivery receipt and a backup snapshot; it refuses a failing or stale report and a report whose inputs no longer match the project (`inputs_stale`, `inputs_unverified`). The deliverable and the snapshot are staged from the verified revision, checked again and only then committed, so a conflict leaves the previous release intact. Receipt keys: `inputs` (`schema`, `source`, `render`, `settings`) and `assets` (the selected assets with their SHA-256).
- `render_pdf.py <project> --plan PLAN.json [--review]` / `--deliver` — a delivery plan chooses format, protection and watermark per named output. `--deliver` without `--plan` uses the Quick default: one searchable PDF (`<slug>-read.pdf`) without a password or watermark. With a plan (even a single output) the release sequence is: validate the plan and credentials → verify one private staged draft per distinct watermark (including the unmarked choice) from the project's current revision → derive each output → encrypt selected PDFs → reopen and validate every derived file → commit a unique batch directory `exports/batches/<YYYYMMDD-HHMMSS>-<pid>/` containing the outputs and `delivery.json`. Formats sharing a watermark reuse that draft; the watermark is stamped once before rasterization. A failure on any output leaves no batch and removes `build/delivery-staging/`. Legacy calls without `--plan` / `--deliver` keep their paths, names and receipts; `--watermark` with `--publish-draft`, `--encrypt` / `--permissions` with `--draft`, and `--permissions` without `--encrypt` are rejected with `conflicting_options`.

  Plan JSON (`schema`: `pdf-master-delivery-plan/1`):

  ```json
  {
    "schema": "pdf-master-delivery-plan/1",
    "confidential": false,
    "outputs": [
      {"name": "report-read.pdf", "format": "searchable-pdf", "watermark": null},
      {"name": "report-image-locked.pdf", "format": "image-pdf", "watermark": "内部审阅", "dpi": 150,
       "protection": {"mode": "open-password", "permissions": ["print", "accessibility"]}},
      {"name": "report-pages.zip", "format": "page-images", "watermark": "内部审阅", "dpi": 150}
    ]
  }
  ```

  - `format`: `searchable-pdf` (the verified native draft; searchable, keeps outline, links and labels), `image-pdf` (each verified page rendered at the chosen dpi onto a new page of equal physical size and orientation; no hidden text layer, fonts, outline or labels), or `page-images` (ZIP of `page-001.png`, `page-002.png`, … zero-padded in page order).
  - `dpi`: `150` (default) or `300`; only for `image-pdf` and `page-images`, rejected on `searchable-pdf`.
  - `watermark`: a non-empty string or `null`; applies to every format through the verified draft.
  - `protection` (PDF formats only; rejected on `page-images`): `{"mode": "open-password" | "owner-only", "permissions": [...]}`. `permissions` defaults to `["print", "accessibility"]` and accepts `print`, `copy`, `annotate`, `modify`, `accessibility`, `form`. `open-password` requires both `PDF_MASTER_OWNER_PASSWORD` and `PDF_MASTER_USER_PASSWORD`, requires a password to open, and refuses an incomplete choice before writing any output. `owner-only` keeps the legacy behaviour: the file opens without a password, the receipt warns, and the permissions govern editing and extraction.
  - `confidential: true` is stored separately from the displayed `document.confidentiality` label; it admits only PDF outputs verified to require an open password, rejects a plain ZIP, an unprotected PDF and an owner-only PDF (`confidential_delivery_rejected`), stops when credentials are missing, and writes no batch. The receipt states that local project files remain readable.
  - `--review` verifies the drafts and returns `schema: pdf-master-delivery-review/1` with `published: false`, the `options` (name, format, searchable, password requirement, watermark, dpi, pages, estimated bytes, protection without secrets, draft digest and settings, verification, and the matching preview paths), and one entry per distinct watermark in `previews` (`watermark`, `draft_sha256`, `contact_sheet`, `pages_dir`, `pages`, `files`, `dpi`). The first variant stays under `validation/preview/`; additional variants use `validation/preview/variants/<render-digest>/`. The legacy `preview` field points to `previews[0]`. No batch is created.

  Batch receipt (`exports/batches/<batch>/delivery.json`, `schema: pdf-master-delivery-batch/1`): `published`, `batch`, `confidential`, `confidentiality_label`, `inputs`, `assets`, `files`, `estimated_bytes`, `total_bytes`, `local_project_readable`, `notice`, `environment`. Each `files[]` entry records `name`, `path`, `format`, `searchable`, `password_required`, `watermark`, `dpi`, `pages`, `sha256`, `bytes`, `estimated_bytes`, `draft`, `inputs`, `protection` (never a password) and `verification`. Derived files are validated separately from the native checks. For `searchable-pdf`, the checks include `tagged` and `lang` whenever the verified source draft has a structure tree or `/Lang`; losing the tree or changing the language fails with `derived_output_invalid`.
- A draft rendered with `--watermark` stamps one centred 45° text stamp on every page including the cover, using a static CJK-capable font; `validation/render.json` `postprocess.watermark_detail` records `angle`, `direction` (the direction vector read back from the stamp), `size`, `fitted_size`, `opacity`, `pages`, `lightened_pages` and `font`. Cover pages whose configured background has low relative luminance use a lighter, more opaque stamp; `lightened_pages` lists those physical pages. The PDF safe-area check exempts only a block whose normalized text (whitespace and hyphen-glyph variants folded), recorded rotation direction and page-centre position match that stamp; identical body text outside those constraints still reports `text_outside_margins`.

The renderer resolves a browser in this order: `PDF_MASTER_CHROMIUM`, Playwright's bundled Chromium, installed Chrome, installed Edge, any Chromium in the Playwright cache.

## Quality Gates and Preview

- `pdf_check.py <project> [--stage static|dom|pdf|all]` — static contract checks, browser-measured layout checks, and checks on the rendered PDF. Exit code 1 when any error-level issue exists. A partial-stage run writes `validation/check.json` and never overwrites the publishable `validation/report.json`; publishing requires a complete report. A complete run also requires the build and the render to carry the versioned input record and the project to still resolve to it; otherwise the report fails with `inputs_stale` or `inputs_unverified`, because a check alone cannot attach new source evidence to an old rendering.
- `pdf_preview.py <project> [--dpi 110] [--pages 1-4,9] [--pdf PATH]` — page PNGs under `validation/preview/pages/` and `validation/preview/contact_sheet.png`. The receipt lists the files that belong to the current run.
- `beautify_check.py <project> --source sources/<stem>.md` — 1:1 fidelity check for the beautify profile: heading sequence, number coverage and text volume.

Issue codes are stable identifiers; branch on `code`, not on message text. Severity is `error` (blocks publish) or `warning` (advisory). The measured layout checks are `content_overflow`, `text_clipped` and `text_overlap` (browser), `caption_text_missing` and `table_header_not_repeated` (PDF, blocking), and `figure_context_split`, `sequence_split` and `title_last_line_short` (PDF, advisory). DOM measurements use the print content-box viewport and real inline line fragments; SVG-internal text is exempt from HTML box-model overflow checks. Static authoring advisories include `duplicate_toc` (a role `toc` shell plus an additional `<!-- pdfm:toc -->` directive) and `page_label_restart` (an adjacent same-role section unexpectedly restarts the same label style at 1). Figure record and matching codes: `figures_invalid`, `figure_record_schema_invalid`, `figure_record_invalid`, `figure_id_invalid`, `figure_id_duplicate`, `figure_revision_invalid`, `figure_asset_invalid`, `figure_fit_invalid`, `figure_focus_invalid`, `figure_intent_invalid`, `figure_status_invalid`, `figure_locked_invalid`, `figure_field_invalid`, `figure_source_invalid`, `figure_plan_invalid`, `figure_history_invalid`, `figure_originals_invalid`, `duplicate_figure_id`, `figure_asset_missing` (error when locked, warning otherwise), `vision_response_invalid`, `chart_geometry_mismatch`, `chart_verify_missing`, `chart_verify_invalid`.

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
- `chart_svg.py <project> ... --verify SVG` — read-only geometry check of an existing chart SVG against `--data` (1 px tolerance; exit 1 and `chart_geometry_mismatch` on a mismatch).
- `assets/figures.json` (schema `pdf-master-figures/1`, `{"schema", "figures": [...]}`; a legacy top-level array is still read) binds one asset per figure placement: `id`, `revision`, `asset`, `fit` (`contain` / `cover`), `focus` (`[x, y]`), `intent`, `required`, `status`, `locked`, `purpose`, `alt`, `caption`, `reason`, `source`, `plan`, `history`, `originals`. A figure's id is `data-figure-id` on the `<figure>` or the stable auto id `<section-id>-fig-<ordinal>`. Only `figure_assets.py` writes the record.
- `figures` receipt keys: `ok`, `schema`, `record`, `figures` (`id`, `section`, `ordinal`, `kind`, `asset`, `alt`, `caption`, `intent`, `required`, `purpose`, `plan`, `binding`, `page`, `bounds`), `orphans`, `issues`.
- `match-figures` receipt keys: `ok`, `schema`, `offline`, `policy` (`external_search`, `generation`, `collections`, `min_effective_dpi`, `target_width_mm`), `vision` (`available`), `figures` (`figure_id`, `status`, `locked`, `recommended`, `selection`, `alternatives`, `rejected`, `vision`, `fallback`, `omission`, `reason`, `rule`, `plan`, `proposed_binding`, `stored`), `omissions`, `external_requests`, `network_calls` (`0`), `summary`. A figure's `status` is `approved`, `deferred` (vision unavailable), `needs_review`, `omitted` or `locked`. The command never writes `assets/figures.json` and never makes a network call; an approved selection is copied into `assets/originals/` so a rebuild needs no retrieval. Without `--vision-response` nothing is approved. External search and generation stay off unless `project.json` sets `figures.external_search` / `figures.generation` to `true`; `external_requests` are query or brief payloads for the host, never fetched.

### Figure assets (`figure_assets.py`)

`figure_assets.py` is the only writer of `assets/figures.json`. It replaces, crops, locks, unlocks and undoes one figure placement, writes a before/after comparison (including a side-by-side PNG), and rebuilds the whole draft through `quick-verify` after an apply.

```
python figure_assets.py <project> list [--json]
python figure_assets.py <project> show <figure> [--json]
python figure_assets.py <project> pending [--json]
python figure_assets.py <project> replace <figure> (--file PATH | --upload ID) [options] [--json]
python figure_assets.py <project> candidate <figure> --candidate ID [options] [--json]
python figure_assets.py <project> crop <figure> [options] [--json]
python figure_assets.py <project> lock|unlock <figure> [options] [--json]
python figure_assets.py <project> undo <figure> [options] [--json]
python figure_assets.py <project> request <request-id> [options] [--json]
```

Options: `--fit contain|cover`, `--focus X,Y` (0..1), `--aspect 3:2` (a ratio, a positive number or `[w,h]`; required for `cover`), `--caption`, `--alt`, `--attribution`, `--license`, `--confirm`, `--confirm-crop-loss`, `--vision-response FILE`, `--no-lock`, `--dry-run`, `--no-verify-copy`, `--output DIR`.

- `--dry-run` never alters the project: it compares before and after, verifies the proposal in a temporary copy of the project, estimates pagination and writes the comparison PNG. The read-only commands (`list`, `show`, `pending`) do not take `--dry-run`.
- A new image goes to `assets/originals/<figure-id>-<sha12>.<ext>` and the previous file stays. Every apply writes a new binding revision with a full history snapshot and is locked by default (`--no-lock` leaves it unlocked).
- Review gates: `cover` on an evidence figure needs `--confirm-crop-loss`; replacing with a different image needs a vision verdict of `match` (`--vision-response FILE`, the same shape as `match-figures`) or an explicit `--confirm`. An apply with an unresolved review returns `status: "needs_review"`, `applied: false` and writes nothing.
- `request <request-id>` applies one recorded preview figure request at most once; a replay returns `status: "already_applied"` with `applied: false`. A request whose `expected_revision` or `draft_digest` no longer matches fails with `figure_request_stale` (`details.reason` is `revision` or `draft_digest`).
- Receipt keys: `ok`, `schema`, `tool`, `figure_id`, `section`, `action`, `request_id`, `dry_run`, `applied`, `status`, `revision_before`, `revision_after`, `comparison`, `pagination`, `side_by_side`, `vision_request`, `vision_status`, `warnings`, `review_reasons`, `issues`, `proposed_binding`, `record`; a preview adds `verification`, `pages`, `overlay`, `labels`, `outline`, `page_map`; an apply adds `verification`, `pages`, `labels`, `outline`, `page_map`, `figure`, `evidence`. `list` returns `figures`, `locked_missing`, `issues`, `orphans`, `pending_requests`, `record`; `show` returns `figure`, `binding`, `alternatives`, `pending_requests`.
- Errors: `figure_action_invalid`, `figure_not_found`, `figure_source_conflict`, `figure_file_missing`, `figure_file_not_found`, `figure_upload_invalid`, `figure_upload_missing`, `figure_image_invalid`, `figure_image_unsupported`, `figure_image_too_large`, `figure_image_too_many_pixels`, `figure_fit_invalid`, `figure_focus_invalid`, `figure_aspect_invalid`, `figure_aspect_missing`, `figure_field_invalid`, `figure_candidate_missing`, `figure_candidate_not_found`, `figure_candidate_rejected`, `figure_candidate_missing_file`, `figure_not_bound`, `figure_undo_unavailable`, `figure_asset_missing`, `figure_request_not_found`, `figure_request_invalid`, `figure_request_stale`, `vision_response_invalid`, `figure_verify_failed`, `figure_rebuild_failed`.
- Preview page requests are `kind: "figure"` annotations with `request_id`, `figure_id`, `action`, `expected_revision`, `draft_digest` and the action options. Uploads pass through `POST /api/figures/upload` (loopback only, `X-Upload-Token` from `GET /api/figures`, PNG/JPEG/WebP, at most 8 MiB, 24 MP and 12000 px per side) and are stored under `live_preview/intake/` with a server-assigned `upload-<hex>.<ext>` name; a consumed upload is deleted after a successful apply.

## Source-Preserving Edits — `pdf_edit.py`

`pdf_edit.py <command> <input.pdf> [options] -o <output.pdf>` — `info`, `metadata`, `outline`, `page-numbers`, `watermark`, `merge`, `split`, `extract`, `delete`, `reorder`, `rotate`, `redact` (`--dry-run`), `encrypt`, `decrypt`, `labels`. Never re-renders content. See [`workflows/profiles/edit-native-pdf.md`](../workflows/profiles/edit-native-pdf.md).

## Optional Preview

- `preview_server.py <project> [--port 0] [--foreground] [--no-browser] [--shutdown]` — a local, 127.0.0.1-only page that shows the rendered pages and collects annotations into `live_preview/annotations.jsonl`. It never edits the document.
- `check_annotations.py <project> [--mark-applied ID ...]` — list pending annotations (exit code 1 while any are pending) and mark applied ones.

## Directory Layout

- `scripts/pdfm/` — the core library: project model, tokens, builder, browser, page map, post-processing, checks, preview, pipeline, delivery plans and batches, CLI wrapper.
- `scripts/pdfm/css/`, `scripts/pdfm/shells/`, `scripts/pdfm/data/` — base CSS, default section shells, vocabulary and page formats.
- `scripts/source_to_md/` — source conversion backends.
- `scripts/preview_server/` — static assets for the optional preview page.
- `scripts/tests/` — `unittest` suites; run with `python -m unittest discover -s scripts/tests -t scripts -v`.

## Input Binding

The builder records every input a build resolved in `build/manifest.json` under `inputs` (`schema` `pdf-master-inputs/1`): the `content/` files in build order and the `content/_partials/` they included, the effective `theme/theme.json` token set, the stylesheets and section shells that were applied (project files as project-relative paths, package files as `pdfm/...`), `theme/fonts/`, the selected asset bytes the document or a theme stylesheet references, `assets/figures.json` when present, and the rendering metadata in `project.json`. Each entry is a stable relative path plus the SHA-256 of its bytes or of its canonical JSON. Timestamps, previews, logs, unselected candidates and credentials never enter the record.

- `source` — the digest of that file list, shared by every render variant of one revision.
- `render` — the digest of `source` plus the render `settings` (currently `watermark`), so a watermarked and an unmarked draft of the same sources differ.
- `quick-verify` binds both digests to `validation/report.json` and fails with `inputs_changed_during_build` when any input changed while it ran.
- `pdf_check.py --stage all` and `render_pdf.py --publish-draft` resolve the project's current inputs and refuse a report whose record is missing (`inputs_unverified`) or no longer matches (`inputs_stale`, with the changed paths in `details.changed`).
- `next-commands` reports the same state under `inputs`.

## Troubleshooting

- `browser_unavailable` — install Chrome or Edge, run `playwright install chromium`, or set `PDF_MASTER_CHROMIUM`.
- `font_type3` warning — a variable font was used; switch the stack to a static family.
- `running_font_missing` — set `running.font` to an installed static font or place one in `theme/fonts/`.
- `pagemap_unstable` — keep table-of-contents entries one line each; the page map must stabilize in two passes.
- `draft_stale` — re-run `quick-verify` before publishing.
- `inputs_stale` — project inputs changed after the last verification; `details.changed` lists the paths. Re-run `quick-verify`.
- `inputs_unverified` — the report predates input binding or its record is inconsistent. Re-run `quick-verify`.
- `inputs_changed_during_build` — inputs changed while `quick-verify` was running; nothing was published. Re-run it.
- `watermark_font_missing` — install DengXian or Microsoft YaHei, place a static font in `theme/fonts/`, or use an ASCII watermark.
- `delivery_plan_missing` / `delivery_plan_invalid` — the plan file is absent, not JSON, has the wrong schema or unknown fields, or has no outputs.
- `delivery_output_invalid` — a duplicate or unsafe output name, or an extension that does not match the format.
- `delivery_option_invalid` — an unknown option value, or an option used at the wrong stage.
- `confidential_delivery_rejected` — a confidential batch contains a ZIP, an unprotected PDF or an owner-only PDF; only `open-password` PDFs are admitted.
- `encryption_password_missing` — a required password variable is unset; `details.missing` lists variable names, never values.
- `delivery_verify_failed` — the staged draft for one watermark failed verification; nothing was published.
- `derived_output_invalid` — a derived file failed its separate validation; no batch was published.
- `batch_commit_failed` / `batch_conflict` — the unique batch directory could not be committed; nothing was published or overwritten.
- `conflicting_options` — options from different stages were mixed; see the hint.
