# -*- coding: utf-8 -*-
"""Support package for the optional pre-authoring style pairing tool.

``pairing_tool.py`` (the CLI entry script next to this directory) previews
style, font, density, numbering, accent and cover/TOC combinations by rendering
real PDFs inside disposable temporary sandboxes, and stores its own receipts
under ``<project>/live_preview/pairing/``. It never writes ``content/``,
``confirm/``, ``design_spec.md`` or ``spec_lock.md``.
"""

__all__ = ["apply", "options", "page", "render", "server"]
