# -*- coding: utf-8 -*-
"""The closed component vocabulary.

Content may only use elements, classes and data attributes registered in
``data/vocabulary.json``. Anything else is an error: the vocabulary is what
lets the theme own appearance, the checker own correctness and the human own
the result without reading arbitrary markup.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any, Iterable

import lxml.html

from .paths import DATA_DIR

BUILDER_ATTRS = ("data-pdfm-gen", "data-pdfm-heading", "data-pdfm-section", "data-pdfm-toc", "data-pdfm-probe",
                 "data-pdfm-page", "data-pdfm-figure", "data-pdfm-figure-revision", "data-pdfm-figure-locked",
                 "data-pdfm-figure-fit", "data-pdfm-figure-focus")
SVG_FORBIDDEN_CHILD_TAGS = frozenset({"script", "style", "foreignobject", "image", "iframe", "set", "animate", "animatetransform", "animatemotion", "mpath", "discard"})
SVG_CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)([^)'\"]*)\1\s*\)", re.I)


@lru_cache(maxsize=1)
def load_vocabulary() -> dict[str, Any]:
    """Load the machine-readable vocabulary."""
    return json.loads((DATA_DIR / "vocabulary.json").read_text(encoding="utf-8"))


def issue(code: str, message: str, selector: str = "", hint: str | None = None,
          section: str | None = None) -> dict[str, Any]:
    """Build one checker issue record."""
    record: dict[str, Any] = {"code": code, "severity": "error", "message": message}
    if selector:
        record["selector"] = selector
    if section:
        record["section"] = section
    if hint:
        record["hint"] = hint
    return record


def _path_of(element: lxml.html.HtmlElement) -> str:
    parts: list[str] = []
    node = element
    while node is not None and isinstance(node.tag, str):
        parent = node.getparent()
        if parent is None:
            break
        same = [c for c in parent if c.tag == node.tag]
        index = same.index(node) + 1
        parts.append(f"{node.tag}:nth-of-type({index})")
        node = parent
    return " > ".join(reversed(parts))


def _class_tokens(element: lxml.html.HtmlElement) -> list[str]:
    return [c for c in (element.get("class") or "").split() if c]


def _allowed_data_values(vocab: dict[str, Any], tag: str, classes: list[str], attr: str) -> list[str] | None:
    for key, values in vocab["data_values"].items():
        selector, _, name = key.partition("[")
        if name.rstrip("]") != attr:
            continue
        tag_name, _, class_name = selector.partition(".")
        if tag_name != tag:
            continue
        if class_name and class_name not in classes:
            continue
        return [str(v) for v in values]
    return None


def validate_elements(
    elements: Iterable[lxml.html.HtmlElement],
    section: str | None = None,
) -> list[dict[str, Any]]:
    """Validate a sequence of content elements against the vocabulary."""
    vocab = load_vocabulary()
    forbidden_elements = set(vocab["forbidden_elements"])
    forbidden_attrs = set(vocab["forbidden_attrs"])
    global_attrs = set(vocab["global_attrs"])
    utility = set(vocab["utility_classes"])
    reserved_prefix = vocab["reserved_id_prefix"]
    issues: list[dict[str, Any]] = []

    svg_roots = [e for e in elements if isinstance(e.tag, str) and e.tag == "svg"]
    inside_svg = {id(node) for root in svg_roots for node in root.iter() if node is not root}

    for element in elements:
        tag = element.tag
        if not isinstance(tag, str):
            continue  # comment or processing instruction
        if id(element) in inside_svg:
            continue  # SVG internals are checked from the <svg> root only
        selector = _path_of(element)
        if tag in forbidden_elements:
            issues.append(issue("forbidden_element", f"<{tag}> is not allowed in content.", selector, section=section))
            continue
        if any(element.get(a) is not None for a in BUILDER_ATTRS):
            continue  # builder-owned element
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            issues.append(issue("heading_in_component",
                                "Headings are not allowed inside components; use Markdown '##'/'###'.",
                                selector, section=section))
            continue

        spec = vocab["elements"].get(tag)
        if spec is None:
            issues.append(issue("unknown_element", f"<{tag}> is not in the component vocabulary.", selector,
                                hint="Run pdf_project.py components --json for the allowed elements.",
                                section=section))
            continue

        classes = _class_tokens(element)
        allowed_classes = set(spec.get("classes", [])) | utility
        for token in classes:
            if token not in allowed_classes:
                issues.append(issue("unknown_class", f"Class '{token}' is not allowed on <{tag}>.", selector,
                                    hint=f"Allowed on <{tag}>: {', '.join(sorted(spec.get('classes', []))) or '(none)'}; "
                                         f"utilities: {', '.join(sorted(utility))}.",
                                    section=section))

        allowed_attrs = global_attrs | set(spec.get("attrs", []))
        for attr, value in element.attrib.items():
            if attr.startswith("on"):
                issues.append(issue("event_attribute", f"Event attribute '{attr}' is not allowed.", selector,
                                    section=section))
                continue
            if attr == "style":
                issues.append(issue("inline_style", "Inline style is not allowed; appearance belongs to the theme.",
                                    selector, hint="Use a registered class or data attribute instead.", section=section))
                continue
            if attr.startswith("data-"):
                if attr in BUILDER_ATTRS:
                    issues.append(issue("reserved_attribute", f"'{attr}' is reserved for the builder.", selector,
                                        section=section))
                    continue
                if attr in spec.get("attrs", []):
                    continue  # free-form data attribute declared for this element
                allowed_values = _allowed_data_values(vocab, tag, classes, attr)
                if allowed_values is None:
                    issues.append(issue("unknown_data_attribute", f"Data attribute '{attr}' is not allowed on <{tag}>.",
                                        selector, section=section))
                elif str(value) not in allowed_values:
                    issues.append(issue("invalid_data_value",
                                        f"{attr}='{value}' is not allowed; use one of {', '.join(allowed_values)}.",
                                        selector, section=section))
                continue
            if attr in forbidden_attrs and attr not in spec.get("attrs", []):
                issues.append(issue("forbidden_attribute", f"Attribute '{attr}' is not allowed on <{tag}>.", selector,
                                    section=section))
                continue
            if attr not in allowed_attrs:
                issues.append(issue("unknown_attribute", f"Attribute '{attr}' is not allowed on <{tag}>.", selector,
                                    section=section))
            if attr == "id" and value.startswith(reserved_prefix):
                issues.append(issue("reserved_id", f"Ids starting with '{reserved_prefix}' are reserved.", selector,
                                    section=section))

        for required in spec.get("required", []):
            if not (element.get(required) or "").strip():
                issues.append(issue("missing_required_attribute", f"<{tag}> requires a non-empty '{required}'.",
                                    selector, section=section))
        if tag == "a" and not (element.get("href") or "").strip():
            issues.append(issue("missing_href", "<a> requires an href.", selector, section=section))
        if tag == "svg":
            if element.get("role") != "img" or not (element.get("aria-label") or "").strip():
                issues.append(issue("svg_not_accessible",
                                    "Inline <svg> requires role=\"img\" and a non-empty aria-label.", selector,
                                    section=section))
            _validate_svg_descendants(element, selector, section, issues)
    return issues


def _validate_svg_descendants(svg_root: lxml.html.HtmlElement, selector: str,
                              section: str | None, issues: list[dict[str, Any]]) -> None:
    """Check SVG descendants without applying the HTML tag/attribute whitelist.

    lxml.html lowercases SVG tag and attribute names (foreignObject -> foreignobject,
    xlink:href stays 'xlink:href'). Presentation attributes such as fill, stroke,
    font-size and d remain unrestricted; only executable, styling, embedding and
    external-reference vectors are rejected.
    """
    for child in svg_root.iter():
        if not isinstance(child.tag, str) or child is svg_root:
            continue
        child_tag = child.tag.rsplit("}", 1)[-1].lower()
        if child_tag in SVG_FORBIDDEN_CHILD_TAGS:
            issues.append(issue("forbidden_svg_child", f"<{child_tag}> is not allowed inside inline SVG.",
                                selector, hint="Use shapes and <text> only; no script, style, foreignObject, image or iframe.",
                                section=section))
            continue
        for attr, value in child.attrib.items():
            attr_low = attr.lower()
            local_attr = attr_low.rsplit("}", 1)[-1]
            bare_attr = local_attr.rsplit(":", 1)[-1]
            if attr_low.startswith("on") or bare_attr.startswith("on"):
                issues.append(issue("event_attribute", f"Event attribute '{attr}' is not allowed on <{child_tag}> inside SVG.",
                                    selector, section=section))
                continue
            if bare_attr == "style":
                issues.append(issue("inline_style",
                                    f"Attribute 'style' is not allowed on <{child_tag}> inside SVG; use presentation attributes.",
                                    selector, hint="Use fill, stroke, stroke-width and other presentation attributes.",
                                    section=section))
                continue
            if bare_attr == "href" or attr_low == "xlink:href":
                ref = str(value or "").strip()
                if ref and not ref.startswith("#"):
                    issues.append(issue("svg_external_reference",
                                        "Inline SVG may only reference local '#id' targets.",
                                        selector, section=section))
                continue
            if attr_low == "xml:base":
                issues.append(issue("svg_external_reference",
                                    "xml:base is not allowed inside inline SVG.",
                                    selector, section=section))
                continue
            text = str(value or "")
            if "url(" in text.lower():
                for match in SVG_CSS_URL_RE.finditer(text):
                    target = match.group(2).strip()
                    if target and not target.startswith("#"):
                        issues.append(issue("svg_external_reference",
                                            "Inline SVG url(...) references must point to local '#id' targets.",
                                            selector, section=section))
                        break


def validate_html(html: str, section: str | None = None) -> list[dict[str, Any]]:
    """Validate an HTML fragment (one section body)."""
    from .markdown import parse_fragment

    container = parse_fragment(html)
    return validate_elements(list(container.iter()), section)
