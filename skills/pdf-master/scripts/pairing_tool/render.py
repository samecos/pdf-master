# -*- coding: utf-8 -*-
"""Real-PDF preview rendering in disposable sandboxes on one warm worker thread.

Playwright's synchronous API binds to one thread and one event loop; therefore
every Playwright object lives inside ``RenderWorker``'s single daemon thread.
Each job builds a brand-new temporary project directory, applies the chosen
layers and token overrides, authors deterministic sample sections, runs the
official ``pipeline.render_draft`` (with the worker's warm page injected via
``render_fn``), rasterizes representative pages with PyMuPDF and deletes the
temporary directory before returning. The user's project ``build/``,
``validation/`` and ``content/`` are never touched.
"""

from __future__ import annotations

import copy as copy_module
import hashlib
import io
import json
import os
import queue
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz
from PIL import Image

from pdfm import browser as browser_module, builder, checks_static, pipeline
from pdfm import project as project_module, tokens as tokens_module
from pdfm.errors import PdfmError, fail

import template_tool as template_tool_module

from . import options

MAX_CACHE_ENTRIES = 24
MAX_PENDING_JOBS = 16
PREVIEW_DPI = 96

_STOP = object()

SAMPLE_COPY: dict[str, dict[str, Any]] = {
    "zh": {
        "fallback_title": "文档版式与阅读效果预览",
        "kicker": "排版样张",
        "toc_title": "目录",
        "chapters": [
            ("正文与标题的层次", "连续阅读时的行距", "表格中的数字", "引文与正文的距离", "下一段的起点"),
            ("字体与数字的搭配", "不同字形的辨识度", "小数与单位", "重点句的字重", "中英文混排"),
            ("页面上的阅读顺序", "段落之间的空白", "列标题与数据", "从引文回到正文", "段末的换行"),
            ("长文档的分页效果", "跨页阅读的节奏", "表格的整体位置", "引文前后的留白", "页末的版面"),
        ],
        "intro": (
            "这是一份排版样张，正文和表格只用于对比版式。切换字体或行距后，可以从同一句话开始读，"
            "看看一行能排下多少字，读到行末时能否顺利找到下一行。每章使用相同的示例段落，方便对照不同长度的标题。"
        ),
        "para_a": (
            "先读完这一段，再把视线移回小标题。标题与正文的字号、字重和间距共同决定了阅读的起点。"
            "当一段文字排成多行时，注意每一行的结尾。逗号、句号和引号落在行尾，下一行通常会从完整的词语开始。"
            "如果眼睛总是跳回上一行，可以比较一下更宽松的行距。"
        ),
        "para_b": (
            "再看看相邻的两个段落。它们使用同一套正文字体，中间留出一段空白。把页面缩小到整页可见时，"
            "这段空白会把两组文字分开。回到实际阅读大小，观察“样张”两字的笔画、引号和句末标点是否清晰。"
        ),
        "table_intro": (
            "下表是一组排版示例。沿着同一列从上往下读，比较 1、10 和 100 的位置，再检查小数点是否对齐。"
            "把视线从第一列移到最后一列，看看较长的行名会不会让人跟错行。"
        ),
        "table_headers": ("示例行", "长度（毫米）", "数量（件）"),
        "table_rows": (("短标签", "8.25", "1"), ("中等长度标签", "16.50", "10"), ("较长的中文示例标签", "132.00", "100")),
        "quote_intro": (
            "下面放入一句示例引文。先留意它的左边缘和上下间距，再看正文从哪里接续。"
            "切换风格时，边线、底色和缩进可能同时改变。可以借这句话判断引文在整页中是否醒目。"
        ),
        "quote": "翻过一页，先找到小标题，再顺着它下面的第一行读下去。",
        "after_quote": (
            "这段文字紧接在引文之后。观察第一行是否回到原来的位置，第二行是否仍然容易辨认。"
            "如果需要在两页之间来回查找，可以对照页眉、章名和页码，看看哪一项最先引起注意。"
        ),
        "ending": (
            "最后读一行中英文混排的文字。示例编号 A-108 与 B-209 分别包含字母、短横线和数字，"
            "再加上 PDF、12.50 mm 和 75% 这样的写法，就能比较不同字符的高度与间距。"
            "留意这一段在页面上的位置，尤其是最后几个字是否单独落在下一行。"
        ),
    },
    "en": {
        "fallback_title": "Document Layout and Typography Preview",
        "kicker": "Layout preview",
        "toc_title": "Contents",
        "chapters": [
            ("Headings and Body Text", "Line Spacing", "Numbers in Tables", "Space Around Quotations", "The Next Paragraph"),
            ("Typefaces and Numerals", "Letter Shapes", "Decimals and Units", "Emphasis in a Quotation", "Mixed Characters"),
            ("Reading Order on a Page", "Paragraph Spacing", "Column Headings", "Returning to the Text", "Line Endings"),
            ("Page Breaks in Long Documents", "Reading Across Pages", "Table Placement", "Quotation Margins", "The Foot of the Page"),
        ],
        "intro": (
            "This layout preview uses sample text and figures to compare typefaces and spacing. Read the same sentence "
            "after each change. Notice how many words fit on a line and how easily you can find the start of the next one. "
            "Each chapter repeats this passage under headings of different lengths."
        ),
        "para_a": (
            "Read to the end of this paragraph, then look back at the heading. Its size, weight and distance from the "
            "first line of text all help you find where to start. Follow a few more lines across the page and notice "
            "where the final words fall. If you often lose your place on the way back to the left margin, compare "
            "the same passage with a little more space between lines."
        ),
        "para_b": (
            "Now compare the two adjacent paragraphs. Both use the same body typeface, with a small gap between them. "
            "Zoom out until the whole page fits on screen and look for that gap. Return to reading size and check "
            "whether the quotation marks around “sample” and the punctuation at the end of the sentence remain clear."
        ),
        "table_intro": (
            "The table uses sample values. Follow the column containing 1, 10 and 100, then compare the positions of "
            "the decimal points in the next column. Read across from each label to see how easily you can stay on one row."
        ),
        "table_headers": ("Sample row", "Length (mm)", "Count"),
        "table_rows": (("Short label", "8.25", "1"), ("Medium label", "16.50", "10"), ("A longer sample label", "132.00", "100")),
        "quote_intro": (
            "The next sentence shows how this layout treats a quotation. Notice the left edge of the passage and the "
            "space above and below it. As you switch styles, look for changes in the rules, shading and indentation."
        ),
        "quote": "On a new page, find the first heading and follow the line of text directly beneath it.",
        "after_quote": (
            "This paragraph follows the quotation. Check where the first line starts and how easily you can track "
            "the second line. When moving between pages, compare the running header, chapter title and page number. "
            "Which one catches your eye first?"
        ),
        "ending": (
            "Finish with a few sample identifiers. The codes A-108 and B-209 combine letters, a hyphen and digits. "
            "Compare their height and spacing with PDF, 12.50 mm and 75%. Check how the last sentence fits on the "
            "page and whether a single word ends up on a line of its own."
        ),
    },
}


