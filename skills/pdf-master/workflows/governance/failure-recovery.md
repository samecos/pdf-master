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
| `quick-verify` `failed_step: dom` (overflow, contrast, type size, image resolution, unbreakable block) | Yes | Fix the owning content or token (local colour/selector repairs belong in agent-owned `theme/overrides.css` with `var(--…)` tokens; re-apply or `theme.json` token edits follow [`shared-standards.md`](../../references/shared-standards.md) §4); re-run once | No | Verify |
| Render fails: `browser_unavailable`, `pagemap_unstable`, `outline_mismatch`, `running_font_missing` | Yes | Follow the code's hint (set `PDF_MASTER_CHROMIUM`, choose a static running font, stabilise the table of contents) | Only when a credential or install is needed | Verify |
| `quick-verify` `failed_step: pdf` (blank page, missing heading text, broken link, label or safe-area violation, font not embedded) | Yes | Fix the section the code names; re-run once | No | Verify |
| Warnings only | No | Fix a warning caused by the document's own content or tokens; leave and explain a warning that is inherent | No | Verify |
| Preview unavailable | No | Continue; report that no contact sheet exists | Only if the user requires it | Verify |
| Vision host absent | No | Skip contact-sheet inspection; rely on the numeric report and say so | No | Verify |
| Live preview fails to start or is closed | No | Continue; report unavailability | Only if the user requires browser preview | `live-preview` Step 1 |
| Style pairing workbench fails to start (`pairing_start_failed`, `browser_unavailable`) or preview render fails (`pairing_render_failed`, `pairing_queue_full`, `pairing_render_timeout`) | No | Convenience surface: fall back once to L2 offline HTML or L3 chat per [`style-pairing`](../stages/style-pairing.md) §3; never block a route on a failed convenience surface | Only if user insists on browser pairing | `style-pairing` §3 |
| Style pairing `wait` exits `1` (`status: "unconfirmed"`), page is closed, or user returns without confirming | No in Quick; Guided stays at its ordinary Stage 1/2 chat gate | Apply nothing; never treat timeout, silence or an unclicked AUTO profile as confirmation. Fall back to L3 chat (or L2 code); Guided continues normal chat confirmation without unconfirmed pairing values | User answers in chat, pastes a valid `PDFM1` code, or explicitly delegates | `style-pairing` §3 (L2/L3) |
| `parse-code` exits `2` (`pairing_code_invalid`, `pairing_code_session_mismatch`, `pairing_choice_invalid`) | No | Report `error.code` and ask user to re-copy the single `PDFM1` line, or use L3; never hand-repair checksums | Re-copy code or answer in chat | `style-pairing` §3 (L2) |
| `pairing_tool.py apply` refuses (`pairing_accent_contrast`, `pairing_css_marker_invalid`, `pairing_css_unsafe`) | Only for that pairing apply (`pairing_css_marker_invalid` and `pairing_css_unsafe` are preflighted before any layer, `theme.json` or `overrides.css` write, so nothing changed; `pairing_accent_contrast` raises before `tokens.save` and `overrides.css`, though an explicit `style` layer applied earlier in the same `apply` call remains a clean `template_tool` state) | For `pairing_accent_contrast` offer `accent=preset` or another accent option and re-run `pairing_tool.py apply`; for `pairing_css_marker_invalid` have the user/agent fix duplicate, non-standalone, unmatched or misordered `pdfm:pairing` marker lines in `theme/overrides.css` and then **re-run `pairing_tool.py apply` with the same choice** | If contrast blocks a chosen colour | `style-pairing` §4 |
| Annotations submitted during generation | No | Defer until the user asks to apply them | User asks | `live-preview` Step 2 |
| `render_pdf.py --publish-draft` refuses (report missing, failing or stale; `inputs_stale`; `inputs_unverified`) | Yes | Re-run `quick-verify`; publish only a passing, current report whose inputs still match the project | No | Publish |
| `publish_failed` (`--publish-draft` commit failed, e.g. an open PDF/receipt handle on Windows) | Yes | Previous PDF and receipt were rolled back and this attempt's backup removed; close the program holding the export open and retry `--publish-draft` | Only if the user must close a program they are using | Publish |
| Figure rebuild fails after binding write (`figure_rebuild_failed`, `status: "rebuild_failed"`) | Yes | Binding was written (`binding_written: true`) but draft verification failed and nothing was published; follow receipt `recovery` — `undo` the figure to revert, or fix image size/crop and rebuild | Only if choosing between undo and fixing the image is the user's call | Figure review / Verify |
| `quick-verify` fails with `inputs_changed_during_build` | Yes | Nothing was published; re-run `quick-verify` once the project is stable | No | Verify |
| `--encrypt` or delivery protection without `PDF_MASTER_OWNER_PASSWORD` (and `PDF_MASTER_USER_PASSWORD` for `open-password`) | Yes | None; never ask for a password in chat | Set the variables in the harness environment | Publish / Delivery |
| Delivery plan draft verification fails (`delivery_verify_failed`, `watermark_font_missing`, `pagemap_unstable`) | Yes | Nothing was published and staging was removed; fix the named cause and rerun the plan | No | Verify, then Delivery |
| Delivery plan or option error (`delivery_plan_missing`, `delivery_plan_invalid`, `delivery_output_invalid`, `delivery_option_invalid`, `conflicting_options`, `unknown_permission`) | Yes | Nothing was rendered or published; correct the plan or the flags | No | Delivery |
| `confidential_delivery_rejected` | Yes | Nothing was written; select only `open-password` PDF outputs or drop `confidential` | Confirm the delivery choice if unclear | Delivery |
| `derived_output_invalid`, `batch_commit_failed` or `batch_conflict` | Yes | No batch is published; staging and any new batch directory are removed | No | Delivery |
| Inputs change while a delivery plan runs (`inputs_stale`, `inputs_changed_during_build`, `inputs_unverified`) | Yes | Nothing was published and staging was removed; rerun once the project is stable | No | Verify, then Delivery |
| Delivery review requested (`--review`, or the user asked to choose or review) | No (not published) | Show filenames, estimated sizes, searchability, password requirement and every per-watermark preview in `previews` (under `validation/delivery-preview/`); wait for explicit confirmation | Choose or confirm | Delivery |
| `review_stale` (inputs or normalized plan changed after `--review`) | Yes | Nothing was staged or published; re-run `--review` with the same `--plan` (or `--deliver`), show the fresh previews and obtain confirmation again before non-review delivery | Confirm the new review | Delivery review |
| Fresh, resumed, compacted or unknown context | Yes until rebuilt | Read `project.json`, `validation/report.json`, then `pdf_project.py next-commands`; when resuming authoring, also read `theme/theme.json` and 1–2 completed `content/` sections and follow the resume rule in [`executor.md`](../../references/executor.md) so palette, fonts and chapter motifs continue unchanged | No | The reported stage (Guided Step 6 goes to `resume-execute`) |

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
| Report `passed`, draft hash and input record match | Publish |
| Report `passed`, inputs changed since verification | `quick-verify` |
| `exports/` has a delivery receipt | Revision round |
| `exports/batches/<batch>/delivery.json` present | Delivery complete; report the batch receipt |
| `build/delivery-staging/**` present after an interrupted run | Delivery; rerun the plan (staging is never delivered and a new private directory is used) |
| Guided: `confirm/stage1.json` only | Guided Step 4 Stage 2 |
| Guided: `spec_lock.md` present | Guided Step 6 |
| `live_preview/pairing/receipt.json` present | `apply` never consumes/deletes `receipt.json` and never records an applied `event_id`, so presence alone never proves consumption or non-consumption. Verify `receipt["project"]` matches this project, summarize `confirmation_code` and `choice` to the user, and apply only after explicit user confirmation in chat (never auto-apply silently on resume). Quick Mode: once confirmed in chat, run `pairing_tool.py apply --from-receipt` and execute `content_plan` (Quick never reads `confirm/` for pairing). Guided Mode: treat the receipt strictly as candidate input at the current Stage 1/Stage 2 chat gate per [`style-pairing`](../stages/style-pairing.md) §5 — never skip a Stage gate because it exists. |
| `live_preview/pairing/lock.json` present without a receipt being consumed | Run `pairing_tool.py status "<project>" --json`; reuse a live server for this project or run `pairing_tool.py shutdown` before restarting. A `lock.json` never means confirmed. |
