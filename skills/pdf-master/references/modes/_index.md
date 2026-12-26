# Modes — Index

A mode is a document's communication structure: section order, page rhythm and what the reader can do afterwards. Exactly one mode applies to a document, chosen from the closed set below. The mode decides structure and rhythm; the style decides how it looks (`visual-styles/_index.md`). Modes describe long-form documents — reports, whitepapers, proposals, manuals — not slide decks.

| Id | Intent | Use when |
|---|---|---|
| `pyramid` | Conclusion first: the answer leads, arguments follow by importance, evidence goes to appendices | Reports, proposals, whitepapers where the answer must land on page one |
| `briefing` | One decision per document: situation, complication, options, recommendation | Board memos, options papers, go/no-go recommendations |
| `narrative` | Story arc: context, tension, turning point, resolution | Incident reports, case studies, annual reviews, change stories |
| `instructional` | Teaching: concept, example, practice; procedures as `steps`, warnings as `callout`s | Manuals, guides, onboarding documents |
| `showcase` | Visual-led: large numbers, images, short captions; minimal prose | Highlights, product overviews, portfolios |

## 1. How to Choose

1. Start from what the reader must do afterwards: decide now → `briefing`; act on an answer → `pyramid`; understand what happened → `narrative`; learn to do something → `instructional`; scan and remember → `showcase`.
2. Choose one mode per document; a second job becomes a chapter, not a second mode.
3. Choose the mode first; then shortlist styles from the chosen leaf's "Pairs with" and `visual-styles/_index.md`.
4. A mode named in prose ("write this as a briefing") is a brief cue, not a preset selection: map it to the nearest id, say which id you chose, and never resolve it to a template workspace path.
5. In Guided Mode, record the id (or `custom` with a behaviour note) in §III of `design_spec.md`. Never write `mode` into frontmatter: the `shared-standards.md` §2.2 key set is closed.

## 2. What "Mode" Always Means

"Mode" here is always the communication mode. It is never the page format (A4, Letter; see `page-formats.md`), never the reading mode (`text`, `balanced`, `presentation` in `visual-intent.md`), and never the runtime mode (Quick Mode or Guided Mode).

## 3. Reading Only What You Need

Read this index once, select one mode, then open only the selected leaf. Never read all five leaves and never glob the directory.
