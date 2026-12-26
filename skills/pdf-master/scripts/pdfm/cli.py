# -*- coding: utf-8 -*-
"""Command-line wrapper shared by every pdf-master entry script."""

from __future__ import annotations

import sys
import traceback
from typing import Callable

from .console import dumps, setup_console
from .errors import EXIT_INTERNAL, PdfmError


def run(main: Callable[[], int]) -> int:
    """Run ``main`` with consistent error reporting and exit codes."""
    setup_console()
    json_mode = "--json" in sys.argv
    try:
        return int(main())
    except PdfmError as exc:
        if json_mode:
            print(dumps({"ok": False, "error": exc.to_dict()}))
        else:
            print(f"[{exc.code}] {exc.message}", file=sys.stderr)
            if exc.hint:
                print(f"hint: {exc.hint}", file=sys.stderr)
            for key, value in exc.details.items():
                print(f"  {key}: {value}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - last resort
        if json_mode:
            print(dumps({"ok": False, "error": {"code": "internal_error", "message": str(exc)}}))
        else:
            traceback.print_exc(limit=6)
        return EXIT_INTERNAL
