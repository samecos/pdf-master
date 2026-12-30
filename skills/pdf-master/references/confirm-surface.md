# Confirmation Surface and Payloads

How Guided Mode confirmation happens and what it leaves behind. The default surface
is **chat plus file receipts**: it works in every harness, survives interruption, and
lets a later session rebuild the decision from files. pdf-master does not ship a
browser confirmation page: the confirmation `surface` is `"chat"` or `"delegated"`.
The optional style-pairing workbench ([`style-pairing`](../workflows/stages/style-pairing.md))
is a pre-authoring parameter preview and selection surface, not a confirmation gate —
its files under `live_preview/pairing/` never replace `confirm/*.json` below.

## 1. Surface Decision

**Mandatory — before presenting Stage 1**: resolve the latest explicit surface
instruction for this run. The choice is sticky: once confirmation runs in chat or is
delegated, keep it for the rest of the run.

| Latest explicit instruction | Branch |
|---|---|
| The user explicitly delegates confirmation ("you decide", "no need to ask", a non-interactive harness with a written brief) | Confirm Stage 1 yourself from stated facts: carry explicit user constraints, and keep every unspecified dimension **Unrestricted**. Record `surface: "delegated"`. Present one compact summary afterwards. Do not invent locks and do not fabricate a confirmation. |
| No explicit instruction | Run both stages in chat. Stage 1 covers title, language, page format, delivery purpose, template mode and an optional `reference_doc`; Stage 2 collects only the constraints the user wants to set and leaves everything else unrestricted. |

- **Silence confirms nothing.** If the user does not answer a blocking question, stop
  at that gate. This includes a closed pairing window, a `pairing_tool.py wait` timeout
  or an unclicked AUTO profile in a preview page.
- **Workbench receipts and `PDFM1` codes pre-fill, never confirm.** A
  `live_preview/pairing/receipt.json` entry or a validated `PDFM1` selection code
  supplies candidate values only; summarize and confirm them in chat (or under explicit
  delegation) before writing `confirm/stage1.json` / `confirm/stage2.json`. Field mapping
  and apply timing are owned by [`style-pairing`](../workflows/stages/style-pairing.md) §5.
- **Stage-1 chat presentation**: draft only facts already stated in the request or the
  sources (leave unstated prose blank), then present `free_design` vs `templates`
  (defaults follow [`routing.md`](../workflows/routing.md) §6: ordinary requests
  default to `free_design`; explicit template intent, a supplied root or a
  user-named built-in style preset defaults to `templates`) plus the optional
  `reference_doc`.
- **Interruption**: if the run stops between stages, re-read the persisted receipts
  once (`confirm/stage1.json`, `confirm/stage2.json`, and `design_spec.md` if present)
  and continue from the first unconfirmed gate. Unsubmitted drafts do not count.

## 2. `confirm/stage1.json`

Write immediately after Stage 1 is confirmed.

```json
{
  "stage": "stage1",
  "surface": "chat",
  "confirmed_at": "<ISO-8601>",
  "fields": {
    "document_title": "",
    "primary_language": "zh-CN",
    "page_format": "A4",
    "delivery_purpose": "",
    "template_mode": "free_design",
    "template_roots": {"style": null, "layout": null, "brand": null, "deck": null},
    "reference_doc": ""
  },
  "restricted_fields": ["page_format"],
  "notes": ""
}
```

`primary_language` is canonical BCP-47 with a region or script subtag, such as `zh-CN` or `en-GB`; `compile-lock` rejects `und` and bare language tags such as `zh`. `template_roots`
holds exact roots from `template_tool.py list`, or `null`. Blank prose means "not
specified", never a default value in disguise.

## 3. `confirm/stage2.json`

Write after Stage 2 is confirmed. Every key under `restricted` is either a concrete
value or `null` (unrestricted).

```json
{
  "stage": "stage2",
  "surface": "chat",
  "confirmed_at": "<ISO-8601>",
  "restricted": {
    "custom_requirements": [],
    "outline_mode": null,
    "page_count": null,
    "figure_sources": null,
    "mode": null,
    "visual_style": null,
    "color": null,
    "typography": null,
    "components": null,
    "running_chrome": null,
    "page_labels": null,
    "table_of_contents": null,
    "bookmark_outline": null,
    "tagged_pdf": null
  },
  "unrestricted_fields": ["outline_mode", "page_count", "figure_sources", "mode", "visual_style"],
  "suggestions": {
    "visual_style": ["editorial", "consulting-decision", "standard"]
  },
  "notes": ""
}
```

`suggestions` are non-binding and index-grounded: at most three per open visual
dimension, each a real catalog id. Never copy a suggestion into `restricted` unless
the user adopts it.

## 4. From Receipts to the Spec

1. `design_spec.md` records the `§I` baseline from Stage 1 and, for each restricted
   Stage-2 value, the matching section; unrestricted dimensions are omitted. Map
   restricted `mode`, `visual_style` and `color` values to the canonical `§III`
   lines (`- Mode:`, `- Visual Style:`, `- Color Scheme:`) defined in
   [`strategist.md`](./strategist.md) §c (custom prose uses `custom` or `custom: ...`).
2. User prohibitions enter `## Forbidden` verbatim, tagged `(user)`.
3. `pdf_project.py compile-lock` validates and derives `spec_lock.md`.
4. If a later user instruction changes a confirmed value, update the receipt, repair
   `design_spec.md`, and recompile. A receipt and a spec must never disagree.
