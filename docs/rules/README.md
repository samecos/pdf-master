# Repository Rules

Maintainer rules for changing this repository. They govern how prompts, tools and
documentation are written and kept consistent; they are not runtime instructions for
authoring documents (those live in
[`skills/pdf-master/SKILL.md`](../../skills/pdf-master/SKILL.md)). Runtime route
selection stays authoritative in
[`workflows/routing.md`](../../skills/pdf-master/workflows/routing.md).

## When the rules apply

| You are editing | Apply |
|---|---|
| Prompt files — `skills/pdf-master/SKILL.md`, `workflows/`, `references/`, template `README.md` files | `prompt-layers.md`, `ownership.md`, `language.md`, `rule-owners.md` |
| Python under `skills/pdf-master/scripts/` — `pdfm/`, entry scripts, `pdfm/data/`, `pdfm/css/`, `pdfm/shells/`, tests | `code-style.md`, `prompt-layers.md` (grammar changes), `ownership.md` |
| Prose — `README.md`, `docs/*.md`, `docs/zh/`, `README_CN.md`, tool `README.md` | `language.md`, `ownership.md`, `rule-owners.md` |

`AGENTS.md` requires these rules when editing prompts under
`skills/pdf-master/references/`, Python under `skills/pdf-master/scripts/` and
prose; the table extends the same rules to sibling prompt files sharing those
contracts.

## Files

- [`prompt-layers.md`](prompt-layers.md) — craft guidance, authoring contract and
  machine-enforced grammar: where each lives and when to move content.
- [`ownership.md`](ownership.md) — one owner per cross-file rule; resolving duplicate
  statements.
- [`language.md`](language.md) — one language per file; quoted non-English content in
  English files; never hard-code the reply language.
- [`code-style.md`](code-style.md) — the conventions the Python tools follow.
- [`rule-owners.md`](rule-owners.md) — which file owns each cross-file rule.

## Precedence

- The canonical English file is authoritative. Translations under `docs/zh/` and
  `README_CN.md` are synchronized copies and never introduce policy.
- On conflict with a generic coding skill, `skills/pdf-master/SKILL.md` wins inside
  this repository. The rules here decide where a rule is written and who owns it.
- Generated artifacts are never hand-edited to disagree with their source.
