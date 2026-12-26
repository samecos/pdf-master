# -*- coding: utf-8 -*-
"""Measure where raster figures landed on the rendered PDF.

The builder records which asset each figure placement uses; this module finds
the matching image placement on the rendered pages so the preview can show a
figure's page and bounds. Candidates are restricted to the pages of the
figure's own section, matched by pixel size and, when several placements share
that size, by the digest of the embedded image bytes. Nothing is guessed across
sections, and a figure that cannot be matched keeps no geometry.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import figures

ASPECT_TOLERANCE = 0.005


def _in_section(page: int, section_pages: dict[str, tuple[int, int]] | None, section: str | None) -> bool:
    if not section_pages or not section:
        return True
    span = section_pages.get(section)
    if not span:
        return True
    start, end = span
    return start <= page <= max(start, end)


def measure_figures(pdf_path: Path, figure_records: list[dict[str, Any]], project: Any,
                    section_pages: dict[str, tuple[int, int]] | None = None) -> list[dict[str, Any]]:
    """Return ``{"id", "page", "bounds"}`` for every raster figure found on the PDF.

    ``bounds`` is ``[x, y, width, height]`` in PDF points from the page's
    top-left corner. Figures without a raster placement (inline SVG) are not
    measured.
    """
    import fitz

    wanted = [item for item in figure_records
              if isinstance(item, dict) and item.get("kind") == "image" and item.get("asset")]
    if not wanted or not pdf_path.is_file():
        return []
    placements: list[dict[str, Any]] = []
    measured: list[dict[str, Any]] = []
    with fitz.open(pdf_path) as doc:
        for number, page in enumerate(doc, start=1):
            for info in page.get_image_info(xrefs=True):
                x0, y0, x1, y1 = (float(value) for value in info["bbox"])
                placements.append({
                    "page": number,
                    "bbox": [round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)],
                    "xref": info.get("xref"),
                    "size": (int(info.get("width") or 0), int(info.get("height") or 0)),
                    "used": False,
                })

        def embedded_digest(index: int) -> str | None:
            xref = placements[index]["xref"]
            if xref is None:
                return None
            try:
                data = doc.extract_image(int(xref))["image"]
            except Exception:  # noqa: BLE001 - unsupported or masked image
                return None
            return hashlib.sha256(data).hexdigest()

        for item in wanted:
            target = figures.safe_project_path(project, str(item["asset"]))
            width, height = figures.image_dimensions(target) if target is not None else (None, None)
            if not width or not height:
                continue
            binding = item.get("binding") if isinstance(item.get("binding"), dict) else {}
            box_aspect: float | None = None
            if binding.get("fit") == "cover":
                pair = figures.parse_aspect(binding.get("aspect"))
                box_aspect = pair[0] / pair[1] if pair else None
            pool = [index for index, placement in enumerate(placements)
                    if not placement["used"] and _in_section(placement["page"], section_pages, item.get("section"))]
            exact = [index for index in pool if placements[index]["size"] == (width, height)]
            if len(exact) > 1 and target is not None and target.is_file():
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                same_bytes = [index for index in exact if embedded_digest(index) == digest]
                if same_bytes:
                    exact = same_bytes
            if exact:
                chosen = exact[0]
            else:
                # A cropped cover placement embeds only the visible window, so its
                # pixel size differs from the asset; its ratio is the crop box.
                ratios = [value for value in (box_aspect, width / height) if value]
                close = [index for index in pool
                         if placements[index]["size"][1] and any(
                             abs(placements[index]["size"][0] / placements[index]["size"][1] - ratio) <= ASPECT_TOLERANCE
                             for ratio in ratios)]
                if not close:
                    continue
                chosen = close[0]
            placements[chosen]["used"] = True
            measured.append({"id": item["id"], "page": placements[chosen]["page"],
                             "bounds": placements[chosen]["bbox"]})
    return measured


def record_geometry(project: Any, manifest: dict[str, Any], measurements: list[dict[str, Any]]) -> dict[str, Any]:
    """Store the measured geometry and mirror it into the build manifest of the same HTML."""
    digest = str((manifest.get("build") or {}).get("html_sha256") or "")
    receipt = figures.attach_geometry(project, measurements, digest)
    path = project.manifest_path
    if not digest or not path.is_file():
        return receipt
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return receipt
    if (data.get("build") or {}).get("html_sha256") != digest or not isinstance(data.get("figures"), list):
        return receipt
    by_id = {item["id"]: item for item in measurements if isinstance(item, dict) and item.get("id")}
    for entry in data["figures"]:
        found = by_id.get(entry.get("id")) if isinstance(entry, dict) else None
        if found:
            entry["page"] = found.get("page")
            entry["bounds"] = found.get("bounds")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt
