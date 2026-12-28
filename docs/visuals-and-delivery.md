# PDF Master implementation handoff — page design, image selection, replacement and delivery

**Implementation handoff and acceptance baseline.** P0 and work areas A–D were
implemented at `78cce4b`; the original design baseline was `fd4e01f`. This document now
records the implemented behaviour and its acceptance criteria rather than proposed work.
The current [tool contracts](../skills/pdf-master/scripts/README.md) and
[routing](../skills/pdf-master/workflows/routing.md) remain authoritative.
See the [follow-up at `0671e98`](visuals-and-delivery-recheck.md) for ISSUE-10 through
ISSUE-21 and the [first-round register](zh/visuals-and-delivery-issues.md) for ISSUE-01 through ISSUE-09.

**User outcome.** Give the agent a report, a folder of photographs and a brand
guide. It should lay out the document, match pictures to claims and flag uncertain
choices. The author can replace one picture, lock it, inspect the affected pages
and select one or more deliverables. The editable project and a verified,
searchable PDF remain available locally.

## 1. Work packages and order

| ID | Lead | Deliverable | Depends on |
|---|---|---|---|
| P0 | Build and release engineer | Reject stale inputs before publication. Bind the draft and backup to one revision. | Start here |
| A | Editorial designer and renderer engineer | Three page layouts, pagination checks and a visual review sheet | Can start immediately |
| B | Agent and asset engineer | Stable figure IDs, local candidate matching, optional host search and illustration | Agree on the P0 input record first |
| C | Preview and tooling engineer | Replace, crop, lock, undo and compare, with a chat fallback | P0 and the B record. Start with local files. |
| D | PDF and release engineer | Format selection, password and watermark controls, separate receipts | P0. Can run in parallel with B and C. |

**First demonstrable slice.** On a copy of the [nine-page example](../examples/README.md),
replace the unlabeled flow diagram with a labeled one, change the pagination,
reopen the project and show that the selection persists. Try to publish the old
draft, then rebuild and deliver both a searchable PDF and a password-protected
image PDF. Use this same story for the final review.

Keep the existing Quick and Guided workflows. When the author has specified all
choices, reuse them. Offer a review before release when requested or when a required
fact remains unresolved. Keep native editing of existing PDFs separate. A new
provider marketplace, OCR, PDF/A and PDF/X conversion are outside this brief.

## 2. P0 — prevent delivery of an obsolete picture

**Reproduced on the baseline.** Copy `examples/evaluation-report/` to a temporary
project. Run `pdf_project.py quick-verify` on that copy. The example returned nine
pages, zero errors and zero warnings. Replace only `assets/flow.png` with a
different valid image under the same name. Run `render_pdf.py --publish-draft`
without rendering again. Publication succeeds with the old picture while the
backup contains the new one. The current [publisher](../skills/pdf-master/scripts/pdfm/pipeline.py)
compares the draft digest to the report, then [snapshots](../skills/pdf-master/scripts/pdfm/project.py)
the live project.

**Implementation.** In `scripts/pdfm/`, have `builder.py` enumerate the resolved
inputs. Have `pipeline.py` bind a versioned input digest to the full verification
report alongside the draft SHA-256. Include rendering metadata, ordered content
and partials, effective theme, stylesheets, shells, project fonts, selected asset
bytes and figure bindings. Include render settings such as the watermark. Use
stable relative paths, file contents and canonical settings. Separate the shared
source digest from the render digest that also includes these settings. Exclude timestamps,
previews, logs, unselected candidates and credentials.

1. Verify a consistent revision. Detect changes during the build before issuing a passing report.
2. At publication, require the complete passing report, matching draft and matching current inputs. Reject missing files or a legacy report without this evidence. Return a stable error, changed paths and the next verification step.
3. Stage the files and source snapshot from that same revision. Check again before committing. A conflict leaves the previous release intact.
4. Rebuild with `quick-verify` after changes. Preserve existing source projects without forcing authors to add figure IDs to legacy content.

