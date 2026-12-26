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
  [--with-skeleton] [--json]
```

- At most one root per kind. Precedence is fixed (`style < deck < brand < layout`), independent of flag order.
- Re-applying a kind replaces that kind's contribution; keys no template touches keep manual edits.
- `--with-skeleton` copies a deck's starter sections into `content/` and never overwrites an existing file. Use it only when `content/` is empty or the user asks for a starter.

## Step 3: Read what was installed

Read each installed workspace's `README.md` once, and `theme/theme.json` after the apply. Note which dimensions the templates fix (for example a layout's geometry) so the Executor does not fight them, and which remain open.

## Failure

A validation failure blocks that template only. Report it, then continue with another exact root or with free design.
