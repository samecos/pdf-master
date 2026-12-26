---
description: Generate PDF profile for reconstructing page images or scans as a native PDF with real text, in Quick Mode, on a vision host.
---

# Image to PDF Profile

> **Real text over a picture, never a screenshot skin.** One or more page images are reconstructed as native sections: text is selectable, tables are real tables, and only genuinely pictorial content stays raster. Requires a vision-capable host.

## 1. Boundary

- **Quick Mode only**, and only on a host that can read images. Without vision, stop and say so.
- **Never deliver a whole-page screenshot as the page.** A page whose only content is the source image is a failure unless it is a declared full-bleed picture page with no text in the source.
- **Fidelity to the source's words and numbers is binding.** Layout may be improved; content may not be invented or dropped.

## 2. Intake

1. Normalize the inputs into an ordered page roster under `sources/` (one image per page, named `p001.png`, `p002.png`, ...). Keep the original files; do not edit them.
2. `pdf_project.py init <name> --quick-generate --json` and `import-sources` for the images (they are copied and flagged as needing a vision host).
3. Write `analysis/reconstruction_inventory.json`: per page, what the page contains — title, headings, body text, tables, figures, and whether the page is a picture page.

## 3. Reconstruction

For each page, read the image and author a section:

- **Text** — transcribe exactly, including punctuation, numbers and units. Headings become the section title or `##`/`###`. Never paraphrase.
- **Tables** — rebuild as pipe tables with the same cells and alignment.
- **Figures** — if the figure is a photo or illustration, crop it from the source image into `assets/` (keep the original aspect ratio) and reference it with alt text. If it is a data chart, rebuild it from the transcribed numbers with `chart_svg.py`; if the numbers cannot be read with confidence, keep the cropped image and say so in the caption.
- **Picture pages** — a page with no text becomes `role: fullbleed` with the image, a short title and alt text.
- **Page breaks** — one section per source page with `break: none` for continuations, so the reconstructed pagination follows the source.

## 4. Verification (mandatory)

1. `pdf_project.py quick-verify "<project_path>" --json`.
2. Read `image_only_page` and `heading_text_missing`: an image-only page that is not a declared full-bleed page, or a heading that is not extractable text, is a reconstruction failure.
3. On a vision host, compare `validation/preview/pages/` with the source images once and fix transcription errors in one pass.

## 5. Delivery

Publish with `render_pdf.py --publish-draft`. Report which pages were reconstructed as text, which remain pictorial, and any figure whose data could not be read with confidence.
