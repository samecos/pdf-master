# manual — 操作手册

## 用途

面向操作者与维护人员的操作手册和使用说明：按任务组织步骤、检查清单与警告，末尾附故障排查。适合设备操作、系统使用、运维 SOP 与内部流程手册。

本工作区只提供文档类型的默认设置（编号、页码标签、目录与书签层级）和起始章节骨架，不决定颜色、字体或页面尺寸：视觉由 `style` 与 `brand` 决定，版式由 `layout` 决定。

## 结构

| 文件 | 角色 | 作用 |
|---|---|---|
| `00-cover.md` | `cover` | 封面：标题、副标题、眉标 |
| `01-toc.md` | `toc` | 目录，由构建自动生成，正文留空 |
| `02-overview.md` | `chapter` | 概述：适用范围与安全须知 |
| `03-preparation.md` | `chapter` | 使用前准备：检查清单与首次设置 |
| `04-procedures.md` | `chapter` | 操作步骤：编号步骤、确认点与警告 |
| `05-maintenance.md` | `chapter` | 维护与检查：日常清单与周期性维护 |
| `90-troubleshooting.md` | `appendix` | 故障排查（自动编号为「附录 A」） |
| `99-colophon.md` | `colophon` | 版本与版权，不进入书签 |

章节由 `numbering.chapter: chinese` 自动编号为「第一章」…，附录自动编号为「附录 A」；目录深度 2，书签深度 3，封面与版权页不进入书签；正文页码从第 1 页起用阿拉伯数字（`page_labels`），前置部分默认用罗马数字。章节文件可按需复制扩展为更多任务章节。

骨架里的 `<!-- pdfm:todo ... -->` 是给作者的写作提示，替换为正文后删除；保留时 `pdf_check` 会报 `todo_marker_left`。应用骨架：`template_tool.py apply <project> --deck <root> --with-skeleton`。

## 写作要求

- 每个任务一个 `##` 二级标题；步骤用 `<ol class="steps">`，一步只做一件事，并写出操作对象与预期结果。
- 需要逐项确认或记录的事项用 `<ul class="checklist">`。
- 高风险或不可逆步骤之前放 `<div class="callout" data-kind="warn">` 或 `data-kind="risk"` 提示框，写清触发条件、后果与规避方式；提示框内先写 `<p class="callout-title">` 再写正文。
- 故障排查用表格按现象组织：现象、可能原因、处理步骤；需要停机或升级处理的条件单列提示框。
- 周期、标准与记录方式用表格列出，便于逐项核对。
- 只使用 `vocabulary.json` 注册的 HTML 组件与类名；章节标题写在 frontmatter 的 `title`，正文标题从 `##` 开始；适用版本、作者与日期用 `pdf_project.py meta` 设置。
