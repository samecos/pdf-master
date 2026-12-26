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
| Embedded fonts | Native | Static fonts embed as Type0/CID subsets with `Identity-H` |
| Variable fonts | Approximate | Chromium falls back to Type3 outlines; text stays extractable. Reported as `font_type3` |
| CJK text | Native | Verified with SimSun, Microsoft YaHei, DengXian, KaiTi, FangSong, SimHei |
| Latin text | Native | Verified with Times New Roman, Arial, Georgia, Segoe UI, Consolas |
| Running header and footer | Native, untagged | Drawn after rendering with an embedded static font; real text, outside the structure tree |
| Drop caps, small caps, letter spacing | Native | CSS text features print as vector text |

## Structure and Navigation

| Feature | Label | Notes |
|---|---|---|
| Heading hierarchy | Native | One level-1 title per section; `heading_level_skip` warns on a jump |
| Bookmark outline | Native | Rebuilt from the manifest and page map; equality is checked (`outline_mismatch`) |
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
| Image clipping, rounded corners | Native | CSS `border-radius` and `clip-path` on figures |
| Tables | Native | Real text; header rows repeat; rows never split; zebra and compact variants |
| Transparency | Native | Via ExtGState |
| Diagrams from a DSL (Mermaid, Graphviz) | Out of scope | Author inline SVG or use a chart |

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
| Encryption | Native | AES-256 at publish; passwords from the environment only |
| Permissions | Native | Print, copy, annotate, modify, accessibility, form |
| Watermark | Native | Diagonal text drawn after rendering |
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
