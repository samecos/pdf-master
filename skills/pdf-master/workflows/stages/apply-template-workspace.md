---
description: Template-input stage for installing exact, registered template roots into a project.
---

# Apply Template Workspace Stage

> Install at most one registered workspace per kind. Preflight is read-only; apply is atomic per call.

## When to Run

Selection of what to install is owned by [`routing.md`](../routing.md) §6.

- **Guided Mode** after Stage 1 confirms at least one root, before Stage 2; or after Stage 2 confirms a built-in style preset id that Stage 1 did not install, before Gate 1 (per `routing.md` §6).
- **Quick Mode** after `init` and before authoring sections, when the user supplies exact root(s) or explicitly names a built-in style preset id (resolved per `routing.md` §6).
- **Always pass an exact absolute root** — `entry["root"]` from `template_tool.py list`, never a bare id or label as `<root>` (preset-id to root resolution also follows `routing.md` §6).
- **With an adopted style pairing** — layer-apply/re-apply ordering with a confirmed/adopted pairing `choice` is owned by [`style-pairing`](./style-pairing.md) §4 ("Ordering rules with template layers"); follow that ordering instead of running a separate `--style` apply for a preset `pairing_tool.py apply` already installs.

## Step 1: Read-only preflight

```bash
python3 "${SKILL_DIR}/scripts/template_tool.py" list --json
python3 "${SKILL_DIR}/scripts/template_tool.py" show "<root>" --kind <kind> --json
```

When resolving a user-named built-in preset id, take `entry["root"]` from this `list` receipt (matching `id`, preferring `scope == "builtin"`) as specified in `routing.md` §6.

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

Read each installed workspace's `README.md` once, and `theme/theme.json` after the apply. Note which dimensions the templates fix (for example a layout's geometry) so the Executor does not fight them, and which remain open. In Guided Mode, `compile-lock` derives the machine `## applied_layers` section of `spec_lock.md` from each layer's actual written token paths and installed files (contract in `scripts/README.md`).

## Failure

A validation failure blocks that template only. Report it, then continue with another exact root or with free design.
