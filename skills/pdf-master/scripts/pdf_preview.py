#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render page previews and a contact sheet for a project draft.

    python pdf_preview.py <project> [--dpi 110] [--pages 1-4,9] [--pdf PATH] [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, pipeline, preview  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.project import load  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Render page previews and a contact sheet.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--dpi", type=int, default=preview.DEFAULT_DPI)
    parser.add_argument("--pages", help="Page selection such as 1-4,9 (default: all)")
    parser.add_argument("--pdf", help="Render another PDF instead of build/draft.pdf")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    labels: list[str] = []
    render_path = project.validation / "render.json"
    if render_path.is_file():
        labels = json.loads(render_path.read_text(encoding="utf-8")).get("labels", [])
    pdf_path = Path(args.pdf).expanduser() if args.pdf else None
    receipt = preview.build(project, pdf_path=pdf_path, dpi=args.dpi, pages=args.pages, labels=labels)
    project.record("pdf_preview.py", sys.argv[1:], {"pages": receipt["pages"]})
    emit({"ok": True, **receipt}, args.json, human="\n".join([
        f"Pages rendered: {receipt['pages']} at {receipt['dpi']} dpi",
        f"Contact sheet: {receipt['contact_sheet']}",
        f"Pages directory: {receipt['pages_dir']}",
    ] + ([f"Stale files from an earlier run: {', '.join(receipt['stale_files'])}"] if receipt["stale_files"] else [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
