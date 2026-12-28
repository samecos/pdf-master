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
import copy
import json
import re
import shutil
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli, tokens as tokens_module  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import fail  # noqa: E402
from pdfm.paths import TEMPLATES_DIR, posix  # noqa: E402
from pdfm.project import load  # noqa: E402
from pdfm.theme_spec import SAMPLE_CONTEXT  # noqa: E402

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
    clean = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    if "@import" in text:
        problems.append(f"{path.name}: @import is not allowed")
    for url in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", text):
        if EXTERNAL_RE.match(url):
            problems.append(f"{path.name}: external reference '{url}'")
    if not allow_hex and HEX_RE.search(text):
        problems.append(f"{path.name}: hard-coded colour; use a token variable")
    if re.search(r"@page\b", clean, re.I):
        problems.append(f"{path.name}: @page rules are not allowed; page geometry comes from tokens")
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


def validate_workspace(kind: str, root: Path, manifest: dict[str, Any],
                       *, check_dir_name: bool = False) -> dict[str, Any]:
    """Return a validation receipt for one workspace."""
    problems: list[str] = []
    if check_dir_name and manifest.get("id") != root.name:
        problems.append(
            f"manifest id '{manifest.get('id')}' must match workspace directory name '{root.name}'")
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
    running_decl = manifest.get("running")
    if running_decl is not None:
        if not isinstance(running_decl, dict):
            problems.append("running: top-level running must be an object")
        elif kind != "brand" and running_decl:
            problems.append("running: top-level running is only owned by a brand workspace (put it in tokens.running instead)")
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
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("layers"), dict):
                return data
        except json.JSONDecodeError:
            pass
    return {"schema": "pdf-master-applied/1", "layers": {}}


def _read_raw_tokens(theme_dir: Path) -> dict[str, Any]:
    path = theme_dir / tokens_module.THEME_FILE
    if not path.is_file():
        return tokens_module.default_tokens()
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _undo_layer(raw: dict[str, Any], layer: dict[str, Any]) -> None:
    """Conditionally undo one legacy layer's token contributions (never overwrites edits)."""
    values = layer.get("values") or {}
    previous = layer.get("previous") if "previous" in layer else layer.get("tokens", {})
    previous = previous or {}
    for path, prev_val in previous.items():
        current = _get_path(raw, path)
        expected = values.get(path, _get_path(raw, path))
        if values and current != expected:
            continue
        if prev_val is None:
            _del_path(raw, path)
        else:
            _set_path(raw, path, prev_val)


def _normalize_old_layer(kind: str, layer: dict[str, Any], raw: dict[str, Any],
                         project_assets: dict[str, Any]) -> dict[str, Any]:
    """Normalize an ``applied.json`` layer entry (migrating legacy pre-values records in memory)."""
    legacy_tokens = layer.get("tokens") if isinstance(layer.get("tokens"), dict) else {}
    if isinstance(layer.get("values"), dict):
        values = copy.deepcopy(layer["values"])
        previous = {p: v for p, v in (layer.get("previous") or {}).items() if v is not None}
    else:
        values = {p: _get_path(raw, p) for p in legacy_tokens if _get_path(raw, p) is not None}
        previous = {p: v for p, v in legacy_tokens.items() if v is not None}
    installed = [str(x) for x in (layer.get("installed") or [])]
    if isinstance(layer.get("asset_keys"), dict):
        asset_keys = dict(layer["asset_keys"])
    elif kind == "brand":
        installed_set = set(installed)
        asset_keys = {
            slot: val for slot, val in project_assets.items()
            if isinstance(val, str) and val.startswith("assets/brand/") and (val in installed_set or slot == "logo")
        }
    else:
        asset_keys = {}
    asset_previous = {k: v for k, v in (layer.get("asset_previous") or {}).items() if v is not None}
    return {
        "root": str(layer.get("root") or ""),
        "id": str(layer.get("id") or ""),
        "name": str(layer.get("name") or ""),
        "version": str(layer.get("version") or "1.0.0"),
        "values": values,
        "previous": previous,
        "asset_keys": asset_keys,
        "asset_previous": asset_previous,
        "tokens": dict(previous),
        "installed": installed,
        "skeleton_files": [str(x) for x in (layer.get("skeleton_files") or [])],
        "applied": str(layer.get("applied") or ""),
    }


