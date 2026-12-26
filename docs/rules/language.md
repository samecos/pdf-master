# Language Rules

## One language per file

- Write each file in one language, matching its siblings and readers.
- English is the language of the canonical repository documents (`README.md`,
  `docs/*.md`, `docs/rules/`, the prompts in `skills/pdf-master/SKILL.md`,
  `workflows/` and `references/`, `scripts/README.md`), module docstrings and
  code comments.
- Simplified Chinese is the language of the synchronized translations
  (`docs/zh/*.md`, `README_CN.md`) and of the template workspace `README.md` files
  under `skills/pdf-master/templates/{styles,brands,decks}/*/`, whose siblings are
  all Chinese.
- Do not mix explanatory prose in a second language inside one file.

## Non-English text in an English file

Allowed only as quoted content a reader must see verbatim:

- trigger text — user phrases that select a route or confirm a value;
- sample values — fixture data, test inputs, example metadata;
- rendered labels — default numbering words, cover or page-label text;
- proper nouns — template display names, product names.

Rule wording, headings, explanations and comments stay English. Put a quoted sample
in an inline code span or fenced block so its status as content is clear.

## Chat reply language

Never hard-code the chat reply language in a prompt or a tool. `SKILL.md` tells the
agent to match the user's and the source's language; banners and reports are
localized at runtime. Keep enum ids, field names, issue codes, flags and file names
exact whatever the reply language.

## Translations

- A translated file starts with a line stating it is the synchronized translation of
  the named English file, that the English version is canonical, and links to it.
- Keep identifiers (ids, flags, issue codes, file names, enum values) and code
  blocks, commands and file names unchanged.
- Translate prose, headings and table text naturally; do not translate quoted sample
  content meant to be copied.
- A translation never changes policy. Change the English owner first, then sync.
