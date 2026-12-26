# Getting Started

First run. From the repository root:
`S=skills/pdf-master/scripts`, `P=projects/demo_A4_20261226` (PowerShell: add `$`);
`python3` elsewhere.

## 1. Install and check

```bash
pip install -r requirements.txt
python $S/pdf_project.py doctor --json
```

Rendering needs Chrome, Edge or Playwright Chromium; `doctor --json` reports
dependencies, browser, fonts.

## 2. Create a project

```bash
python $S/pdf_project.py init demo --quick-generate --json
```

Keep the `project` path from the receipt as `P` (default
`projects/demo_A4_<YYYYMMDD>`; `--dir` omits the format). Quick Mode authors in
one pass.

## 3. Write three section files in `content/`

`00-cover.md`:

```markdown
---
role: cover
subtitle: How the process lost its evidence
---

# Evaluation Report
```

`01-toc.md`: frontmatter `role: toc`, `title: Contents`; entries generated.

`10-chapter-1.md`:

```markdown
---
subtitle: Where the process breaks
---

# Current State

| Breakpoint | Symptom |
|---|---|
| Structure | Rationale kept apart |

<div class="callout" data-kind="warn">
<p class="callout-title">Risk</p>
<p>A screenshot is not editable.</p>
</div>
```

One `#` title per section; body headings start at `##`. No `style` attributes:
registered components and `data-*` only.

## 4. Set metadata

```bash
python $S/pdf_project.py meta $P --set title="Evaluation Report" --set language=en --json
```

Keys include `title`, `author`, `date`, `version`, `confidentiality`,
`language`, `subject`, `keywords`. An empty title fails `document_title_missing`.

## 5. Verify and read the receipt

```bash
python $S/pdf_project.py quick-verify $P --json
```

Builds, runs `static`/`dom`/`pdf` checks, renders via the two-pass page map,
writes a contact sheet. Read `status` (`passed`/`failed`), `failed_step`
(`static`/`dom`/`pdf`/`null`), `errors`, `warnings` (branch on `code`), `pdf`,
`preview.contact_sheet`. Fix the owning `content/` or `theme/` file, never
`build/`; warnings never block.

## 6. Publish and revise

```bash
python $S/render_pdf.py $P --publish-draft --json
```

Writes `exports/<slug>.pdf`, `exports/<slug>.delivery.json` (SHA-256, pages,
report) and a `backup/` snapshot; refuses a missing, failing or stale report. Revise: edit `content/`, re-run `quick-verify`, publish again.

## Guided Mode

On request: `init <name> --guided`, `scaffold-spec`, two confirmations, `compile-lock --json` -> `spec_lock.md` from `design_spec.md`; authoring
and verification are the same. See
[generate-pdf.md](../skills/pdf-master/workflows/generate-pdf.md).

## Applying a template

```bash
python $S/template_tool.py list --kind style --json
python $S/template_tool.py apply $P --style "<exact root from list --json>" --json
```

Pass the exact `root` from `list` (not a name); one root per kind; precedence
`style < deck < brand < layout`; `--with-skeleton` adds deck starters.

## Importing sources

```bash
python $S/pdf_project.py import-sources $P report.pdf --json
```

Copies into `sources/` and converts to Markdown; check each `status`.
References use `inspect-reference`.

## Editing an existing PDF

```bash
python $S/pdf_edit.py info input.pdf --json
python $S/pdf_edit.py metadata input.pdf -o out.pdf --title "Report" --lang en --json
```

`pdf_edit.py` never re-renders; it edits outline, labels, watermarks and page
numbers, and merges, splits, rotates, reorders, redacts or encrypts. Writes need
`-o`, refuse existing files without `--force`, passwords from env only;
page-rebuilding edits drop tagged structure. See
[edit-native-pdf.md](../skills/pdf-master/workflows/profiles/edit-native-pdf.md).

## Where files live

`content/` (source of truth) · `theme/` · `assets/` · `sources/` · `build/`
(generated) · `validation/` (report, previews, `workflow.log`) · `exports/` (PDF +
receipt). Never hand-edit `build/`, `validation/` or `exports/`.

[FAQ](faq.md) · [Design](technical-design.md) ·
[Mapping](html-pdf-mapping.md) ·
[Tools](../skills/pdf-master/scripts/README.md).
