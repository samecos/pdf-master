#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fidelity check for the beautify-pdf profile.

Compares the text of a source Markdown conversion with the text of the built
document and reports three measurable properties: the heading sequence, the
multiset of numbers (checked in both directions after symmetric exclusion of
builder auto-furniture), and the amount of text. Wording fidelity stays a human
judgement; this tool catches dropped, invented or reordered structure and data.

Source Markdown is parsed and rendered with the same markdown-it engine as
``pdfm/markdown.py`` and both HTML documents share one block-aware extractor, so
fenced/indented code blocks and ``\\#`` escapes never become headings, pipe
delimiter rows add no characters, image ``alt`` text stays out of body text and
adjacent blocks/cells never glue their numbers together. ``char_ratio`` bounds
stay ``0.97`` and ``1.08`` by default.

    python beautify_check.py <project> --source sources/report.md [--json]
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lxml.html  # noqa: E402

from pdfm import cli, markdown as pdfm_markdown  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, fail  # noqa: E402
from pdfm.project import load  # noqa: E402

NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?%?")
# Strip only genuine leading section-number prefixes (digit-bounded, never eat
# '92.4%' into '%' or '0' into '' or a 4-digit year prefix like '2026年...').
NUMBERING_RE = re.compile(
    r"^(?:"
    r"\d+(?:\.\d+)*[.、:：](?=\s*[^\d.\s])"
    r"|\d{1,3}(?:\.\d+){0,4}\s+(?=[^\d\s%×xX.,])"
    r"|[IVXLC]{1,6}[.、:：]\s+(?=\S)"
    r"|第[一二三四五六七八九十百零0-9]+[章节部分条]\s*(?=\S)"
    r")"
)

