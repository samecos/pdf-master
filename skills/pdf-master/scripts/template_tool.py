#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Template workspaces: list, show, validate, apply, register, reindex.

Four reusable kinds travel independently:

    style   visual direction (tokens + component CSS)
    deck    recurring document type (defaults + starter sections)
    brand   identity truth (colours, fonts, logo, legal line)
    layout  page geometry and section shells (the page roster)

Runtime resolution is index-derived only: a root must come from
``template_tool.py list`` or be an explicit directory containing a manifest.
Bare names are never resolved to a path. ``reindex`` is a maintainer command
that rebuilds the built-in index from the manifests on disk.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, tokens as tokens_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.paths import TEMPLATES_DIR, posix  # noqa: E402
from pdfm.project import load  # noqa: E402

TOOL = "template_tool.py"
KINDS = ("style", "layout", "brand", "deck")
KIND_DIR = {"style": "styles", "layout": "layouts", "brand": "brands", "deck": "decks"}
MANIFEST = {"style": "style.json", "layout": "layout.json", "brand": "brand.json", "deck": "deck.json"}
LAYER_CSS = {"style": "style.css", "layout": "layout.css", "brand": "brand.css", "deck": "deck.css"}
#: Token precedence when several kinds are applied together (later wins).
PRECEDENCE = ("style", "deck", "brand", "layout")
APPLIED_FILE = "applied.json"
INDEX_SCHEMA = "pdf-master-template-index/1"
MANIFEST_SCHEMA = "pdf-master-{kind}/1"
SHELL_ROLES = ("cover", "toc", "frontmatter", "chapter", "appendix", "colophon", "fullbleed")
#: Token groups each kind may set. A workspace that reaches outside its ownership
#: is invalid: styles never fix geometry, layouts never fix colour or type.
OWNED_TOKENS = {
    "style": {"typography", "color", "spacing", "cover"},
    "deck": {"numbering", "page_labels", "toc", "outline", "running", "figures"},
    "brand": {"color", "typography"},
    "layout": {"page", "page_labels", "running"},
}
EXTERNAL_RE = re.compile(r"^(https?:)?//|^[a-zA-Z][a-zA-Z0-9+.-]*:")
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
EMPTY_LAYER = "/* pdf-master: this layer is not applied */\n"
REQUIRED = {
    "style": ("id", "name", "summary"),
    "layout": ("id", "name", "summary"),
    "brand": ("id", "name", "summary"),
    "deck": ("id", "name", "summary", "kind"),
}
SAMPLE_CONTEXT = {
    "id": "sec-00", "role": "chapter", "title": "示例标题", "subtitle": "示例副标题", "kicker": "示例眉标",
    "number": "第一章", "body": "<p>正文</p>", "toc": '<nav class="toc"></nav>', "meta_line": "作者 · 2026-01-01",
    "document": {"title": "文档", "author": "作者", "date": "2026-01-01", "version": "v1", "confidentiality": ""},
    "assets": {"logo": ""}, "meta": {},
}


# -- indexes ---------------------------------------------------------------

def index_paths(kind: str) -> list[Path]:
    name = f"{KIND_DIR[kind]}_index.json"
    return [TEMPLATES_DIR / KIND_DIR[kind] / name, TEMPLATES_DIR / "local" / KIND_DIR[kind] / name]


def load_index(kind: str) -> list[dict[str, Any]]:
    """Return every registered entry for a kind, built-in first."""
    entries: list[dict[str, Any]] = []
    for path in index_paths(kind):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail("index_invalid", f"{path}: invalid JSON: {exc}")
        scope = "local" if "local" in path.parts else "builtin"
        for entry in data.get("entries", []):
            root = Path(entry["root"])
            if not root.is_absolute():
                root = (path.parent.parent / root).resolve()
            entries.append({**entry, "kind": kind, "scope": scope, "root": posix(root)})
    return entries


