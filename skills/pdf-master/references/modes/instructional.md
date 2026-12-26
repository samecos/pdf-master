# instructional — Instructional Guide

## Intent

An instructional guide teaches the reader to do something: concept, example, practice. It optimises for correct, safe task performance, writing procedures as `steps`, verification as `checklist` and warnings as `callout`s. It refuses unexplained procedures and facts with nothing to practise on.

## Reader and use

A learner or practitioner at the point of need who often arrives through the table of contents at a single task. Afterwards they can perform the task, check the result and recover when it goes wrong.

## Structure

- `cover` — the capability the guide delivers and its audience.
- `toc` — generated from roles; learners navigate by task, so chapter titles name tasks.
- `frontmatter` — how to use the guide: scope, prerequisites, conventions, safety notice.
- `chapter` × N — one capability or task each, in learning order: concept, worked example, procedure, practice, verification, troubleshooting.
- `appendix` — reference: a glossary in `defs`, comparison tables and troubleshooting.
- `colophon` — provenance and publication notes.

## Section rhythm

Procedure pages are airy: short lines, one action per step. Keep each procedure on one page where it fits; place a `callout` with `data-kind="warn"` or `risk` just before the step it guards. End each procedure with a `checklist`. Dense reference belongs in appendix tables; screenshots travel in a `figure` with a caption saying what to look for; `note` and `sidebar` hold asides.

## Openers and closers

The first page states what the reader will achieve and what they need beforehand. Each chapter closes with its `checklist` or a takeaway; the last points to the reference appendix or the next capability.

## Do

- Open each chapter with the outcome: "After this chapter you can…".
- Define each term at first use; collect them in an appendix `defs` list.
- Teach the concept, walk through one worked example, then let the reader practise.
- Write each procedure as one `steps` list, one imperative action per step.

## Do not

- Do not start with a procedure the reader has no concept for.
- Do not write procedures as prose or bullets, or pack two into one `steps` list.
- Do not bury a warning in a `note`, a `sidebar` or the chapter's end.
- Do not mix reference tables into the procedure; move them to the appendix.

## Pairs with

`standard`, `technical-deepdive`, `academic`; choose `technical-deepdive` for engineering or API guides.
