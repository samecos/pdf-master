# -*- coding: utf-8 -*-
"""Browser-measured checks.

Chromium lays the document out in print media and reports what only a real
layout can reveal: horizontal overflow, undersized type, insufficient contrast,
low-resolution images and unbreakable blocks taller than the page.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import lxml.html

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
  const over = (fg, bg) => {
    const fa = fg.a, ba = bg.a;
    const ao = fa + ba * (1 - fa);
    if (ao <= 0) return { r: 0, g: 0, b: 0, a: 0 };
    return {
      r: (fg.r * fa + bg.r * ba * (1 - fa)) / ao,
      g: (fg.g * fa + bg.g * ba * (1 - fa)) / ao,
      b: (fg.b * fa + bg.b * ba * (1 - fa)) / ao,
      a: ao,
    };
  };
  const ratioOf = (a, b) => {
    const l1 = lum(a), l2 = lum(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };
  const anyColor = (s) => {
    if (!s) return null;
    s = String(s).trim();
    if (s[0] === '#') {
      const h = s.slice(1);
      if (h.length === 3 || h.length === 4) {
        return { r: parseInt(h[0] + h[0], 16), g: parseInt(h[1] + h[1], 16),
                 b: parseInt(h[2] + h[2], 16), a: h.length === 4 ? parseInt(h[3] + h[3], 16) / 255 : 1 };
      }
      if (h.length === 6 || h.length === 8) {
        return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16),
                 b: parseInt(h.slice(4, 6), 16), a: h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1 };
      }
      return null;
    }
    return parseColor(s);
  };
  const isGrad = (s) => !!(s && s !== 'none' && s.indexOf('gradient(') !== -1);
  const opacityChain = (el) => {
    let a = 1;
    let n = el;
    while (n && n.nodeType === 1) {
      const o = parseFloat(getComputedStyle(n).opacity);
      if (isFinite(o)) a *= o;
      n = n.parentElement;
    }
    return a;
  };
  const htmlBg = (node) => {
    const chain = [];
    let n = node;
    while (n && n.nodeType === 1) {
      const cs = getComputedStyle(n);
      const rawBgImg = cs.backgroundImage || 'none';
      chain.push({
        color: parseColor(cs.backgroundColor),
        rawBg: cs.backgroundColor,
        grad: isGrad(rawBgImg) ? rawBgImg : null,
        nonGradImg: !!(rawBgImg !== 'none' && !isGrad(rawBgImg)),
        bf: !!(cs.backdropFilter && cs.backdropFilter !== 'none'),
        mb: !!(cs.mixBlendMode && cs.mixBlendMode !== 'normal'),
      });
      if (n.tagName.toLowerCase() === 'html') break;
      n = n.parentElement;
    }
    let bg = { r: 255, g: 255, b: 255, a: 1 };
    let uncertain = false;
    let gradPack = null;
    for (let i = chain.length - 1; i >= 0; i--) {
      const layer = chain[i];
      if (layer.nonGradImg || layer.bf || layer.mb) uncertain = true;
      if (layer.color && layer.color.a > 0) {
        bg = over(layer.color, bg);
      } else if (layer.rawBg && layer.rawBg !== 'rgba(0, 0, 0, 0)' && layer.rawBg !== 'transparent' && !layer.color) {
        uncertain = true;
      }
      if (layer.grad) {
        gradPack = { css: layer.grad, belowBg: { r: bg.r, g: bg.g, b: bg.b, a: bg.a } };
      }
    }
    return { bg: bg, uncertain: uncertain, grad: gradPack, altBg: null };
  };
  const gradientMin = (fg, alpha, gradCss, belowBg) => {
    const matches = String(gradCss).match(/rgba?\([^)]+\)|#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{4}\b|#[0-9a-fA-F]{3}\b/g) || [];
    const stops = [];
    for (const m of matches) {
      const c = anyColor(m);
      if (c) stops.push(c);
    }
    if (!stops.length) return null;
    const samples = [];
    if (stops.length === 1) {
      samples.push(stops[0]);
    } else {
      for (let i = 0; i < stops.length - 1; i++) {
        const a = stops[i], b = stops[i + 1];
        for (let k = 0; k < 16; k++) {
          const u = k / 16;
          samples.push({
            r: a.r + (b.r - a.r) * u, g: a.g + (b.g - a.g) * u,
            b: a.b + (b.b - a.b) * u, a: a.a + (b.a - a.a) * u,
          });
        }
      }
      samples.push(stops[stops.length - 1]);
    }
    let best = null, bestBg = belowBg, bestFg = fg;
    for (const c of samples) {
      const bge = over(c, belowBg);
      const fge = over({ r: fg.r, g: fg.g, b: fg.b, a: alpha }, bge);
      const r = ratioOf(fge, bge);
      if (best === null || r < best) { best = r; bestBg = bge; bestFg = fge; }
    }
    return { ratio: best, bg: bestBg, fg: bestFg };
  };
  const emitContrast = (cfgC) => {
    const fg = cfgC.fg, alpha = cfgC.alpha, bgI = cfgC.bgI;
    const weight = cfgC.weight;
    const fs = cfgC.fs;
    const large = fs >= 18 || (fs >= 14 && weight >= 700);
    const need = large ? 3 : 4.5;
    if (bgI.grad) {
      const gm = gradientMin(fg, alpha, bgI.grad.css, bgI.grad.belowBg);
      if (gm && gm.ratio < need) {
        out.push(Object.assign({
          code: 'contrast_uncertain', value: Math.round(gm.ratio * 100) / 100,
          fg: toHex(gm.fg), bg: toHex(gm.bg), need: need,
        }, cfgC.rec));
      }
      return;
    }
    const fgEff = over({ r: fg.r, g: fg.g, b: fg.b, a: alpha }, bgI.bg);
    let worst = ratioOf(fgEff, bgI.bg), worstBg = bgI.bg;
    if (bgI.altBg) {
      const altFg = over({ r: fg.r, g: fg.g, b: fg.b, a: alpha }, bgI.altBg);
      const rAlt = ratioOf(altFg, bgI.altBg);
      if (rAlt < worst) { worst = rAlt; worstBg = bgI.altBg; }
    }
    if (worst < need) {
      out.push(Object.assign({
        code: bgI.uncertain ? 'contrast_uncertain' : 'low_contrast',
        value: Math.round(worst * 100) / 100,
        fg: toHex(fgEff), bg: toHex(worstBg), need: need,
      }, cfgC.rec));
    }
  };
  const svgTextBg = (el, ownerSvg) => {
    const tr = el.getBoundingClientRect();
    const trArea = tr.width * tr.height;
    const pageBg = htmlBg(ownerSvg);
    if (trArea <= 0) return pageBg;
    let top = null;
    const rects = ownerSvg.querySelectorAll('rect');
    for (let i = 0; i < rects.length; i++) {
      const cand = rects[i];
      if (!(cand.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
      const cs = getComputedStyle(cand);
      if (cs.display === 'none' || cs.visibility === 'hidden' || px(cs.opacity) <= 0.05) continue;
      const cr = cand.getBoundingClientRect();
      const ix = Math.max(0, Math.min(cr.right, tr.right) - Math.max(cr.left, tr.left));
      const iy = Math.max(0, Math.min(cr.bottom, tr.bottom) - Math.max(cr.top, tr.top));
      const cov = (ix * iy) / trArea;
      if (cov >= 0.5) top = { rc: cand, cov: cov };
    }
    if (!top) return pageBg;
    const rcs = getComputedStyle(top.rc);
    const rcFill = parseColor(rcs.fill);
    if (rcFill) {
      const bg = over({ r: rcFill.r, g: rcFill.g, b: rcFill.b, a: rcFill.a * px(rcs.opacity) }, pageBg.bg);
      const partial = top.cov < 0.9;
      return { bg: bg, uncertain: partial, grad: null, altBg: partial ? pageBg.bg : null };
    }
    return { bg: pageBg.bg, uncertain: true, grad: null, altBg: null };
  };
  const hasDirectText = (el) => Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
  const inBleed = (el) => !!el.closest('figure.bleed, [data-role="fullbleed"], [data-role="cover"]');
  const skipTags = ['script', 'style', 'br', 'wbr', 'thead', 'tbody', 'tfoot', 'tr'];
  const smallPrint = ['small', 'caption', 'note', 'source', 'kicker', 'section-number', 'section-kicker',
    'cover-kicker', 'cover-meta', 'signature-label', 'kpi-label', 'kpi-delta', 'unit', 'tag', 'badge', 'toc-page'];
  // SimSun/NSimSun print the same 400 outlines at weight 700 but advance +1.95% wider;
  // real bold faces keep Han advance unchanged. Measure at fixed 64px so rounding never
  // produces a false ratio (fonts that fail all local()/url() sources also go to 'error').
  const HAN_CHAR_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;
  const boldProbeCache = new Map();
  const boldProbe = (fam) => {
    if (boldProbeCache.has(fam)) return boldProbeCache.get(fam);
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const sample = '永国文档生';
    let ratio = 1;
    if (ctx) {
      ctx.font = '400 64px ' + fam;
      const w4 = ctx.measureText(sample).width;
      ctx.font = '700 64px ' + fam;
      const w7 = ctx.measureText(sample).width;
      ratio = w4 > 0 ? Math.round((w7 / w4) * 100000) / 100000 : 1;
    }
    boldProbeCache.set(fam, ratio);
    return ratio;
  };
  const minBoldRatio = (cfg && cfg.boldCollapseWidthRatio) || 1.005;

  for (const section of root.querySelectorAll('[data-pdfm-section]')) {
    const box = section.querySelector('.section-body') || section;
    const sr = box.getBoundingClientRect();
    const cs = getComputedStyle(box);
    const left = sr.left + px(cs.paddingLeft);
    const right = sr.right - px(cs.paddingRight);
    const info = { index: Number(section.getAttribute('data-pdfm-section')), role: section.getAttribute('data-role') };
    const textBoxes = [];
    const svgTextItems = [];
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
      if (!inBleed(el) && !inSvg && !el.hasAttribute('data-pdfm-section') && style.position !== 'absolute') {
        const over = Math.max(r.right - right, left - r.left);
        if (over > 1.5) out.push(Object.assign({ code: 'overflow_x', value: Math.round(over * 10) / 10 }, rec));
        const inner = el.scrollWidth - el.clientWidth;
        if (inner > 2 && el.clientWidth > 0 && ['visible', 'hidden'].includes(style.overflowX)
            && tag !== 'table' && !inSvg) {
          out.push(Object.assign({ code: 'content_overflow', value: inner }, rec));
        }
      }
      if (hasDirectText(el)) {
        if (!inSvg && style.visibility !== 'hidden' && px(style.opacity) > 0.05) {
          const boldWt = parseInt(style.fontWeight, 10) || 400;
          const hasHan = boldWt >= 600 && Array.from(el.childNodes).some((n) => n.nodeType === 3 && HAN_CHAR_RE.test(n.textContent));
          if (hasHan) {
            const ratio = boldProbe(style.fontFamily);
            if (ratio > minBoldRatio && ratio < 1.1) {
              out.push(Object.assign({
                code: 'cjk_bold_ineffective', value: ratio, weight: boldWt,
                family: style.fontFamily, sample: el.textContent.trim().slice(0, 12),
              }, rec));
            }
          }
        }
        const fs = px(style.fontSize) * 0.75;
        rec.font_pt = Math.round(fs * 10) / 10;
        if (!inSvg && fs < 7 && !el.closest('sup, sub')) {
          out.push(Object.assign({ code: 'font_too_small', value: rec.font_pt }, rec));
        } else if (!inSvg && ['p', 'li', 'td', 'th', 'dd', 'dt', 'blockquote'].includes(tag)) {
          const isSmallPrint = el.classList.contains('small') || smallPrint.some((c) => el.classList.contains(c))
            || !!el.closest('figcaption, nav.toc');
          const floor = ['td', 'th'].includes(tag) ? 8 : 9;
          if (!isSmallPrint && fs < floor) out.push(Object.assign({ code: 'body_font_small', value: rec.font_pt }, rec));
        }
        if (!inSvg && style.visibility !== 'hidden' && style.display !== 'none') {
          const fg = parseColor(style.color);
          const alpha = fg ? fg.a * opacityChain(el) : 0;
          if (fg && alpha > 0.05) {
            emitContrast({
              fg: fg, alpha: alpha, bgI: htmlBg(el), fs: fs,
              weight: parseInt(style.fontWeight, 10) || 400,
              rec: { section: info, selector: rec.selector, tag: tag },
            });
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
      if (tag === 'text' && inSvg && el.textContent.trim().length > 0 && r.width > 0 && r.height > 0) {
        const ownerSvg = el.closest('svg');
        const m = typeof el.getScreenCTM === 'function' ? el.getScreenCTM() : null;
        const svgScale = m ? Math.hypot(m.a, m.b) : 1;
        const svgPt = px(style.fontSize) * svgScale * 0.75;
        if (style.visibility !== 'hidden' && px(style.opacity) > 0.05) {
          if (svgPt < 6.0) {
            out.push(Object.assign({ code: 'font_too_small', value: Math.round(svgPt * 10) / 10, font_pt: Math.round(svgPt * 10) / 10 }, rec));
          }
          const fillCss = style.fill;
          if (fillCss && fillCss !== 'none') {
            const fg = parseColor(fillCss);
            const fop = parseFloat(style.fillOpacity);
            const alpha = fg ? fg.a * opacityChain(el) * (isFinite(fop) ? fop : 1) : 0;
            if (fg && alpha > 0.05 && ownerSvg) {
              emitContrast({
                fg: fg, alpha: alpha, bgI: svgTextBg(el, ownerSvg), fs: svgPt,
                weight: parseInt(style.fontWeight, 10) || 400,
                rec: { section: info, selector: rec.selector, tag: tag },
              });
            }
          }
        }
        if (ownerSvg && style.visibility !== 'hidden') {
          const sr = ownerSvg.getBoundingClientRect();
          const os = getComputedStyle(ownerSvg);
          const hiddenX = Math.max(0, sr.left - r.left) + Math.max(0, r.right - sr.right);
          const hiddenY = Math.max(0, sr.top - r.top) + Math.max(0, r.bottom - sr.bottom);
          const clipX = ['hidden', 'clip'].includes(os.overflowX) && hiddenX > 2;
          const clipY = ['hidden', 'clip'].includes(os.overflowY) && hiddenY > 2;
          if (clipX || clipY) {
            out.push(Object.assign({ code: 'text_clipped', value: Math.round(Math.max(clipX ? hiddenX : 0, clipY ? hiddenY : 0) * 10) / 10 }, rec));
          }
          const fragments = Array.from(el.getClientRects()).filter((fr) => fr.width > 1 && fr.height > 1);
          if (fragments.length) svgTextItems.push({ el, ownerSvg, fragments, selector: rec.selector, tag: 'text' });
        }
      } else if (!inSvg && r.width > 0 && r.height > 0 && style.visibility !== 'hidden'
          && el.textContent.trim().length > 0) {
        const hiddenX = ['hidden', 'clip'].includes(style.overflowX) && el.scrollWidth - el.clientWidth > 2;
        const hiddenY = ['hidden', 'clip'].includes(style.overflowY) && el.scrollHeight - el.clientHeight > 2;
        if (hiddenX || hiddenY) {
          out.push(Object.assign({ code: 'text_clipped', value: Math.round(Math.max(el.scrollWidth - el.clientWidth, el.scrollHeight - el.clientHeight)) }, rec));
        }
      }
      if (!inSvg && hasDirectText(el) && r.width > 0 && r.height > 0 && style.visibility !== 'hidden'
          && px(style.opacity) > 0.05) {
        const fragments = Array.from(el.getClientRects())
          .filter((fragment) => fragment.width > 1 && fragment.height > 1);
        if (fragments.length) textBoxes.push({ el, fragments, selector: rec.selector, tag, pos: style.position });
      }
      if (!inSvg && style.visibility !== 'hidden' && style.display !== 'none') {
        const pseudos = ['::before', '::after'];
        for (const ps of pseudos) {
          const bs = getComputedStyle(el, ps);
          const content = (bs.content || '').trim();
          if (!content || ['none', 'normal', '""', "''"].includes(content)) continue;
          if (bs.display === 'none' || bs.visibility === 'hidden') continue;
          const fg = parseColor(bs.color);
          const alpha = fg ? fg.a * opacityChain(el) * px(bs.opacity) : 0;
          if (!fg || alpha <= 0.05) continue;
          const bsBg = parseColor(bs.backgroundColor);
          const baseBg = htmlBg(el);
          let bgI = baseBg;
          if (bsBg && bsBg.a > 0) {
            const bg = over({ r: bsBg.r, g: bsBg.g, b: bsBg.b, a: bsBg.a * px(bs.opacity) }, baseBg.bg);
            bgI = { bg: bg, uncertain: baseBg.uncertain, grad: baseBg.grad, altBg: null };
          }
          emitContrast({
            fg: fg, alpha: alpha, bgI: bgI, fs: px(bs.fontSize) * 0.75,
            weight: parseInt(bs.fontWeight, 10) || 400,
            rec: { section: info, selector: rec.selector + ps, tag: tag },
          });
        }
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
          const involvesAbs = a.pos === 'absolute' || a.pos === 'fixed' || b.pos === 'absolute' || b.pos === 'fixed';
          out.push({ code: 'text_overlap', section: info, selector: a.selector + ' | ' + b.selector,
            tag: a.tag, value: Math.round(largest), severity: involvesAbs ? 'warning' : 'error' });
        }
      }
    }
    for (let i = 0; i < svgTextItems.length; i++) {
      for (let j = i + 1; j < svgTextItems.length; j++) {
        const a = svgTextItems[i], b = svgTextItems[j];
        if (a.ownerSvg !== b.ownerSvg) continue;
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
            tag: 'text', value: Math.round(largest) });
        }
      }
    }
  }
  const svgImgMap = (cfg && cfg.svgImgXml) || {};
  if (Object.keys(svgImgMap).length) {
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:-100000px;top:0;visibility:hidden;pointer-events:none;';
    const shadow = host.attachShadow({ mode: 'closed' });
    document.body.appendChild(host);
    try {
      const parser = new DOMParser();
      for (const section of root.querySelectorAll('[data-pdfm-section]')) {
        const info = { index: Number(section.getAttribute('data-pdfm-section')), role: section.getAttribute('data-role') };
        for (const img of section.querySelectorAll('img')) {
          const srcAttr = img.getAttribute('src') || '';
          const xml = svgImgMap[srcAttr];
          if (!xml) continue;
          try {
            const docXml = parser.parseFromString(xml, 'image/svg+xml');
            const rootSvg = docXml.documentElement;
            if (!rootSvg || rootSvg.nodeName !== 'svg') continue;
            Array.from(rootSvg.querySelectorAll('script')).forEach((n) => n.remove());
            const imported = document.importNode(rootSvg, true);
            const vbAttr = (imported.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
            if (vbAttr.length !== 4 || vbAttr.some((v) => !isFinite(v)) || vbAttr[2] <= 0 || vbAttr[3] <= 0) continue;
            const vb = { x: vbAttr[0], y: vbAttr[1], width: vbAttr[2], height: vbAttr[3] };
            imported.setAttribute('width', String(vb.width));
            imported.setAttribute('height', String(vb.height));
            shadow.textContent = '';
            const wrap = document.createElement('div');
            wrap.style.cssText = 'width:' + vb.width + 'px;height:' + vb.height + 'px;';
            wrap.appendChild(imported);
            shadow.appendChild(wrap);
            const sr = imported.getBoundingClientRect();
            if (sr.width <= 0 || sr.height <= 0) continue;
            const scaleX = sr.width / vb.width, scaleY = sr.height / vb.height;
            let worstOver = 0, worstText = '';
            for (const tx of imported.querySelectorAll('text')) {
              const tr = tx.getBoundingClientRect();
              if (tr.width <= 0 && tr.height <= 0) continue;
              const overL = Math.max(0, sr.left - tr.left) / scaleX;
              const overR = Math.max(0, tr.right - sr.right) / scaleX;
              const overT = Math.max(0, sr.top - tr.top) / scaleY;
              const overB = Math.max(0, tr.bottom - sr.bottom) / scaleY;
              const mo = Math.max(overL, overR, overT, overB);
              if (mo > worstOver) { worstOver = mo; worstText = (tx.textContent || '').trim().slice(0, 24); }
            }
            if (worstOver > 1.0) {
              out.push({ code: 'svg_text_outside_viewbox', section: info, selector: path(img), tag: 'img',
                         value: Math.round(worstOver * 10) / 10, sample: worstText });
            }
          } catch (e) { /* malformed external SVG: image_broken handles unloadable images */ }
        }
      }
    } finally {
      host.remove();
    }
  }
  if (document.fonts && typeof document.fonts.forEach === 'function') {
    const allSections = root.querySelectorAll('[data-pdfm-section]');
    const firstSec = allSections.length ? allSections[0] : null;
    const faceSection = firstSec
      ? { index: Number(firstSec.getAttribute('data-pdfm-section')), role: firstSec.getAttribute('data-role') }
      : { index: -1, role: '' };
    document.fonts.forEach((f) => {
      if (f.status === 'error') {
        out.push({
          code: 'font_face_load_failed', section: faceSection,
          selector: '@font-face(' + String(f.family || '') + ')',
          family: String(f.family || ''), weight: String(f.weight || ''),
          font_style: String(f.style || ''), value: 1,
        });
      }
    });
  }
  return out;
}
"""

