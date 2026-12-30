# -*- coding: utf-8 -*-
"""Self-contained HTML pages for live pairing and offline selection-code fallback.

Live pages carry a per-response CSP nonce for ``<style>`` and ``<script>`` and no
``'unsafe-inline'`` anywhere in ``style-src`` or ``script-src``: consequently the
markup and JavaScript never write ``style=`` attributes or ``.style`` properties,
using CSS class rules only. Offline pages embed pre-rendered PDF page pixels as
``data:image/jpeg`` URIs and ship ``connect-src 'none'`` in a meta CSP so a
``file://`` page cannot make any network connection at all.
"""

from __future__ import annotations

import html
import json
from typing import Any

from . import options

OFFLINE_MARKER = "<!-- pdfm:style-pairing-offline -->"

# Human-readable UI labels live here (rendered labels, not prompt wording).
# Selection at runtime follows the document/host language passed by the agent;
# English is the fallback when no translation exists.
STRINGS: dict[str, dict[str, Any]] = {
    "zh-CN": {
        "title": "风格搭配工作台",
        "subtitle": "真实 PDF 管线 + Chromium 渲染 · 非网页模拟图 · 仅监听 127.0.0.1",
        "loopback": "本地安全回环",
        "lang_toggle": "English",
        "auto_profile": "推荐搭配",
        "choose_profile": "选择搭配",
        "profile_labels": {
            "report": "报告与白皮书", "consulting": "咨询决策", "academic": "学术论文",
            "technical": "技术深潜", "editorial": "杂志长篇特稿", "swiss": "瑞士国际主义",
        },
        "font": "字体",
        "font_labels": {
            "preset": "随预设", "song-yahei": "宋体正文与雅黑标题", "dengxian": "等线",
            "yahei": "微软雅黑", "fangsong-yahei": "仿宋正文与雅黑标题", "arial-yahei": "Arial 与微软雅黑",
        },
        "offline": "离线版",
        "auto_btn": "AUTO 帮我配一套",
        "style_h": "1. 整体风格",
        "style_current": "随当前主题",
        "style_current_desc": "保留当前已安装的风格层或自由设计主题",
        "bundle_tag": "有推荐配套",
        "apply_bundle_for_style": "按推荐配套填入此风格",
        "font_h": "2. 字体搭配",
        "font_note": "已屏蔽宋体假粗、黑/楷/仿宋 700 逐字 Type3 与变量字体；以下均为静态粗体安全组合",
        "density_h": "3. 排版与编号",
        "density": "排版密度",
        "numbering": "章节编号",
        "accent": "强调色",
        "structure_h": "4. 封面、目录与书签",
        "cover_page": "封面页",
        "toc_page": "目录页",
        "bookmarks": "PDF 侧栏书签",
        "cover_size": "封面标题字号",
        "cover_wrap": "封面标题行宽",
        "opt_yes": "要",
        "opt_no": "不要",
        "follow_preset": "随预设",
        "density_standard": "标准 10.5pt/1.75",
        "density_compact": "紧凑 10pt/1.5",
        "density_relaxed": "宽松 11pt/1.85",
        "num_chinese": "第一章",
        "num_decimal": "数字 1",
        "num_none": "不编号",
        "size_compact": "紧凑 28pt",
        "size_balanced": "标准 34pt",
        "size_large": "大号 40pt",
        "wrap_preset": "随预设",
        "wrap_balanced": "均衡断行",
        "wrap_wide": "通栏宽行",
        "view_all": "并排总览",
        "view_cover": "封面",
        "view_toc": "目录",
        "view_ch1": "正文首页",
        "view_ch2": "次章首页",
        "not_included": "当前选择不包含此页面，正式文档将省略该分节。",
        "loading": "正在用真实 PDF 管线渲染预览…",
        "ready": "已更新",
        "stale": "参数已修改，正在等待重新预览…",
        "font_check_h": "字体嵌入与静态检查（当前预览 PDF 实测）",
        "token_diff_h": "相对应用预设后的 token 改动",
        "no_token_changes": "未额外覆盖 token：沿用风格/主题预设自带值。",
        "type0_ok": "全部静态 Type0 嵌入（Type 3 字体 = 0）",
        "type3_warn": "检测到 Type 3 字体，请检查字体组合",
        "copy_code": "复制选择码",
        "reset": "恢复初始搭配",
        "confirm": "确认使用这套",
        "reopen": "重新调整（开启新一轮）",
        "confirm_need_preview": "请先等当前参数预览出图后再确认",
        "confirmed_h": "已记录选择回执（工具自有目录，未改动正文与 confirm/）",
        "confirmed_code": "确认码",
        "confirmed_guided": "当前为 Guided 项目：agent 会把这份回执整理进对应阶段摘要，由你在聊天里确认后由 Strategist 写入 confirm/*.json（surface 仍为 chat）。",
        "confirmed_quick": "当前为 Quick 项目：agent 读取回执后应用主题并由 Executor 处理封面/目录分节，继续一遍创作，不创建 confirm/ 或 spec 文件。",
        "copied": "已复制选择码，可粘贴回对话",
        "copy_failed": "复制受限：请手动全选下方选择码复制",
        "page_prefix": "PDF 第 ",
        "page_mid": " 页",
        "printed_label": "印刷页码",
        "no_print_label": "无印刷页码",
        "ms_unit": "毫秒",
        "pages_label": "页数",
        "sec_unit": "秒",
        "round_label": "轮次",
        "switch_lang_hint": "切换界面语言",
        "offline_banner": "离线版只展示各风格的预渲染 PDF 样张。修改参数会更新选择码，实时预览请用在线工作台。",
        "offline_hint": "选好搭配后点「复制选择码」，把整行 PDFM1 选择码发回对话。",
        "offline_styles_note": "样张用示例正文展示推荐搭配。自定义参数请以选择码为准。",
        "footer_summary_labels": {
            "font": "字体", "density": "排版", "numbering": "编号", "accent": "强调",
            "cover": "封面", "toc": "目录", "bm": "书签",
        },
    },
    "en": {
        "title": "Style Pairing Workbench",
        "subtitle": "Real PDF pipeline + Chromium pages · 127.0.0.1 loopback only",
        "loopback": "Loopback secured",
        "lang_toggle": "中文",
        "auto_profile": "AUTO profile",
        "choose_profile": "Select a profile",
        "font": "Fonts",
        "offline": "Offline",
        "auto_btn": "Auto-pick for me",
        "style_h": "1. Base style",
        "style_current": "Keep current theme",
        "style_current_desc": "Keep the currently installed style layer or free-design theme",
        "bundle_tag": "bundle ready",
        "apply_bundle_for_style": "Fill recommended pairing for this style",
        "font_h": "2. Font pairing",
        "font_note": "Variable fonts and fake-bold / Type3 CJK weight stacks are excluded; static bold faces only.",
        "density_h": "3. Density & numbering",
        "density": "Density",
        "numbering": "Chapter numbering",
        "accent": "Accent colour",
        "structure_h": "4. Cover, contents & bookmarks",
        "cover_page": "Cover page",
        "toc_page": "Contents page",
        "bookmarks": "PDF bookmarks",
        "cover_size": "Cover title size",
        "cover_wrap": "Cover title width",
        "opt_yes": "Yes",
        "opt_no": "No",
        "follow_preset": "Preset",
        "density_standard": "Standard 10.5pt/1.75",
        "density_compact": "Compact 10pt/1.5",
        "density_relaxed": "Relaxed 11pt/1.85",
        "num_chinese": "Chapter word",
        "num_decimal": "Arabic 1",
        "num_none": "None",
        "size_compact": "Compact 28pt",
        "size_balanced": "Regular 34pt",
        "size_large": "Large 40pt",
        "wrap_preset": "Preset width",
        "wrap_balanced": "Balanced lines",
        "wrap_wide": "Full-column wide",
        "view_all": "Overview",
        "view_cover": "Cover",
        "view_toc": "Contents",
        "view_ch1": "Chapter 1",
        "view_ch2": "Chapter 2",
        "not_included": "Excluded by your current choice; this section will not be authored.",
        "loading": "Rendering real PDF preview…",
        "ready": "Updated",
        "stale": "Parameters changed; waiting for preview…",
        "font_check_h": "Font embedding & static checks (measured on this preview PDF)",
        "token_diff_h": "Token changes vs applied preset",
        "no_token_changes": "No extra token overrides; using the preset's own tokens.",
        "type0_ok": "All fonts embedded as static Type0 (Type 3 = 0)",
        "type3_warn": "Type 3 fonts detected; review the font combination",
        "copy_code": "Copy selection code",
        "reset": "Restore initial settings",
        "confirm": "Use this combination",
        "reopen": "Adjust again (new round)",
        "confirm_need_preview": "Wait for the current preview to render before confirming",
        "confirmed_h": "Selection receipt saved (tool-owned folder; content/ and confirm/ untouched)",
        "confirmed_code": "Confirmation code",
        "confirmed_guided": "Guided project: the agent will present this receipt in your stage confirmation in chat; Strategist writes confirm/*.json (surface: chat).",
        "confirmed_quick": "Quick project: the agent applies the theme, Executor handles cover/TOC sections, and single-pass authoring continues with no confirm/ or spec files.",
        "copied": "Selection code copied — paste it back into the chat",
        "copy_failed": "Clipboard blocked: select and copy the code manually",
        "page_prefix": "PDF page ",
        "page_mid": "",
        "printed_label": "printed label",
        "no_print_label": "no printed page number",
        "ms_unit": "ms",
        "pages_label": "pages",
        "sec_unit": "s",
        "round_label": "round",
        "switch_lang_hint": "Switch interface language",
        "offline_banner": "Offline previews show pre-rendered PDF samples. Adjustments update the selection code. Use the live workbench to render changes.",
        "offline_hint": "Choose a combination, click “Copy selection code” and paste the entire PDFM1 line in the chat.",
        "offline_styles_note": "These samples use example text and the recommended settings. The selection code includes your changes.",
        "footer_summary_labels": {
            "font": "Font", "density": "Density", "numbering": "Numbering", "accent": "Accent",
            "cover": "Cover", "toc": "Contents", "bm": "Bookmarks",
        },
    },
}

