# Artifact Ownership Specification

Every file in a project has exactly one owner. Ownership answers two questions: who
may write it, and what it is regenerated from.

## 1. Ownership Matrix

| Artifact | Owner (writer) | Read by | Regenerated from |
|---|---|---|---|
| `project.json` | `pdf_project.py` (`init`, `meta`), `template_tool.py apply` (also invoked by `pairing_tool.py apply` for the `style` layer), the agent (asset slots such as `assets.cover_image`) | every tool, the agent | — |
| `content/*.md`, `content/*.html`, `content/_partials/` | the Executor (agent) | build, checks | authored; never generated |
| `theme/theme.json` | `template_tool.py apply` (token layers), `pairing_tool.py apply` (pairing token overrides via `tokens.save`, replayed after layer apply), the agent (direct edits) | build, post-process | authored or applied layers plus confirmed pairing overrides |
| `theme/{style,deck,brand,layout}.css`, `theme/layout/*.html` | `template_tool.py apply` (including via `pairing_tool.py apply` for `style`) | build | the applied workspace |
| `theme/overrides.css`, `theme/fonts/` | the agent; `pairing_tool.py apply` writes only the marked `pdfm:pairing` block of `theme/overrides.css` (user CSS outside markers preserved, file never deleted) | build | authored |
| `theme/applied.json` | `template_tool.py apply` | `template_tool.py`, `pdf_project.py` (`theme-spec` and `compile-lock`, read-only) | — |
| `assets/figures.json` | `figure_assets.py` (the only writer; never hand-edited) | builder, `figures`, `match-figures`, preview | validated replacements and the `proposed_binding` receipts of `match-figures` |
| `assets/originals/**` | `figure_assets.py` (apply), `match-figures` (an approved selection) | builder, preview | validated replacement or candidate files; old originals stay until removed by hand |
| `live_preview/intake/**` | `preview_server.py` (upload), `figure_assets.py` (consume and delete) | preview, `figure_assets.py` | browser uploads with server-assigned names; temporary |
| `build/figures.geometry.json` | the render pipeline (measured after rendering) | builder, preview | the rendered HTML of the matching `build.html_sha256` |
| `sources/**` | `pdf_project.py import-sources`, `source_to_md.py` | the agent | the user's inputs |
| `analysis/**` (`source_index.json`, `references/`, `design_spec.as-built.md`) | tools | the agent | sources, build |
| `confirm/*.json` | the Strategist (agent) | Executor, recovery | the conversation |
| `design_spec.md` | the Strategist (agent) | `compile-lock`, Executor | confirmation receipts, sources |
| `spec_lock.md` | `pdf_project.py compile-lock` | Executor | `design_spec.md` plus read-only applied-layer state (`theme/applied.json`); never writes `theme/` |
| `build/document.html`, `build/manifest.json`, `build/tokens.css` | `build_document.py` | render, checks | `content/` + `theme/` |
| `build/raw.pdf`, `build/draft.pdf`, `build/page_map.json`, `validation/render.json` | the render pipeline | checks, preview, publish | `build/document.html` |
| `validation/report.json` | `pdf_project.py quick-verify`, `pdf_check.py` | agent, publish | build + draft, bound to the project's current inputs |
| `validation/preview/**` | `pdf_preview.py`, `quick-verify` | agent, human | the master preview of the current draft (never touched by delivery `--review`) |
| `validation/delivery-preview/**` | `render_pdf.py --plan --review` / `--deliver --review` | agent, human | isolated review preview per distinct watermark state; identical watermarks share one directory |
| `validation/delivery-review.json` | `render_pdf.py --plan --review` / `--deliver --review` | `render_pdf.py` (non-review plan delivery gate) | reviewed `input_digest` and `plan_digest` confirmation; never stores passwords |
| `validation/workflow.log` | every project-scoped tool | human, recovery | append-only |
| `exports/<slug>.pdf`, `exports/<slug>.delivery.json` | `render_pdf.py --publish-draft` | human | the verified draft and its input revision |
| `backup/<timestamp>-publish/` | publish | human | `content/`, `theme/`, `assets/` of the verified revision |
| `build/publish-staging/**` | `render_pdf.py --publish-draft` | publish | transient; removed after commit or abort |
| `build/delivery-staging/**` | `render_pdf.py --plan` / `--deliver` | delivery | transient: one verified draft and report per render digest, plus the staged batch; removed after commit or abort, never delivered |
| `exports/batches/<stamp>-<pid>/` (outputs and `delivery.json`) | `render_pdf.py --plan` / `--deliver` | human, agent | verified staged drafts and their input revision; a new run creates a new unique batch and never overwrites |
| `live_preview/annotations.jsonl`, `lock.json` | `preview_server.py`, `check_annotations.py`, `figure_assets.py` (marks an applied figure request) | agent, human, `figure_assets.py` | human input and preview figure requests |
| `live_preview/pairing/lock.json`, `receipt.json`, `events.jsonl`, `previews/**` (this subdirectory only; never `live_preview/lock.json`) | `pairing_tool.py` (`events.jsonl` append-only; `receipt.json` written on browser confirm, never a Guided `confirm/` receipt) | the agent, Executor, recovery | human preview/confirm choices and isolated sandbox renders |

