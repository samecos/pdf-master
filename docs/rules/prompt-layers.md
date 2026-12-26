# Prompt Layers

Prompt content has three kinds. Each kind has one home; do not move a statement into
a layer that cannot own it.

| Kind | What it is | Where it lives | Enforced by |
|---|---|---|---|
| Craft guidance | Judgement: argument, structure, density, style, component choice, visual restraint | `references/executor.md` (Editorial Discipline, Writing Rules), `references/modes/`, `references/visual-styles/`, `references/strategist.md`, route and profile prose in `workflows/` | Nothing mechanical; the agent applies it |
| Authoring contract | Minimal canonical form and boundaries tools cannot judge | `references/shared-standards.md` (sections, frontmatter, Markdown, components, theme rules, page physics), `references/executor.md` ("must not do"), `scripts/README.md` (tool contracts) | Prompts state the canonical form; checkers report errors against it |
| Machine-enforced grammar | Exact allowed elements, attributes, classes, tokens, page formats and blocking rules | `scripts/pdfm/data/vocabulary.json`, `scripts/pdfm/data/page_formats.json`, `scripts/pdfm/tokens.py`, `builder.py`, `checks_static.py`, `checks_dom.py`, `checks_pdf.py` | The tools; violations are blocking errors or warnings |

The split is deliberate: `shared-standards.md` states the content contract and names
the machine source; exact markup, attribute lists and examples come from
`pdf_project.py components --json`, never from a second hand-written copy.
`references/components.md` is a map, not the authority. Token shape is implemented in
`tokens.py` and documented for template authors in
`references/template-designer.md`.

## When to move content out of a prompt file

- **To grammar** when a rule is deterministic, checkable and must block a bad
  document. Change `vocabulary.json`, `tokens.py` or the checkers, add or update
  tests under `scripts/tests/`, then reduce the prompt to the canonical form and a
  pointer. Never enforce a rule and restate it differently.
- **To `shared-standards.md`** when two prompts would otherwise repeat the same
  authoring rule; the others link to it.
- **To `scripts/README.md`** when the text describes a flag, default, receipt key or
  exit code; tool help and the script stay authoritative.
- **Out of a prompt** when it duplicates a checker, vocabulary or token definition,
  or belongs to another owner in `rule-owners.md`.

## What this rule does not permit

- Stating one rule in two files, or editing a prompt to "fix" a checker disagreement
  without changing the owner.
- Weakening a blocking checker or the vocabulary so an existing document passes.
- Turning prompts into a parallel specification of flags, schema or issue codes.
- Moving editorial judgement (tone, structure, design taste) into scripts, or
  deleting craft guidance because it cannot be machine-tested.
- Treating prompt text as a safety boundary: prompts reduce drift; machine grammar
  and checkers decide correctness.
