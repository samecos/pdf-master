#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fidelity check for the beautify-pdf profile.

Compares the text of a source Markdown conversion with the text of the built
document and reports three measurable properties: the heading sequence, the
multiset of numbers, and the amount of text. Wording fidelity stays a human
judgement; this tool catches dropped, invented or reordered structure and data.

    python beautify_check.py <project> --source sources/report.md [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfm import cli  # noqa: E402
from pdfm.console import emit  # noqa: E402
from pdfm.errors import EXIT_CHECK_FAILED, fail  # noqa: E402
from pdfm.project import load  # noqa: E402

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)
NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?%?")
NUMBERING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*|[IVXLC]+|第[一二三四五六七八九十百]+[章节部分条]|[附录附表图]\s*[A-Z0-9一二三四五六七八九十]+)\s*[.、:：]?\s*"
)
LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
SYNTAX_RE = re.compile(r"[`*_>|~]+")
TODO_RE = re.compile(r"<!--.*?-->", re.S)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _strip_numbering(text: str) -> str:
    return _normalize(NUMBERING_RE.sub("", text.strip()))


def _numbers(text: str) -> Counter:
    return Counter(match.replace(",", "") for match in NUMBER_RE.findall(text))


def read_source(markdown: str) -> dict[str, Any]:
    """Extract headings, numbers and text volume from a Markdown conversion."""
    body = TODO_RE.sub("", markdown)
    headings = [_strip_numbering(text) for _level, text in HEADING_RE.findall(body)]
    plain = HEADING_RE.sub(lambda m: m.group(2), body)
    plain = LINK_RE.sub(r"\1", plain)
    plain = SYNTAX_RE.sub(" ", plain)
    # Ordered-list markers are structure, not data: the built <ol> carries no numbers.
    plain = re.sub(r"^\s*\d+[.)、]\s+", "", plain, flags=re.M)
    return {"headings": headings, "numbers": _numbers(plain), "chars": len(_normalize(plain))}


def read_built(html: str) -> dict[str, Any]:
    """Extract the same properties from the built document."""
    import lxml.html

    root = lxml.html.fromstring(html)
    for node in root.xpath("//nav[contains(@class,'toc')] | //script | //style"):
        node.getparent().remove(node)
    headings = [_strip_numbering("".join(node.itertext())) for node in root.iter("h1", "h2", "h3", "h4", "h5", "h6")]
    text = "".join(root.itertext())
    return {"headings": headings, "numbers": _numbers(text), "chars": len(_normalize(text))}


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
    missing_numbers = source["numbers"] - built["numbers"]
    if missing_numbers:
        problems.append({"code": "numbers_missing", "values": dict(list(missing_numbers.items())[:20])})
    ratio = round(built["chars"] / source["chars"], 4) if source["chars"] else 1.0
    if not min_ratio <= ratio <= max_ratio:
        problems.append({"code": "text_volume_changed", "ratio": ratio, "min": min_ratio, "max": max_ratio})
    return {
        "ok": not problems,
        "source_headings": len(source["headings"]),
        "built_headings": len(built["headings"]),
        "source_chars": source["chars"],
        "built_chars": built["chars"],
        "char_ratio": ratio,
        "distinct_numbers": len(source["numbers"]),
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
    (project.analysis / "beautify_inventory.json").write_text(
        json.dumps({"headings": source["headings"], "chars": source["chars"],
                    "numbers": dict(source["numbers"])}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
