#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render a pdf-master project to PDF or deliver a batch of files.

    python render_pdf.py <project> [--draft | --publish-draft] [--watermark TEXT]
                         [--encrypt] [--permissions print,accessibility] [--json]
    python render_pdf.py <project> --plan PLAN.json [--review] [--json]
    python render_pdf.py <project> --deliver [--review] [--json]

``--draft`` (the default) renders build/draft.pdf through the two-pass page-map
pipeline and post-processes it. ``--publish-draft`` promotes the verified draft
into exports/ and refuses to run without a passing report whose draft and
inputs are both current.

A delivery plan names one or more outputs and chooses format, protection and
watermark per output. ``--plan PATH`` reads a JSON plan; ``--deliver`` without a
plan uses the Quick default (one searchable PDF without a password or
watermark). With a plan, every distinct watermark draft is verified in private
staging, each output is derived, encrypted when selected, reopened and checked,
and only then is a unique batch directory committed under exports/batches/.
``--review`` stops after draft verification and prints the filenames,
estimated sizes, searchability, password requirement and preview without
publishing. Review previews are written per watermark under
``validation/delivery-preview/`` and a confirmation record in
``validation/delivery-review.json`` binds later non-review delivery of that plan
to the reviewed inputs and normalized plan (``review_stale`` on changes).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, delivery, pipeline  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.project import load  # noqa: E402


def _human_bytes(value: int | None) -> str:
    if value is None:
        return "?"
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.2f} MB"
    if value >= 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value} B"


def _review_human(receipt: dict) -> str:
    lines = ["Review only — nothing published. Delivery options after draft verification:"]
    for option in receipt["options"]:
        password = "password required to open" if option["password_required"] else "no open password"
        searchable = "searchable text" if option["searchable"] else "image only, no text layer" if option["format"] == "image-pdf" else "page images"
        watermark = f"watermark: {option['watermark']}" if option["watermark"] else "no watermark"
        lines.append(
            f"  {option['name']}: ~{_human_bytes(option['estimated_bytes'])} estimated, {option['pages']} pages, "
            f"{searchable}, {password}, {watermark}"
        )
    preview = receipt.get("preview") or {}
    if preview.get("contact_sheet"):
        lines.append(f"Preview: {preview['contact_sheet']}")
        lines.append(f"Pages: {preview.get('pages_dir')}")
    lines.append(f"Note: {receipt['notice']}")
    return "\n".join(lines)


def _batch_human(receipt: dict) -> str:
    lines = [f"Published batch: {receipt['batch']} ({len(receipt['files'])} file(s))"]
    for item in receipt["files"]:
        password = "password required to open" if item["password_required"] else (
            "no open password" if item.get("protection") else "unprotected")
        watermark = f"watermark: {item['watermark']}" if item["watermark"] else "no watermark"
        lines.append(
            f"  {item['path']}: {item['pages']} pages, {_human_bytes(item['bytes'])} "
            f"(estimated {_human_bytes(item['estimated_bytes'])}), {password}, {watermark}"
        )
    lines.append(f"Note: {receipt['notice']}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render or publish a pdf-master project.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--draft", action="store_true", help="Render build/draft.pdf (default)")
    parser.add_argument("--publish-draft", action="store_true",
                        help="Promote the verified draft to exports/ (refuses stale inputs)")
    parser.add_argument("--watermark", help="Stamp a diagonal watermark on every page of the draft")
    parser.add_argument("--encrypt", action="store_true",
                        help="Encrypt on publish (passwords come from PDF_MASTER_OWNER_PASSWORD / _USER_PASSWORD)")
    parser.add_argument("--permissions", default=None,
                        help="Comma-separated permissions for --encrypt (default print,accessibility)")
    parser.add_argument("--plan", help="Delivery plan JSON file (format, protection and watermark per output)")
    parser.add_argument("--deliver", action="store_true",
                        help="Run a delivery plan; without --plan use the Quick default searchable PDF")
    parser.add_argument("--review", action="store_true",
                        help="With a delivery plan or --deliver: show options and isolated previews and record "
                             "review confirmation, publishing nothing")
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    plan_mode = args.deliver or bool(args.plan)
    if plan_mode:
        conflicts: list[str] = []
        if args.draft:
            conflicts.append("--draft")
        if args.publish_draft:
            conflicts.append("--publish-draft")
        if args.watermark is not None:
            conflicts.append("--watermark")
        if args.encrypt:
            conflicts.append("--encrypt")
        if args.permissions is not None:
            conflicts.append("--permissions")
        if args.deliver and args.plan:
            conflicts.append("--plan together with --deliver")
        if conflicts:
            fail("conflicting_options",
                 f"{', '.join(conflicts)} cannot be combined with a delivery plan.",
                 hint="Use --plan PATH (or --deliver for the Quick default) alone; format, protection and "
                      "watermark are chosen inside the plan.")
        raw_plan = delivery.load_plan(Path(args.plan).expanduser()) if args.plan else delivery.default_plan(project)
        receipt = delivery.deliver(project, raw_plan, review=args.review)
        if receipt.get("review"):
            project.record("render_pdf.py", sys.argv[1:],
                           {"review": True, "options": [item["name"] for item in receipt["options"]]})
            emit({"ok": True, **receipt}, args.json, human=_review_human(receipt))
            return 0
        project.record("render_pdf.py", sys.argv[1:],
                       {"batch": receipt["batch"], "files": [item["name"] for item in receipt["files"]],
                        "bytes": receipt["total_bytes"]})
        emit({"ok": True, **receipt}, args.json, human=_batch_human(receipt))
        return 0

    if args.review:
        fail("conflicting_options", "--review requires a delivery plan (--plan or --deliver).",
             hint="Add --plan PATH or --deliver to review delivery options before publishing.")
    if args.draft and args.publish_draft:
        fail("conflicting_options", "--draft and --publish-draft cannot be combined.",
             hint="Render a draft, verify it, then publish it in a separate command.")

    if args.publish_draft:
        if args.watermark is not None:
            fail("conflicting_options",
                 "--watermark belongs to draft rendering and is not applied at publish.",
                 hint="Stamp the watermark while rendering and verifying the draft, then publish or use --plan.")
        if args.permissions is not None and not args.encrypt:
            fail("conflicting_options", "--permissions requires --encrypt.",
                 hint="Add --encrypt, or choose protection inside a delivery plan.")
        encryption = None
        if args.encrypt:
            permissions = args.permissions if args.permissions is not None else "print,accessibility"
            encryption = {"permissions": [p.strip() for p in permissions.split(",") if p.strip()]}
        receipt = pipeline.publish(project, encryption=encryption)
        project.record("render_pdf.py", sys.argv[1:], {"published": receipt["pdf"], "pages": receipt["pages"]})
        emit({"ok": True, **receipt}, args.json, human="\n".join([
            f"Published: {receipt['pdf']}",
            f"Pages: {receipt['pages']}  SHA-256: {receipt['sha256'][:16]}…",
            f"Backup: {receipt['backup']}",
        ]))
        return 0

    if args.encrypt or args.permissions is not None:
        fail("conflicting_options",
             "--encrypt and --permissions apply at publish or in a delivery plan, not during draft rendering.",
             hint="Render the draft first, then publish it or use --plan with protection.")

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
