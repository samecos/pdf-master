---
description: Cross-route stop/continue governance with a concrete recovery matrix and resume map for Generate PDF.
---

# Failure Recovery Governance

Global stop/continue rules across all routes and profiles plus concrete Generate PDF
handling. §2 applies everywhere; §1 and §3 apply only to Generate PDF. Owning route and
stage documents may add narrower handling but never weaken these rules.

**Hard rule**: a failed required artifact blocks the next gate. A failed convenience
surface falls back to the canonical channel and does not block the route.

---

## 1. Generate PDF Recovery Matrix

| Failure point | Blocking | Automatic recovery | User intervention | Resume entry |
|---|---:|---|---|---|
| `doctor` reports a missing dependency or browser | Yes | None; never install on your own | Install or approve installation | Route start |
| `import-sources` item `skipped` / `failed` | Only if that source is required | Read the reason; try another converter path only if the tool offers one | Supply the material in another format | Intake |
| `inspect-reference` fails | No | Continue in free design; report that the reference was not used | Only if the reference is mandatory | Intake |
| Template validation fails on apply | Yes for that template | Stop; choose another exact root or free design | Only when the choice is theirs | Template branch / Guided Step 4 Stage 1 |
| Stage 1 or Stage 2 not confirmed | Yes | None | Confirm or delegate | Guided Step 4, same stage |
| `compile-lock` reports spec problems | Yes | Repair `design_spec.md` from the retained receipts and recompile | Only if intent changes | Guided Step 4 Gate 1/2 |
| `build_document.py` fails (missing title, duplicate id, bad frontmatter, missing include) | Yes | Fix the named content file; rebuild | No | Authoring |
| `quick-verify` `failed_step: static` | Yes | Fix the owning `content/` or `theme/` file in one consolidated pass; re-run `quick-verify` once | No | Verify |
| `quick-verify` `failed_step: dom` (overflow, contrast, type size, image resolution, unbreakable block) | Yes | Fix the owning content or token; re-run once | No | Verify |
| Render fails: `browser_unavailable`, `pagemap_unstable`, `outline_mismatch`, `running_font_missing` | Yes | Follow the code's hint (set `PDF_MASTER_CHROMIUM`, choose a static running font, stabilise the table of contents) | Only when a credential or install is needed | Verify |
| `quick-verify` `failed_step: pdf` (blank page, missing heading text, broken link, label or safe-area violation, font not embedded) | Yes | Fix the section the code names; re-run once | No | Verify |
| Warnings only | No | Fix a warning caused by the document's own content or tokens; leave and explain a warning that is inherent | No | Verify |
| Preview unavailable | No | Continue; report that no contact sheet exists | Only if the user requires it | Verify |
| Vision host absent | No | Skip contact-sheet inspection; rely on the numeric report and say so | No | Verify |
| Live preview fails to start or is closed | No | Continue; report unavailability | Only if the user requires browser preview | `live-preview` Step 1 |
| Annotations submitted during generation | No | Defer until the user asks to apply them | User asks | `live-preview` Step 2 |
| `render_pdf.py --publish-draft` refuses (report missing, failing or stale) | Yes | Re-run `quick-verify`; publish only a passing, current report | No | Publish |
| `--encrypt` without `PDF_MASTER_OWNER_PASSWORD` | Yes | None; never ask for a password in chat | Set the variable in the harness environment | Publish |
| Fresh, resumed, compacted or unknown context | Yes until rebuilt | Read `project.json`, `validation/report.json`, then `pdf_project.py next-commands` | No | The reported stage |

---

## 2. Global Stop/Continue Rules

| Condition | Action |
|---|---|
| A required gate artifact is missing | Stop at that gate and name it |
| An optional stage was not requested | Do not run it as recovery |
| A convenience surface fails | Fall back to chat or continue without it |
| A derived artifact is stale | Regenerate it from its owning source |
| A required manual asset is missing | Pause and name the exact file; resume only after it exists |
| Validation or export failed | Fix the owning source, then re-run only the failed and affected steps |
| A confirmed choice cannot be honoured | Keep the requirement visible; retry only as its owning workflow allows; if still impossible, stop and request a new decision |

**Missing values**: follow only the requiredness, inference procedure or fixed default
declared by the owning schema or workflow. An active omission with no such rule stops
at the owning boundary. Do not extend a fallback by analogy to empty values, inactive
conditional fields, whole artifacts or file-format attributes.

**Forbidden — silent downgrade**: never skip a required gate because a downstream
command tolerates the gap, never change a confirmed value to keep moving, never
substitute a screenshot for real text, and never publish an unverified draft.

## 3. Resume Map

| State found in the project | Resume at |
|---|---|
| No `content/` files | Quick Mode §2 / Guided Step 2 |
| Content, no `build/manifest.json` | Authoring; run the early build gate |
| Build exists, no report | `quick-verify` |
| Report `failed` | The `failed_step` in the report |
| Report `passed`, draft hash matches | Publish |
| `exports/` has a delivery receipt | Revision round |
| Guided: `confirm/stage1.json` only | Guided Step 4 Stage 2 |
| Guided: `spec_lock.md` present | Guided Step 6 |
