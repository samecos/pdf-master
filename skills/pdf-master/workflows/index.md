---
description: Maintainer-only registry of PDF Master's route and supporting-workflow inventory.
---

# Workflow Registry

Maintainer-only inventory for adding, moving or removing workflow documents. Runtime task execution does not consume this file.

## 1. Route Authorities

| ID | Class | Authority path |
|---|---|---|
| `generate-pdf` | Top-level route | Quick Mode (default) [`profiles/quick-generate.md`](./profiles/quick-generate.md) or Guided Mode (opt-in) [`generate-pdf.md`](./generate-pdf.md) |
| `create-template` | Top-level route | [`create-template.md`](./create-template.md) |

## 2. Supporting Documents

| ID | Class | Path | Parent / lifecycle slot |
|---|---|---|---|
| `beautify-pdf` | Fidelity profile | [`profiles/beautify-pdf.md`](./profiles/beautify-pdf.md) | Generate PDF, Quick Mode, 1:1 text with a new design |
| `image-to-pdf` | Reconstruction profile | [`profiles/image-to-pdf.md`](./profiles/image-to-pdf.md) | Generate PDF, Quick Mode, vision host |
| `edit-native-pdf` | Source-preserving profile | [`profiles/edit-native-pdf.md`](./profiles/edit-native-pdf.md) | Existing PDF, isolated workspace, `rebuilt=0` |
| `apply-template-workspace` | Template-input stage | [`stages/apply-template-workspace.md`](./stages/apply-template-workspace.md) | When an exact root is supplied or confirmed, or a named built-in style preset is resolved per [`routing.md`](./routing.md) §6 |
| `style-pairing` | Style selection stage | [`stages/style-pairing.md`](./stages/style-pairing.md) | Explicit style-parameter pairing/preview request (Quick opt-in before authoring, or Guided Stage 1/2 pre-fill); live workbench or offline/code/chat fallback |
| `topic-research` | Research stage | [`stages/topic-research.md`](./stages/topic-research.md) | Intake, gaps only |
| `refine-spec` | Planning stage | [`stages/refine-spec.md`](./stages/refine-spec.md) | Guided Mode, after Gate 1, before the lock |
| `resume-execute` | Control stage | [`stages/resume-execute.md`](./stages/resume-execute.md) | Guided Mode Step 6 resume |
| `verify-figures` | Quality gate | [`stages/verify-figures.md`](./stages/verify-figures.md) | Before `quick-verify` |
| `visual-review` | Quality gate | [`stages/visual-review.md`](./stages/visual-review.md) | Opt-in, after `quick-verify`, before publish |
| `live-preview` | Editor stage | [`stages/live-preview.md`](./stages/live-preview.md) | On request |
| `create-brand` | Template child | [`create-template/create-brand.md`](./create-template/create-brand.md) | Create Template |
| `create-style` | Template child | [`create-template/create-style.md`](./create-template/create-style.md) | Create Template |
| `create-layout` | Template child | [`create-template/create-layout.md`](./create-template/create-layout.md) | Create Template |
| `create-deck` | Template child | [`create-template/create-deck.md`](./create-template/create-deck.md) | Create Template |
| `failure-recovery` | Governance | [`governance/failure-recovery.md`](./governance/failure-recovery.md) | All routes |

## 3. Maintenance Rules

1. Add a top-level route only for a distinct artifact lifecycle and mutation model; synchronize [`routing.md`](./routing.md).
2. Register profiles, stages, governance files and Create Template children only in §2.
3. Keep commands and trigger procedures in the owning authority, not in this registry.
4. Keep this registry out of runtime load sets.