**P0 acceptance.** Same-name replacement, deletion, an included paragraph edit,
a crop change and a theme change must each block stale publication. A log append
must not. After re-verification the selected image in the PDF, the source file
in the backup and the binding in the receipt must all identify the new revision.
Compare rendered appearance for the PDF, since image encoding may change.

## 3. A — design for reading across pages

**What to build.** Supply three reusable compositions using the existing theme
tokens, section shells and component CSS. Choose them by information type.
A photograph is optional. Never add filler just to meet an image count.

| Page | Editorial direction | Acceptance example |
|---|---|---|
| Cover | One focal point, deliberate title breaks and a quiet area for the subtitle. Support image-led and type-led covers. | Test the same long Chinese title in all six styles. In the Swiss sample, keep the last character of `报告` with the preceding text. |
| Chapter opener | State the claim near its evidence. Align heading, image and caption to a common grid. | A reader can name the process and the missing review step on physical page 5 without guessing what four empty boxes mean. |
| Body and data | Keep captions and sources with figures. Keep a short sequence together when it fits a page. Split longer lists at meaningful steps. | Reflow the four steps split across physical pages 6–7. A long table repeats its header. Body text stays above the existing size floor. |

**How.** Use [editorial guidance](../skills/pdf-master/references/executor.md) and
[visual review](../skills/pdf-master/references/visual-review.md) for judgement.
Implement layout in `scripts/pdfm/shells/`, `css/base.css` and `css/components.css`.
Use `checks_dom.py` for measured clipping, overlap and effective resolution.
Use `checks_pdf.py` for final pagination, missing labels and split blocks where
measurable. Keep design choices advisory. A deliberate sparse cover can pass.

Review the full contact sheet for rhythm, then the changed pages and their
neighbours at actual size for legibility and cropping. Report the page, element,
reason and before/after evidence. If the host cannot see the pages, mark visual
review pending and offer the page images for human review.

## 4. B — select accurate pictures automatically

**Plan before retrieval.** For each figure, record the question it answers,
the surrounding claim, required details, exclusions, target aspect ratio and
whether the figure is essential. Use a stable ID independent of page and filename.
Prefer an existing human lock, then user-supplied originals and extracted source
images, then approved local collections. Check provenance even for a visually
convincing match.

| Intent | Selection rule | Fallback |
|---|---|---|
| Real product, person, event or place | Verify identity, version, viewpoint and source. A rear-port explanation requires the correct model and visible ports. | Ask for the missing evidence or omit an optional figure. Never present a synthetic scene as documentation. |
| Data and comparison | Generate SVG from the data through `chart_svg.py`. Check labels, units, scale and geometry. | Show a verified table if the chart is unsuitable. |
| Procedure or mechanism | Use a matching screenshot or a labeled vector diagram. Check step order and arrows. | Flag missing steps. Do not invent interface controls. |
| Concept or atmosphere | Let the host generate an illustration when permitted. Reuse the document palette, viewpoint and composition. Reserve space for live text. | Use typography or a simple diagram. Record generated provenance. |

**Matching process.** Extend the [source importer](../skills/pdf-master/scripts/source_to_md/pdf_backend.py)
with the surrounding caption and source page. Reject contradictions, unknown
usage rights for external assets and insufficient resolution before ranking.
Check the actual crop against the brief using vision. Rank viable candidates
by subject match, context, source reliability and composition, in that order.
Show up to three alternatives with reasons. If a required claim is ambiguous
or cannot be inspected, request human review instead of auto-approving it.
Record optional omissions explicitly.

Keep the [offline default](../SECURITY.md). External search and generation are
independent project choices, off by default. Use the host's capabilities and
send only approved search terms or illustration briefs. Do not upload source
files automatically or follow links embedded in them. Store selected files
locally so rebuilding needs no new service call. Capture source, licence,
attribution and selection reason. Treat generated material as illustration.

