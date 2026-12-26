# report — 评估报告

## 用途

面向管理层或评审人的评估报告：结论先行，章节按论点展开，证据与口径放进附录。适合现状评估、技术评估、项目复盘、尽职调查等需要「结论—依据—建议」闭环的文档。

本工作区只提供文档类型的默认设置（编号、页码标签、目录与书签层级）和起始章节骨架，不决定颜色、字体或页面尺寸：视觉由 `style` 与 `brand` 决定，版式由 `layout` 决定。

## 结构

| 文件 | 角色 | 作用 |
|---|---|---|
| `00-cover.md` | `cover` | 封面：标题、副标题、眉标 |
| `01-toc.md` | `toc` | 目录，由构建自动生成，正文留空 |
| `02-executive-summary.md` | `frontmatter` | 执行摘要：三分钟读懂结论、依据与建议 |
| `10-chapter.md` | `chapter` | 章节模板（按需拆成 `10-`、`20-`…） |
| `90-appendix.md` | `appendix` | 附录（自动编号为「附录 A」） |
| `99-colophon.md` | `colophon` | 版权与版本，不进入书签 |

章节由 `numbering.chapter: chinese` 自动编号为「第一章」…；目录深度 2，书签深度 3，封面与版权页不进入书签；前置部分用罗马数字页码，正文从第 1 页起用阿拉伯数字（`page_labels`）。

骨架里的 `<!-- pdfm:todo ... -->` 是给作者的写作提示，替换为正文后删除；保留时 `pdf_check` 会报 `todo_marker_left`。应用骨架：`template_tool.py apply <project> --deck <root> --with-skeleton`。

## 写作要求

- 每章只论证一个论点：第一段直接给出结论，再用 `##` 二级标题展开；章节标题写在 frontmatter 的 `title`，正文里不要出现 `#` 一级标题。
- 执行摘要先写结论，再写依据，最后写建议；核心结论用 `callout[data-kind="key"]`，关键数字用 `kpi-row`。
- 表格用于多属性比较，数字列右对齐；图表必须有图注与来源（`p.source`）。
- 附录放口径说明、清单与原始数据，不放新的论点。
- 作者、日期、版本与保密等级用 `pdf_project.py meta` 设置。
- 只使用 `vocabulary.json` 注册的 HTML 组件与类名（如 `callout`、`kpi-row`、`timeline`、`steps`、`checklist`）。
