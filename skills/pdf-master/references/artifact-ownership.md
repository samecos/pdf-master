# Artifact Ownership Specification

Every file in a project has exactly one owner. Ownership answers two questions: who
may write it, and what it is regenerated from.

## 1. Ownership Matrix

| Artifact | Owner (writer) | Read by | Regenerated from |
|---|---|---|---|
| `project.json` | `pdf_project.py` (`init`, `meta`), `template_tool.py apply` | every tool, the agent | — |
| `content/*.md`, `content/*.html`, `content/_partials/` | the Executor (agent) | build, checks | authored; never generated |
| `theme/theme.json` | `template_tool.py apply` (token layers), the agent (direct edits) | build, post-process | authored or applied layers |
| `theme/{style,deck,brand,layout}.css`, `theme/layout/*.html` | `template_tool.py apply` | build | the applied workspace |
| `theme/overrides.css`, `theme/fonts/` | the agent | build | authored |
| `theme/applied.json` | `template_tool.py apply` | `template_tool.py` | — |
| `sources/**` | `pdf_project.py import-sources`, `source_to_md.py` | the agent | the user's inputs |
| `analysis/**` (`source_index.json`, `references/`, `design_spec.as-built.md`) | tools | the agent | sources, build |
| `confirm/*.json` | the Strategist (agent) | Executor, recovery | the conversation |
| `design_spec.md` | the Strategist (agent) | `compile-lock`, Executor | confirmation receipts, sources |
| `spec_lock.md` | `pdf_project.py compile-lock` | Executor | `design_spec.md` |
| `build/document.html`, `build/manifest.json`, `build/tokens.css` | `build_document.py` | render, checks | `content/` + `theme/` |
| `build/raw.pdf`, `build/draft.pdf`, `build/page_map.json`, `validation/render.json` | the render pipeline | checks, preview, publish | `build/document.html` |
| `validation/report.json` | `pdf_project.py quick-verify`, `pdf_check.py` | agent, publish | build + draft |
| `validation/preview/**` | `pdf_preview.py`, `quick-verify` | agent, human | `build/draft.pdf` |
| `validation/workflow.log` | every project-scoped tool | human, recovery | append-only |
| `exports/<slug>.pdf`, `exports/<slug>.delivery.json` | `render_pdf.py --publish-draft` | human | the verified draft |
| `backup/<timestamp>/` | publish | human | `content/`, `theme/`, `assets/` |
| `live_preview/annotations.jsonl`, `lock.json` | `preview_server.py`, `check_annotations.py` | agent, human | human input |

## 2. Ownership Invariants

1. **Generated artifacts are never hand-edited.** Nothing under `build/`,
   `validation/` or `exports/` is edited by an agent or a human. Fix the owning source
   and regenerate.
2. **One writer per artifact.** A tool that owns an artifact is the only writer; a
   second tool may read it but must not rewrite it.
3. **The human owns intent and the publish decision.** The agent owns every
   unrestricted decision. Tools own determinism and evidence.
4. **`exports/` holds only final deliverables** (the PDF and its delivery receipt).
   Drafts live in `build/`; previews live in `validation/`.
5. **One authority per rule.** Content contract: `shared-standards.md`. Editorial
   craft: `executor.md`. Procedure: the selected route. Machine grammar: the tools.
   A rule stated in two places is a rule that will drift.
6. **Source material is read-only.** `sources/` is never edited to make a document
   come out right.
7. **The audit log is append-only.** No tool truncates or rewrites
   `validation/workflow.log`.

## 3. Regeneration Rules

| When | Regenerate | Never |
|---|---|---|
| A `content/` file changed | build → draft → report → preview → publish | patch `build/document.html` |
| A token or CSS layer changed | the same chain | edit the PDF |
| A check failed | the owning source artifact, then re-run the failed and affected steps | skip a gate because a later command tolerates the gap |
| A draft is stale relative to the report | `quick-verify` | publish anyway |
| A template was re-applied | build onwards; review `theme/theme.json` | hand-merge old and new tokens |
| The project is resumed in a new session | read `project.json`, `validation/report.json`, `next-commands` | assume the earlier context |
