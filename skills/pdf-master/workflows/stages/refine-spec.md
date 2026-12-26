---
description: Planning stage between the Design Spec gate and the lock, for a planned outline and binding figure list.
---

# Refine Spec Stage

> Runs only when `Spec Refinement: true`. It deepens what must be planned; it never adds a restriction.

## When to Run

After Gate 1 and before `compile-lock`, in Guided Mode, when the spec sets `Spec Refinement: true` — which the Strategist sets for a planned outline, a binding figure list, or an explicit user request for a detailed plan.

## Procedure

1. Re-read `design_spec.md` and the Stage-2 receipt.
2. For `Outline Mode: planned`, write the full `§IX` roster: per section the number, id, role, title, the claim it makes, the evidence it uses, and its figures. Use [`plan-core.md`](../../references/plan-core.md).
3. Write `§VIII` for every figure that must exist before authoring, marked `(binding)`, and list figures the Executor may create as free.
4. Leave every unrestricted dimension out. Refinement may not turn a preference into a lock, and may not change a confirmed value.
5. Run `compile-lock` and continue to Gate 2.

## Output

A `design_spec.md` whose planned sections are executable, and a lock whose receipt shows the same restricted fields as before refinement plus the roster.
