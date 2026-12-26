# Contributing to pdf-master

## Ways to Contribute

- **Template workspaces** — a new style, layout, brand or deck, validated and proved
  on a throwaway project.
- **Tools** — fixes and improvements to the scripts under `skills/pdf-master/scripts/`.
- **Contracts and prompts** — corrections that make an agent more reliable.
- **Documentation** — guides and corrections that materially improve usage.
- **Bug reports** — a reproduction, the receipt, and what you expected.

## Setup

```bash
pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v
```

## Before You Open a Pull Request

- **Prompt and contract changes need an issue first.** `SKILL.md`,
  `workflows/*.md`, `references/*.md` and the template workspaces steer agent
  behaviour across every document. Discuss the change before writing it; restating a
  rule the tools already enforce rarely helps.
- **Tool changes need a test.** Every behaviour change in `pdfm/` or an entry script
  comes with a `unittest` case under `skills/pdf-master/scripts/tests/`.
- **Template workspaces need proof.** Run `template_tool.py validate` and render a
  throwaway project with the workspace applied; include the receipt summary.
- **Follow `docs/rules/`.** Prompt layers, one owner per rule, one language per file,
  and the code style the scripts actually use.
- **Generated artifacts are never edited by hand.** Fix the source, regenerate.
- **Translations and wording-only edits**: open an issue rather than a pull request;
  the Chinese documents under `docs/zh/` are synchronized translations with the
  English files as the canonical source.

## AI-Assisted Contributions

AI assistance is welcome — this project is built for agents. An unreviewed AI draft is
not a contribution: read the full diff, run the tests, and confirm the problem exists
before opening a pull request. Every factual claim in the description is yours.

## What We Do Not Accept

- Features that widen the content contract without a demonstrated need (see the
  admission test in `docs/project-positioning.md`).
- New runtime dependencies where the standard library or an installed package does
  the job.
- Changes that make a gate pass by weakening it.
