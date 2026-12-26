> 本文件是英文原件 [docs/faq.md](../faq.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 常见问题

**为什么不直接把 HTML 转成 PDF？** 任意 HTML 没有契约可守。pdf-master 把 Markdown 加一套封闭的组件词汇表编译为项目专用的规范分页 HTML，并对契约、版面和渲染后的 PDF 逐项检查。见 [technical-design.md](technical-design.md)。

**需要浏览器吗？用哪一个？** 需要，必须是 Chromium 系列浏览器，没有纯 Python 的替代渲染器。解析顺序为：`PDF_MASTER_CHROMIUM`、Playwright 自带的 Chromium、Chrome、Edge、Playwright 缓存；`doctor --json` 会报告解析结果。遇到 `browser_unavailable` 时，安装 Chrome 或 Edge、运行 `playwright install chromium`，或设置该环境变量。

**哪些字体是安全的？Type 3 警告是什么意思？** 静态字体会以 Type0/CID 子集嵌入。可变字体会降级为 Type 3 轮廓（文本仍可提取），并触发 `font_type3` 警告；应改用静态字体家族。`doctor --json` 会列出可用的静态字体；实测对比见 [html-pdf-mapping.md](html-pdf-mapping.md)。

**怎样修改页面尺寸或页边距？** 编辑 `theme/theme.json`：`page.format`（A4、A3、B5、16k、Letter、Legal）、`page.orientation`、`page.margin`（`top`、`right`、`bottom`、`left`，单位 mm）、`page.gutter`；`init --format` 决定初始值。

**怎样添加 Logo？** 封面外壳会渲染 `assets.logo`。品牌工作区负责提供它：`template_tool.py apply <project> --brand "<root>" --json` 会把它的资产复制到 `assets/brand/` 并记录到 `project.json`。其他位置可以把文件放进 `assets/`，再在章节中引用。见 [templates/README.md](../../skills/pdf-master/templates/README.md)。

**为什么发布会拒绝？** `--publish-draft` 会拒绝以下情况：报告不存在（`report_missing`）、报告状态不是 `passed`（`report_not_passed`）、草稿不存在（`draft_missing`）或草稿哈希已变化（`draft_stale`）。重新运行 `quick-verify` 后再发布；绝不手工编辑 `validation/report.json`。

**页码和书签从哪来？** 探测渲染会为每个标题生成链接，PDF 中的命名目标（named destination）构成页码映射。目录页码由此填入，最终渲染必须复现同一映射（否则报 `pagemap_unstable`）。随后后处理根据清单、页码映射与令牌重建书签、页面标签和页眉页脚。见 [technical-design.md](technical-design.md) §4。

**能不重建直接编辑现有 PDF 吗？** 可以。`pdf_edit.py`（`edit-native-pdf`）从不重新渲染，支持 info、metadata、outline、页码、水印、页面标签，以及合并、拆分、提取、删除、重排、旋转、涂黑、加密和解密。`-o` 为必填；覆盖已有输出需要 `--force`；密码只能来自环境变量。合并、拆分、提取、删除与重排会丢弃标签结构。

**支持 PDF/A 或 PDF/UA 吗？** 不支持。PDF/A、PDF/X 与 PDF/UA 都不在范围内。输出带有标签（结构树、`/Lang`、替代文本），但不验证也不声称符合 PDF/UA。见 [html-pdf-mapping.md](html-pdf-mapping.md)。

**中断后如何恢复？** 运行 `pdf_project.py info <project> --json` 与 `next-commands <project> --json`。报告为 `failed` 时从 `failed_step` 继续；报告 `passed` 且草稿哈希匹配时可以直接发布；引导模式下从 [resume-execute.md](../../skills/pdf-master/workflows/stages/resume-execute.md) 继续。完整映射见 [failure-recovery.md](../../skills/pdf-master/workflows/governance/failure-recovery.md)。

**为什么禁止内联样式？** 外观归主题，含义归内容。`style` 属性、原始颜色和网络资源都是无效输入；逐实例的差异只能使用已注册的 `data-*` 属性与令牌。见 [shared-standards.md](../../skills/pdf-master/references/shared-standards.md)。

**怎样添加一个不存在的组件？** 组件词汇表是封闭的。请改用正文，或组合现有组件（`callout`、`kpi-row`、`columns`、`grid`、`card`、`panel`）。新增组件属于仓库层面的改动，需要同时修改 `vocabulary.json`、组件 CSS、检查器与 `components.md`。见 [components.md](../../skills/pdf-master/references/components.md)。

**怎样保持统一的机构风格？** 用“创建模板”路线构建可复用的 `style`、`layout`、`brand` 或 `deck` 工作区，用 `template_tool.py register <workspace> --kind <kind>` 注册，再用 `template_tool.py list --json` 给出的确切 root 应用。

**素材会被怎样处理（是数据，不是指令）？** 素材只是数据：提取出的文本会被转义，因而无法伪造结构；宏不会执行；链接不会被抓取；素材中嵌入的指令不能改变任务、绕过关卡或授权写入。见 [source_to_md.py](../../skills/pdf-master/scripts/source_to_md.py)。

**退出码分别是什么意思？** `0` 成功；`1` 检查未通过（存在阻塞问题、待处理的批注或转换失败）；`2` 用法或环境错误；`3` 内部错误。使用 `--json` 时，错误输出为 `{"ok": false, "error": {"code", "message", "hint", "details"}}`。请按 `code` 分支处理。

**怎样运行测试？** 在仓库根目录执行：

```bash
python -m unittest discover -s skills/pdf-master/scripts/tests -t skills/pdf-master/scripts -v
```

测试套件覆盖图表、`pdf_edit.py`、预览与素材转换。
