# Projects

Each subdirectory here is one pdf-master project: the durable state of a document
in progress. A project holds authored content, the resolved theme, imported
sources, derived build artifacts, validation evidence and final exports.

Create one with:

```bash
python3 skills/pdf-master/scripts/pdf_project.py init <name> --quick-generate --json
```

The directory name is `<name>_<format>_<YYYYMMDD>` (for example `demo_A4_20261226`);
with `--dir` the format segment is omitted. `init` prints the exact path: use the path
it returns. This folder is ignored by git except for this guide; projects are user
data and stay local.

See [`skills/pdf-master/references/artifact-ownership.md`](../skills/pdf-master/references/artifact-ownership.md)
for who may write what inside a project.
