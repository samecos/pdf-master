# Rule Owners

One owner per cross-file rule. The owner states the rule in full; every other file
links to it or points to it. Update this table in the same change that moves a rule.

| Cross-file rule | Owner (authoritative file) | Notes |
|---|---|---|
| Content contract | [`references/shared-standards.md`](../../skills/pdf-master/references/shared-standards.md) | Canonical authoring form and boundaries tools cannot judge; checkers report against it |
| Editorial craft | [`references/executor.md`](../../skills/pdf-master/references/executor.md) | Argument, structure, rhythm, visual restraint, writing rules; also owns the Executor bundle, mode/style leaf selection and resume loading rules, and the local-borrowing meaning of a complementary style |
| Visual review | [`references/visual-review.md`](../../skills/pdf-master/references/visual-review.md) | Opt-in visual-review rubric, draft-binding prerequisites, contact-sheet and full-size page inspection protocol, and review result schema; craft rules stay owned by `references/executor.md`, stage steps by `workflows/stages/visual-review.md` |
| Routing | [`workflows/routing.md`](../../skills/pdf-master/workflows/routing.md) | Sole route and profile selector; §6 also owns the brief-cue / named preset id / custom style-input classification and preset-id to index-root resolution; route documents own their steps |
| Vocabulary | [`scripts/pdfm/data/vocabulary.json`](../../skills/pdf-master/scripts/pdfm/data/vocabulary.json) | Enforced by `pdfm/vocabulary.py`, `builder.py` and the checkers; `references/components.md` is a map, `pdf_project.py components --json` prints it |
| Token schema | [`scripts/pdfm/tokens.py`](../../skills/pdf-master/scripts/pdfm/tokens.py) | Defaults, validation and CSS projection; `references/template-designer.md` documents the shape for template authors |
| Component CSS | [`scripts/pdfm/css/components.css`](../../skills/pdf-master/scripts/pdfm/css/components.css) | Base styling with tokens; `base.css` holds page and type base; theme layers restyle through `var(--...)` only |
| Shells | [`scripts/pdfm/shells/`](../../skills/pdf-master/scripts/pdfm/shells/) | Built-in Jinja2 shell per section role; a layout workspace or project `theme/layout/<role>.html` overrides it |
| Tool contracts | [`scripts/README.md`](../../skills/pdf-master/scripts/README.md) | Commands, flags, receipts, exit codes, environment variables; `--help` and the code confirm details |
| Failure recovery | [`workflows/governance/failure-recovery.md`](../../skills/pdf-master/workflows/governance/failure-recovery.md) | Recovery matrix, stop/continue rules, resume map |
| Artifact ownership | [`references/artifact-ownership.md`](../../skills/pdf-master/references/artifact-ownership.md) | Who writes each project file, what regenerates it, ownership invariants |
| Style pairing | [`workflows/stages/style-pairing.md`](../../skills/pdf-master/workflows/stages/style-pairing.md) | Explicit style-parameter pairing triggers, Quick opt-in vs Guided Stage 1/2 pre-fill boundary, AUTO bundles vs Unrestricted, L1/L2/L3 surface fallback ladder and 4-question packing, apply/layer ordering and `content_plan` execution, Guided field mapping and apply timing. CLI flags/receipts/HTTP guards belong to `scripts/README.md`, preset-id root resolution to `routing.md` §6, confirmation gate surfaces to `confirm-surface.md` |

Related: [`ownership.md`](ownership.md) explains how to choose or change an owner;
[`prompt-layers.md`](prompt-layers.md) decides whether a rule belongs in a prompt or
in machine grammar. Repository conventions (this directory) own themselves.
