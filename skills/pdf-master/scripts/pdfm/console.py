# -*- coding: utf-8 -*-
"""Console setup and receipt emission.

Machine-readable output goes to stdout only; diagnostics go to stderr. A
harness may parse stdout as JSON whenever ``--json`` is passed.
"""

from __future__ import annotations

import json
import sys
from typing import Any


def setup_console() -> None:
    """Force UTF-8 on stdout/stderr so CJK receipts survive any code page."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - older or wrapped streams
            pass


def dumps(payload: Any) -> str:
    """Serialize a receipt as indented UTF-8 JSON."""
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def emit(payload: dict[str, Any], json_mode: bool, human: str | None = None) -> None:
    """Print a receipt as JSON, or a compact human summary."""
    if json_mode:
        print(dumps(payload))
        return
    print(human if human is not None else human_summary(payload))


def human_summary(payload: dict[str, Any]) -> str:
    """Render a receipt as a short key/value block."""
    lines: list[str] = []
    for key, value in payload.items():
        if isinstance(value, (dict, list)) and value:
            if isinstance(value, list):
                lines.append(f"{key}: {len(value)} item(s)")
            else:
                lines.append(f"{key}: " + ", ".join(f"{k}={v}" for k, v in value.items()))
        elif value not in (None, "", [], {}):
            lines.append(f"{key}: {value}")
    return "\n".join(lines) if lines else "(no output)"


def warn(message: str) -> None:
    """Print a non-blocking diagnostic to stderr."""
    print(f"[warn] {message}", file=sys.stderr)


def note(message: str) -> None:
    """Print an informational line to stderr."""
    print(f"[info] {message}", file=sys.stderr)
