# Getting Started

Build a short report from three Markdown files, then check and publish it.
To try a finished project first, follow the [README quick start](../README.md#quick-start).

## 1. Install and check

Run the commands from the repository root in the same terminal. Use Python 3.10+
and substitute `python3` for `python` if needed. To isolate the dependencies,
run `python -m venv .venv` first and activate it with `source .venv/bin/activate`
in Bash on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell.

```bash
python -m pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
```

Check the dependencies, browser and fonts in the output. If the tool finds no
Chrome, Edge or Chromium, run `python -m playwright install chromium` and repeat
the check.

If verification later reports `running_font_missing`, choose a family from
`fonts.installed_static_families` in the doctor output. Set `running.font` in
your project's `theme/theme.json` to that name and verify again. The Island Line
example uses `Arial` for headers and footers.

## 2. Create a project

Run **one** block for your shell. Both save the directory returned by `init` in
`$project`. Continue only when it prints a path. The commands in steps 4–6 work
in either shell.

**Bash**

```bash
scripts=skills/pdf-master/scripts
project=$(python "$scripts/pdf_project.py" init first-report --quick-generate --language en --json |
  python -c 'import json, sys; print(json.load(sys.stdin)["project"])')
echo "$project"
```

**PowerShell**

```powershell
$scripts = 'skills/pdf-master/scripts'
$result = python "$scripts/pdf_project.py" init first-report --quick-generate --language en --json | ConvertFrom-Json
$project = $result.project
$project
```

## 3. Write three section files in `content/`

Open the printed project directory in your editor. Save the following files as
UTF-8 in its `content/` folder. The numeric prefixes set the order.

**`00-cover.md`**

```markdown
---
role: cover
subtitle: Where the review process loses evidence
---

# Evaluation Report
```

**`01-toc.md`** — the builder fills in the entries and page numbers.

```markdown
---
role: toc
title: Contents
---
```

**`10-chapter-1.md`**

```markdown
---
subtitle: Three gaps in the review record
number: none
---

# Current State

| Stage | Missing evidence |
|---|---|
| Outline | Reason for each change |
| Layout | Pages affected by each change |
| Delivery | Version approved by the reviewer |

<div class="callout" data-kind="warn">
<p class="callout-title">Risk</p>
<p>A screenshot alone cannot identify the approved source files.</p>
</div>
```

Give each section one title with `title:` or an initial `#` heading. Body headings
start at `##`. Use [registered components](../skills/pdf-master/references/components.md)
and their `data-*` attributes. Keep styling in the theme.

## 4. Set metadata

```bash
python "$scripts/pdf_project.py" meta "$project" --set "title=Evaluation Report" --json
```

Keys include `title`, `author`, `date`, `version`, `confidentiality`,
`language`, `subject`, `keywords`. An empty title fails `document_title_missing`.

## 5. Verify and read the receipt

```bash
python "$scripts/pdf_project.py" quick-verify "$project" --json
```

`quick-verify` builds the report, resolves page numbers in two passes and checks
the source (`static`), browser layout (`dom`) and rendered document (`pdf`).

- If `status` is `passed`, open `pdf.path` and the overview at `preview.contact_sheet`.
  Review any `warnings` by `code`. Warnings alone do not block publication.
- If `status` is `failed`, read `failed_step` and `errors`. Fix the relevant
  `content/` or `theme/` file and run the check again.

## 6. Publish and revise

```bash
python "$scripts/render_pdf.py" "$project" --publish-draft --json
```

Open `exports/first-report.pdf` inside the project. The adjacent
`first-report.delivery.json` records the SHA-256 hash, page count and verification
report. A snapshot lives in `backup/`. Publication requires a current, passing
report. After changing the source, repeat steps 5 and 6.

## Guided Mode

To review the plan before writing, use `init <name> --guided` and `scaffold-spec`.
After two confirmations, `compile-lock --json` generates `spec_lock.md` from
`design_spec.md`. The writing and verification steps stay the same. See
[generate-pdf.md](../skills/pdf-master/workflows/generate-pdf.md).

## Applying a template

```bash
python "$scripts/template_tool.py" list --kind style --json
```

Run `read -r style` in Bash or `$style = Read-Host` in PowerShell. Paste the
chosen style's exact `root` path from the list without quotes and press Enter.

```bash
python "$scripts/template_tool.py" apply "$project" --style "$style" --json
```

Use one root per kind. Precedence is `style < deck < brand < layout`.
`--with-skeleton` adds starter sections from a deck.

## Importing sources

Try the bundled report or substitute your own file path.

```bash
python "$scripts/pdf_project.py" import-sources "$project" examples/evaluation-report/evaluation-report.pdf --json
```

The tool copies the file into `sources/` and converts it to Markdown.
Check each item's `status` before writing sections.
Use `inspect-reference` for visual references.

## Editing an existing PDF

```bash
python "$scripts/pdf_edit.py" info "$project/exports/first-report.pdf" --json
python "$scripts/pdf_edit.py" metadata "$project/exports/first-report.pdf" -o "$project/revised.pdf" --title "Report" --lang en --json
```

`pdf_edit.py` changes the metadata without re-rendering the pages. It can also
edit bookmarks, labels, watermarks and page numbers, and merge, split, rotate,
reorder, redact or encrypt files. Writes require `-o` and refuse existing
outputs without `--force`. Supply passwords through environment variables only.
Page-rebuilding edits drop the tagged structure. See
[edit-native-pdf.md](../skills/pdf-master/workflows/profiles/edit-native-pdf.md).

## Where files live

`content/` (source of truth) · `theme/` · `assets/` · `sources/` · `build/`
(generated) · `validation/` (report, previews, `workflow.log`) · `exports/` (PDF +
receipt). Never hand-edit `build/`, `validation/` or `exports/`.

[FAQ](faq.md) · [Design](technical-design.md) ·
[Mapping](html-pdf-mapping.md) ·
[Tools](../skills/pdf-master/scripts/README.md).
