#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project lifecycle commands for pdf-master.

    python pdf_project.py init <name> [--quick-generate | --guided] [--format A4]
    python pdf_project.py import-sources <project> <sources...>
    python pdf_project.py inspect-reference <project> <reference.pdf...>
    python pdf_project.py meta <project> [--set key=value ...]
    python pdf_project.py scaffold-spec <project>
    python pdf_project.py compile-lock <project>
    python pdf_project.py validate <project>
    python pdf_project.py quick-verify <project>
    python pdf_project.py reconstruct-spec <project>
    python pdf_project.py info <project>
    python pdf_project.py next-commands <project> [--stage init|author|verify|publish]
    python pdf_project.py section-context <project> <section-id>
    python pdf_project.py figures <project> [--section ID]
    python pdf_project.py match-figures <project> [--section ID] [--vision-response FILE]
    python pdf_project.py components
    python pdf_project.py theme-spec [<project>]
    python pdf_project.py doctor

Every command prints a compact summary, or a JSON receipt with ``--json``.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import (  # noqa: E402
    browser, builder, cli, figures, frontmatter, pipeline, postprocess, preview, project as project_module,
    spec, theme, theme_spec, tokens as tokens_module, vocabulary,
)
from pdfm.console import emit, warn  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, fail  # noqa: E402
from pdfm.paths import SCRIPTS_DIR, TEMPLATES_DIR, posix  # noqa: E402

TOOL = "pdf_project.py"


def _script(name: str) -> str:
    return f'python "{posix(SCRIPTS_DIR / name)}"'


def _quote(path: Path | str) -> str:
    return f'"{posix(path)}"'