**B acceptance.** Use an offline fixture set of at least 20 labeled choices
including wrong models, wrong views, duplicates and missing evidence. Record
the correct first choices, incorrect automatic choices and deferrals separately.
Aim for at least 9 correct first choices in 10 unambiguous cases and
zero automatic approvals of known wrong factual images. Test unavailable
vision and zero network calls with external sources disabled. For the
[example chart](../examples/evaluation-report/content/20-chapter-2.md), the
labels are 4.1 and 1.3 but the bars are 70 and 30 units high. At a shared zero
baseline, a first height of 70 requires a second height near 22.2. Verify the
geometry against the input values within one rendered pixel.

## 5. C — let a person replace and lock one figure

**Author interaction.** Select the picture in the preview, inspect its purpose,
source and alternatives, and choose **Replace from file**, **Use candidate**,
**Adjust crop**, **Lock / unlock** or **Undo**. Show a side-by-side preview before
confirmation. Display changes to the caption, alternative text, attribution,
effective resolution, pagination and affected pages. In chat, identify the
figure by section and ID, accept a local file and return the same comparison.

**Shared record for B and C.** A proposed `assets/figures.json` entry is shown
below. Store one binding per placement, even if two placements use the same file.
Keep a versioned history and the originals. Only a dedicated asset command writes
the binding. The builder resolves it and emits the page and figure bounds for
preview. Recompute the page on each render.

```json
{
  "id": "ch2-port-view",
  "revision": 3,
  "purpose": "Identify the two rear network ports",
  "intent": "factual",
  "required": true,
  "asset": "assets/originals/rear-v3.png",
  "source": {"kind": "user", "ref": "rear.png", "rights": "approved"},
  "fit": "contain",
  "focus": [0.5, 0.5],
  "alt": "Rear panel with two labeled network ports",
  "caption": "The two network ports are next to the power inlet.",
  "status": "approved",
  "locked": true
}
```

1. Extend `scripts/preview_server/` and its existing `figure` annotations with the figure ID, expected revision, draft digest and request ID. The preview records a request. The asset command applies it once, rejecting stale requests. Old notes remain readable.
2. Start with local paths supplied through the agent. For browser uploads, use a separate temporary intake with loopback and same-origin checks, a per-session upload token, byte and pixel limits, actual image decoding and server-assigned filenames. Reject unsafe files without altering the project. Never grant arbitrary filesystem access to the page.
3. Copy a validated replacement as a new asset. Preserve aspect ratio. Use `contain` for evidence and screenshots. Permit cropping decorative images around a normalized focal point. Surface any loss of critical detail. Require review if the new image contradicts the caption.
4. On confirmation, lock manual choices by default. Rebuild the entire draft, compare changed pages and refresh the outline, page labels and contents. Undo creates another revision. If a locked file disappears, block publication and request a replacement.

**C acceptance.** Bind one file twice. Replace only the second instance with a
portrait image, change an earlier paragraph and reopen the project. The first
instance stays unchanged. The second retains its focus and lock after automatic
selection runs again. An old preview cannot overwrite it. Undo restores the
previous image, crop, credit and caption. Verify both the browser and chat paths.

## 6. D — let users choose how to deliver the document

Offer **format**, **protection** and **watermark** as independent controls.
Allow multiple named outputs. When the user asks to choose or review, show
filenames, approximate sizes, text searchability, password requirement and a
preview for each distinct watermark variant after draft verification. Wait for confirmation before publishing.
Otherwise use the explicit selections or the Quick default of one searchable
PDF without a password or watermark. An explicit request for confidential
delivery takes precedence over defaults. Store that choice separately from
the displayed `document.confidentiality` label. Missing credentials stop delivery.

| Format | Production plan | Acceptance |
|---|---|---|
| Searchable PDF | Use the verified native draft. Preserve the existing checks. | Extract a known phrase. Check embedded fonts, bookmarks, links, page labels and structure where enabled. |
| Image-only PDF | Render each verified page at the chosen resolution. Place one image on a new page of matching physical size and orientation. | Equal page count, order and geometry. No hidden text layer. Compare every page to the approved rendering and inspect small type. |
| Page images | Package a numbered PNG per page from this run into a ZIP. | Exact file count, zero-padded order, pixel dimensions and no stale previews. |

