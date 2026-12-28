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
2. Read `image_only_page` (`error`), `near_empty_page` (`error`), `blank_page` (`error`) and `heading_text_missing` (`error`): `image_only_page` fires on non-`cover`/`fullbleed`/`toc` pages where raster images cover at least 85% of the text content box and fewer than 12 non-chrome body characters remain after removing shell number/kicker/title text (pages made only of `figure.plate` plates are exempt). A screenshot page on a chapter or frontmatter page fails reconstruction; only a declared text-free picture page with `role: fullbleed` (§1, §3) is legitimately exempt from `image_only_page` and still must keep its title and alt text faithful.
3. Reconcile `analysis/reconstruction_inventory.json` (written in §2 as the agent's intake record — no script parses this file) against `build/manifest.json` and the rendered pages before trusting `heading_text_missing`: `heading_text_missing` checks headings present in `manifest["headings"]` on their mapped page in body text, so a source heading omitted from the Markdown entirely would never be listed. Confirm every source heading recorded in the inventory appears in `build/manifest.json` `headings` (or as its owning section `title`), add any omitted source heading to `content/` and re-run step 1, and confirm no non-picture inventory page corresponds to an `image_only_page`, `near_empty_page` or `blank_page` finding.
4. On a vision host, compare `validation/preview/pages/` with the source images once and fix transcription errors in one pass.

## 5. Delivery

Publish with `render_pdf.py --publish-draft`. Report which pages were reconstructed as text, which remain pictorial, and any figure whose data could not be read with confidence.