def resolve_root(value: str, kind: str | None = None) -> tuple[str, Path, dict[str, Any]]:
    """Resolve an exact registered root or an explicit workspace directory."""
    registered = {entry["root"]: entry for k in KINDS for entry in load_index(k)}
    normalized = posix(Path(value).expanduser())
    if normalized in registered:
        entry = registered[normalized]
        if kind and entry["kind"] != kind:
            fail("template_kind_mismatch", f"{value} is a {entry['kind']} workspace, not {kind}.")
        root = Path(entry["root"])
        return entry["kind"], root, _read_manifest(entry["kind"], root)
    candidate = Path(value).expanduser()
    for candidate_kind in ([kind] if kind else KINDS):
        manifest_path = candidate / MANIFEST[candidate_kind]
        if manifest_path.is_file():
            return candidate_kind, candidate.resolve(), _read_manifest(candidate_kind, candidate)
    fail(
        "template_root_not_registered",
        f"'{value}' is neither a registered root nor a workspace directory.",
        hint="Run template_tool.py list --json and pass an exact root; bare names are never resolved.",
    )


def _read_manifest(kind: str, root: Path) -> dict[str, Any]:
    path = root / MANIFEST[kind]
    if not path.is_file():
        fail("manifest_missing", f"{root}: {MANIFEST[kind]} does not exist.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail("manifest_invalid", f"{path}: invalid JSON: {exc}")
    if data.get("schema") != MANIFEST_SCHEMA.format(kind=kind):
        fail("manifest_invalid", f"{path}: schema must be {MANIFEST_SCHEMA.format(kind=kind)!r}.")
    for field in REQUIRED[kind]:
        if not str(data.get(field, "")).strip():
            fail("manifest_invalid", f"{path}: required field '{field}' is missing or empty.")
    if not re.match(r"^[a-z0-9][a-z0-9-]{1,40}$", str(data["id"])):
        fail("manifest_invalid", f"{path}: id must be lowercase letters, digits and hyphens.")
    return data


# -- token path helpers ------------------------------------------------------

def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            out.update(_flatten(item, f"{prefix}.{key}" if prefix else key))
    else:
        out[prefix] = value
    return out


def _get_path(data: dict[str, Any], path: str) -> Any:
    node: Any = data
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set_path(data: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    node = data
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            fail("theme_invalid", f"theme.json: '{path}' conflicts with a non-object value.")
    node[parts[-1]] = value


def _del_path(data: dict[str, Any], path: str) -> None:
    parts = path.split(".")
    node = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            return
        node = node[part]
    if isinstance(node, dict):
        node.pop(parts[-1], None)


# -- validation --------------------------------------------------------------

def _lint_css(path: Path, allow_hex: bool = False) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    if "@import" in text:
        problems.append(f"{path.name}: @import is not allowed")
    for url in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", text):
        if EXTERNAL_RE.match(url):
            problems.append(f"{path.name}: external reference '{url}'")
    if not allow_hex and HEX_RE.search(text):
        problems.append(f"{path.name}: hard-coded colour; use a token variable")
    return problems


def _validate_shell(path: Path) -> list[str]:
    from jinja2 import Environment, StrictUndefined
    from pdfm import markdown
    from pdfm.builder import _Slots

    problems: list[str] = []
    environment = Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)
    variants = (
        ("empty optional assets", {}),
        ("populated optional assets", {"cover_image": "assets/cover.png", "cover_alt": "示例封面主图"}),
    )
    for label, optional_assets in variants:
        context = dict(SAMPLE_CONTEXT)
        context.update({
            "document": _Slots(SAMPLE_CONTEXT["document"]),
            "assets": _Slots({**SAMPLE_CONTEXT["assets"], **optional_assets}),
            "meta": _Slots(),
        })
        try:
            html = environment.from_string(path.read_text(encoding="utf-8")).render(**context)
        except Exception as exc:  # noqa: BLE001 - reported as a problem
            problems.append(f"{path.name} ({label}): template error: {exc}")
            continue
        titles = list(markdown.parse_fragment(html).iter("h1"))
        if len(titles) != 1:
            problems.append(f"{path.name} ({label}): a shell must render exactly one <h1>, found {len(titles)}")
    return problems


def validate_workspace(kind: str, root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Return a validation receipt for one workspace."""
    problems: list[str] = []
    files: list[str] = []
    tokens = manifest.get("tokens", {})
    foreign = sorted(set(tokens) - OWNED_TOKENS[kind])
    if foreign:
        problems.append(f"tokens: {', '.join(foreign)} not owned by a {kind} workspace "
                        f"(allowed: {', '.join(sorted(OWNED_TOKENS[kind]))})")
    if tokens:
        try:
            tokens_module.validate(tokens_module.merge(tokens_module.default_tokens(), tokens))
        except Exception as exc:  # noqa: BLE001 - reported
            problems.append(f"tokens: {exc}")
    css = root / LAYER_CSS[kind]
    if css.is_file():
        files.append(css.name)
        problems.extend(_lint_css(css))
    if kind == "layout":
        roster = root / "roster"
        for role in SHELL_ROLES:
            shell = roster / f"{role}.html"
            if shell.is_file():
                files.append(f"roster/{role}.html")
                problems.extend(_validate_shell(shell))
        if not any((roster / f"{role}.html").is_file() for role in SHELL_ROLES):
            problems.append("roster/: no section shells found")
    if kind == "brand":
        for name, relative in (manifest.get("assets") or {}).items():
            asset = root / relative
            if not asset.is_file():
                problems.append(f"assets.{name}: '{relative}' does not exist")
            else:
                files.append(relative)
    if kind == "deck":
        skeleton = root / "skeleton"
        if skeleton.is_dir():
            from pdfm import frontmatter

            for path in sorted(skeleton.iterdir()):
                if path.is_file() and path.suffix.lower() in (".md", ".html"):
                    files.append(f"skeleton/{path.name}")
                    try:
                        frontmatter.parse(path.read_text(encoding="utf-8-sig"), path.name)
                    except Exception as exc:  # noqa: BLE001 - reported
                        problems.append(f"skeleton/{path.name}: {exc}")
    return {"ok": not problems, "kind": kind, "root": posix(root), "id": manifest["id"],
            "name": manifest["name"], "files": files, "problems": problems}


# -- apply -------------------------------------------------------------------

def _load_applied(theme_dir: Path) -> dict[str, Any]:
    path = theme_dir / APPLIED_FILE
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"schema": "pdf-master-applied/1", "layers": {}}


def _read_raw_tokens(theme_dir: Path) -> dict[str, Any]:
    path = theme_dir / tokens_module.THEME_FILE
    if not path.is_file():
        return tokens_module.default_tokens()
    return json.loads(path.read_text(encoding="utf-8"))


def _undo_layer(raw: dict[str, Any], layer: dict[str, Any]) -> None:
    for path, previous in layer.get("tokens", {}).items():
        if previous is None:
            _del_path(raw, path)
        else:
            _set_path(raw, path, previous)


def apply_layers(project: Any, roots: dict[str, Path], with_skeleton: bool) -> dict[str, Any]:
    """Apply at most one workspace per kind in fixed precedence order."""
    project.theme.mkdir(parents=True, exist_ok=True)
    applied = _load_applied(project.theme)
    raw = _read_raw_tokens(project.theme)
    receipts: list[dict[str, Any]] = []
    warnings: list[str] = []

    for kind in PRECEDENCE:
        if kind not in roots:
            continue
        root = roots[kind]
        manifest = _read_manifest(kind, root)
        validation = validate_workspace(kind, root, manifest)
        if not validation["ok"]:
            fail("template_invalid", f"{kind} workspace '{manifest['id']}' has {len(validation['problems'])} problem(s).",
                 details={"problems": validation["problems"]})
        previous = applied["layers"].get(kind)
        if previous:
            _undo_layer(raw, previous)
        changed: dict[str, Any] = {}
        for path, value in _flatten(manifest.get("tokens", {})).items():
            changed[path] = _get_path(raw, path)
            _set_path(raw, path, value)
        running = manifest.get("running")
        if isinstance(running, dict):
            for path, value in _flatten(running, "running").items():
                changed[path] = _get_path(raw, path)
                _set_path(raw, path, value)
        tokens_module.validate(tokens_module.merge(tokens_module.default_tokens(), raw))

        installed: list[str] = []
        css = root / LAYER_CSS[kind]
        target_css = project.theme / LAYER_CSS[kind]
        if css.is_file():
            shutil.copy2(css, target_css)
        else:
            target_css.write_text(EMPTY_LAYER, encoding="utf-8")
        installed.append(project.rel(target_css))
        if kind == "layout":
            (project.theme / "layout").mkdir(parents=True, exist_ok=True)
            for role in SHELL_ROLES:
                shell = root / "roster" / f"{role}.html"
                if shell.is_file():
                    shutil.copy2(shell, project.theme / "layout" / f"{role}.html")
                    installed.append(project.rel(project.theme / "layout" / f"{role}.html"))
        if kind == "brand":
            assets = manifest.get("assets") or {}
            if assets:
                (project.assets / "brand").mkdir(parents=True, exist_ok=True)
            for name, relative in assets.items():
                source = root / relative
                target = project.assets / "brand" / Path(relative).name
                shutil.copy2(source, target)
                installed.append(project.rel(target))
                project.data.setdefault("assets", {})[name] = project.rel(target)
        if kind == "deck" and with_skeleton:
            skeleton = root / "skeleton"
            if skeleton.is_dir():
                for path in sorted(skeleton.iterdir()):
                    if not path.is_file() or path.suffix.lower() not in (".md", ".html"):
                        continue
                    target = project.content / path.name
                    if target.exists():
                        warnings.append(f"skeleton/{path.name} skipped: content/{path.name} already exists")
                        continue
                    shutil.copy2(path, target)
                    installed.append(project.rel(target))

        applied["layers"][kind] = {
            "root": posix(root), "id": manifest["id"], "name": manifest["name"],
            "version": str(manifest.get("version", "1.0.0")),
            "tokens": changed, "installed": installed,
            "applied": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        project.data.setdefault("templates", {})[kind] = {
            "root": posix(root), "id": manifest["id"], "name": manifest["name"],
            "version": str(manifest.get("version", "1.0.0")),
        }
        receipts.append({"kind": kind, "id": manifest["id"], "name": manifest["name"],
                         "token_paths": len(changed), "installed": installed})

    tokens_module.save(project.theme, raw)
    project.data.setdefault("page", {})["format"] = raw.get("page", {}).get("format", project.page_format)
    (project.theme / APPLIED_FILE).write_text(
        json.dumps(applied, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    project.save()
    return {"ok": True, "project": posix(project.root), "applied": receipts, "warnings": warnings,
            "theme": project.rel(project.theme / tokens_module.THEME_FILE)}


# -- commands ----------------------------------------------------------------

def cmd_list(args: argparse.Namespace) -> int:
    kinds = (args.kind,) if args.kind else KINDS
    entries = [entry for kind in kinds for entry in load_index(kind)]
    payload = {"ok": True, "entries": entries}
    lines = [f"{e['kind']:<7} {e['id']:<22} {e['scope']:<8} {e['name']} — {e.get('summary', '')}" for e in entries]
    lines += [f"        root: {e['root']}" for e in entries]
    emit(payload, args.json, human="\n".join(lines) or "No templates registered.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    kind, root, manifest = resolve_root(args.root, args.kind)
    validation = validate_workspace(kind, root, manifest)
    payload = {"ok": validation["ok"], "kind": kind, "root": posix(root), "manifest": manifest, **validation}
    emit(payload, args.json, human="\n".join([
        f"{kind} {manifest['id']} — {manifest['name']}",
        f"Root: {posix(root)}",
        f"Summary: {manifest.get('summary', '')}",
        "Files: " + (", ".join(validation["files"]) or "(none)"),
    ] + [f"  problem: {p}" for p in validation["problems"]]))
    return 0 if validation["ok"] else 1


def cmd_validate(args: argparse.Namespace) -> int:
    kind, root, manifest = resolve_root(args.root, args.kind)
    validation = validate_workspace(kind, root, manifest)
    emit({"ok": validation["ok"], **validation}, args.json, human="\n".join(
        [f"{kind} {manifest['id']}: {'valid' if validation['ok'] else 'invalid'}"]
        + [f"  problem: {p}" for p in validation["problems"]]))
    return 0 if validation["ok"] else 1


def cmd_apply(args: argparse.Namespace) -> int:
    project = load(args.project)
    roots: dict[str, Path] = {}
    for kind in KINDS:
        value = getattr(args, kind)
        if value:
            resolved_kind, root, _manifest = resolve_root(value, kind)
            roots[resolved_kind] = root
    if not roots:
        fail("no_template", "Pass at least one of --style, --layout, --brand or --deck.")
    receipt = apply_layers(project, roots, args.with_skeleton)
    project.record(TOOL, sys.argv[1:], {"layers": [r["kind"] + ":" + r["id"] for r in receipt["applied"]]})
    emit(receipt, args.json, human="\n".join(
        [f"Applied {r['kind']} '{r['id']}' ({r['token_paths']} token paths, {len(r['installed'])} files)"
         for r in receipt["applied"]]
        + [f"warning: {w}" for w in receipt["warnings"]]
        + [f"Theme: {receipt['theme']}"]))
    return 0


def cmd_register(args: argparse.Namespace) -> int:
    source = Path(args.workspace).expanduser().resolve()
    manifest = _read_manifest(args.kind, source)
    validation = validate_workspace(args.kind, source, manifest)
    if not validation["ok"]:
        fail("template_invalid", f"{args.kind} workspace '{manifest['id']}' has {len(validation['problems'])} problem(s).",
             details={"problems": validation["problems"]})
    target = TEMPLATES_DIR / "local" / KIND_DIR[args.kind] / manifest["id"]
    in_place = source == target
    if target.exists() and not in_place:
        fail("template_exists", f"{target} already exists.", hint="Choose another id or remove the old workspace by hand.")
    if not in_place:
        shutil.copytree(source, target)
    index_path = index_paths(args.kind)[1]
    index_path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": INDEX_SCHEMA, "kind": args.kind, "entries": []}
    if index_path.is_file():
        data = json.loads(index_path.read_text(encoding="utf-8"))
    data["entries"] = [e for e in data.get("entries", []) if e.get("id") != manifest["id"]]
    data["entries"].append({
        "id": manifest["id"], "name": manifest["name"], "summary": manifest.get("summary", ""),
        "root": f"{KIND_DIR[args.kind]}/{manifest['id']}", "version": str(manifest.get("version", "1.0.0")),
        "tags": manifest.get("tags", []),
    })
    index_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    emit({"ok": True, "kind": args.kind, "id": manifest["id"], "root": posix(target), "index": posix(index_path)},
         args.json, human=f"Registered {args.kind} '{manifest['id']}' at {posix(target)}")
    return 0


def cmd_reindex(args: argparse.Namespace) -> int:
    """Maintainer-only: rebuild the built-in index from manifests on disk."""
    kinds = (args.kind,) if args.kind else KINDS
    written: list[str] = []
    for kind in kinds:
        directory = TEMPLATES_DIR / KIND_DIR[kind]
        entries: list[dict[str, Any]] = []
        if directory.is_dir():
            for workspace in sorted(directory.iterdir()):
                if not workspace.is_dir() or not (workspace / MANIFEST[kind]).is_file():
                    continue
                manifest = _read_manifest(kind, workspace)
                entries.append({
                    "id": manifest["id"], "name": manifest["name"], "summary": manifest.get("summary", ""),
                    "root": f"{KIND_DIR[kind]}/{manifest['id']}",
                    "version": str(manifest.get("version", "1.0.0")), "tags": manifest.get("tags", []),
                })
        path = directory / f"{KIND_DIR[kind]}_index.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema": INDEX_SCHEMA, "kind": kind, "entries": entries},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(f"{kind}: {len(entries)}")
    emit({"ok": True, "written": written}, args.json, human="Reindexed " + ", ".join(written))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="pdf-master template workspaces.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="List registered workspaces")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_list)

    p = sub.add_parser("show", help="Show one workspace")
    p.add_argument("root")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_show)

    p = sub.add_parser("validate", help="Validate one workspace")
    p.add_argument("root")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_validate)

    p = sub.add_parser("apply", help="Apply at most one workspace per kind to a project")
    p.add_argument("project")
    p.add_argument("--style")
    p.add_argument("--layout")
    p.add_argument("--brand")
    p.add_argument("--deck")
    p.add_argument("--with-skeleton", action="store_true", help="Copy a deck's starter sections into content/")
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_apply)

    p = sub.add_parser("register", help="Register a workspace in the local library")
    p.add_argument("workspace")
    p.add_argument("--kind", choices=KINDS, required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_register)

    p = sub.add_parser("reindex", help="Maintainer: rebuild the built-in index from manifests")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(handler=cmd_reindex)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
