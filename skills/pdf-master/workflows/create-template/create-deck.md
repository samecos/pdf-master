---
description: Create Template child for a recurring document type — numbering, labels and a starter section roster.
---

# Create Deck

> Owns what a recurring document contains and how it is numbered. A deck never decides colour, type family or page geometry.

## Input

The confirmed brief from [`create-template`](../create-template.md) Step 3 and any past documents of the same type.

## Produce

`deck.json` (`pdf-master-deck/1`):

- `id`, `name`, `summary`, `version`, `kind` (`report`, `proposal`, `whitepaper`, `manual`, `brief`), `tags`.
- `tokens.numbering`: `chapter` (`chinese`, `decimal`, `roman`, `none`), `figure`, `table`.
- `tokens.toc`: `depth`, `leader`. `tokens.outline`: `depth`, `exclude_roles`.
- `tokens.page_labels` and `tokens.running` when the type fixes them.
- `sections`: the roster in document order — `file`, `role`, `title`, `note`.

`skeleton/*.md`: one starter file per roster entry, numeric prefixes, valid frontmatter, a `role: cover` and a `role: toc` section, and `<!-- pdfm:todo ... -->` markers that tell the author what to write. The markers are a gate: the checker reports them until they are replaced.

`README.md`: 用途 / 结构 / 写作要求.

## Rules

- **Structure, not prose.** A skeleton states what a section is for; it never ships placeholder sentences that could survive into a deliverable.
- **Frontmatter only from the closed key set** (`shared-standards.md` §2.2). Body headings start at `##`.
- **The table of contents body stays empty**; the build fills it.
- **One file per section**; continuations use `break: none`.
- No colour, typography, spacing or page tokens.

## Validate and prove

`template_tool.py validate "<root>" --kind deck --json`, then apply with `--with-skeleton` to a throwaway project and run `quick-verify --no-preview`: the only errors allowed are `todo_marker_left` and `document_title_missing`. Any other error means the skeleton is malformed.
