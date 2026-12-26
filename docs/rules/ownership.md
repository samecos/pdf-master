# Rule Ownership

Every rule that more than one file depends on has exactly one owner: the file that
states it in full. Other files link to that owner or use a one-line pointer. The
current mapping is in [`rule-owners.md`](rule-owners.md).

## How to decide the owner

1. If a tool enforces the rule, the enforcing machine source owns it —
   `scripts/pdfm/data/vocabulary.json`, `tokens.py`, the checkers.
2. If it defines what content may express, `references/shared-standards.md` owns it.
3. If it is editorial judgement (argument, structure, tone, design), the role prompt
   owns it — `references/executor.md` for authoring craft.
4. If it selects a route or profile, `workflows/routing.md` owns it.
5. If it describes tool behaviour, flags, receipts or exit codes,
   `scripts/README.md` owns it (the script is final authority for facts).
6. If it says who writes an artifact or what regenerates it,
   `references/artifact-ownership.md` owns it.
7. If it governs recovery after a failure,
   `workflows/governance/failure-recovery.md` owns it.
8. If it is a repository convention, it belongs in `docs/rules/`.

When two candidates fit, choose the shallowest file that can enforce or uniquely
define the rule, and record the choice in `rule-owners.md`.

## When two files state the same rule

1. Identify the owner using the list above and `rule-owners.md`.
2. Keep the full rule at the owner. Replace the other copy with a link or a single
   pointer sentence.
3. If the copies differ, the owner wins; correct the other file. For an enforced
   rule, correct the tools and tests first, then the prompt.
4. Deliver both edits in the same change; a duplicate left for later is drift.
5. If ownership is genuinely ambiguous, pick the owner, update `rule-owners.md`, and
   state the decision in the change.
6. If the rule must block, move it to machine grammar instead of adding a checker
   for a style preference (see [`prompt-layers.md`](prompt-layers.md)).

## Translations

A translated copy under `docs/zh/` or `README_CN.md` is never the owner. It mirrors
the English owner; on conflict the English file is canonical.
