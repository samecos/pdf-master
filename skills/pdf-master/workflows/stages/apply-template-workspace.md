---
description: Template-input stage for installing exact, registered template roots into a project.
---

# Apply Template Workspace Stage

> Install at most one registered workspace per kind. Preflight is read-only; apply is atomic per call.

## When to Run

- **Guided Mode** after Stage 1 confirms at least one root, before Stage 2.
- **Quick Mode** when the user supplies exact root(s).
- **Never** with a bare name: an unregistered or guessed path is refused.

## Step 1: Read-only preflight

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" list --json
python3 "${SKILL_DIR}/scripts/template_tool.py" show "<root>" --kind <kind> --json
```

For each candidate root confirm: the kind matches, `ok` is true, and the summary fits the request. If a workspace is invalid, stop using it; choose another exact root or free design. Do not repair a built-in workspace.

## Step 2: Apply

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" apply "<project_path>" \
  [--style "<root>"] [--layout "<root>"] [--brand "<root>"] [--deck "<root>"] \
  [--with-skeleton] [--remove <style|layout|brand|deck> ...] [--json]
```

- At most one root per kind. Precedence is fixed (`style < deck < brand < layout`), independent of flag order and of whether layers were applied in one call or separate calls.
- Re-applying a kind replaces that kind's contribution; `--remove <kind>` removes an active layer (repeatable). User edits to keys or asset slots that no explicit layer overwrites in that call are preserved; stale layout shells and brand asset files no longer installed or referenced are removed. See `scripts/README.md` §Templates for the replay and cleanup contract.
- `--with-skeleton` copies a deck's starter sections into `content/` and never overwrites an existing file: if any target already exists in `content/`, apply exits with `skeleton_conflict` (exit 2) **before writing any file** (no partial copies, CSS, tokens or `project.json` changes). Use it only when `content/` is empty.

## Step 3: Read what was installed

Read each installed workspace's `README.md` once, and `theme/theme.json` after the apply. Note which dimensions the templates fix (for example a layout's geometry) so the Executor does not fight them, and which remain open.

## Failure

A validation failure blocks that template only. Report it, then continue with another exact root or with free design.