BASE_CSS = r"""
:root{--bg:#f3f5f8;--panel:#ffffff;--ink:#1c1e21;--muted:#5b6169;--line:#dfe3ea;--accent:#1456c8;--accent-soft:#eef4ff;--ok:#0b6e55;--ok-bg:#e8f5f0;--warn:#8a5a00;--warn-bg:#fdf3e0;--radius:10px}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 "Microsoft YaHei","PingFang SC",system-ui,sans-serif}
h1,h2,h3{margin:0;font-weight:700}
button,select,textarea{font:inherit}
header.top{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;background:var(--panel);border-bottom:1px solid var(--line);padding:12px 22px}
.brand h1{font-size:19px;display:inline-block;margin-right:10px}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;background:var(--ok-bg);color:var(--ok);font-size:12px;font-weight:700}
.badge-muted{background:#eef0f4;color:var(--muted)}
.top-controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.top-controls label{font-size:13px;color:var(--muted)}
select{padding:7px 10px;border:1px solid #d3d8e0;border-radius:8px;background:#fff;color:var(--ink)}
.btn{border:1px solid #cfd6e2;background:#fff;color:var(--ink);border-radius:8px;padding:8px 14px;cursor:pointer;font-weight:600}
.btn:hover{border-color:var(--accent)}
.btn-primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn-primary:disabled{background:#9db9e8;border-color:#9db9e8;cursor:not-allowed}
.btn-auto{background:var(--accent-soft);border-color:#c6d7f8;color:#123f96}
.btn:disabled,.chip:disabled{opacity:.6;cursor:not-allowed}
.btn-sm{padding:4px 10px;font-size:12px;border-radius:6px}
.banner{padding:10px 22px;font-size:12.5px;line-height:1.6;background:#fff8e8;color:#6a4b00;border-bottom:1px solid #f0e0b8}
.layout{display:grid;grid-template-columns:390px 1fr;align-items:start;min-height:calc(100vh - 116px)}
aside.sidebar{background:var(--panel);border-right:1px solid var(--line);padding:14px 16px 90px;max-height:calc(100vh - 116px);overflow:auto}
section.group{margin-bottom:18px}
.group-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.group-head h2{font-size:14.5px}
.hint{font-size:11.5px;color:var(--muted);margin:4px 0 8px;line-height:1.5}
.card{border:1.5px solid var(--line);border-radius:var(--radius);padding:9px 11px;margin-bottom:7px;cursor:pointer;background:#fff}
.card:hover{border-color:#b4c6ea}
.card.active{border-color:var(--accent);background:var(--accent-soft)}
.card-title{display:flex;align-items:center;justify-content:space-between;gap:8px}
.card-title b{font-size:13.5px}
.card-id{font-size:11px;color:var(--muted)}
.card-desc{font-size:11.5px;color:var(--muted);margin-top:3px;line-height:1.45;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.swatch{display:inline-block;font-size:16px;padding:0 6px;border-radius:5px;background:#f4f5f8;margin-right:8px;vertical-align:middle}
.swatch-h{font-size:12px;font-weight:700}
.tag{font-size:10.5px;padding:1px 6px;border-radius:5px;background:var(--ok-bg);color:var(--ok);white-space:nowrap}
.tag-blue{background:var(--accent-soft);color:var(--accent)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 8px}
.chip{border:1px solid #d3d8e0;background:#fff;border-radius:7px;padding:5px 10px;font-size:12.5px;cursor:pointer;color:var(--ink)}
.chip.active{border-color:var(--accent);background:var(--accent-soft);color:var(--accent);font-weight:700}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:middle}
.dot-blue{background:#1456c8}.dot-green{background:#0b6e55}.dot-burgundy{background:#b03a2e}.dot-preset{background:linear-gradient(135deg,#1456c8 50%,#0b6e55 50%)}
.lbl-small{font-size:12px;color:var(--muted);font-weight:600;margin:6px 0 2px}
main.stage{padding:16px 22px 96px;min-width:0}
.stage-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.tabs{display:flex;gap:6px;flex-wrap:wrap}
.tab{border:1px solid transparent;background:transparent;border-radius:8px;padding:6px 12px;cursor:pointer;font-size:13px;color:var(--ink)}
.tab.active{background:#1c1e21;color:#fff;font-weight:700}
.status-line{font-size:12px;color:var(--muted)}
.pages-wrap{background:#e6e9ef;border:1px solid var(--line);border-radius:14px;padding:20px 16px;min-height:540px;display:flex;flex-wrap:wrap;gap:20px;justify-content:center;align-content:flex-start;position:relative}
.page-card{display:flex;flex-direction:column;align-items:center;max-width:100%}
.page-card img{display:block;width:330px;max-width:100%;height:auto;background:#fff;border:1px solid #d5dae3;box-shadow:0 4px 16px rgba(20,30,50,.10)}
.pages-wrap.view-focus .page-card img{width:620px}
.empty-note{font-size:13px;color:var(--muted);padding:80px 20px;text-align:center}
.loading-pill{position:absolute;top:12px;left:12px;background:#1c1e21;color:#fff;padding:4px 12px;border-radius:999px;font-size:12px}
.hidden{display:none !important}
.info-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-top:16px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.panel h3{font-size:13.5px;margin-bottom:8px}
.kv{font-size:12.5px;line-height:1.65;color:var(--ink);word-break:break-all}
.ok-text{color:var(--ok);font-weight:700}
.warn-text{color:var(--warn);font-weight:700}
.diff-item{font-size:12px;padding:4px 0;border-bottom:1px dashed var(--line);word-break:break-all}
.code-line{font-family:Consolas,monospace;font-size:11.5px;background:#f6f7f9;border:1px solid var(--line);border-radius:6px;padding:8px;word-break:break-all;margin-top:6px;user-select:all}
.confirm-box{background:var(--ok-bg);border:1px solid #b7e2cf;border-radius:12px;padding:14px 18px;margin-bottom:14px}
.confirm-box h3{color:var(--ok);font-size:14.5px;margin-bottom:6px}
.confirm-code{display:inline-block;font-family:Consolas,monospace;font-size:22px;letter-spacing:2px;padding:3px 12px;background:#fff;border:1.5px dashed #9ad2ba;border-radius:8px;margin:4px 8px 4px 0}
footer.bottom{position:fixed;left:0;right:0;bottom:0;background:rgba(255,255,255,.97);border-top:1px solid var(--line);padding:10px 22px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;z-index:20}
.summary{font-size:12.5px;color:var(--muted);max-width:62vw}
footer .actions{display:flex;gap:8px}
select.compact-select{width:100%;margin-bottom:4px}
@media(max-width:980px){.layout{grid-template-columns:1fr}aside.sidebar{max-height:none;border-right:none;border-bottom:1px solid var(--line)}.summary{max-width:100%}}
"""


