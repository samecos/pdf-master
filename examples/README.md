# Examples

## evaluation-report

A finished nine-page report produced by the pipeline: cover, table of contents with
page numbers, executive summary, two chapters, an appendix and a colophon.

| File | What it is |
|---|---|
| `evaluation-report.pdf` | The published PDF (real text, bookmarks, page labels, running chrome) |
| `contact_sheet.png` | The contact sheet a human reviews at the gate |
| `content/` | The authored sections — the source of truth |
| `theme/` | The resolved tokens and the applied style layer |
| `assets/` | The figure used in chapter one |
| `project.json` | Document metadata |
| `style-covers.png` | The cover and first chapter of the same document rendered in all six styles |
| `preview-ui.png` | The optional browser preview with one pending annotation |

Rebuild it:

```bash
python skills/pdf-master/scripts/pdf_project.py quick-verify examples/evaluation-report --json
python skills/pdf-master/scripts/render_pdf.py examples/evaluation-report --publish-draft --json
```

The example uses the `standard` style. Apply another one and compare:

```bash
python skills/pdf-master/scripts/template_tool.py list --json
python skills/pdf-master/scripts/template_tool.py apply examples/evaluation-report --style "<root from list>" --json
```
