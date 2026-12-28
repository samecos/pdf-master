# Paged HTML to PDF — Capability Mapping

What the delivered PDF actually contains, feature by feature, with the fidelity
label used throughout the project: `Native` (a real PDF feature), `Normalized`
(preserved in a simpler form), `Approximate` (visually close; verify), `Out of
scope`. Statements were measured on the reference environment and are re-checked by
`pdf_check.py` where a check is named.

## Text and Fonts

| Feature | Label | Notes |
|---|---|---|
| Selectable, searchable text | Native | Every page is real text; an image-only page is reported as `image_only_page` |
| Clipped or overlapping text | Checked | `text_clipped` and `text_overlap` are measured in the browser |
| Embedded fonts | Native | Static fonts embed as Type0/CID subsets with `Identity-H` |
| Variable fonts | Approximate | Chromium falls back to Type3 outlines; text stays extractable. Reported as `font_type3` |
| CJK text | Native | Verified with SimSun, Microsoft YaHei, DengXian, KaiTi, FangSong, SimHei |
| Latin text | Native | Verified with Times New Roman, Arial, Georgia, Segoe UI, Consolas |
| Running header and footer | Native, untagged | Drawn after rendering with an embedded static font; real text, outside the structure tree |
| Drop caps, small caps, letter spacing | Native | CSS text features print as vector text |

## Structure and Navigation

| Feature | Label | Notes |
|---|---|---|
| Heading hierarchy | Native | One level-1 title per section; `heading_level_skip` reports a level jump from shell `h1` (or the previous heading) as an error |
| Title line breaks | Native | Section titles and the cover title balance their lines; a single-character last line is reported as `title_last_line_short` (advisory) |
| Bookmark outline | Native | Rebuilt from the manifest and page map with level normalization and exact first-line destinations; equality is checked (`outline_mismatch`) and off-heading targets are flagged (`outline_dest_off_target`, warning) |
| Table of contents | Native | Generated with leaders, working links and printed page numbers; link targets are checked (`toc_link_mismatch`) |
| Page labels | Native | Roman, decimal and letter styles via PDF page-label ranges; ASCII prefixes only |
| Printed page numbers | Native | Drawn from the label regime; `page_label_mismatch` checks them |
| Internal links | Native | Anchors become named destinations; `broken_internal_link` checks resolution |
| External links | Native | URI annotations; `http://` is flagged as `insecure_link` |
| Cross-references with page numbers ("see page 7") | Out of scope | Not generated |

## Page Geometry

| Feature | Label | Notes |
|---|---|---|
| Page size and orientation | Native | A4, A3, B5, 16k, Letter, Legal; `page_size_mismatch` checks every page |
| Margins, gutter, mirrored margins | Native | From tokens; duplex uses `:left` / `:right` page rules |
| Named pages (cover, full-bleed) | Native | Zero-margin `@page cover` and `@page fullbleed` |
| Page breaks, odd-page starts | Native | `break: page`, `odd`, `none`; a blank verso before an odd start is intentional |
| Short sequences across pages | Checked | A steps, checklist or timeline sequence of up to four items that spans pages is reported as `sequence_split` (advisory) |
| Widows and orphans | Native | `orphans: 2; widows: 2`; suspected violations are reported from the PDF |
| Bleed and trim boxes | Out of scope | Chromium sets MediaBox and CropBox only |
| Safe margins | Checked | `text_outside_margins` reports text crossing the margins |

## Graphics and Data

| Feature | Label | Notes |
|---|---|---|
| Inline SVG | Native | Stays vector; text inside stays `<text>` |
| CSS shapes, rules, gradients | Native | Print as vector |
| Charts | Native | `chart_svg.py` emits token-coloured SVG with real text |
| Formulas | Approximate | `formula_svg.py` emits vector paths, not selectable text |
| Raster images | Native | Embedded as-is; effective resolution checked (`image_low_resolution`, `image_resolution_warning`) |
| Figure caption with its figure | Checked | The caption must be extractable (`caption_text_missing`); a figure that left the paragraph introducing it is reported as `figure_context_split` (advisory) |
| Image clipping, rounded corners | Native | CSS `border-radius` and `clip-path` on figures |
| Tables | Native | Real text; header rows repeat (`table_header_not_repeated`); rows never split; zebra and compact variants |
| Transparency | Native | Via ExtGState |
| Diagrams from a DSL (Mermaid, Graphviz) | Out of scope | Author inline SVG or use a chart |

### Figure bindings, crop and replacement

