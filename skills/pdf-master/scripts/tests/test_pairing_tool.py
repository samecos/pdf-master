# -*- coding: utf-8 -*-
"""Tests for pairing_tool (Phase 1 core + Phase 2 lifecycle/auto-wake).

Pure logic and HTTP guard tests never launch a browser. Rendering tests share a
single RenderWorker (one warm Chromium page across jobs). CLI tests spawn real
subprocesses from a neutral cwd (tempdir) so entry-point ``sys.path`` setup and
exit codes are exercised exactly as a harness sees them.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import importlib.util
import io
import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from pdfm import browser as browser_module, project as project_module, tokens as tokens_module  # noqa: E402
from pdfm.errors import PdfmError  # noqa: E402

from pairing_tool import apply as apply_module  # noqa: E402
from pairing_tool import options  # noqa: E402
from pairing_tool import page as page_module  # noqa: E402
from pairing_tool import render as render_module  # noqa: E402
from pairing_tool import server as server_module  # noqa: E402

ENTRY_SCRIPT = SCRIPTS / "pairing_tool.py"
INIT_SCRIPT = SCRIPTS / "pdf_project.py"


def run_cli(script: Path, *args: Any, timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(script), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tempfile.gettempdir(), timeout=timeout,
    )


def http_raw(
    port: int,
    method: str,
    path: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        hdrs = dict(headers or {})
        payload: bytes | None = None
        if body is not None:
            payload = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        if method == "POST":
            hdrs.setdefault("Host", f"127.0.0.1:{port}")
            hdrs.setdefault("Origin", f"http://127.0.0.1:{port}")
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
    finally:
        conn.close()


def http_json(
    port: int, method: str, path: str, body: Any = None,
    headers: dict[str, str] | None = None, timeout: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    status, _hdrs, data = http_raw(port, method, path, body=body, headers=headers, timeout=timeout)
    parsed = json.loads(data.decode("utf-8")) if data else {}
    return status, parsed


def fake_jpeg_data_uri() -> str:
    # Smallest valid JFIF header enough for non-empty string tests (browser tests use real pixels).
    return "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAGf/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABBQJ//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAwEBPwF//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAgEBPwF//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAGPwJ//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPyF//9oADAMBAAIAAwAAABAf/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAwEBPxB//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAgEBPxB//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxB//9k="


def fake_entry_for(choice: dict[str, Any], ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    c = options.normalize_choice(choice)
    ch = options.choice_hash(c, ctx or {})
    return {
        "config_hash": ch,
        "choice": c,
        "style": options.resolve_style_entry(c["style"]),
        "token_changes": [],
        "css_rules": options.css_rules_for(c),
        "content_plan": options.content_plan_for(None, c),
        "images": {"cover": b"\x89PNG\r\n\x1a\nFAKE"} if c["cover_page"] else {},
        "jpegs": {},
        "meta": {
            "pages": 8, "attempts": 1, "outline_entries": 4,
            "selected_pages": {"cover": 1}, "printed_labels": {"cover": ""},
            "fonts": {"type3_count": 0, "type3_families": [], "unembedded_count": 0, "families": ["Fake-Regular"]},
            "static": {"errors": 0, "warnings": 0, "codes": []},
        },
    }


class DummyWorker:
    """Records render calls and returns a fake entry without launching a browser."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def render(self, choice: dict[str, Any], ctx: dict[str, Any], *, include_jpeg: bool = False) -> dict[str, Any]:
        self.calls.append(dict(choice))
        return fake_entry_for(choice, ctx)

    def close(self, timeout: float = 10.0) -> None:
        self.closed = True


