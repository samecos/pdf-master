# academic — Scholarly Paper

**Workspace:** `templates/styles/academic/` (tokens and `style.css`)

## Identity
A sober title-and-paper look: Song-style serif body text justified with open leading, bold sans-serif headings (Segoe UI with static Chinese sans-serif bold faces such as Microsoft YaHei), and Kai-style pull quotes framed by hairlines. The palette is black and grey on white, with a muted blue reserved for links and no decorative accent colour. Chapters open with a centred title over a hairline, tables use the classic three-line form, and figures carry centred captions below the image.

## Composition rules
- Chapter numbering comes from the `numbering.chapter` token in `theme/theme.json` (which a `deck` layer may also set; `layout` and `style` do not own it); do not add chapter or heading numbers by hand.
- Place every figure caption below its image and keep table captions above the table, in small print.
- Use the three-line table form: strong top and bottom rules, one rule under the header, no row fills or vertical lines.
- Quote sparingly with the Kai-style pull quote for a key passage from a source or a central claim.
- Put methodological caveats, data notes and limitations in `p.note` small print rather than in the body.
- Keep paragraphs full and continuous; let headings divide sections, not bullet lists.
- Centre the cover title block and keep the cover to kicker, title, subtitle and metadata only.

## Do
- Keep the accent graphite and use the muted link blue only for actual hyperlinks.
- Use the ordered steps list only for a genuine procedure or method sequence.
- Cite every figure and table in the surrounding text and state the source in small print.

## Do not
- Do not add colour blocks, tinted panels, KPI banners or decorative icons.
- Do not use sans-serif body text, drop caps or italic display headings.
- Do not fill table header rows or add zebra striping.
- Do not place captions above figures or inside the image.

## Pairs with
`instructional`, `pyramid`