def _load_report(project: project_module.Project) -> dict[str, Any] | None:
    """Return the publishable report, or ``None`` when it is missing or unreadable."""
    if not project.report_path.is_file():
        return None
    try:
        return json.loads(project.report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def detect_stage(project: project_module.Project) -> str:
    """Return the stage a project is ready for."""
    from pdfm.builder import discover

    if not discover(project.content):
        return "init"
    report = _load_report(project)
    if report and report.get("status") == "passed" and project.draft_pdf.is_file():
        if (report.get("pdf") or {}).get("sha256") == pipeline.sha256(project.draft_pdf) \
                and pipeline.inputs_status(project, report)["state"] == "current":
            return "publish"
    if project.manifest_path.is_file():
        return "verify"
    return "author"


def next_commands(project: project_module.Project, stage: str | None = None) -> dict[str, Any]:
    """Return read-only command examples for a stage."""
    stage = stage or detect_stage(project)
    root = _quote(project.root)
    table = {
        "init": {
            "commands": [],
            "notes": ["Author section files under content/ (see references/executor.md).",
                      "Set document metadata with pdf_project.py meta."],
        },
        "author": {
            "commands": [f"{_script('build_document.py')} {root} --json",
                         f"{_script('pdf_check.py')} {root} --stage static --json"],
            "notes": ["Build to surface content-contract issues before rendering."],
        },
        "verify": {
            "commands": [f"{_script('pdf_project.py')} quick-verify {root} --json"],
            "notes": ["quick-verify builds, checks, renders the draft and writes the contact sheet."],
        },
        "publish": {
            "commands": [f"{_script('render_pdf.py')} {root} --publish-draft --json"],
            "notes": ["Publishing refuses a stale or failing report."],
        },
    }
    if stage not in table:
        fail("unknown_stage", f"Unknown stage '{stage}'.", hint="Use init, author, verify or publish.")
    report = _load_report(project)
    inputs = pipeline.inputs_status(project, report)
    notes = list(table[stage]["notes"])
    if inputs["state"] == "stale":
        paths = ", ".join(item["path"] for item in inputs["changed"][:5])
        notes.append(f"Inputs changed since the last verification ({paths}); quick-verify again before publishing.")
    elif inputs["state"] == "unverified" and report is not None:
        notes.append("The latest report carries no input record; quick-verify again before publishing.")
    return {"stage": stage, **table[stage], "notes": notes, "inputs": inputs}


# -- handlers ---------------------------------------------------------------

def cmd_init(args: argparse.Namespace) -> int:
    project = project_module.init(
        args.name,
        mode="guided" if args.guided else "quick",
        page_format=args.format,
        directory=args.dir,
        language=args.language,
    )
    theme.ensure(project.theme)
    project.record(TOOL, sys.argv[1:], {"mode": project.mode, "format": project.page_format})
    payload = {
        "ok": True,
        "project": posix(project.root),
        "mode": project.mode,
        "page_format": project.page_format,
        "language": project.document["language"],
        "next": next_commands(project, "init"),
    }
    emit(payload, args.json, human="\n".join([
        f"Project created: {payload['project']}",
        f"Mode: {payload['mode']}  Format: {payload['page_format']}  Language: {payload['language']}",
        "Next: author section files under content/, then run quick-verify.",
    ]))
    return 0


def _unique(target: Path) -> Path:
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    index = 2
    while True:
        candidate = target.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def cmd_import_sources(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    stored: list[dict[str, Any]] = []
    for raw in args.sources:
        source = Path(raw).expanduser()
        if not source.exists():
            fail("source_not_found", f"Source does not exist: {source}")
        target = _unique(project.sources / source.name)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
        stored.append({"source": posix(source), "stored": project.rel(target), "type": source.suffix.lower().lstrip(".")})

    converted: list[dict[str, Any]] = []
    converter = SCRIPTS_DIR / "source_to_md.py"
    if converter.is_file():
        inputs = [str(project.root / item["stored"]) for item in stored]
        result = subprocess.run(
            [sys.executable, str(converter), *inputs, "-o", str(project.sources), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode == 0 and result.stdout.strip():
            try:
                converted = json.loads(result.stdout).get("items", [])
            except json.JSONDecodeError:
                warn("source_to_md.py did not return JSON; sources were copied without conversion.")
        else:
            warn(f"source_to_md.py failed (exit {result.returncode}): {result.stderr.strip()[:200]}")
    else:
        warn("source_to_md.py is not installed; sources were copied without conversion.")

    index = {"sources": stored, "converted": converted}
    project.analysis.mkdir(parents=True, exist_ok=True)
    (project.analysis / "source_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    project.record(TOOL, sys.argv[1:], {"sources": len(stored), "converted": len(converted)})
    payload = {"ok": True, "sources": len(stored), "converted": len(converted),
               "index": project.rel(project.analysis / "source_index.json"), "items": stored}
    emit(payload, args.json, human="\n".join([
        f"Imported {len(stored)} source(s) into sources/; converted {len(converted)} to Markdown.",
        f"Index: {payload['index']}",
    ]))
    return 0


def _dominant_colors(page: Any, count: int = 6) -> list[str]:
    from PIL import Image

    pix = page.get_pixmap(dpi=36)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    quantized = image.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette() or []
    totals: dict[str, int] = {}
    for index, pixels in enumerate(quantized.getdata()):
        base = index * 3
        hex_color = "#%02x%02x%02x" % tuple(palette[base:base + 3])
        totals[hex_color] = totals.get(hex_color, 0) + pixels
    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return [color for color, _ in ordered[:count]]


def cmd_inspect_reference(args: argparse.Namespace) -> int:
    import fitz

    project = project_module.load(args.project)
    results: list[dict[str, Any]] = []
    for raw in args.references:
        source = Path(raw).expanduser()
        if not source.is_file():
            fail("reference_not_found", f"Reference does not exist: {source}")
        slug = project_module.slugify(source.stem)
        target = project.analysis / "references" / slug
        target.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(source)
        try:
            pages = doc.page_count
            first = doc[0]
            lefts, rights, tops, bottoms = [], [], [], []
            fonts: set[str] = set()
            for index in range(min(pages, 20)):
                page = doc[index]
                for block in page.get_text("blocks"):
                    if str(block[4]).strip():
                        lefts.append(block[0])
                        rights.append(block[2])
                        tops.append(block[1])
                        bottoms.append(block[3])
                fonts.update(font[3] for font in page.get_fonts(full=True) if font[3])
            summary = {
                "reference": posix(source),
                "pages": pages,
                "page_size_pt": [round(first.rect.width, 1), round(first.rect.height, 1)],
                "page_size_mm": [round(first.rect.width / 72 * 25.4, 1), round(first.rect.height / 72 * 25.4, 1)],
                "margins_mm": {
                    "left": round(min(lefts) / 72 * 25.4, 1) if lefts else None,
                    "right": round((first.rect.width - max(rights)) / 72 * 25.4, 1) if rights else None,
                    "top": round(min(tops) / 72 * 25.4, 1) if tops else None,
                    "bottom": round((first.rect.height - max(bottoms)) / 72 * 25.4, 1) if bottoms else None,
                },
                "fonts": sorted(fonts)[:20],
                "dominant_colors": _dominant_colors(first),
                "outline_entries": len(doc.get_toc()),
                "metadata": {k: doc.metadata.get(k) for k in ("title", "author", "producer")},
                "characters": sum(len(doc[i].get_text()) for i in range(min(pages, 20))),
            }
        finally:
            doc.close()
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
        images = preview.render_pages(source, target / "preview" / "pages", dpi=72)
        sheet = preview.contact_sheet(images, [], target / "preview" / "contact_sheet.png", columns=4, thumb_width=220)
        summary["contact_sheet"] = posix(sheet)
        results.append({"slug": slug, "summary": project.rel(target / "summary.json"),
                        "contact_sheet": project.rel(sheet), "pages": summary["pages"]})
    project.record(TOOL, sys.argv[1:], {"references": len(results)})
    payload = {"ok": True, "references": results}
    emit(payload, args.json, human="\n".join(
        [f"{item['slug']}: {item['pages']} pages -> {item['summary']}" for item in results]
        or ["No references inspected."]))
    return 0


def cmd_meta(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    document = project.document
    for assignment in args.set or []:
        key, _, value = assignment.partition("=")
        key = key.strip()
        if key not in document:
            fail("unknown_meta_key", f"Unknown document key '{key}'.",
                 hint="Allowed: " + ", ".join(sorted(document)))
        if key == "keywords":
            document[key] = [v.strip() for v in value.split(",") if v.strip()]
        else:
            document[key] = value
    project.save()
    project.record(TOOL, sys.argv[1:], {"keys": sorted(document)})
    emit({"ok": True, "document": document}, args.json,
         human="\n".join(f"{key}: {value}" for key, value in document.items() if value))
    return 0


def cmd_scaffold_spec(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    source = TEMPLATES_DIR / "scaffolds" / "design_spec.md"
    if not source.is_file():
        fail("scaffold_missing", f"Template scaffold is missing: {source}")
    target = project.root / spec.SPEC_FILE
    if target.exists() and not args.force:
        fail("spec_exists", f"{spec.SPEC_FILE} already exists.", hint="Pass --force to overwrite.")
    shutil.copy2(source, target)
    project.record(TOOL, sys.argv[1:], {"spec": project.rel(target)})
    emit({"ok": True, "spec": project.rel(target)}, args.json,
         human=f"Created {project.rel(target)}. Record only the constraints the user actually set.")
    return 0


def cmd_compile_lock(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    receipt = spec.compile_lock(project)
    project.record(TOOL, sys.argv[1:], receipt)
    emit({"ok": True, **receipt}, args.json, human="\n".join([
        f"Lock: {receipt['path']}",
        f"Outline mode: {receipt['outline_mode']}  Locked fields: {receipt['locked_fields']}  "
        f"Forbidden rules: {receipt['forbidden']}",
        "Unrestricted: " + (", ".join(receipt["unrestricted"]) or "(none)"),
        "Applied layers: " + (", ".join(f"{x['kind']}:{x['id']}" for x in receipt["applied_layers"]) or "(none)"),
    ]))
    return 0


def cmd_reconstruct_spec(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    manifest = builder.load_manifest(project)
    target = spec.reconstruct(project, manifest)
    project.record(TOOL, sys.argv[1:], {"archive": project.rel(target)})
    emit({"ok": True, "archive": project.rel(target)}, args.json, human=f"Archived as-built spec: {project.rel(target)}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    problems: list[str] = []
    tokens_module.load(project.theme)
    for path in sorted(project.content.glob("*")):
        if path.is_file() and path.suffix.lower() in (".md", ".html") and not path.name.startswith("_"):
            try:
                frontmatter.parse(path.read_text(encoding="utf-8-sig"), project.rel(path))
            except Exception as exc:  # noqa: BLE001 - collected for the receipt
                problems.append(str(exc))
    for entry in sorted(project.exports.iterdir()) if project.exports.is_dir() else []:
        if entry.suffix.lower() not in (".pdf", ".json"):
            problems.append(f"exports/ contains a non-deliverable file: {entry.name}")
    try:
        manifest = builder.build(project)
        issues = manifest["content_issues"]
    except Exception as exc:  # noqa: BLE001 - structural build failure
        problems.append(str(exc))
        issues = []
    status = "failed" if problems or issues else "passed"
    project.record(TOOL, sys.argv[1:], {"status": status, "problems": len(problems)}, status=status)
    payload = {"ok": status == "passed", "status": status, "problems": problems,
               "content_issues": issues, "next": next_commands(project)}
    emit(payload, args.json, human="\n".join(
        [f"Status: {status}"] + [f"  problem: {p}" for p in problems]
        + [f"  issue: {i['code']} [{i.get('section', '')}] {i['message']}" for i in issues[:20]]
        + [f"Next stage: {payload['next']['stage']}"]))
    return 0 if status == "passed" else EXIT_CHECK_FAILED


def cmd_quick_verify(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    report = pipeline.quick_verify(project, with_preview=not args.no_preview, watermark=args.watermark)
    project.record(TOOL, sys.argv[1:], {"status": report["status"], "failed_step": report["failed_step"],
                                        "errors": report["summary"]["errors"]}, status=report["status"])
    if args.json:
        emit(report, True)
        return pipeline.exit_code_for(report)
    lines = [f"Status: {report['status']}"
             + (f"  (failed step: {report['failed_step']})" if report["failed_step"] else ""),
             f"Errors: {report['summary']['errors']}  Warnings: {report['summary']['warnings']}"]
    for issue in report["errors"][:25]:
        location = f" [{issue.get('section')}]" if issue.get("section") else ""
        lines.append(f"  ERROR {issue['code']}{location}: {issue['message']}")
    for issue in report["warnings"][:25]:
        location = f" [{issue.get('section')}]" if issue.get("section") else ""
        lines.append(f"  warn  {issue['code']}{location}: {issue['message']}")
    if report.get("preview"):
        lines.append(f"Contact sheet: {report['preview']['contact_sheet']}")
    if report.get("pdf"):
        lines.append(f"Draft: {report['pdf']['path']} ({report['pdf']['pages']} pages)")
    emit({"ok": report["status"] == "passed"}, False, human="\n".join(lines))
    return pipeline.exit_code_for(report)


def cmd_info(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    content_files = builder.discover(project.content)
    report = _load_report(project)
    exports = sorted(p.name for p in project.exports.iterdir()) if project.exports.is_dir() else []
    payload = {
        "ok": True,
        "project": posix(project.root),
        "name": project.name,
        "mode": project.mode,
        "page_format": project.page_format,
        "document": project.document,
        "templates": project.data.get("templates", {}),
        "sections": len(content_files),
        "content_files": [project.rel(p) for p in content_files],
        "report_status": report.get("status") if report else None,
        "draft": project.rel(project.draft_pdf) if project.draft_pdf.is_file() else None,
        "exports": exports,
        "stage": detect_stage(project),
    }
    emit(payload, args.json, human="\n".join([
        f"Project: {payload['project']}",
        f"Mode: {payload['mode']}  Format: {payload['page_format']}  Sections: {payload['sections']}",
        f"Report: {payload['report_status'] or '(none)'}  Stage: {payload['stage']}",
        f"Exports: {', '.join(exports) or '(none)'}",
    ]))
    return 0


def cmd_next_commands(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    payload = {"ok": True, **next_commands(project, args.stage)}
    emit(payload, args.json, human="\n".join(
        [f"Stage: {payload['stage']}"] + payload["commands"] + [f"note: {n}" for n in payload["notes"]]))
    return 0


def cmd_section_context(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    if not project.manifest_path.is_file():
        builder.build(project)
    manifest = builder.load_manifest(project)
    section = next((s for s in manifest["sections"] if s["id"] == args.section_id or s["file"] == args.section_id), None)
    if section is None:
        fail("section_not_found", f"No section '{args.section_id}'.",
             hint="Known ids: " + ", ".join(s["id"] for s in manifest["sections"]))
    headings = [h for h in manifest["headings"] if h["section"] == section["id"]]
    page_map_path = project.build / "page_map.json"
    page_map = json.loads(page_map_path.read_text(encoding="utf-8")).get("page_map", {}) if page_map_path.is_file() else {}
    payload = {"ok": True, "section": section, "headings": headings,
               "pages": {"start": page_map.get(section["id"])}}
    emit(payload, args.json, human="\n".join([
        f"{section['id']}  {section['role']}  {section['title']}",
        f"File: {section['file']}  chars: {section['chars']}  figures: {section['figures']}  "
        f"tables: {section['tables']}",
        "Headings: " + (", ".join(f"h{h['level']} {h['text']}" for h in headings) or "(none)"),
    ]))
    return 0


def cmd_figures(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    payload = {"ok": True, **figures.inventory(project, section=args.section)}
    project.record(TOOL, sys.argv[1:], {"figures": len(payload["figures"]), "issues": len(payload["issues"])})
    lines = [f"Figures: {len(payload['figures'])}  record: {payload['record'] or '(none)'}"]
    for item in payload["figures"]:
        binding = item.get("binding") or {}
        state = (f"binding r{binding.get('revision')} {binding.get('status')}"
                 + (" locked" if binding.get("locked") else "")) if binding else "unbound"
        lines.append(f"  {item['id']}  [{item['section']}#{item['ordinal']}]  {item['intent']}  "
                     f"{state}  asset: {item.get('asset') or '(inline)'}")
    for issue in payload["issues"][:20]:
        lines.append(f"  {issue['severity']} {issue['code']}: {issue['message']}")
    emit(payload, args.json, human="\n".join(lines))
    return 0


def cmd_match_figures(args: argparse.Namespace) -> int:
    project = project_module.load(args.project)
    vision_responses: Any = None
    if args.vision_response:
        try:
            vision_responses = json.loads(Path(args.vision_response).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            fail("vision_response_invalid", f"Cannot read vision responses: {exc}",
                 hint="Pass a JSON list of responses or an object keyed by request_id.")
    payload = {"ok": True, **figures.match_project(project, section=args.section,
                                                    vision_responses=vision_responses)}
    project.record(TOOL, sys.argv[1:], {"figures": payload["summary"]["total"],
                                        "approved": payload["summary"]["approved"],
                                        "deferred": payload["summary"]["deferred"]})
    summary = payload["summary"]
    lines = [f"Matched {summary['total']} figure(s): approved {summary['approved']}, deferred {summary['deferred']}, "
             f"needs_review {summary['needs_review']}, omitted {summary['omitted']}, locked {summary['locked']}  "
             f"(offline: {payload['offline']}, vision: {'available' if payload['vision']['available'] else 'unavailable'})"]
    for item in payload["figures"]:
        choice = item.get("selection") or item.get("recommended")
        choice_id = choice["id"] if choice else "(none)"
        lines.append(f"  {item['figure_id']}: {item['status']} -> {choice_id}  ({item['reason']})")
        for alternative in item.get("alternatives", [])[:3]:
            lines.append(f"      alt {alternative['id']}: {alternative.get('reason', '')}")
    for omission in payload["omissions"]:
        lines.append(f"  omitted {omission['figure_id']}: {omission['reason']} (fallback {omission['fallback']})")
    emit(payload, args.json, human="\n".join(lines))
    return 0


def cmd_components(args: argparse.Namespace) -> int:
    data = vocabulary.load_vocabulary()
    components = data["components"]
    if args.json:
        emit({"ok": True, "components": components, "utility_classes": data["utility_classes"],
              "elements": sorted(data["elements"])}, True)
        return 0
    lines: list[str] = []
    for name, item in components.items():
        lines.append(f"{name}: <{item['element']} class=\"{item['class']}\"> — {item['purpose']}")
        lines.append(f"    children: {item['children']}")
        lines.append(f"    example:  {item['example'].splitlines()[0]}")
    emit({"ok": True, "count": len(components)}, False, human="\n".join(lines))
    return 0


def cmd_theme_spec(args: argparse.Namespace) -> int:
    project = project_module.load(args.project) if args.project else None
    receipt = theme_spec.build_theme_spec(project)
    emit(receipt, args.json, human=theme_spec.format_human(receipt))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    import fitz

    dependencies = {}
    missing = []
    for module, dist in (("playwright", "playwright"), ("fitz", "pymupdf"), ("lxml", "lxml"),
                         ("markdown_it", "markdown-it-py"), ("jinja2", "Jinja2"), ("yaml", "PyYAML"),
                         ("PIL", "Pillow"), ("fontTools", "fonttools")):
        try:
            __import__(module)
            from importlib.metadata import version

            dependencies[dist] = version(dist)
        except Exception:  # noqa: BLE001 - reported, not raised
            dependencies[dist] = None
            missing.append(dist)

    browser_info: dict[str, Any] = {"resolved": None}
    if not missing:
        try:
            with browser.open_browser() as (instance, spec_):
                page = instance.new_page()
                browser_info = {"resolved": spec_.describe(), "user_agent": page.evaluate("navigator.userAgent")}
        except Exception as exc:  # noqa: BLE001 - reported in the receipt
            browser_info = {"resolved": None, "error": str(exc)[:200]}
    browser_info["candidates"] = [c.describe() for c in browser.candidates()]

    running_family = "DengXian"
    theme_dir = None
    if args.project:
        project = project_module.load(args.project)
        theme_dir = project.theme
        running_family = tokens_module.load(project.theme)["running"].get("font", "DengXian")
    running_file = postprocess.resolve_font_file(running_family, theme_dir)
    installed = [family for family in sorted(postprocess.FONT_FILES)
                 if postprocess.resolve_font_file(family) is not None]

    payload = {
        "ok": not missing and bool(browser_info.get("resolved")),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "dependencies": dependencies,
        "missing_dependencies": missing,
        "browser": browser_info,
        "fonts": {
            "running_font": {"family": running_family, "file": str(running_file) if running_file else None},
            "installed_static_families": installed,
        },
        "harness_notes": [
            "Vision: the host must tell the agent whether it can read images; otherwise skip visual review.",
            "Live preview: pdf-master can serve a local preview page, but a human needs a browser to use it.",
            "Interactive gates: in a non-interactive harness the user must explicitly delegate confirmation.",
        ],
    }
    human = "\n".join([
        f"Python {payload['python']} on {payload['platform']}",
        "Dependencies: " + (", ".join(f"{k}={v}" for k, v in dependencies.items() if v) or "(none)"),
        "Missing: " + (", ".join(missing) or "(none)"),
        f"Browser: {browser_info.get('resolved') or browser_info.get('error', 'unavailable')}",
        f"Running font: {running_family} -> {running_file or 'NOT FOUND'}",
        "Installed static families: " + ", ".join(installed),
    ])
    emit(payload, args.json, human=human)
    return 0 if payload["ok"] else EXIT_CHECK_FAILED


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="pdf-master project lifecycle commands.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create a project directory")
    p.add_argument("name")
    mode_group = p.add_mutually_exclusive_group()
    mode_group.add_argument("--quick-generate", action="store_true", help="Quick Mode (default)")
    mode_group.add_argument("--guided", action="store_true", help="Guided Mode with confirmation and a locked spec")
    p.add_argument("--format", default="A4", help="Registered page format")
    p.add_argument("--dir", help="Parent directory for the project (default: projects/)")
    p.add_argument("--language", help="Document language as BCP-47, for example zh-CN")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_init)

    p = sub.add_parser("import-sources", help="Copy content sources into sources/ and convert them")
    p.add_argument("project")
    p.add_argument("sources", nargs="+")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_import_sources)

    p = sub.add_parser("inspect-reference", help="Analyze one-off visual reference PDFs without importing content")
    p.add_argument("project")
    p.add_argument("references", nargs="+")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_inspect_reference)

    p = sub.add_parser("meta", help="Show or set document metadata")
    p.add_argument("project")
    p.add_argument("--set", action="append", metavar="KEY=VALUE")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_meta)

    p = sub.add_parser("scaffold-spec", help="Create design_spec.md from the versioned scaffold")
    p.add_argument("project")
    p.add_argument("--force", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_scaffold_spec)

    p = sub.add_parser("compile-lock", help="Validate design_spec.md and derive spec_lock.md")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_compile_lock)

    p = sub.add_parser("reconstruct-spec", help="Archive the built document as design_spec.as-built.md")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_reconstruct_spec)

    p = sub.add_parser("validate", help="Validate project structure and content contracts")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_validate)

    p = sub.add_parser("quick-verify", help="Build, check, render the draft and preview it")
    p.add_argument("project")
    p.add_argument("--no-preview", action="store_true")
    p.add_argument("--watermark")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_quick_verify)

    p = sub.add_parser("info", help="Print project metadata")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_info)

    p = sub.add_parser("next-commands", help="Print read-only command examples for the current stage")
    p.add_argument("project")
    p.add_argument("--stage", choices=("init", "author", "verify", "publish"))
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_next_commands)

    p = sub.add_parser("section-context", help="Print one deterministic per-section view")
    p.add_argument("project")
    p.add_argument("section_id")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_section_context)

    p = sub.add_parser("figures", help="List figure placements, resolved bindings and planning records")
    p.add_argument("project")
    p.add_argument("--section", help="Filter by section id or figure id")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_figures)

    p = sub.add_parser("match-figures", help="Plan, match and rank local figure candidates (offline by default)")
    p.add_argument("project")
    p.add_argument("--section", help="Filter by section id or figure id")
    p.add_argument("--vision-response", metavar="FILE",
                   help="JSON vision responses keyed by request_id; without it the command defers approval")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_match_figures)

    p = sub.add_parser("components", help="Print the component vocabulary")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_components)

    p = sub.add_parser("theme-spec", help="Print projected CSS variables, layer order and real shell class hooks (read-only)")
    p.add_argument("project", nargs="?", default=None, help="Project directory (default tokens and shells when omitted)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_theme_spec)

    p = sub.add_parser("doctor", help="Report tool, browser and font availability")
    p.add_argument("--project", help="Resolve the running font against this project's theme")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_doctor)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