def _font_class_css() -> str:
    lines = []
    for fid, spec in options.FONT_OPTIONS.items():
        body = spec["body"] or '"Times New Roman", "SimSun", serif'
        head = spec["heading"] or '"Microsoft YaHei", "PingFang SC", sans-serif'
        weight = spec["weight"] or 700
        lines.append(f".sw-b-{fid}{{font-family:{body}}}")
        lines.append(f".sw-h-{fid}{{font-family:{head};font-weight:{weight}}}")
    return "\n".join(lines)


LIVE_BODY_HTML = r"""
<header class="top">
  <div class="brand">
    <h1 data-t="title">风格搭配工作台</h1>
    <span class="badge" data-t="loopback">本地安全回环</span>
    <span class="badge badge-muted" id="docBadge"></span>
    <div class="hint" data-t="subtitle"></div>
  </div>
  <div class="top-controls">
    <label for="profileSel" data-t="auto_profile">AUTO 画像</label>
    <select id="profileSel"></select>
    <button class="btn btn-auto" id="autoBtn" type="button" data-t="auto_btn">AUTO 帮我配一套</button>
    <button class="btn btn-sm" id="langBtn" type="button" data-t="lang_toggle">English</button>
  </div>
</header>
<div class="layout">
  <aside class="sidebar">
    <section class="group">
      <div class="group-head"><h2 data-t="style_h">1. 整体风格</h2></div>
      <div id="styleCards"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="font_h">2. 字体搭配</h2></div>
      <div id="fontCards"></div>
      <div class="hint" data-t="font_note"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="density_h">3. 排版与编号</h2></div>
      <div class="lbl-small" data-t="density"></div>
      <div class="chips" id="densityChips"></div>
      <div class="lbl-small" data-t="numbering"></div>
      <div class="chips" id="numberingChips"></div>
      <div class="lbl-small" data-t="accent"></div>
      <div class="chips" id="accentChips"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="structure_h">4. 封面、目录与书签</h2></div>
      <div class="lbl-small" data-t="cover_page"></div>
      <div class="chips" id="coverChips"></div>
      <div class="lbl-small" data-t="toc_page"></div>
      <div class="chips" id="tocChips"></div>
      <div class="lbl-small" data-t="bookmarks"></div>
      <div class="chips" id="bmChips"></div>
      <div class="lbl-small" data-t="cover_size"></div>
      <div class="chips" id="coverSizeChips"></div>
      <div class="lbl-small" data-t="cover_wrap"></div>
      <div class="chips" id="coverWrapChips"></div>
    </section>
  </aside>
  <main class="stage">
    <div class="confirm-box hidden" id="confirmBox">
      <h3 data-t="confirmed_h"></h3>
      <div>
        <span data-t="confirmed_code"></span>
        <span class="confirm-code" id="confirmCodeText"></span>
        <span class="kv" id="confirmHashText"></span>
      </div>
      <div class="kv" id="confirmHintText"></div>
    </div>
    <div class="stage-bar">
      <div class="tabs" id="viewTabs">
        <button class="tab active" data-view="all" type="button" data-t="view_all"></button>
        <button class="tab" data-view="cover" type="button" data-t="view_cover"></button>
        <button class="tab" data-view="toc" type="button" data-t="view_toc"></button>
        <button class="tab" data-view="chapter1" type="button" data-t="view_ch1"></button>
        <button class="tab" data-view="chapter2" type="button" data-t="view_ch2"></button>
      </div>
      <div class="status-line" id="statusLine"></div>
    </div>
    <div class="pages-wrap" id="pagesWrap">
      <div class="loading-pill hidden" id="loadingPill" data-t="loading"></div>
    </div>
    <div class="info-grid">
      <div class="panel">
        <h3 data-t="font_check_h"></h3>
        <div id="fontCheckBody" class="kv"></div>
      </div>
      <div class="panel">
        <h3 data-t="token_diff_h"></h3>
        <div id="tokenDiffBody" class="kv"></div>
      </div>
    </div>
  </main>
</div>
<footer class="bottom">
  <div class="summary" id="bottomSummary"></div>
  <div class="actions">
    <button class="btn" id="copyBtn" type="button" data-t="copy_code"></button>
    <button class="btn" id="resetBtn" type="button" data-t="reset"></button>
    <button class="btn btn-primary" id="confirmBtn" type="button" data-t="confirm" disabled></button>
  </div>
</footer>
"""