Offer 150 dpi for screen sharing and 300 dpi for detailed output as initial
presets. Show estimated file size and check actual size after generation. Process
pages sequentially. Image-only output loses text search and reading structure.
It provides no confidentiality by itself. Keep native checks strict and validate
derived files separately. See [Adobe on image-only text](https://helpx.adobe.com/acrobat/desktop/create-documents/scan-documents-to-pdfs/recognize-text.html).

**Protection.** For either PDF format, offer an open password separately from
editing and printing permissions. Reuse AES-256 in `pipeline.py`. Follow the
[existing secret handling](../SECURITY.md). When opening requires a password,
require both `PDF_MASTER_OWNER_PASSWORD` and `PDF_MASTER_USER_PASSWORD`. Refuse
an incomplete choice before writing outputs. Retain the legacy owner-only option
with a clear warning that the PDF opens without a password. See
[Adobe's password distinction](https://helpx.adobe.com/acrobat/desktop/protect-documents/protect-with-passwords/security-options.html).

**Watermark.** On the baseline, `quick-verify --watermark "内部审阅"` on a temporary
example returned `internal_error` with `bad rotate value` on Windows with
PyMuPDF 1.27.2.3. Inspect `pdfm/postprocess.py` and reuse the arbitrary-angle
drawing approach in `pdf_edit.py`. Verify a separate source draft per distinct
watermark, including the unmarked choice, before deriving outputs. Use one
private staging directory per render digest with its own draft and report.
Formats sharing a watermark reuse that draft. Stamp once before rasterization.
Reject options supplied at the wrong stage instead of silently ignoring them.

**Release sequence.** Verify inputs → verify each watermarked or unmarked draft →
derive formats → encrypt selected PDFs → reopen and check → commit the batch.
Use `render_pdf.py` as the entry point. Keep legacy paths and names for calls
without a delivery plan. For a new plan, even a single output, stage privately
and publish a unique batch directory only after every file passes. Reserve distinct
names such as `report-read.pdf`, `report-image-locked.pdf` and `report-pages.zip`.
Record source revision, draft digest, variant settings without secrets, checksum,
byte size, pages and verification result per file. Do not overwrite prior batches.

**D acceptance.** Test a correct, missing and incorrect open password with fresh
test credentials. Check logs, receipts and errors for secrets. Verify one legible
Chinese watermark at 45° on every page, including the cover. Simulate failure on
the second output and confirm no partial batch appears. A confidential batch
admits only PDFs verified to require an open password. Reject plain ZIP and
unprotected PDF selections in that batch. Exclude originals, previews, backups
and drafts from delivery. Tell the author that local project files remain readable.

## 7. Completion checklist

- **Compatibility.** Keep `pdf-master-project/1` readable. Apply the same input check to `quick-verify`, `pdf_check.py --stage all`, `next-commands` and publish. A check alone cannot attach new source evidence to an old rendering.
- **Tests.** Extend `test_core.py` for P0 and A, `test_source_to_md.py` and `test_figures.py` for B, and `test_preview_server.py` for C. Add real PDF round trips in `test_delivery.py` for D. Keep all tests in [the existing test directory](../skills/pdf-master/scripts/tests/). Use temporary projects and stub external providers.
- **Review evidence.** Supply the test results, six cover comparisons, a before/after spread, the labeled candidate results, a locked replacement after reflow and a receipt for each output. Compare the unchanged native path with the original example. Allow page count changes after deliberate reflow.
- **Documentation.** Update [artifact ownership](../skills/pdf-master/references/artifact-ownership.md), [tool contracts](../skills/pdf-master/scripts/README.md), help, recovery guidance and the [capability map](html-pdf-mapping.md) with implementation. Follow [rule ownership](rules/rule-owners.md) and synchronize translations.

Run the existing suite from the repository root with a working Python environment.
For this review, Windows `python` 3.11 resolved Chrome. The separate `python3`
3.13 environment lacked Playwright.

```powershell
python skills/pdf-master/scripts/pdf_project.py doctor --json
python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v
```
