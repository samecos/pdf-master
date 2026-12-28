# Island Line

[Read the PDF](island-line.pdf) · [Rebuild from the repository root](../../README.md#quick-start) · [Preview the pages](../../docs/images/island-line-spread.jpg)

This fictional review follows a ferry from North Quay to Pine Harbour. The
passenger counts are simulated. The PDF next to this file is the reference
edition. Each local rebuild writes to `build/` and publishes to `exports/`.

| To change | Start here |
|---|---|
| Cover title and subtitle | [Cover](content/00-cover.md) |
| Reading notes under the generated contents | [Contents](content/01-contents.md) |
| Illustration caption and two-column text | [The crossing](content/10-crossing.md) |
| Totals, captions and interpretation | [A summer peak](content/20-boardings.md) |
| Fonts, colours and page layout | [Theme](theme/theme.json) and [local styles](theme/overrides.css) |

## Recreate the chart

[Monthly boardings](assets/charts/boardings.json) are in thousands. The twelve
months add up to 100,000 boardings. June, July and August account for 45,000.

If you edit the data, update the totals and prose in [the chapter](content/20-boardings.md).
Run both commands from the repository root to regenerate [the SVG](assets/charts/boardings.svg)
and check its geometry before rebuilding the PDF.

```bash
python skills/pdf-master/scripts/chart_svg.py examples/island-line --type bar --data assets/charts/boardings.json --width 560 --height 245 --value-labels --unit "Boardings (thousands)" --data-size full --out assets/charts/boardings.svg --json
python skills/pdf-master/scripts/chart_svg.py examples/island-line --type bar --data assets/charts/boardings.json --width 560 --height 245 --value-labels --unit "Boardings (thousands)" --data-size full --verify assets/charts/boardings.svg --json
```

## Artwork

The built-in ImageGen tool generated the two illustrations for this example.
The project includes both as JPEGs. The cover uses the `assets.cover_image`
entry in [project.json](project.json). The chapter references the lighthouse
directly in Markdown.

<details>
<summary>Ferry cover prompt</summary>

[View the ferry illustration](assets/crossing.jpg)

> Create an original, edge-to-edge square illustration, at least 1536 by 1536 pixels, for the front cover of a fine independent travel journal. Artwork only. A little white double-deck passenger ferry with a vermilion funnel and dark hull is halfway across a deep petrol-blue sea, traveling to the right, seen from high up in three-quarter view from behind. The white wake sweeps down and out through the bottom left corner in one glorious bright curved gesture taking up a large part of the foreground, with many fine streaks of foam and vigorously carved waves. The boat is clearly legible at thumbnail size, 24% of image width. Distant coastal mountains in overlapping jagged silhouettes of muted jade, pale dusty turquoise and nearly black marine blue cut into a warm ivory sky. A single large flat vermilion disc of sun in the upper right sky, just above the mountains. A tiny flock of 3 dark seabirds. The lower two thirds are ocean. Graphic, exquisite midcentury Japanese woodblock meets a vintage screenprinted maritime travel poster, confident and spare, few tight flat ink colours, organic edges, tactile fine dry-ink grain, timeless and sophisticated, high contrast between the near-black teal ocean and the bone-white wake. No text, no writing, no letters, no numbers, no frame, no border, no mock-up, no typography, no logos, no watermark.

</details>

<details>
<summary>Headland illustration prompt</summary>

[View the lighthouse illustration](assets/headland.jpg)

> A very wide panoramic 2.4:1 landscape, at least 1800 pixels wide, for an illustrated maritime journal. Edge-to-edge artwork only. An original travel print in a striking limited colour palette of deep inky petrol blue, warm ivory paper, dusty jade and vermilion. A tall warm white lighthouse with a vermilion red cap and small red-roof lighthouse keeper’s cottage perched on a rugged rocky headland on the RIGHT third, with windswept dark coastal pines. View from out on the water. Horizontal glints on teal water in foreground, receding stacks of layered blue-green islands in the distance to the left, tiny dark seabirds in a pale ivory sky. No sun, no people or boats. Bold flat composition. Exquisite midcentury Japanese woodblock meets vintage screenprinted maritime travel poster, visible fine-grain tactile dry ink on paper and carved marks, high contrast, minimal and elegant rather than cute. No text, no letters, no numbers, no frame, no border, no signs, no mock-up, no typography, no logos, no watermark.

</details>
