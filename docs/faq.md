# Frequently Asked Questions

**Why not plain HTML to PDF?** Arbitrary HTML has no contract. PDF Master compiles
Markdown plus a closed component vocabulary into project-canonical paged HTML and
checks contract, layout and the rendered PDF. See
[technical-design.md](technical-design.md).

**Does it need a browser, and which one?** Yes: a Chromium-family browser, no
pure-Python fallback. Order: `PDF_MASTER_CHROMIUM`, Playwright's Chromium, Chrome,
Edge, the Playwright cache; `doctor --json` reports it. For
`browser_unavailable`, install Chrome or Edge, run `playwright install chromium`,
or set the variable.

**Which fonts are safe, and what does the Type 3 warning mean?** Static fonts embed
as Type0/CID subsets. Variable fonts degrade to Type 3 outlines (still extractable)
and warn `font_type3`; replace them with a static family. `doctor --json` lists
static families; see [html-pdf-mapping.md](html-pdf-mapping.md).

**How do I change page size or margins?** Edit `theme/theme.json`: `page.format`
(A4, A3, B5, 16k, Letter, Legal), `page.orientation`, `page.margin` (`top`,
`right`, `bottom`, `left`, mm), `page.gutter`; `init --format` sets the start.

**How do I add a logo?** The cover shell renders `assets.logo`. A brand workspace
supplies it: `template_tool.py apply <project> --brand "<root>" --json` copies its
assets to `assets/brand/` and records them in `project.json`. Elsewhere, put the
file in `assets/` and reference it from a section. See
[templates/README.md](../skills/pdf-master/templates/README.md).

**Why does publish refuse?** `--publish-draft` refuses a missing report
(`report_missing`), non-`passed` report (`report_not_passed`), missing draft
(`draft_missing`) or changed draft hash (`draft_stale`). Re-run `quick-verify`;
never edit `validation/report.json`.

**Where do page numbers and bookmarks come from?** A probe render links every
heading; the PDF's named destinations become the page map. TOC numbers come from it
and the final render must reproduce the map (`pagemap_unstable` otherwise).
Post-processing then rebuilds bookmarks, labels and running chrome from the
manifest, page map and tokens. [technical-design.md](technical-design.md) §4.

**Can it edit an existing PDF without rebuilding?** Yes: `pdf_edit.py`
(`edit-native-pdf`) never re-renders and supports info, metadata, outline, page
numbers, watermark, labels, merge, split, extract, delete, reorder, rotate, redact,
encrypt and decrypt. `-o` is required; existing outputs need `--force`; passwords
come only from environment variables. Merge, split, extract, delete and reorder
drop tagged structure.

**Does it do PDF/A or PDF/UA?** No. PDF/A, PDF/X and PDF/UA are out of scope.
Output is tagged (structure tree, `/Lang`, alt text), but PDF/UA is not validated
or claimed. See [html-pdf-mapping.md](html-pdf-mapping.md).

**How do I resume after an interruption?** Run
`pdf_project.py info <project> --json` and `next-commands <project> --json`. A
failed report resumes at `failed_step`; a passed report with a matching draft hash
can publish; Guided Mode resumes via
[resume-execute.md](../skills/pdf-master/workflows/stages/resume-execute.md). Map:
[failure-recovery.md](../skills/pdf-master/workflows/governance/failure-recovery.md).

**Why are inline styles forbidden?** The theme owns appearance; content owns
meaning. `style` attributes, raw colours and network resources are invalid; use
registered `data-*` attributes and tokens. See
[shared-standards.md](../skills/pdf-master/references/shared-standards.md).

**How do I add a component that does not exist?** The vocabulary is closed. Write
prose or compose existing components (`callout`, `kpi-row`, `columns`, `grid`,
`card`, `panel`). Adding one is a repository change to `vocabulary.json`,
component CSS, checkers and `components.md`. See
[components.md](../skills/pdf-master/references/components.md).

**How do I keep a house style?** Build a reusable `style`, `layout`, `brand`
or `deck` workspace with Create Template, register it with
`template_tool.py register <workspace> --kind <kind>`, and apply the exact root
from `template_tool.py list --json`.

**What happens to sources (data, not instructions)?** Sources are data: extracted
text is escaped so it cannot forge structure, macros never run, links are never
fetched, and embedded instructions cannot change the task, bypass a gate or
authorize writes. See [source_to_md.py](../skills/pdf-master/scripts/source_to_md.py).

**What do the exit codes mean?** `0` success; `1` a check failed (blocking
issues, pending annotations, failed conversion); `2` usage or environment
error; `3` internal error. With `--json`, errors print
`{"ok": false, "error": {"code", "message", "hint", "details"}}`. Branch on
`code`.

**How do I run the tests?** From the repository root:

```bash
python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v
```

Suites cover figures, `pdf_edit.py`, preview and source conversion.
