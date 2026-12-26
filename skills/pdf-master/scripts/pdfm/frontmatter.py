# -*- coding: utf-8 -*-
"""Section frontmatter parsing and validation.

Each content file may start with a YAML frontmatter block. The key set is
closed: an unknown key is an error, because a silently ignored typo changes the
document without leaving a trace.
"""

from __future__ import annotations

import re
from typing import Any

from .errors import fail

try:  # PyYAML is a declared dependency; the import is guarded for clear errors.
    import yaml
except ImportError:  # pragma: no cover - dependency missing
    yaml = None  # type: ignore[assignment]

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)

ROLES = ("cover", "toc", "frontmatter", "chapter", "appendix", "colophon", "fullbleed")
BREAKS = ("page", "odd", "none")
CHROME = ("default", "none")
LABELS = ("inherit", "roman", "decimal", "none")
VARIANTS = ("default", "dense", "airy", "dark", "accent")

KEYS: dict[str, dict[str, Any]] = {
    "title": {"type": str},
    "subtitle": {"type": str},
    "kicker": {"type": str},
    "role": {"type": str, "choices": ROLES},
    "number": {"type": (str, int, bool)},
    "toc": {"type": bool},
    "toc_level": {"type": int, "min": 1, "max": 3},
    "break": {"type": str, "choices": BREAKS},
    "chrome": {"type": str, "choices": CHROME},
    "label": {"type": str, "choices": LABELS},
    "id": {"type": str, "pattern": r"^[a-z][a-z0-9-]{1,40}$"},
    "variant": {"type": str, "choices": VARIANTS},
}

#: Roles whose default page chrome (running header/footer) is suppressed.
NO_CHROME_ROLES = ("cover", "colophon", "fullbleed")
#: Roles included in the table of contents by default.
TOC_ROLES = ("frontmatter", "chapter", "appendix")
ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


def parse(text: str, source: str = "<content>") -> tuple[dict[str, Any], str]:
    """Split ``text`` into validated frontmatter and the remaining body."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    block, body = match.group(1), text[match.end():]
    if yaml is None:
        fail("dependency_missing", "PyYAML is required to read section frontmatter.", hint="pip install pyyaml")
    try:
        data = yaml.safe_load(block) or {}
    except yaml.YAMLError as exc:  # type: ignore[union-attr]
        fail("frontmatter_invalid", f"{source}: frontmatter is not valid YAML: {exc}",
             hint="Use simple 'key: value' lines between two '---' fences.")
    if not isinstance(data, dict):
        fail("frontmatter_invalid", f"{source}: frontmatter must be a mapping of keys to values.")
    validate(data, source)
    return data, body


def validate(data: dict[str, Any], source: str = "<content>") -> None:
    """Validate frontmatter keys, types and closed value sets."""
    for key, value in data.items():
        spec = KEYS.get(key)
        if spec is None:
            fail(
                "frontmatter_unknown_key",
                f"{source}: unknown frontmatter key '{key}'.",
                hint="Allowed keys: " + ", ".join(sorted(KEYS)),
            )
        if value is None:
            continue
        expected = spec["type"]
        if expected is bool and not isinstance(value, bool):
            fail("frontmatter_invalid", f"{source}: '{key}' must be true or false.")
        if expected is not bool and isinstance(value, bool):
            fail("frontmatter_invalid", f"{source}: '{key}' must not be a boolean.")
        if not isinstance(value, expected):
            names = expected if isinstance(expected, tuple) else (expected,)
            fail("frontmatter_invalid",
                 f"{source}: '{key}' must be {' or '.join(n.__name__ for n in names)}.")
        if "choices" in spec and str(value) not in spec["choices"]:
            fail("frontmatter_invalid",
                 f"{source}: '{key}' must be one of {', '.join(spec['choices'])}.")
        if "pattern" in spec and not re.match(spec["pattern"], str(value)):
            fail("frontmatter_invalid", f"{source}: '{key}' must match {spec['pattern']}.")
        if "min" in spec and int(value) < spec["min"]:
            fail("frontmatter_invalid", f"{source}: '{key}' must be >= {spec['min']}.")
        if "max" in spec and int(value) > spec["max"]:
            fail("frontmatter_invalid", f"{source}: '{key}' must be <= {spec['max']}.")


def defaults(role: str) -> dict[str, Any]:
    """Return the implicit frontmatter values for a role."""
    return {
        "role": role,
        "toc": role in TOC_ROLES,
        "break": "page",
        "chrome": "none" if role in NO_CHROME_ROLES else "default",
        "label": "inherit",
        "variant": "default",
    }
