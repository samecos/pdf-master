# -*- coding: utf-8 -*-
"""Browser resolution and Chromium rendering.

The renderer never assumes a specific Playwright build. It resolves a working
Chromium in a fixed order so the same project renders under any harness:
explicit override, Playwright's bundled browser, installed Chrome, installed
Edge, then any Chromium found in the Playwright cache.
"""

from __future__ import annotations

import os
import platform
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .errors import fail

CHROMIUM_ENV = "PDF_MASTER_CHROMIUM"


@dataclass
class BrowserSpec:
    """One launch candidate."""

    kind: str
    launch: dict[str, Any]

    def describe(self) -> str:
        if "channel" in self.launch:
            return f"{self.kind} (channel {self.launch['channel']})"
        if "executable_path" in self.launch:
            return f"{self.kind} ({self.launch['executable_path']})"
        return self.kind


def _playwright_cache() -> Path:
    system = platform.system()
    if system == "Windows":
        return Path.home() / "AppData/Local/ms-playwright"
    if system == "Darwin":
        return Path.home() / "Library/Caches/ms-playwright"
    return Path.home() / ".cache/ms-playwright"


def _cache_candidates() -> list[BrowserSpec]:
    cache = _playwright_cache()
    specs: list[BrowserSpec] = []
    if not cache.is_dir():
        return specs
    for folder in sorted(cache.glob("chromium-*"), reverse=True):
        for pattern in ("chrome-win*/chrome.exe", "chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
                        "chrome-linux*/chrome", "chrome-linux/chrome"):
            for exe in sorted(folder.glob(pattern)):
                specs.append(BrowserSpec("playwright-cache", {"executable_path": str(exe)}))
    for folder in sorted(cache.glob("chromium_headless_shell-*"), reverse=True):
        for pattern in ("chrome-headless-shell-win*/chrome-headless-shell.exe",
                        "chrome-headless-shell-mac*/chrome-headless-shell",
                        "chrome-headless-shell-linux*/chrome-headless-shell"):
            for exe in sorted(folder.glob(pattern)):
                specs.append(BrowserSpec("playwright-headless-shell", {"executable_path": str(exe)}))
    return specs


def candidates() -> list[BrowserSpec]:
    """Return launch candidates in resolution order."""
    specs: list[BrowserSpec] = []
    override = os.environ.get(CHROMIUM_ENV)
    if override:
        specs.append(BrowserSpec("env", {"executable_path": override}))
    specs.append(BrowserSpec("playwright", {}))
    specs.append(BrowserSpec("chrome", {"channel": "chrome"}))
    specs.append(BrowserSpec("msedge", {"channel": "msedge"}))
    specs.extend(_cache_candidates())
    return specs


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail("dependency_missing", "Playwright is required to render PDFs.",
             hint="pip install playwright (any Chromium works; see pdf_project.py doctor).")
    return sync_playwright


@contextmanager
def open_browser() -> Iterator[tuple[Any, BrowserSpec]]:
    """Launch the first working browser; yields ``(browser, spec)``."""
    errors: list[str] = []
    with _playwright()() as playwright:
        for spec in candidates():
            try:
                browser = playwright.chromium.launch(headless=True, **spec.launch)
            except Exception as exc:  # noqa: BLE001 - try the next candidate
                errors.append(f"{spec.kind}: {str(exc).splitlines()[0][:160]}")
                continue
            try:
                yield browser, spec
            finally:
                browser.close()
            return
    fail(
        "browser_unavailable",
        "No usable Chromium/Chrome/Edge browser was found.",
        hint="Install Chrome or Edge, run 'playwright install chromium', or set "
             f"{CHROMIUM_ENV} to a Chromium executable.",
        details={"attempts": errors},
    )


@contextmanager
def open_page(html_path: Path, print_media: bool = False,
              viewport: dict[str, int] | None = None) -> Iterator[tuple[Any, BrowserSpec]]:
    """Open a local HTML file in a fresh page; yields ``(page, spec)``."""
    with open_browser() as (browser, spec):
        page = browser.new_page(viewport=viewport) if viewport is not None else browser.new_page()
        page.goto(Path(html_path).resolve().as_uri())
        page.wait_for_load_state("networkidle")
        page.evaluate("() => document.fonts.ready.then(() => true)")
        if print_media:
            page.emulate_media(media="print")
            page.evaluate("() => document.fonts.ready.then(() => true)")
        yield page, spec


def render_pdf(
    html_path: Path,
    out_path: Path,
    *,
    page_ranges: str | None = None,
    tagged: bool = True,
    outline: bool = True,
) -> dict[str, Any]:
    """Print one HTML file to PDF and return a rendering receipt."""
    options: dict[str, Any] = {
        "path": str(out_path),
        "prefer_css_page_size": True,
        "print_background": True,
        "tagged": tagged,
        "outline": outline,
    }
    if page_ranges:
        options["page_ranges"] = page_ranges
    with open_page(html_path) as (page, spec):
        page.pdf(**options)
        user_agent = page.evaluate("navigator.userAgent")
    return {"browser": spec.describe(), "user_agent": user_agent, "options": {
        "tagged": tagged, "outline": outline, "page_ranges": page_ranges}}
