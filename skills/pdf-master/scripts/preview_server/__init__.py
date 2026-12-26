# -*- coding: utf-8 -*-
"""Support package for the optional pdf-master live preview server.

``preview_server.py`` (the CLI entry script next to this directory) starts a
localhost-only HTTP server that lets a human flip through rendered pages and
leave notes. Annotations are append-only JSON lines in
``<project>/live_preview/annotations.jsonl``; nothing here edits documents.
"""

from __future__ import annotations

__all__ = ["page", "server", "state", "store"]