# Shared client helpers: CRC32 (IEEE), canonical selection code, token handling,
# escaping and small DOM builders. Pure class manipulation only (zero .style).
SHARED_JS = r"""
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c];});}
function crc32(str){
  if(!crc32.t){const t=crc32.t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=(c&1)?(0xEDB88320^(c>>>1)):(c>>>1);t[n]=c>>>0;}}
  const t=crc32.t;let c=0xFFFFFFFF;const b=new TextEncoder().encode(str);
  for(let i=0;i<b.length;i++)c=t[(c^b[i])&255]^(c>>>8);
  return ((c^0xFFFFFFFF)>>>0).toString(16).padStart(8,"0");
}
const CODE_FIELDS=["style","font","density","numbering","accent","cover","toc","bm","cs","cw"];
function codeBody(c){
  const m={style:c.style,font:c.font,density:c.density,numbering:c.numbering,accent:c.accent,
    cover:c.cover_page?"1":"0",toc:c.toc_page?String(c.toc_depth):"0",bm:c.bookmarks?"1":"0",cs:c.cover_size,cw:c.cover_wrap};
  return CODE_FIELDS.map(function(k){return k+"="+m[k];}).join("; ");
}
function formatCode(c,tag){const b=codeBody(c);return "PDFM1 ["+tag+"]: "+b+"; crc="+crc32(b);}
function t(k){return (STR[String(lang)].dict[k])!==undefined?STR[String(lang)].dict[k]:STR["en"][k]||k;}
function renderProfiles(bundles){
  // The selector identifies the current style's recommendation, even after
  // individual settings change. Only an explicit pick applies the bundle.
  const sel = document.getElementById("profileSel");
  const labels = STR[lang].profile_labels || {};
  sel.replaceChildren();
  for(const [id,bundle] of Object.entries(bundles)){
    sel.add(new Option(labels[id] || bundle.label, id));
    if(bundle.choice.style===S.choice.style) sel.value=id;
  }
  if(S.choice.style==="current"){
    const prompt = new Option(t("choose_profile"), "", true, true);
    prompt.disabled = true;
    sel.add(prompt, 0);
    sel.value = "";
  }
  sel.disabled = !!S.confirmed;
  document.getElementById("autoBtn").disabled = !!S.confirmed || !sel.value;
}
function coverSizes(){
  return [["preset",t("follow_preset")],["compact",t("size_compact")],
          ["balanced",t("size_balanced")],["large",t("size_large")]];
}
function chipRow(containerId, items, isActive, onPick){
  const box=document.getElementById(containerId);box.innerHTML="";
  for(const it of items){
    const b=document.createElement("button");b.type="button";b.className="chip"+(isActive(it)?" active":"");
    b.innerHTML=it.html||esc(it.label);
    b.setAttribute("data-v",String(it.v));
    b.onclick=()=>{if(!S.confirmed){onPick(it.v);renderControls();schedulePreview();}};
    box.appendChild(b);
  }
}
"""

