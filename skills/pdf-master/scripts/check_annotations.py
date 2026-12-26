#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""List pending live-preview annotations and mark them applied.

    python check_annotations.py <project> [--json] [--mark-applied ID ...]

Reads ``live_preview/annotations.jsonl``. Exit code 0 means nothing is pending,
1 means annotations are still pending, 2 means the command failed (for example
``annotation_not_found``).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED  # noqa: E402
from pdfm.project import load  # noqa: E402
from preview_server import store  # noqa: E402

TOOL = "check_annotations.py"


def main() -> int:
    parser = argparse.ArgumentParser(description="List pending live-preview annotations.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    parser.add_argument(
        "--mark-applied", nargs="+", metavar="ID", default=[],
        help="Mark these annotation ids as applied (appends status records)",
    )
    args = parser.parse_args()

    project = load(args.project)
    marked: list[str] = []
    if args.mark_applied:
        marked = store.mark_applied(project, args.mark_applied)

    summary = store.summary(project)
    pending = summary["pending"]
    payload = {
        "ok": True,
        "pending": pending,
        "applied": summary["applied"],
        "total": summary["total"],
    }
    if marked:
        payload["marked_applied"] = marked

    if args.json:
        emit(payload, True)
    else:
        lines: list[str] = []
        for item in pending:
            section = item.get("section") or "-"
            note = str(item.get("note") or "").replace("\n", "\n    ")
            lines.append(f"{item['id']}  p.{item['page']}  [{item['kind']}]  {section}")
            lines.append(f"    {note}")
        if marked:
            lines.append(f"Marked applied: {', '.join(marked)}")
        lines.append(f"Pending: {len(pending)}  Applied: {summary['applied']}  Total: {summary['total']}")
        emit(payload, False, human="\n".join(lines))

    project.record(TOOL, sys.argv[1:], {
        "pending": len(pending),
        "applied": summary["applied"],
        "total": summary["total"],
        "marked": len(marked),
    })
    return EXIT_CHECK_FAILED if pending else 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
