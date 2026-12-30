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
from typing import Any, Callable

from . import browser, builder, checks_dom, checks_pdf, checks_static, figure_measure, pagemap, postprocess, preview, tokens as tokens_module, vocabulary
from .errors import EXIT_CHECK_FAILED, PdfmError, fail
from .project import Project, backup_target, snapshot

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


def _canonical(payload: Any) -> bytes:
    """Return the canonical JSON bytes of a payload."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def render_settings(watermark: str | None = None) -> dict[str, Any]:
    """Return the canonical render settings that change the draft."""
    return {"watermark": watermark or None}


def bind_inputs(record: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    """Bind a source record to render settings.

    The source digest is shared by every render variant of one revision; the
    render digest also covers the settings, so a watermarked and an unmarked
    draft of the same sources carry different render digests.
    """
    bound: dict[str, Any] = {
        "schema": builder.INPUT_SCHEMA,
        "source": record["source"],
        "render": "sha256:" + hashlib.sha256(
            _canonical({"schema": builder.INPUT_SCHEMA, "source": record["source"], "settings": settings})
        ).hexdigest(),
        "settings": settings,
    }
    if "files" in record:
        bound["files"] = record["files"]
    return bound


def _is_source_record(record: Any) -> bool:
    """Return True when a build record is versioned and its digest matches its file list."""
    if not isinstance(record, dict) or record.get("schema") != builder.INPUT_SCHEMA:
        return False
    if not isinstance(record.get("files"), list):
        return False
    try:
        return builder.source_digest(record["files"]) == record.get("source")
    except (TypeError, ValueError):
        return False


def _is_bound_record(record: Any) -> bool:
    """Return True when a bound record is versioned and its render digest matches source and settings."""
    if not isinstance(record, dict) or record.get("schema") != builder.INPUT_SCHEMA:
        return False
    if not isinstance(record.get("source"), str) or not isinstance(record.get("settings"), dict):
        return False
    try:
        return bind_inputs({"source": record["source"]}, record["settings"])["render"] == record.get("render")
    except (TypeError, ValueError):
        return False


def _current_inputs(project: Project) -> dict[str, Any] | None:
    """Resolve the project's inputs now; ``None`` when the project no longer resolves."""
    try:
        return builder.resolve_inputs(project)
    except PdfmError:
        return None


def _changed_paths(recorded: list[dict[str, Any]], current: dict[str, Any] | None,
                   project: Project) -> list[dict[str, Any]]:
    """Return the input paths that differ between a recorded list and the project now."""
    before: dict[tuple[str, str], str | None] = {}
    for entry in recorded:
        if isinstance(entry, dict):
            before[(str(entry.get("kind")), str(entry.get("path")))] = entry.get("sha256")
    changes: list[dict[str, Any]] = []
    if current is None:
        # The project no longer resolves: compare what was recorded with what is on disk.
        for (kind, path), digest in before.items():
            if path.startswith("pdfm/"):
                continue
            file = project.root / path
            if kind == "theme":
                try:
                    now: str | None = builder.theme_digest(project)
                except PdfmError:
                    now = None
            elif kind == "metadata":
                now = builder.metadata_digest(project) if file.is_file() else None
            else:
                now = builder.file_digest(file) if file.is_file() else None
            if now == digest:
                continue
            gone = now is None or (kind == "theme" and not file.is_file())
            changes.append({"kind": kind, "path": path, "change": "missing" if gone else "modified"})
        if not changes:
            changes.append({"kind": "project", "path": ".", "change": "unresolved"})
        return sorted(changes, key=lambda item: item["path"])
    after = {(entry["kind"], entry["path"]): entry["sha256"] for entry in current["files"]}
    for key in sorted(set(before) | set(after)):
        if key not in after:
            change = "removed"
        elif key not in before:
            change = "added"
        elif before[key] == after[key]:
            continue
        else:
            change = "missing" if after[key] is None else "modified"
        changes.append({"kind": key[0], "path": key[1], "change": change})
    return changes


