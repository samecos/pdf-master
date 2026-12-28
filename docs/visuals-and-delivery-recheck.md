# PDF Master acceptance follow-up for `0671e98`

> **Remediation status (working tree over `0671e98`):** all 12 items (ISSUE-10 through ISSUE-21) are fixed and covered by new regression tests. See [Remediation closure](#remediation-closure) below. The changes are kept in the working tree and are not committed.

**12 open items.** Keep human review during the pilot. Prioritize the four P0 cases before unattended delivery. The [first nine items](zh/visuals-and-delivery-issues.md) retain their original remediation history. These new findings are based on the [implementation handoff](visuals-and-delivery.md) and separate tests of commit `0671e98`. They describe proposed fixes and acceptance tests. The [tool reference](../skills/pdf-master/scripts/README.md) documents current behavior.

**Verified baseline.** On Windows with Python 3.11.9, Chrome, Playwright 1.63.0 and PyMuPDF 1.27.2.3, all 217 tests passed in 84.011 s. The 16-page copy passed with one long watermark per page and separate previews for both variants. The nine-page sample produced searchable and watermarked PDFs, a password-protected image PDF and a PNG ZIP. At 150 dpi the page pixels matched. The 300 dpi protected PDF had no text layer and accepted only the correct test password. These successes do not exercise every failure below.

## Open work

The first four rows correspond to the four priority cases in the review. Each row links to a reproduction, a suggested change and a test for closing the item. Source line numbers refer to `0671e98`.

| ID | Priority | Area | Open issue |
|---|---|---|---|
| [ISSUE-10](#issue-10-failed-publication-replaces-the-previous-pdf) | P0 | Publishing | Failed publication replaces the previous PDF |
| [ISSUE-11](#issue-11-a-late-preview-can-replace-the-wrong-figure) | P0 | Preview UI | A late preview can replace the wrong figure |
| [ISSUE-12](#issue-12-contradictory-facts-and-stale-visual-reviews-can-pass) | P0 | Figure matching | Contradictory facts and stale visual reviews can pass |
| [ISSUE-13](#issue-13-publication-can-include-edits-made-after-review) | P0 | Delivery review | Publication can include edits made after review |
| [ISSUE-14](#issue-14-a-failed-rebuild-reports-verified-pagination) | P1 | Figure rebuild | A failed rebuild reports verified pagination |
| [ISSUE-15](#issue-15-the-first-replacement-cannot-be-undone) | P1 | Figure history | The first replacement cannot be undone |
| [ISSUE-16](#issue-16-the-request-drops-the-no-lock-setting) | P1 | Preview requests | The request drops the no-lock setting |
| [ISSUE-17](#issue-17-mixing-two-protection-modes-aborts-the-batch) | P1 | PDF protection | Mixing two protection modes aborts the batch |
| [ISSUE-18](#issue-18-the-first-variant-overwrites-the-master-preview) | P1 | Review previews | The first variant overwrites the master preview |
| [ISSUE-19](#issue-19-the-example-bars-distort-the-stated-values) | P1 | Sample chart | The example bars distort the stated values |
| [ISSUE-20](#issue-20-four-empty-boxes-hide-the-process-steps) | P2 | Sample figures | Four empty boxes hide the process steps |
| [ISSUE-21](#issue-21-two-cover-styles-break-a-word-across-lines) | P2 | Cover layout | Two cover styles break a word across lines |

## P0 · Prevent incorrect releases and figure choices

### ISSUE-10 Failed publication replaces the previous PDF

[`pipeline.py:615-621`](../skills/pdf-master/scripts/pdfm/pipeline.py#L615-L621)

**Reproduction and result** Publish a verified draft with `render_pdf.py P --publish-draft`. Edit the summary and verify again. On Windows, keep `exports/demo.delivery.json` open for reading while repeating the publish command. It exited 3 with `WinError 5`. The receipt still referred to `71d84663bc69`, but the PDF matched the new draft `7aa9c0b47b82`. Two backups remained. These are SHA-256 prefixes from one run.

**Suggested fix** Treat the PDF, backup and receipt as one release. Keep the previous version recoverable until all moves succeed. On failure restore it and remove only the uncommitted backup.

**Acceptance test** Force backup and receipt failures separately. Each must return failure, leave the last PDF and receipt byte-identical and preserve the previous backup set. Release the handle and retry. The PDF and receipt must agree and exactly one backup must be added.

### ISSUE-11 A late preview can replace the wrong figure

[`app.js:511-572`](../skills/pdf-master/scripts/preview_server/static/app.js#L511-L572)

**Reproduction and result** Use the two placements described below. Select `two`, upload `examples/style-covers.png`, enter `second only race` and preview with pagination enabled. Switch to `one` before the response arrives. Record the request when the button reactivates and apply it. Chrome sent a preview for `two`, then recorded `one` with the same upload and caption. Only `one` changed on disk.

**Suggested fix** Snapshot the target, revision, draft digest, upload and options when preview starts. Invalidate old responses on edits or selection changes. Verify that the recorded target and payload match that snapshot on both client and server.

**Acceptance test** Delay the first response or return two requests out of order. Neither can enable recording for a different target. A fresh preview for `two` changes only `two`. Replaying the same request creates no new revision.

### ISSUE-12 Contradictory facts and stale visual reviews can pass

[`figure_match.py:169-184`](../skills/pdf-master/scripts/pdfm/figure_match.py#L169-L184) · [`figure_match.py:225-245`](../skills/pdf-master/scripts/pdfm/figure_match.py#L225-L245) · [`figure_match.py:501-508`](../skills/pdf-master/scripts/pdfm/figure_match.py#L501-L508) · [`figure_match.py:557-574`](../skills/pdf-master/scripts/pdfm/figure_match.py#L557-L574) · [`figure_match.py:764-771`](../skills/pdf-master/scripts/pdfm/figure_match.py#L764-L771)

**Reproduction and result** Start with the first case in [choices.json](../skills/pdf-master/scripts/tests/fixtures/figures/choices.json). Require `router-v3`, rear view and two ports. Test one candidate at a time. Update the model, evidence and caption together. Return `match` from a mock vision provider with the actual candidate evidence in `visible`. The three combinations `v30/2`, `v3/20` and `v30/20` were all approved. In a separate test, keep the correct candidate and its response, then change the claim from ports beside the power inlet to ports on the opposite side. The request ID stayed the same and the old response approved the new claim.

**Suggested fix** Compare normalized model IDs exactly and parse counts numerically. Explicit conflicts take precedence over a positive verdict. Bind the response to the placement, image digest, claim, required details, exclusions and actual crop. A placement ID alone cannot establish freshness.

**Acceptance test** With consistent evidence `v3/2` passes. `v2/2` and the three conflicting cases must never be approved automatically. Change only the claim or crop and supply only the old response. Require a fresh check or human review. Retain the no-vision fallback. The 25 offline cases contain 51 candidate records. They do not measure live model accuracy.

### ISSUE-13 Publication can include edits made after review

[`delivery.py:786-858`](../skills/pdf-master/scripts/pdfm/delivery.py#L786-L858) · [`quick-generate.md:90`](../skills/pdf-master/workflows/profiles/quick-generate.md#L90)

**Reproduction and result** Review `review.json` using the commands below. Append `审阅以后新增且尚未确认的测试句。` to `content/02-executive-summary.md` before publication. The plan stayed unchanged. The source digest changed from `e610f683` to `71b417d2`. The batch succeeded and page 3 of `read.pdf` contained the new sentence.

**Suggested fix** For requested review, bind confirmation to the reviewed input digest and normalized plan, including filenames, output formats, watermarks, resolution and protection settings. Compare both at publication. Keep credentials out of review records. Preserve direct delivery when no review was requested.

**Acceptance test** Change content, an image or an output option independently after review. Each must require fresh review without creating a batch. With unchanged inputs and plan, confirmation publishes exactly the reviewed outputs.

## P1 · Fix replacement, delivery and chart errors

### ISSUE-14 A failed rebuild reports verified pagination

[`figure_assets.py:1370-1407`](../skills/pdf-master/scripts/figure_assets.py#L1370-L1407)

**Reproduction and result** Replace `sec-10-fig-1` with a 700 × 4500 px PNG and confirm. The 3415 px block triggered `unbreakable_too_tall`. The binding was saved. `verification.ok` was false and `verification.pdf` was null, but the command exited 0 with `ok: true`, `status: applied`, `pagination.verified: true` and an apparent 9 → 9 pages. This test did not publish the invalid draft.

**Suggested fix** Report binding persistence and rebuild success separately. Derive page changes only from a verified new draft. Keep an actionable recovery path if the binding has already changed.

**Acceptance test** An invalid image size returns a nonzero exit code and a failed top-level result. No verified pagination or inferred zero change. A valid replacement still reports its actual affected pages.

### ISSUE-15 The first replacement cannot be undone

[`figure_assets.py:645-652`](../skills/pdf-master/scripts/figure_assets.py#L645-L652) · [`figure_assets.py:757-772`](../skills/pdf-master/scripts/figure_assets.py#L757-L772)

**Reproduction and result** On a copy without a binding for `sec-10-fig-1`, replace it with `examples/style-covers.png` and confirm. Revision 0 → 1 verified successfully. Immediately undo. The command exited 2 with `figure_undo_unavailable`. The previous test with existing history still passed.

**Suggested fix** Before writing the first binding, capture the original placement, including image, fit, focus, caption, alternative text, source, attribution and lock state. Restore that snapshot as a new revision.

**Acceptance test** Replace, reopen and undo. Verify the original image and metadata in the rebuilt PDF and binding. Keep revisions increasing. A second placement sharing the image stays unchanged.

### ISSUE-16 The request drops the no-lock setting

[`app.js:419`](../skills/pdf-master/scripts/preview_server/static/app.js#L419) · [`app.js:567-572`](../skills/pdf-master/scripts/preview_server/static/app.js#L567-L572) · [`store.py:26`](../skills/pdf-master/scripts/preview_server/store.py#L26) · [`figure_assets.py:1500`](../skills/pdf-master/scripts/figure_assets.py#L1500)

**Reproduction and result** Keep `two` selected throughout. Check `不自动锁定`, preview, record and apply without a CLI override. The preview contained `no_lock: true`, the recorded request omitted it and the binding ended with `locked: true`. This also fails without switching targets.

**Suggested fix** Carry the validated boolean from the preview through storage to the applying command. Retain the existing default for older requests without this field.

**Acceptance test** Check both checkbox states after reopening. The selected option should yield `locked: false`, and the default should yield `locked: true`. Replaying a request must preserve the result.

### ISSUE-17 Mixing two protection modes aborts the batch

[`pipeline.py:480-520`](../skills/pdf-master/scripts/pdfm/pipeline.py#L480-L520) · [`delivery.py:391-410`](../skills/pdf-master/scripts/pdfm/delivery.py#L391-L410) · [`delivery.py:520-522`](../skills/pdf-master/scripts/pdfm/delivery.py#L520-L522)

**Reproduction and result** Use `mixed.json` below with distinct temporary `PDF_MASTER_OWNER_PASSWORD` and `PDF_MASTER_USER_PASSWORD` values in the process environment. `owner.pdf` also required an open password. Verification stopped with `derived_output_invalid` and `owner_only_open`. No partial batch remained.

**Suggested fix** Choose credentials per output. For `owner-only` pass an empty user password explicitly. Never change the process environment between outputs or record credentials in receipts.

**Acceptance test** Test both output orders. `user.pdf` requires the correct password and `owner.pdf` opens without one. Retain the rejection of `owner-only` in confidential plans and rollback when a later file fails.

### ISSUE-18 The first variant overwrites the master preview

[`delivery.py:806-831`](../skills/pdf-master/scripts/pdfm/delivery.py#L806-L831)

**Reproduction and result** Verify a draft with `--watermark "内部审阅"` and preserve the hash of `validation/preview/contact_sheet.png`. Review `review.json`, which lists the unmarked output first. The original contact sheet changed while the master PDF stayed the same. Both entries in `previews` were correct.

**Suggested fix** Place every review variant in a separate directory, including the first. Keep `preview` as a reference to `previews[0]` and map each output to its matching preview.

**Acceptance test** Reverse the order and repeat. Master PDF, contact sheet and page PNG hashes stay unchanged. All variant previews open correctly, repeated watermarks share one preview and review creates no batch.

### ISSUE-19 The example bars distort the stated values

[`20-chapter-2.md:37-44`](../examples/evaluation-report/content/20-chapter-2.md#L37-L44) · [`chart_svg.py`](../skills/pdf-master/scripts/chart_svg.py)

**Reproduction and result** Page 7 of the standard sample shows `4.1` and `1.3` with bar heights `70` and `30`. `quick-verify` reported no errors or warnings. Copy the inline SVG to `chart.svg` and run the independent data check below. It correctly returned `chart_geometry_mismatch` with a maximum fitted error of `7.0919 px`.

**Suggested fix** Regenerate the example from its source data. With the first bar fixed at 70 and the baseline at 160, the second should be about 22.2 high and start at y = 137.8. This proportional calculation differs from the verifier fitting both bars. Keep the bad chart as a negative fixture if needed.

**Acceptance test** Check the corrected example against its data within 1 px, retain the mismatch on the negative fixture and visually confirm the labels and shared baseline.

## P2 · Improve sample readability

### ISSUE-20 Four empty boxes hide the process steps

[`10-chapter-1.md:28-31`](../examples/evaluation-report/content/10-chapter-1.md#L28-L31) · [`flow.png`](../examples/evaluation-report/assets/flow.png)

**Reproduction and result** Read page 5 of the standard sample without the author’s explanation. All four workflow boxes are blank. The caption says that review is missing but the diagram does not show where.

**Suggested fix** Confirm the actual steps against the text. Supply a labelled graphic for the finished example, distinguish the missing review step and keep its caption and alternative text consistent. Keep the unlabelled input available for replacement tests.

**Acceptance test** A reader can name each step, its order and the missing review point at normal size. Run the existing same-name replacement test on the original input.

### ISSUE-21 Two cover styles break a word across lines

[`project.json`](../examples/evaluation-report/project.json) · [`styles_index.json`](../skills/pdf-master/templates/styles/styles_index.json)

**Reproduction and result** Apply the six built-in styles to separate copies of the sample. All passed automated checks. `swiss-minimal` and `editorial` split the title into `文档生成系` and `统评估报告`. This is an editorial finding. The different page counts alone do not indicate a defect.

**Suggested fix** Adjust the title measure, size or preferred break in the cover design. Keep `系统` intact. Avoid a global rule tied to this one example.

**Acceptance test** Compare before and after covers for all six styles with this title and a second long title. Check phrase boundaries, single-character final lines, clipping and subtitle overlap.

## Reproduction setup

Use a fresh copy of the [sample](../examples/evaluation-report) per case. Start PowerShell in the repository root. `P` denotes the absolute copy path. Save the JSON examples as UTF-8 files under `$T`. Use only temporary test credentials. Do not edit generated files.

```powershell
$R = (Get-Location).Path
$S = Join-Path $R 'skills/pdf-master/scripts'
$T = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("pdfm-" + [guid]::NewGuid()))).FullName
$P = Join-Path $T 'sample'
Copy-Item -LiteralPath (Join-Path $R 'examples/evaluation-report') -Destination $P -Recurse
python "$S/pdf_project.py" quick-verify "$P" --json
```

### Receipt in use · ISSUE-10

Run only against the disposable Windows copy above. Check that the first publication and second verification succeeded. The second publication should fail with a nonzero exit code, and `Before`, `After` and `Receipt` should match case-insensitively.

```powershell
python "$S/render_pdf.py" "$P" --publish-draft --json
$receipt = Join-Path $P 'exports/demo.delivery.json'
$target = Join-Path $P 'exports/demo.pdf'
$before = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
Add-Content -LiteralPath "$P/content/02-executive-summary.md" -Encoding utf8 -Value "`n`nRevision B."
python "$S/pdf_project.py" quick-verify "$P" --json
$handle = [System.IO.File]::OpenRead($receipt)
try {
    python "$S/render_pdf.py" "$P" --publish-draft --json
    $publishExit = $LASTEXITCODE
} finally {
    $handle.Dispose()
}
[pscustomobject]@{
    ExitCode = $publishExit
    Before = $before
    After = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    Receipt = (Get-Content -LiteralPath $receipt -Raw -Encoding utf8 | ConvertFrom-Json).sha256
} | Format-List
```

### Figure tests · ISSUE-11, ISSUE-14 to ISSUE-16

For the browser tests only, duplicate the entire figure containing `assets/flow.png` in `content/10-chapter-1.md`. Set the two `<figure>` elements to `data-figure-id="one"` and `data-figure-id="two"`. Reverify and start `preview_server.py` for this copy. The web page records a request. Only the subsequent apply command writes the binding. Replace the request ID below with the recorded value. For CLI tests keep the single original placement.

```powershell
python "$S/pdf_project.py" quick-verify "$P" --json
python "$S/preview_server.py" "$P" --no-browser --json
```

Open the returned local URL, preview the replacement and record the request. Stop this preview service after testing.

```powershell
python "$S/figure_assets.py" "$P" request "<request-id>" --confirm --json
python "$S/preview_server.py" "$P" --shutdown --json
```

For ISSUE-15 run both commands. For ISSUE-14 run only the first command with the tall test PNG.

```powershell
python "$S/figure_assets.py" "$P" replace sec-10-fig-1 --file "$R/examples/style-covers.png" --confirm --json
python "$S/figure_assets.py" "$P" undo sec-10-fig-1 --confirm --json
```

### Review and publication · ISSUE-13 and ISSUE-18

Save as `review.json`. For ISSUE-13 edit the summary between the two commands. For ISSUE-18 use a watermarked master and run only the first command.

```json
{
  "schema": "pdf-master-delivery-plan/1",
  "outputs": [
    {"name": "read.pdf", "format": "searchable-pdf"},
    {"name": "review.pdf", "format": "searchable-pdf", "watermark": "内部审阅"}
  ]
}
```

```powershell
python "$S/render_pdf.py" "$P" --plan "$T/review.json" --review --json
python "$S/render_pdf.py" "$P" --plan "$T/review.json" --json
```

### Mixed protection · ISSUE-17

Save as `mixed.json`. Supply the two temporary credentials through the test process environment only.

```json
{
  "schema": "pdf-master-delivery-plan/1",
  "confidential": false,
  "outputs": [
    {"name": "user.pdf", "format": "searchable-pdf", "protection": {"mode": "open-password"}},
    {"name": "owner.pdf", "format": "searchable-pdf", "protection": {"mode": "owner-only"}}
  ]
}
```

```powershell
python "$S/render_pdf.py" "$P" --plan "$T/mixed.json" --json
```

### Bar chart · ISSUE-19

Save as `bar-data.json`. Extract the original `<svg>…</svg>` unchanged into `$T/chart.svg`.

```json
{
  "categories": ["改造前", "改造后"],
  "series": [{"name": "返工轮次", "values": [4.1, 1.3]}]
}
```

```powershell
python "$S/chart_svg.py" "$P" --type bar --data "$T/bar-data.json" --verify "$T/chart.svg" --json
```

## Closing an item

Record the fix commit, test name, expected and actual result, and sanitized before/after evidence against each ID. For visual items include sample pages. For failure cases include the resulting files or binding state as well as the exit code. Rerun the full suite with the new regression cases. Keep the existing stale-input checks, long watermarks, per-variant review and confidential-delivery rejection tests passing.

```powershell
python -B -m unittest discover -s "$S/tests" -t "$S" -v
```

## Remediation closure

All fixes below sit in the uncommitted working tree on top of `0671e98` (the fix reference for every item is therefore `0671e98` + working-tree change, not a new commit hash). Environment: Windows 11, Python `3.11.9` (`python`), Playwright `1.63.0`, PyMuPDF `1.27.2.3`, Chrome (`chrome (channel chrome)`, HeadlessChrome `159`). Each issue was reproduced on a fresh temporary copy of `examples/evaluation-report`; no password values are recorded below or stored in review records, receipts or `workflow.log`.

Work was verified in two stages: four isolated implementation groups followed by independent read-only adversarial reviewers who tried to refute each acceptance bullet on temporary copies. Groups for ISSUE-10/13/17/18, ISSUE-11/14/15/16 and ISSUE-19/20/21 passed review in round 1. ISSUE-12 took two review/repair rounds plus a final hardening pass that closed fullwidth-colon/particle model labels, mixed declared port-count laundering, `purpose`/`question`/`assertion` binding, and the separate replacement-vision gate in `figure_assets.py` (including bare unbound response dicts). A cross-check also made `pagination.verified` depend on the verified rebuild rather than optional pixel fingerprints, and the tracked sample deliverables `examples/evaluation-report/evaluation-report.pdf` and `contact_sheet.png` were regenerated with `quick-verify` on a temporary copy so they show the fixed chart and labelled flowchart.

**Full-suite and baseline regression verification**

After adding **65** new regression tests (12 in `test_recheck_delivery.py`, 11 in `test_recheck_preview.py`, 30 in `test_recheck_match.py`, 12 in `test_recheck_visuals.py`), the final full run was executed alone after all source edits had settled (no concurrent test processes):

- Command: `python -B -m unittest discover -s "D:/pdf-master/skills/pdf-master/scripts/tests" -t "D:/pdf-master/skills/pdf-master/scripts" -v`
- Result: `Ran 282 tests in 413.368s` — **`OK` (282/282 passed, 0 skipped, 0 failures/errors, process exit code 0)**. This extends the pre-fix baseline of 217/217 (`OK`, 81.925 s).
- Required baseline gates confirmed `... ok` inside that run: stale/failing input refusal (`PublishGateTests.test_missing_failing_and_stale_reports_are_refused` and all `StaleInputTests` input-change blockers), long watermarks (`DeliveryFlowTests.test_quick_verify_accepts_short_and_long_watermarks` and `PdfSafeAreaRegressionTests.test_long_watermarks_are_exempt_but_same_text_body_overflow_is_not`), per-watermark review and isolated previews (`test_delivery.py` review tests and `ReviewPreviewIsolationTests`), and confidential-delivery rejection (`DeliveryFlowTests.test_confidential_requires_password_pdfs_and_rejects_zip` plus `MixedProtectionTests.test_mixed_confidential_rejection_missing_credentials_and_rollback`).

Tool contracts were updated in [`scripts/README.md`](../skills/pdf-master/scripts/README.md) (owner), with synchronized pointers/entries in `quick-generate.md`, `SKILL.md`, `workflows/stages/live-preview.md`, `workflows/governance/failure-recovery.md` and `references/artifact-ownership.md`.

### Per-item closure records

**ISSUE-10 — Failed publication replaces the previous PDF**
- **Fix (`0671e98` + working tree):** `pdfm/pipeline.py` (`_commit_release`, `_restore_published_file`). Backup snapshot moves first, PDF is replaced next, receipt last; a rollback copy of the previous PDF is kept until all three commit. Any failure restores the previous PDF (or removes a newly added first-publish PDF), deletes only the backup directory created by this attempt and cleans staging, raising `publish_failed` (exit 2).
- **Tests:** `test_recheck_delivery.py` → `PublishAtomicityTests` (5 tests: mocked backup-move, receipt-replace and PDF-replace failures, first-publish failure, and real Windows open-handle lock in `test_windows_open_receipt_handle_blocks_publish_cli_and_release_retries`).
- **Expected vs actual:** Expected non-zero exit, previous PDF and receipt byte-identical, backup set unchanged on failure, and exactly one new backup on retry. Measured: every failure case exits non-zero (`publish_failed` exits 2 with `ok: false` and `details.rolled_back: true`), old PDF and receipt SHA-256 unchanged, backup list unchanged, no leftover staging; releasing the handle and retrying exits 0 with published PDF SHA-256 == receipt `sha256` and backup count increased by exactly 1.
- **Sanitized before/after evidence:** Before (`0671e98`), holding `exports/demo.delivery.json` open gave exit 3 (`WinError 5`), receipt still `71d84663bc69…` while PDF became `7aa9c0b47b82…` and backups grew by 2. After, the verbatim PowerShell repro from this document (on a temp copy) gave `ExitCode = 2`, `Before == After == Receipt`, identical backup list; post-release retry succeeded with matching hashes and one added backup.

**ISSUE-11 — A late preview can replace the wrong figure**
- **Fix (`0671e98` + working tree):** `preview_server/static/app.js`, `preview_server/server.py`, `preview_server/store.py` and `figure_assets.py`. Preview start snapshots `{figure_id, action, expected_revision, draft_digest, parameters}` into a server-held `preview_token` (`pv-<hex>`). The UI tracks a monotonic preview sequence, discards late/out-of-order responses and marks previews stale when target or parameters change. `POST /api/annotations` with `preview_token` verifies target and canonical parameters (`preview_context_mismatch` on mismatch); `request` apply re-checks stored `preview_context` (`figure_request_invalid` on tampering). Replay returns `status: "already_applied"`, `binding_written: false` and does not bump version.
- **Tests:** `test_recheck_preview.py` → `BrowserPreviewRecheckTests` (`test_issue11_delayed_two_response_cannot_enable_record_for_one`, `test_issue11_out_of_order_responses_and_forged_http_records_rejected`) and `RequestConsistencyAndNoLockUnitTests` (11 tests in module, including real Chrome against `preview_server.py`).
- **Expected vs actual:** Expected stale responses never to enable recording into another slot, re-preview of `two` + apply to modify only `two`, and repeat apply not to add versions. Measured: delayed and out-of-order Playwright responses and forged HTTP records are ignored or rejected (HTTP 400); fresh preview of `two` followed by record and apply leaves `one` untouched and updates only `two` with the uploaded image and caption `second only race`; second apply keeps the same revision (`already_applied`).
- **Sanitized before/after evidence:** Before, switching `two` → `one` before the preview returned applied `two`'s upload and caption to `one` (`only one` rewritten in `assets/figures.json`). After, `one`'s binding entry is absent/unchanged and `assets/figures.json` records the new revision only on `two`; repeated `request` receipts show identical `revision_before` / `revision_after`.

**ISSUE-12 — Contradictory facts and stale visual reviews can pass**
- **Fix (`0671e98` + working tree):** `pdfm/figure_match.py` (`_models_equal` full normalized identifier comparison, `_port_counts_in_text` / `_declared_port_counts` numeric extraction, `_declared_model_values` label and bare-model extraction, `any(...)` conflict checks so an extra matching count cannot launder a conflicting one, `_vision_contradiction` override on `visible`, `review_context` + `context_sha256` binding and `_lookup_vision` enforcement), `pdfm/figures.py` (`normalize_plan` retains `assertion`, crop/fit/focus) and `figure_assets.py` (`_vision_lookup` binding check plus replacement `_vision_contradiction` gate). `context` binds `figure_id`, `image_sha256`, `claim` (fallback `assertion`/`purpose`/`question`), `purpose`, `question`, `subject`, `view`, `aspect_ratio`, `required_details`, `exclusions` and effective `crop` (`fit`, `focus`).
- **Tests:** `test_recheck_match.py` (30 tests across `Issue12CandidateGateTests`, `Issue12VisionVisibleGateTests`, `Issue12ReceiptFreshnessTests`, `Issue12MatchFiguresCliTests`, `Issue12PartialCropBindingTests`, `Issue12PortCountFormatGateTests`, `Issue12HardeningGateTests`). Existing `test_figures.py` (35 tests, including all 25 offline `choices.json` cases / 51 candidate records) and `test_assets.py` (16 tests, including `visible=['plant']` non-contradiction gating) pass unedited.
- **Expected vs actual:** Expected consistent `v3/2` to pass and `v2/2`, `v30/2`, `v3/20`, `v30/20` to have zero auto-approvals; claim or crop edits with an old receipt must re-review or go to human review. Measured: `v3/2` auto-approves (`status: approved`); all four mismatching variants plus fullwidth-colon (`model：router-v30`), particle (`model 为 router-v30`) and mixed-count forms (`ports:2` + `ports:20`) yield zero auto-approvals (`selection: null`, `rejected` codes `subject_contradiction` / `port_count_contradiction` / `vision_*`). Changing only the claim from `端口紧邻电源口` to `端口和电源口分居两侧` (or only partial/top-level crop, `fit`, `focus`) with the old receipt returns `needs_review` / `deferred` with `selection: null` from receipt maps, triggers one fresh vision call with callable vision, and gives `summary.approved == 0` on CLI `--vision-response`. Without vision, `status` stays `deferred` (manual path) and human locks still short-circuit.
- **Sanitized before/after evidence:** Before, single-candidate mock `match` runs approved `v30/2`, `v3/20` and `v30/20`, and an unchanged request/figure id let the old receipt approve the new claim. After, offline matrix test `test_doc_reproduction_single_candidate_matrix` and CLI test `test_cli_old_vision_file_does_not_approve_changed_claim_or_crop` record `summary.approved` moving from `1` to `0` for every stale/conflicting receipt. Scope note: the 25 offline fixture cases (51 candidates) test local selection policy only and cannot be used to infer online vision-model recognition accuracy.

**ISSUE-13 — Publication can include edits made after review**
- **Fix (`0671e98` + working tree):** `pdfm/delivery.py` (`_write_review_record`, `_require_matching_review`, `_review_input_digest`, `_plan_digest`) and `render_pdf.py`. `--review` (with `--plan` or `--deliver`) atomically writes secret-free `validation/delivery-review.json` (`schema: pdf-master-delivery-review-record/1`) binding `input_digest` (source input digest + SHA-256 of every non-`candidates/` file under `assets/`) and `plan_digest` (canonical normalized plan: `name`, `format`, `watermark`, `dpi`, `protection`, `confidential`). Non-review plan/default delivery with an existing record compares both digests before staging and again before batch commit; mismatch raises `review_stale` (exit 2).
- **Tests:** `test_recheck_delivery.py` → `ReviewBindingTests` (4 tests: body edit, image/asset edit, plan option edit, unchanged delivery and no-prior-review direct paths).
- **Expected vs actual:** Expected post-review edits to body, images or output parameters to require fresh review without creating a batch, and unchanged inputs/plan to deliver the reviewed version. Measured: each of the three edit types fails with exit 2, `ok: false`, `error.code: "review_stale"` and matching `details.input_changed` / `details.plan_changed` flags, with `exports/batches/` directory list unchanged and no staging batch left. Re-running `--review` then publishing delivers exactly the re-reviewed content; publishing without edits succeeds and matches reviewed content; review records and receipts contain no password strings. Deliveries with no prior review record (`--publish-draft`, `--deliver`, never-reviewed `--plan`) keep their previous behavior.
- **Sanitized before/after evidence:** Before, appending `审阅以后新增且尚未确认的测试句。` to `content/02-executive-summary.md` after `--review` (source digest prefix `e610f683` → `71b417d2`, plan unchanged) published successfully and `read.pdf` page 3 contained the new sentence. After, the same sequence fails with `review_stale` (exit 2) and creates zero batches; only after re-running `--review` does `--plan` publish the new sentence in `read.pdf`.

**ISSUE-14 — A failed rebuild reports verified pagination**
- **Fix (`0671e98` + working tree):** `figure_assets.py` (`apply_proposal`, `_pagination`). Separates `binding_written` from verification outcome. A failed `quick-verify` after binding write exits 1 (`EXIT_CHECK_FAILED`) with `ok: false`, `status: "rebuild_failed"`, `applied: false`, `binding_written: true`, `verification.ok: false`, `pagination.verified: false` (`after_pages: null`, `page_delta: null`, empty change lists), `error.code: "figure_rebuild_failed"`, `verification_codes` and `recovery` commands; a `quick-verify` exception raises `figure_rebuild_failed` with the same recovery context in `details`. On a passing rebuild, `pagination.verified` is `true` based on `verification.ok` and computed page data.
- **Tests:** `test_recheck_preview.py` → `Issue14RebuildReceiptTests` (`test_oversized_replace_fails_exit_and_pagination_but_keeps_binding`, `test_valid_replace_still_reports_verified_pagination`).
- **Expected vs actual:** Expected non-zero exit and top-level failure with no verified pagination or unchanged-page claim on a failed rebuild, while normal replacements still list real affected pages. Measured: 700 × 4500 replacement writes revision 1 to `assets/figures.json` (`binding_written: true`), exits 1, reports `unbreakable_too_tall` in `verification_codes`, leaves `pagination.verified: false` and `after_pages: null`, and publishes no draft (`exports/` untouched). Normal replacement exits 0 with `ok: true`, `status: "applied"`, `verification.ok: true`, `pagination.verified: true` and non-empty verified page fields.
- **Sanitized before/after evidence:** Before, `replace` returned exit 0, `ok: true`, `status: "applied"`, `pagination.verified: true`, `9 → 9` pages. After, the failure receipt on disk and stdout carry exit code 1, `ok: false`, `status: "rebuild_failed"`, and `assets/figures.json` revision `1` (with `initial_snapshot` retained so `undo` recovers immediately).

**ISSUE-15 — The first replacement cannot be undone**
- **Fix (`0671e98` + working tree):** `figure_assets.py` (`build_proposal`, `undo` branch). First binding of an unbound figure persists `initial_snapshot` (original `asset` + `asset_sha256`, `fit`, `focus`, `aspect`, `source`, HTML `caption`/`alt`, overrides, `locked`). `undo` falls back to `initial_snapshot` when there is no earlier history revision and writes a new higher revision that restores original asset/metadata and clears overrides so HTML supplies original caption/alt verbatim, then rebuilds and verifies.
- **Tests:** `test_recheck_preview.py` → `Issue15InitialSnapshotUndoTests` (2 tests: first replace + fresh reopen + undo with twin figure, and unavailable-undo guard without history or snapshot). Existing undo tests in `test_assets.py` also pass.
- **Expected vs actual:** Expected reopen + undo after first replacement to restore original image and metadata with a further-increasing version while leaving another figure sharing the image untouched. Measured: replace on unbound `sec-10-fig-1` writes revision 1; a new CLI process running `undo sec-10-fig-1 --confirm` exits 0 with `ok: true`, binding `revision` goes `1 → 2`, `asset` returns to the original asset path with original `fit`/`focus`/`locked` state, rebuilt draft verification passes, the twin figure's binding and shared original file bytes are unchanged, and a binding lacking both history and `initial_snapshot` still fails `figure_undo_unavailable` (exit 2).
- **Sanitized before/after evidence:** Before, first replace `sec-10-fig-1` (`0 → 1`) followed immediately by `undo` exited 2 with `figure_undo_unavailable`. After, `undo` in a reopened project returns exit 0 and `assets/figures.json` shows `asset: "assets/flow.png"` (or the placement's original asset) at revision 2 with verified rebuild.

**ISSUE-16 — The request drops the no-lock setting**
- **Fix (`0671e98` + working tree):** `preview_server/static/app.js`, `preview_server/server.py`, `preview_server/store.py`, `figure_assets.py`. `no_lock` is sent as a boolean in preview and record payloads, validated with `isinstance(value, bool)` (HTTP 400 `invalid_no_lock` on server; `figure_request_invalid` `no_lock_type` in CLI), persisted by `store.py`, and applied as `--no-lock` override → stored `no_lock` → legacy default `False` (locked).
- **Tests:** `test_recheck_preview.py` → `BrowserPreviewRecheckTests` (`test_issue16_no_lock_checked_yields_unlocked_binding`, `test_issue16_no_lock_unchecked_yields_locked_binding`) and `RequestConsistencyAndNoLockUnitTests` (type validation and service apply tests).
- **Expected vs actual:** Expected checked to reopen with `locked: false`, unchecked with `locked: true`, and repeat apply to preserve the result. Measured in Chrome with `two` selected throughout: checked `不自动锁定` → record JSONL stores `no_lock: true` → `request` apply writes binding `locked: false` (re-read from disk after reopen); unchecked writes `locked: true`. Non-boolean `no_lock` (e.g. string `"false"`) is rejected with HTTP 400 / exit 2; replay returns `already_applied` with unchanged `locked` and revision.
- **Sanitized before/after evidence:** Before, preview payload had `no_lock: true` but stored record omitted it, leaving `assets/figures.json` binding `locked: true`. After, stored record and reloaded `assets/figures.json` agree (`locked: false` when checked, `locked: true` when unchecked).

**ISSUE-17 — Mixing two protection modes aborts the batch**
- **Fix (`0671e98` + working tree):** `pdfm/pipeline.py` (`encrypt_pdf` keyword-only `owner_pw` / `user_pw` overrides with legacy env fallback) and `pdfm/delivery.py` (per-output credential resolution; `owner-only` passes `user_pw=""` explicitly). `os.environ` is never mutated and passwords never enter receipts or logs.
- **Tests:** `test_recheck_delivery.py` → `MixedProtectionTests` (2 tests: both orders + no secret leaks; confidential rejection, missing credentials and later-failure rollback).
- **Expected vs actual:** Expected `user.pdf` to open only with the correct password, `owner.pdf` to open without a password in either output order, confidential plans to reject `owner-only`, and later failures to leave no partial batch. Measured (both orders, temporary test passwords set only in subprocess environment): `user.pdf` fails to open without or with a wrong password and opens with the correct `user` password; `owner.pdf` opens directly (`fitz` needs no password); `confidential: true` with `owner-only` fails `confidential_delivery_rejected` with no batch; missing `PDF_MASTER_USER_PASSWORD` for `open-password` fails `encryption_password_missing` with `details.missing` variable names only; an injected later-output failure removes the batch and staging. Test password strings occur nowhere in receipts or `validation/workflow.log`.
- **Sanitized before/after evidence:** Before, `mixed.json` with both password variables set failed validation (`derived_output_invalid`, `owner_only_open`) because `owner.pdf` demanded an open password. After, both order permutations publish a batch where `fitz` open checks confirm `user.pdf` password-protected and `owner.pdf` directly readable.

**ISSUE-18 — The first variant overwrites the master preview**
- **Fix (`0671e98` + working tree):** `pdfm/delivery.py` (`_preview_dir_for_watermark`, `deliver` review branch). Each distinct watermark renders to `validation/delivery-preview/unmarked/` (watermark `null`) or `validation/delivery-preview/wm-<sha256[:16]>/`, including the first variant and the unmarked choice; stale page images from earlier larger runs in that variant directory are removed. `validation/preview/` is never written by `--review`; `preview` stays `previews[0]` and each `options[]` entry points to its matching preview.
- **Tests:** `test_recheck_delivery.py` → `ReviewPreviewIsolationTests.test_watermarked_master_preview_untouched_and_order_independent_sharing`.
- **Expected vs actual:** Expected master PDF, contact sheet and page PNG hashes unchanged, all previews readable, identical watermarks shared, order independence and no batch creation. Measured: SHA-256 of master PDF, `validation/preview/contact_sheet.png` and all master page PNGs before vs after review (in both output orders) are identical; every `contact_sheet` and `files` entry in `previews` exists and opens as an image; equal watermark strings share one directory; `preview == previews[0]`; `exports/batches/` count unchanged during review, and subsequent confirmed delivery produces correctly watermarked outputs.
- **Sanitized before/after evidence:** Before, `--watermark "内部审阅"` master preview hash changed after reviewing unmarked-first `review.json` even though `previews` entries were correct. After, master `contact_sheet.png` hash before == after in both orders.

**ISSUE-19 — The example bars distort the stated values**
- **Fix (`0671e98` + working tree):** `examples/evaluation-report/content/20-chapter-2.md` inline SVG bars adjusted to shared baseline `y=160` (`bar 1` height `70` at `y=90`, `bar 2` height `~22.2` at `y≈137.8`, value labels repositioned accordingly); `chart_svg.py` unchanged. Tracked sample outputs `examples/evaluation-report/evaluation-report.pdf` and `contact_sheet.png` were regenerated via `quick-verify` on a temporary copy and copied over (generated `build/`/`validation/` directories were not hand-edited). Original wrong SVG is kept only inside the negative regression test.
- **Tests:** `test_recheck_visuals.py` → `BarChartProportionsTests` (3 tests: geometry check, bar heights/baseline/labels, negative wrong-SVG fixture).
- **Expected vs actual:** Expected geometry error ≤ 1 px on corrected SVG and `chart_geometry_mismatch` preserved on the wrong SVG. Measured: corrected SVG `--verify` exits 0 with `ok: true` and `max_error_px: 0.0044` (`issues: []`); original wrong SVG still exits 1 with `chart_geometry_mismatch` (~7.0919 px deviation). Temp-copy `quick-verify` on the updated example exits 0, `status: passed`, 0 errors, 0 warnings, 9 pages.
- **Sanitized before/after evidence and sample page:** Before, bars had heights `70` and `30` beside labels `4.1` and `1.3`. After, vector bars measured in regenerated `evaluation-report.pdf` page 7 have heights `52.5 pt` and `16.6 pt` sharing baseline `y = 384.0 pt` (ratio `16.6/52.5 ≈ 1.3/4.1`); rendered page 7 PNG was visually inspected and shows proportional bars on one baseline with non-overlapping labels.

**ISSUE-20 — Four empty boxes hide the process steps**
- **Fix (`0671e98` + working tree):** Added authored asset `examples/evaluation-report/assets/flow-labeled.png` (`1800 × 1000`, matching the original palette and aspect): four numbered boxes `素材输入` → `结构确定` → `渲染成稿` → `交付发布` connected by arrows, plus a red dashed panel `缺失：复核环节（未执行）` with an arrow into the `渲染成稿` → `交付发布` connector and a legend distinguishing executed vs missing steps. `examples/evaluation-report/content/10-chapter-1.md` updates only `<img src>`, `alt` and `<figcaption>` inside the unchanged `<figure class="figure" data-size="large">` so auto id `sec-10-fig-1` is unchanged. Unlabelled `assets/flow.png` is retained byte-for-byte. Sample PDF and contact sheet regenerated as in ISSUE-19.
- **Tests:** `test_recheck_visuals.py` → `FlowchartLabelTests` (4 tests: asset presence + original preserved, synced src/caption/alt, default example verify + rendered figure, replacement with original inputs and same-name replacement).
- **Expected vs actual:** Expected a reader at normal reading size to identify every step, order and missing review position, and original-input replacement tests to keep working. Measured: page 5 of `evaluation-report.pdf` rendered at 110 dpi and visually inspected shows all four step labels/sub-labels sharply with no overlap, the red missing-review marker pointing directly between step 3 and step 4, and a caption/alt naming the steps and missing review. `quick-verify` passes with 0 errors / 0 warnings and 9 pages; `pdf_project.py figures` reports `sec-10-fig-1` → `assets/flow-labeled.png`; replacements on temp copies using `examples/style-covers.png`, original `assets/flow.png` and same-name `assets/flow-labeled.png` all exit 0 with `verification.ok: true`.
- **Sanitized before/after evidence and sample page:** Before, page 5 had four empty boxes (`flow.png`). After, `examples/evaluation-report/evaluation-report.pdf` page 5 embeds `flow-labeled.png` (sample PNG visually verified); `assets/flow.png` SHA-256 is unchanged before and after (`c0ec367adcc8a0687cd06eee249738357782b537c9b5c6ba266f0abadaa712a7`).

**ISSUE-21 — Two cover styles break a word across lines**
- **Fix (`0671e98` + working tree):** Root cause was base `.cover-title` `text-wrap: balance` combined with narrow `max-width`, which balanced a 10-character CJK title into `5 + 5` (`文档生成系` / `统评估报告`). Fixed purely in style-layer CSS without special-casing any title string or injecting `<wbr>`: `swiss-minimal/style.css` `.cover-title` uses `max-width: 6.5em; line-height: 1.12; text-wrap: pretty`; `editorial/style.css` uses `font-size: calc(var(--fs-cover) * 0.82); line-height: 1.18; max-width: 7em; text-wrap: pretty`; `standard`, `consulting-decision` and `technical-deepdive` `style.css` received minor `max-width` / `text-wrap: pretty` adjustments because their baseline also split `自动化` on the second title; `academic` and `styles_index.json` are unchanged.
- **Tests:** `test_recheck_visuals.py` → `CoverLineBreakTests` (5 tests: `quick-verify` on all 6 styles × 2 titles, rendered PDF line breaks/orphans/clipping, DOM overlap with subtitle/meta/kicker, edited style workspace validation, index completeness).
- **Expected vs actual:** Expected semantic breaks without splitting `系统`, no single-character last line, no clipping and no subtitle overlap across six styles for both titles. Measured: all 12 builds (`quick-verify`) report `status: passed` with `errors: 0` and `warnings: 0`; extracted cover PDF title lines never contain `系\n统`, last line length is ≥ 2 (and ≥ 4 for the second title, with no `自\n动化` split); DOM bounding boxes show no overlap with `.cover-subtitle`, `.cover-meta` or `.cover-kicker` and no clipping; `template_tool.py validate` on edited styles reports `problems: []`.
- **Sanitized before/after evidence and sample pages:** Before → after extracted cover lines for title `文档生成系统评估报告`: `swiss-minimal` `['文档生成系', '统评估报告']` → `['文档生成系统', '评估报告']`; `editorial` `['文档生成系', '统评估报告']` → `['文档生成系统', '评估报告']` (`standard`, `academic`, `consulting-decision`, `technical-deepdive` keep single-line `['文档生成系统评估报告']`). Cover pages for both titles across all six styles were rendered to PDF and PNG and inspected during verification; the shipped `evaluation-report.pdf` cover (style `standard`) remains single-line and clean.
