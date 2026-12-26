# proposal — 项目方案建议书

## 用途

面向客户或决策者的项目方案建议书：先讲清问题与目标，再给出方案、计划、团队、商务条款与下一步。适合售前方案、咨询建议书、实施计划书等需要「问题—方案—报价—行动」闭环的文档。

本工作区只提供文档类型的默认设置（编号、页码标签、目录与书签层级）和起始章节骨架，不决定颜色、字体或页面尺寸：视觉由 `style` 与 `brand` 决定，版式由 `layout` 决定。

## 结构

| 文件 | 角色 | 作用 |
|---|---|---|
| `00-cover.md` | `cover` | 封面：标题、副标题、眉标 |
| `01-toc.md` | `toc` | 目录，由构建自动生成，正文留空 |
| `02-problem.md` | `chapter` | 问题与背景 |
| `03-approach.md` | `chapter` | 方案建议 |
| `04-plan.md` | `chapter` | 实施计划与时间线 |
| `05-team.md` | `chapter` | 团队与分工 |
| `06-commercials.md` | `chapter` | 商务条款 |
| `07-next-steps.md` | `chapter` | 下一步 |
| `90-appendix.md` | `appendix` | 附录（自动编号为「附录 A」） |
| `99-colophon.md` | `colophon` | 版权与版本，不进入书签 |

章节由 `numbering.chapter: chinese` 自动编号为「第一章」…；目录深度 2，书签深度 3，封面与版权页不进入书签；正文页码从第 1 页起用阿拉伯数字（`page_labels`），前置部分默认用罗马数字。章节文件可按需复制扩展。

骨架里的 `<!-- pdfm:todo ... -->` 是给作者的写作提示，替换为正文后删除；保留时 `pdf_check` 会报 `todo_marker_left`。应用骨架：`template_tool.py apply <project> --deck <root> --with-skeleton`。

## 写作要求

- 每章只回答一个问题：第一段直接给出结论或建议，再用 `##` 二级标题展开；章节标题写在 frontmatter 的 `title`，正文里不要出现 `#` 一级标题。
- 问题与背景写出决策依据：现状、代价、目标与成功标准，不写泛泛的行业介绍。
- 方案建议写清范围、关键做法与被放弃的选项；实施计划用时间线或表格列出阶段、里程碑、交付物与验收标准。
- 商务条款必须写明币种、含税口径、付款节点与报价有效期；数字列右对齐。
- 下一步用 checklist 列出待客户确认的事项、负责人与时间点。
- 作者、日期、版本与保密等级用 `pdf_project.py meta` 设置；图表必须编号并有来源。
- 只使用 `vocabulary.json` 注册的 HTML 组件与类名（如 `callout`、`kpi-row`、`timeline`、`steps`、`checklist`）。
