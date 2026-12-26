# -*- coding: utf-8 -*-
"""Browser-measured checks.

Chromium lays the document out in print media and reports what only a real
layout can reveal: horizontal overflow, undersized type, insufficient contrast,
low-resolution images and unbreakable blocks taller than the page.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import tokens as tokens_module
from .browser import open_page
from .project import Project
from .vocabulary import issue

PROBE_JS = r"""
(cfg) => {
  const out = [];
  const px = (v) => parseFloat(v) || 0;
  const root = document.querySelector('main.document');
  if (!root) return out;
  const path = (el) => {
    const parts = [];
    let n = el;
    let depth = 0;
    while (n && n.nodeType === 1 && depth < 8) {
      const p = n.parentElement;
      if (!p) break;
      const same = Array.from(p.children).filter((c) => c.tagName === n.tagName);
      parts.unshift(n.tagName.toLowerCase() + ':nth-of-type(' + (same.indexOf(n) + 1) + ')');
      n = p;
      depth += 1;
    }
    return parts.join(' > ');
  };
  const parseColor = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(',').map((x) => parseFloat(x));
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const toHex = (c) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  const lum = (c) => {
    const f = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const bgOf = (el) => {
    let n = el;
    while (n && n.nodeType === 1) {
      const c = parseColor(getComputedStyle(n).backgroundColor);
      if (c && c.a > 0.95) return c;
      n = n.parentElement;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  };
  const hasDirectText = (el) => Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
  const inBleed = (el) => !!el.closest('figure.bleed, [data-role="fullbleed"], [data-role="cover"]');
  const skipTags = ['script', 'style', 'br', 'wbr', 'thead', 'tbody', 'tfoot', 'tr'];
  const textBoxes = [];
  const smallPrint = ['small', 'caption', 'note', 'source', 'kicker', 'section-number', 'section-kicker',
    'cover-kicker', 'cover-meta', 'signature-label', 'kpi-label', 'kpi-delta', 'unit', 'tag', 'badge', 'toc-page'];

  for (const section of root.querySelectorAll('[data-pdfm-section]')) {
    const box = section.querySelector('.section-body') || section;
    const sr = box.getBoundingClientRect();
    const cs = getComputedStyle(box);
    const left = sr.left + px(cs.paddingLeft);
    const right = sr.right - px(cs.paddingRight);
    const info = { index: Number(section.getAttribute('data-pdfm-section')), role: section.getAttribute('data-role') };
    for (const el of section.querySelectorAll('*')) {
      const tag = el.tagName.toLowerCase();
      if (skipTags.includes(tag)) continue;
      const inSvg = tag === 'svg' || !!el.closest('svg');
      const r = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      const rec = { section: info, selector: path(el), tag: tag };
      if (tag === 'img' && el.complete && el.naturalWidth === 0) {
        out.push(Object.assign({ code: 'image_broken' }, rec));
        continue;
      }
      if (r.width === 0 && r.height === 0) continue;
      if (!inBleed(el) && !el.hasAttribute('data-pdfm-section') && style.position !== 'absolute') {
        const over = Math.max(r.right - right, left - r.left);
        if (over > 1.5) out.push(Object.assign({ code: 'overflow_x', value: Math.round(over * 10) / 10 }, rec));
        const inner = el.scrollWidth - el.clientWidth;
        if (inner > 2 && el.clientWidth > 0 && ['visible', 'hidden'].includes(style.overflowX)
            && tag !== 'table' && !inSvg) {
          out.push(Object.assign({ code: 'content_overflow', value: inner }, rec));
        }
      }
      if (hasDirectText(el)) {
        const fs = px(style.fontSize) * 0.75;
        rec.font_pt = Math.round(fs * 10) / 10;
        if (fs < 7) out.push(Object.assign({ code: 'font_too_small', value: rec.font_pt }, rec));
        else if (['p', 'li', 'td', 'th', 'dd', 'dt', 'blockquote'].includes(tag)) {
          const isSmallPrint = el.classList.contains('small') || smallPrint.some((c) => el.classList.contains(c))
            || !!el.closest('figcaption, nav.toc');
          const floor = ['td', 'th'].includes(tag) ? 8 : 9;
          if (!isSmallPrint && fs < floor) out.push(Object.assign({ code: 'body_font_small', value: rec.font_pt }, rec));
        }
        const fg = parseColor(style.color);
        const bg = bgOf(el);
        if (fg && fg.a > 0.5) {
          const l1 = lum(fg);
          const l2 = lum(bg);
          const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
          const weight = parseInt(style.fontWeight, 10) || 400;
          const large = fs >= 18 || (fs >= 14 && weight >= 700);
          const need = large ? 3 : 4.5;
          if (ratio < need) {
            out.push(Object.assign({ code: 'low_contrast', value: Math.round(ratio * 100) / 100, fg: toHex(fg), bg: toHex(bg), need: need }, rec));
          }
        }
      }
      if (tag === 'img') {
        const src = (el.getAttribute('src') || '').toLowerCase();
        const isVector = src.endsWith('.svg') || src.startsWith('data:image/svg');
        const dpi = r.width > 0 && !isVector ? el.naturalWidth / (r.width / 96) : 0;
        rec.dpi = Math.round(dpi);
        if (el.complete && el.naturalWidth === 0) out.push(Object.assign({ code: 'image_broken' }, rec));
        else if (dpi > 0 && dpi < 96) out.push(Object.assign({ code: 'image_low_resolution', value: rec.dpi }, rec));
        else if (dpi > 0 && dpi < cfg.minDpi) out.push(Object.assign({ code: 'image_resolution_warning', value: rec.dpi }, rec));
      }
      if (style.breakInside === 'avoid' && r.height > cfg.pageContentPx - 2 && !['section', 'main', 'body', 'html'].includes(tag)) {
        out.push(Object.assign({ code: 'unbreakable_too_tall', value: Math.round(r.height) }, rec));
      }
      if (!inSvg && r.width > 0 && r.height > 0 && style.visibility !== 'hidden'
          && el.textContent.trim().length > 0) {
        const hiddenX = ['hidden', 'clip'].includes(style.overflowX) && el.scrollWidth - el.clientWidth > 2;
        const hiddenY = ['hidden', 'clip'].includes(style.overflowY) && el.scrollHeight - el.clientHeight > 2;
        if (hiddenX || hiddenY) {
          out.push(Object.assign({ code: 'text_clipped', value: Math.round(Math.max(el.scrollWidth - el.clientWidth, el.scrollHeight - el.clientHeight)) }, rec));
        }
      }
      if (!inSvg && hasDirectText(el) && r.width > 0 && r.height > 0 && style.visibility !== 'hidden'
          && px(style.opacity) > 0.05 && style.position !== 'absolute' && style.position !== 'fixed') {
        const fragments = Array.from(el.getClientRects())
          .filter((fragment) => fragment.width > 1 && fragment.height > 1);
        if (fragments.length) textBoxes.push({ el, fragments, selector: rec.selector, tag });
      }
    }
    for (let i = 0; i < textBoxes.length; i++) {
      for (let j = i + 1; j < textBoxes.length; j++) {
        const a = textBoxes[i], b = textBoxes[j];
        if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
        let largest = 0;
        for (const ar of a.fragments) {
          for (const br of b.fragments) {
            const ix = Math.min(ar.right, br.right) - Math.max(ar.left, br.left);
            const iy = Math.min(ar.bottom, br.bottom) - Math.max(ar.top, br.top);
            if (ix <= 1.5 || iy <= 1.5) continue;
            const area = ix * iy;
            const smaller = Math.min(ar.width * ar.height, br.width * br.height);
            if (area > 0.3 * smaller && area > 12) largest = Math.max(largest, area);
          }
        }
        if (largest > 0) {
          out.push({ code: 'text_overlap', section: info, selector: a.selector + ' | ' + b.selector,
            tag: a.tag, value: Math.round(largest) });
        }
      }
    }
    textBoxes.length = 0;
  }
  return out;
}
"""

SEVERITY = {
    "overflow_x": "error",
    "content_overflow": "error",
    "font_too_small": "error",
    "body_font_small": "warning",
    "low_contrast": "error",
    "image_low_resolution": "error",
    "image_resolution_warning": "warning",
    "image_broken": "error",
    "unbreakable_too_tall": "error",
    "text_clipped": "error",
    "text_overlap": "error",
}
MESSAGES = {
    "overflow_x": "Element extends {value}px beyond the content column.",
    "content_overflow": "Element content is {value}px wider than its box.",
    "font_too_small": "Text renders at {value}pt, below the 7pt print floor.",
    "body_font_small": "Body text renders at {value}pt; 9pt is the long-form floor.",
    "low_contrast": "Contrast ratio {value} is below the required {need}:1 ({fg} on {bg}).",
    "image_low_resolution": "Image renders at {value} dpi, below 96 dpi.",
    "image_resolution_warning": "Image renders at {value} dpi, below the configured minimum.",
    "image_broken": "Image failed to load.",
    "unbreakable_too_tall": "Unbreakable block is {value}px tall, taller than the page content box.",
    "text_clipped": "Text is clipped by an overflow clip ({value}px of content is hidden).",
    "text_overlap": "Two text elements overlap ({value}px²).",
}
HINTS = {
    "overflow_x": "Narrow the block, reduce columns, or use a smaller data-size.",
    "low_contrast": "Adjust the colour tokens or the surface behind the text.",
    "image_low_resolution": "Export the image at a larger pixel size.",
    "unbreakable_too_tall": "Split the block or remove the keep/avoid-break constraint.",
    "text_clipped": "Remove the fixed size or the overflow clip so the text can flow.",
    "text_overlap": "Separate the elements; overlapping text is illegible.",
}


def _drop_ancestors(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only the innermost finding per code and section."""
    kept: list[dict[str, Any]] = []
    for finding in findings:
        selector = finding["selector"]
        section = finding["section"]["index"]
        nested = any(
            other is not finding
            and other["code"] == finding["code"]
            and other["section"]["index"] == section
            and other["selector"].startswith(selector + " > ")
            for other in findings
        )
        if not nested:
            kept.append(finding)
    return kept


def run(project: Project, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Return browser-measured issues for the built document."""
    tokens = tokens_module.load(project.theme)
    width_mm, height_mm = tokens_module.content_box_mm(tokens)
    config = {
        "minDpi": float(tokens["figures"].get("min_dpi", 150)),
        "pageContentPx": height_mm * 96 / 25.4,
    }
    sections = {s["index"]: s for s in manifest["sections"]}
    viewport = {
        "width": max(1, round(width_mm * 96 / 25.4)),
        "height": max(1, round(height_mm * 96 / 25.4)),
    }
    with open_page(project.document_html, print_media=True, viewport=viewport) as (page, _spec):
        findings = page.evaluate(PROBE_JS, config)
    return _records(findings, sections)


def _records(findings: list[dict[str, Any]], sections: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn raw probe findings into checker issues."""
    issues: list[dict[str, Any]] = []
    for finding in _drop_ancestors(findings):
        section = sections.get(finding["section"]["index"], {})
        try:
            message = MESSAGES[finding["code"]].format(**finding)
        except (KeyError, IndexError):
            message = f"{finding['code']}: {finding.get('value', '')}"
        record = issue(finding["code"], message, finding["selector"], HINTS.get(finding["code"]),
                       section=section.get("id"))
        record["severity"] = SEVERITY.get(finding["code"], "error")
        issues.append(record)
    return issues