def sample_copy_for(language: str | None) -> dict[str, Any]:
    """Return localized sample copy for a document language tag."""
    return SAMPLE_COPY["zh"] if str(language or "zh-CN").lower().startswith("zh") else SAMPLE_COPY["en"]


def _remove_tree_with_retry(path: Path) -> None:
    """Remove a temp sandbox; retry briefly for transient Windows file-handle locks."""
    for attempt in range(5):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt == 4:
                try:
                    shutil.rmtree(path, ignore_errors=True)
                except OSError:
                    pass
                return
            time.sleep(0.15 * (attempt + 1))


def _read_text_raw(path: Path) -> str | None:
    """Read UTF-8 text without newline translation; None when missing/unreadable."""
    if not path.is_file():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def context_from_project(
    project: project_module.Project | None,
    *,
    language: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Build render context (language, page format, metadata, theme snapshot, roles).

    The theme snapshot mirrors exactly what ``apply`` starts from (current
    ``theme.json``, ``applied.json``, installed layer CSS/shells, user
    ``overrides.css`` and brand assets) so a sandbox preview matches ``apply``.
    """
    doc = project.document if project is not None else {}
    lang = language or str(doc.get("language") or "zh-CN")
    doc_title = (title or "").strip() or str(doc.get("title") or "").strip() or sample_copy_for(lang)["fallback_title"]
    page_format = project.page_format if project is not None else "A4"
    layer_roots: dict[str, str] = {}
    missing_layers: list[str] = []
    base_theme_json: str | None = None
    base_applied_json: str | None = None
    base_theme_css: dict[str, str] = {}
    base_layout_shells: dict[str, str] = {}
    base_overrides_css: str | None = None
    base_assets: dict[str, Any] | None = None
    asset_files: dict[str, str] = {}
    font_files: dict[str, str] = {}
    has_fonts_dir = False
    existing_roles: dict[str, list[str]] = {"cover": [], "toc": []}
    if project is not None and isinstance(project.data.get("templates"), dict):
        for kind in ("style", "layout", "brand", "deck"):
            info = project.data["templates"].get(kind)
            if isinstance(info, dict) and info.get("root"):
                root = Path(str(info["root"]))
                if root.is_dir():
                    layer_roots[kind] = str(root)
                else:
                    missing_layers.append(kind)
    asset_file_hashes: dict[str, str] = {}
    font_file_hashes: dict[str, str] = {}
    if project is not None:
        theme_json_path = project.theme / "theme.json"
        base_theme_json = _read_text_raw(theme_json_path)
        if theme_json_path.is_file() and base_theme_json is None:
            fail("theme_invalid", "theme/theme.json is not valid UTF-8 text.")
        base_applied_json = _read_text_raw(project.theme / "applied.json")
        for css_name in ("layout.css", "style.css", "brand.css", "deck.css"):
            css_text = _read_text_raw(project.theme / css_name)
            if css_text is not None:
                base_theme_css[css_name] = css_text
        layout_dir = project.theme / "layout"
        if layout_dir.is_dir():
            for shell in sorted(layout_dir.glob("*.html")):
                shell_text = _read_text_raw(shell)
                if shell_text is not None:
                    base_layout_shells[shell.name] = shell_text
        overrides_path = project.theme / "overrides.css"
        base_overrides_css = _read_text_raw(overrides_path)
        if overrides_path.is_file() and base_overrides_css is None:
            fail("pairing_css_unsafe", "theme/overrides.css is not valid UTF-8 text.")
        if isinstance(project.data.get("assets"), dict):
            base_assets = copy_module.deepcopy(project.data["assets"])

        root_resolved = project.root.resolve()
        brand_dir = project.assets / "brand"
        if brand_dir.is_dir():
            for asset in sorted(brand_dir.iterdir()):
                if asset.is_file():
                    asset_files[f"assets/brand/{asset.name}"] = str(asset)
        # Also include any project-local files under assets/ referenced by asset slots
        # (e.g. assets/cover.png); plain strings like alt text never resolve to files.
        for value in _iter_string_values(base_assets):
            if len(value) > 4096 or "\x00" in value:
                continue
            try:
                raw_candidate = Path(os.path.normpath(str(project.root / value)))
                candidate = raw_candidate.resolve()
                rel = candidate.relative_to(root_resolved)
                rel_key = raw_candidate.relative_to(project.root).as_posix()
            except (ValueError, OSError):
                continue
            if rel.parts and rel.parts[0] == "assets" and rel_key.startswith("assets/") and candidate.is_file():
                asset_files[rel_key] = str(candidate)
        for rel_posix, src in sorted(asset_files.items()):
            try:
                asset_file_hashes[rel_posix] = hashlib.sha256(Path(src).read_bytes()).hexdigest()
            except OSError:
                continue

        fonts_dir = project.theme / "fonts"
        has_fonts_dir = fonts_dir.is_dir()
        if has_fonts_dir:
            for f in sorted(fonts_dir.iterdir()):
                if f.is_file():
                    font_files[f.name] = str(f)
                    try:
                        font_file_hashes[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
                    except OSError:
                        continue
        existing_roles = options.scan_existing_roles(project)

    snapshot_material = json.dumps(
        {
            "base_theme_json": base_theme_json,
            "base_applied_json": base_applied_json,
            "base_theme_css": base_theme_css,
            "base_layout_shells": base_layout_shells,
            "base_overrides_css": base_overrides_css,
            "base_assets": base_assets,
            "asset_file_hashes": asset_file_hashes,
            "has_fonts_dir": has_fonts_dir,
            "font_file_hashes": font_file_hashes,
            "existing_roles": existing_roles,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return {
        "title": doc_title,
        "subtitle": str(doc.get("subtitle") or ""),
        "author": str(doc.get("author") or ""),
        "date": str(doc.get("date") or ""),
        "version": str(doc.get("version") or ""),
        "language": lang,
        "page_format": page_format,
        "layer_roots": layer_roots,
        "missing_layers": missing_layers,
        "existing_style_id": _existing_style_id(project),
        "base_theme_json": base_theme_json,
        "base_applied_json": base_applied_json,
        "base_theme_css": base_theme_css,
        "base_layout_shells": base_layout_shells,
        "base_overrides_css": base_overrides_css,
        "assets": base_assets,
        "asset_files": asset_files,
        "font_files": font_files,
        "has_fonts_dir": has_fonts_dir,
        "existing_roles": existing_roles,
        "theme_snapshot_hash": hashlib.sha256(snapshot_material.encode("utf-8")).hexdigest(),
    }


def _iter_string_values(value: Any) -> Any:
    if isinstance(value, str) and value.strip():
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_string_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_string_values(item)


def _existing_style_id(project: project_module.Project | None) -> str | None:
    if project is None or not isinstance(project.data.get("templates"), dict):
        return None
    info = project.data["templates"].get("style")
    if isinstance(info, dict) and info.get("id"):
        return str(info["id"])
    return None


def _frontmatter_md(meta: dict[str, Any], body: str = "") -> str:
    import yaml

    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, default_flow_style=False)
    body_text = ("\n" + body.strip() + "\n") if body.strip() else "\n"
    return f"---\n{dumped}---\n{body_text}"


def write_sample_content(content_dir: Path, choice: dict[str, Any], ctx: dict[str, Any]) -> dict[str, str]:
    """Write deterministic sample sections inside a disposable sandbox."""
    content_dir.mkdir(parents=True, exist_ok=True)
    lang = ctx["language"]
    copy = sample_copy_for(lang)
    files: dict[str, str] = {}

    if choice["cover_page"]:
        meta = {
            "role": "cover",
            "title": ctx["title"],
            "subtitle": ctx.get("subtitle") or "",
            "kicker": copy["kicker"],
        }
        path = content_dir / "00-cover.md"
        path.write_text(_frontmatter_md(meta), encoding="utf-8")
        files["cover"] = path.name

    if choice["toc_page"]:
        meta = {"role": "toc", "title": copy["toc_title"]}
        path = content_dir / "05-toc.md"
        path.write_text(_frontmatter_md(meta), encoding="utf-8")
        files["toc"] = path.name

    for idx, (title, sub1, h3a, sub2, h3b) in enumerate(copy["chapters"], start=1):
        body = (
            f"{copy['intro']}\n\n"
            f"## {sub1}\n\n{copy['para_a']}\n\n{copy['para_b']}\n\n"
            f"### {h3a}\n\n{copy['table_intro']}\n\n"
            f"| {copy['table_headers'][0]} | {copy['table_headers'][1]} | {copy['table_headers'][2]} |\n"
            f"| --- | ---: | ---: |\n"
            + "".join(f"| {r[0]} | {r[1]} | {r[2]} |\n" for r in copy["table_rows"])
            + f"\n## {sub2}\n\n{copy['quote_intro']}\n\n> {copy['quote']}\n\n{copy['after_quote']}\n\n"
            f"### {h3b}\n\n{copy['ending']}\n"
        )
        meta = {"role": "chapter", "title": title}
        path = content_dir / f"{idx * 10}-chapter.md"
        path.write_text(_frontmatter_md(meta, body), encoding="utf-8")
        files[f"chapter{idx}"] = path.name
    return files


@dataclass
class _Job:
    key: str
    choice: dict[str, Any]
    ctx: dict[str, Any]
    include_jpeg: bool = False
    done: threading.Event = field(default_factory=threading.Event)
    result: dict[str, Any] | None = None
    error: BaseException | None = None


class RenderWorker:
    """Single-thread owner of one Playwright context, one browser and one page."""

    def __init__(self, *, max_cache: int = MAX_CACHE_ENTRIES) -> None:
        self._q: queue.Queue[Any] = queue.Queue(maxsize=MAX_PENDING_JOBS)
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name="pdfm-pairing-render", daemon=True)
        self._lock = threading.Lock()
        self._started = False
        self._stop_queued = False
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._inflight: dict[str, _Job] = {}
        self._max_cache = max_cache
        self.browser_label = ""
        self.init_error: str | None = None

    def start(self, timeout: float = 45.0) -> None:
        with self._lock:
            if self._closed.is_set():
                fail("pairing_worker_closed", "Preview render worker is already closed.",
                     hint="Create a new RenderWorker (or restart the pairing server) to render again.")
            if not self._started:
                self._started = True
                self._thread.start()
        if not self._ready.wait(timeout=timeout):
            fail("pairing_render_timeout", "Preview render worker did not initialize in time.",
                 hint="Check Playwright / Chromium installation (pdf_project.py doctor --json).")
        if self.init_error:
            fail("browser_unavailable", f"Preview browser failed to start: {self.init_error}",
                 hint="Install Chrome or Edge, run 'playwright install chromium', or set PDF_MASTER_CHROMIUM.")

    def cached(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._cache.get(key)
            if entry is not None:
                self._cache.move_to_end(key)
            return entry

    def _closed_error(self) -> None:
        fail("pairing_worker_closed", "Preview render worker is already closed.",
             hint="Create a new RenderWorker (or restart the pairing server) to render again.")

    def render(
        self, choice: dict[str, Any], ctx: dict[str, Any], *, include_jpeg: bool = False, timeout: float = 120.0
    ) -> dict[str, Any]:
        """Render a choice (deduplicated and cached by content hash) and return its entry."""
        normalized = options.normalize_choice(choice)
        key = options.choice_hash(normalized, ctx) + (":jpeg" if include_jpeg else "")
        with self._lock:
            if self._closed.is_set():
                self._closed_error()
            need_start = not self._started
        if need_start:
            self.start(timeout=max(0.5, min(45.0, float(timeout))))

        with self._lock:
            if self._closed.is_set():
                self._closed_error()
            entry = self._cache.get(key)
            if entry is not None:
                self._cache.move_to_end(key)
                return entry
            if not self._thread.is_alive():
                fail("pairing_render_failed", "Preview render worker thread stopped unexpectedly.",
                     hint="Restart the pairing server to start a fresh browser.")
            existing_job = self._inflight.get(key)
            if existing_job is None:
                job = _Job(key=key, choice=normalized, ctx=dict(ctx), include_jpeg=include_jpeg)
                self._inflight[key] = job
                try:
                    self._q.put_nowait(job)
                except queue.Full:
                    self._inflight.pop(key, None)
                    err = PdfmError("pairing_queue_full", "Too many preview requests are queued; wait for current renders to finish.")
                    job.error = err
                    job.done.set()
                    raise err
            else:
                job = existing_job

        if not job.done.wait(timeout=timeout):
            fail("pairing_render_timeout", f"Preview render timed out after {timeout:.0f}s.",
                 hint="Close heavy applications and retry; if Chromium is stuck, restart the pairing server.")
        if job.error is not None:
            if isinstance(job.error, PdfmError):
                raise job.error
            fail("pairing_render_failed", f"Preview render failed: {job.error}")
        assert job.result is not None
        return job.result

    def close(self, timeout: float = 10.0) -> None:
        with self._lock:
            self._closed.set()
            started = self._started
            need_stop = not self._stop_queued
            if need_stop:
                self._stop_queued = True
        if not started:
            self._fail_pending_jobs("pairing_worker_closed", "Preview render worker closed before rendering.")
            return
        if need_stop:
            # Fail jobs still queued (never started) immediately so no caller waits on
            # them behind a full queue, then deliver _STOP with guaranteed space.
            self._drain_queued_jobs("pairing_worker_closed", "Preview render worker is closing.")
            try:
                self._q.put(_STOP, timeout=timeout)
            except queue.Full:
                pass
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._fail_pending_jobs("pairing_worker_closed", "Preview render worker closed before completing this render.")

    def _fail_pending_jobs(self, code: str, message: str) -> None:
        with self._lock:
            pending = list(self._inflight.values())
            self._inflight.clear()
        for job in pending:
            if not job.done.is_set():
                job.error = PdfmError(code, message)
                job.done.set()

    def _drain_queued_jobs(self, code: str, message: str) -> None:
        """Fail queued _Job items without blocking; leave _STOP handling to the thread."""
        kept: list[Any] = []
        while True:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            if item is _STOP:
                kept.append(item)
            else:
                with self._lock:
                    self._inflight.pop(item.key, None)
                if not item.done.is_set():
                    item.error = PdfmError(code, message)
                    item.done.set()
            self._q.task_done()
        for item in kept:
            try:
                self._q.put_nowait(item)
            except queue.Full:
                pass

    def _run(self) -> None:
        pw = None
        browser = None
        try:
            try:
                from playwright.sync_api import sync_playwright

                pw = sync_playwright().start()
                errors: list[str] = []
                label = ""
                for spec in browser_module.candidates():
                    try:
                        browser = pw.chromium.launch(headless=True, **spec.launch)
                        label = spec.describe()
                        break
                    except Exception as exc:  # noqa: BLE001 - try next browser candidate
                        errors.append(f"{spec.kind}: {str(exc).splitlines()[0][:120]}")
                if browser is None:
                    self.init_error = "; ".join(errors[:4]) or "no Chromium candidate"
                    self._ready.set()
                    self._drain_failed("browser_unavailable", f"Preview browser failed to start: {self.init_error}")
                    return
                self.browser_label = label
                page = browser.new_page()
                page.emulate_media(media="print")
            except BaseException as exc:
                if not self._ready.is_set():
                    self.init_error = f"{type(exc).__name__}: {exc}"
                    self._ready.set()
                raise
            self._ready.set()

            while True:
                item = self._q.get()
                try:
                    if item is _STOP:
                        self._drain_queued_jobs("pairing_worker_closed", "Preview render worker is closing.")
                        return
                    job: _Job = item
                    try:
                        entry = self._render_one(job.choice, job.ctx, job.include_jpeg, page, label)
                    except BaseException as exc:  # noqa: BLE001 - deliver to waiting caller
                        job.error = exc
                    else:
                        job.result = entry
                        with self._lock:
                            if job.key not in self._cache:
                                self._cache[job.key] = entry
                                while len(self._cache) > self._max_cache:
                                    self._cache.popitem(last=False)
                    finally:
                        with self._lock:
                            self._inflight.pop(job.key, None)
                        job.done.set()
                finally:
                    self._q.task_done()
        finally:
            self._fail_pending_jobs("pairing_worker_closed", "Preview render worker stopped.")
            if browser is not None:
                try:
                    browser.close()
                except Exception:  # noqa: BLE001 - best-effort shutdown
                    pass
            if pw is not None:
                try:
                    pw.stop()
                except Exception:  # noqa: BLE001 - best-effort shutdown
                    pass

    def _drain_failed(self, code: str, message: str) -> None:
        while True:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            except Exception:  # noqa: BLE001
                return
            try:
                if item is not _STOP:
                    item.error = PdfmError(code, message)
                    with self._lock:
                        self._inflight.pop(item.key, None)
                    item.done.set()
            finally:
                self._q.task_done()

    def _render_one(
        self,
        choice: dict[str, Any],
        ctx: dict[str, Any],
        include_jpeg: bool,
        page: Any,
        browser_label: str,
    ) -> dict[str, Any]:
        def render_fn(html_path: Path, out_path: Path, **options_kw: Any) -> dict[str, Any]:
            page.goto(Path(html_path).resolve().as_uri(), wait_until="load")
            page.evaluate("() => document.fonts.ready.then(() => true)")
            pdf_opts: dict[str, Any] = {
                "path": str(out_path),
                "prefer_css_page_size": True,
                "print_background": True,
                "tagged": bool(options_kw.get("tagged", True)),
                "outline": bool(options_kw.get("outline", True)),
            }
            if options_kw.get("page_ranges"):
                pdf_opts["page_ranges"] = options_kw["page_ranges"]
            page.pdf(**pdf_opts)
            return {"browser": browser_label, "user_agent": "", "options": pdf_opts}

        started = time.perf_counter()
        tmp_root = Path(tempfile.mkdtemp(prefix="pdfm-pairing-sbx-"))
        try:
            return self._build_and_render_sandbox(tmp_root, choice, ctx, include_jpeg, render_fn, started)
        finally:
            _remove_tree_with_retry(tmp_root)

    def _build_and_render_sandbox(
        self,
        tmp_root: Path,
        choice: dict[str, Any],
        ctx: dict[str, Any],
        include_jpeg: bool,
        render_fn: Any,
        started: float,
    ) -> dict[str, Any]:
        c = options.normalize_choice(choice)
        sbx_root = tmp_root / "sandbox"
        data = project_module.default_project_data("pairing-preview", "quick", ctx["page_format"])
        data["document"].update({
            "title": ctx["title"],
            "subtitle": ctx.get("subtitle") or "",
            "author": ctx.get("author") or "",
            "date": ctx.get("date") or "",
            "version": ctx.get("version") or "",
            "language": ctx["language"],
        })
        if isinstance(ctx.get("assets"), dict):
            data["assets"] = copy_module.deepcopy(ctx["assets"])
        sandbox = project_module.Project(root=sbx_root, data=data)
        sandbox.ensure_dirs()
        sandbox.save()

        if ctx.get("base_theme_json") is not None:
            (sandbox.theme / "theme.json").write_text(
                ctx["base_theme_json"], encoding="utf-8", newline=""
            )
        else:
            tokens_module.save(sandbox.theme, tokens_module.default_tokens())
        if ctx.get("base_applied_json") is not None:
            (sandbox.theme / "applied.json").write_text(
                ctx["base_applied_json"], encoding="utf-8", newline=""
            )
        for css_name, css_body in (ctx.get("base_theme_css") or {}).items():
            if Path(css_name).name == css_name:
                (sandbox.theme / css_name).write_text(css_body, encoding="utf-8", newline="")
        for shell_name, shell_body in (ctx.get("base_layout_shells") or {}).items():
            if Path(shell_name).name == shell_name:
                layout_target = sandbox.theme / "layout"
                layout_target.mkdir(parents=True, exist_ok=True)
                (layout_target / shell_name).write_text(shell_body, encoding="utf-8", newline="")
        if ctx.get("has_fonts_dir"):
            (sandbox.theme / "fonts").mkdir(parents=True, exist_ok=True)
        for font_name, font_src in (ctx.get("font_files") or {}).items():
            if Path(font_name).name == font_name and Path(font_src).is_file():
                font_target = sandbox.theme / "fonts"
                font_target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(font_src, font_target / font_name)
        sbx_resolved = sbx_root.resolve()
        for rel_posix, src in (ctx.get("asset_files") or {}).items():
            try:
                target = (sbx_root / rel_posix).resolve()
                src_path = Path(src)
            except (ValueError, OSError):
                continue
            if not target.is_relative_to(sbx_resolved) or not rel_posix.startswith("assets/") or not src_path.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, target)

        applied_notes: list[str] = []
        if c["style"] != options.STYLE_CURRENT:
            # Same single-layer call as apply_choice: apply_layers replays retained
            # layers from sandbox applied.json in PRECEDENCE order.
            style_root = Path(options.resolve_style_entry(c["style"])["root"])
            layer_result = template_tool_module.apply_layers(sandbox, {"style": style_root}, with_skeleton=False)
            applied_notes = list(layer_result.get("active") or ["style"])
        else:
            base_layers: list[str] = []
            if ctx.get("base_applied_json"):
                try:
                    parsed_applied = json.loads(ctx["base_applied_json"])
                    base_layers = [k for k in ("style", "deck", "brand", "layout") if k in (parsed_applied.get("layers") or {})]
                except (ValueError, AttributeError):
                    base_layers = []
            applied_notes = base_layers or sorted(ctx.get("layer_roots") or {})

        resolved_style = options.resolve_style_entry(c["style"])
        if c["style"] == options.STYLE_CURRENT and ctx.get("existing_style_id"):
            resolved_style = {**resolved_style, "current_style_id": ctx["existing_style_id"]}

        token_changes = options.apply_tokens_to_theme(sandbox.theme, c)
        css_text, css_changed = options.merge_managed_css(ctx.get("base_overrides_css"), c)
        if css_text is not None:
            (sandbox.theme / "overrides.css").write_text(css_text, encoding="utf-8", newline="")
        css_rules = options.css_rules_for(c)

        write_sample_content(sandbox.content, c, ctx)
        render_result = pipeline.render_draft(sandbox, render_fn=render_fn)
        manifest = builder.load_manifest(sandbox)
        static_issues = checks_static.run(sandbox, manifest)
        static_errors = [i for i in static_issues if i.get("severity") == "error"]
        static_warnings = [i for i in static_issues if i.get("severity") != "error"]

        page_map = render_result["page_map"]
        labels = render_result["labels"]
        sections = manifest["sections"]

        def first_page_for_role(role: str, occurrence: int = 0) -> int | None:
            matches = [s for s in sections if s.get("role") == role and s.get("id") in page_map]
            if len(matches) > occurrence:
                return int(page_map[matches[occurrence]["id"]]) - 1
            return None

        targets: dict[str, int | None] = {}
        if c["cover_page"]:
            targets["cover"] = first_page_for_role("cover")
        if c["toc_page"]:
            targets["toc"] = first_page_for_role("toc")
        targets["chapter1"] = first_page_for_role("chapter", 0)
        targets["chapter2"] = first_page_for_role("chapter", 1)

        images: dict[str, bytes] = {}
        jpegs: dict[str, str] = {}
        type3_families: set[str] = set()
        embedded_families: set[str] = set()
        unembedded_count = 0
        type3_occurrences = 0
        with fitz.open(sandbox.draft_pdf) as doc:
            for key, pidx in targets.items():
                if pidx is None or not (0 <= pidx < doc.page_count):
                    continue
                pix = doc[pidx].get_pixmap(dpi=PREVIEW_DPI)
                png_bytes = pix.tobytes("png")
                images[key] = png_bytes
                if include_jpeg:
                    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
                    target_w = 480
                    im = im.resize((target_w, max(1, round(im.height * target_w / im.width))), Image.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=80)
                    import base64

                    jpegs[key] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            for page_obj in doc:
                for font in page_obj.get_fonts(full=True):
                    ext, ftype, basefont = font[1], font[2], font[3]
                    clean_name = str(basefont or "").split("+", 1)[-1]
                    if ftype == "Type3":
                        type3_families.add(clean_name or "Type3")
                        type3_occurrences += 1
                    elif ext == "n/a":
                        unembedded_count += 1
                    elif clean_name:
                        embedded_families.add(clean_name)

        selected_pages = {k: int(v) + 1 for k, v in targets.items() if v is not None}
        printed_labels = {k: str(labels[v]) if 0 <= v < len(labels) else "" for k, v in targets.items() if v is not None}
        effective_tokens = tokens_module.load(sandbox.theme)
        body_font = effective_tokens["typography"]["body"]["family"]
        head_font = effective_tokens["typography"]["heading"]["family"]

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return {
            "config_hash": options.choice_hash(c, ctx),
            "choice": c,
            "style": resolved_style,
            "applied_layer_kinds": applied_notes,
            "missing_layers": list(ctx.get("missing_layers") or []),
            "token_changes": token_changes,
            "css_rules": css_rules,
            "css_changed": css_changed,
            "content_plan": options.content_plan_for(None, c, existing=ctx.get("existing_roles")),
            "images": images,
            "jpegs": jpegs,
            "meta": {
                "pages": render_result["pages"],
                "attempts": render_result["attempts"],
                "outline_entries": len(render_result.get("outline") or []),
                "selected_pages": selected_pages,
                "printed_labels": printed_labels,
                "fonts": {
                    "type3_count": type3_occurrences,
                    "type3_families": sorted(type3_families),
                    "unembedded_count": unembedded_count,
                    "families": sorted(embedded_families),
                },
                "effective_fonts": {"body": body_font, "heading": head_font},
                "body_size_pt": effective_tokens["typography"]["body"]["size"],
                "line_height": effective_tokens["typography"]["body"]["line_height"],
                "numbering_chapter": effective_tokens["numbering"]["chapter"],
                "toc_depth": effective_tokens["toc"]["depth"],
                "accent": effective_tokens["color"]["accent"],
                "static": {
                    "errors": len(static_errors),
                    "warnings": len(static_warnings),
                    "codes": sorted({str(i.get("code")) for i in static_issues}),
                },
                "timings_ms": elapsed_ms,
            },
        }


def summary_receipt(entry: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe preview receipt without raw image bytes."""
    images = {key: True for key in entry["images"]}
    return {
        "ok": True,
        "schema": options.SCHEMA,
        "config_hash": entry["config_hash"],
        "choice": entry["choice"],
        "style": entry["style"],
        "token_changes": entry["token_changes"],
        "css_rules": entry["css_rules"],
        "content_plan": entry["content_plan"],
        "images": images,
        "meta": entry["meta"],
    }