#: Tags that terminate a text run so numbers in neighbouring blocks never glue.
BLOCK_TAGS = frozenset({
    "p", "li", "pre", "blockquote", "figcaption", "caption", "th", "td",
    "h1", "h2", "h3", "h4", "h5", "h6", "tr", "div", "section", "header", "footer",
    "figure", "ul", "ol", "table", "thead", "tbody", "br", "hr", "main", "article",
})
HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")
FURNITURE_CLASSES = frozenset({"section-number", "cover-meta"})
DROP_XPATH = (
    "//head | //nav[contains(@class,'toc')] | //script | //style | //noscript | //template | "
    "//*[contains(concat(' ', normalize-space(@class), ' '), ' pdfm-blank ')] | "
    "//section[contains(@class,'pdfm-probe')]"
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _strip_numbering(text: str) -> str:
    return _normalize(NUMBERING_RE.sub("", text.strip()))


def _numbers(text: str) -> Counter:
    return Counter(match.replace(",", "") for match in NUMBER_RE.findall(text))


def _parse_clean_scope(html: str) -> tuple[Any, list[str]]:
    root = lxml.html.fromstring(html) if html.strip() else lxml.html.Element("div")
    if root is None:
        root = lxml.html.Element("div")
    for node in root.xpath(DROP_XPATH):
        parent = node.getparent()
        if parent is not None:
            parent.remove(node)
    bodies = root.xpath("//body")
    scope = bodies[0] if bodies else root
    removed_furniture: list[str] = []
    for node in list(scope.iter()):
        if not isinstance(node.tag, str):
            continue
        classes = set((node.get("class") or "").split())
        if classes & FURNITURE_CLASSES and node.getparent() is not None:
            removed_furniture.append(_normalize("".join(node.itertext())))
            node.getparent().remove(node)
    return scope, removed_furniture


def _collect_text_parts(scope: Any) -> tuple[str, list[str]]:
    """Collect non-``<p>`` text (newline-separated) and standalone ``<p>`` texts."""
    other: list[str] = []
    p_texts: list[str] = []
    nested_block_tags = BLOCK_TAGS - {"br", "hr"}

    def walk(el: Any, sink: list[str]) -> None:
        tag = el.tag
        if not isinstance(tag, str):
            # Comment or processing instruction: skip its text, keep its tail.
            if el.tail:
                sink.append(el.tail)
            return
        if tag == "p":
            has_child_block = any(
                isinstance(c.tag, str) and c.tag in nested_block_tags
                for c in el.iterdescendants()
            )
            if not has_child_block:
                p_texts.append("".join(el.itertext()))
                other.append("\n")
                if el.tail:
                    other.append(el.tail)
                return
        if tag in BLOCK_TAGS:
            sink.append("\n")
        if el.text:
            sink.append(el.text)
        for child in el:
            walk(child, sink)
        if tag in BLOCK_TAGS:
            sink.append("\n")
        if el.tail:
            sink.append(el.tail)

    walk(scope, other)
    return "".join(other), p_texts


def _extract_from_html(html: str) -> dict[str, Any]:
    scope, removed_furniture = _parse_clean_scope(html)
    headings = [_strip_numbering("".join(h.itertext())) for h in scope.iter(*HEADING_TAGS)]
    other_text, p_texts = _collect_text_parts(scope)
    full = other_text + "\n" + "\n".join(p_texts)
    return {
        "headings": headings,
        "numbers": _numbers(full),
        "chars": len(_normalize(full)),
        "_other_text": other_text,
        "_p_texts": p_texts,
        "_removed_furniture": removed_furniture,
    }


def read_source(markdown: str) -> dict[str, Any]:
    """Extract headings, numbers and text volume from a Markdown conversion."""
    # markdown-it token stream renders heading_open tokens to <h1>..<h6> and
    # fence/code_block tokens exclusively to <pre><code>; rendering through the
    # builder's engine handles \\#, pipe delimiters, lists and inline code natively.
    rendered = pdfm_markdown._engine().render(markdown)
    return _extract_from_html(rendered)


def read_built(html: str) -> dict[str, Any]:
    """Extract the same properties from the built document."""
    return _extract_from_html(html)


def _paired_metrics(source: dict[str, Any], built: dict[str, Any]) -> tuple[Counter, Counter, int, int]:
    """Apply budgeted symmetric furniture pairing.

    For every builder furniture ``<p>`` removed on one side (normalized text ``t``,
    count ``f_t``), at most ``f_t`` standalone ``<p>`` blocks with the same
    normalized text ``t`` are dropped from the other side (``r_t <= f_t``).
    Because removing the same text removes identical number tokens, ``r_x <= f_x``
    for every numeric token ``x``: on a balanced round-trip both sides lose the
    same tokens, while any body-number deletion on built strictly increases
    ``source - built`` and builder-injected numbers absent from source surface as
    ``numbers_missing`` instead of silently masking deletions.
    """
    keys = ("_other_text", "_p_texts")
    if all(k in source for k in keys) and all(k in built for k in keys):
        s_budget = Counter(source.get("_removed_furniture") or [])
        b_budget = Counter(built.get("_removed_furniture") or [])

        def filter_p(p_texts: list[str], budget: Counter) -> list[str]:
            remaining = Counter(budget)
            kept: list[str] = []
            for text in p_texts:
                norm = _normalize(text)
                if norm and remaining[norm] > 0:
                    remaining[norm] -= 1
                    continue
                kept.append(text)
            return kept

        s_p = filter_p(source["_p_texts"], b_budget)
        b_p = filter_p(built["_p_texts"], s_budget)
        s_full = source["_other_text"] + "\n" + "\n".join(s_p)
        b_full = built["_other_text"] + "\n" + "\n".join(b_p)
        return _numbers(s_full), _numbers(b_full), len(_normalize(s_full)), len(_normalize(b_full))
    return source["numbers"], built["numbers"], source["chars"], built["chars"]


def compare(source: dict[str, Any], built: dict[str, Any], min_ratio: float, max_ratio: float) -> dict[str, Any]:
    """Return a fidelity report; ``ok`` is true when every property holds."""
    problems: list[dict[str, Any]] = []
    if source["headings"] != built["headings"]:
        missing = [h for h in source["headings"] if h not in built["headings"]]
        extra = [h for h in built["headings"] if h not in source["headings"]]
        if missing or extra:
            problems.append({"code": "heading_set_changed", "missing": missing[:12], "extra": extra[:12]})
        else:
            problems.append({"code": "heading_order_changed",
                             "source": source["headings"][:12], "built": built["headings"][:12]})
    s_nums, b_nums, s_chars, b_chars = _paired_metrics(source, built)
    missing_numbers = s_nums - b_nums
    if missing_numbers:
        problems.append({"code": "numbers_missing", "values": dict(list(missing_numbers.items())[:20])})
    extra_numbers = b_nums - s_nums
    if extra_numbers:
        problems.append({"code": "numbers_extra", "values": dict(list(extra_numbers.items())[:20])})
    ratio = round(b_chars / s_chars, 4) if s_chars else (1.0 if b_chars == 0 else 0.0)
    if not min_ratio <= ratio <= max_ratio:
        problems.append({"code": "text_volume_changed", "ratio": ratio, "min": min_ratio, "max": max_ratio})
    return {
        "ok": not problems,
        "source_headings": len(source["headings"]),
        "built_headings": len(built["headings"]),
        "source_chars": s_chars,
        "built_chars": b_chars,
        "char_ratio": ratio,
        "distinct_numbers": len(s_nums),
        "problems": problems,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Check 1:1 text fidelity for the beautify-pdf profile.")
    parser.add_argument("project", help="Project directory")
    parser.add_argument("--source", required=True, help="Source Markdown conversion inside the project")
    parser.add_argument("--min-char-ratio", type=float, default=0.97)
    parser.add_argument("--max-char-ratio", type=float, default=1.08)
    parser.add_argument("--json", action="store_true", help="Print a JSON receipt")
    args = parser.parse_args()

    project = load(args.project)
    source_path = Path(args.source)
    if not source_path.is_absolute():
        source_path = project.root / source_path
    if not source_path.is_file():
        fail("source_missing", f"Source Markdown not found: {source_path}")
    if not project.document_html.is_file():
        fail("document_missing", "build/document.html does not exist.", hint="Run build_document.py first.")
    source = read_source(source_path.read_text(encoding="utf-8"))
    built = read_built(project.document_html.read_text(encoding="utf-8"))
    report = compare(source, built, args.min_char_ratio, args.max_char_ratio)
    report["source"] = project.rel(source_path)
    s_nums, _b_nums, s_chars, _b_chars = _paired_metrics(source, built)
    (project.analysis / "beautify_inventory.json").write_text(
        json.dumps({"headings": source["headings"], "chars": s_chars,
                    "numbers": dict(s_nums)}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (project.validation / "beautify_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    project.record("beautify_check.py", sys.argv[1:], {"ok": report["ok"], "ratio": report["char_ratio"]},
                   status="passed" if report["ok"] else "failed")
    emit(report, args.json, human="\n".join([
        f"Fidelity: {'passed' if report['ok'] else 'failed'}",
        f"Headings {report['source_headings']} -> {report['built_headings']}  "
        f"Characters {report['source_chars']} -> {report['built_chars']} (ratio {report['char_ratio']})",
    ] + [f"  {p['code']}: {json.dumps({k: v for k, v in p.items() if k != 'code'}, ensure_ascii=False)[:160]}"
         for p in report["problems"]]))
    return 0 if report["ok"] else EXIT_CHECK_FAILED


if __name__ == "__main__":
    raise SystemExit(cli.run(main))