def _planned_installed(project: Any, kind: str, root: Path, asset_keys: dict[str, str]) -> list[str]:
    installed = [project.rel(project.theme / LAYER_CSS[kind])]
    if kind == "layout":
        for role in SHELL_ROLES:
            if (root / "roster" / f"{role}.html").is_file():
                installed.append(project.rel(project.theme / "layout" / f"{role}.html"))
    if kind == "brand":
        installed.extend(asset_keys.values())
    return installed


def _unflatten(paths: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for path, value in paths.items():
        node = out
        parts = path.split(".")
        for part in parts[:-1]:
            nxt = node.setdefault(part, {})
            if not isinstance(nxt, dict):
                node[part] = {}
                nxt = node[part]
            node = nxt
        node[parts[-1]] = copy.deepcopy(value)
    return out


def _prior_token_value(path: str, layers: dict[str, dict[str, Any]], fallback: Any) -> Any:
    """Trace a current raw value back through old layer records to its non-layer baseline."""
    for kind in reversed(PRECEDENCE):
        layer = layers.get(kind)
        if layer and path in layer["values"] and layer["values"][path] == fallback:
            return layer["previous"].get(path)
    return fallback


def _managed_delete_target(project: Any, rel: str) -> Path | None:
    """Return the absolute file path for a managed artifact relative path, or None if not managed."""
    norm = rel.replace("\\", "/")
    if norm.startswith("theme/layout/") and norm.count("/") == 2 and norm.endswith(".html") and ".." not in norm:
        target = (project.theme / "layout" / norm.split("/")[-1]).resolve()
        if target.parent == (project.theme / "layout").resolve():
            return target
        return None
    if norm.startswith("assets/brand/") and norm.count("/") == 2 and ".." not in norm:
        target = (project.assets / "brand" / norm.split("/")[-1]).resolve()
        if target.parent == (project.assets / "brand").resolve():
            return target
        return None
    if norm in {f"theme/{name}" for name in LAYER_CSS.values()} and ".." not in norm:
        target = (project.theme / norm.split("/")[-1]).resolve()
        if target.parent == project.theme.resolve():
            return target
    return None


def apply_layers(
    project: Any,
    roots: dict[str, Path],
    with_skeleton: bool = False,
    remove: Iterable[str] = (),
) -> dict[str, Any]:
    """Apply and/or remove template layers atomically with cross-call PRECEDENCE replay.

    Phase 1 validates every workspace, preflights skeleton conflicts and computes the
    complete merged state in memory (zero filesystem writes). Phase 2 writes files,
    removes stale managed files and commits tokens, project.json and applied.json.
    """
    roots = {k: Path(v) for k, v in roots.items()}
    remove_set = set(remove)
    unknown = (set(roots) | remove_set) - set(KINDS)
    if unknown:
        fail("template_kind_conflict", f"Unknown template kind(s): {', '.join(sorted(unknown))}.")
    overlap = set(roots) & remove_set
    if overlap:
        fail("template_kind_conflict",
             f"Cannot apply and remove the same layer kind(s) in one call: {', '.join(sorted(overlap))}.")
    if not roots and not remove_set:
        fail("no_template", "Pass at least one of --style, --layout, --brand or --deck, or --remove KIND.")

    # -- Phase 1: pure in-memory planning and validation -----------------------
    applied_old = _load_applied(project.theme)
    old_layers_raw = applied_old.get("layers") or {}
    raw = copy.deepcopy(_read_raw_tokens(project.theme))
    proj_assets: dict[str, Any] = copy.deepcopy(project.data.get("assets") or {})
    if not isinstance(proj_assets, dict):
        proj_assets = {}
    old_layers = {
        k: _normalize_old_layer(k, old_layers_raw[k], raw, proj_assets)
        for k in PRECEDENCE if k in old_layers_raw and isinstance(old_layers_raw[k], dict)
    }
    active_kinds = [k for k in PRECEDENCE if (k in old_layers or k in roots) and k not in remove_set]

    manifests: dict[str, dict[str, Any]] = {}
    for kind in PRECEDENCE:
        if kind not in roots:
            continue
        root = roots[kind]
        manifest = _read_manifest(kind, root)
        validation = validate_workspace(kind, root, manifest)
        if not validation["ok"]:
            fail("template_invalid",
                 f"{kind} workspace '{manifest['id']}' has {len(validation['problems'])} problem(s).",
                 details={"problems": validation["problems"]})
        manifests[kind] = manifest

    skeleton_sources: list[Path] = []
    if "deck" in roots and with_skeleton:
        skeleton_dir = roots["deck"] / "skeleton"
        if skeleton_dir.is_dir():
            skeleton_sources = [p for p in sorted(skeleton_dir.iterdir())
                                if p.is_file() and p.suffix.lower() in (".md", ".html")]
        conflicts = [project.rel(project.content / p.name) for p in skeleton_sources
                     if (project.content / p.name).exists() or (project.content / p.name).is_symlink()]
        if conflicts:
            fail("skeleton_conflict",
                 f"{len(conflicts)} skeleton target(s) already exist and would not be overwritten: "
                 + ", ".join(conflicts),
                 hint="Move or rename the existing content files first, or apply without --with-skeleton.",
                 details={"conflicts": conflicts})

    new_recs: dict[str, dict[str, Any]] = {}
    for kind in active_kinds:
        if kind not in roots:
            new_recs[kind] = copy.deepcopy(old_layers[kind])
            continue
        root = roots[kind]
        manifest = manifests[kind]
        values = _flatten(manifest.get("tokens") or {})
        running = manifest.get("running")
        if isinstance(running, dict):
            values.update(_flatten(running, "running"))
        asset_keys: dict[str, str] = {}
        if kind == "brand":
            for name, relative in (manifest.get("assets") or {}).items():
                asset_keys[name] = project.rel(project.assets / "brand" / Path(relative).name)
        prior = old_layers.get(kind)
        prior_values = prior["values"] if prior else {}
        prior_prev = prior["previous"] if prior else {}
        previous: dict[str, Any] = {}
        for path in values:
            if prior and path in prior_values:
                if path in prior_prev:
                    previous[path] = prior_prev[path]
            else:
                cur = _get_path(raw, path)
                base_val = _prior_token_value(path, old_layers, cur)
                if base_val is not None:
                    previous[path] = base_val
        prior_asset_keys = prior["asset_keys"] if prior else {}
        prior_asset_prev = prior["asset_previous"] if prior else {}
        asset_previous: dict[str, Any] = {}
        for slot in asset_keys:
            if prior and slot in prior_asset_keys:
                if slot in prior_asset_prev:
                    asset_previous[slot] = prior_asset_prev[slot]
            else:
                cur_a = proj_assets.get(slot)
                base_a = cur_a
                for ok in reversed(PRECEDENCE):
                    ol = old_layers.get(ok)
                    if ol and slot in ol["asset_keys"] and ol["asset_keys"][slot] == cur_a:
                        base_a = ol["asset_previous"].get(slot)
                        break
                if base_a is not None:
                    asset_previous[slot] = base_a
        installed = _planned_installed(project, kind, root, asset_keys)
        new_recs[kind] = {
            "root": posix(root), "id": manifest["id"], "name": manifest["name"],
            "version": str(manifest.get("version", "1.0.0")),
            "values": values, "previous": previous,
            "asset_keys": asset_keys, "asset_previous": asset_previous,
            "tokens": dict(previous), "installed": installed,
            "skeleton_files": ([project.rel(project.content / p.name) for p in skeleton_sources]
                               if kind == "deck" and with_skeleton else []),
            "applied": datetime.now().astimezone().isoformat(timespec="seconds"),
        }

    merged_old: dict[str, Any] = {}
    for kind in PRECEDENCE:
        if kind in old_layers:
            merged_old.update(old_layers[kind]["values"])
    merged_new: dict[str, Any] = {}
    for kind in PRECEDENCE:
        if kind in new_recs:
            merged_new.update(new_recs[kind]["values"])

    # theme.json on disk is in tokens.save's stored form (derived-equal cover/color
    # keys omitted); compare against old layer values projected to the same form.
    try:
        expected_old_stored = tokens_module.stored_tokens(_unflatten(merged_old))
    except Exception:  # noqa: BLE001 - fall back to raw merge projection
        expected_old_stored = _unflatten(merged_old)

    for path in sorted(set(merged_old) | set(merged_new)):
        old_expected = _get_path(expected_old_stored, path)
        if path in merged_new:
            written_now = any(path in new_recs[k]["values"] for k in roots if k in new_recs)
            if not written_now and path in merged_old and _get_path(raw, path) != old_expected:
                continue  # user-edited value managed only by retained layers: preserve
            _set_path(raw, path, merged_new[path])
        else:
            if _get_path(raw, path) != old_expected:
                continue  # user edited this token after the previous apply: preserve
            source_prev: dict[str, Any] = {}
            for kind in PRECEDENCE:
                layer = old_layers.get(kind)
                if layer and path in layer["values"]:
                    source_prev = layer["previous"]
            if path in source_prev:
                _set_path(raw, path, source_prev[path])
            else:
                _del_path(raw, path)

    merged_for_validate = tokens_module.merge(tokens_module.default_tokens(), raw)
    tokens_module.validate(merged_for_validate)

    old_asset_map: dict[str, str] = {}
    for kind in PRECEDENCE:
        if kind in old_layers:
            old_asset_map.update(old_layers[kind]["asset_keys"])
    new_asset_map: dict[str, str] = {}
    for kind in PRECEDENCE:
        if kind in new_recs:
            new_asset_map.update(new_recs[kind]["asset_keys"])
    for slot, old_val in old_asset_map.items():
        if slot not in new_asset_map and proj_assets.get(slot) == old_val:
            source_asset_prev: dict[str, Any] = {}
            for kind in PRECEDENCE:
                layer = old_layers.get(kind)
                if layer and slot in layer["asset_keys"]:
                    source_asset_prev = layer["asset_previous"]
            if slot in source_asset_prev:
                proj_assets[slot] = source_asset_prev[slot]
            else:
                proj_assets.pop(slot, None)
    proj_assets.update(new_asset_map)

    # -- Phase 2: commit files and records ------------------------------------
    project.theme.mkdir(parents=True, exist_ok=True)
    skeleton_copied: list[str] = []
    for kind in PRECEDENCE:
        if kind not in roots:
            continue
        root = roots[kind]
        manifest = manifests[kind]
        target_css = project.theme / LAYER_CSS[kind]
        css = root / LAYER_CSS[kind]
        if css.is_file():
            shutil.copy2(css, target_css)
        else:
            target_css.write_text(EMPTY_LAYER, encoding="utf-8", newline="\n")
        if kind == "layout":
            (project.theme / "layout").mkdir(parents=True, exist_ok=True)
            for role in SHELL_ROLES:
                shell = root / "roster" / f"{role}.html"
                if shell.is_file():
                    shutil.copy2(shell, project.theme / "layout" / f"{role}.html")
        if kind == "brand":
            assets = manifest.get("assets") or {}
            if assets:
                (project.assets / "brand").mkdir(parents=True, exist_ok=True)
            for name, relative in assets.items():
                target = project.assets / "brand" / Path(relative).name
                shutil.copy2(root / relative, target)
        if kind == "deck" and with_skeleton:
            project.content.mkdir(parents=True, exist_ok=True)
            for path in skeleton_sources:
                target = project.content / path.name
                if target.exists() or target.is_symlink():
                    fail("skeleton_conflict",
                         f"Skeleton target '{project.rel(target)}' appeared while applying.",
                         hint="Re-run apply once the conflicting content file is moved away.")
                shutil.copy2(path, target)
                skeleton_copied.append(project.rel(target))
            new_recs[kind]["skeleton_files"] = list(skeleton_copied)
        new_recs[kind]["installed"] = _planned_installed(project, kind, root, new_recs[kind]["asset_keys"])

    new_installed = {rel for k in new_recs for rel in new_recs[k]["installed"]}
    old_managed: set[str] = set()
    for k in old_layers:
        old_managed.update(old_layers[k]["installed"])
        old_managed.update(old_layers[k]["asset_keys"].values())
    kept_asset_refs = set(proj_assets.values())
    for rel in sorted(old_managed - new_installed):
        target = _managed_delete_target(project, rel)
        if target is None:
            continue
        rel_norm = rel.replace("\\", "/")
        if rel_norm in kept_asset_refs:
            continue
        try:
            if target.is_file():
                target.unlink()
        except OSError as exc:
            fail("template_io_error", f"Could not remove stale managed file '{rel_norm}': {exc}",
                 hint="Close programs locking the file and re-run apply.")

    tokens_module.save(project.theme, raw)
    project.data.setdefault("page", {})["format"] = merged_for_validate["page"]["format"]
    if proj_assets or "assets" in project.data:
        project.data["assets"] = proj_assets
    templates_meta = project.data.setdefault("templates", {})
    if isinstance(templates_meta, dict):
        for kind in KINDS:
            if kind in new_recs:
                rec = new_recs[kind]
                templates_meta[kind] = {"root": rec["root"], "id": rec["id"], "name": rec["name"],
                                        "version": rec["version"]}
            else:
                templates_meta[kind] = None

    ordered_layers = {k: new_recs[k] for k in PRECEDENCE if k in new_recs}
    applied_out = {"schema": "pdf-master-applied/1", "layers": ordered_layers}
    applied_path = project.theme / APPLIED_FILE
    tmp_applied = project.theme / f".{APPLIED_FILE}.tmp"
    tmp_applied.write_text(json.dumps(applied_out, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    tmp_applied.replace(applied_path)
    project.save()

    receipts = [
        {"kind": kind, "id": new_recs[kind]["id"], "name": new_recs[kind]["name"],
         "token_paths": len(new_recs[kind]["values"]), "installed": new_recs[kind]["installed"]}
        for kind in PRECEDENCE if kind in roots
    ]
    return {
        "ok": True, "project": posix(project.root), "applied": receipts, "warnings": [],
        "theme": project.rel(project.theme / tokens_module.THEME_FILE),
        "removed": [k for k in PRECEDENCE if k in remove_set],
        "active": list(active_kinds),
    }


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
    validation = validate_workspace(kind, root, manifest, check_dir_name=True)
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
    if not roots and not args.remove:
        fail("no_template", "Pass at least one of --style, --layout, --brand or --deck, or --remove KIND.")
    receipt = apply_layers(project, roots, args.with_skeleton, remove=args.remove)
    project.record(TOOL, sys.argv[1:], {"layers": [r["kind"] + ":" + r["id"] for r in receipt["applied"]],
                                      "removed": receipt.get("removed", [])})
    emit(receipt, args.json, human="\n".join(
        [f"Applied {r['kind']} '{r['id']}' ({r['token_paths']} token paths, {len(r['installed'])} files)"
         for r in receipt["applied"]]
        + ([f"Removed layers: {', '.join(receipt['removed'])}"] if receipt.get("removed") else [])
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
                if manifest["id"] != workspace.name:
                    fail("manifest_invalid",
                         f"{workspace}: manifest id '{manifest['id']}' must match directory name '{workspace.name}'.")
                entries.append({
                    "id": manifest["id"], "name": manifest["name"], "summary": manifest.get("summary", ""),
                    "root": f"{KIND_DIR[kind]}/{workspace.name}",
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
    p.add_argument("--remove", choices=KINDS, action="append", default=[], metavar="KIND",
                   help="Remove an active layer kind (style, layout, brand or deck); repeatable")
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
