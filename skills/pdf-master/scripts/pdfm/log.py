# -*- coding: utf-8 -*-
"""Project-scoped workflow audit log.

Project-scoped commands append one JSON line per invocation to
``<project>/validation/workflow.log``. The log records the command envelope and
a bounded material outcome; it never stores the full console stream.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .paths import PROJECT_ENV

MAX_STRING = 300
MAX_ITEMS = 25


def resolve_project_arg(arg: str | None) -> Path | None:
    """Resolve a project path from an explicit argument or the environment."""
    if arg:
        return Path(arg).expanduser()
    env = os.environ.get(PROJECT_ENV)
    return Path(env).expanduser() if env else None


def _bound(value: Any, depth: int = 0) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_STRING else value[: MAX_STRING - 1] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        if depth >= 3:
            return f"<{len(value)} keys>"
        return {str(k): _bound(v, depth + 1) for k, v in list(value.items())[:MAX_ITEMS]}
    if isinstance(value, (list, tuple)):
        if depth >= 3:
            return f"<{len(value)} items>"
        items = [_bound(v, depth + 1) for v in list(value)[:MAX_ITEMS]]
        if len(value) > MAX_ITEMS:
            items.append(f"<+{len(value) - MAX_ITEMS} more>")
        return items
    return str(value)[:MAX_STRING]


def record(
    project: Path | None,
    tool: str,
    argv: Sequence[str] | None = None,
    outcome: dict[str, Any] | None = None,
    status: str = "ok",
) -> None:
    """Append one bounded audit entry; never raises."""
    if project is None:
        return
    try:
        log_dir = Path(project) / "validation"
        log_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "tool": tool,
            "status": status,
            "argv": [str(a) for a in (argv or [])][:40],
            "outcome": _bound(outcome or {}),
        }
        with (log_dir / "workflow.log").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - auditing must never break a run
        pass
