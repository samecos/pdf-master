#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the canonical paged HTML from a pdf-master project.

    python build_document.py <project> [--with-page-map] [--standalone] [--json]

The builder never fails on content-contract issues; it records them in
build/manifest.json so pdf_check.py can report every problem at once.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import builder, cli  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.project import load  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Build build/document.html and build/manifest.json.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--with-page-map", action="store_true",
                        help="Fill table-of-contents page numbers from build/page_map.json when present")
    parser.add_argument("--standalone", action="store_true", help="Embed images so the HTML is one portable file")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    page_map = page_count = blank_before = None
    map_path = project.build / "page_map.json"
    if args.with_page_map and map_path.is_file():
        data = json.loads(map_path.read_text(encoding="utf-8"))
        page_map, page_count = data.get("page_map"), data.get("pages")
        blank_before = data.get("blank_before")
    manifest = builder.build(project, page_map=page_map, page_count=page_count, standalone=args.standalone,
                             blank_before=blank_before)
    project.record("build_document.py", sys.argv[1:], {"sections": manifest["stats"]["sections"],
                                                      "issues": len(manifest["content_issues"])})
    payload = {
        "ok": True,
        "document": manifest["files"]["document"],
        "manifest": manifest["files"]["manifest"],
        "sections": manifest["stats"]["sections"],
        "headings": manifest["stats"]["headings"],
        "figures": manifest["stats"]["figures"],
        "tables": manifest["stats"]["tables"],
        "toc_page_numbers": manifest["toc_page_numbers"],
        "content_issues": len(manifest["content_issues"]),
    }
    emit(payload, args.json, human="\n".join([
        f"Document: {payload['document']}",
        f"Sections: {payload['sections']}  Headings: {payload['headings']}  "
        f"Figures: {payload['figures']}  Tables: {payload['tables']}",
        f"Content-contract issues: {payload['content_issues']}",
    ]))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