def _require_current_inputs(project: Project, record: dict[str, Any]) -> dict[str, Any]:
    """Fail with ``inputs_stale`` unless the project still resolves to the recorded revision."""
    current = _current_inputs(project)
    if current is not None and current["source"] == record["source"]:
        return current
    changed = _changed_paths(record["files"], current, project)
    fail(
        "inputs_stale",
        "Project inputs changed after the last verification.",
        hint="Re-run pdf_project.py quick-verify, then publish again.",
        details={"changed": changed[:50], "changed_total": len(changed), "next": "quick-verify"},
    )


def input_issues(project: Project, manifest: dict[str, Any], render: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return blocking issues when the checked draft is not bound to the project's current inputs.

    A check alone cannot attach new source evidence to an old rendering: the
    build and the render must both carry the versioned record, and the project
    must still resolve to the revision they recorded.
    """
    build_record = manifest.get("inputs")
    render_record = (render or {}).get("inputs")
    if not _is_source_record(build_record) or not _is_bound_record(render_record):
        return [vocabulary.issue(
            "inputs_unverified",
            "The build or the render carries no versioned input record.",
            hint="Re-run pdf_project.py quick-verify to bind the draft to its inputs.",
        )]
    if build_record["source"] != render_record["source"]:
        return [vocabulary.issue(
            "inputs_stale",
            "The draft was rendered from a different build than the current manifest.",
            hint="Re-run pdf_project.py quick-verify.",
        )]
    current = _current_inputs(project)
    if current is not None and current["source"] == build_record["source"]:
        return []
    changed = _changed_paths(build_record["files"], current, project)
    record = vocabulary.issue(
        "inputs_stale",
        f"Project inputs changed after the build: {', '.join(item['path'] for item in changed[:8])}.",
        hint="Re-run pdf_project.py quick-verify; a check alone cannot verify an old rendering against new sources.",
    )
    record["changed"] = changed[:50]
    return [record]


def inputs_status(project: Project, report: dict[str, Any] | None) -> dict[str, Any]:
    """Return the input-binding state of a report: ``current``, ``stale`` or ``unverified``."""
    record = (report or {}).get("inputs")
    if not (_is_source_record(record) and _is_bound_record(record)):
        return {"state": "unverified"}
    current = _current_inputs(project)
    if current is not None and current["source"] == record["source"]:
        return {"state": "current"}
    changed = _changed_paths(record["files"], current, project)
    return {"state": "stale", "changed": changed[:50], "changed_total": len(changed)}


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


def render_draft(project: Project, watermark: str | None = None,
                 render_fn: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build, render until the page map and blank insertions stabilize, post-process and save the draft.

    ``render_fn`` optionally supplies a caller-owned HTML-to-PDF renderer (same signature
    and receipt shape as ``browser.render_pdf``) so long-lived callers can reuse one
    browser page across probe and final passes; the default is ``browser.render_pdf``.
    """
    render_pdf = render_fn or browser.render_pdf
    manifest = builder.build(project, probe=True)
    map_pdf = project.build / "map.pdf"
    render_pdf(project.build / "document.map.html", map_pdf)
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
    sections = manifest["sections"]
    has_odd_break = any(s.get("break") == "odd" for s in sections)
    blank_pages: list[int] = []
    base_starts = {s["id"]: int(page_map[s["id"]]) for s in sections if s["id"] in page_map}
    blanks: list[str] = pagemap.odd_blank_sections(sections, base_starts) if has_odd_break else []
    if has_odd_break:
        # Explicit verso pages for break: odd are inserted in HTML so the body,
        # TOC links, page labels, bookmarks and running chrome share one page order.
        for attempts in range(2, 6):
            manifest = builder.build(project, page_map=page_map, page_count=pages,
                                     probe=True, blank_before=blanks)
            render_pdf(project.build / "document.map.html", map_pdf)
            cur_names = pagemap.read_named_destinations(map_pdf)
            probe_page = cur_names.get("pdfm-probe")
            cur_starts = {h["id"]: int(cur_names[h["id"]]) for h in headings if h["id"] in cur_names}
            next_base = pagemap.recover_base_starts(sections, cur_starts, blanks)
            next_blanks = pagemap.odd_blank_sections(sections, next_base)
            new_pages = (int(probe_page) - 1) if probe_page else pages
            drifted = {k: v for k, v in cur_starts.items() if k in page_map and v != page_map[k]}
            if probe_page and not drifted and new_pages == pages and next_blanks == blanks:
                manifest = builder.build(project, page_map=page_map, page_count=pages, blank_before=blanks)
                first = render_pdf(project.document_html, raw)
                raw_pages = _page_count(raw)
                raw_names = pagemap.read_named_destinations(raw)
                raw_drift = {k: v for k, v in raw_names.items() if k in page_map and v != page_map[k]}
                if raw_pages == pages and not raw_drift:
                    break
                page_map.update({k: int(v) for k, v in raw_names.items() if k in page_map})
                pages = raw_pages
                continue
            if probe_page:
                page_map.update(cur_starts)
                pages = new_pages
            blanks = next_blanks
        else:
            fail("pagemap_unstable",
                 "Pagination did not stabilize after inserting break: odd verso pages and filling contents numbers.",
                 hint="Keep the table of contents one line per entry and avoid content that changes height "
                      "between passes.")
        odd_starts = [int(page_map[s["id"]]) for s in sections if s.get("break") == "odd" and s.get("id") in page_map]
        blank_pages = sorted({int(page_map[sid]) - 1 for sid in blanks if sid in page_map})
        blank_set = set(blank_pages)
        if (len(blank_pages) != len(blank_set)
                or any(p < 1 for p in blank_pages)
                or any(p % 2 != 1 for p in odd_starts)
                or any(int(p) in blank_set for p in page_map.values())):
            fail("pagemap_unstable",
                 "Inserted break: odd verso pages do not match the converged section start pages.",
                 hint="Rebuild the draft and inspect build/page_map.json.")
    else:
        for attempts in range(2, 6):
            manifest = builder.build(project, page_map=page_map, page_count=pages)
            first = render_pdf(project.document_html, raw)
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
    labels = pagemap.page_labels(sections, tokens, page_map, pages, blank_pages=blank_pages)
    outline = pagemap.outline_entries(manifest["headings"], tokens, page_map)
    ranges = pagemap.section_pages(sections, page_map, pages)
    oheadings = pagemap.outline_headings(manifest["headings"], tokens, page_map)
    dest_rows, outline_fallback = postprocess.precise_outline(raw, oheadings, outline, page_map, tokens)
    running_ranges = pagemap.chrome_ranges(sections, page_map, pages, raw, blank_pages=blank_pages)
    label_ranges = pagemap.pymupdf_label_ranges(sections, tokens, page_map,
                                                blank_pages=blank_pages, page_count=pages)
    language = str(manifest["document"].get("language") or "zh-CN")
    receipt = postprocess.finalize(
        raw, project.draft_pdf,
        outline=dest_rows,
        label_ranges=label_ranges,
        ranges=ranges, chrome_ranges=running_ranges,
        tokens=tokens, document=manifest["document"], labels=labels,
        theme_dir=project.theme, language=language, watermark=watermark,
    )
    receipt["outline_fallback"] = outline_fallback
    figure_geometry: dict[str, Any] | None = None
    if manifest.get("figures"):
        spans = {entry["section"]["id"]: (entry["start"], entry["end"]) for entry in ranges}
        measured = figure_measure.measure_figures(project.draft_pdf, manifest["figures"], project, spans)
        figure_geometry = figure_measure.record_geometry(project, manifest, measured)

    result = {
        "schema": RENDER_SCHEMA,
        "rendered": _now(),
        "inputs": bind_inputs(manifest["inputs"], render_settings(watermark)),
        "pdf": project.rel(project.draft_pdf),
        "sha256": sha256(project.draft_pdf),
        "pages": pages,
        "attempts": attempts,
        "page_map": page_map,
        "labels": labels,
        "outline": outline,
        "blank_pages": blank_pages,
        "advisories": advisories,
        "browser": first.get("browser", ""),
        "postprocess": receipt,
        "figure_geometry": figure_geometry,
        "environment": environment(first["browser"]),
    }
    (project.build / "page_map.json").write_text(
        json.dumps({"page_map": page_map, "pages": pages, "labels": labels,
                    "blank_pages": blank_pages, "blank_before": sorted(blanks)},
                   ensure_ascii=False, indent=2) + "\n",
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
    complete = all(stage in stages for stage in ("static", "dom", "pdf"))
    bound: dict[str, Any] | None = None
    if complete:
        issues.extend(input_issues(project, manifest, render))
        if _is_source_record(manifest.get("inputs")) and _is_bound_record((render or {}).get("inputs")):
            bound = bind_inputs(manifest["inputs"], render["inputs"]["settings"])
    errors, warnings = _split(issues)
    report = {
        "schema": REPORT_SCHEMA,
        "generated": _now(),
        "status": "failed" if errors else "passed",
        "complete": complete,
        "inputs": bound,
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
    issues: list[dict[str, Any]] = []
    stage_status: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    manifest: dict[str, Any] | None = None
    render: dict[str, Any] | None = None
    preview_receipt: dict[str, Any] | None = None
    failed_step: str | None = None
    current_step = "static"
    try:
        before = builder.resolve_inputs(project)
        manifest = builder.build(project)
        issues = checks_static.run(project, manifest)
        errors, warnings = _split(issues)
        stage_status["static"] = {"errors": len(errors), "warnings": len(warnings)}
        failed_step = "static" if errors else None

        if failed_step is None:
            current_step = "dom"
            found = checks_dom.run(project, manifest)
            issues.extend(found)
            errors, warnings = _split(issues)
            stage_status["dom"] = {"errors": len(errors), "warnings": len(warnings)}
            if errors:
                failed_step = "dom"
        if failed_step is None:
            current_step = "pdf"
            render = render_draft(project, watermark=watermark)
            tokens = tokens_module.load(project.theme)
            found = checks_pdf.run(project.draft_pdf, dict(manifest, toc_page_numbers=True), render, tokens)
            issues.extend(found)
            errors, warnings = _split(issues)
            stage_status["pdf"] = {"errors": len(errors), "warnings": len(warnings)}
            if errors:
                failed_step = "pdf"
            if with_preview:
                preview_receipt = preview.build(project, labels=render["labels"])

        bound: dict[str, Any] | None = None
        if failed_step is None and render is not None:
            after = builder.resolve_inputs(project)
            revisions = {before["source"], manifest["inputs"]["source"], render["inputs"]["source"], after["source"]}
            if len(revisions) != 1:
                fail("inputs_changed_during_build", "Project inputs changed while quick-verify was running.",
                     hint="Nothing was published. Re-run quick-verify once the project is stable.")
            bound = bind_inputs(after, render_settings(watermark))
    except Exception as exc:  # noqa: BLE001 - persist a failed report before re-raising unchanged
        # Check-stage failures return a failed report normally; unexpected or PdfmError
        # aborts (render, postprocess, preview, changed inputs) must never leave a stale
        # passed report.json behind, yet callers still see the original exception.
        exc_issue = {
            "code": exc.code if isinstance(exc, PdfmError) else "postprocess_exception",
            "severity": "error",
            "message": (exc.message if isinstance(exc, PdfmError)
                        else f"{type(exc).__name__}: {exc}")[:300],
        }
        if isinstance(exc, PdfmError) and exc.hint:
            exc_issue["hint"] = exc.hint
        report_errors = errors + [exc_issue]
        failed_report = {
            "schema": REPORT_SCHEMA,
            "generated": _now(),
            "status": "failed",
            "complete": True,
            "failed_step": current_step,
            "inputs": None,
            "stages": stage_status,
            "errors": report_errors,
            "warnings": warnings,
            "summary": {
                "errors": len(report_errors),
                "warnings": len(warnings),
                "sections": manifest["stats"]["sections"] if manifest else 0,
                "pages": render["pages"] if render else None,
            },
            "pdf": {"path": render["pdf"], "sha256": render["sha256"], "pages": render["pages"]} if render else None,
            "preview": preview_receipt,
            "environment": environment(render["browser"] if render else None),
        }
        _write_report(project, failed_report)
        raise

    report = {
        "schema": REPORT_SCHEMA,
        "generated": _now(),
        "status": "failed" if failed_step else "passed",
        "complete": True,
        "failed_step": failed_step,
        "inputs": bound,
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


def permission_flags(permissions: list[str]) -> int:
    """Return the PyMuPDF permission bitmask for the named permissions."""
    import fitz

    flags = 0
    for name in permissions:
        attr = postprocess.PERMISSIONS.get(name)
        if attr is None:
            fail("unknown_permission", f"Unknown PDF permission '{name}'.",
                 hint="Allowed: " + ", ".join(sorted(postprocess.PERMISSIONS)))
        flags |= int(getattr(fitz, attr))
    return flags


def encryption_passwords(*, require_user: bool) -> tuple[str, str]:
    """Read the owner (and optionally required user) passwords from the environment."""
    owner = os.environ.get("PDF_MASTER_OWNER_PASSWORD") or ""
    user = os.environ.get("PDF_MASTER_USER_PASSWORD") or ""
    missing = []
    if not owner:
        missing.append("PDF_MASTER_OWNER_PASSWORD")
    if require_user and not user:
        missing.append("PDF_MASTER_USER_PASSWORD")
    if missing:
        fail(
            "encryption_password_missing",
            "Encryption requires " + " and ".join(missing) + " in the environment.",
            hint="Export the password(s) in the harness environment; passwords are never accepted on the command line.",
            details={"missing": missing},
        )
    return owner, user


def _scrub(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def encrypt_pdf(source: Path, target: Path, *, permissions: list[str], require_user: bool = False,
                owner_pw: str | None = None, user_pw: str | None = None) -> None:
    """Save an AES-256 encrypted copy of ``source`` at ``target``.

    With ``require_user`` the PDF needs an open password, so both passwords are
    required; otherwise ``user_pw`` is used as given (empty string for owner-only).
    Explicit ``owner_pw`` / ``user_pw`` select per-output credentials without
    mutating ``os.environ``; when omitted, environment passwords are read as before.
    """
    import fitz

    if owner_pw is None or user_pw is None:
        env_owner, env_user = encryption_passwords(require_user=require_user)
    else:
        env_owner, env_user = "", ""
    owner = owner_pw if owner_pw is not None else env_owner
    user = user_pw if user_pw is not None else env_user
    flags = permission_flags(permissions)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with fitz.open(source) as doc:
            doc.save(str(target), garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
                     owner_pw=owner, user_pw=user, permissions=flags)
    except PdfmError:
        raise
    except Exception as exc:  # noqa: BLE001 - scrub credentials from any failure text
        message = _scrub(f"{type(exc).__name__}: {str(exc)[:160]}", owner, user)
        fail("save_failed", f"Could not write the encrypted PDF: {message}",
             hint="Close any viewer that has the output open and retry.")


def _write_delivery(draft: Path, target: Path, encryption: dict[str, Any] | None) -> None:
    """Write the deliverable for a verified draft: a copy, or an AES-256 encrypted save."""
    if not encryption:
        shutil.copy2(draft, target)
        return
    encrypt_pdf(draft, target,
                permissions=list(encryption.get("permissions", ["print", "accessibility"])),
                require_user=False)


def publish(project: Project, encryption: dict[str, Any] | None = None) -> dict[str, Any]:
    """Promote the verified draft into ``exports/`` with a delivery receipt.

    Publication requires a complete passing report whose draft digest and
    versioned input record both still match the project. The deliverable and the
    source snapshot are staged from that one revision and checked again before
    they are committed, so a conflict leaves the previous release intact.
    """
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
    if (report.get("pdf") or {}).get("sha256") != sha256(draft):
        fail("draft_stale", "The draft changed after the last verification.",
             hint="Re-run pdf_project.py quick-verify before publishing.")
    record = report.get("inputs")
    if not (_is_source_record(record) and _is_bound_record(record)):
        fail("inputs_unverified", "The latest report carries no versioned input record.",
             hint="Re-run pdf_project.py quick-verify before publishing.")
    _require_current_inputs(project, record)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    staging = project.build / "publish-staging" / f"{stamp}-{os.getpid()}"
    index = 2
    while staging.exists():
        staging = project.build / "publish-staging" / f"{stamp}-{os.getpid()}-{index}"
        index += 1
    staged_export = staging / "export"
    staged_backup = staging / "backup"
    backup = backup_target(project, "publish")
    target = project.exports / f"{project.slug}.pdf"
    receipt_path = project.exports / f"{project.slug}.delivery.json"
    try:
        staged_export.mkdir(parents=True)
        _write_delivery(draft, staged_export / target.name, encryption)
        snapshot(project, target=staged_backup)
        # Check again before committing: a conflict leaves the previous release intact.
        _require_current_inputs(project, record)
        staged_data = json.loads((staged_backup / "project.json").read_text(encoding="utf-8"))
        if builder.resolve_inputs(Project(root=staged_backup, data=staged_data))["source"] != record["source"]:
            fail("inputs_stale", "The staged source snapshot does not match the verified revision.",
                 hint="Re-run pdf_project.py quick-verify, then publish again.",
                 details={"next": "quick-verify"})
        staged_pdf = staged_export / target.name
        receipt = {
            "schema": DELIVERY_SCHEMA,
            "published": _now(),
            "pdf": project.rel(target),
            "sha256": sha256(staged_pdf),
            "bytes": staged_pdf.stat().st_size,
            "pages": (report.get("pdf") or {}).get("pages"),
            "title": project.document.get("title"),
            "encrypted": bool(encryption),
            "encryption_note": (
                "No user password is set: the file opens without a password, but editing and extraction "
                "follow the permission flags. Set PDF_MASTER_USER_PASSWORD to require one."
                if encryption and not os.environ.get("PDF_MASTER_USER_PASSWORD") else None
            ) if encryption else None,
            "inputs": {key: record[key] for key in ("schema", "source", "render", "settings")},
            "assets": [{"path": entry["path"], "sha256": entry["sha256"]}
                       for entry in record["files"] if entry["kind"] == "asset"],
            "report": project.rel(project.report_path),
            "backup": project.rel(backup),
            "environment": report.get("environment", {}),
        }
        (staged_export / receipt_path.name).write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _commit_release(
            backup=backup, staged_backup=staged_backup,
            staged_pdf=staged_pdf, staged_receipt=staged_export / receipt_path.name,
            target=target, receipt_path=receipt_path,
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            staging.parent.rmdir()
        except OSError:
            pass
    return receipt


def _restore_published_file(saved_copy: Path, target: Path, existed: bool) -> None:
    """Restore one export file from its pre-transaction copy, or remove a newly added file."""
    if existed and saved_copy.is_file():
        try:
            os.replace(saved_copy, target)
        except OSError:
            shutil.copyfile(saved_copy, target)
    elif not existed and target.exists():
        target.unlink()


def _commit_release(*, backup: Path, staged_backup: Path, staged_pdf: Path,
                    staged_receipt: Path, target: Path, receipt_path: Path) -> None:
    """Commit backup snapshot, published PDF and receipt as one recoverable transaction.

    The backup snapshot moves first, then the PDF, with the receipt committed last.
    Before replacing an existing PDF, a rollback copy is kept outside exports/. Any
    failure restores the previous PDF, removes only the backup directory added by
    this attempt, and leaves pre-existing backups and receipts untouched.
    """
    rollback_dir = staged_pdf.parent.parent / "rollback"
    rollback_dir.mkdir(parents=True, exist_ok=True)
    saved_pdf = rollback_dir / target.name
    had_pdf = target.exists()
    if had_pdf:
        shutil.copyfile(target, saved_pdf)

    project_exports = target.parent
    project_exports.mkdir(parents=True, exist_ok=True)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup_moved = False
    try:
        shutil.move(str(staged_backup), str(backup))
        backup_moved = True
        os.replace(staged_pdf, target)
        os.replace(staged_receipt, receipt_path)
    except Exception as exc:  # noqa: BLE001 - roll back any partial commit step
        rollback_errors: list[str] = []
        try:
            _restore_published_file(saved_pdf, target, had_pdf)
        except Exception as restore_exc:  # noqa: BLE001 - report rollback trouble
            rollback_errors.append(f"restore pdf: {str(restore_exc)[:160]}")
        if backup_moved and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
            if backup.exists():
                rollback_errors.append("backup directory could not be removed")
        if isinstance(exc, PdfmError):
            raise
        fail(
            "publish_failed",
            "Publication could not be committed; the previous PDF and receipt remain intact.",
            hint="Close any program holding the export PDF or delivery receipt open and retry --publish-draft.",
            details={"reason": f"{type(exc).__name__}: {str(exc)[:200]}",
                     "rolled_back": not rollback_errors, "rollback_errors": rollback_errors},
        )


def exit_code_for(report: dict[str, Any]) -> int:
    return EXIT_CHECK_FAILED if report.get("status") != "passed" else 0
