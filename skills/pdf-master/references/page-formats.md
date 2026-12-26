# Page Formats

Registered formats in millimetres (portrait). `--format` on `pdf_project.py init` and `page.format` in `theme/theme.json` accept exactly these keys; `orientation: landscape` swaps width and height.

| Key | Size | Typical use |
|---|---|---|
| `A4` | 210 × 297 | Default for reports, proposals, whitepapers, manuals |
| `A3` | 297 × 420 | Folded brochures, wide tables, posters read on a desk |
| `B5` | 176 × 250 | Manuals and books printed on B5 stock |
| `16k` | 185 × 260 | Chinese 16 开 documents and internal reports |
| `Letter` | 215.9 × 279.4 | North American correspondence and reports |
| `Legal` | 215.9 × 355.6 | Contracts and forms that need the extra length |

## Choosing

- Use the format the user, the source material or the destination (printer, binder, submission system) requires. When nothing states one, use `A4`.
- Match the format of a reference document only when the user wants the same physical result.
- Change margins, not the format, to give a dense document more room.

## Margin guidance

Margins are in millimetres in `theme/theme.json`. The text column must stay comfortable at the body size.

| Document | Top / right / bottom / left | Note |
|---|---|---|
| Long-form report (default) | 22 / 18 / 20 / 18 | Leaves room for the running header and footer |
| Dense technical manual | 18 / 15 / 18 / 15 | Wider column; keep body at 10 pt or more |
| Duplex book | 20 / 16 / 20 / 16, `gutter: 6` | Mirrored margins; set `running.mirror: true` |
| Presentation-style | 28 / 24 / 28 / 24 | Larger type, fewer words per page |

## Orientation

`landscape` is for wide tables, timelines and dashboards. A whole document in landscape is unusual; prefer a `fullbleed` or wide figure inside a portrait document when one page needs the width.
