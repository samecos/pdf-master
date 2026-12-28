# spec_lock — reference shape

> Produced by `pdf_project.py compile-lock`. Never edit by hand; fix `design_spec.md`
> and recompile. This file shows the shape only.

schema: pdf-master-spec-lock/2
generated: 2026-01-01T09:00:00+08:00
source_sha256: 0000000000000000000000000000000000000000000000000000000000000000
outline_mode: unrestricted

## locked

- Document Title: 示例文档
- Primary Language: zh-CN
- Page Format: A4
- III.Mode: pyramid
- III.Visual Style: swiss-minimal

## unrestricted

- Color Scheme
- Typography System
- Page Geometry
- Figure & Image Usage
- Component Usage
- Figure Resource List
- Section Roster

## forbidden

- (none)

## applied_layers

- kind: style
  id: swiss-minimal
  root: /abs/path/to/templates/styles/swiss-minimal
  fixed_tokens: color.accent, typography.body.family, typography.body.size
  installed: theme/style.css

Notes on the shape (owned by `scripts/README.md` `compile-lock` contract):

- `§III` lock keys are canonical (`III.Mode`, `III.Visual Style`, `III.Color Scheme`,
  `III.Mode Notes`, `III.Style Notes`). `## unrestricted` lists `Mode`, `Visual
  Style` and `Color Scheme` independently, so locking `Color Scheme` alone still
  leaves `Mode` and `Visual Style` unrestricted. Custom style prose appears as
  `III.Visual Style: custom` or `custom: ...` with optional `III.Style Notes`.
- With no applied layers, `## applied_layers` contains `- (none)`. `applied_layers`
  is placed after `## forbidden`. Its `fixed_tokens` and `installed` entries come
  from each layer's actual written token paths and installed files in
  `theme/applied.json`; dimensions those token paths fix are omitted from
  `## unrestricted`.