FONT_READY_JS = """
async () => {
  document.documentElement.getBoundingClientRect();
  await new Promise((r) => requestAnimationFrame(() => r()));
  document.documentElement.getBoundingClientRect();
  await document.fonts.ready;
  await new Promise((r) => requestAnimationFrame(() => r()));
  await document.fonts.ready;
  return true;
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
    "font_face_load_failed": "error",
    "cjk_bold_ineffective": "warning",
    "contrast_uncertain": "warning",
    "svg_text_outside_viewbox": "warning",
}
MESSAGES = {
    "overflow_x": "Element extends {value}px beyond the content column.",
    "content_overflow": "Element content is {value}px wider than its box.",
    "font_too_small": "Text renders at {value}pt, below the print font-size floor (7pt body text, 6pt SVG labels and PDF spans).",
    "contrast_uncertain": "Contrast ratio {value} against an uncertain background may be below {need}:1 ({fg} on estimated {bg}).",
    "svg_text_outside_viewbox": "SVG image text extends {value} viewBox units outside its viewBox ('{sample}').",
    "body_font_small": "Body text renders at {value}pt; 9pt is the long-form floor.",
    "low_contrast": "Contrast ratio {value} is below the required {need}:1 ({fg} on {bg}).",
    "image_low_resolution": "Image renders at {value} dpi, below 96 dpi.",
    "image_resolution_warning": "Image renders at {value} dpi, below the configured minimum.",
    "image_broken": "Image failed to load.",
    "unbreakable_too_tall": "Unbreakable block is {value}px tall, taller than the page content box.",
    "text_clipped": "Text is clipped by an overflow clip ({value}px of content is hidden).",
    "text_overlap": "Two text elements overlap ({value}px²).",
    "font_face_load_failed": "Font face '{family}' (weight {weight}, style {font_style}) failed to load.",
    "cjk_bold_ineffective": "CJK text at weight {weight} keeps regular stroke weight in PDF print ({count} element(s), e.g. '{sample}').",
}
HINTS = {
    "overflow_x": "Narrow the block, reduce columns, or use a smaller data-size.",
    "low_contrast": "Adjust the colour tokens or the surface behind the text.",
    "image_low_resolution": "Export the image at a larger pixel size.",
    "unbreakable_too_tall": "Split the block or remove the keep/avoid-break constraint.",
    "text_clipped": "Remove the fixed size or the overflow clip so the text can flow.",
    "text_overlap": "Separate the elements; overlapping text is illegible.",
    "font_face_load_failed": "Fix the @font-face src: use url(\"theme/fonts/<file>\") for an existing static font file, or a valid local() name.",
    "cjk_bold_ineffective": "Use a stack with a static bold CJK face (for example --font-strong or --font-heading), or set font-weight: 400 on single-weight faces such as SimSun.",
    "contrast_uncertain": "Place text on a solid surface with verifiable contrast, or adjust foreground/background colours so every background stop reaches the required ratio.",
    "svg_text_outside_viewbox": "Widen the SVG viewBox or reposition the <text> (and its font size / text-anchor) so labels stay inside the SVG canvas.",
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


def _svg_img_xml(project: Project) -> dict[str, str]:
    """Read local .svg <img> sources keyed by their literal src attribute for offscreen checks."""
    if not project.document_html.is_file():
        return {}
    root = lxml.html.fromstring(project.document_html.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    root_dir = project.root.resolve()
    for img in root.iter("img"):
        src = (img.get("src") or "").strip()
        if not src or src.lower().startswith(("data:", "http:", "https:", "//")):
            continue
        clean = src.split("#", 1)[0].split("?", 1)[0]
        if not clean.lower().endswith(".svg"):
            continue
        if clean.startswith("../"):
            candidate = project.root / clean[3:]
        elif clean.startswith("assets/"):
            candidate = project.root / clean
        else:
            candidate = project.document_html.parent / clean
        try:
            resolved = candidate.resolve()
            if not resolved.is_relative_to(root_dir) or not resolved.is_file():
                continue
            if resolved.stat().st_size > 2 * 1024 * 1024:
                continue
            out[src] = resolved.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
    return out


def run(project: Project, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Return browser-measured issues for the built document."""
    tokens = tokens_module.load(project.theme)
    width_mm, height_mm = tokens_module.content_box_mm(tokens)
    config = {
        "minDpi": float(tokens["figures"].get("min_dpi", 150)),
        "pageContentPx": height_mm * 96 / 25.4,
        "svgImgXml": _svg_img_xml(project),
    }
    sections = {s["index"]: s for s in manifest["sections"]}
    viewport = {
        "width": max(1, round(width_mm * 96 / 25.4)),
        "height": max(1, round(height_mm * 96 / 25.4)),
    }
    with open_page(project.document_html, print_media=True, viewport=viewport) as (page, _spec):
        page.evaluate(FONT_READY_JS)
        findings = page.evaluate(PROBE_JS, config)
    return _records(findings, sections)


def _records(findings: list[dict[str, Any]], sections: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn raw probe findings into checker issues."""
    grouped: list[dict[str, Any]] = []
    bold_groups: dict[tuple[Any, str], dict[str, Any]] = {}
    for finding in _drop_ancestors(findings):
        if finding["code"] == "cjk_bold_ineffective":
            key = (finding.get("section", {}).get("index"), str(finding.get("family", "")))
            if key in bold_groups:
                bold_groups[key]["count"] += 1
                continue
            finding = dict(finding)
            finding["count"] = 1
            bold_groups[key] = finding
        grouped.append(finding)
    issues: list[dict[str, Any]] = []
    for finding in grouped:
        section = sections.get(finding["section"]["index"], {})
        try:
            message = MESSAGES[finding["code"]].format(**finding)
        except (KeyError, IndexError):
            message = f"{finding['code']}: {finding.get('value', '')}"
        record = issue(finding["code"], message, finding["selector"], HINTS.get(finding["code"]),
                       section=section.get("id"))
        record["severity"] = finding.get("severity") or SEVERITY.get(finding["code"], "error")
        issues.append(record)
    return issues
