---
description: Generate PDF profile for an existing PDF whose wording, order and coverage must stay 1:1 while layout and styling are redone.
---

# Beautify PDF Profile

> **1:1 text fidelity, new design.** The source PDF's wording, order and coverage are preserved; the layout, typography and visual system are rebuilt as a native pdf-master document. For an existing PDF whose visible pages must stay intact, use [`edit-native-pdf`](./edit-native-pdf.md) instead. For new content inspired by a reference, use plain Quick Mode with `inspect-reference`.

## 1. Boundary

- **Quick Mode only.** Confirmation requests stay inside this profile's own check, never Guided Mode.
- **Text is binding; design is unrestricted.** You may not reword, summarize, reorder, merge or drop source text. You may restructure heading levels, split a source page across sections, and design freely.
- **The conversion is the text authority.** The Markdown produced by `import-sources` from the source PDF is what must survive. If the conversion is wrong (garbled table, lost heading), fix the source material or the conversion first; never "repair" it by rewriting the document.

## 2. Intake

1. `pdf_project.py init <name> --quick-generate [--format <source format>] --json`.
2. `pdf_project.py import-sources "<project_path>" <source.pdf> --json`. The source PDF is content here, so it belongs in `sources/`. Note the produced `<stem>.md` and its manifest (`pages_without_text`).
3. If `pages_without_text` is non-empty, the source has scanned pages: stop and switch to [`image-to-pdf`](./image-to-pdf.md) for those pages, or tell the user which pages cannot be converted.
4. Read the Markdown once and record what must survive: heading sequence, every number, tables, captions, footnotes and legal lines.

## 3. Authoring

1. Map each source heading to a section or a `##`/`###`, in source order. A section break may fall between source pages; a heading may not move relative to its text.
2. Convert source tables to pipe tables with the same cells. Convert source figures to figures: reuse an extracted image when the conversion produced one, otherwise rebuild a data figure from the source's own numbers with `chart_svg.py` — never invent data.
3. Apply a style and layout as in Quick Mode. Design decisions that do not change text are unrestricted.
4. Keep source captions, footnotes and legal lines verbatim.

## 4. Fidelity Check (mandatory, before publish)

```bash
python3 "${SKILL_DIR}/scripts/build_document.py" "<project_path>" --json
python3 "${SKILL_DIR}/scripts/beautify_check.py" "<project_path>" --source sources/<stem>.md --json
```

`beautify_check.py` compares the source Markdown with the built document and fails on a changed heading sequence or order (`heading_set_changed`, `heading_order_changed`), a changed number multiset after symmetric exclusion of builder auto-furniture (`numbers_missing` or `numbers_extra`), or a text volume (`char_ratio`) outside `0.97–1.08` of the source (`text_volume_changed`). Source Markdown is parsed with the same markdown-it engine as the builder, so fenced and indented code blocks and escaped `\#` lines are not headings while numbers inside code blocks still count, pipe delimiter rows add no text, and image `alt` text stays out of body text. It writes `analysis/beautify_inventory.json` and `validation/beautify_report.json`.

- A failure means the heading sequence, number multiset or text volume differs from the source conversion: first check whether the source Markdown conversion or the checker's furniture accounting distorted the comparison. Never edit `content/` wording, drop source text or pad `content/` just to move `char_ratio` into `0.97–1.08`, and do not relax the ratios to make a failure pass. When the conversion or the checker is the cause, fix the conversion or checker and re-run `import-sources` / `build_document.py`; when the authored text genuinely omitted, added or altered source content, restore the exact source wording in `content/`, rebuild and re-run. Report any genuine source element you could not carry over verbatim with the reason instead of editing `content/` to chase the metric.
- Then run `pdf_project.py quick-verify` and the bounded visual check of Quick Mode §4.
- Report both receipts. A document that passes the design gate but not the fidelity gate is not deliverable.

## 5. Delivery

`render_pdf.py "<project_path>" --publish-draft --json`, then report the published PDF, the fidelity ratio, and any source element you could not carry over verbatim (with the reason).