LIVE_JS = r"""
const STR = __STRINGS__;
const BOOT = __BOOT__;
let lang = BOOT.lang in STR ? BOOT.lang : (String(BOOT.lang||"").toLowerCase().indexOf("zh")===0 ? "zh-CN" : "en");
if(BOOT.lang && String(BOOT.lang).toLowerCase().indexOf("zh")===0) lang="zh-CN";
const S = {
  choice: JSON.parse(JSON.stringify(BOOT.initial_choice)),
  renderedHash: null,
  rendering: false,
  confirmed: false,
  confirmation: null,
  round: 1,
  view: "all",
  reqSeq: 0,
  timer: null,
  lastEntry: null,
  token: "",
};
STR["zh-CN"].dict = STR["zh-CN"]; STR["en"].dict = STR["en"];
window.__pairingCodeFor = function(choice){return formatCode(choice, BOOT.session_tag);};

function readToken(){
  const h = String(location.hash||"").replace(/^#/,"");
  const params = new URLSearchParams(h);
  const fromHash = params.get("token");
  if(fromHash){
    try{sessionStorage.setItem("pdfm_pairing_token", fromHash);}catch(e){}
    try{history.replaceState(null, "", location.pathname);}catch(e){}
    S.token = fromHash;
  }else{
    try{S.token = sessionStorage.getItem("pdfm_pairing_token") || "";}catch(e){S.token="";}
  }
}

async function api(path, payload){
  const headers = {"Content-Type":"application/json"};
  if(S.token) headers["X-Pairing-Token"] = S.token;
  const res = await fetch(path, {method:"POST", headers:headers, body:JSON.stringify(payload||{})});
  let data = null;
  try{data = await res.json();}catch(e){data = {ok:false, error:{code:"http_error", message:"HTTP "+res.status}};}
  if(!res.ok){
    const err = (data && data.error) || {};
    throw new Error((err.code||("HTTP "+res.status)) + ": " + (err.message||""));
  }
  return data;
}

function renderControls(){
  document.querySelectorAll("[data-t]").forEach(function(el){
    const key = el.getAttribute("data-t");
    el.textContent = t(key);
  });
  const docBadge = document.getElementById("docBadge");
  docBadge.textContent = BOOT.page_format + " · " + (BOOT.title || "");
  renderProfiles(BOOT.bundles);
  document.getElementById("resetBtn").disabled = S.confirmed;
  document.querySelector(".sidebar").inert = S.confirmed;

  // Styles
  const sc = document.getElementById("styleCards"); sc.innerHTML = "";
  const curCard = document.createElement("div");
  curCard.className = "card"+(S.choice.style==="current"?" active":"");
  curCard.innerHTML = "<div class='card-title'><b>"+esc(t("style_current"))+"</b><span class='card-id'>current</span></div><div class='card-desc'>"+esc(t("style_current_desc"))+"</div>";
  curCard.onclick = ()=>{if(S.confirmed)return;S.choice.style="current";renderControls();schedulePreview();};
  sc.appendChild(curCard);
  for(const st of BOOT.styles){
    const card = document.createElement("div");
    card.className = "card"+(S.choice.style===st.id?" active":"");
    const hasB = BOOT.style_to_bundle[st.id] ? "<span class='tag tag-blue'>"+esc(t("bundle_tag"))+"</span>" : "";
    card.innerHTML = "<div class='card-title'><b>"+esc(st.name)+"</b>"+hasB+"</div><div class='card-id'>"+esc(st.id)+"</div><div class='card-desc'>"+esc(st.summary)+"</div>";
    card.onclick = ()=>{if(S.confirmed)return;S.choice.style=st.id;renderControls();schedulePreview();};
    if(BOOT.style_to_bundle[st.id]){
      const fill = document.createElement("button");
      fill.type="button"; fill.className="btn btn-sm";
      fill.textContent=t("apply_bundle_for_style");
      fill.onclick=(ev)=>{ev.stopPropagation(); if(S.confirmed)return; applyBundle(BOOT.style_to_bundle[st.id]);};
      card.appendChild(fill);
    }
    sc.appendChild(card);
  }

  // Fonts
  const fc = document.getElementById("fontCards"); fc.innerHTML = "";
  for(const f of BOOT.fonts){
    const card = document.createElement("div");
    card.className = "card"+(S.choice.font===f.id?" active":"");
    const sw = "<span class='swatch sw-b-"+f.id+"'>永国<span class='sw-h-"+f.id+"'>Aa</span></span>";
    const label = (STR[lang].font_labels || {})[f.id] || f.label;
    card.innerHTML = "<div class='card-title'><span>"+sw+"</span><span class='tag'>Type0</span></div><div class='card-desc'>"+esc(label)+"</div>";
    card.onclick = ()=>{if(S.confirmed)return;S.choice.font=f.id;renderControls();schedulePreview();};
    fc.appendChild(card);
  }

  chipRow("densityChips", [
    {v:"preset",label:t("follow_preset")},{v:"standard",label:t("density_standard")},
    {v:"compact",label:t("density_compact")},{v:"relaxed",label:t("density_relaxed")}
  ], x=>S.choice.density===x.v, v=>{S.choice.density=v;});

  chipRow("numberingChips", [
    {v:"preset",label:t("follow_preset")},{v:"chinese",label:t("num_chinese")},
    {v:"decimal",label:t("num_decimal")},{v:"none",label:t("num_none")}
  ], x=>S.choice.numbering===x.v, v=>{S.choice.numbering=v;});

  chipRow("accentChips", [
    {v:"preset",html:"<span class='dot dot-preset'></span>"+esc(t("follow_preset"))},
    {v:"blue",html:"<span class='dot dot-blue'></span>#1456c8"},
    {v:"green",html:"<span class='dot dot-green'></span>#0b6e55"},
    {v:"burgundy",html:"<span class='dot dot-burgundy'></span>#b03a2e"}
  ], x=>S.choice.accent===x.v, v=>{S.choice.accent=v;});

  chipRow("coverChips", [{v:true,label:t("opt_yes")},{v:false,label:t("opt_no")}],
    x=>S.choice.cover_page===x.v, v=>{S.choice.cover_page=v;});

  chipRow("tocChips", [
    {v:"2",label:(lang==="zh-CN"?"2 级目录":"Depth 2")},{v:"1",label:(lang==="zh-CN"?"仅 1 级":"Depth 1")},
    {v:"3",label:(lang==="zh-CN"?"3 级目录":"Depth 3")},{v:"0",label:(lang==="zh-CN"?"不要目录页":"No TOC page")}
  ], x=>{const cur=S.choice.toc_page?String(S.choice.toc_depth):"0";return cur===x.v;}, v=>{
    if(v==="0"){S.choice.toc_page=false;}else{S.choice.toc_page=true;S.choice.toc_depth=parseInt(v,10);}
  });

  chipRow("bmChips", [{v:true,label:t("opt_yes")},{v:false,label:t("opt_no")}],
    x=>S.choice.bookmarks===x.v, v=>{S.choice.bookmarks=v;});

  chipRow("coverSizeChips", coverSizes().map(([v,label])=>({v,label})),
    x=>S.choice.cover_size===x.v, v=>{S.choice.cover_size=v;});

  chipRow("coverWrapChips", [
    {v:"preset",label:t("wrap_preset")},{v:"balanced",label:t("wrap_balanced")},{v:"wide",label:t("wrap_wide")}
  ],
    x=>S.choice.cover_wrap===x.v, v=>{S.choice.cover_wrap=v;});

  document.querySelectorAll("#coverSizeChips button, #coverWrapChips button").forEach(function(btn){
    btn.disabled = !S.choice.cover_page;
  });
  updateBottomSummary();
  updateConfirmButton();
}

function applyBundle(pid){
  const b = BOOT.bundles[pid]; if(!b || S.confirmed) return;
  S.choice = JSON.parse(JSON.stringify(b.choice));
  renderControls();
  schedulePreview();
}

function updateBottomSummary(){
  const L = t("footer_summary_labels");
  const c = S.choice;
  const parts = [
    (c.style==="current"?t("style_current"):c.style),
    L.font+":"+c.font, L.density+":"+c.density, L.numbering+":"+c.numbering,
    L.accent+":"+c.accent, L.cover+":"+(c.cover_page?t("opt_yes"):t("opt_no")),
    L.toc+":"+(c.toc_page?("depth "+c.toc_depth):t("opt_no")), L.bm+":"+(c.bookmarks?t("opt_yes"):t("opt_no"))
  ];
  document.getElementById("bottomSummary").textContent = parts.join(" · ") + (lang==="zh-CN" ? (" · "+t("round_label")+" "+S.round) : (" · "+t("round_label")+" "+S.round));
}

function updateConfirmButton(){
  const btn = document.getElementById("confirmBtn");
  const box = document.getElementById("pagesWrap");
  document.getElementById("loadingPill").classList.toggle("hidden", !S.rendering);
  if(S.confirmed){
    btn.disabled = false;
    btn.textContent = t("reopen");
  }else{
    btn.disabled = S.rendering || !S.renderedHash;
    btn.textContent = S.renderedHash ? t("confirm") : t("confirm");
    btn.title = (!S.renderedHash && !S.rendering) ? t("confirm_need_preview") : "";
  }
  const st = document.getElementById("statusLine");
  if(S.confirmed){
    st.textContent = t("ready") + " · " + t("round_label") + " " + S.round;
  }else if(S.rendering){
    st.textContent = t("loading");
  }else if(S.lastEntry && S.renderedHash){
    const ms = S.lastEntry.meta.timings_ms || 0;
    st.textContent = t("ready") + " · " + ms + " " + t("ms_unit") + " · " + t("pages_label") + " " + S.lastEntry.meta.pages;
  }else{
    st.textContent = t("stale");
  }
}

function pageCardHtml(key, imgUrl){
  const e = S.lastEntry; if(!e) return "";
  const pn = e.meta.selected_pages[key];
  const lbl = e.meta.printed_labels[key] || "";
  const labelText = lbl ? (t("printed_label")+" "+lbl) : t("no_print_label");
  const keysMap = {cover:"view_cover",toc:"view_toc",chapter1:"view_ch1",chapter2:"view_ch2"};
  return "<div class='page-card'><img alt='"+esc(t(keysMap[key]))+"' src='"+esc(imgUrl)+"'><div class='card-desc'>"+esc(t(keysMap[key]))+" · "+esc(t("page_prefix"))+pn+esc(t("page_mid"))+" · "+esc(labelText)+"</div></div>";
}

function renderImages(){
  const wrap = document.getElementById("pagesWrap");
  wrap.classList.toggle("view-focus", S.view!=="all");
  document.querySelectorAll("#viewTabs .tab").forEach(function(b){b.classList.toggle("active", b.getAttribute("data-view")===S.view);});
  const loading = document.getElementById("loadingPill");
  wrap.innerHTML = "";
  wrap.appendChild(loading);
  loading.classList.toggle("hidden", !S.rendering);
  if(!S.lastEntry || !S.lastEntry.image_urls){
    wrap.insertAdjacentHTML("beforeend", "<div class='empty-note'>"+esc(S.rendering?t("loading"):t("stale"))+"</div>");
    return;
  }
  const urls = S.lastEntry.image_urls;
  const present = Object.keys(urls);
  const toShow = S.view==="all" ? present : (present.indexOf(S.view)>=0 ? [S.view] : []);
  if(!toShow.length){
    wrap.insertAdjacentHTML("beforeend", "<div class='empty-note'>"+esc(t("not_included"))+"</div>");
    return;
  }
  for(const k of toShow) wrap.insertAdjacentHTML("beforeend", pageCardHtml(k, urls[k]));
}

function renderInfo(){
  const body = document.getElementById("fontCheckBody");
  const diff = document.getElementById("tokenDiffBody");
  if(!S.lastEntry){body.textContent="";diff.textContent="";return;}
  const m = S.lastEntry.meta; const f = m.fonts;
  const typeLine = f.type3_count===0
    ? "<div class='ok-text'>"+esc(t("type0_ok"))+"</div>"
    : "<div class='warn-text'>"+esc(t("type3_warn"))+" ("+f.type3_count+")</div>";
  const fams = f.families.slice(0,10).map(esc).join(" · ");
  body.innerHTML = typeLine
    + "<div>"+esc(f.families.length)+" families: "+fams+"</div>"
    + "<div>"+esc(t("density"))+": "+m.body_size_pt+"pt / "+m.line_height+" · "+esc(t("numbering"))+": "+esc(m.numbering_chapter)+"</div>"
    + "<div>static: errors "+m.static.errors+", warnings "+m.static.warnings+(m.static.codes.length?(" ("+m.static.codes.map(esc).join(", ")+")"):"")+"</div>";
  if(!S.lastEntry.token_changes.length){
    diff.textContent = t("no_token_changes");
  }else{
    diff.innerHTML = S.lastEntry.token_changes.map(function(ch){
      return "<div class='diff-item'><code>"+esc(ch.path)+"</code>: <code>"+esc(JSON.stringify(ch.before))+"</code> → <code>"+esc(JSON.stringify(ch.after))+"</code></div>";
    }).join("");
  }
}

function schedulePreview(){
  S.renderedHash = null;
  updateConfirmButton();
  if(S.timer) clearTimeout(S.timer);
  S.timer = setTimeout(function(){runPreview();}, 160);
}

async function runPreview(){
  const seq = ++S.reqSeq;
  const sentChoice = JSON.parse(JSON.stringify(S.choice));
  S.rendering = true;
  renderImages();
  updateConfirmButton();
  try{
    const data = await api("/api/pairing/preview", {choice: sentChoice});
    if(seq !== S.reqSeq) return; // stale response must never overwrite newer state
    S.rendering = false;
    if(JSON.stringify(S.choice) !== JSON.stringify(sentChoice)){
      schedulePreview();
      return;
    }
    S.renderedHash = data.config_hash;
    S.lastEntry = data;
    S.lastEntry.image_urls = {};
    for(const k of Object.keys(data.images || {})){
      S.lastEntry.image_urls[k] = data.images[k];
    }
    renderImages();
    renderInfo();
    updateConfirmButton();
  }catch(err){
    if(seq !== S.reqSeq) return;
    S.rendering = false;
    S.renderedHash = null;
    updateConfirmButton();
    document.getElementById("statusLine").textContent = String(err.message||err);
  }
}

async function doConfirm(){
  if(S.confirmed){
    try{
      const r = await api("/api/pairing/reset", {round: S.round});
      S.round = r.round;
      S.confirmed = false;
      S.confirmation = null;
      document.getElementById("confirmBox").classList.add("hidden");
      renderControls();
      schedulePreview();
    }catch(err){document.getElementById("statusLine").textContent=String(err.message||err);}
    return;
  }
  if(!S.renderedHash || S.rendering) return;
  try{
    const eventId = "ev-" + Math.random().toString(16).slice(2) + "-" + Date.now().toString(36);
    const data = await api("/api/pairing/confirm", {
      config_hash: S.renderedHash, event_id: eventId, round: S.round
    });
    S.confirmed = true;
    S.confirmation = data.receipt;
    S.choice = data.receipt.choice;
    renderControls();
    document.getElementById("confirmBox").classList.remove("hidden");
    document.getElementById("confirmCodeText").textContent = data.receipt.confirmation_code;
    document.getElementById("confirmHashText").textContent = data.receipt.config_hash.slice(0,12) + "… · " + data.receipt_path;
    document.getElementById("confirmHintText").textContent = BOOT.mode === "guided" ? t("confirmed_guided") : t("confirmed_quick");
    updateConfirmButton();
  }catch(err){
    document.getElementById("statusLine").textContent = String(err.message||err);
  }
}

function copyText(text){
  if(navigator.clipboard && navigator.clipboard.writeText){
    return navigator.clipboard.writeText(text);
  }
  const ta = document.createElement("textarea");
  ta.value = text; document.body.appendChild(ta); ta.select();
  try{document.execCommand("copy");}catch(e){}
  document.body.removeChild(ta);
  return Promise.resolve();
}

function init(){
  readToken();
  S.token = S.token || "";
  document.getElementById("autoBtn").onclick = ()=>{if(!S.confirmed)applyBundle(document.getElementById("profileSel").value);};
  document.getElementById("profileSel").onchange = function(){applyBundle(this.value);};
  document.getElementById("langBtn").onclick = ()=>{lang = lang==="zh-CN" ? "en" : "zh-CN"; renderControls(); renderInfo(); if(S.lastEntry)renderImages(); updateConfirmButton();};
  document.getElementById("resetBtn").onclick = ()=>{if(S.confirmed)return;S.choice={...BOOT.initial_choice};renderControls();schedulePreview();};
  document.getElementById("confirmBtn").onclick = doConfirm;
  document.getElementById("copyBtn").onclick = async function(){
    const code = window.__pairingCodeFor(S.choice);
    await copyText(code);
    document.getElementById("statusLine").textContent = t("copied");
  };
  document.querySelectorAll("#viewTabs .tab").forEach(function(b){
    b.onclick = function(){S.view = b.getAttribute("data-view");renderImages();};
  });
  renderControls();
  // Restore server-side round (and an already-confirmed receipt on reload) so a
  // browser refresh never issues stale-round confirms.
  const hdrs = S.token ? {"X-Pairing-Token": S.token} : {};
  fetch("/api/session", {headers: hdrs}).then(function(r){return r.json();}).then(function(st){
    if(!st || typeof st.round !== "number") return;
    S.round = st.round;
    if(st.confirmed && st.receipt && !S.confirmed){
      S.confirmed = true;
      S.confirmation = st.receipt;
      S.choice = JSON.parse(JSON.stringify(st.receipt.choice));
      document.getElementById("confirmBox").classList.remove("hidden");
      document.getElementById("confirmCodeText").textContent = st.receipt.confirmation_code;
      document.getElementById("confirmHashText").textContent = String(st.receipt.config_hash || "").slice(0,12);
      document.getElementById("confirmHintText").textContent = BOOT.mode === "guided" ? t("confirmed_guided") : t("confirmed_quick");
    }
    renderControls();
    renderImages();
    updateConfirmButton();
  }).catch(function(){}).finally(schedulePreview);
}
init();
"""



