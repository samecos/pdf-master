# PDF Master 实战验收缺陷与整改清单

> **本轮派工请看 [`0671e98` 复验与整改清单](visuals-and-delivery-recheck.md)。** 首轮 ISSUE-01 至 ISSUE-09 的整改记录保留在下方。补测发现的 ISSUE-10 至 ISSUE-21 单独跟踪，以下分组链接直达各批任务。

| 优先级 | 编号 | 处理范围 |
|---|---|---|
| P0 | [ISSUE-10 至 ISSUE-13](visuals-and-delivery-recheck.md#issue-10-发布失败却覆盖了上一版-pdf) | 发布失败回滚、预览切换图位、事实图误批、审阅后变更 |
| P1 | [ISSUE-14 至 ISSUE-19](visuals-and-delivery-recheck.md#issue-14-换图重建失败却声称分页已验证) | 重建结果、首次撤销、不锁定选项、密码混用、母版预览、柱图比例 |
| P2 | [ISSUE-20 至 ISSUE-21](visuals-and-delivery-recheck.md#issue-20-流程图的四个空框无法说明步骤) | 示例流程图标注、中文封面断行 |

## 首轮整改存档 · ISSUE-01 至 ISSUE-09

> **用途**：面向研发团队的缺陷跟踪与整改派工单，对应实施交接书 [visuals-and-delivery.md](visuals-and-delivery.md) 的验收核查结果。  
> **说明**：本文件为中文验收缺陷单，直接供开发团队逐项修复；如需按 [language.md](../rules/language.md) 纳入正式双语文档体系，可在整改合入时补充英文对应件并更新索引。

## 1. 评审基线与测试环境

| 项目 | 信息 |
|---|---|
| 验收基线提交 | `78cce4b`（2026-12-26） |
| 对照规范 | [docs/zh/visuals-and-delivery.md](visuals-and-delivery.md)（英文权威件：[docs/visuals-and-delivery.md](../visuals-and-delivery.md)） |
| 测试环境 | Windows 10/11 x64 · Python `3.11.9` · Playwright `1.63.0` · PyMuPDF `1.27.2.3` · HeadlessChrome `159.0.0.0` |
| 自检与单测基线 | `pdf_project.py doctor --json` 通过；`unittest` 全量 **204/204 通过**（耗时 `62.005s`） |
| 实战验收载体 | `projects/prismadesk-architecture-roadmap_20261226/`（16 页真实技术白皮书，含封面主图、2 张经 1 px 校验的 `chart_svg.py` 矢量图、1 张替换并锁定的高分辨率管线图、跨页重复表头附录表及三格式加密/水印交付批次） |

**整体判断**：P0（过期输入拒发）、B（离线图位匹配与 1 px 图表验算）、C（单图替换对比与锁定）及 D（多格式批次、AES-256 打开密码与 45° 中文短水印）的主体能力已打通；但在真实 16 页中文工程上仍暴露出 **3 个 P0 级回归/阻断/误报问题、5 个 P1 级测量/校验/文档缺口，以及 1 组 P2 级单测与防呆补强项**。以上问题已在本轮逐项整改，代码与测试项均已实测通过（见下方整改记录）。

### 2026-12-26 整改记录与实测结果

> 本轮已逐项修改代码、测试与文档，并完成实测回归。验证环境：Windows 11 · Python `3.11.9`（`python`；PATH 上的 `python3` 为缺少 Playwright 的 3.13）· Playwright `1.63.0` · PyMuPDF `1.27.2.3` · HeadlessChrome `159`。

**验证证据**

| 验证项 | 结果 |
|---|---|
| `pdf_project.py doctor --json` | 退出码 `0`，`ok: true`，依赖齐全、浏览器解析为 `chrome (channel chrome)` |
| `template_tool.py validate ".../templates/layouts/standard" --kind layout --json` | 退出码 `0`，`ok: true`，`problems: []` |
| `python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v` | **217/217 通过**（`OK`，耗时 `78.649s`） |
| 16 页白皮书副本 `quick-verify --watermark "内部审阅·仅供架构技术评审使用" --no-preview --json` | 退出码 `0`，`status: passed`，16 页，0 错误 0 警告 |
| 16 页白皮书副本 `render_pdf.py --plan delivery-plan.json --review --json` | 退出码 `0`，`schema: pdf-master-delivery-review/1`，`published: false`；`previews` 含无水印与 `内部审阅` 两个变体，各 16 页且拼版图/逐页目录均存在；`preview` 仍等于 `previews[0]`；`options` 引用对应预览；`exports/batches` 前后均为 2 个，未创建新批次 |

测试过程中首次并发运行白皮书渲染时曾出现 1 次 `test_07_cross_origin_and_token_guards` 的 Windows socket 瞬时错误（`WinError 10053`）；单独重跑通过，无并发负载下全量重跑 217/217 通过。

**实测中发现并修正的问题**

- 英文长水印 `Internal architecture review - not for distribution` 中，DengXian 将 ASCII 连字符 `-` 提取为 U+2010 `‐`，导致水印文本比对失败、方向未能记录，仍误报 `text_outside_margins`。已在 `postprocess.normalize_watermark_text()` 中折叠空白与连字符字形变体，后处理回读与 `checks_pdf._is_watermark_block()` 共用同一规范化。
- 回归用例自身两处设定修正：负 margin 测试由 `-22px` 调整为 `-48px`（使折叠后真正叠压，而非仅间距 2px）；低分辨率 DPI 测试增加 `figure[data-size="full"] img { width: 100%; }` 样式覆盖，使 500 px 图按全栏宽度渲染以验证 `image_low_resolution`。

| 编号 | 已完成整改 | 当前状态 |
|---|---|---|
| `ISSUE-01` | 校验外壳复用构建器 `_Slots`，对可选封面槽位执行空值/非空值双轮渲染；新增全部内置工作区遍历校验及 `standard` 有/无封面主图的应用构建测试。 | **已修复，实测通过** |
| `ISSUE-02` | 安全边距仅豁免文本、实际回读方向向量和页面中心均吻合的后处理水印；保留同名正文越界检测；暗底封面提亮水印；补长/短中英文水印及真实越界测试。 | **已修复，实测通过** |
| `ISSUE-03` | `text_overlap` 改用 `getClientRects()` 的真实行片段并排除 SVG；补跨行 `<code>`、`<strong>`、`<a>` 无误报及负 margin 真实叠压测试。 | **已修复，实测通过** |
| `ISSUE-04` | `content_overflow` 补齐 SVG 内部节点豁免；补内联 SVG `<text>` 与超宽 HTML `<pre>` 双向测试。 | **已修复，实测通过** |
| `ISSUE-05` | DOM 检查按 `content_box_mm()` 设置打印视口；补 1800 px 高分辨率图无误警告、500 px 低分辨率图仍报错及视口参数测试。 | **已修复，实测通过** |
| `ISSUE-06` | 可搜索 PDF 派生校验补 `StructTreeRoot` 与 `/Lang`；回执增加相应 `tagged` / `lang` 检查项，并补剥离结构树、改变语言的反向测试。 | **已修复，实测通过** |
| `ISSUE-07` | `--review` 为每种水印生成独立预览，新增 `previews` 并保留 `preview` 指向首项；各输出引用对应预览，补混合水印审阅且不创建批次的测试。 | **已修复，实测通过** |
| `ISSUE-08` | 已更新 `SKILL.md`、Quick/Guided 工作流、图位验证、浏览器预览、视觉审阅、Executor 图位契约、工具契约、产物归属、失败恢复及中英文交接书；无视觉能力时返回 `pending` 和逐页预览。 | 已同步（文档项，无自动化测试） |
| `ISSUE-09` | 新增同图双引用、第二处替换/裁切、前文变化后重开工程、锁定匹配、过期请求拒绝与撤销的一条龙测试；新增 `duplicate_toc` 与 `page_label_restart` 警告及用例。 | **已补齐，实测通过** |

---

## 2. 缺陷总览表

| 编号 | 严重度 | 所属模块 | 缺陷摘要 | 主要涉及文件 | 验证级别 |
|---|---|---|---|---|---|
| `ISSUE-01` | **P0** | A / 模板工具 | 内置 `standard` layout 工作区 `validate` 与 `apply` 失败（`cover_image` 缺失） | `scripts/template_tool.py`、`templates/layouts/standard/roster/cover.html` | 实测复现 |
| `ISSUE-02` | **P0** | A / D / 水印 | 长中文水印触发 `checks_pdf.py` 全正文页 `text_outside_margins` 阻断 | `scripts/pdfm/postprocess.py`、`scripts/pdfm/checks_pdf.py` | 实测复现 |
| `ISSUE-03` | **P0** | A / DOM 检查 | `text_overlap` 用 `getBoundingClientRect()` 误把同段跨行 `<code>`/`<strong>` 判为重叠错误 | `scripts/pdfm/checks_dom.py` | 实测复现 |
| `ISSUE-04` | **P1** | A / DOM 检查 | `content_overflow` 对内联 `<svg>` 内的 `<text>` 误报溢出错误 | `scripts/pdfm/checks_dom.py` | 实测复现 |
| `ISSUE-05` | **P1** | A / DOM 检查 | 打印态检查使用默认 `1280px` 屏幕视口测算图片有效 DPI，导致正常图误警告 | `scripts/pdfm/browser.py`、`scripts/pdfm/checks_dom.py` | 实测复现 |
| `ISSUE-06` | **P1** | D / 交付校验 | `_verify_searchable()` 未回读校验结构树 `StructTreeRoot` 与目录 `/Lang` | `scripts/pdfm/delivery.py` | 代码核验 |
| `ISSUE-07` | **P1** | D / 交付审阅 | `--review` 在多水印交付计划下仅预览首个输出的水印状态 | `scripts/pdfm/delivery.py` | 实测复现 |
| `ISSUE-08` | **P1** | A / 第 7 节文档 | 核心 Skill / Workflow 提示词未接入新命令，无视觉降级契约与交接书状态未同步 | `SKILL.md`、`workflows/`、`references/`、`docs/` | 代码核验 |
| `ISSUE-09` | **P2** | C / 测试与防呆 | 缺少同图双引用重分页锁定的一条龙单测与内置模板遍历校验；缺双倍目录与页码重启静态提示 | `scripts/tests/test_assets.py`、`test_core.py`、`checks_static.py` | 代码核验 |

---

## 3. 逐条缺陷详情与整改要求

### ISSUE-01（P0 · 回归）：内置 `standard` layout 工作区 `validate` 与 `apply` 失败

- **位置**：
  - `skills/pdf-master/templates/layouts/standard/roster/cover.html:6`
  - `skills/pdf-master/scripts/template_tool.py:65-70`（`SAMPLE_CONTEXT`）
  - `skills/pdf-master/scripts/template_tool.py:196-209`（`_validate_shell`）
- **复现步骤与实测输出**：
  ```powershell
  python skills/pdf-master/scripts/template_tool.py validate "D:/pdf-master/skills/pdf-master/templates/layouts/standard" --kind layout --json
  ```
  返回退出码 `1`；执行 `template_tool.py apply <project> --style ".../technical-deepdive" --layout ".../standard" --json` 返回退出码 `2`：
  ```json
  {
    "ok": false,
    "error": {
      "code": "template_invalid",
      "message": "layout workspace 'standard' has 1 problem(s).",
      "details": {
        "problems": [
          "cover.html: template error: 'dict object' has no attribute 'cover_image'"
        ]
      }
    }
  }
  ```
- **根因分析**：提交 `78cce4b` 在 `templates/layouts/standard/roster/cover.html:6` 新增了 `{% if assets.cover_image %}...{{ assets.cover_alt|e }}...{% endif %}`。虽然 `builder.py` 渲染时使用缺省返回空串的 `_Slots` 包装，但 `template_tool.py:69` 校验外壳时使用的 `SAMPLE_CONTEXT["assets"]` 仍是普通字典 `{"logo": ""}`，且第 `202` 行启用了 Jinja2 `StrictUndefined`，导致内置 `standard` layout 自身无法通过校验或被应用。现有 204 项单测未覆盖内置 layout 模板校验。
- **推荐修复方案**：
  1. 在 `template_tool.py` 的 `_validate_shell()`（或 `SAMPLE_CONTEXT`）中复用与 `builder.py` 一致的 `_Slots` 缺省空串映射（至少对 `assets`、`document`、`meta` 包装），同时显式涵盖可选槽位 `cover_image`、`cover_alt` 的空值与非空值两轮渲染检查。
  2. 在 `scripts/tests/test_core.py` 中新增测试：遍历 `templates/{styles,layouts,brands,decks}` 全部内置工作区并逐个断言 `validate_workspace()` 通过（零问题）。
- **回归验收标准**：
  - `template_tool.py validate ".../templates/layouts/standard" --kind layout --json` 返回退出码 `0`、`problems: []`；
  - `template_tool.py apply <tmp_project> --style ".../technical-deepdive" --layout ".../standard" --json` 返回退出码 `0`，且无 `assets.cover_image` 与有 `assets.cover_image` 两种封面均可正常构建渲染。

---

### ISSUE-02（P0 · 阻断）：长中文水印触发全正文页 `text_outside_margins` 阻断

- **位置**：
  - `skills/pdf-master/scripts/pdfm/postprocess.py:251-284`（`_draw_watermark`）
  - `skills/pdf-master/scripts/pdfm/checks_pdf.py:357-387`（safe area 检查）
- **复现步骤与实测输出**：
  在已通过 `quick-verify`（16 页、0 错误 0 警告）的临时工程副本上执行：
  ```powershell
  python skills/pdf-master/scripts/pdf_project.py quick-verify "<tmp_project>" --watermark "内部审阅·仅供架构技术评审使用" --no-preview --json
  ```
  返回退出码 `1`，`status: "failed"`，`failed_step: "pdf"`，`errors` 共 **15 条阻断性错误**（覆盖第 2–16 页全部正文页）：
  ```json
  {
    "code": "text_outside_margins",
    "severity": "error",
    "message": "Text on page 2 crosses the horizontal page margin.",
    "hint": "A bleed image can justify a warning; otherwise fix the overflowing block."
  }
  ```
  同样地，若在交付计划 `--plan` 中配置较长水印，会直接导致 `delivery_verify_failed` 而无法发布批次。
- **根因分析**：
  1. `postprocess.py:274` 将水印最大水平宽度设为 `max_width = rect.width * 1.15`（允许超过纸张宽度，更超出正文安全边距）。
  2. `checks_pdf.py:368-387` 的安全边距检查只豁免了页眉带与页脚带，没有识别或豁免 `postprocess.finalize()` 加盖的居中 45° 旋转水印文本块；因此只要水印字数稍长（旋转后外接 bbox 超出左右页边距 `1.5pt`），所有正文页都会被误判越界并阻断发布。
  3. **附加视觉观察**：在深色封面（`#152430`）上，当前固定暗红色半透明水印 `color=(0.72, 0.12, 0.12), opacity=0.14` 对比度偏弱；白底正文页清晰度良好。
- **推荐修复方案**：
  1. 在 `checks_pdf.py` 安全边距检查中传入或读取 `render["postprocess"].get("watermark")`（以及 `watermark_detail` 的角度/中心参数），精确豁免由后处理加盖的居中旋转水印文本块（避免简单按文本字符串全局豁免而漏掉真实正文越界）。更稳妥的做法是在 `page.get_text("dict")` 中同时核对文字归一化匹配、旋转方向向量 `dir` 与 `angle` 吻合、以及位置接近页面中心。
  2. 同步评估 `postprocess.py` 中的 `max_width` 与深色封面的水印可读性（可选：在封面暗底或低亮度背景上适当提亮水印色值/透明度，或提供水印样式配置）。
- **回归验收标准**：
  - 对临时工程分别使用短水印 `"内部审阅"`、长中文水印 `"内部审阅·仅供架构技术评审使用"` 与长英文水印执行 `quick-verify` 及 `render_pdf.py --plan`，均返回退出码 `0`、无 `text_outside_margins` 误报；
  - 故意在正文中放入真正越过页边距的文字块（含与水印同名文字但非旋转居中），`checks_pdf.py` 仍能准确报出 `text_outside_margins` 错误。

---

### ISSUE-03（P0 · 误报阻断）：`checks_dom.py` `text_overlap` 将同段跨行行内元素误判为重叠

- **位置**：`skills/pdf-master/scripts/pdfm/checks_dom.py:134-150`
- **复现步骤与实测输出**：
  在普通中文技术段落 `<p>` 中放入多个行内 `<code>` 或 `<strong>` 且其中任意元素刚好跨行换行时，例如：
  ```html
  <p>PrismaDesk 在桌面端确立了保守的默认安全姿态：启动即处于 <code>RoleMode::ControllerOnly</code>——<strong>零入站 UDP 监听、零信令宿主注册、零局域网信标广播</strong>（仅被动监听发现包）。只有在显式传入 <code>--enable-host</code>、<code>--smoke-host</code>、<code>--console-host</code>、<code>--install-service</code> 或于设置页手动开启时，才启用桌面宿主接受入站连接，且 <code>--controller-only</code> 始终具有最高优先级。</p>
  ```
  运行 `quick-verify` 报出阻断性 `error`（白皮书初稿在 `sec-10`、`sec-30`、`sec-40` 共误报 **8 处** `text_overlap`）：
  ```json
  {
    "code": "text_overlap",
    "severity": "error",
    "message": "Two text elements overlap (4503px²).",
    "selector": "... > p:nth-of-type(9) > strong:nth-of-type(1) | ... > p:nth-of-type(9) > code:nth-of-type(3)"
  }
  ```
- **根因分析**：`checks_dom.py` 第 `137` 行调用 `el.getBoundingClientRect()` 获取的是整个跨行行内元素的最小外接大矩形（横跨整行宽度、覆盖多行高度）。当同一 `<p>` 内相邻两个 `<code>` 或 `<strong>` 折行到同一行左右两端或上下相邻行时，两个外接矩形的交集远超 `0.3 * smaller`，从而被误报为“文字重叠”。在真实排版中两者完全没有像素重叠。
- **推荐修复方案**：
  1. 收集文本包围盒时改用 `el.getClientRects()` 获取每一行片段的实际矩形（跳过宽高 `<= 1` 的空片段），仅当两个非祖孙元素各自某一行片段真正相交时才记为重叠。
  2. 可补充检查：对于 `tag === 'svg' || el.closest('svg')` 的图形元素，避免将其与 HTML 节点混入同一 `textBoxes`；对于同块级祖先内正常参与 inline flow 的相邻文本片段，以实际 line-box 矩形（排除行高轻微重叠）判定。
- **回归验收标准**：
  - 在 `test_core.py` 中新增测试：同一 `<p>` 内包含多个跨行折行的 `<code>`、`<strong>` 与 `<a>` 时，DOM 检查返回 `0` 个 `text_overlap`；
  - 故意使用负 margin 或 `position: relative` 让两段文字真正物理叠压时，仍能稳定报出 `text_overlap` 错误。

---

### ISSUE-04（P1 · 误报阻断）：`checks_dom.py` `content_overflow` 对内联 `<svg>` 内的 `<text>` 误报溢出

- **位置**：`skills/pdf-master/scripts/pdfm/checks_dom.py:86-90`（对比第 `127` 行 `text_clipped`）
- **复现步骤与实测输出**：
  在正文中放置合规的内联 `<svg class="diagram-svg" role="img" aria-label="..." viewBox="0 0 640 215">` 且内部含有正常居左/居中 `<text>` 标签时，运行 `quick-verify` 报出阻断性 `error`：
  ```json
  {
    "code": "content_overflow",
    "severity": "error",
    "message": "Element content is 348px wider than its box.",
    "selector": "... > figure:nth-of-type(1) > svg:nth-of-type(1) > text:nth-of-type(1)"
  }
  ```
- **根因分析**：`checks_dom.py:127` 的 `text_clipped` 已显式豁免 `tag !== 'svg' && !el.closest('svg')`，但第 `86-90` 行的 `content_overflow` 漏掉了相同豁免。在 Chromium 中，SVG `<text>` 子节点的 `clientWidth` / `scrollWidth` 语义与 HTML 盒模型不同，导致正常绘制在 `viewBox` 内部的 `<text>` 被误报溢出。
- **推荐修复方案**：在第 `88` 行条件中补齐 `tag !== 'svg' && !el.closest('svg')`（SVG 内部文字越界如需检测，应改用 `getBBox()` 对照 `svg.viewBox` 判断）。
- **回归验收标准**：
  - 含 `<text>` 的合规内联 `svg.diagram-svg` 与 `svg.chart-svg` 通过 `checks_dom.py` 零 `content_overflow` 误报；
  - 正常 HTML 块（如超宽 `<div>` / `<pre>` 内强制不换行）仍能准确触发 `content_overflow`。

---

### ISSUE-05（P1 · 测量偏差）：打印态 DOM 检查使用默认 `1280px` 视口计算图片有效 DPI

- **位置**：
  - `skills/pdf-master/scripts/pdfm/browser.py:112-121`（`open_page`）
  - `skills/pdf-master/scripts/pdfm/checks_dom.py:113-121, 218-226`
- **复现步骤与实测输出**：
  在 A4 纵向文档（纸宽 `210 mm`，左右页边距各 `18 mm`，正文实际可用宽度 `174 mm ≈ 6.85 in`）中放入一张 `1800 × 840 px` 的全栏宽度 PNG（`data-size="full"`）：
  - **真实打印有效分辨率**：`1800 / (174 / 25.4) ≈ 262.7 dpi`（远高于 `150 dpi` 下限）。
  - **实测 DOM 检查输出**：报 `image_resolution_warning`：`"Image renders at 138 dpi, below the configured minimum."`（恰好等于 `1800 / (1250 / 96)`）。
- **根因分析**：`browser.open_page()` 使用 Playwright 默认 `1280 × 720 px` 视口，`print_media=True` 仅调用 `emulate_media(media="print")`，并不会把浏览器视口宽度自动收缩到 CSS `@page` 声明的纸张内容宽度；`document.html` 的 `main.document` 没有显式宽度约束，导致图片被拉伸到近 `1250 px` 来测算 DPI。同理，`unbreakable_too_tall` 与行宽折行（乃至 `text_overlap`）在 `1280 px` 下的高度/换行也与真实 A4 排版不一致。
- **推荐修复方案**：
  在 `checks_dom.run()` 调用 `open_page()` 时，按 `tokens_module.content_box_mm(tokens)` 计算并设置 `viewport={"width": round(width_mm * 96 / 25.4), "height": round(height_mm * 96 / 25.4)}`（并给 `open_page` 增加可选 `viewport` 参数，避免影响其他调用方）。
- **回归验收标准**：
  - A4 全栏宽度 `1800 px` PNG 在 `data-size="full"` 下实测上报 `>= 250 dpi`，无 `image_resolution_warning`；
  - 低分辨率图（如 `500 px` 宽放满全栏 ≈ `73 dpi`）仍能稳定报出 `image_low_resolution` 错误。

---

### ISSUE-06（P1 · 校验遗漏）：`delivery.py` `_verify_searchable()` 未校验 `StructTreeRoot` 与 `/Lang`

- **位置**：`skills/pdf-master/scripts/pdfm/delivery.py:544-576`
- **对照规范**：[visuals-and-delivery.md §6](visuals-and-delivery.md#6-d-让用户决定最终交付形式) 表格明确要求“可搜索 PDF”验收标准包含“检查字体嵌入以及已启用的书签、链接、页码标签和**结构树**”。
- **核验结果**：`_verify_searchable()` 已检查 `page_count`、`geometry`、`text`、`searchable`、`outline`、`page_labels`、`links`、`fonts`，但未检查目录节点下的 `StructTreeRoot` 与 `/Lang`（与 `checks_pdf.py:351-354` 不一致）。本次独立使用 PyMuPDF 回读 `prismadesk-architecture-read.pdf` 确认成品确实带有 `StructTreeRoot`（`xref`）且 `/Lang` 存在，但若加密重存或后处理异常丢弃结构树，批次交付校验不会拦下。
- **推荐修复方案**：
  在 `_verify_searchable()` 中补齐：
  - 若源草稿存在非 `null` 的 `StructTreeRoot`，断言交付 PDF 的 `StructTreeRoot` 亦非 `null`，记录 `"tagged"` 检查项；
  - 若源草稿存在非 `null` 的 `/Lang`，断言交付 PDF 的 `/Lang` 存在且一致，记录 `"lang"` 检查项。
- **回归验收标准**：在 `test_delivery.py` 中覆盖 `searchable-pdf` 回执包含 `"tagged"`，且若人为剥离测试 PDF 的 `StructTreeRoot` 会触发 `derived_output_invalid`。

---

### ISSUE-07（P1 · 体验/契约缺口）：`delivery.py` `--review` 在多水印计划下仅预览首个输出

- **位置**：`skills/pdf-master/scripts/pdfm/delivery.py:792-815`
- **复现与实测输出**：
  交付计划包含 3 个输出（第 1 项无水印 `searchable-pdf`，第 2/3 项带 `"内部审阅"` 水印的 `image-pdf` 与 `page-images`），执行 `render_pdf.py <project> --plan delivery-plan.json --review --json`，回执为：
  ```json
  "preview": {
    "contact_sheet": "validation/preview/contact_sheet.png",
    "pages_dir": "validation/preview/pages",
    "pages": 16,
    "watermark": null,
    "draft_sha256": "4d0e77c19db..."
  }
  ```
- **根因分析**：`delivery.py:793` 写死了 `preview_variant = variants[plan["outputs"][0]["watermark"]]`，只生成了第 1 个输出对应水印变体的拼版预览。用户请求审阅多版本交付时，无法在确认发布前看到带水印版本的实际渲染效果。
- **推荐修复方案**：
  按 `_distinct_watermarks(plan["outputs"])` 为每个水印变体生成独立子目录下的预览图（例如 `validation/preview/variants/<render12>/contact_sheet.png`），在回执中新增 `previews: [{watermark, draft_sha256, contact_sheet, pages_dir, pages, files}, ...]`，同时保留原有 `preview` 字段指向首个变体以保持向后兼容；每个 `options[]` 条目可引用对应的 `preview` 摘要路径。
- **回归验收标准**：在 `test_delivery.py` 中测试混合无水印 + 有水印的 `--review` 调用，断言每种水印变体均有独立可读的 `contact_sheet.png`，且未创建任何 `exports/batches/` 目录。

---

### ISSUE-08（P1 · 文档与契约未同步）：Skill / Workflow 提示词及交接书状态滞后

- **核验结果**：提交 `78cce4b` 仅同步了 `scripts/README.md`、`references/artifact-ownership.md`、`workflows/governance/failure-recovery.md` 与 `docs/[zh/]html-pdf-mapping.md`，以下核心提示词与规范仍停留在基线 `fd4e01f` 口径：
  1. `skills/pdf-master/SKILL.md`：未提及 `figures` / `match-figures`、`figure_assets.py`、`render_pdf.py --plan / --deliver / --review` 与 `inputs_stale` 门控。
  2. `skills/pdf-master/workflows/profiles/quick-generate.md`：未接入多版本交付确认与图位绑定/锁定步骤。
  3. `skills/pdf-master/workflows/generate-pdf.md`：未说明 B/C/D 阶段分支。
  4. `skills/pdf-master/workflows/stages/verify-figures.md`：未接入 `chart_svg.py --verify` 与 `match-figures` 离线候选/人工复核门。
  5. `skills/pdf-master/workflows/stages/live-preview.md`：仍只描述只读批注，未说明浏览器上传暂存入口、`kind: "figure"` 请求与 `figure_assets.py request <id>` 应用闭环。
  6. `skills/pdf-master/workflows/stages/visual-review.md` 与 `skills/pdf-master/references/visual-review.md`：仍规定无视觉能力时直接停止，未落地 [visuals-and-delivery.md §3](visuals-and-delivery.md#3-a-让读者从封面到正文都读得顺) 要求的“标记视觉审阅待完成（`pending`）并提供逐页预览供人复核”，且输出 schema 缺少 `element` 与前后对比证据字段。
  7. `skills/pdf-master/references/executor-figures.md`：未说明稳定 `data-figure-id`、意图规则、`assets/figures.json` 唯一写入者与 `chart_svg.py --verify`。
  8. `docs/visuals-and-delivery.md` 与 `docs/zh/visuals-and-delivery.md` 开头仍写着“所列功能尚待开发”，建议改为“已实现（附本缺陷清单链接与已知问题）”。
- **推荐修复方案**：严格遵循 [docs/rules/language.md](../rules/language.md) 与 [docs/rules/rule-owners.md](../rules/rule-owners.md)，先更新英文权威文档（`SKILL.md`、`workflows/`、`references/`、`docs/visuals-and-delivery.md`），再同步中文翻译 `docs/zh/visuals-and-delivery.md`。

---

### ISSUE-09（P2 · 验收单测与作者防呆补强）

1. **C 阶段端到端单测补强**（`skills/pdf-master/scripts/tests/test_assets.py`）：  
   当前单测未完整串起交接书 §5 的全部验收步骤，建议补充一条龙测试：同一图片绑定两个图位 → 仅将第二处替换为竖图 → 修改前文触发重分页并重开工程 → 确认第一处未变、再跑 `match-figures` 后第二处仍保持焦点与锁定 → 旧预览 `draft_digest`/`expected_revision` 请求被拒 → 撤销后恢复上一版原图、裁切、署名与图注。
2. **全量内置模板校验回归测试**（`skills/pdf-master/scripts/tests/test_core.py`）：  
   遍历内置 `styles` / `layouts` / `brands` / `decks` 索引逐一运行 `validate_workspace()`，防止再次出现 `ISSUE-01` 类回归。
3. **两个作者易踩坑的静态防呆建议**（实战制作白皮书时真实遇到，可作为 `warning` 提示）：
   - **`duplicate_toc` 警告**：`shells/toc.html` 已自动渲染 `{{ toc }}`；若作者在 `role: toc` 的 `content/01-toc.md` 正文里同时写了 `<!-- pdfm:toc -->`，目录会被静默渲染**两遍**。建议在 `checks_static.py` 中报出提醒。
   - **页码标签重启提示**：当 `theme.json` 已定义 `page_labels` 规则（如 `chapter -> D, start: 1`）时，若作者在第一章 frontmatter 额外显式写入 `label: decimal`（而后续章保持 `inherit`），`pagemap.py` 会把第 1 章视作 `forced:decimal` 段、第 2 章切回 `role:chapter` 段，导致**第 2 章页码重新从 `1` 开始**。建议在 `checks_static.py` 或 `checks_pdf.py` 检测相邻同角色章节发生意外页码重启时发出警告。

---

## 4. 建议修复顺序与回归验证命令

1. **第一批（阻断与误报清零）**：先修 `ISSUE-01`、`ISSUE-02`、`ISSUE-03`、`ISSUE-04`、`ISSUE-05`，并补齐对应回归测试。
2. **第二批（交付严谨性与文档对齐）**：修复 `ISSUE-06`、`ISSUE-07`，同步更新 `ISSUE-08` 所列全部英文权威文档及中文翻译。
3. **第三批（端到端稳固性）**：补充 `ISSUE-09` 的一条龙单测与两项静态防呆警告。

修复完成后在仓库根目录执行以下验证（Windows 使用 `python` 3.11 环境）：

```powershell
# 1. 环境自检
python skills/pdf-master/scripts/pdf_project.py doctor --json

# 2. 内置 standard layout 校验回归（ISSUE-01）
python skills/pdf-master/scripts/template_tool.py validate "skills/pdf-master/templates/layouts/standard" --kind layout --json

# 3. 全量单元测试（含新增回归用例）
python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v

# 4. 长中文水印回归（ISSUE-02）——对临时副本运行，不应触发 text_outside_margins
python skills/pdf-master/scripts/pdf_project.py quick-verify "<tmp_project>" --watermark "内部审阅·仅供架构技术评审使用" --no-preview --json
```
