# -*- coding: utf-8 -*-
"""Render the single self-contained preview page.

CSS and JS live in ``static/`` and are inlined into one HTML document (no CDN,
no external fonts). Every user-provided value — project name, section titles,
annotation notes — is HTML-escaped before it is inserted.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from . import store

STATIC_DIR = Path(__file__).resolve().parent / "static"

KIND_LABELS: dict[str, str] = {
    "wording": "措辞 wording",
    "data": "数据 data",
    "layout": "版式 layout",
    "style": "样式 style",
    "figure": "图表 figure",
    "other": "其他 other",
}

_TOKEN_RE = re.compile(
    r"__(CSS|JS|PROJECT|PAGES|PAGES_MAX_ATTR|PAGE_IMG|EMPTY_HINT|DRAFT_LINK|KIND_OPTIONS|SECTION_OPTIONS|PENDING_COUNT|PENDING_ITEMS)__"
)

_EMPTY_HINT = (
    "还没有页面预览图。请先运行 <code>python pdf_preview.py &lt;project&gt;</code>，"
    "生成 <code>validation/preview/pages/pNNN.png</code>，然后刷新本页。"
)


def esc(value: Any) -> str:
    """HTML-escape any value for text or attribute context."""
    return html.escape("" if value is None else str(value), quote=True)


def _kind_options() -> str:
    parts: list[str] = []
    for kind in store.KINDS:
        selected = " selected" if kind == "wording" else ""
        parts.append(f'<option value="{esc(kind)}"{selected}>{esc(KIND_LABELS.get(kind, kind))}</option>')
    return "\n".join(parts)


def _section_options(sections: list[dict[str, Any]]) -> str:
    parts: list[str] = ['<option value="">（整篇 / 未指定）</option>']
    for section in sections:
        sid = str(section.get("id") or "")
        if not sid:
            continue
        title = str(section.get("title") or sid)
        role = str(section.get("role") or "")
        label = f"{title} · {role}" if role else title
        parts.append(f'<option value="{esc(sid)}">{esc(label)}</option>')
    return "\n".join(parts)


def _pending_items(pending: list[dict[str, Any]]) -> str:
    if not pending:
        return '<li class="empty-item">暂无待处理批注</li>'
    parts: list[str] = []
    for item in pending:
        section = item.get("section") or "整篇"
        parts.append(
            '<li class="ann" data-id="{id}">'
            '<div class="ann-head"><code class="ann-id">{id}</code>'
            '<span class="ann-meta">p.{page} · {section} · {kind}</span></div>'
            '<p class="ann-note">{note}</p></li>'.format(
                id=esc(item.get("id")),
                page=esc(item.get("page")),
                section=esc(section),
                kind=esc(item.get("kind")),
                note=esc(item.get("note")),
            )
        )
    return "\n".join(parts)


def render_page(state: dict[str, Any]) -> str:
    """Return the complete HTML document for ``GET /``."""
    template = (STATIC_DIR / "page.html").read_text(encoding="utf-8")
    pages = int(state.get("pages") or 0)
    sections = list(state.get("sections") or [])
    pending = list(state.get("pending") or [])

    if pages > 0:
        page_img = '<img id="pageImg" src="/pages/p001.png" alt="第 1 页">'
        empty_hint = f'<div class="empty" id="emptyHint" hidden>{_EMPTY_HINT}</div>'
    else:
        page_img = '<img id="pageImg" alt="页面预览" hidden>'
        empty_hint = f'<div class="empty" id="emptyHint">{_EMPTY_HINT}</div>'

    draft_link = (
        '<a id="draftLink" class="btn" href="/draft.pdf" target="_blank" rel="noopener">打开草稿 PDF</a>'
        if state.get("has_draft")
        else '<a id="draftLink" class="btn" href="/draft.pdf" target="_blank" rel="noopener" hidden>打开草稿 PDF</a>'
    )

    values = {
        "CSS": (STATIC_DIR / "app.css").read_text(encoding="utf-8"),
        "JS": (STATIC_DIR / "app.js").read_text(encoding="utf-8"),
        "PROJECT": esc(state.get("project") or "pdf-master"),
        "PAGES": str(pages),
        "PAGES_MAX_ATTR": f' max="{pages}"' if pages > 0 else "",
        "PAGE_IMG": page_img,
        "EMPTY_HINT": empty_hint,
        "DRAFT_LINK": draft_link,
        "KIND_OPTIONS": _kind_options(),
        "SECTION_OPTIONS": _section_options(sections),
        "PENDING_COUNT": str(len(pending)),
        "PENDING_ITEMS": _pending_items(pending),
    }
    # re.sub does not rescan replacement text, so user data can never expand a token.
    return _TOKEN_RE.sub(lambda match: values[match.group(1)], template)