## 2. Ownership Invariants

1. **Generated artifacts are never hand-edited.** Nothing under `build/`,
   `validation/` or `exports/` is edited by an agent or a human. Fix the owning source
   and regenerate.
2. **One writer per artifact.** A tool that owns an artifact is the only writer; a
   second tool may read it but must not rewrite it.
3. **The human owns intent and the publish decision.** The agent owns every
   unrestricted decision. Tools own determinism and evidence.
4. **`exports/` holds only final deliverables** (the legacy `<slug>.pdf` with its
   `<slug>.delivery.json`, or a delivery batch with its outputs and `delivery.json`).
   Drafts live in `build/`; previews live in `validation/`; originals, previews,
   backups and drafts never enter a delivery batch.
5. **One authority per rule.** Content contract: `shared-standards.md`. Editorial
   craft: `executor.md`. Procedure: the selected route. Machine grammar: the tools.
   A rule stated in two places is a rule that will drift.
6. **Source material is read-only.** `sources/` is never edited to make a document
   come out right.
7. **The audit log is append-only.** No tool truncates or rewrites
   `validation/workflow.log`.
8. **One revision per release.** The published PDF, its delivery receipt and the
   backup snapshot come from the same verified revision; every delivery batch records
   the shared source revision and each output's draft digest, settings and checks.
   Publishing and delivery refuse a report whose input record no longer matches the
   project.
9. **One binding record per figure.** `assets/figures.json` is the single figure
   binding record; `figures` and `match-figures` only read and validate it and
   return a `proposed_binding`. `build/figures.geometry.json` is a derived
   measurement of one render, tied to the HTML digest in `build/manifest.json`;
   when the digest changes the geometry is ignored rather than patched.

## 3. Regeneration Rules

| When | Regenerate | Never |
|---|---|---|
| A `content/` file changed | build → draft → report → preview → publish | patch `build/document.html` |
| A token or CSS layer changed | the same chain | edit the PDF |
| A check failed | the owning source artifact, then re-run the failed and affected steps | skip a gate because a later command tolerates the gap |
| A draft is stale relative to the report | `quick-verify` | publish anyway |
| Any input changed after verification (content, partial, theme, stylesheet, shell, font, selected asset, figure binding, metadata) | `quick-verify` | re-run a check and publish, or publish anyway |
| A delivery plan or watermark choice changed, or a batch must be rerun | `render_pdf.py --plan` into new private staging and a new batch directory | edit or overwrite an existing batch, or copy staging files into `exports/` |
| A template was re-applied | build onwards; review `theme/theme.json` | hand-merge old and new tokens |
| The project is resumed in a new session | Follow the fresh/resumed-context row of the recovery matrix in [`failure-recovery.md`](../workflows/governance/failure-recovery.md) §1 (and [`executor.md`](./executor.md) for bundle and leaf resume rules) | assume the earlier context |
