# whitepaper — 白皮书

## 用途

面向外部或内部读者的研究报告型白皮书：围绕一个研究问题，按「背景—方法—发现—讨论—结论」组织证据并给出建议。适合行业观察、技术白皮书、ESG 与可持续研究、方法论评估。

本工作区只提供文档类型的默认设置（编号、页码标签、目录与书签层级）和起始章节骨架，不决定颜色、字体或页面尺寸：视觉由 `style` 与 `brand` 决定，版式由 `layout` 决定。

## 结构

| 文件 | 角色 | 作用 |
|---|---|---|
| `00-cover.md` | `cover` | 封面：标题、副标题、眉标 |
| `01-abstract.md` | `frontmatter` | 摘要：不编章号，计入目录 |
| `02-toc.md` | `toc` | 目录，由构建自动生成，正文留空 |
| `03-background.md` | `chapter` | 背景 |
| `04-method.md` | `chapter` | 方法 |
| `05-findings.md` | `chapter` | 发现 |
| `06-discussion.md` | `chapter` | 讨论 |
| `07-conclusion.md` | `chapter` | 结论 |
| `90-references.md` | `appendix` | 参考文献，用 `number: none` 不编附录序号 |
| `99-colophon.md` | `colophon` | 版权与版本，不进入书签 |

章节由 `numbering.chapter: decimal` 自动编号为 1、2、3…；摘要所在的前置部分与目录用罗马页码，正文从第 1 页重新用阿拉伯数字计页（`page_labels`）。目录深度 2，书签深度 3，封面与版权页不进入书签。

骨架里的 `<!-- pdfm:todo ... -->` 是给作者的写作提示，替换为正文后删除；保留时 `pdf_check` 会报 `todo_marker_left`。应用骨架：`template_tool.py apply <project> --deck <root> --with-skeleton`。

## 写作要求

- 摘要 300 字以内，各用一句写清问题、方法、核心发现与结论；不引用正文未出现的数字。
- 背景界定问题、范围与读者对象，并明确写出本文要回答的研究问题。
- 方法写清数据来源、样本、分析口径与局限；口径说明可用表格或 `note`。
- 发现每一节只讲一个结论，先结论后证据；图表必须有编号、图注与来源。
- 讨论解释发现的含义、边界条件与反例；结论直接回答开篇的研究问题，建议要可执行。
- 参考文献只列正文实际引用的条目，全文格式统一，引用与条目一一对应。
- 章节标题写在 frontmatter 的 `title`，正文标题从 `##` 开始；作者、日期与版本用 `pdf_project.py meta` 设置。