OFFLINE_CSS_EXTRA = r"""
.sel-row{display:grid;grid-template-columns:minmax(94px, 34%) minmax(0,1fr);align-items:center;gap:8px;margin:6px 0}
.sel-row select{min-width:0}
.code-area{width:100%;height:96px;font-family:Consolas,monospace;font-size:12px;border:1px solid #d3d8e0;border-radius:8px;padding:8px;background:#f8f9fb}
"""

OFFLINE_JS = r"""
const STR = __STRINGS__;
const DATA = __DATA__;
STR["zh-CN"].dict = STR["zh-CN"]; STR["en"].dict = STR["en"];
let lang = (String(DATA.lang||"").toLowerCase().indexOf("zh")===0) ? "zh-CN" : "en";
const S = {choice: JSON.parse(JSON.stringify(DATA.initial_choice))};
window.__pairingCodeFor = function(choice){return formatCode(choice, DATA.session_tag);};
window.__offlineFetchAttempts = 0;

function renderAll(){
  const curStyle = S.choice.style;
  renderProfiles(DATA.bundles);
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-t]").forEach(function(el){el.textContent=t(el.getAttribute("data-t"));});
  document.getElementById("offBanner").textContent = t("offline_banner");
  document.getElementById("langBtn").textContent = t("lang_toggle");
  const cards = document.getElementById("styleCards"); cards.innerHTML = "";
  for(const sid of DATA.style_order){
    const st = DATA.styles[sid];
    const d = document.createElement("div");
    d.className = "card"+(sid===curStyle?" active":"");
    d.innerHTML = "<div class='card-title'><b>"+esc(st.name)+"</b><span class='card-id'>"+esc(sid)+"</span></div><div class='card-desc'>"+esc(st.summary)+"</div>";
    d.onclick = function(){
      S.choice = JSON.parse(JSON.stringify(st.bundle_choice));
      renderAll();
    };
    cards.appendChild(d);
  }
  const selDefs = [
    ["font", "font", DATA.fonts.map(f=>[f.id, (STR[lang].font_labels || {})[f.id] || f.label])],
    ["density", "density", [["preset",t("follow_preset")],["standard",t("density_standard")],["compact",t("density_compact")],["relaxed",t("density_relaxed")]]],
    ["numbering", "numbering", [["preset",t("follow_preset")],["chinese",t("num_chinese")],["decimal",t("num_decimal")],["none",t("num_none")]]],
    ["accent", "accent", [["preset",t("follow_preset")],["blue","#1456c8"],["green","#0b6e55"],["burgundy","#b03a2e"]]],
    ["cover_page", "cover_page", [["1",t("opt_yes")],["0",t("opt_no")]]],
    ["toc_mode", "toc_page", [["2",lang==="zh-CN"?"2 级":"Depth 2"],["1",lang==="zh-CN"?"1 级":"Depth 1"],["3",lang==="zh-CN"?"3 级":"Depth 3"],["0",t("opt_no")]]],
    ["bookmarks", "bookmarks", [["1",t("opt_yes")],["0",t("opt_no")]]],
    ["cover_size", "cover_size", coverSizes()],
    ["cover_wrap", "cover_wrap", [["preset",t("wrap_preset")],["balanced",t("wrap_balanced")],["wide",t("wrap_wide")]]],
  ];
  let box;
  for(const item of selDefs){
    const row = document.createElement("div"); row.className = "sel-row";
    const curKey = item[0];
    const group = {font:"fontSelectors", density:"selectors", cover_page:"structureSelectors"}[curKey];
    if(group){box = document.getElementById(group); box.replaceChildren();}
    let curVal;
    if(curKey==="cover_page") curVal = S.choice.cover_page ? "1" : "0";
    else if(curKey==="toc_mode") curVal = S.choice.toc_page ? String(S.choice.toc_depth) : "0";
    else if(curKey==="bookmarks") curVal = S.choice.bookmarks ? "1" : "0";
    else curVal = String(S.choice[item[1]]);
    let opts = "<select id='sel_"+curKey+"'>";
    for(const [ov, ol] of item[2]) opts += "<option value='"+ov+"'"+(String(ov)===String(curVal)?" selected":"")+">"+esc(ol)+"</option>";
    opts += "</select>";
    row.innerHTML = "<label for='sel_"+curKey+"'>"+esc(t(item[1]))+"</label>"+opts;
    if(curKey==="cover_size" || curKey==="cover_wrap") row.querySelector("select").disabled = !S.choice.cover_page;
    box.appendChild(row);
  }
  for(const item of selDefs){
    const curKey = item[0];
    document.getElementById("sel_"+curKey).onchange = function(){
      const v = this.value;
      if(curKey==="cover_page") S.choice.cover_page = v==="1";
      else if(curKey==="toc_mode"){S.choice.toc_page = v!=="0"; if(v!=="0") S.choice.toc_depth = parseInt(v,10);}
      else if(curKey==="bookmarks") S.choice.bookmarks = v==="1";
      else S.choice[item[1]] = v;
      renderAll();
    };
  }
  document.getElementById("stTitle").textContent = DATA.styles[curStyle].name + " (" + curStyle + ")";
  document.getElementById("stNote").textContent = t("offline_styles_note");
  const pages = DATA.styles[curStyle].pages;
  const show = [];
  if(S.choice.cover_page && pages.cover) show.push([pages.cover, t("view_cover")]);
  if(S.choice.toc_page && pages.toc) show.push([pages.toc, t("view_toc")]);
  if(pages.chapter1) show.push([pages.chapter1, t("view_ch1")]);
  if(pages.chapter2) show.push([pages.chapter2, t("view_ch2")]);
  let h = "";
  for(const [src, cap] of show) h += "<div class='page-card'><img src='"+src+"' alt='"+esc(cap)+"'><div class='card-desc'>"+esc(cap)+"</div></div>";
  document.getElementById("pagesHost").innerHTML = h || "<div class='empty-note'>"+esc(t("not_included"))+"</div>";
  document.getElementById("codeArea").value = window.__pairingCodeFor(S.choice);
  document.getElementById("copyStatus").textContent = "";
}

function applySelectedBundle(){
  const pid = document.getElementById("profileSel").value;
  const b = DATA.bundles[pid]; if(!b) return;
  S.choice = JSON.parse(JSON.stringify(b.choice));
  renderAll();
}
document.getElementById("profileSel").onchange = applySelectedBundle;
document.getElementById("autoBtn").onclick = applySelectedBundle;
document.getElementById("copyBtn").onclick = async function(){
  const txt = document.getElementById("codeArea").value;
  try{await navigator.clipboard.writeText(txt);}catch(e){
    const ta=document.getElementById("codeArea");ta.select();try{document.execCommand("copy");}catch(_e){}
  }
  document.getElementById("copyStatus").textContent = t("copied");
};
document.getElementById("langBtn").onclick = function(){lang = lang==="zh-CN"?"en":"zh-CN"; renderAll();};
renderAll();
"""


