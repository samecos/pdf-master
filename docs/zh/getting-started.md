> 本文件是英文原件 [docs/getting-started.md](../getting-started.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 快速开始

首次运行。在仓库根目录执行（示例按 bash 书写，非 Windows 环境请用 `python3`）：
`S=skills/pdf-master/scripts`，`P=projects/demo_A4_20261226`（PowerShell 中在变量名前加 `$`）。

## 1. 安装与检查

```bash
pip install -r requirements.txt
python $S/pdf_project.py doctor --json
```

渲染需要 Chrome、Edge 或 Playwright Chromium；`doctor --json` 会报告依赖、浏览器与字体。

## 2. 创建项目

```bash
python $S/pdf_project.py init demo --quick-generate --json
```

把回执中的 `project` 路径记为 `P`（默认目录为 `projects/demo_A4_<YYYYMMDD>`；传入 `--dir` 时不含格式段）。快速模式一次完成撰写。

## 3. 在 `content/` 下写三个章节文件

`00-cover.md`：

```markdown
---
role: cover
subtitle: How the process lost its evidence
---

# Evaluation Report
```

`01-toc.md`：只写 frontmatter 的 `role: toc` 与 `title: Contents`；目录条目自动生成。

`10-chapter-1.md`：

```markdown
---
subtitle: Where the process breaks
---

# Current State

| Breakpoint | Symptom |
|---|---|
| Structure | Rationale kept apart |

<div class="callout" data-kind="warn">
<p class="callout-title">Risk</p>
<p>A screenshot is not editable.</p>
</div>
```

每节只能有一个 `#` 标题；正文标题从 `##` 开始。不要写 `style` 属性：只能用已注册的组件和 `data-*` 属性。

## 4. 设置元数据

```bash
python $S/pdf_project.py meta $P --set title="Evaluation Report" --set language=en --json
```

可设置的键包括 `title`、`author`、`date`、`version`、`confidentiality`、`language`、`subject`、`keywords`。标题为空会触发 `document_title_missing` 错误。

## 5. 校验并阅读回执

```bash
python $S/pdf_project.py quick-verify $P --json
```

该命令完成构建，运行 `static`/`dom`/`pdf` 三级检查，经两遍页码映射渲染草稿，并生成缩略图总览。读取回执中的 `status`（`passed`/`failed`）、`failed_step`（`static`/`dom`/`pdf`/`null`）、`errors`、`warnings`（按 `code` 分支处理）、`pdf` 与 `preview.contact_sheet`。修复对应的 `content/` 或 `theme/` 源文件，绝不改 `build/`；警告不会阻塞发布。

## 6. 发布与修订

```bash
python $S/render_pdf.py $P --publish-draft --json
```

写出 `exports/<slug>.pdf`、`exports/<slug>.delivery.json`（含 SHA-256、页数与报告引用）以及 `backup/` 快照；报告缺失、未通过或已过期时拒绝发布。修订时编辑 `content/`，重新运行 `quick-verify`，再次发布。

## 引导模式（Guided Mode）

按需启用：`init <name> --guided`，运行 `scaffold-spec`，经过两轮确认，再由 `compile-lock --json` 从 `design_spec.md` 生成 `spec_lock.md`；之后的撰写与校验流程相同。见 [generate-pdf.md](../../skills/pdf-master/workflows/generate-pdf.md)。

## 应用模板

```bash
python $S/template_tool.py list --kind style --json
python $S/template_tool.py apply $P --style "<exact root from list --json>" --json
```

传入 `list` 打印的确切 `root`（不能只写名称）；每种模板类型最多一个 root；优先级为 `style < deck < brand < layout`；`--with-skeleton` 会加入 deck 的起始章节。

## 导入素材

```bash
python $S/pdf_project.py import-sources $P report.pdf --json
```

将素材复制到 `sources/` 并转换为 Markdown；逐项检查 `status`。视觉参考 PDF 请改用 `inspect-reference`。

## 编辑现有 PDF

```bash
python $S/pdf_edit.py info input.pdf --json
python $S/pdf_edit.py metadata input.pdf -o out.pdf --title "Report" --lang en --json
```

`pdf_edit.py` 从不重新渲染；它可以编辑书签、页面标签、水印与页码，也可合并、拆分、旋转、重排、涂黑或加密。写入命令必须带 `-o`，不带 `--force` 时拒绝覆盖已有文件，密码只能来自环境变量；重建页面的编辑会丢弃标签结构。见 [edit-native-pdf.md](../../skills/pdf-master/workflows/profiles/edit-native-pdf.md)。

## 文件都在哪里

`content/`（唯一事实来源）· `theme/` · `assets/` · `sources/` · `build/`（生成物）· `validation/`（报告、预览、`workflow.log`）· `exports/`（PDF 与回执）。绝不手工编辑 `build/`、`validation/` 或 `exports/`。

[常见问题](faq.md) · [技术设计](technical-design.md) · [能力映射](html-pdf-mapping.md) · [工具参考](../../skills/pdf-master/scripts/README.md)。