`assets/figures.json` (schema `pdf-master-figures/1`) binds each stable figure id — `data-figure-id` on the `<figure>`, or the auto id `<section-id>-fig-<ordinal>` — to one asset, its provenance, its plan and its crop (`fit`, `focus`, `aspect`). The builder resolves the record, so a bound asset becomes a recorded input of the build; content without a record builds unchanged. A missing bound asset is reported as `figure_asset_missing` (an error when the binding is locked). `pdf_project.py figures` lists the placements and `match-figures` ranks local candidates offline: nothing is approved without a vision response, and the network is never used. Charts from `chart_svg.py` are verified against their data within one pixel (`--verify`).

`figure_assets.py` is the only writer of the record. It replaces, crops, locks, unlocks and undoes one placement, writes a before/after comparison with a side-by-side PNG, and rebuilds the whole draft after an apply. `contain` shows the whole image; `cover` needs an explicit `aspect` and is emitted as one generated CSS rule in the built document (never an inline style), so the image is cropped around its focal point without distortion. Effective resolution is estimated from the pixels that stay visible; a low value or a large crop is warned, and cropping an evidence figure needs an explicit confirmation. A different image needs a vision verdict or a human confirmation before it is applied.

The preview page lists figures, uploads a replacement through a loopback-only intake (byte, pixel and decoding limits, a per-session token, server-assigned names), shows the dry-run comparison and records a request with the figure id, the expected revision and the draft digest. Only `figure_assets.py request <id>` applies it, once per request; a stale revision or digest is refused.

## Accessibility and Metadata

| Feature | Label | Notes |
|---|---|---|
| Tagged PDF structure tree | Native | Chromium `tagged` output; `not_tagged` is an error |
| Alternative text | Checked | `alt` on images and `role="img"` + `aria-label` on SVG are required by the vocabulary |
| Document language | Native | Catalog `/Lang`; `metadata_lang_missing` is an error |
| Title, author, subject, keywords | Native | From project metadata |
| Heading order | Checked | Skipped levels are reported |
| PDF/UA conformance | Out of scope | Not validated or claimed |
| PDF/A, PDF/X | Out of scope | No conversion |

## Delivery

| Feature | Label | Notes |
|---|---|---|
| Draft and published artifacts | Native | `build/draft.pdf` and `exports/<slug>.pdf` with a SHA-256 receipt |
| Draft bound to its inputs | Native | The report records a versioned input digest (`pdf-master-inputs/1`); publishing refuses a report whose inputs changed or that carries no record (`inputs_stale`, `inputs_unverified`) |
| Delivery plans and named outputs | Native | `render_pdf.py --plan` / `--deliver`: a searchable PDF, an image-only PDF or a page-image ZIP per output; a unique `exports/batches/<batch>/` with `delivery.json`; legacy publish paths unchanged |
| Image-only PDF | Normalized (no text) | Each verified page rendered at 150/300 dpi onto a page of equal physical size and orientation; page count, order and geometry match; no hidden text layer, bookmarks, links, labels or structure; validated on reopen (`derived_output_invalid`) |
| Page images | Native | Zero-padded `page-001.png` … at 150/300 dpi in a ZIP; exact entry count, order and pixel dimensions are checked; never previews |
| Confidential delivery | Native (policy) | Stored separately from `document.confidentiality`; only open-password PDFs are admitted; ZIP, unprotected and owner-only outputs are rejected; missing credentials stop delivery |
| Delivery review | Native | `--review` verifies the drafts and returns filenames, estimated sizes, text searchability, password requirement and a preview without publishing |
| Local project readability | Note | A batch contains only delivered files; originals, previews, backups, drafts and staging stay local and readable, and the receipt says so |
| Open password vs permissions | Native | AES-256; `open-password` requires both environment passwords, blocks page access without one and rejects a wrong password; permission bits are checked on reopen; `owner-only` opens without a password and warns |
| Permissions | Native | Print, copy, annotate, modify, accessibility, form |
| Watermark | Native, untagged | One centred 45° text stamp per page including the cover; one verified draft per distinct watermark, stamped before rasterization |
| Source-preserving edits | Native | `pdf_edit.py`: metadata, outline, page numbers, watermark, merge, split, extract, rotate, reorder, redact, labels |
| Tagged structure after page-rebuilding edits | Lost | Merge, split, extract, delete and reorder drop the structure tree; the tool reports it |
| Form fields, JavaScript, embedded media | Out of scope | Not produced |

## How to Re-Measure

```bash
python3 skills/pdf-master/scripts/pdf_project.py quick-verify <project> --json
python3 -c "import fitz; d = fitz.open('<project>/build/draft.pdf'); print(d.get_toc()); print([f for p in d for f in p.get_fonts(full=True)][:8])"
```

The report's `pdf` stage re-checks page geometry, fonts, text on mapped pages, the
outline, links, labels, metadata, tagging and safe margins on every run.
