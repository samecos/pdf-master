# Code Style

Conventions the Python tools under `skills/pdf-master/scripts/` follow. Keep them;
do not rewrite working code.

## Files and entry points

- Modules under `pdfm/` open with `# -*- coding: utf-8 -*-` and a module docstring.
- Entry scripts add `#!/usr/bin/env python3` and a docstring showing CLI usage
  and behaviour.
- Modules (except `__init__.py`) start with `from __future__ import annotations` after the docstring.
- Entry scripts run
  `sys.path.insert(0, str(Path(__file__).resolve().parent))` before importing
  `pdfm`, so tools run from any directory without installation; post-path imports
  carry `# noqa: E402`. Library modules use relative imports (`from .errors import
  fail`); tests guard `if str(SCRIPTS) not in sys.path:`.
- Import order: standard library, third-party (`fitz`, `lxml`, `PIL`), local
  (`pdfm`, siblings), blank lines between.
- `def main() -> int:` parses arguments with `argparse`, calls the library, emits the
  receipt, returns an exit code. Files end with
  `if __name__ == "__main__": raise SystemExit(cli.run(main))`.

## Types, errors and exit codes

- Use modern annotations: `str | None`, `dict[str, Any]`, `-> int`; state in
  dataclasses (`Project`).
- Raise errors with `pdfm.errors.fail(code, message, hint=..., details=...)`; codes
  are stable snake_case. Never print and exit from deep code.
- Exit codes live in `pdfm/errors.py`: `0` success, `1` check failed
  (`EXIT_CHECK_FAILED`), `2` usage or environment error (`EXIT_ERROR`), `3` internal
  error (`EXIT_INTERNAL`). `pdfm.cli.run` maps `PdfmError` to its exit code,
  `KeyboardInterrupt` to 130 and unexpected exceptions to `internal_error`.

## Receipts and logging

- `--json` receipts go to stdout only through `pdfm.console.emit(payload,
  args.json, human=...)`; `dumps` uses `ensure_ascii=False`, `indent=2`,
  `default=str`. Diagnostics go to stderr with `warn()` or `note()`.
- In JSON mode an error is `{"ok": false, "error": {"code", "message", "hint",
  "details"}}`. Issue codes are stable; messages are not.
- Project-scoped commands call `project.record(tool, sys.argv[1:], outcome,
  status=...)`: one bounded JSON line appended to
  `<project>/validation/workflow.log` (`MAX_STRING` 300, `MAX_ITEMS` 25, depth 3),
  never raising, never storing secrets or the console stream.

## Text, files and tests

- Use explicit `encoding="utf-8"` on reads and writes; `utf-8-sig` where input may
  carry a BOM. `setup_console()` forces UTF-8 on stdout and stderr.
- Do not delete or implicitly overwrite user files. `pdf_edit.py` writes require
  `-o`, refuse the input path and need `--force` for an existing output. The only
  `unlink` in the scripts removes the preview server's own `lock.json`.
- Tests use `unittest` under `scripts/tests/`, grouped by area (e.g.
  `test_figures.py`, `test_pdf_edit.py`, `test_source_to_md.py`), temporary
  fixtures, and subprocess tests for receipts and exit codes. Run:
  `python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v`.
