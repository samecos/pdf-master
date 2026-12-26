# Project Positioning and Capability Boundary

This document defines PDF Master's long-term position and the test for adding,
retaining or removing capabilities. It is product policy, not a feature list or an
execution manual. [`workflows/routing.md`](../skills/pdf-master/workflows/routing.md)
remains authoritative for current route selection; this document answers whether a
proposed direction belongs in PDF Master at all.

## 1. Positioning

> **PDF Master is an open-source, chat-driven workflow that lets an AI agent reason the argument into shape first, then design and produce a real PDF — selectable text, embedded fonts, bookmarks, a working table of contents, page numbers — with the human deciding at fixed gates. Its defining axis is document-native depth: more of the PDF's own structure, and an editable source behind every page.**

The input may be a topic, source material, data, one-off reference PDFs, brand
assets or an existing PDF. The main pipeline creates a new document — in one pass by
default (Quick Mode) or through lightweight constraint-first confirmation on request
(Guided Mode). Other routes and profiles inspect reference PDFs without mixing their
content, distil reusable style / layout / brand / deck workspaces, rebuild an
existing PDF's design while keeping its text 1:1, reconstruct page images as real
text, or edit an existing PDF without re-rendering it.

In form, PDF Master is a workflow — a "skill" — that runs inside any agent-capable
AI tool. It is not a model, a hosted document SaaS, or a replacement for a page
layout program. The workflow supplies document-specific reasoning, contracts and
quality gates; deterministic tools handle conversion, validation, rendering,
post-processing and repeatable file operations; the chosen model still sets the
quality ceiling.

The primary deliverable is a verified PDF draft plus the project that produced it:
content and theme the user can keep editing, evidence that the gates passed, and a
delivery receipt. Reusable workspaces, previews and validation artifacts are
first-class supporting products because they make the document controllable,
reproducible and reusable.

## 2. Product Thesis

A useful document has two layers: the reasoning that makes it worth reading, and
the construction that makes it usable. PDF Master owns both.

| Axis | Position | Product consequence |
|---|---|---|
| Logic first | Reason through the core message, the chapter spine and the evidence — in one pass by default, or with opt-in constraint confirmation | The structure is reasoned about, not inherited from source order, without heavy upfront ceremony |
| Native depth | A PDF is not a picture of a page; the question is how much of the PDF's own object model the result contains | Real text, embedded font subsets, bookmarks, labels, links, tagged structure, vector graphics |
| Honest editability | The source stays editable and the PDF is a faithful render, not a flattened image and not a promise of one-shot perfection | Trade-offs between fidelity, structure and portability stay explicit |
| User control | The workflow, the project state and the output belong to the user | Costs stay transparent, data stays local apart from chosen provider calls, no editor or platform becomes mandatory |

Raw PDF operators are too low-level for an agent to author reliably, and flat images
throw away everything a document is for. PDF Master therefore combines a
model-friendly authoring surface (Markdown plus a closed component vocabulary) with
deterministic compilation, a real print engine and direct package operations,
choosing the mutation contract that matches the user's intent.

The project's job is not merely to write a `.pdf`. It is to make a general-purpose
AI agent competent and reliable at document work while preserving the user's ability
to inspect, edit and own the result.

## 3. Target Users

- **An agent inside a harness** (Claude Code, MCode, Codex, CI) that must produce a
  document as part of a larger task, with a human reviewing the result.
- **A human author** who wants a first complete draft of a report, whitepaper,
  proposal or manual and will refine it afterwards.
- **A team** that produces the same kind of document repeatedly and needs its rules
  to travel as a workspace.

## 4. What PDF Master Owns

- The content contract: what an author may express and how it is checked.
- The page pipeline: build, render, page map, post-processing, checks, preview,
  publish — each deterministic and receipted.
- The project state that lets any session resume from files.
- The gates where a human decides, and the evidence shown at each gate.
- The template model: style, layout, brand and deck as independent layers.

## 5. What PDF Master Does Not Own

- The model, the harness, the browser, the fonts on the machine, the network.
- Research as a product: it uses the harness's own tools and records sources.
- Image generation, audio, translation, or any provider marketplace.
- The final judgement of whether the document is right. That is the human's.

## 6. Capability Admission Test

Evaluate every proposed capability in this order:

1. **User job** — what real document task does it complete?
2. **Core contribution** — does it deepen native PDF output, improve document
   reasoning, strengthen user control, or make delivery more reliable?
3. **Owned result** — what artifact, decision or quality property does it create or
   protect?
4. **Invariant** — what must remain unchanged, and what is allowed to change?
5. **Product layer** — core capability, integrated document extension, replaceable
   adapter, or repository tooling?
6. **Validation** — can success and failure be checked without a vague claim?
7. **Evidence** — is there a real need, a repeated workflow or a demonstrated failure
   that justifies the maintenance cost?

| Decision | Use when |
|---|---|
| Add or retain as core | It directly advances the document job or strengthens native depth, reasoning, user control or reliability, and needs document-specific contracts or validation |
| Retain as an integrated extension | It is optional, but its planning and output semantics are document-specific |
| Place behind a stable boundary | The service is general-purpose or provider-specific, while PDF Master owns the document-specific selection and output contract |
| Move to repository tooling | It maintains the repository, examples or contributor workflow rather than producing documents |
| Retire | It duplicates another authority, has no consumer, makes an unverifiable promise, or costs more maintenance than document value |

The number of files is not a reason to add or remove a capability. Ownership and
product value decide.

## 7. Non-Goals

PDF Master is not intended to become:

- A zero-setup, instant-document browser SaaS.
- A fully autonomous replacement for human judgement, or a system that promises a
  perfect final document in one shot.
- A general office assistant, research platform, image platform or provider
  marketplace.
- A complete page-layout application, a real-time collaboration service, or an
  arbitrary HTML-to-PDF conversion service.
- A PDF/A, PDF/X or PDF/UA conformance engine.
- An in-place upgrader that grafts inferred template structure onto existing files.
- A product-wide speed-first default that sacrifices document coherence, native
  structure or delivery reliability.

## 8. North-Star Outcome

> The user gives an AI agent a topic, source material, reference PDFs, a reusable
> workspace or an existing PDF. The agent reasons the argument into shape and
> designs in one pass — or pauses for lightweight constraint-first confirmation —
> and the workflow returns a coherent, verified PDF with real text, bookmarks, a
> table of contents and page numbers, plus enough local project state to read,
> refine, reuse or re-export it.

Future work should improve this outcome in this order:

1. Native depth, output correctness and delivery reliability.
2. Content reasoning, structure quality and visual coherence.
3. Reuse of styles, layouts, brands, decks and existing PDF assets.
4. Human review, correction and controlled iteration.
5. Additional formats, providers and convenience features that strengthen the first
   four.

## 9. Relationship to Other Documents

| Document | Responsibility |
|---|---|
| This document | Long-term position, promises, capability boundary, admission test |
| [`technical-design.md`](./technical-design.md) | Current architecture and implementation invariants |
| [`html-pdf-mapping.md`](./html-pdf-mapping.md) | Measured boundary of what the output contains, feature by feature |
| [`workflows/routing.md`](../skills/pdf-master/workflows/routing.md) | Current executable route selection |
| [`SKILL.md`](../skills/pdf-master/SKILL.md) | Load order, vocabulary, global discipline |
