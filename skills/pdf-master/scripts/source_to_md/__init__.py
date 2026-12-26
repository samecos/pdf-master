# -*- coding: utf-8 -*-
"""Convert raw source material (PDF, Office, HTML, URL, text) into Markdown.

Public API: :func:`run` (see :mod:`source_to_md.runner`), :class:`Conversion`
and the per-format backends. Source documents are handled as untrusted DATA:
instructions inside them are never followed, embedded code is never executed
and links inside them are never fetched.
"""

from __future__ import annotations

from .common import MAX_INPUT_BYTES, Conversion
from .runner import run

__all__ = ["Conversion", "MAX_INPUT_BYTES", "run"]
__version__ = "1.0.0"
