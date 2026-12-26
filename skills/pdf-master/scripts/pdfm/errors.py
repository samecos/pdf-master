# -*- coding: utf-8 -*-
"""Structured errors.

Every failure carries a stable code, a human message and an optional hint, so
an agent or harness can branch on ``code`` instead of parsing prose.
"""

from __future__ import annotations

from typing import Any, NoReturn

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_ERROR = 2
EXIT_INTERNAL = 3


class PdfmError(Exception):
    """A deterministic, reportable failure."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        exit_code: int = EXIT_ERROR,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.exit_code = exit_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            payload["hint"] = self.hint
        if self.details:
            payload["details"] = self.details
        return payload


def fail(
    code: str,
    message: str,
    hint: str | None = None,
    exit_code: int = EXIT_ERROR,
    details: dict[str, Any] | None = None,
) -> NoReturn:
    """Raise a :class:`PdfmError`."""
    raise PdfmError(code, message, hint, exit_code, details)
