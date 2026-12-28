> 本文件是英文原件 [README.md](README.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# pdf-master

**面向 AI 智能体及其人类协作者的 PDF 生产工作流。**

pdf-master 是一个“技能”（skill）：一组契约、提示词与确定性的命令行工具，把任何支持智能体的运行环境（Claude Code、MCode、Codex、CI 任务等）中的智能体变成可靠的文档生产者。智能体负责推理并撰写内容；工具负责构建、渲染、检查与发布；人类在固定关卡上做决定。最终产物是一份真正的 PDF——文本可选、可搜索，字体已嵌入，带书签、可用的目录与页码——以及背后可编辑的工程。

[English](README.md) · [项目定位](docs/zh/project-positioning.md) · [技术设计](docs/zh/technical-design.md) · [能力映射](docs/zh/html-pdf-mapping.md)

## 为什么

大多数“AI 生成 PDF”的路径只通向两个结果：一页谁也搜不了、改不了的截图，或是一份没有结构、没有关卡、无法续做的 HTML 转 PDF 产物。pdf-master 采用生产流水线式的纪律：

- **受约束的中间语言。** 作者写 Markdown，加一套封闭的组件词汇表。不允许内联样式、原始颜色和网络资源。主题负责外观，内容负责含义。
- **机械性环节交给确定性工具，而不是提示词。** 构建、页码映射、书签、页面标签、检查与发布都是脚本，带回执 JSON 与稳定的退出码。
- **带证据的关卡。** 静态契约检查、浏览器实测的版面检查和针对渲染后 PDF 的检查在同一条命令中运行。发布环节会拒绝失败或已过期的报告。
- **状态存于文件。** 项目目录让之后的任何会话都能从 `project.json`、内容、报告与审计日志继续。
- **诚实的边界。** PDF 里包含什么、不包含什么，都会被测量并记录下来。

## 你会得到什么

| | |
|---|---|
| **路线** | 生成 PDF（默认快速模式，按需引导模式）· 创建模板 |
| **配置档** | `beautify-pdf`（文字 1:1，重新设计）· `image-to-pdf`（把页面图像重建为真实文本）· `edit-native-pdf`（编辑现有 PDF，不重新渲染） |
| **模板** | 6 种风格 · 1 种版式 · 3 个品牌 · 4 种文档类型，可作为相互独立的层组合 |
| **工具** | 项目生命周期、素材导入、构建、渲染、三级检查、预览、发布、图表、保源编辑、可选浏览器预览 |
| **输出** | 带标签的 PDF，含书签、目录、页面标签、页眉页脚、元数据与交付回执 |

## 快速开始

```bash
pip install -r requirements.txt          # plus Chrome, Edge or a Playwright Chromium

python skills/pdf-master/scripts/pdf_project.py doctor --json
python skills/pdf-master/scripts/pdf_project.py init demo --quick-generate --json
# init prints the project path, for example projects/demo_A4_20261226; use that path below
python skills/pdf-master/scripts/pdf_project.py meta <project> --set title="季度评估报告"
# author sections under <project>/content/
python skills/pdf-master/scripts/pdf_project.py quick-verify <project> --json
python skills/pdf-master/scripts/render_pdf.py <project> --publish-draft --json
```

在智能体运行环境中，把智能体指向 [`AGENTS.md`](AGENTS.md)；它会读取 [`SKILL.md`](skills/pdf-master/SKILL.md)，选择路线并按其执行。

一个已完成的示例位于 [`examples/evaluation-report/`](examples/evaluation-report/)。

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

每一步都是一条带回执的命令。`build/`、`validation/` 或 `exports/` 下的任何内容都不可手工编辑。

## 项目结构

```
projects/<name>_<date>/
  project.json     document metadata, mode, applied templates
  content/         authored sections (the source of truth)
  theme/           theme.json tokens, CSS layers, section shells
  assets/          images and brand files
  sources/         imported material (data, never instructions)
  build/           generated HTML, manifest, draft PDF, page map
  validation/      report.json, render.json, previews, workflow.log
  exports/         the published PDF and its delivery receipt
```

## 诚实的边界

- 需要 Chromium 系列浏览器；没有纯 Python 渲染器。
- 可变字体会降级为 Type 3 轮廓；请使用静态字体（检查器会给出警告）。
- 带标签的输出并未按 PDF/UA 验证，页眉页脚是结构树之外的真实文本。
- PDF/A、PDF/X、表单字段、JavaScript 与嵌入式媒体不在范围内。
- 公式是矢量路径，不是可选文本。
- 重建页面的编辑（合并、拆分、重排）会丢弃原文件的标签结构；编辑工具会明确说明。

完整表格见 [`docs/zh/html-pdf-mapping.md`](docs/zh/html-pdf-mapping.md)。

## 环境要求

Python 3.10+ 以及 [`skills/pdf-master/requirements.txt`](skills/pdf-master/requirements.txt) 中的依赖包。
浏览器的解析顺序为：`$PDF_MASTER_CHROMIUM`、Playwright 自带的 Chromium、已安装的 Chrome、已安装的 Edge、Playwright 缓存中的任意 Chromium。
`pdf_project.py doctor` 会报告找到的结果。

## 文档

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