def _lang_key(lang: str | None) -> str:
    return "zh-CN" if str(lang or "").lower().startswith("zh") else "en"


def _safe_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")


def render_live_page(
    *,
    nonce: str,
    lang: str | None,
    session_tag: str,
    project_title: str,
    page_format: str,
    mode: str,
    initial_choice: dict[str, Any],
) -> str:
    """Render the live pairing page with per-response nonce CSP and pure classes."""
    styles = options.builtin_style_entries()
    bundles = {pid: {"label": b["label"], "choice": options.bundle_choice(pid)} for pid, b in options.BUNDLES.items()}
    boot = {
        "lang": _lang_key(lang),
        "session_tag": session_tag,
        "title": project_title,
        "page_format": page_format,
        "mode": mode,
        "initial_choice": options.normalize_choice(initial_choice),
        "styles": styles,
        "bundles": bundles,
        "style_to_bundle": dict(options.STYLE_TO_BUNDLE),
        "fonts": [{"id": k, "label": v["label"]} for k, v in options.FONT_OPTIONS.items()],
    }
    strings_js = {k: dict(v) for k, v in STRINGS.items()}
    script = SHARED_JS + "\n" + LIVE_JS
    script = script.replace("__STRINGS__", _safe_json(strings_js)).replace("__BOOT__", _safe_json(boot))
    title_str = "风格搭配工作台" if _lang_key(lang) == "zh-CN" else "Style Pairing Workbench"
    title_tag = html.escape(title_str)
    css = BASE_CSS + "\n" + _font_class_css()
    nonce_attr = html.escape(nonce, quote=True)
    return f"""<!DOCTYPE html>
<html lang="{html.escape(lang or 'en', quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_tag}</title>
<style nonce="{nonce_attr}">
{css}
</style>
</head>
<body>
{LIVE_BODY_HTML}
<script nonce="{nonce_attr}">
{script}
</script>
</body>
</html>
"""


