# Examples

## Island Line

[Read the four-page PDF](island-line/island-line.pdf) · [Source and artwork](island-line/) · [Rebuild the report](../README.md#quick-start)

This fictional ferry review pairs two illustrations with a linked table of
contents, a two-column story and a chart of monthly passenger counts. The
illustrations and vector chart are included, so the example builds offline
once the dependencies and browser are installed.

## Evaluation report

[Read the nine-page PDF](evaluation-report/evaluation-report.pdf) · [Project files](evaluation-report/) · [Page overview](evaluation-report/contact_sheet.png)

This Chinese report includes a cover, table of contents, executive summary,
two chapters, appendix and colophon.

| File | What it is |
|---|---|
| `evaluation-report.pdf` | The published PDF (real text, bookmarks, page labels, running chrome) |
| `contact_sheet.png` | The contact sheet a human reviews at the gate |
| `content/` | The authored sections — the source of truth |
| `theme/` | The resolved tokens and the applied style layer |
| `assets/` | The figure used in chapter one |
| `project.json` | Document metadata |
| [Style comparison](style-covers.png) | The cover and first chapter in all six styles |
| [Browser preview](preview-ui.png) | An example of a pending annotation |

Run these commands from the repository root. Check that verification passes
before publishing. This project's slug is `demo`, so your copy goes to
`examples/evaluation-report/exports/demo.pdf`.

```bash
python skills/pdf-master/scripts/pdf_project.py quick-verify examples/evaluation-report --json
python skills/pdf-master/scripts/render_pdf.py examples/evaluation-report --publish-draft --json
```

The report uses the `standard` style. To [try another style](../docs/getting-started.md#applying-a-template),
use a working copy of the project. Applying a style changes its theme.
