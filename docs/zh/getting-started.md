> 本文件是英文原件 [docs/getting-started.md](../getting-started.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 快速开始

用三个 Markdown 文件写一份简短报告，再校验并发布。想先试跑现成项目，可看 [README 快速开始](../../README_CN.md#快速开始)。

## 1. 安装与检查

在仓库根目录打开终端，后续步骤都在同一终端执行。请使用 Python 3.10 或更高版本。如果系统使用 `python3`，请将命令中的 `python` 换成 `python3`。若要隔离依赖，先运行 `python -m venv .venv`。在 macOS 或 Linux 的 Bash 中用 `source .venv/bin/activate` 激活，在 Windows PowerShell 中用 `.\.venv\Scripts\Activate.ps1` 激活。

```bash
python -m pip install -r requirements.txt
python skills/pdf-master/scripts/pdf_project.py doctor --json
```

检查输出中的依赖、浏览器和字体。如果工具没有找到 Chrome、Edge 或 Chromium，请运行 `python -m playwright install chromium`，再检查一次。

如果后续校验报 `running_font_missing`，请从 `doctor` 输出的 `fonts.installed_static_families` 中选择一个字体名称。将项目 `theme/theme.json` 中的 `running.font` 改成该名称，然后重新校验。《Island Line》的页眉和页脚默认使用 `Arial`。

## 2. 创建项目

根据终端类型**只运行其中一段**。两种写法都会将 `init` 返回的目录保存到 `$project`。看到输出的路径后再继续。第 4–6 步的命令适用于两种终端。

**Bash**

```bash
scripts=skills/pdf-master/scripts
project=$(python "$scripts/pdf_project.py" init first-report --quick-generate --language en --json |
  python -c 'import json, sys; print(json.load(sys.stdin)["project"])')
echo "$project"
```

**PowerShell**

```powershell
$scripts = 'skills/pdf-master/scripts'
$result = python "$scripts/pdf_project.py" init first-report --quick-generate --language en --json | ConvertFrom-Json
$project = $result.project
$project
```

## 3. 在 `content/` 下写三个章节文件

用编辑器打开刚才输出的项目目录。在其中的 `content/` 文件夹里按 UTF-8 编码保存以下文件。文件名前的数字决定章节顺序。

**`00-cover.md`**

```markdown
---
role: cover
subtitle: Where the review process loses evidence
---

# Evaluation Report
```

**`01-toc.md`** 由构建工具自动填充目录条目和页码。

```markdown
---
role: toc
title: Contents
---
```

**`10-chapter-1.md`**

```markdown
---
subtitle: Three gaps in the review record
number: none
---

# Current State

| Stage | Missing evidence |
|---|---|
| Outline | Reason for each change |
| Layout | Pages affected by each change |
| Delivery | Version approved by the reviewer |

<div class="callout" data-kind="warn">
<p class="callout-title">Risk</p>
<p>A screenshot alone cannot identify the approved source files.</p>
</div>
```

每节用 `title:` 或开头的 `#` 声明一个标题，正文标题从 `##` 开始。使用[已注册的组件](../../skills/pdf-master/references/components.md)及其 `data-*` 属性。样式统一写在主题里。

## 4. 设置元数据

```bash
python "$scripts/pdf_project.py" meta "$project" --set "title=Evaluation Report" --json
```

可设置的键包括 `title`、`author`、`date`、`version`、`confidentiality`、`language`、`subject`、`keywords`。标题为空会触发 `document_title_missing` 错误。

## 5. 校验并阅读回执

```bash
python "$scripts/pdf_project.py" quick-verify "$project" --json
```

`quick-verify` 构建报告，通过两遍渲染确定页码，并检查源文件（`static`）、浏览器版面（`dom`）和渲染后的文档（`pdf`）。

- 如果 `status` 为 `passed`，打开 `pdf.path` 指向的文件和 `preview.contact_sheet` 指向的缩略图总览。按 `code` 查看 `warnings`。只有警告时仍可发布。
- 如果 `status` 为 `failed`，查看 `failed_step` 和 `errors`。修复 `content/` 或 `theme/` 中对应的文件，再运行校验命令。

## 6. 发布与修订

```bash
python "$scripts/render_pdf.py" "$project" --publish-draft --json
```

打开项目中的 `exports/first-report.pdf`。同目录的 `first-report.delivery.json` 记录了 SHA-256 哈希值、页数和校验报告信息。项目快照保存在 `backup/`。只有当前版本通过校验后才能发布。修改源文件后，重复第 5、6 步。

## 引导模式（Guided Mode）

如需在撰写前审核方案，请使用 `init <name> --guided` 和 `scaffold-spec`。两轮确认后，运行 `compile-lock --json` 从 `design_spec.md` 生成 `spec_lock.md`。之后的撰写与校验步骤相同。见 [generate-pdf.md](../../skills/pdf-master/workflows/generate-pdf.md)。

## 应用模板

```bash
python "$scripts/template_tool.py" list --kind style --json
```

在 Bash 中运行 `read -r style`，或在 PowerShell 中运行 `$style = Read-Host`。从列表中复制所选风格的完整 `root` 路径，粘贴时去掉引号，按回车键。

```bash
python "$scripts/template_tool.py" apply "$project" --style "$style" --json
```

每种模板类型最多使用一个根目录。优先级为 `style < deck < brand < layout`。`--with-skeleton` 会加入文档类型模板的起始章节。

## 导入素材

用仓库自带的报告试跑，或将路径换成自己的文件路径。

```bash
python "$scripts/pdf_project.py" import-sources "$project" examples/evaluation-report/evaluation-report.pdf --json
```

工具将文件复制到 `sources/` 并转换为 Markdown。写章节前，逐项检查 `status`。视觉参考文件请用 `inspect-reference`。

## 编辑现有 PDF

```bash
python "$scripts/pdf_edit.py" info "$project/exports/first-report.pdf" --json
python "$scripts/pdf_edit.py" metadata "$project/exports/first-report.pdf" -o "$project/revised.pdf" --title "Report" --lang en --json
```

`pdf_edit.py` 修改元数据时不会重新渲染页面。它还可以编辑书签、页面标签、水印与页码，或合并、拆分、旋转、重排、涂黑及加密文件。写入命令必须带 `-o`，不带 `--force` 时拒绝覆盖已有文件。密码只能通过环境变量提供。重建页面的编辑会丢弃原有标签结构。见 [edit-native-pdf.md](../../skills/pdf-master/workflows/profiles/edit-native-pdf.md)。

## 文件都在哪里

`content/`（唯一事实来源）· `theme/` · `assets/` · `sources/` · `build/`（生成物）· `validation/`（报告、预览、`workflow.log`）· `exports/`（PDF 与回执）。绝不手工编辑 `build/`、`validation/` 或 `exports/`。

[常见问题](faq.md) · [技术设计](technical-design.md) · [能力映射](html-pdf-mapping.md) · [工具参考](../../skills/pdf-master/scripts/README.md)。
