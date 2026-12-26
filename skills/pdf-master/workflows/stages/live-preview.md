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
- the preview never edits the document; changes are applied from chat.

## Step 2: Apply annotations

🚧 **GATE**: `build/draft.pdf` exists; otherwise finish the main pipeline first.

1. `python3 "${SKILL_DIR}/scripts/check_annotations.py" "<project_path>" --json` lists pending annotations (exit code 1 while any are pending).
2. For each pending annotation, edit the owning `content/` file or `theme/` token. An annotation that asks for a factual change must be checked against the sources.
3. Mark applied ids: `check_annotations.py "<project_path>" --mark-applied <id> [<id> ...]`.
4. Re-run `pdf_project.py quick-verify "<project_path>" --json`, then `render_pdf.py "<project_path>" --publish-draft --json`.
5. Confirm which annotations were applied and which were declined, with the reason.

Stop the server when the user is done: `preview_server.py "<project_path>" --shutdown`.
