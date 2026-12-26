# Plan Core — Section Roster Craft

Load only for `Outline Mode: planned` (Guided Mode §IX) or when a Quick Mode document is long enough that the roster must be fixed before writing. For an unrestricted outline, do not load this file: the Executor designs while writing.

## 1. From Coverage to Roster

1. Write the document's one-sentence promise: what a reader can do or decide after reading it.
2. List the claims that must be true for that promise to hold. Each claim becomes one section (chapter or frontmatter section).
3. Order claims so each one earns the next: context before mechanism, mechanism before consequence, consequence before recommendation.
4. Add the structural sections: cover, table of contents, executive summary (when the document is longer than a brief), appendices for material that supports but does not advance, and a colophon.
5. Drop any section that repeats a claim another section already makes. A roster with nine chapters where six share a claim is a roster with four chapters and three appendices.

## 2. Section Row Anatomy

Each §IX row carries:

| Field | Meaning |
|---|---|
| `#` | Order in the document |
| `id` | `sec-<NN>` matching the file's numeric prefix |
| `role` | `frontmatter`, `chapter`, `appendix` |
| `title` | The section's name; not a sentence |
| `claim` | The one thing the section proves |
| `evidence` | Which sources or data carry it |
| `figures` | Figures the section needs, `(binding)` when they must exist before authoring |

## 3. Rhythm

- **Anchor sections** open a chapter with one idea and little else: a strong first paragraph, one number, or one figure.
- **Dense sections** carry tables, comparisons and evidence. Never place two dense sections back to back without a transition.
- **Breathing sections** close a chapter: what the reader should take away, and what the next chapter must resolve.
- Give every chapter an internal shape (claim, evidence, consequence). A chapter that is a flat list of facts needs a different claim or a different home.

## 4. Figure Planning

Plan a figure only when it shows a relationship prose cannot: a trend, a comparison across many items, a composition, a sequence, a spatial relationship.

| Relationship | Carrier |
|---|---|
| One number that matters | Sentence or `kpi-row` |
| Two to four headline numbers | `kpi-row` |
| Comparison of attributes | Table |
| Trend over time | Line or area chart |
| Ranking | Horizontal bar |
| Composition | Stacked bar or donut (few slices) |
| Bridge between two values | Waterfall |
| Sequence of milestones | `timeline` |
| Process | `ol.steps` |

Mark a figure `(binding)` only when the section cannot be written without it. Every binding figure needs a brief: what it shows, which data, which source.

## 5. Ids and Files

- File names: `NN-slug.md` with the numeric prefix equal to the roster order times ten (`00`, `10`, `20`, …) so a later insertion does not renumber everything.
- The section id derives from the prefix (`sec-10`). Never hand-write a different id.
- Chapter numbers, table-of-contents entries and page labels come from roles and tokens, never from the file name or the title.

## 6. Quality Test for a Roster

Read only the titles, claims and figure briefs, in order. Ask:

- Can a reader reconstruct the argument from this list alone?
- Does every claim have evidence?
- Is any section doing two jobs?
- Does the ending resolve the opening's question?

If any answer is no, fix the roster before writing a paragraph.