def render_offline_page(
    *,
    lang: str | None,
    session_tag: str,
    samples: dict[str, dict[str, Any]],
    initial_choice: dict[str, Any] | None = None,
) -> str:
    """Render a file:// self-contained page embedding real PDF page JPEGs."""
    lang_key = _lang_key(lang)
    styles_payload: dict[str, Any] = {}
    order: list[str] = []
    for st in options.builtin_style_entries():
        sid = st["id"]
        sample = samples.get(sid)
        if not sample:
            continue
        order.append(sid)
        styles_payload[sid] = {
            "name": st["name"],
            "summary": st["summary"],
            "bundle_choice": options.bundle_for_style(sid),
            "pages": sample.get("jpegs", {}),
        }
    if not order:
        fail_offline_empty()
    default_choice = options.normalize_choice(initial_choice or options.bundle_choice("report"))
    if default_choice["style"] not in styles_payload:
        default_choice = options.bundle_for_style(order[0])
    data = {
        "lang": lang_key,
        "session_tag": session_tag,
        "styles": styles_payload,
        "style_order": order,
        "initial_choice": default_choice,
        "bundles": {
            pid: {"label": b["label"], "choice": options.bundle_choice(pid)}
            for pid, b in options.BUNDLES.items() if b["fields"]["style"] in styles_payload
        },
        "fonts": [{"id": k, "label": v["label"]} for k, v in options.FONT_OPTIONS.items()],
    }
    strings_js = {k: dict(v) for k, v in STRINGS.items()}
    script = SHARED_JS + "\n" + OFFLINE_JS
    script = script.replace("__STRINGS__", _safe_json(strings_js)).replace("__DATA__", _safe_json(data))
    title_tag = "PDF Master · 离线风格搭配（选择码回传）" if lang_key == "zh-CN" else "PDF Master · Offline Style Pairing (selection code)"
    offline_csp = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; font-src 'self' data:; base-uri 'none'; form-action 'none'"
    return f"""<!DOCTYPE html>
{OFFLINE_MARKER}
<html lang="{html.escape(lang_key, quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{offline_csp}">
<title>{html.escape(title_tag)}</title>
<style>
{BASE_CSS}
{_font_class_css()}
{OFFLINE_CSS_EXTRA}
</style>
</head>
<body>
<header class="top">
  <div class="brand">
    <h1 data-t="title"></h1>
    <span class="badge" data-t="offline"></span>
  </div>
  <div class="top-controls">
    <label for="profileSel" data-t="auto_profile"></label>
    <select id="profileSel"></select>
    <button class="btn btn-auto" id="autoBtn" type="button" data-t="auto_btn"></button>
    <button class="btn btn-sm" id="langBtn" type="button"></button>
  </div>
</header>
<div class="banner" id="offBanner"></div>
<div class="layout">
  <aside class="sidebar">
    <section class="group">
      <div class="group-head"><h2 data-t="style_h"></h2></div>
      <div id="styleCards"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="font_h"></h2></div>
      <div id="fontSelectors"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="density_h"></h2></div>
      <div id="selectors"></div>
    </section>
    <section class="group">
      <div class="group-head"><h2 data-t="structure_h"></h2></div>
      <div id="structureSelectors"></div>
    </section>
  </aside>
  <main class="stage">
    <div class="panel" id="mainPanel">
      <h3 id="stTitle"></h3>
      <p class="hint" id="stNote"></p>
    </div>
    <div class="pages-wrap" id="pagesHost"></div>
    <div class="panel">
      <h3 data-t="copy_code"></h3>
      <p class="hint" id="offlineHowTo" data-t="offline_hint"></p>
      <textarea class="code-area" id="codeArea" readonly></textarea>
      <div class="actions">
        <button class="btn btn-primary" id="copyBtn" type="button" data-t="copy_code"></button>
        <span class="hint" id="copyStatus"></span>
      </div>
    </div>
  </main>
</div>
<script>
{script}
</script>
</body>
</html>
"""


def fail_offline_empty() -> None:
    from pdfm.errors import fail

    fail("pairing_offline_empty", "No style samples were available to build the offline HTML.")
