#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run pdf-master quality gates.

    python pdf_check.py <project> [--stage static|dom|pdf|all] [--json]

Exit code 0 means every error-level issue is clear; 1 means the document has
blocking issues. Warnings never change the exit code.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, pipeline  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.project import load  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Check a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--stage", default="all", choices=("static", "dom", "pdf", "all"))
    parser.add_argument("--json", action="store_true", help="Print the full JSON report")
    args = parser.parse_args()

    project = load(args.project)
    stages = ("static", "dom", "pdf") if args.stage == "all" else (args.stage,)
    if args.stage in ("dom", "pdf"):
        stages = ("static", args.stage) if args.stage == "dom" else ("static", "pdf")
    report = pipeline.run_checks(project, stages=stages)
    project.record("pdf_check.py", sys.argv[1:], {"status": report["status"], "errors": report["summary"]["errors"]},
                   status=report["status"])
    if args.json:
        emit(report, True)
    else:
        lines = [f"Status: {report['status']}  (errors {report['summary']['errors']}, "
                 f"warnings {report['summary']['warnings']})"]
        for issue in report["errors"][:20]:
            location = f" [{issue.get('section')}]" if issue.get("section") else ""
            lines.append(f"  ERROR {issue['code']}{location}: {issue['message']}")
        for issue in report["warnings"][:20]:
            location = f" [{issue.get('section')}]" if issue.get("section") else ""
            lines.append(f"  warn  {issue['code']}{location}: {issue['message']}")
        emit({"ok": report["status"] == "passed"}, False, human="\n".join(lines))
    return pipeline.exit_code_for(report)


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
