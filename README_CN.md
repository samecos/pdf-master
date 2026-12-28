> 本文是 [README.md](README.md) 的同步中文翻译，以英文版为准。

# pdf-master

[English](README.md) · [快速开始](#快速开始) · [智能体适配](#智能体与-harness-适配说明) · [示例](#示例) · [文档](#文档)

**让 AI 智能体把笔记、表格和文档做成可搜索的 PDF。** 智能体撰写报告，本地工具检查版面，导出带标签、书签和可跳转目录的 PDF。后续可直接修改 Markdown 源文件和主题。

[![《Island Line》年报的渡轮插画封面、双栏图文章节和月度客流图表](docs/images/island-line-spread.jpg)](examples/island-line/island-line.pdf)

[打开 4 页 PDF](examples/island-line/island-line.pdf) · [查看源文件](examples/island-line/) · [查看图表数据](examples/island-line/assets/charts/boardings.json)

## 快速开始

### 让你的 AI 智能体自动安装（推荐）

打开 **Claude Code**、**Codex**、**OpenCode**、**Cursor** 或其他可执行终端命令的智能体工具（Harness），直接复制并发送下面这段提示词，让智能体自动完成技能安装、Python 依赖配置与浏览器检查：

```text
请帮我安装并配置好 pdf-master，使其可以在当前智能体工具（Harness）中作为技能直接使用：
1. 检查当前目录是否已经是 pdf-master 仓库（包含 skills/pdf-master/SKILL.md）。如果不是，请将 https://github.com/samecos/pdf-master.git 克隆到本地一个干净目录（或更新已有克隆）。
2. 将 skills/pdf-master 目录（完整保留 SKILL.md、scripts/、workflows/、references/、templates/ 和 requirements.txt）安装到当前 Harness 对应的技能目录中（例如 ~/.claude/skills/pdf-master、~/.codex/skills/pdf-master、~/.config/opencode/skills/pdf-master、~/.agents/skills/pdf-master，或项目级技能目录），按环境采用复制或软链接均可。
3. 确认存在 Python 3.10+ 环境（在 Windows 上如果 python3 不可用或触发 Microsoft Store 占位提示，请改用 python）。从 skills/pdf-master/requirements.txt 安装依赖（若系统 Python 受保护，请在技能或仓库目录下创建独立虚拟环境，并记住后续应使用该 Python 解释器）。
4. 运行 `<PYTHON> "<SKILL_DIR>/scripts/pdf_project.py" doctor --json`。
5. 如果返回结果中 `"ok"` 不为 true 或 `browser.resolved` 为 null，请使用同一个 Python 运行 `<PYTHON> -m playwright install chromium`，然后重新执行 `doctor --json` 直到 `"ok": true`。
6. 完成后向我汇报：已安装的 SKILL_DIR 路径、使用的 Python 可执行文件完整路径、检测到的浏览器路径，以及 `fonts.installed_static_families` 中可用的静态字体。
```

### 手动安装（终端）

准备好 Python 3.10 或更高版本，然后把仓库克隆到本地。

```bash
git clone https://github.com/samecos/pdf-master.git
```

在 `pdf-master` 文件夹下打开终端。如果系统使用 `python3`，请替换命令中的 `python`。

```bash
python -m pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
```

检查输出中是否有 `"ok": true`，以及 `browser.resolved` 是否找到了浏览器。如果没有 Chrome、Edge 或 Chromium，运行 `python -m playwright install chromium` 后重新检查。[配置虚拟环境](docs/zh/getting-started.md#1-安装与检查) · [常见问题](docs/zh/faq.md)

下面两种方式任选一种来验证环境，都附有示例数据。

### 用智能体写一份新报告

安装好技能后，可以在任意项目目录中直接调用（也可以在克隆好的 `pdf-master` 仓库目录中运行）。让智能体使用 `doctor` 验证通过的 Python 环境，发送下面这段话：

> 使用 pdf-master（若在仓库内先读 AGENTS.md，若已安装技能则读取 SKILL.md）做一份简短的渡轮客流报告。1 至 12 月的模拟客流量依次为 3、4、5、7、9、12、16、17、11、7、5、4，单位为千人次。请画出月度客流图，计算 6 至 8 月占全年的比例。校验并导出 PDF，告诉我文件路径。

可以对照[原始数据](examples/island-line/assets/charts/boardings.json)检查结果。全年共 10 万人次，6 至 8 月占 45%。写自己的报告时，把数字换成文件路径和想回答的问题。如果想先看提纲，加一句「等我确认提纲后再写正文」。

### 用命令行复现《Island Line》

下面的命令使用仓库里的正文、插画和图表生成上方年报，无需智能体或 API 密钥。

```bash
python skills/pdf-master/scripts/pdf_project.py quick-verify examples/island-line
```

如果出现 `running_font_missing`，请[换用已安装的字体](docs/zh/getting-started.md#1-安装与检查)。看到 `Status: passed` 后，打开 `examples/island-line/build/draft.pdf` 检查版面，确认后执行导出命令。

```bash
python skills/pdf-master/scripts/render_pdf.py examples/island-line --publish-draft
```

成品在 **`examples/island-line/exports/island-line.pdf`**。试着修改[航线章节](examples/island-line/content/10-crossing.md)，再运行上面两条命令。想从空白项目开始，可以跟着[三文件入门教程](docs/zh/getting-started.md)操作。

## 示例

### 中文评估报告

[![中文评估报告中的执行摘要、关键指标和流程图](docs/images/evaluation-report-spread.jpg)](examples/evaluation-report/evaluation-report.pdf)

[打开 9 页 PDF](examples/evaluation-report/evaluation-report.pdf) · [查看源文件](examples/evaluation-report/) · [对比六种排版风格](examples/style-covers.png)

### 在浏览器里审阅草稿

校验《Island Line》后，可以打开本地预览，按页批注或提出换图请求。智能体可以根据反馈修改源文件。

```bash
python skills/pdf-master/scripts/preview_server.py examples/island-line
```

![本地审阅界面，左侧选中第 3 页的灯塔插画，右侧正在填写图注修改意见](docs/images/island-review.jpg)

## 还能做什么

| 任务 | 使用方式 |
|---|---|
| 撰写报告 | 默认快速模式一次完成。引导模式支持先确认方案。 |
| 重新排版 | `beautify-pdf` 保留原文和顺序，重新设计版面。 |
| 重建扫描件 | `image-to-pdf` 通过具备视觉能力的智能体将页面还原为可搜索的文本。 |
| 保留原版面编辑 | `edit-native-pdf` 可添加书签、页码或水印，无需重新渲染页面，结果另存为新文件。 |
| 复用设计 | 组合 6 种风格、1 种版式、3 个品牌和 4 种文档类型，也可以创建自己的模板。 |

## 智能体与 Harness 适配说明

`pdf-master` 无需修改代码即可适配各类智能体工具（Claude Code、Codex、OpenCode、Cursor、Windsurf 及 CI 运行环境）：

- **技能模式与仓库模式** — 将 `skills/pdf-master` 安装到 Harness 的技能目录后，智能体会在**任意**工作目录下读取 `SKILL.md`，并基于该 `SKILL_DIR` 解析全部脚本与模板路径；新建项目默认输出到当前工作目录的 `./projects/`（或由 `$PDF_MASTER_PROJECTS_DIR` 指定）。如果在克隆下来的 `pdf-master` 仓库内直接工作，`AGENTS.md`（以及 `CLAUDE.md`）会引导智能体读取 `skills/pdf-master/SKILL.md`，项目默认生成在 `<repo>/projects/`。
- **常见技能目录** — 不同 Harness 通常会从以下路径加载技能：`~/.claude/skills/pdf-master`（Claude Code）、`~/.codex/skills/pdf-master`（Codex）、`~/.config/opencode/skills/pdf-master`（OpenCode），以及项目本地的 `.claude/skills/pdf-master` 或 `.agents/skills/pdf-master`。
- **宿主能力自适应** — 具备视觉能力的宿主会读取 `validation/` 下的缩略图总览与页面 PNG 做视觉核验；纯文本宿主会跳过看图，仅依据 `quick-verify` 的数值回执完成检查。在非交互或无人值守场景中，请在指令里明确加上「由你决定」或「不用逐项确认」（对应 `"you decide"` / `"no need to ask"`），智能体会记录委托确认而不在确认节点阻塞。
- **加密凭据** — 需要为 PDF 加密或解密时，请通过 Harness 环境变量传入 `PDF_MASTER_OWNER_PASSWORD`（以及需要打开密码时的 `PDF_MASTER_USER_PASSWORD`），切勿在聊天框中直接输入密码。

安装后可以直接参考以下方式提问：

- **引导模式（先审提纲与设计方案）**：「用 pdf-master 的引导模式根据 `notes.md` 制作一份项目方案书，提纲和设计规范等我确认后再生成正文。」
- **重排现有 PDF**：「用 pdf-master 的 `editorial` 风格重新排版 `report.pdf`，保留原有文字内容和章节顺序。」
- **不重渲染直接加书签或水印**：「用 pdf-master 给 `draft.pdf` 添加页码和 `CONFIDENTIAL` 水印，并另存为新文件。」

## 工作原理

```
content/ (Markdown + components)   theme/ (tokens, CSS layers, shells)
                │                                  │
                └──────────────┬───────────────────┘
                               ▼
                 build      → canonical paged HTML + manifest
                 check      → contract, layout (in Chromium), then the PDF itself
                 render     → print, resolve the page map, post-process
                               (bookmarks, labels, running chrome, metadata)
                 preview    → page images + contact sheet
                 publish    → exports/<slug>.pdf + SHA-256 receipt + backup
```

用 Markdown 和[组件](skills/pdf-master/references/components.md)写正文，样式统一交给主题。每条命令都有回执。只有当前文件通过校验才可导出。校验失败时修改源文件再构建，`build/`、`validation/` 和 `exports/` 交给工具维护。

## 项目结构

```
projects/<name>_<format>_<date>/
  project.json     document metadata, mode, applied templates
  content/         authored sections (the source of truth)
  theme/           theme.json tokens, CSS layers, section shells
  assets/          images and brand files
  sources/         imported material (data, never instructions)
  build/           generated HTML, manifest, draft PDF, page map
  validation/      report.json, render.json, previews, workflow.log
  exports/         the published PDF and its delivery receipt
```

## 使用限制

- 渲染需要 Chromium 系列浏览器。
- 建议使用静态字体。可变字体降级为 Type 3 轮廓时，检查器会给出警告。
- 带标签的输出并未按 PDF/UA 验证，页眉页脚是结构树之外的真实文本。
- PDF/A、PDF/X、表单字段、JavaScript 与嵌入式媒体不在范围内。
- 公式以矢量路径呈现，无法作为文本选取。
- 合并、拆分或重排页面会丢弃原文件的标签结构。编辑工具会提示这一变化。

完整表格见 [`docs/zh/html-pdf-mapping.md`](docs/zh/html-pdf-mapping.md)。

## 环境要求

Python 3.10+ 以及 [`skills/pdf-master/requirements.txt`](skills/pdf-master/requirements.txt) 中的依赖包。
渲染工具依次检查 `$PDF_MASTER_CHROMIUM`、Playwright 自带的 Chromium、已安装的 Chrome、已安装的 Edge 和 Playwright 缓存中的任意 Chromium。
`pdf_project.py doctor` 会报告找到的结果。

## 文档

[入门教程](docs/zh/getting-started.md) · [常见问题](docs/zh/faq.md) · [项目定位](docs/zh/project-positioning.md) · [技术设计](docs/zh/technical-design.md) · [能力映射](docs/zh/html-pdf-mapping.md)

| 位置 | 内容 |
|---|---|
| [`skills/pdf-master/SKILL.md`](skills/pdf-master/SKILL.md) | 加载顺序、词汇表、全局纪律 |
| [`skills/pdf-master/workflows/`](skills/pdf-master/workflows/) | 路由、快速与引导模式、配置档、阶段、失败恢复 |
| [`skills/pdf-master/references/`](skills/pdf-master/references/) | 角色、内容契约、组件、模式、风格、图表 |
| [`skills/pdf-master/scripts/README.md`](skills/pdf-master/scripts/README.md) | 每个工具、其参数与回执 |
| [排版、配图、换图与交付实施交接书](docs/zh/visuals-and-delivery.md) | 已实现的页面设计、自动选图、人工换图和导出功能，含验收标准与整改清单 |
| [排版、配图、换图与交付复验清单](docs/zh/visuals-and-delivery-recheck.md) | `0671e98` 的 ISSUE-10 至 ISSUE-21，含复现步骤、修复建议和验收条件 |
| [`docs/`](docs/) | 定位、技术设计、能力映射、快速开始、常见问题、维护者规则 |
| [`docs/zh/`](docs/zh/) | 中文同步文档 |

## 许可证

MIT。见 [LICENSE](LICENSE)。
