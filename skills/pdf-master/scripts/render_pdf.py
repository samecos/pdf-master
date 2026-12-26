#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render a pdf-master project to PDF.

    python render_pdf.py <project> [--draft | --publish-draft] [--watermark TEXT]
                         [--encrypt] [--permissions print,accessibility] [--json]

``--draft`` (the default) renders build/draft.pdf through the two-pass page-map
pipeline and post-processes it. ``--publish-draft`` promotes the verified draft
into exports/ and refuses to run without a passing, current report.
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
    parser = argparse.ArgumentParser(description="Render or publish a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--draft", action="store_true", help="Render build/draft.pdf (default)")
    parser.add_argument("--publish-draft", action="store_true", help="Promote the verified draft to exports/")
    parser.add_argument("--watermark", help="Stamp a diagonal watermark on every page")
    parser.add_argument("--encrypt", action="store_true",
                        help="Encrypt on publish (passwords come from PDF_MASTER_OWNER_PASSWORD / _USER_PASSWORD)")
    parser.add_argument("--permissions", default="print,accessibility",
                        help="Comma-separated permissions for --encrypt")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    if args.publish_draft:
        encryption = None
        if args.encrypt:
            encryption = {"permissions": [p.strip() for p in args.permissions.split(",") if p.strip()]}
        receipt = pipeline.publish(project, encryption=encryption)
        project.record("render_pdf.py", sys.argv[1:], {"published": receipt["pdf"], "pages": receipt["pages"]})
        emit({"ok": True, **receipt}, args.json, human="\n".join([
            f"Published: {receipt['pdf']}",
            f"Pages: {receipt['pages']}  SHA-256: {receipt['sha256'][:16]}…",
            f"Backup: {receipt['backup']}",
        ]))
        return 0

    result = pipeline.render_draft(project, watermark=args.watermark)
    project.record("render_pdf.py", sys.argv[1:], {"pdf": result["pdf"], "pages": result["pages"],
                                                   "attempts": result["attempts"]})
    payload = {
        "ok": True,
        "pdf": result["pdf"],
        "sha256": result["sha256"],
        "pages": result["pages"],
        "attempts": result["attempts"],
        "browser": result["browser"],
        "outline_entries": len(result["outline"]),
        "chrome": result["postprocess"].get("chrome", {}),
    }
    emit(payload, args.json, human="\n".join([
        f"Draft: {payload['pdf']}  ({payload['pages']} pages, {payload['attempts']} render passes)",
        f"Browser: {payload['browser']}",
        f"Outline entries: {payload['outline_entries']}",
    ]))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
