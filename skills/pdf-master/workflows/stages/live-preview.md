---
description: Optional editor stage for the browser preview and for applying submitted annotations.
---

# Live Preview Stage

> The preview is optional. Chat and file receipts remain the canonical channel.

## When to Run

- **Step 1** — the user asks to preview, inspect or annotate in a browser and no preview server is running.
- **Step 2** — annotations exist and the user asks to apply them (for example "apply my annotations").

**When not to run**: a server is already running (give the URL); the user describes a change in chat (edit `content/` directly); no draft exists yet (finish the main pipeline first).

## Step 1: Start the preview

```bash
python3 "${SKILL_DIR}/scripts/preview_server.py" "<project_path>" [--no-browser] --json
```

Report the actual URL from the receipt or `live_preview/lock.json` — never an inferred port. Then tell the user, in their language, in one short message:

- the preview URL;
- they can flip pages and leave notes (page, section, kind, text); notes are saved as pending annotations;
- a selected figure also supports a staged browser upload and a `kind: "figure"` request with `request_id`, `figure_id`, `expected_revision` and `draft_digest`; the upload stays in the temporary intake and is not an arbitrary filesystem path;
- the preview never edits the document or binding record; changes are applied from chat through the owning command.

## Step 2: Apply annotations

🚧 **GATE**: `build/draft.pdf` exists; otherwise finish the main pipeline first.

1. `python3 "${SKILL_DIR}/scripts/check_annotations.py" "<project_path>" --json` lists pending annotations (exit code 1 while any are pending).
2. **Ordinary notes**: edit the owning `content/` file or `theme/` token. An annotation that asks for a factual change must be checked against the sources. Mark applied ids with `check_annotations.py "<project_path>" --mark-applied <id> [<id> ...]`.
3. **Figure requests**: inspect the current figure and comparison, then apply each request once through its owning command:

   ```bash
   python3 "${SKILL_DIR}/scripts/figure_assets.py" "<project_path>" request <request-id> \
     [--vision-response FILE | --confirm] [--confirm-crop-loss] --json
   ```

   The command validates the staged upload and the recorded preview context (`no_lock` honoured from the record unless `--no-lock` is passed, locked by default otherwise), writes the next binding revision, marks the request applied and rebuilds the whole draft. A replay returns `already_applied` without bumping the version; a changed `expected_revision` or `draft_digest` fails with `figure_request_stale` and must be reviewed again in a fresh preview. If the receipt reports `status: "rebuild_failed"` (`ok: false`, exit 1), the binding is written but the rebuild failed: follow `recovery` (`undo` or fix the image) and never treat pagination as verified. Never edit `assets/figures.json` by hand.
4. Re-run `pdf_project.py quick-verify "<project_path>" --json` after ordinary source edits, then `render_pdf.py "<project_path>" --publish-draft --json` when the current report passes. A delivery-plan request instead follows the `--plan --review` confirmation branch in the selected route.
5. Confirm which annotations and figure requests were applied and which were declined, with the reason and the before/after comparison path.

Stop the server when the user is done: `preview_server.py "<project_path>" --shutdown`.
