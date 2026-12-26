# -*- coding: utf-8 -*-
"""End-to-end pipeline: build, render, check, preview, publish.

Each step returns a machine-readable receipt and writes durable evidence into
the project, so any harness can resume from the files alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from . import browser, builder, checks_dom, checks_pdf, checks_static, pagemap, postprocess, preview, tokens as tokens_module
from .errors import EXIT_CHECK_FAILED, PdfmError, fail
from .project import Project, snapshot

REPORT_SCHEMA = "pdf-master-report/1"
RENDER_SCHEMA = "pdf-master-render/1"
DELIVERY_SCHEMA = "pdf-master-delivery/1"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def environment(browser_label: str | None = None) -> dict[str, Any]:
    """Return the tool versions that produced an artifact."""
    import fitz

    info: dict[str, Any] = {"python": platform.python_version(), "pymupdf": fitz.VersionBind}
    try:
        from importlib.metadata import version

        info["playwright"] = version("playwright")
    except Exception:  # noqa: BLE001 - optional metadata
        pass
    if browser_label:
        info["browser"] = browser_label
    return info


def _page_count(pdf_path: Path) -> int:
    import fitz

    with fitz.open(pdf_path) as doc:
        return doc.page_count


def render_draft(project: Project, watermark: str | None = None) -> dict[str, Any]:
    """Build, render twice for a stable page map, post-process and save the draft."""
    manifest = builder.build(project, probe=True)
    map_pdf = project.build / "map.pdf"
    browser.render_pdf(project.build / "document.map.html", map_pdf)
    names = pagemap.read_named_destinations(map_pdf)
    headings = manifest["headings"]
    missing = [h["id"] for h in headings if h["id"] not in names]
    if missing or "pdfm-probe" not in names:
        fail(
            "pagemap_incomplete",
            f"{len(missing)} heading(s) have no resolved destination in the map render.",
            hint="Every section needs one visible level-1 title, and no heading may be hidden.",
            details={"missing": missing[:12]},
        )
    page_map = {h["id"]: names[h["id"]] for h in headings}
    pages = names["pdfm-probe"] - 1
    raw = project.build / "raw.pdf"
    first: dict[str, Any] = {}
    attempts = 1
    for attempts in range(2, 6):
        manifest = builder.build(project, page_map=page_map, page_count=pages)
        first = browser.render_pdf(project.document_html, raw)
        final_names = pagemap.read_named_destinations(raw)
        new_pages = _page_count(raw)
        drifted = {k: v for k, v in final_names.items() if k in page_map and v != page_map[k]}
        if not drifted and new_pages == pages:
            break
        page_map.update({k: v for k, v in final_names.items() if k in page_map})
        pages = new_pages
    else:
        fail("pagemap_unstable",
             "Pagination did not stabilize after filling table-of-contents page numbers.",
             hint="Keep the table of contents one line per entry and avoid content that changes height "
                  "between passes.")

    # Soft cross-check: Chromium's own outline may attribute a heading at the very
    # top of a page to the previous page. The named destinations are authoritative.
    advisories: list[dict[str, Any]] = []
    outline = pagemap.read_outline(raw)
    try:
        outline_map = pagemap.map_from_outline(outline, headings)
    except PdfmError as exc:
        outline_map = {}
        advisories.append({"code": "outline_unusable", "severity": "warning",
                           "message": f"Chromium's outline could not be matched to the manifest: {exc.message}"})
    for heading in headings:
        outline_page = outline_map.get(heading["id"])
        if outline_page is not None and outline_page != page_map[heading["id"]]:
            advisories.append({
                "code": "outline_page_differs", "severity": "warning",
                "message": f"Chromium's outline places '{heading['text']}' on page {outline_page}, "
                           f"the resolved destination is page {page_map[heading['id']]}; "
                           "the page map is authoritative.",
                "section": heading["section"],
            })

    tokens = tokens_module.load(project.theme)
    sections = manifest["sections"]
    labels = pagemap.page_labels(sections, tokens, page_map, pages)
    outline = pagemap.outline_entries(manifest["headings"], tokens, page_map)
    ranges = pagemap.section_pages(sections, page_map, pages)
    language = str(manifest["document"].get("language") or "zh-CN")
    receipt = postprocess.finalize(
        raw, project.draft_pdf,
        outline=outline,
        label_ranges=pagemap.pymupdf_label_ranges(sections, tokens, page_map),
        ranges=ranges, tokens=tokens, document=manifest["document"], labels=labels,
        theme_dir=project.theme, language=language, watermark=watermark,
    )
    result = {
        "schema": RENDER_SCHEMA,
        "rendered": _now(),
        "pdf": project.rel(project.draft_pdf),
        "sha256": sha256(project.draft_pdf),
        "pages": pages,
        "attempts": attempts,
        "page_map": page_map,
        "labels": labels,
        "outline": outline,
        "advisories": advisories,
        "browser": first.get("browser", ""),
        "postprocess": receipt,
        "environment": environment(first["browser"]),
    }
    (project.build / "page_map.json").write_text(
        json.dumps({"page_map": page_map, "pages": pages, "labels": labels}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    project.validation.mkdir(parents=True, exist_ok=True)
    (project.validation / "render.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def load_render(project: Project) -> dict[str, Any]:
    path = project.validation / "render.json"
    if not path.is_file():
        fail("render_missing", "validation/render.json does not exist.",
             hint="Run pdf_project.py quick-verify or render_pdf.py --draft first.")
    return json.loads(path.read_text(encoding="utf-8"))


def _split(issues: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors = [i for i in issues if i.get("severity") == "error"]
    warnings = [i for i in issues if i.get("severity") != "error"]
    return errors, warnings


def _write_report(project: Project, report: dict[str, Any], complete: bool = True) -> dict[str, Any]:
    """Write a report; a partial-stage run never overwrites the publishable report."""
    project.validation.mkdir(parents=True, exist_ok=True)
    path = project.report_path if complete else project.validation / "check.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def run_checks(project: Project, stages: tuple[str, ...] = ("static", "dom", "pdf")) -> dict[str, Any]:
    """Run the requested check stages against the current build and draft."""
    manifest = builder.load_manifest(project)
    tokens = tokens_module.load(project.theme)
    issues: list[dict[str, Any]] = []
    stage_status: dict[str, Any] = {}
    render: dict[str, Any] | None = None
    for stage in stages:
        if stage == "static":
            found = checks_static.run(project, manifest)
        elif stage == "dom":
            found = checks_dom.run(project, manifest)
        elif stage == "pdf":
            render = load_render(project)
            if not project.draft_pdf.is_file():
                fail("draft_missing", "build/draft.pdf does not exist.", hint="Run render_pdf.py --draft first.")
            found = checks_pdf.run(project.draft_pdf, manifest, render, tokens)
        else:
            fail("unknown_stage", f"Unknown check stage '{stage}'.", hint="Use static, dom or pdf.")
        errors, warnings = _split(found)
        stage_status[stage] = {"errors": len(errors), "warnings": len(warnings)}
        issues.extend(found)
    errors, warnings = _split(issues)
    complete = all(stage in stages for stage in ("static", "dom", "pdf"))
    report = {
        "schema": REPORT_SCHEMA,
        "generated": _now(),
        "status": "failed" if errors else "passed",
        "complete": complete,
        "stages": stage_status,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "sections": manifest["stats"]["sections"],
            "pages": render["pages"] if render else None,
        },
        "pdf": {"path": render["pdf"], "sha256": render["sha256"]} if render else None,
        "environment": environment(render["browser"] if render else None),
    }
    return _write_report(project, report, complete)


def quick_verify(project: Project, with_preview: bool = True, watermark: str | None = None) -> dict[str, Any]:
    """Build, check, render a draft and preview it in one deterministic command."""
    manifest = builder.build(project)
    issues = checks_static.run(project, manifest)
    stage_status: dict[str, Any] = {}
    errors, warnings = _split(issues)
    stage_status["static"] = {"errors": len(errors), "warnings": len(warnings)}
    failed_step: str | None = "static" if errors else None
    render: dict[str, Any] | None = None
    preview_receipt: dict[str, Any] | None = None

    if failed_step is None:
        found = checks_dom.run(project, manifest)
        issues.extend(found)
        errors, warnings = _split(issues)
        stage_status["dom"] = {"errors": len(errors), "warnings": len(warnings)}
        if errors:
            failed_step = "dom"
    if failed_step is None:
        render = render_draft(project, watermark=watermark)
        tokens = tokens_module.load(project.theme)
        found = checks_pdf.run(project.draft_pdf, manifest, render, tokens)
        issues.extend(found)
        errors, warnings = _split(issues)
        stage_status["pdf"] = {"errors": len(errors), "warnings": len(warnings)}
        if errors:
            failed_step = "pdf"
        if with_preview:
            preview_receipt = preview.build(project, labels=render["labels"])

    report = {
        "schema": REPORT_SCHEMA,
        "generated": _now(),
        "status": "failed" if failed_step else "passed",
        "complete": True,
        "failed_step": failed_step,
        "stages": stage_status,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "sections": manifest["stats"]["sections"],
            "pages": render["pages"] if render else None,
        },
        "pdf": {"path": render["pdf"], "sha256": render["sha256"], "pages": render["pages"]} if render else None,
        "preview": preview_receipt,
        "environment": environment(render["browser"] if render else None),
    }
    return _write_report(project, report)


def publish(project: Project, encryption: dict[str, Any] | None = None) -> dict[str, Any]:
    """Promote the verified draft into ``exports/`` with a delivery receipt."""
    if not project.report_path.is_file():
        fail("report_missing", "validation/report.json does not exist.",
             hint="Run pdf_project.py quick-verify and pass its gates before publishing.")
    report = json.loads(project.report_path.read_text(encoding="utf-8"))
    if report.get("status") != "passed":
        fail("report_not_passed", f"The latest report status is '{report.get('status')}'.",
             hint="Resolve the reported errors and re-run quick-verify.")
    if report.get("complete") is not True or not {"static", "dom", "pdf"} <= set(report.get("stages") or {}):
        fail("report_incomplete", "The latest report does not cover all three check stages.",
             hint="Run pdf_project.py quick-verify (or pdf_check.py --stage all) before publishing.")
    draft = project.draft_pdf
    if not draft.is_file():
        fail("draft_missing", "build/draft.pdf does not exist.")
    current = sha256(draft)
    if (report.get("pdf") or {}).get("sha256") != current:
        fail("draft_stale", "The draft changed after the last verification.",
             hint="Re-run pdf_project.py quick-verify before publishing.")

    project.exports.mkdir(parents=True, exist_ok=True)
    target = project.exports / f"{project.slug}.pdf"
    if encryption:
        import fitz

        owner = os.environ.get("PDF_MASTER_OWNER_PASSWORD") or ""
        if not owner:
            fail("encryption_password_missing",
                 "Encryption requires PDF_MASTER_OWNER_PASSWORD in the environment.")
        flags = 0
        for name in encryption.get("permissions", ["print", "accessibility"]):
            attr = postprocess.PERMISSIONS.get(name)
            if attr is None:
                fail("unknown_permission", f"Unknown PDF permission '{name}'.")
            flags |= getattr(fitz, attr)
        with fitz.open(draft) as doc:
            doc.save(str(target), garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
                     owner_pw=owner, user_pw=os.environ.get("PDF_MASTER_USER_PASSWORD") or "",
                     permissions=flags)
    else:
        shutil.copy2(draft, target)
    backup = snapshot(project, "publish")
    receipt = {
        "schema": DELIVERY_SCHEMA,
        "published": _now(),
        "pdf": project.rel(target),
        "sha256": sha256(target),
        "bytes": target.stat().st_size,
        "pages": (report.get("pdf") or {}).get("pages"),
        "title": project.document.get("title"),
        "encrypted": bool(encryption),
        "encryption_note": (
            "No user password is set: the file opens without a password, but editing and extraction "
            "follow the permission flags. Set PDF_MASTER_USER_PASSWORD to require one."
            if encryption and not os.environ.get("PDF_MASTER_USER_PASSWORD") else None
        ) if encryption else None,
        "report": project.rel(project.report_path),
        "backup": project.rel(backup),
        "environment": report.get("environment", {}),
    }
    (project.exports / f"{project.slug}.delivery.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def exit_code_for(report: dict[str, Any]) -> int:
    return EXIT_CHECK_FAILED if report.get("status") != "passed" else 0
