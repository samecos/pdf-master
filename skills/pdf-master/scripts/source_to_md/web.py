# -*- coding: utf-8 -*-
"""HTML and URL backends.

HTML is parsed with BeautifulSoup (script/style/nav/footer/aside/head dropped)
and converted with markdownify using ATX headings. Text nodes are escaped
before conversion so document text cannot forge Markdown structure.

URLs: a page is fetched with Playwright (channel "chrome", headless, networkidle,
30 s timeout); when no browser is available it falls back to requests with a
browser-like User-Agent. Only URLs passed as inputs are fetched: links found
inside documents are never requested.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pdfm.errors import PdfmError

from .common import CONVERTED, Conversion, escape_line, normalize_markdown

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
FETCH_TIMEOUT_MS = 30_000
FETCH_TIMEOUT_S = 30
BLOCK_TAGS = ("script", "style", "nav", "footer", "aside")
FENCE = "```"


def _escape_text_nodes(soup: Any) -> None:
    """Escape text nodes outside <pre>/<code>; neutralise fences inside them."""
    from bs4 import Comment, NavigableString

    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString):
            continue
        text = str(node)
        parent = getattr(node, "parent", None)
        parent_name = getattr(parent, "name", "") or ""
        if parent_name in ("pre", "code"):
            if FENCE in text:
                node.replace_with(text.replace(FENCE, "`\u200b``"))
            continue
        escaped = "\n".join(escape_line(line) for line in text.split("\n"))
        if escaped != text:
            node.replace_with(escaped)


def html_to_markdown(raw: bytes | str) -> tuple[str, list[str]]:
    """Convert an HTML document (bytes or str) to normalised Markdown."""
    from bs4 import BeautifulSoup
    from markdownify import markdownify

    warnings: list[str] = []
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(BLOCK_TAGS):
        tag.decompose()
    if soup.head is not None:
        soup.head.decompose()  # title/meta are metadata, not body content
    _escape_text_nodes(soup)
    text = markdownify(str(soup), heading_style="ATX", bullets="-")
    markdown = normalize_markdown(text)
    if not markdown:
        warnings.append("no readable text found in HTML")
    return markdown, warnings


def convert_html(path: Path) -> Conversion:
    """Convert a local .html/.htm file."""
    markdown, warnings = html_to_markdown(path.read_bytes())
    return Conversion(status=CONVERTED, markdown=markdown, warnings=warnings)


def _fetch_with_browser(url: str) -> tuple[str, list[str]]:
    """Render the page with Playwright/Chromium. Raises when no browser works."""
    from playwright.sync_api import sync_playwright

    warnings: list[str] = []
    with sync_playwright() as playwright:
        browser = None
        errors: list[str] = []
        for channel in ("chrome", None):
            kwargs: dict[str, object] = {"headless": True}
            if channel:
                kwargs["channel"] = channel
            try:
                browser = playwright.chromium.launch(**kwargs)
                break
            except Exception as exc:  # noqa: BLE001 - try the next browser
                first_line = (str(exc).splitlines() or [""])[0][:100]
                errors.append(f"{channel or 'chromium'}: {first_line}")
        if browser is None:
            raise RuntimeError("no usable browser (" + "; ".join(errors) + ")")
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            try:
                response = page.goto(url, wait_until="networkidle", timeout=FETCH_TIMEOUT_MS)
            except Exception:  # noqa: BLE001 - networkidle is often never reached
                response = page.goto(url, wait_until="load", timeout=FETCH_TIMEOUT_MS)
                warnings.append("networkidle was not reached within 30 s; captured the page after load")
            if response is not None and response.status >= 400:
                raise RuntimeError(f"HTTP {response.status}")
            return page.content(), warnings
        finally:
            browser.close()


def _fetch_with_requests(url: str) -> bytes:
    """Plain HTTP fallback with a browser-like User-Agent."""
    import requests

    response = requests.get(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        timeout=FETCH_TIMEOUT_S,
    )
    response.raise_for_status()
    return response.content


def convert_url(url: str) -> Conversion:
    """Fetch one http(s) URL and convert the rendered page to Markdown."""
    warnings: list[str] = []
    raw: bytes | None = None
    try:
        html, browser_warnings = _fetch_with_browser(url)
        warnings.extend(browser_warnings)
        raw = html.encode("utf-8")
    except Exception as exc:  # noqa: BLE001 - fall back to requests
        detail = (str(exc).splitlines() or [""])[0][:140]
        warnings.append(f"browser fetch failed ({type(exc).__name__}: {detail}); fell back to requests")
    if raw is None:
        try:
            raw = _fetch_with_requests(url)
        except Exception as exc:  # noqa: BLE001
            detail = (str(exc).splitlines() or [""])[0][:160]
            raise PdfmError(
                "fetch_failed",
                f"Could not fetch {url}: {type(exc).__name__}: {detail}",
                hint="Check the URL and network access, or save the page as HTML and convert the file instead.",
            ) from exc
    markdown, html_warnings = html_to_markdown(raw)
    warnings.extend(html_warnings)
    return Conversion(status=CONVERTED, markdown=markdown, warnings=warnings)