def load_cli_module() -> Any:
    spec = importlib.util.spec_from_file_location("pairing_cli_under_test", ENTRY_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeWorker(render_module.RenderWorker):
    """Browser-free RenderWorker subclass exercising real queue/close/render logic."""

    def __init__(self, delay: float = 0.05, gate: threading.Event | None = None) -> None:
        super().__init__()
        self._delay = delay
        self._gate = gate

    def _run(self) -> None:
        self._ready.set()
        try:
            while True:
                item = self._q.get()
                try:
                    if item is render_module._STOP:
                        self._drain_queued_jobs("pairing_worker_closed", "worker closed")
                        return
                    job: render_module._Job = item
                    try:
                        if self._gate is not None:
                            self._gate.wait(5.0)
                        elif self._delay:
                            time.sleep(self._delay)
                        if self._closed.is_set():
                            job.error = PdfmError("pairing_worker_closed", "worker closed")
                        else:
                            job.result = fake_entry_for(job.choice, job.ctx)
                    except BaseException as exc:  # noqa: BLE001
                        job.error = exc
                    finally:
                        with self._lock:
                            self._inflight.pop(job.key, None)
                        job.done.set()
                finally:
                    self._q.task_done()
        finally:
            self._fail_pending_jobs("pairing_worker_closed", "worker stopped")


# ---------------------------------------------------------------------------
# 1. Pure option / token / CSS / selection-code logic
# ---------------------------------------------------------------------------

class PairingOptionsTests(unittest.TestCase):
    def test_defaults_and_partial_merge(self) -> None:
        self.assertEqual(options.normalize_choice({}), options.DEFAULT_CHOICE)
        merged = options.normalize_choice({"style": "academic", "toc_depth": 3})
        self.assertEqual(merged["style"], "academic")
        self.assertEqual(merged["toc_depth"], 3)
        self.assertEqual(merged["font"], "preset")

    def test_unknown_fields_and_non_objects_rejected(self) -> None:
        for bad in ({"path": "/tmp/x"}, {"root": "C:/evil"}, {"style_root": "/x"}, {"color": "#fff"}, {"margin": 10}):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice(bad)
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")
            self.assertEqual(cm.exception.details.get("reason"), "unknown_field")
        for bad in (None, [], "style=swiss-minimal", 42):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice(bad)
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")

    def test_strict_types_and_enums(self) -> None:
        for bad_depth in (0, 4, -1, True, False, "2", 2.0, None):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice({"toc_depth": bad_depth})
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")
        for bad_bool in (0, 1, "true", "false", None, []):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice({"bookmarks": bad_bool})
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")
        for bad_style in ("../swiss-minimal", "C:/themes/x", "my-custom", "", "SWISS-MINIMAL"):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice({"style": bad_style})
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")
        for field, bad in (("font", "comic-sans"), ("density", "tight"), ("accent", "#ff0000"), ("cover_size", "huge"), ("cover_wrap", "narrow")):
            with self.assertRaises(PdfmError) as cm:
                options.normalize_choice({field: bad})
            self.assertEqual(cm.exception.code, "pairing_choice_invalid")

    def test_style_resolution_uses_builtin_index_roots(self) -> None:
        entries = options.builtin_style_entries()
        self.assertEqual({e["id"] for e in entries}, set(options.style_catalog_ids()))
        self.assertEqual(len(entries), 6)
        for e in entries:
            self.assertTrue(Path(e["root"]).is_dir(), e["root"])
            self.assertEqual(options.resolve_style_entry(e["id"])["root"], e["root"])
        cur = options.resolve_style_entry("current")
        self.assertIsNone(cur["root"])
        with self.assertRaises(PdfmError) as cm:
            options.resolve_style_entry("not-a-style")
        self.assertEqual(cm.exception.code, "pairing_style_unknown")

    def test_bundles(self) -> None:
        self.assertEqual(len(options.BUNDLES), 6)
        for pid in options.BUNDLES:
            choice = options.bundle_choice(pid)
            self.assertEqual(options.normalize_choice(choice), choice)
            self.assertIn(choice["style"], options.style_catalog_ids())
        for sid in options.style_catalog_ids():
            self.assertEqual(options.bundle_for_style(sid)["style"], sid)
        with self.assertRaises(PdfmError) as cm:
            options.bundle_choice("nope")
        self.assertEqual(cm.exception.code, "pairing_profile_unknown")
        with self.assertRaises(PdfmError) as cm:
            options.bundle_for_style("nope")
        self.assertEqual(cm.exception.code, "pairing_style_unknown")

    def test_bookmarks_toggle_restores_default_exclusions(self) -> None:
        default_excl = list(tokens_module.default_tokens()["outline"]["exclude_roles"])
        off = options.token_overrides_for({"bookmarks": False})
        self.assertEqual(off["outline"]["exclude_roles"], list(options.ALL_ROLES))
        on = options.token_overrides_for({"bookmarks": True})
        self.assertEqual(on["outline"]["exclude_roles"], default_excl)
        self.assertNotIn("toc", options.token_overrides_for({"toc_page": False}))
        self.assertEqual(options.token_overrides_for({"toc_page": True, "toc_depth": 3})["toc"], {"depth": 3})

    def test_toc_depth_zero_never_written_for_toc_absent(self) -> None:
        parsed = options.parse_code(_code_with_field("toc", "0"))
        self.assertFalse(parsed["choice"]["toc_page"])
        self.assertNotIn("toc", options.token_overrides_for(parsed["choice"]))

    def test_accent_contrast_preflight_blocks_write(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            theme_dir = Path(td)
            base = tokens_module.default_tokens()
            # Valid dark-green surface (white ink/accent pass tokens.save's own checks)...
            base["color"]["surface"] = "#0b6e55"
            base["color"]["ink"] = "#ffffff"
            base["color"]["accent"] = "#ffffff"
            base["color"]["on_accent"] = "#1c1e21"
            base["color"]["link"] = "#ffffff"
            base["running"]["color"] = "#ffffff"
            tokens_module.save(theme_dir, base)
            before_bytes = (theme_dir / "theme.json").read_bytes()
            # ...collides with the preset "green" accent (#0b6e55 on #0b6e55 = 1.0:1).
            with self.assertRaises(PdfmError) as cm:
                options.apply_tokens_to_theme(theme_dir, {"accent": "green"})
            self.assertEqual(cm.exception.code, "pairing_accent_contrast")
            self.assertEqual((theme_dir / "theme.json").read_bytes(), before_bytes)
            # Normal surfaces pass and persist overrides.
            tokens_module.save(theme_dir, tokens_module.default_tokens())
            changes = options.apply_tokens_to_theme(theme_dir, {"accent": "green"})
            self.assertTrue(any(c["path"] == "color.accent" for c in changes))
            loaded = tokens_module.load(theme_dir)
            self.assertEqual(loaded["color"]["accent"], "#0b6e55")
            ratio = tokens_module.contrast_ratio(loaded["color"]["on_accent"], loaded["color"]["accent"])
            self.assertGreaterEqual(ratio, 4.5)

    def test_choice_hash_tracks_context_layers(self) -> None:
        c = options.bundle_choice("report")
        h1 = options.choice_hash(c, {"title": "T", "language": "zh-CN", "layer_roots": {"layout": "L1"}})
        h2 = options.choice_hash(c, {"title": "T", "language": "zh-CN", "layer_roots": {"layout": "L2"}})
        self.assertNotEqual(h1, h2)
        h3 = options.choice_hash(c, {"title": "T", "language": "zh-CN", "layer_roots": {"layout": "L1"}, "missing_layers": []})
        self.assertEqual(h1, h3)
        self.assertNotEqual(h1, options.choice_hash(c, {"title": "Other", "language": "zh-CN", "layer_roots": {"layout": "L1"}}))

    def test_managed_css_preserves_user_css_and_markers(self) -> None:
        user = "/* user css */\n.section .custom { margin-top: 2mm; }\n"
        wide = {"cover_wrap": "wide"}
        preset = {"cover_wrap": "preset"}
        text1, changed1 = options.merge_managed_css(user, wide)
        self.assertTrue(changed1)
        assert text1 is not None
        self.assertIn(user.strip(), text1)
        self.assertEqual(text1.count(options.PAIRING_CSS_BEGIN), 1)
        self.assertIn("max-width: none", text1)
        # Idempotent re-apply of the same choice -> identical text and changed=False.
        text2, changed2 = options.merge_managed_css(text1, wide)
        self.assertEqual(text1, text2)
        self.assertFalse(changed2)
        # Clearing pairing rules removes only the managed block and restores user text.
        text3, changed3 = options.merge_managed_css(text1, preset)
        self.assertTrue(changed3)
        self.assertEqual(text3, user)
        self.assertNotIn(options.PAIRING_CSS_BEGIN, text3 or "")
        # Empty result when neither existing nor rules -> None (do not create file).
        self.assertEqual(options.merge_managed_css(None, preset), (None, False))
        self.assertEqual(options.merge_managed_css("", preset), (None, False))
        # Unmatched, duplicate, nested or non-standalone markers fail loudly.
        b, e = options.PAIRING_CSS_BEGIN, options.PAIRING_CSS_END
        for broken in (
            b + "\n.a{}",
            ".b{}\n" + e,
            e + "\n" + b,
            b + "\n.a{}\n" + e + "\n" + b + "\n.b{}\n" + e,
            b + "\n" + b + "\n.a{}\n" + e + "\n" + e,
            b + "\n" + e + "\n" + b,
            b + "\n" + e + "\n" + e,
            "/* note */ " + b + "\n.a{}\n" + e,
            b + "\n.a{}\n" + e + " /* trailing */",
            b + " .user-inline { color: red; }\n.a{}\n" + e,
            b + "\n.a{}\n.b{}\nuser_rule {} " + e,
        ):
            with self.assertRaises(PdfmError) as cm:
                options.merge_managed_css(broken, wide)
            self.assertEqual(cm.exception.code, "pairing_css_marker_invalid")
        # Whitespace-only padding around each marker on its line is allowed; outside bytes preserved.
        user_top = ".top { margin: 1mm; }\r\n"
        user_bottom = "\r\n.bottom { padding: 0; }\n"
        padded = user_top + "  " + b + " \t\n" + e + "  \r\n" + user_bottom
        p_text, _ = options.merge_managed_css(padded, wide)
        assert p_text is not None
        self.assertTrue(p_text.startswith(user_top), p_text)
        self.assertTrue(p_text.endswith(user_bottom), p_text)
        p_clean, chg_p = options.merge_managed_css(p_text, preset)
        self.assertTrue(chg_p)
        self.assertEqual(p_clean, user_top + user_bottom)
        ws_only = "\r\n" + b + "\r\nold{}\r\n" + e + "\r\n"
        ws_removed, ws_chg = options.merge_managed_css(ws_only, preset)
        self.assertTrue(ws_chg)
        self.assertEqual(ws_removed, "\r\n")
        # Surrounding blank lines and CRLF outside the block stay byte-identical.
        crlf_user = "/* head */\r\n.a { color: red; }\r\n\r\n\r\n.b { margin: 0; }\r\n"
        c1, _ = options.merge_managed_css(crlf_user, wide)
        assert c1 is not None
        self.assertTrue(c1.startswith("/* head */\r\n.a { color: red; }\r\n\r\n\r\n"))
        self.assertEqual(c1.split(b + "\n")[0], crlf_user)
        c2, chg2 = options.merge_managed_css(c1, wide)
        self.assertFalse(chg2)
        self.assertEqual(c1, c2)
        c3, chg3 = options.merge_managed_css(c1, preset)
        self.assertTrue(chg3)
        self.assertEqual(c3, crlf_user)
        # CSS rules contain no forbidden constructs.
        joined = " ".join(options.css_rules_for(wide))
        self.assertNotIn("#", joined)
        self.assertNotIn("@import", joined)
        self.assertNotIn("@page", joined.lower())
        self.assertNotIn("url(", joined.lower())

    def test_crc32_known_vector(self) -> None:
        self.assertEqual(zlib.crc32(b"123456789") & 0xFFFFFFFF, 0xCBF43926)
        self.assertEqual(options.crc32_hex("123456789"), "cbf43926")
        self.assertEqual(options.crc32_hex(""), "00000000")

    def test_code_roundtrip_and_text_extraction(self) -> None:
        for pid in options.BUNDLES:
            choice = options.bundle_choice(pid)
            code = options.format_code(choice, "tag1234")
            parsed = options.parse_code(code, expected_session="tag1234")
            self.assertEqual(parsed["choice"], choice)
            self.assertEqual(parsed["code"], code)
            # Embedded in backticks or surrounding chat text.
            chat = "我觉得这套不错，就用它：\n`" + code + "`\n麻烦了"
            self.assertEqual(options.parse_code(chat)["choice"], choice)

    def test_chat_escaped_separator_preserves_crc_and_session(self) -> None:
        code = options.format_code(options.bundle_choice("technical"), "tag1234")
        escaped = code.replace("]:", r"]\:")
        self.assertEqual(options.parse_code(escaped, expected_session="tag1234")["code"], code)
        for invalid in (escaped.replace("compact", "relaxed"), escaped.replace(";", r"\;", 1),
                        escaped.replace(r"\:", r"\\:"), escaped + "\n" + code):
            with self.subTest(invalid=invalid), self.assertRaises(PdfmError) as caught:
                options.parse_code(invalid)
            self.assertEqual(caught.exception.code, "pairing_code_invalid")
        with self.assertRaises(PdfmError) as caught:
            options.parse_code(escaped, expected_session="othertag")
        self.assertEqual(caught.exception.code, "pairing_code_session_mismatch")

    def test_code_variants_all_flags(self) -> None:
        choice = options.normalize_choice({
            "style": "technical-deepdive", "font": "yahei", "density": "compact",
            "numbering": "decimal", "accent": "burgundy", "cover_page": False,
            "toc_page": True, "toc_depth": 3, "bookmarks": False,
            "cover_size": "large", "cover_wrap": "wide",
        })
        parsed = options.parse_code(options.format_code(choice, "abcd1234"))
        self.assertEqual(parsed["choice"], choice)
        # cover_wrap=wide with cover_page=False -> css_rules_for returns empty (no cover rendered).
        self.assertEqual(options.css_rules_for(choice), [])
        balanced = options.normalize_choice({"cover_wrap": "balanced"})
        self.assertEqual(options.css_rules_for(balanced), ['.section[data-role="cover"] .cover-title { text-wrap: balance; }'])
        self.assertEqual(options.parse_code(options.format_code(balanced, "abcd1234"))["choice"]["cover_wrap"], "balanced")

    def test_code_rejections(self) -> None:
        base = options.bundle_choice("report")
        good = options.format_code(base, "sess1234")
        # Tamper body without recomputing CRC -> crc failure.
        tampered = good.replace("density=preset", "density=compact")
        self.assertNotEqual(tampered, good)
        with self.assertRaises(PdfmError) as cm:
            options.parse_code(tampered)
        self.assertEqual(cm.exception.code, "pairing_code_invalid")
        self.assertEqual(cm.exception.details["reason"], "crc")
        # Session mismatch.
        with self.assertRaises(PdfmError) as cm:
            options.parse_code(good, expected_session="other99")
        self.assertEqual(cm.exception.code, "pairing_code_session_mismatch")
        # Two PDFM1 lines.
        with self.assertRaises(PdfmError) as cm:
            options.parse_code(good + "\n" + good)
        self.assertEqual(cm.exception.details["reason"], "line_count")
        # Malformed / unknown / duplicate fields even with a recomputed valid CRC.
        for body in (
            "style=standard; font=preset; density=preset; numbering=preset; accent=preset; cover=1; toc=2; bm=1",
            "style=standard; font=preset; density=preset; numbering=preset; accent=preset; cover=1; toc=2; bm=1; cs=preset; evil=1",
            "style=standard; font=preset; font=yahei; density=preset; numbering=preset; accent=preset; cover=1; toc=2; bm=1; cs=preset; cw=preset",
            "style=standard; font=preset; density=preset; numbering=preset; accent=preset; cover=maybe; toc=2; bm=1; cs=preset; cw=preset",
            "style=standard; font=preset; density=preset; numbering=preset; accent=preset; cover=1; toc=9; bm=1; cs=preset; cw=preset",
        ):
            fake = f"PDFM1 [sess1234]: {body}; crc={options.crc32_hex(body)}"
            with self.assertRaises(PdfmError) as cm:
                options.parse_code(fake)
            self.assertIn(cm.exception.code, ("pairing_code_invalid", "pairing_choice_invalid"))
        # Enum violation inside a CRC-valid code (e.g. non-whitelisted font).
        bad_font_body = options.code_body(base).replace("font=preset", "font=comic")
        with self.assertRaises(PdfmError) as cm:
            options.parse_code(f"PDFM1 [sess1234]: {bad_font_body}; crc={options.crc32_hex(bad_font_body)}")
        self.assertEqual(cm.exception.code, "pairing_choice_invalid")
        # Overlong / garbage input.
        with self.assertRaises(PdfmError):
            options.parse_code("x" * 5000)

    def test_session_tag_whitelist(self) -> None:
        for bad in ("ABCD", "a b", "ab", "a" * 17, "tag-1"):
            with self.assertRaises(PdfmError) as cm:
                options.format_code(options.DEFAULT_CHOICE, bad)
            self.assertEqual(cm.exception.code, "pairing_session_invalid")

    def test_pages_have_no_inline_style_or_script_close_injection(self) -> None:
        live = page_module.render_live_page(
            nonce="abc123nonce", lang="zh-CN", session_tag="abcd1234",
            project_title='Evil </script><script>alert(1)</script>', page_format="A4",
            mode="quick", initial_choice=options.DEFAULT_CHOICE,
        )
        self.assertNotIn("unsafe-inline", live)
        self.assertIn('style nonce="abc123nonce"', live)
        self.assertIn('script nonce="abc123nonce"', live)
        self.assertNotIn("</script><script>alert(1)</script>", live)
        self.assertIsNone(re.search(r"\sstyle\s*=", live), "inline style attribute in live HTML")
        self.assertIsNone(re.search(r"\.style\.[a-zA-Z]", live), ".style CSS property write in live HTML")
        self.assertNotIn('src="http', live)
        self.assertNotIn("href=\"http", live)

        samples = {sid: {"jpegs": {"cover": fake_jpeg_data_uri(), "chapter1": fake_jpeg_data_uri()}}
                   for sid in options.style_catalog_ids()}
        off = page_module.render_offline_page(lang="zh-CN", session_tag="abcd1234", samples=samples)
        self.assertIn(page_module.OFFLINE_MARKER, off)
        self.assertIn("connect-src 'none'", off)
        self.assertIn("default-src 'none'", off)
        self.assertIsNone(re.search(r"\sstyle\s*=", off))
        self.assertIsNone(re.search(r"\.style\.[a-zA-Z]", off))


def _code_with_field(field: str, value: str) -> str:
    body = options.code_body(options.DEFAULT_CHOICE)
    pairs = [p for p in body.split("; ") if not p.startswith(field + "=")]
    pairs.append(f"{field}={value}")
    new_body = "; ".join(pairs)
    return f"PDFM1 [abcd1234]: {new_body}; crc={options.crc32_hex(new_body)}"


# ---------------------------------------------------------------------------
# 2. HTTP security guards (dummy worker proves rejected requests never render)
# ---------------------------------------------------------------------------

class PairingServerSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="pdfm-pairing-sec-")
        cls.project = project_module.init("Pairing Sec", directory=cls.tmp.name, language="zh-CN")
        cls.worker = DummyWorker()
        cls.httpd = server_module.make_server(
            cls.project, port=0, token="page-token-abc", admin_token="admin-token-xyz",
            idle_seconds=0, session_tag="sec12345", worker=cls.worker,
        )
        cls.port = cls.httpd.port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.thread.join(timeout=5)
        cls.httpd.cleanup()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def _post(self, path: str, body: Any = None, extra_headers: dict[str, str] | None = None, omit: tuple[str, ...] = ()) -> tuple[int, dict[str, Any]]:
        hdrs: dict[str, str] = {
            "Host": f"127.0.0.1:{self.port}",
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
            "X-Pairing-Token": self.httpd.token,
        }
        for key in omit:
            hdrs.pop(key, None)
        hdrs.update(extra_headers or {})
        payload = body if isinstance(body, bytes) else json.dumps(body if body is not None else {"choice": options.DEFAULT_CHOICE}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", path, body=payload, headers=hdrs)
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_ping_and_headers(self) -> None:
        status, headers, body = http_raw(self.port, "GET", "/api/ping")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["session_id"], self.httpd.session_id)
        self.assertNotIn(self.httpd.token, body.decode("utf-8"))
        self.assertNotIn(self.httpd.admin_token, body.decode("utf-8"))
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

        status, headers, page_bytes = http_raw(self.port, "GET", "/")
        self.assertEqual(status, 200)
        csp = headers.get("content-security-policy", "")
        self.assertIn("script-src 'nonce-", csp)
        self.assertIn("style-src 'nonce-", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertIn(f'nonce="'.encode(), page_bytes)
        self.assertEqual(http_raw(self.port, "GET", "/favicon.ico")[0], 204)

    def test_bad_host_rejected_on_get_and_post(self) -> None:
        for bad_host in ("evil.example", f"127.0.0.1", f"evil.example:{self.port}", f"127.0.0.1:{self.port + 1}"):
            status, _h, _b = http_raw(self.port, "GET", "/api/ping", headers={"Host": bad_host})
            self.assertEqual(status, 403, bad_host)
        calls_before = len(self.worker.calls)
        status, body = self._post("/api/pairing/preview", extra_headers={"Host": f"evil.example:{self.port}"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "forbidden_host")
        self.assertEqual(len(self.worker.calls), calls_before)

    def test_origin_and_fetch_site_guards(self) -> None:
        for origin in (None, "null", "https://evil.example", f"https://127.0.0.1:{self.port}", "http://localhost"):
            extra = {} if origin is None else {"Origin": origin}
            status, body = self._post("/api/pairing/preview", extra_headers=extra, omit=("Origin",) if origin is None else ())
            self.assertEqual(status, 403, f"origin={origin!r} -> {status}")
            self.assertEqual(body["error"]["code"], "forbidden_origin")
        status, body = self._post("/api/pairing/preview", extra_headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "forbidden_origin")
        # localhost alias Origin is accepted.
        status, body = self._post("/api/pairing/preview", extra_headers={"Origin": f"http://localhost:{self.port}"})
        self.assertEqual(status, 200, body)

    def test_content_length_transfer_encoding_and_type_guards(self) -> None:
        # Missing Content-Length -> 411 (raw socket so http.client cannot add it).
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            req = (
                f"POST /api/pairing/preview HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                f"Origin: http://127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n"
                f"X-Pairing-Token: {self.httpd.token}\r\nConnection: close\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            raw_resp = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw_resp += chunk
        self.assertIn(b" 411 ", raw_resp.split(b"\r\n", 1)[0])

        # Transfer-Encoding rejected -> 400.
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            req = (
                f"POST /api/pairing/preview HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                f"Origin: http://127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n"
                f"X-Pairing-Token: {self.httpd.token}\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n0\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            raw_resp = sock.recv(4096)
        self.assertIn(b" 400 ", raw_resp.split(b"\r\n", 1)[0])

        # Oversize Content-Length -> 413.
        status, body = self._post("/api/pairing/preview", body=b"x" * (server_module.MAX_BODY + 1))
        self.assertEqual(status, 413)
        self.assertEqual(body["error"]["code"], "payload_too_large")

        # Non-JSON Content-Type -> 415.
        status, body = self._post("/api/pairing/preview", extra_headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertEqual(body["error"]["code"], "unsupported_media_type")

        # Non-object JSON -> 400.
        status, body = self._post("/api/pairing/preview", body=b"[1,2,3]")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "pairing_body_invalid")

    def test_token_guards_and_no_render_on_rejection(self) -> None:
        calls_before = len(self.worker.calls)
        status, body = self._post("/api/pairing/preview", extra_headers={"X-Pairing-Token": "wrong"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "forbidden_token")
        status, body = self._post("/api/pairing/preview", omit=("X-Pairing-Token",))
        self.assertEqual(status, 403)

        # Extra keys like path/out are rejected before rendering.
        for extra_key in ("path", "out", "root", "command"):
            body_in = {"choice": dict(options.DEFAULT_CHOICE), extra_key: "C:/evil"}
            status, body = self._post("/api/pairing/preview", body=body_in)
            self.assertEqual(status, 400, extra_key)
            self.assertEqual(body["error"]["details"]["reason"], "unknown_body_field")

        # Invalid choice value rejected before render.
        status, body = self._post("/api/pairing/preview", body={"choice": {"toc_depth": 0}})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "pairing_choice_invalid")

        # Confirm cannot smuggle a choice body; must reference a rendered hash.
        status, body = self._post("/api/pairing/confirm", body={
            "config_hash": "a" * 64, "event_id": "ev-x", "round": 1, "choice": options.DEFAULT_CHOICE,
        })
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "pairing_body_invalid")
        status, body = self._post("/api/pairing/confirm", body={"config_hash": "a" * 64, "event_id": "ev-x", "round": 1})
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "pairing_not_rendered")

        # Unknown routes and traversal-like paths.
        self.assertEqual(self._post("/api/unknown")[0], 404)
        self.assertEqual(http_raw(self.port, "GET", "/preview-img/" + "0" * 64 + "/cover.png")[0], 404)
        self.assertEqual(http_raw(self.port, "GET", "/preview-img/../../project.json")[0], 404)
        self.assertEqual(len(self.worker.calls), calls_before)

    def test_shutdown_token_separation(self) -> None:
        # Browser token cannot shut down the server.
        status, body = self._post("/api/shutdown", body={}, extra_headers={
            "X-Shutdown-Token": self.httpd.token, "X-Pairing-Token": self.httpd.token,
        })
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "forbidden_shutdown_token")
        self.assertIsNotNone(server_module.ping_server(self.port))

    def test_shutdown_on_dedicated_instance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Pairing Shutdown", directory=td)
            srv = server_module.make_server(proj, port=0, token="btok", admin_token="atok", idle_seconds=0, worker=DummyWorker())
            th = threading.Thread(target=server_module.serve_forever_cleanly, args=(srv,), daemon=True)
            th.start()
            try:
                self.assertIsNotNone(server_module.ping_server(srv.port))
                st, _ = http_json(srv.port, "POST", "/api/shutdown", body={}, headers={
                    "Origin": srv.url.rstrip("/"), "X-Shutdown-Token": "atok",
                })
                self.assertEqual(st, 200)
                th.join(timeout=5)
                self.assertFalse(th.is_alive())
                self.assertIsNone(server_module.ping_server(srv.port))
                self.assertFalse(srv.worker.closed, "server must not close a caller-owned worker")
                self.assertIsNone(server_module.read_lock(proj))
            finally:
                if th.is_alive():
                    srv.shutdown()
                    th.join(timeout=5)
                srv.server_close()

    def test_idle_watcher_ignores_ping_traffic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Pairing Idle", directory=td)
            srv = server_module.make_server(proj, port=0, token="btok", admin_token="atok", idle_seconds=2, worker=DummyWorker())
            th = threading.Thread(target=server_module.serve_forever_cleanly, args=(srv,), daemon=True)
            th.start()
            try:
                deadline = time.time() + 7.0
                stopped = False
                while time.time() < deadline:
                    server_module.ping_server(srv.port, timeout=0.5)
                    time.sleep(0.3)
                    if server_module.ping_server(srv.port, timeout=0.5) is None:
                        stopped = True
                        break
                self.assertTrue(stopped, "server did not idle-exit despite only /api/ping traffic")
                th.join(timeout=5)
                self.assertFalse(th.is_alive())
            finally:
                if th.is_alive():
                    srv.shutdown()
                    th.join(timeout=5)
                srv.server_close()


# ---------------------------------------------------------------------------
# 3. Real PDF rendering (shared warm worker) and HTTP confirm/receipt flow
# ---------------------------------------------------------------------------

class PairingRenderAndConfirmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="pdfm-pairing-render-")
        cls.project = project_module.init("Pairing Real Render", directory=cls.tmp.name, language="zh-CN")
        cls.ctx = render_module.context_from_project(cls.project, language="zh-CN")
        cls.worker = render_module.RenderWorker()
        try:
            cls.worker.start()
        except PdfmError as exc:
            cls.worker.close()
            cls.tmp.cleanup()
            raise unittest.SkipTest(f"Chromium unavailable: {exc.message}")
        cls.httpd = server_module.make_server(
            cls.project, port=0, token="render-tok", admin_token="render-adm",
            idle_seconds=0, session_tag="rnd12345", worker=cls.worker,
        )
        cls.port = cls.httpd.port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.thread.join(timeout=5)
        cls.httpd.cleanup()
        cls.httpd.server_close()
        cls.worker.close(timeout=15)
        cls.tmp.cleanup()

    def test_all_six_bundles_render_clean_type0_pdfs(self) -> None:
        before_tmp = {p.name for p in Path(tempfile.gettempdir()).glob("pdfm-pairing-sbx-*")}
        for pid in options.BUNDLES:
            with self.subTest(profile=pid):
                choice = options.bundle_choice(pid)
                entry = self.worker.render(choice, self.ctx)
                meta = entry["meta"]
                self.assertEqual(meta["fonts"]["type3_count"], 0, meta["fonts"])
                self.assertEqual(meta["fonts"]["unembedded_count"], 0, meta["fonts"])
                self.assertEqual(meta["static"]["errors"], 0, meta["static"])
                self.assertIn("cover", entry["images"])
                self.assertIn("toc", entry["images"])
                self.assertIn("chapter1", entry["images"])
                self.assertTrue(entry["images"]["cover"].startswith(b"\x89PNG"))
                self.assertTrue(meta["outline_entries"] > 0, "bookmarks=True should produce outline entries")
        swiss = self.worker.render(options.bundle_choice("swiss"), self.ctx)
        self.assertEqual(swiss["meta"]["numbering_chapter"], "decimal")
        self.assertEqual(swiss["meta"]["toc_depth"], 1)
        academic = self.worker.render(options.bundle_choice("academic"), self.ctx)
        self.assertEqual(academic["meta"]["toc_depth"], 3)
        editorial = self.worker.render(options.bundle_choice("editorial"), self.ctx)
        self.assertEqual(editorial["meta"]["numbering_chapter"], "none")
        # User project's own build/ and content/ never touched by sandbox previews.
        self.assertFalse(self.project.draft_pdf.exists())
        self.assertEqual(list(self.project.content.glob("*.md")), [])
        after_tmp = {p.name for p in Path(tempfile.gettempdir()).glob("pdfm-pairing-sbx-*")}
        leaked = [n for n in after_tmp - before_tmp if (Path(tempfile.gettempdir()) / n).exists()]
        self.assertEqual(leaked, [], f"temp sandboxes leaked: {leaked}")

    def test_omitting_cover_toc_and_bookmarks(self) -> None:
        choice = options.normalize_choice({
            "style": "standard", "cover_page": False, "toc_page": False,
            "bookmarks": False, "toc_depth": 2, "numbering": "decimal",
        })
        entry = self.worker.render(choice, self.ctx)
        self.assertNotIn("cover", entry["images"])
        self.assertNotIn("toc", entry["images"])
        self.assertEqual(set(entry["meta"]["selected_pages"].keys()), {"chapter1", "chapter2"})
        self.assertEqual(entry["meta"]["selected_pages"]["chapter1"], 1)
        self.assertEqual(entry["meta"]["outline_entries"], 0, "bookmarks=False must produce an empty PDF outline")
        self.assertEqual(entry["meta"]["static"]["errors"], 0, entry["meta"]["static"]["codes"])
        # chapter1 image is page 1 and non-blank.
        self.assertGreater(len(entry["images"]["chapter1"]), 3000)

    def test_confirm_requires_render_and_is_idempotent(self) -> None:
        hdrs = {"Origin": self.httpd.url.rstrip("/"), "X-Pairing-Token": self.httpd.token}
        choice = options.normalize_choice({"style": "technical-deepdive", "accent": "green", "font": "yahei"})
        st, prev = http_json(self.port, "POST", "/api/pairing/preview", body={"choice": choice}, headers=hdrs, timeout=120)
        self.assertEqual(st, 200, prev)
        self.assertIn("selection_code", prev)
        ch = prev["config_hash"]
        # Preview images served from memory only for this hash.
        img_url = prev["images"].get("cover")
        self.assertIsNotNone(img_url)
        st_i, hdrs_i, png = http_raw(self.port, "GET", img_url)
        self.assertEqual(st_i, 200)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertIn("image/png", hdrs_i.get("content-type", ""))

        # Unrendered hash -> 409.
        st_u, b_u = http_json(self.port, "POST", "/api/pairing/confirm", body={
            "config_hash": "f" * 64, "event_id": "ev-unrendered", "round": self.httpd.round,
        }, headers=hdrs)
        self.assertEqual(st_u, 409)
        self.assertEqual(b_u["error"]["code"], "pairing_not_rendered")

        # Stale round -> 409.
        st_r, b_r = http_json(self.port, "POST", "/api/pairing/confirm", body={
            "config_hash": ch, "event_id": "ev-round-test", "round": self.httpd.round + 5,
        }, headers=hdrs)
        self.assertEqual(st_r, 409)
        self.assertEqual(b_r["error"]["code"], "pairing_stale_round")

        # Valid confirm -> 200 and writes receipt.json + events.jsonl.
        ev_id = f"ev-test-{int(time.time() * 1000)}"
        round_no = self.httpd.round
        st_c, b_c = http_json(self.port, "POST", "/api/pairing/confirm", body={
            "config_hash": ch, "event_id": ev_id, "round": round_no,
        }, headers=hdrs)
        self.assertEqual(st_c, 200, b_c)
        receipt = b_c["receipt"]
        self.assertEqual(receipt["choice"], choice)
        self.assertEqual(receipt["config_hash"], ch)
        self.assertRegex(receipt["confirmation_code"], r"^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}$")
        self.assertEqual(receipt["project_mode"], "quick")
        disk_receipt = server_module.read_receipt(self.project)
        self.assertEqual(disk_receipt, receipt)
        events_lines = [json.loads(line) for line in server_module.events_path(self.project).read_text(encoding="utf-8").splitlines() if line.strip()]
        confirmed_events = [e for e in events_lines if e.get("type") == "confirmed"]
        count_before = len(confirmed_events)

        # Same event_id -> idempotent 200, no duplicate event, same confirmation_code.
        st_i2, b_i2 = http_json(self.port, "POST", "/api/pairing/confirm", body={
            "config_hash": ch, "event_id": ev_id, "round": round_no,
        }, headers=hdrs)
        self.assertEqual(st_i2, 200)
        self.assertTrue(b_i2["idempotent"])
        self.assertEqual(b_i2["receipt"]["confirmation_code"], receipt["confirmation_code"])

        # Different event_id -> 409 already confirmed.
        st_d, b_d = http_json(self.port, "POST", "/api/pairing/confirm", body={
            "config_hash": ch, "event_id": ev_id + "-2", "round": round_no,
        }, headers=hdrs)
        self.assertEqual(st_d, 409)
        self.assertEqual(b_d["error"]["code"], "pairing_already_confirmed")

        events_after = [json.loads(line) for line in server_module.events_path(self.project).read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len([e for e in events_after if e.get("type") == "confirmed"]), count_before)

        # Session state hides receipt without the page token.
        _st, anon_state = http_json(self.port, "GET", "/api/session")
        self.assertTrue(anon_state["confirmed"])
        self.assertNotIn("receipt", anon_state)
        _st, auth_state = http_json(self.port, "GET", "/api/session", headers={"X-Pairing-Token": self.httpd.token})
        self.assertEqual(auth_state.get("receipt", {}).get("config_hash"), ch)


# ---------------------------------------------------------------------------
# 4. Apply semantics, CSS safety and Quick boundary (no browser needed)
# ---------------------------------------------------------------------------

class PairingApplyTests(unittest.TestCase):
    def _snapshot_files(self, root: Path) -> dict[str, bytes]:
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

    def test_apply_on_quick_preserves_content_confirm_and_user_css(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Quick Pair Apply", mode="quick", directory=td, language="zh-CN")
            user_css = "/* user-owned rule */\n.section .kicker { letter-spacing: 0.02em; }\n"
            (proj.theme / "overrides.css").write_text(user_css, encoding="utf-8", newline="\n")
            cover_md = proj.content / "00-cover.md"
            cover_md.write_text("---\nrole: cover\ntitle: 用户自己的封面标题\n---\n\n自定义正文勿动\n", encoding="utf-8")
            toc_md = proj.content / "05-toc.md"
            toc_md.write_text("---\nrole: toc\ntitle: 目录\n---\n", encoding="utf-8")
            proj.ensure_dirs()

            def relevant_snapshot() -> dict[str, bytes]:
                all_files = self._snapshot_files(proj.root)
                return {k: v for k, v in all_files.items() if k.startswith("content/") or k.startswith("confirm/") or k in ("design_spec.md", "spec_lock.md") or k.startswith("build/")}

            before_rel = relevant_snapshot()
            choice = options.normalize_choice({"style": "swiss-minimal", "cover_wrap": "wide", "numbering": "decimal"})
            receipt = apply_module.apply_choice(proj, choice, argv=["apply", "--choice", "..."])
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["mode"], "quick")
            self.assertTrue(receipt["style"]["installed"])
            self.assertEqual(receipt["style"]["id"], "swiss-minimal")
            self.assertEqual(receipt["boundary"], {
                "writes_content": False, "writes_confirm": False, "writes_design_spec": False, "writes_build": False,
            })
            self.assertEqual(relevant_snapshot(), before_rel, "apply touched content/confirm/spec/build files")
            self.assertEqual(list(proj.confirm.glob("*.json")), [])
            self.assertFalse((proj.root / "design_spec.md").exists())
            self.assertFalse((proj.root / "spec_lock.md").exists())
            self.assertFalse(proj.draft_pdf.exists())

            # Theme tokens and layer bookkeeping.
            theme = tokens_module.load(proj.theme)
            self.assertEqual(theme["numbering"]["chapter"], "decimal")
            self.assertIn("Arial", theme["typography"]["body"]["family"])
            self.assertEqual(theme["toc"]["depth"], 2)
            self.assertEqual(proj.data["templates"]["style"]["id"], "swiss-minimal")
            applied = json.loads((proj.theme / "applied.json").read_text(encoding="utf-8"))
            self.assertIn("style", applied.get("layers", {}))
            self.assertTrue((proj.theme / "style.css").is_file())

            # User CSS preserved outside managed block, which is present once.
            css_text = (proj.theme / "overrides.css").read_text(encoding="utf-8")
            self.assertIn(user_css.strip(), css_text)
            self.assertEqual(css_text.count(options.PAIRING_CSS_BEGIN), 1)
            self.assertIn("max-width: none", css_text)

            # content_plan is advisory for Executor.
            cp = receipt["content_plan"]
            self.assertEqual(cp["cover"]["action"], "keep_existing")
            self.assertIn("05-toc.md", cp["toc"]["existing"][0] or "")
            self.assertTrue(cp["toc"]["do_not_insert_pdfm_toc_directive"])

            # Switching cover_wrap off removes only managed block; user CSS byte-for-byte.
            apply_module.apply_choice(proj, options.normalize_choice({"style": "current", "cover_wrap": "preset"}))
            css_text2 = (proj.theme / "overrides.css").read_text(encoding="utf-8")
            self.assertEqual(css_text2, user_css)
            # style="current" keeps installed style without re-installing.
            self.assertEqual(proj.data["templates"]["style"]["id"], "swiss-minimal")

    def test_apply_reorder_preserves_explicit_tokens_over_new_style_layer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Reorder Pair", mode="quick", directory=td)
            apply_module.apply_choice(proj, {"font": "yahei", "density": "compact", "accent": "green"})
            # Later applying a style layer via pairing_tool must re-apply tokens on top.
            receipt = apply_module.apply_choice(proj, {"style": "editorial", "font": "yahei", "density": "compact", "accent": "green"})
            eff = receipt["effective"]
            self.assertIn("Microsoft YaHei", eff["body_family"])
            self.assertEqual(eff["body_size_pt"], 10)
            self.assertEqual(eff["accent"], "#0b6e55")

    def test_apply_bookmarks_roundtrip_and_toc_removal_plan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Bookmark Pair", mode="quick", directory=td)
            r1 = apply_module.apply_choice(proj, {"bookmarks": False, "toc_page": False})
            self.assertEqual(r1["effective"]["outline_exclude_roles"], list(options.ALL_ROLES))
            self.assertEqual(r1["content_plan"]["toc"]["action"], "omit_section")
            r2 = apply_module.apply_choice(proj, {"bookmarks": True, "toc_page": False})
            self.assertEqual(r2["effective"]["outline_exclude_roles"], ["cover", "colophon"])
            (proj.content / "03-toc.md").write_text("---\nrole: toc\ntitle: 目录\n---\n", encoding="utf-8")
            r3 = apply_module.apply_choice(proj, {"toc_page": False})
            self.assertEqual(r3["content_plan"]["toc"]["action"], "remove_existing_by_agent")

    def test_apply_rejects_unsafe_or_unpaired_marker_css(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Marker Pair", mode="quick", directory=td)
            (proj.theme / "overrides.css").write_text(options.PAIRING_CSS_BEGIN + "\n", encoding="utf-8")
            before = (proj.theme / "overrides.css").read_bytes()
            theme_path = proj.theme / "theme.json"
            theme_existed = theme_path.exists()
            theme_before = theme_path.read_bytes() if theme_existed else b""
            pj_before = (proj.root / "project.json").read_bytes()
            with self.assertRaises(PdfmError) as cm:
                apply_module.apply_choice(proj, {"cover_wrap": "wide", "style": "academic", "font": "yahei"})
            self.assertEqual(cm.exception.code, "pairing_css_marker_invalid")
            # Marker preflight runs before ANY layer or token write (zero partial state).
            self.assertEqual((proj.theme / "overrides.css").read_bytes(), before)
            self.assertEqual(theme_path.exists(), theme_existed)
            if theme_existed:
                self.assertEqual(theme_path.read_bytes(), theme_before)
            self.assertEqual((proj.root / "project.json").read_bytes(), pj_before)
            self.assertIsNone(proj.data["templates"]["style"])

    def test_apply_preserves_crlf_user_css_and_contrast_preflight_keeps_theme_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("CRLF Pair", mode="quick", directory=td)
            user_crlf = b".custom-a { margin: 1mm; }\r\n\r\n.custom-b { padding: 0; }\r\n"
            (proj.theme / "overrides.css").write_bytes(user_crlf)
            r1 = apply_module.apply_choice(proj, {"cover_wrap": "balanced", "style": "editorial"})
            raw1 = (proj.theme / "overrides.css").read_bytes()
            self.assertTrue(raw1.startswith(user_crlf), raw1)
            self.assertIn(b"text-wrap: balance;", raw1)
            self.assertTrue(r1["overrides_css"]["written"])
            r2 = apply_module.apply_choice(proj, {"cover_wrap": "preset", "style": "current"})
            self.assertFalse(r2["overrides_css"]["managed_block_active"])
            self.assertEqual((proj.theme / "overrides.css").read_bytes(), user_crlf)

    def test_scan_existing_roles_tolerates_non_utf8_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Scan Pair", mode="quick", directory=td)
            (proj.content / "01-bad.md").write_bytes(b"\xff\xfe invalid utf8 \x80\x81")
            (proj.content / "00-cover.md").write_text("---\nrole: cover\ntitle: T\n---\n", encoding="utf-8")
            found = options.scan_existing_roles(proj)
            self.assertEqual(found["cover"], ["content/00-cover.md"])
            # apply_choice computes content_plan cleanly even with non-UTF-8 files present.
            rec = apply_module.apply_choice(proj, {"cover_wrap": "wide"})
            self.assertTrue(rec["ok"])

    def test_preview_matches_apply_for_project_theme_and_user_css(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Preview Eq Apply", mode="quick", directory=td, language="zh-CN")
            tok = tokens_module.load(proj.theme)
            tok["color"]["accent"] = "#1456c8"
            tok["color"]["link"] = "#1456c8"
            tok["typography"]["body"]["size"] = 12.0
            tok["typography"]["body"]["line_height"] = 1.6
            tokens_module.save(proj.theme, tok)
            css_path = proj.theme / "overrides.css"
            user_css = ".custom-box { letter-spacing: 0.2pt; }\r\n"
            css_path.write_bytes(user_css.encode("utf-8"))

            worker = render_module.RenderWorker()
            try:
                ctx = render_module.context_from_project(proj, language="zh-CN")
                preset_choice = options.normalize_choice({"cover_wrap": "balanced", "toc_depth": 3})
                entry = worker.render(preset_choice, ctx, timeout=120)
                self.assertEqual(entry["meta"]["static"]["errors"], 0, entry["meta"]["static"])
                # Context hash invalidates when user overrides.css changes.
                css_path.write_bytes((user_css + ".other { margin: 0; }\n").encode("utf-8"))
                ctx2 = render_module.context_from_project(proj, language="zh-CN")
                self.assertNotEqual(entry["config_hash"], options.choice_hash(preset_choice, ctx2))
                css_path.write_bytes(user_css.encode("utf-8"))

                rec = apply_module.apply_choice(proj, preset_choice)
                self.assertEqual(entry["meta"]["accent"], rec["effective"]["accent"])
                self.assertEqual(entry["meta"]["accent"], "#1456c8")
                self.assertEqual(entry["meta"]["body_size_pt"], rec["effective"]["body_size_pt"])
                self.assertEqual(entry["meta"]["body_size_pt"], 12.0)
                self.assertEqual(entry["meta"]["line_height"], rec["effective"]["line_height"])
                self.assertEqual(entry["meta"]["effective_fonts"]["body"], rec["effective"]["body_family"])
                self.assertEqual(entry["meta"]["numbering_chapter"], rec["effective"]["numbering_chapter"])
                self.assertEqual(entry["meta"]["toc_depth"], rec["effective"]["toc_depth"])
                self.assertEqual(entry["meta"]["toc_depth"], 3)
                self.assertEqual(entry["css_rules"], rec["overrides_css"]["rules"])
                applied_css = css_path.read_bytes()
                self.assertTrue(applied_css.startswith(user_css.encode("utf-8")))
                self.assertIn(b"text-wrap: balance;", applied_css)
            finally:
                worker.close(timeout=15)

    def test_confirm_survives_event_log_oserror_consistently(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Confirm OSError", mode="quick", directory=td)
            w = _FakeWorker()
            entry = fake_entry_for({"style": "standard"}, {})
            httpd = server_module.make_server(
                proj, port=0, token="t-err", admin_token="a-err",
                idle_seconds=0, session_tag="err12345", worker=w,
            )
            httpd.store_render_entry(entry)
            th = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            th.start()
            try:
                hdrs = {"Origin": httpd.url.rstrip("/"), "X-Pairing-Token": "t-err"}
                body = {"config_hash": entry["config_hash"], "event_id": "ev-err-1", "round": 1}
                with mock.patch.object(server_module, "append_event", side_effect=OSError("disk full")):
                    st, resp = http_json(httpd.port, "POST", "/api/pairing/confirm", body=body, headers=hdrs)
                self.assertEqual(st, 200, resp)
                receipt = resp["receipt"]
                self.assertEqual(server_module.read_receipt(proj), receipt)
                self.assertEqual(httpd.confirmed, receipt)
                # A different event_id on the same round is rejected (never overwrites code C1).
                body2 = {"config_hash": entry["config_hash"], "event_id": "ev-err-2", "round": 1}
                st2, resp2 = http_json(httpd.port, "POST", "/api/pairing/confirm", body=body2, headers=hdrs)
                self.assertEqual(st2, 409)
                self.assertEqual(resp2["error"]["code"], "pairing_already_confirmed")
                self.assertEqual(server_module.read_receipt(proj)["confirmation_code"], receipt["confirmation_code"])
            finally:
                httpd.shutdown()
                th.join(timeout=5)
                httpd.cleanup()
                httpd.server_close()

    def test_no_style_layer_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("No Style Pair", mode="quick", directory=td)
            r = apply_module.apply_choice(proj, {"style": "academic", "numbering": "decimal"}, install_style=False)
            self.assertFalse(r["style"]["installed"])
            self.assertIsNone(proj.data["templates"]["style"])
            self.assertEqual(r["effective"]["numbering_chapter"], "decimal")

    def test_no_css_flag_reports_retained_on_disk_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("No CSS Pair", mode="quick", directory=td)
            apply_module.apply_choice(proj, {"cover_wrap": "wide"})
            css_before = (proj.theme / "overrides.css").read_bytes()
            r = apply_module.apply_choice(proj, {"cover_wrap": "preset"}, write_css=False)
            self.assertFalse(r["overrides_css"]["written"])
            self.assertTrue(r["overrides_css"]["managed_block_active"])
            self.assertTrue(any("max-width: none" in line for line in r["overrides_css"]["rules"]))
            self.assertEqual((proj.theme / "overrides.css").read_bytes(), css_before)


# ---------------------------------------------------------------------------
# 5. CLI subprocess contracts
# ---------------------------------------------------------------------------

class PairingCliTests(unittest.TestCase):
    def test_catalog_autopack_and_parse_code(self) -> None:
        p = run_cli(ENTRY_SCRIPT, "catalog", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        cat = json.loads(p.stdout)
        self.assertTrue(cat["ok"])
        self.assertEqual(len(cat["styles"]), 6)

        p = run_cli(ENTRY_SCRIPT, "autopack", "--profile", "technical", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        choice = json.loads(p.stdout)["choice"]
        self.assertEqual(choice["style"], "technical-deepdive")
        self.assertEqual(choice["numbering"], "decimal")

        p = run_cli(ENTRY_SCRIPT, "autopack", "--profile", "does-not-exist", "--json")
        self.assertEqual(p.returncode, 2)
        err = json.loads(p.stdout)
        self.assertFalse(err["ok"])
        self.assertEqual(err["error"]["code"], "pairing_profile_unknown")
        self.assertEqual(p.stderr, "", "JSON mode must not leak error text to stderr")

        code = options.format_code(choice, "cli12345")
        p = run_cli(ENTRY_SCRIPT, "parse-code", code, "--expected-session", "cli12345", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["choice"], choice)

        p = run_cli(ENTRY_SCRIPT, "parse-code", code.replace("font=", "font=presetx"), "--json")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["error"]["code"], "pairing_code_invalid")

    def test_apply_cli_flags_and_set_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("CLI Apply", mode="quick", directory=td, language="zh-CN")
            p = run_cli(ENTRY_SCRIPT, "apply", str(proj.root), "--profile", "report", "--set", "accent=blue", "--json")
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            rec = json.loads(p.stdout)
            self.assertEqual(rec["effective"]["accent"], "#1456c8")
            self.assertEqual(rec["style"]["id"], "standard")
            self.assertFalse(rec["boundary"]["writes_content"])

            # Conflicting sources fail with exit 2.
            p = run_cli(ENTRY_SCRIPT, "apply", str(proj.root), "--profile", "report", "--choice", "{}", "--json")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["error"]["code"], "pairing_source_conflict")

            # Missing --from-receipt fails with stable code.
            p = run_cli(ENTRY_SCRIPT, "apply", str(proj.root), "--from-receipt", "--json")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["error"]["code"], "pairing_receipt_missing")

    def test_wait_timeout_exit_code_one(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("CLI Wait Timeout", mode="quick", directory=td)
            t0 = time.monotonic()
            p = run_cli(ENTRY_SCRIPT, "wait", str(proj.root), "--timeout", "0.8", "--json")
            elapsed = time.monotonic() - t0
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            data = json.loads(p.stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["status"], "unconfirmed")
            self.assertEqual(data["reason"], "timeout")
            self.assertGreaterEqual(elapsed, 0.7)

    def test_preview_cli_writes_pngs_outside_project_build(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "previews"
            p = run_cli(ENTRY_SCRIPT, "preview", "--profile", "report", "--out", str(out_dir), "--json", timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            data = json.loads(p.stdout)
            self.assertTrue(data["ok"])
            for key, fp in data["files"].items():
                self.assertTrue(Path(fp).is_file(), key)
                self.assertGreater(Path(fp).stat().st_size, 1000)
            self.assertEqual(data["meta"]["fonts"]["type3_count"], 0)
            self.assertEqual(data["meta"]["static"]["errors"], 0)

    def test_offline_cli_and_overwrite_protection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "offline.html"
            p = run_cli(ENTRY_SCRIPT, "offline", "--out", str(out_file), "--session-tag", "off12345", "--json", timeout=180)
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            data = json.loads(p.stdout)
            self.assertEqual(len(data["styles"]), 6)
            text = out_file.read_text(encoding="utf-8")
            self.assertIn(page_module.OFFLINE_MARKER, text)
            self.assertIn("connect-src 'none'", text)

            p2 = run_cli(ENTRY_SCRIPT, "offline", "--out", str(out_file), "--json")
            self.assertEqual(p2.returncode, 2)
            self.assertEqual(json.loads(p2.stdout)["error"]["code"], "pairing_output_exists")

            p3 = run_cli(ENTRY_SCRIPT, "offline", "--out", str(out_file), "--force", "--json", timeout=180)
            self.assertEqual(p3.returncode, 0, p3.stderr)

            bad_ext = Path(td) / "offline.txt"
            p4 = run_cli(ENTRY_SCRIPT, "offline", "--out", str(bad_ext), "--json")
            self.assertEqual(p4.returncode, 2)

    def test_argparse_errors_json_contract(self) -> None:
        for argv in (
            ("catalog", "--bogus-flag", "--json"),
            ("apply", "--json"),
            ("serve", "--port", "abc", "--json"),
            ("--json",),
        ):
            with self.subTest(argv=argv):
                p = run_cli(ENTRY_SCRIPT, *argv)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                data = json.loads(p.stdout)
                self.assertFalse(data["ok"])
                self.assertEqual(data["error"]["code"], "pairing_argument_invalid")
                self.assertEqual(p.stderr, "")
        # Without --json, usage errors stay on stderr (stdout empty, exit 2).
        p_plain = run_cli(ENTRY_SCRIPT, "apply")
        self.assertEqual(p_plain.returncode, 2)
        self.assertEqual(p_plain.stdout, "")
        self.assertIn("pairing_argument_invalid", p_plain.stderr)
        # --help still exits 0 with help text.
        p_help = run_cli(ENTRY_SCRIPT, "--help")
        self.assertEqual(p_help.returncode, 0)

    def test_serve_port_and_style_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Port Check", mode="quick", directory=td)
            for extra in (
                ("--port", "-1"),
                ("--port", "70000"),
                ("--port", "70000", "--foreground"),
                ("--port", "-5", "--foreground"),
            ):
                p = run_cli(ENTRY_SCRIPT, "serve", str(proj.root), *extra, "--no-browser", "--json")
                self.assertEqual(p.returncode, 2, extra)
                self.assertEqual(json.loads(p.stdout)["error"]["code"], "pairing_port_invalid")
                self.assertEqual(p.stderr, "")
            p_style = run_cli(ENTRY_SCRIPT, "serve", str(proj.root), "--style", "not-a-preset", "--no-browser", "--json")
            self.assertEqual(p_style.returncode, 2)
            self.assertEqual(json.loads(p_style.stdout)["error"]["code"], "pairing_style_unknown")
            st = json.loads(run_cli(ENTRY_SCRIPT, "status", str(proj.root), "--json").stdout)
            self.assertFalse(st["running"], "validation failures must never start a server")

            mod = load_cli_module()
            c1 = mod._initial_serve_choice(argparse.Namespace(profile=None, style="swiss-minimal"))
            self.assertEqual(c1["style"], "swiss-minimal")
            self.assertEqual(c1["font"], "preset")
            c2 = mod._initial_serve_choice(argparse.Namespace(profile="report", style="editorial"))
            self.assertEqual(c2["style"], "editorial")
            self.assertEqual(c2["density"], options.bundle_choice("report")["density"])
            self.assertEqual(c2["numbering"], options.bundle_choice("report")["numbering"])

    def test_offline_invalid_session_tag_rejected_fast(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "bad-tag.html"
            t0 = time.monotonic()
            p = run_cli(ENTRY_SCRIPT, "offline", "--out", str(out), "--session-tag", "BAD_TAG", "--json")
            self.assertLess(time.monotonic() - t0, 10.0, "session tag must fail before browser rendering")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["error"]["code"], "pairing_session_invalid")
            self.assertEqual(p.stderr, "")
            self.assertFalse(out.exists())

    def test_parse_code_file_variants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            choice = options.bundle_choice("academic")
            code = options.format_code(choice, "tag12345")
            good = Path(td) / "code.txt"
            good.write_text("Here is my pick:\n" + code + "\n", encoding="utf-8")
            p_ok = run_cli(ENTRY_SCRIPT, "parse-code", "--file", str(good), "--expected-session", "tag12345", "--json")
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr + p_ok.stdout)
            self.assertEqual(json.loads(p_ok.stdout)["choice"], choice)
            self.assertEqual(p_ok.stderr, "")

            p_missing = run_cli(ENTRY_SCRIPT, "parse-code", "--file", str(Path(td) / "missing.txt"), "--json")
            self.assertEqual(p_missing.returncode, 2)
            self.assertEqual(json.loads(p_missing.stdout)["error"]["code"], "pairing_choice_file_missing")
            self.assertEqual(p_missing.stderr, "")

            bad = Path(td) / "bad.bin"
            bad.write_bytes(b"\xff\xfe\x80\x81 PDFM1 [tag12345]\n")
            p_bad = run_cli(ENTRY_SCRIPT, "parse-code", "--file", str(bad), "--json")
            self.assertEqual(p_bad.returncode, 2)
            err = json.loads(p_bad.stdout)
            self.assertFalse(err["ok"])
            self.assertEqual(err["error"]["code"], "pairing_code_invalid")
            self.assertEqual(err["error"]["details"]["reason"], "format")
            self.assertEqual(p_bad.stderr, "")

    def test_preview_relative_out_returns_absolute_paths(self) -> None:
        rel_name = f"pdfm-pairing-relout-{os.getpid()}-{int(time.time())}"
        base = Path(tempfile.gettempdir()).resolve()
        try:
            p = run_cli(ENTRY_SCRIPT, "preview", "--profile", "report", "--out", rel_name, "--json", timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            data = json.loads(p.stdout)
            self.assertTrue(Path(data["directory"]).is_absolute())
            self.assertTrue(str(Path(data["directory"])).startswith(str(base)))
            self.assertTrue(data["files"])
            for fp in data["files"].values():
                self.assertTrue(Path(fp).is_absolute())
                self.assertTrue(Path(fp).is_file())
        finally:
            import shutil
            shutil.rmtree(base / rel_name, ignore_errors=True)


class PairingWorkerLifecycleTests(unittest.TestCase):
    def test_closed_worker_uniformly_fails_pairing_worker_closed(self) -> None:
        w = _FakeWorker(delay=0.0)
        w.close()
        for choice in ({"style": "standard"}, {"style": "academic"}):
            t0 = time.monotonic()
            with self.assertRaises(PdfmError) as cm:
                w.render(choice, {}, timeout=10.0)
            self.assertEqual(cm.exception.code, "pairing_worker_closed")
            self.assertLess(time.monotonic() - t0, 1.0)

        w2 = _FakeWorker(delay=0.01)
        try:
            w2.render({"style": "standard"}, {}, timeout=5.0)  # warms cache
        finally:
            w2.close(timeout=5.0)
        for choice in ({"style": "standard"}, {"style": "swiss-minimal"}):
            t0 = time.monotonic()
            with self.assertRaises(PdfmError) as cm:
                w2.render(choice, {}, timeout=10.0)
            self.assertEqual(cm.exception.code, "pairing_worker_closed")
            self.assertLess(time.monotonic() - t0, 1.0)

    def test_close_during_inflight_and_queued_jobs_never_hangs_callers(self) -> None:
        w = _FakeWorker(delay=0.3)
        w.start(timeout=5.0)
        combos = [
            {"font": f, "density": d}
            for f in options.FONT_OPTIONS for d in options.DENSITY_OPTIONS
        ][:12]
        errors: list[Any] = []
        results: list[Any] = []
        lock = threading.Lock()

        def worker_call(c: dict[str, Any]) -> None:
            try:
                r = w.render(c, {}, timeout=30.0)
                with lock:
                    results.append(r)
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker_call, args=(c,)) for c in combos]
        for t in threads:
            t.start()
        time.sleep(0.08)  # first job executing, rest queued
        w.close(timeout=5.0)
        w.close(timeout=1.0)  # repeat close stays safe and joins
        for t in threads:
            t.join(timeout=3.0)
        self.assertFalse(any(t.is_alive() for t in threads), "a caller thread hung after close()")
        self.assertEqual(results, [])
        self.assertEqual(len(errors), len(combos))
        for exc in errors:
            self.assertIsInstance(exc, PdfmError)
            self.assertEqual(exc.code, "pairing_worker_closed")  # type: ignore[attr-defined]
        self.assertEqual(w._inflight, {})

    def test_queue_full_fails_fast_and_leaves_other_jobs_unharmed(self) -> None:
        gate = threading.Event()
        with mock.patch.object(render_module, "MAX_PENDING_JOBS", 1):
            w = _FakeWorker(gate=gate)
            w.start(timeout=5.0)
            outcomes: dict[str, Any] = {}

            def run_named(name: str, choice: dict[str, Any]) -> None:
                try:
                    outcomes[name] = ("ok", w.render(choice, {}, timeout=15.0))
                except BaseException as exc:  # noqa: BLE001
                    outcomes[name] = ("err", exc)

            ta = threading.Thread(target=run_named, args=("a", {"font": "yahei"}))
            tb = threading.Thread(target=run_named, args=("b", {"font": "dengxian"}))
            ta.start()
            time.sleep(0.15)  # A dequeued by worker (blocked on gate), queue slot free
            tb.start()
            time.sleep(0.15)  # B now occupies the single queue slot
            t0 = time.monotonic()
            with self.assertRaises(PdfmError) as cm:
                w.render({"font": "song-yahei"}, {}, timeout=15.0)
            self.assertEqual(cm.exception.code, "pairing_queue_full")
            self.assertLess(time.monotonic() - t0, 1.0)
            gate.set()
            ta.join(timeout=5.0)
            tb.join(timeout=5.0)
            w.close(timeout=5.0)
            self.assertFalse(ta.is_alive() or tb.is_alive())
            self.assertEqual(outcomes["a"][0], "ok")
            self.assertEqual(outcomes["b"][0], "ok")
            self.assertEqual(w._inflight, {})


    def test_sandbox_cleanup_retries_transient_lock_errors(self) -> None:
        fake_path = Path(tempfile.gettempdir()) / "pdfm-pairing-sbx-retry-unit-nonexistent"
        calls = {"n": 0}

        def flaky_rmtree(p: Any, ignore_errors: bool = False) -> None:
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("simulated Windows file lock")
            self.assertFalse(ignore_errors)

        with mock.patch.object(render_module.shutil, "rmtree", side_effect=flaky_rmtree), \
             mock.patch.object(render_module.time, "sleep", return_value=None):
            render_module._remove_tree_with_retry(fake_path)
        self.assertEqual(calls["n"], 3)
        self.assertFalse(fake_path.exists())

        # Persistent lock never raises out of cleanup (must not mask original render error).
        with mock.patch.object(render_module.shutil, "rmtree", side_effect=PermissionError("locked")), \
             mock.patch.object(render_module.time, "sleep", return_value=None):
            render_module._remove_tree_with_retry(fake_path)

    def test_init_failure_before_ready_wakes_start_and_render_immediately(self) -> None:
        import playwright.sync_api as pw_sync

        w = render_module.RenderWorker()
        t0 = time.monotonic()
        with mock.patch.object(pw_sync, "sync_playwright", side_effect=RuntimeError("playwright boom")):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(PdfmError) as cm:
                    w.render({"style": "standard"}, {}, timeout=10.0)
                w._thread.join(timeout=3.0)
            self.assertEqual(cm.exception.code, "browser_unavailable")
            self.assertLess(time.monotonic() - t0, 4.0, "init failure before _ready must not wait 45s/timeout")
            self.assertIn("playwright boom", w.init_error or "")
        w.close(timeout=5.0)
        self.assertFalse(w._thread.is_alive())
        self.assertEqual(w._inflight, {})

    def test_context_snapshots_assets_fonts_and_invalid_css_utf8(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Asset Font Snapshot", mode="quick", directory=td, language="zh-CN")
            img_path = proj.assets / "cover.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (120, 80), "#225588").save(img_path, format="PNG")
            proj.data["assets"] = {"cover_image": "assets/cover.png", "logo": "assets/cover.png", "cover_alt": "封面图"}
            proj.save()

            base_ctx = render_module.context_from_project(proj, language="zh-CN")
            self.assertEqual(base_ctx["assets"]["cover_image"], "assets/cover.png")
            self.assertIn("assets/cover.png", base_ctx["asset_files"])
            self.assertNotIn("封面图", list(base_ctx["asset_files"].values())[0])

            # NUL-containing or absurdly long non-path slot strings are skipped cleanly, never ValueError.
            proj.data["assets"]["bad_nul"] = "assets/\x00bad.png"
            proj.data["assets"]["too_long"] = "data:image/png;base64," + ("A" * 50000)
            proj.save()
            safe_ctx = render_module.context_from_project(proj, language="zh-CN")
            self.assertEqual(safe_ctx["asset_files"], base_ctx["asset_files"])
            proj.data["assets"].pop("bad_nul")
            proj.data["assets"].pop("too_long")
            proj.save()

            fonts_dir = proj.theme / "fonts"
            fonts_dir.mkdir(parents=True, exist_ok=True)
            font_src = Path("C:/Windows/Fonts/arial.ttf")
            if font_src.is_file():
                (fonts_dir / "test-arial.ttf").write_bytes(font_src.read_bytes())
                font_ctx = render_module.context_from_project(proj, language="zh-CN")
                self.assertIn("test-arial.ttf", font_ctx["font_files"])
                self.assertTrue(font_ctx["has_fonts_dir"])
                self.assertNotEqual(font_ctx["theme_snapshot_hash"], base_ctx["theme_snapshot_hash"])

            # Asset slot change also invalidates the theme snapshot hash.
            proj.data["assets"]["cover_alt"] = "修改后的封面说明"
            proj.save()
            self.assertNotEqual(
                render_module.context_from_project(proj, language="zh-CN")["theme_snapshot_hash"],
                base_ctx["theme_snapshot_hash"],
            )

            # End-to-end render with assets slots present must not raise missing_asset errors.
            ctx = render_module.context_from_project(proj, language="zh-CN")
            w = render_module.RenderWorker()
            try:
                entry = w.render({"style": "standard"}, ctx, timeout=120)
                self.assertEqual(entry["meta"]["static"]["errors"], 0, entry["meta"]["static"])
                self.assertNotIn("missing_asset", entry["meta"]["static"]["codes"])
                self.assertGreater(len(entry["images"]["cover"]), 2000)
            finally:
                w.close(timeout=15)

            # Invalid UTF-8 overrides.css fails in context snapshot just like apply_choice.
            css_path = proj.theme / "overrides.css"
            css_path.write_bytes(b".ok { color: red; }\n\xff\xfe")
            with self.assertRaises(PdfmError) as cm:
                render_module.context_from_project(proj, language="zh-CN")
            self.assertEqual(cm.exception.code, "pairing_css_unsafe")


class PairingShutdownSafetyTests(unittest.TestCase):
    def _run_cmd_shutdown(self, mod: Any, proj: project_module.Project) -> dict[str, Any]:
        args = argparse.Namespace(project=str(proj.root), json=True)
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["pairing_tool.py", "shutdown", str(proj.root), "--json"]):
            with contextlib.redirect_stdout(buf):
                rc = mod.cmd_shutdown(args)
        self.assertEqual(rc, 0)
        return json.loads(buf.getvalue())

    def test_identity_mismatch_never_signals_and_keeps_or_clears_lock_correctly(self) -> None:
        mod = load_cli_module()
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Shutdown Safety", mode="quick", directory=td)
            base_lock = {
                "pid": 424242, "port": 43123, "url": "http://127.0.0.1:43123/",
                "session_id": "sess-mine", "admin_token": "adm-mine", "token": "tok",
            }

            # (a) Port answers with different session_id -> never kill, remove stale lock, stopped False.
            server_module.write_lock(proj, dict(base_lock))
            with mock.patch.object(server_module, "ping_server", return_value={"ok": True, "session_id": "sess-other", "pid": 424242}), \
                 mock.patch.object(server_module, "http_request_local") as http_m, \
                 mock.patch("os.kill") as kill_m:
                out = self._run_cmd_shutdown(mod, proj)
            self.assertFalse(out["stopped"])
            self.assertFalse(kill_m.called)
            self.assertFalse(http_m.called)
            self.assertFalse(server_module.lock_path(proj).exists())

            # (b) Same session_id but ping pid != lock pid -> never kill, remove stale lock.
            server_module.write_lock(proj, dict(base_lock))
            with mock.patch.object(server_module, "ping_server", return_value={"ok": True, "session_id": "sess-mine", "pid": 999999}), \
                 mock.patch("os.kill") as kill_m:
                out = self._run_cmd_shutdown(mod, proj)
            self.assertFalse(out["stopped"])
            self.assertFalse(kill_m.called)
            self.assertFalse(server_module.lock_path(proj).exists())

            # (c) Missing session_id in lock with live pid -> never kill, lock kept.
            server_module.write_lock(proj, {**base_lock, "session_id": None})
            with mock.patch.object(mod, "_pid_ended", return_value=False), \
                 mock.patch("os.kill") as kill_m:
                out = self._run_cmd_shutdown(mod, proj)
            self.assertFalse(out["stopped"])
            self.assertFalse(kill_m.called)
            self.assertTrue(server_module.lock_path(proj).exists())

            # (d) Transient initial ping timeouts + live pid + ping never matches -> no blind os.kill on None ping.
            server_module.write_lock(proj, dict(base_lock))
            with mock.patch.object(server_module, "ping_server", return_value=None), \
                 mock.patch.object(mod, "_pid_alive", return_value=True), \
                 mock.patch.object(mod, "_pid_ended", return_value=False), \
                 mock.patch.object(server_module, "http_request_local", side_effect=OSError("timeout")), \
                 mock.patch.object(mod.time, "sleep", return_value=None), \
                 mock.patch("os.kill") as kill_m:
                out = self._run_cmd_shutdown(mod, proj)
            self.assertFalse(out["stopped"])
            self.assertFalse(out["lock_removed"])
            self.assertFalse(kill_m.called)
            self.assertTrue(server_module.lock_path(proj).exists())

    def test_wrong_admin_token_falls_back_only_to_verified_pid(self) -> None:
        mod = load_cli_module()
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Wrong Admin Token", mode="quick", directory=td)
            pid = os.getpid() + 100000
            server_module.write_lock(proj, {
                "pid": pid, "port": 43124, "url": "http://127.0.0.1:43124/",
                "session_id": "sess-live", "admin_token": "wrong-adm",
            })
            alive_state = {"alive": True}

            def fake_kill(target_pid: int, sig: int) -> None:
                self.assertEqual(target_pid, pid)
                self.assertEqual(sig, signal.SIGTERM)
                alive_state["alive"] = False

            with mock.patch.object(server_module, "ping_server", side_effect=lambda *a, **k: (
                {"ok": True, "session_id": "sess-live", "pid": pid} if alive_state["alive"] else None
            )), \
                 mock.patch.object(mod, "_pid_alive", side_effect=lambda p: alive_state["alive"]), \
                 mock.patch.object(mod, "_pid_ended", side_effect=lambda p, port: not alive_state["alive"]), \
                 mock.patch.object(server_module, "http_request_local", return_value=(403, {"ok": False, "error": {"code": "forbidden_shutdown_token"}})), \
                 mock.patch("os.kill", side_effect=fake_kill) as kill_m:
                out = self._run_cmd_shutdown(mod, proj)
            self.assertTrue(out["stopped"], out)
            self.assertTrue(out["forced"])
            self.assertTrue(out["lock_removed"])
            self.assertEqual(kill_m.call_count, 1)

    def test_real_detached_server_ignores_foreign_pid_lock_and_wrong_admin_token(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Real Shutdown Guard", mode="quick", directory=td)
            sleeper = subprocess.Popen(
                [sys.executable, "-B", "-c", "import time; time.sleep(60)"],
                cwd=tempfile.gettempdir(),
            )
            try:
                s1 = run_cli(ENTRY_SCRIPT, "serve", str(proj.root), "--no-browser", "--json")
                self.assertEqual(s1.returncode, 0, s1.stderr + s1.stdout)
                info = json.loads(s1.stdout)
                real_lock = server_module.read_lock(proj)
                assert real_lock is not None

                # Lock with sleeper's pid instead of server pid: foreign port/pid, never kill either.
                server_module.write_lock(proj, {**real_lock, "pid": int(sleeper.pid)})
                sd = run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json")
                self.assertEqual(sd.returncode, 0)
                sdata = json.loads(sd.stdout)
                self.assertFalse(sdata["stopped"])
                self.assertIsNone(sleeper.poll(), "innocent sleeper must never be killed")
                self.assertIsNotNone(server_module.ping_server(info["port"], timeout=1.0))

                # Restore lock pid, corrupt admin_token: fallback stops only verified server pid, not sleeper.
                server_module.write_lock(proj, {**real_lock, "admin_token": "bogus-admin-token"})
                sd2 = run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json", timeout=30)
                self.assertEqual(sd2.returncode, 0, sd2.stdout + sd2.stderr)
                sdata2 = json.loads(sd2.stdout)
                self.assertTrue(sdata2["stopped"], sdata2)
                self.assertTrue(sdata2["forced"])
                self.assertTrue(sdata2["lock_removed"])
                self.assertIsNone(sleeper.poll())
                self.assertIsNone(server_module.ping_server(info["port"], timeout=1.0))
                self.assertFalse(server_module.lock_path(proj).exists())
            finally:
                run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json", timeout=20)
                if sleeper.poll() is None:
                    sleeper.terminate()
                    sleeper.wait(timeout=5)


# ---------------------------------------------------------------------------
# 6. Phase 2 detached serve / wait auto-wake / shutdown lifecycle
# ---------------------------------------------------------------------------

class PairingDetachedLifecycleTests(unittest.TestCase):
    def test_detached_serve_wait_wake_apply_and_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Detached Pairing", mode="quick", directory=td, language="zh-CN")
            proc_pid: int | None = None
            try:
                s1 = run_cli(ENTRY_SCRIPT, "serve", str(proj.root), "--no-browser", "--session-tag", "lc123456", "--json")
                self.assertEqual(s1.returncode, 0, s1.stderr + s1.stdout)
                info1 = json.loads(s1.stdout)
                self.assertTrue(info1["ok"])
                self.assertFalse(info1["reused"])
                self.assertIn("#token=", info1["url"])
                proc_pid = int(info1["pid"])

                # Second serve reuses the same live server.
                s2 = run_cli(ENTRY_SCRIPT, "serve", str(proj.root), "--no-browser", "--json")
                self.assertEqual(s2.returncode, 0)
                info2 = json.loads(s2.stdout)
                self.assertTrue(info2["reused"])
                self.assertEqual(info2["pid"], info1["pid"])
                self.assertEqual(info2["url"], info1["url"])
                for key in ("session_tag", "idle_seconds", "mode", "receipt_path", "lock", "base_url"):
                    self.assertIn(key, info2)
                    self.assertEqual(info2[key], info1[key])

                # status exposes running state and URL for session recovery.
                st = json.loads(run_cli(ENTRY_SCRIPT, "status", str(proj.root), "--json").stdout)
                self.assertTrue(st["running"])
                self.assertFalse(st["has_receipt"])
                self.assertIn("#token=", st["url"])

                # Start wait in background (the auto-wake primitive on auto-waking hosts).
                wp = subprocess.Popen(
                    [sys.executable, "-B", str(ENTRY_SCRIPT), "wait", str(proj.root), "--timeout", "60",
                     "--session-id", info1["session_id"], "--json"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                    cwd=tempfile.gettempdir(),
                )
                try:
                    time.sleep(0.8)
                    self.assertIsNone(wp.poll(), "wait should still be blocked before confirmation")
                    token = info1["url"].split("#token=", 1)[1]
                    origin = info1["base_url"].rstrip("/")
                    choice = options.bundle_choice("consulting")
                    st_p, prev = http_json(info1["port"], "POST", "/api/pairing/preview", body={"choice": choice},
                                           headers={"Origin": origin, "X-Pairing-Token": token}, timeout=120)
                    self.assertEqual(st_p, 200, prev)
                    st_c, conf = http_json(info1["port"], "POST", "/api/pairing/confirm", body={
                        "config_hash": prev["config_hash"], "event_id": "ev-detach-1", "round": 1,
                    }, headers={"Origin": origin, "X-Pairing-Token": token}, timeout=30)
                    self.assertEqual(st_c, 200, conf)
                    wout, werr = wp.communicate(timeout=20)
                    self.assertEqual(wp.returncode, 0, wout + werr)
                    wdata = json.loads(wout)
                    self.assertEqual(wdata["status"], "confirmed")
                    self.assertEqual(wdata["receipt"]["choice"], choice)
                finally:
                    if wp.poll() is None:
                        wp.kill()
                        wp.wait(timeout=5)

                # Apply from receipt on Quick: no spec/confirm/build writes.
                ap = run_cli(ENTRY_SCRIPT, "apply", str(proj.root), "--from-receipt", "--json")
                self.assertEqual(ap.returncode, 0, ap.stdout + ap.stderr)
                arec = json.loads(ap.stdout)
                self.assertEqual(arec["style"]["id"], "consulting-decision")
                self.assertTrue(arec["content_plan"]["cover"]["wanted"])
                self.assertEqual(list(proj.confirm.glob("*.json")), [])
                self.assertFalse((proj.root / "design_spec.md").exists())
                self.assertFalse(proj.draft_pdf.exists())
                # Audit log has entries and never contains the browser capability token.
                log_text = (proj.validation / "workflow.log").read_text(encoding="utf-8")
                self.assertIn("pairing_tool.py", log_text)
                self.assertNotIn(token, log_text)

                # Shutdown via CLI (admin token path), lock removed, idempotent, no forced kill needed.
                sd = run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json")
                self.assertEqual(sd.returncode, 0, sd.stdout + sd.stderr)
                sd_data = json.loads(sd.stdout)
                self.assertTrue(sd_data["ok"])
                self.assertTrue(sd_data["stopped"], sd_data)
                self.assertFalse(sd_data["forced"], "admin-token shutdown must succeed politely")
                self.assertTrue(sd_data["lock_removed"])
                deadline = time.time() + 8
                while time.time() < deadline and server_module.ping_server(info1["port"], timeout=0.5) is not None:
                    time.sleep(0.15)
                self.assertIsNone(server_module.ping_server(info1["port"], timeout=0.5))
                self.assertIsNone(server_module.read_lock(proj))
                sd2 = run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json")
                self.assertEqual(sd2.returncode, 0)
            finally:
                run_cli(ENTRY_SCRIPT, "shutdown", str(proj.root), "--json", timeout=20)
                if proc_pid is not None:
                    # Only clean up the exact PID we spawned if it is still one of our pairing servers.
                    if server_module.ping_server(int(info1["port"]) if "info1" in locals() else 0, timeout=0.3):
                        try:
                            os.kill(proc_pid, 9)
                        except OSError:
                            pass


# ---------------------------------------------------------------------------
# 7. Browser E2E under strict CSP (live page) and file:// (offline page)
# ---------------------------------------------------------------------------

class PairingBrowserE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"playwright unavailable: {exc}")
        cls.worker = render_module.RenderWorker()
        try:
            cls.worker.start()
        except PdfmError as exc:
            cls.worker.close()
            raise unittest.SkipTest(f"Chromium unavailable: {exc.message}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.worker.close(timeout=15)

    def test_live_page_strict_csp_confirm_and_code_parity(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        with tempfile.TemporaryDirectory() as td:
            proj = project_module.init("Browser Live E2E", mode="quick", directory=td, language="zh-CN")
            srv = server_module.make_server(
                proj, port=0, token="e2e-page-token", admin_token="e2e-admin",
                initial_choice=options.bundle_choice("editorial"),
                idle_seconds=0, session_tag="e2e12345", worker=self.worker,
            )
            th = threading.Thread(target=server_module.serve_forever_cleanly, args=(srv,), kwargs={"write_lock_file": False}, daemon=True)
            th.start()
            try:
                with sync_playwright() as pw:
                    browser = None
                    for spec in browser_module.candidates():
                        try:
                            browser = pw.chromium.launch(headless=True, **spec.launch)
                            break
                        except Exception:
                            continue
                    self.assertIsNotNone(browser, "no Chromium candidate launched")
                    try:
                        page = browser.new_page(viewport={"width": 1440, "height": 900})
                        errors: list[str] = []
                        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.goto(srv.url + "#token=e2e-page-token", wait_until="load")
                        # Fragment token scrubbed from URL after boot.
                        expect(page.locator("#confirmBtn")).to_be_enabled(timeout=60000)
                        self.assertEqual(page.evaluate("() => location.hash"), "")
                        self.assertEqual(page.input_value("#profileSel"), "editorial")
                        page.click("#autoBtn")
                        expect(page.locator("#styleCards .card.active")).to_contain_text("editorial")
                        page.locator('#densityChips [data-v="compact"]').click()
                        page.click("#langBtn")
                        self.assertEqual(page.input_value("#profileSel"), "editorial")
                        page.locator("#styleCards .card", has_text="technical-deepdive").click()
                        self.assertEqual(page.input_value("#profileSel"), "technical")
                        page.click("#resetBtn")
                        self.assertEqual(page.input_value("#profileSel"), "editorial")
                        self.assertEqual(page.evaluate("() => document.querySelectorAll('[style]').length"), 0)
                        # Code parity across every bundle.
                        for pid, bundle in options.BUNDLES.items():
                            js_code = page.evaluate("(c) => window.__pairingCodeFor(c)", bundle["fields"])
                            py_code = options.format_code(options.bundle_choice(pid), "e2e12345")
                            self.assertEqual(js_code, py_code, f"code mismatch for {pid}")
                        # Select AUTO consulting and confirm via UI.
                        page.select_option("#profileSel", "consulting")
                        expect(page.locator("#pagesWrap .page-card img").first).to_be_visible(timeout=60000)
                        expect(page.locator("#confirmBtn")).to_be_enabled(timeout=60000)
                        page.click("#confirmBtn")
                        expect(page.locator("#confirmBox")).to_be_visible(timeout=10000)
                        ui_code = page.text_content("#confirmCodeText")
                        rec = server_module.read_receipt(proj)
                        self.assertIsNotNone(rec)
                        self.assertEqual(rec["confirmation_code"], ui_code)
                        self.assertEqual(rec["choice"]["style"], "consulting-decision")
                        expect(page.locator("#profileSel")).to_be_disabled()
                        expect(page.locator("#autoBtn")).to_be_disabled()
                        page.reload()
                        expect(page.locator("#confirmBox")).to_be_visible()
                        expect(page.locator("#profileSel")).to_have_value("consulting")
                        expect(page.locator("#profileSel")).to_be_disabled()
                        page.click("#confirmBtn")
                        expect(page.locator("#profileSel")).to_be_enabled()
                        self.assertEqual(page.input_value("#profileSel"), "consulting")
                        self.assertEqual(page.evaluate("() => document.querySelectorAll('[style]').length"), 0)
                        self.assertEqual(errors, [], f"console errors on live page: {errors}")
                    finally:
                        browser.close()
            finally:
                srv.shutdown()
                th.join(timeout=5)
                srv.cleanup()
                srv.server_close()

    def test_offline_page_file_protocol_no_network_and_code(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        ctx = render_module.context_from_project(None, language="zh-CN")
        samples = {}
        for sid in ("standard", "swiss-minimal", "academic", "editorial", "technical-deepdive"):
            entry = self.worker.render(options.bundle_for_style(sid), ctx, include_jpeg=True, timeout=120)
            samples[sid] = {"jpegs": entry["jpegs"]}
        html_text = page_module.render_offline_page(
            lang="zh-CN", session_tag="off12345", samples=samples,
            initial_choice=options.bundle_choice("editorial"),
        )
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "offline.html"
            fp.write_text(html_text, encoding="utf-8", newline="\n")
            with sync_playwright() as pw:
                browser = None
                for spec in browser_module.candidates():
                    try:
                        browser = pw.chromium.launch(headless=True, **spec.launch)
                        break
                    except Exception:
                        continue
                self.assertIsNotNone(browser)
                try:
                    page = browser.new_page()
                    page_errors: list[str] = []
                    page.on("pageerror", lambda e: page_errors.append(str(e)))
                    page.goto(fp.as_uri(), wait_until="load")
                    expect(page.locator("#pagesHost .page-card img").first).to_be_visible(timeout=10000)
                    widths = page.evaluate("() => Array.from(document.querySelectorAll('#pagesHost img')).map(i => i.naturalWidth)")
                    self.assertTrue(all(w > 0 for w in widths))
                    # External network is blocked by connect-src 'none'.
                    blocked = page.evaluate("() => fetch('https://example.com/').then(() => 'allowed').catch(() => 'blocked')")
                    self.assertEqual(blocked, "blocked")
                    self.assertEqual(page.input_value("#profileSel"), "editorial")
                    self.assertEqual(page.locator('#profileSel option[value="consulting"]').count(), 0)
                    before = page.input_value("#codeArea")
                    page.click("#autoBtn")
                    self.assertEqual(page.input_value("#codeArea"), before)
                    page.select_option("#profileSel", "technical")
                    page.select_option("#sel_density", "relaxed")
                    page.select_option("#sel_numbering", "none")
                    page.select_option("#sel_toc_mode", "1")
                    choice = options.parse_code(page.input_value("#codeArea"))["choice"]
                    self.assertEqual(choice, dict(options.bundle_choice("technical"), density="relaxed",
                                                  numbering="none", toc_depth=1))
                    for size in options.COVER_SIZE_OPTIONS:
                        page.select_option("#sel_cover_size", size)
                        page.click("#langBtn")
                        self.assertEqual(page.input_value("#profileSel"), "technical")
                        updated = options.parse_code(page.input_value("#codeArea"))["choice"]
                        self.assertEqual(updated, dict(choice, cover_size=size))
                    page.select_option("#sel_cover_page", "0")
                    expect(page.locator("#sel_cover_size")).to_be_disabled()
                    expect(page.locator("#sel_cover_wrap")).to_be_disabled()
                    page.select_option("#sel_cover_page", "1")
                    self.assertEqual(page.input_value("#sel_cover_size"), "large")
                    # Switch style card to swiss-minimal, tweak selectors and read code.
                    page.locator("#styleCards .card", has_text="swiss-minimal").first.click()
                    self.assertEqual(page.input_value("#profileSel"), "swiss")
                    page.select_option("#sel_accent", "green")
                    page.select_option("#sel_toc_mode", "0")
                    code_text = page.input_value("#codeArea")
                    parsed = options.parse_code(code_text, expected_session="off12345")
                    self.assertEqual(parsed["choice"]["style"], "swiss-minimal")
                    self.assertEqual(parsed["choice"]["accent"], "green")
                    self.assertFalse(parsed["choice"]["toc_page"])
                    # AUTO profile dropdown also works.
                    page.select_option("#profileSel", "academic")
                    page.click("#autoBtn")
                    parsed2 = options.parse_code(page.input_value("#codeArea"), expected_session="off12345")
                    self.assertEqual(parsed2["choice"]["style"], "academic")
                    self.assertEqual(parsed2["choice"]["toc_depth"], 3)
                    self.assertEqual(page_errors, [], page_errors)
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
