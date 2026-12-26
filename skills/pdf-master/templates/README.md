# Template Resources

Four reusable kinds travel independently. Each is a **workspace directory** with a
manifest, optional CSS and kind-specific files. A project installs at most one
workspace per kind; kinds compose.

| Kind | Owns | Manifest | Installed into the project |
|---|---|---|---|
| `style` | visual direction: type scale, colour roles, component styling | `style.json` | tokens merged; `theme/style.css` |
| `deck` | a recurring document type: numbering, labels, starter sections | `deck.json` | tokens merged; `theme/deck.css`; `content/` skeleton on request |
| `brand` | identity truth: colours, fonts, logo, legal line | `brand.json` | tokens merged; `theme/brand.css`; `assets/brand/` |
| `layout` | page geometry and section shells (the page roster) | `layout.json` | tokens merged; `theme/layout.css`; `theme/layout/<role>.html` |

## Orthogonal contracts

- **Style** never carries identity (no logo, no legal text) and never fixes geometry.
- **Brand** never decides layout or document structure.
- **Layout** never decides colour or type family; it owns page size, margins, gutter
  and the shells that wrap each section role.
- **Deck** describes what a recurring document contains, not how it looks. Its
  skeleton files are starting points; they carry `<!-- pdfm:todo ... -->` markers
  that the static check reports until an author replaces them.

Token precedence when several kinds are applied together (later wins):

    defaults  <  style  <  deck  <  brand  <  layout

Re-applying a kind undoes that kind's previous token contribution first, so
switching styles never leaves stale values behind. Manual edits to `theme.json`
keys a template does not touch survive every apply.

## Workspace contract

    templates/<kinds>/<id>/
      <kind>.json        manifest (schema pdf-master-<kind>/1)
      <kind>.css         optional layer; token variables only, no @import, no hex colours
      README.md          human description: identity, when to use, do and do not
      roster/            layout only: one Jinja2 shell per section role, exactly one <h1>
      assets/            brand only: logo and identity files
      skeleton/          deck only: starter section files

## Selection boundary

Runtime discovery reads only `templates/<kinds>/<kinds>_index.json` and
`templates/local/<kinds>/<kinds>_index.json`. Never scan directories at runtime
and never resolve a bare name to a path. `template_tool.py reindex` is a
maintainer command that rebuilds the built-in index from the manifests on disk;
`template_tool.py register` copies a validated workspace into the local library
and adds its index entry.

## Design specification references

- `scaffolds/design_spec.md` — Guided Mode input, written from confirmed constraints only.
- `scaffolds/spec_lock_reference.md` — shape of the compiled lock.
- `schemas/` — JSON Schemas for the manifests and the index.
