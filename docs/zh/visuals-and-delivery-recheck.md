> 本文件是英文原件 [docs/visuals-and-delivery-recheck.md](../visuals-and-delivery-recheck.md) 的同步中文翻译。英文版本为权威版本，如中英文不一致，以英文原文为准。

# PDF Master 复验与整改清单 · `0671e98`

> **整改状态（基于 `0671e98` 的工作区改动）：** ISSUE-10 至 ISSUE-21 共 12 项均已修复并新增回归测试覆盖，详见下方[整改关闭记录](#整改关闭记录)。所有改动保留在工作区中，尚未提交。

**12 项待修。** 建议试用期间保留人工审阅，先解决四项 P0 风险再考虑无人值守交付。[首轮九项](visuals-and-delivery-issues.md)保留原整改记录。本轮依据[实施交接书](visuals-and-delivery.md)对 `0671e98` 补测。下文列出修复建议及验收条件，现有行为以[工具契约](../../skills/pdf-master/scripts/README.md)为准。

**已通过的基线。** Windows、Python 3.11.9、Chrome、Playwright 1.63.0 和 PyMuPDF 1.27.2.3 环境下，217 项测试全部通过，耗时 84.011 秒。16 页白皮书副本每页仅出现一次长水印，两种水印状态分别生成了预览。九页样例同时交付可搜索 PDF、水印 PDF、加密图片 PDF 和逐页 PNG 压缩包。150 dpi 两种图片输出逐页像素一致。300 dpi 加密图片 PDF 没有文字层，正确测试密码可打开，错误密码被拒。下列失败场景需另行验收。

## 待修任务

前四项对应复验报告中的四个优先用例。点击编号可查看复现、修复建议及验收条件。源码行号以 `0671e98` 为准。

| 编号 | 优先级 | 负责方向 | 待修问题 |
|---|---|---|---|
| [ISSUE-10](#issue-10-发布失败却覆盖了上一版-pdf) | P0 | 发布工具 | 发布失败却覆盖了上一版 PDF |
| [ISSUE-11](#issue-11-迟到的预览响应会把图片换到错误位置) | P0 | 浏览器预览 | 迟到的预览响应会把图片换到错误位置 |
| [ISSUE-12](#issue-12-事实矛盾或复核结论过期仍会获批) | P0 | 自动配图 | 事实矛盾或复核结论过期仍会获批 |
| [ISSUE-13](#issue-13-审阅后的改动可直接进入成品) | P0 | 交付审阅 | 审阅后的改动可直接进入成品 |
| [ISSUE-14](#issue-14-换图重建失败却声称分页已验证) | P1 | 换图重建 | 换图重建失败却声称分页已验证 |
| [ISSUE-15](#issue-15-首次替换原图后无法撤销) | P1 | 换图历史 | 首次替换原图后无法撤销 |
| [ISSUE-16](#issue-16-网页勾选不自动锁定后仍被锁定) | P1 | 预览请求 | 网页勾选不自动锁定后仍被锁定 |
| [ISSUE-17](#issue-17-两类密码模式混用时整批失败) | P1 | 交付保护 | 两类密码模式混用时整批失败 |
| [ISSUE-18](#issue-18-第一种水印预览覆盖母版预览) | P1 | 审阅预览 | 第一种水印预览覆盖母版预览 |
| [ISSUE-19](#issue-19-示例柱状图与标注数值比例不符) | P1 | 示例图表 | 示例柱状图与标注数值比例不符 |
| [ISSUE-20](#issue-20-流程图的四个空框无法说明步骤) | P2 | 示例配图 | 流程图的四个空框无法说明步骤 |
| [ISSUE-21](#issue-21-两款封面将中文词语拆行) | P2 | 封面排版 | 两款封面将中文词语拆行 |

## P0 · 防止发布或配图出错

### ISSUE-10 发布失败却覆盖了上一版 PDF

[`pipeline.py:615-621`](../../skills/pdf-master/scripts/pdfm/pipeline.py#L615-L621)

**复现与结果**　执行 `render_pdf.py P --publish-draft` 发布已校验的草稿。修改摘要并重新校验。在 Windows 上保持 `exports/demo.delivery.json` 的只读文件句柄打开，再次发布。命令报 `WinError 5` 并退出 3。回执仍指向 `71d84663bc69`，正式 PDF 已变为新草稿 `7aa9c0b47b82`，备份增至两份。这里的数值是本次实测的 SHA-256 前 12 位。

**修复建议**　将 PDF、备份和回执视为同一次发布。所有文件提交完成前保留可恢复的旧版本。任一步失败就恢复旧版本，只清理本次未提交的备份。

**验收条件**　分别模拟备份移动失败和回执替换失败。两次都应返回失败，旧 PDF 与回执逐字节不变，备份列表保持原样。释放句柄后重试，成品与回执摘要一致，且只增加一份备份。

### ISSUE-11 迟到的预览响应会把图片换到错误位置

[`app.js:511-572`](../../skills/pdf-master/scripts/preview_server/static/app.js#L511-L572)

**复现与结果**　按下文准备两个图位。选中 `two`，上传 `examples/style-covers.png`，填入图注 `second only race`，保持试排开启并预览。在响应返回前切到 `one`。按钮重新可用后记录请求并应用。Chrome 发起预览时目标是 `two`，记录时变成 `one`，沿用了原上传文件和图注。最终只有 `one` 被改写。

**修复建议**　发起预览时保存图位、版本、草稿摘要、上传标识和操作参数。改选图位或修改参数时废弃旧响应。前端和服务端都应核对记录的目标与参数是否来自同一次预览。

**验收条件**　模拟延迟和两次请求乱序返回，旧响应不能让其他图位的记录按钮生效。重新预览 `two` 并确认后只修改 `two`。重复应用同一请求不增加版本。

### ISSUE-12 事实矛盾或复核结论过期仍会获批

[`figure_match.py:169-184`](../../skills/pdf-master/scripts/pdfm/figure_match.py#L169-L184)、[`figure_match.py:225-245`](../../skills/pdf-master/scripts/pdfm/figure_match.py#L225-L245)、[`figure_match.py:501-508`](../../skills/pdf-master/scripts/pdfm/figure_match.py#L501-L508)、[`figure_match.py:557-574`](../../skills/pdf-master/scripts/pdfm/figure_match.py#L557-L574)、[`figure_match.py:764-771`](../../skills/pdf-master/scripts/pdfm/figure_match.py#L764-L771)

**复现与结果**　取 [choices.json](../../skills/pdf-master/scripts/tests/fixtures/figures/choices.json) 第一题，要求 `router-v3`、背面、两个端口。每次只放一个候选，同时调整型号、证据和图注。模拟视觉接口返回 `match`，在 `visible` 中如实列出候选的证据。`v30/2`、`v3/20`、`v30/20` 全部误批。另用正确候选保留旧回执，将论点从“端口紧邻电源口”改为“端口和电源口分居两侧”。请求编号未变，旧回执仍批准了新论点。

**修复建议**　型号规范化后完整比对，数量按数值比对。视觉结果即使给出肯定结论，也应先排除明确矛盾。复核回执需绑定图位、图片摘要、正文论点、必备细节、排除项和实际裁切。仅凭图位编号无法证明回执有效。

**验收条件**　证据一致的 `v3/2` 应通过。`v2/2` 及三组冲突候选的自动批准数必须为零。只改论点或裁切并提供旧回执时，须重新核图或转人工。保留无视觉能力时的人工复核路径。25 个离线用例包含 51 条候选记录，无法据此推算线上模型的识图准确率。

### ISSUE-13 审阅后的改动可直接进入成品

[`delivery.py:786-858`](../../skills/pdf-master/scripts/pdfm/delivery.py#L786-L858)、[`quick-generate.md:90`](../../skills/pdf-master/workflows/profiles/quick-generate.md#L90)

**复现与结果**　用下文的 `review.json` 审阅。在发布前向 `content/02-executive-summary.md` 追加 `审阅以后新增且尚未确认的测试句。`。计划保持不变，源摘要前缀从 `e610f683` 变为 `71b417d2`。发布成功，`read.pdf` 第 3 页出现了未经确认的新句子。

**修复建议**　对明确要求审阅的交付，将确认记录绑定到已审输入摘要和规范化计划，覆盖文件名、格式、水印、分辨率及保护设置。发布前复核两者，审阅记录不保存密码。保留用户未要求审阅时的直接交付路径。

**验收条件**　审阅后分别只改正文、图片或输出参数，每次都应要求重新审阅且不能创建批次。输入和计划均未改变时，确认后只发布已审阅的版本。

## P1 · 修复换图、交付和图表问题

### ISSUE-14 换图重建失败却声称分页已验证

[`figure_assets.py:1370-1407`](../../skills/pdf-master/scripts/figure_assets.py#L1370-L1407)

**复现与结果**　用 700 × 4500 像素的 PNG 替换 `sec-10-fig-1` 并确认。图块高 3415 像素，触发 `unbreakable_too_tall`。新绑定已保存。`verification.ok` 为假，`verification.pdf` 为空，命令却退出 0，并返回 `ok: true`、`status: applied`、`pagination.verified: true` 和 9 页变 9 页。本例未发布失败草稿。

**修复建议**　分别报告绑定是否写入、重建是否通过。仅用已通过校验的新稿计算分页变化。若绑定已写入，应说明如何撤销或修正。

**验收条件**　尺寸导致试排失败时，命令应非零退出，顶层返回失败。不得声称分页已验证或推断页数没变。正常换图仍能列出实际受影响页。

### ISSUE-15 首次替换原图后无法撤销

[`figure_assets.py:645-652`](../../skills/pdf-master/scripts/figure_assets.py#L645-L652)、[`figure_assets.py:757-772`](../../skills/pdf-master/scripts/figure_assets.py#L757-L772)

**复现与结果**　使用 `sec-10-fig-1` 尚无绑定的副本，换成 `examples/style-covers.png` 并确认。第 0 版变为第 1 版，校验通过。立即撤销时命令退出 2，报 `figure_undo_unavailable`。已有历史的撤销测试仍通过。

**修复建议**　首次写入绑定前保存原图、适配方式、焦点、图注、替代文字、来源、署名和锁定状态。撤销时用初始快照创建新版本。

**验收条件**　首次替换后重开工程并撤销。核对重建后的 PDF 和绑定，原图及信息应恢复，版本号继续递增，共用该图片的另一处不受影响。

### ISSUE-16 网页勾选不自动锁定后仍被锁定

[`app.js:419`](../../skills/pdf-master/scripts/preview_server/static/app.js#L419)、[`app.js:567-572`](../../skills/pdf-master/scripts/preview_server/static/app.js#L567-L572)、[`store.py:26`](../../skills/pdf-master/scripts/preview_server/store.py#L26)、[`figure_assets.py:1500`](../../skills/pdf-master/scripts/figure_assets.py#L1500)

**复现与结果**　始终选中 `two`。勾选 `不自动锁定`，依次预览、记录并应用，不在命令行覆盖选项。预览带有 `no_lock: true`，记录请求漏掉该字段，最终绑定为 `locked: true`。此例不涉及切换图位。

**修复建议**　从预览、请求存储到素材命令完整传递布尔值，并校验类型。旧请求没有该字段时沿用原默认行为。

**验收条件**　勾选和不勾选各测一次，重新打开后分别为 `locked: false` 和 `locked: true`。重复应用同一请求应保持原结果。

### ISSUE-17 两类密码模式混用时整批失败

[`pipeline.py:480-520`](../../skills/pdf-master/scripts/pdfm/pipeline.py#L480-L520)、[`delivery.py:391-410`](../../skills/pdf-master/scripts/pdfm/delivery.py#L391-L410)、[`delivery.py:520-522`](../../skills/pdf-master/scripts/pdfm/delivery.py#L520-L522)

**复现与结果**　用下文的 `mixed.json`，在进程环境中为 `PDF_MASTER_OWNER_PASSWORD` 和 `PDF_MASTER_USER_PASSWORD` 分别设置不同的临时测试值。`owner.pdf` 也要求输入打开密码。校验报 `derived_output_invalid` 和 `owner_only_open`，整批失败，没有留下半成品。

**修复建议**　逐份选择凭据。`owner-only` 显式传入空的打开密码。不要通过改写进程环境切换输出，也不要把密码写入回执。

**验收条件**　交换两份文件的顺序再测。`user.pdf` 仅正确密码可打开，`owner.pdf` 可直接打开。保密计划仍拒绝 `owner-only`，后续文件出错时整批回滚。

### ISSUE-18 第一种水印预览覆盖母版预览

[`delivery.py:806-831`](../../skills/pdf-master/scripts/pdfm/delivery.py#L806-L831)

**复现与结果**　用 `--watermark "内部审阅"` 校验草稿，记录 `validation/preview/contact_sheet.png` 的摘要。审阅首项无水印的 `review.json`。原拼版预览发生变化，母版 PDF 不变。`previews` 数组中的两个条目均正确。

**修复建议**　为审阅计划中的每种水印状态指定独立目录，首项也要隔离。保留 `preview` 指向 `previews[0]`，各输出引用对应预览。

**验收条件**　交换顺序后再测。母版 PDF、拼版和逐页 PNG 摘要均保持不变。各预览能打开，相同水印共用一份预览，审阅不创建批次。

### ISSUE-19 示例柱状图与标注数值比例不符

[`20-chapter-2.md:37-44`](../../examples/evaluation-report/content/20-chapter-2.md#L37-L44)、[`chart_svg.py`](../../skills/pdf-master/scripts/chart_svg.py)

**复现与结果**　标准样例第 7 页标注 `4.1` 和 `1.3`，柱高却为 `70` 和 `30`。`quick-verify` 给出零错误、零警告。将内联 SVG 另存为 `chart.svg`，按下文单独验算数据，工具正确返回 `chart_geometry_mismatch`，拟合最大偏差为 `7.0919 px`。

**修复建议**　按源数据重新生成示例图。固定第一柱高 70、基线 160 时，第二柱应高约 22.2，起点 y 约为 137.8。这个比例推算与工具同时拟合两柱的算法不同。需要反向测试时可单独保留错误图。

**验收条件**　修正版与数据的几何偏差不超过 1 像素，错误样本仍能触发告警。目视核对标注和共用零基线。

## P2 · 改进样例的可读性

### ISSUE-20 流程图的四个空框无法说明步骤

[`10-chapter-1.md:28-31`](../../examples/evaluation-report/content/10-chapter-1.md#L28-L31)、[`flow.png`](../../examples/evaluation-report/assets/flow.png)

**复现与结果**　查看标准样例第 5 页，流程图的四个框都没有文字。图注提到缺少复核环节，读者却无法从图中判断具体位置。

**修复建议**　根据正文核实步骤名称。给成品示例配上标注清楚的图，指出缺失的复核环节，同步图注和替代文字。保留无标签的原图，供换图测试使用。

**验收条件**　读者在正常阅读尺寸下能说出每一步、先后顺序及缺失的复核位置。使用原始输入复跑同名换图测试。

### ISSUE-21 两款封面将中文词语拆行

[`project.json`](../../examples/evaluation-report/project.json)、[`styles_index.json`](../../skills/pdf-master/templates/styles/styles_index.json)

**复现与结果**　对样例的独立副本分别应用六款内置风格。自动校验均通过，但 `swiss-minimal` 和 `editorial` 将标题断为 `文档生成系` 和 `统评估报告`。此处属于排版审阅意见，页数差异本身不构成缺陷。

**修复建议**　调整封面标题的可用宽度、字号或优先换行位置，保持 `系统` 完整。避免为这一条样例标题编写全局特例。

**验收条件**　用本标题和另一个长标题对照六款封面的修改前后效果。核对语义断行、末行单字、裁切及副标题重叠。

## 复现准备

每项使用一份新的[样例副本](../../examples/evaluation-report)。在仓库根目录打开 PowerShell。文中的 `P` 表示副本绝对路径。将下方 JSON 按给定文件名以 UTF-8 保存到 `$T`。仅使用临时测试密码，不手改生成文件。

```powershell
$R = (Get-Location).Path
$S = Join-Path $R 'skills/pdf-master/scripts'
$T = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("pdfm-" + [guid]::NewGuid()))).FullName
$P = Join-Path $T 'sample'
Copy-Item -LiteralPath (Join-Path $R 'examples/evaluation-report') -Destination $P -Recurse
python "$S/pdf_project.py" quick-verify "$P" --json
```

### 回执占用 · ISSUE-10

仅在上面的 Windows 临时副本中运行。先确认首次发布和第二次校验都成功，再看第二次发布。它应非零退出，且 `Before`、`After` 和 `Receipt` 忽略大小写后完全相同。

```powershell
python "$S/render_pdf.py" "$P" --publish-draft --json
$receipt = Join-Path $P 'exports/demo.delivery.json'
$target = Join-Path $P 'exports/demo.pdf'
$before = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
Add-Content -LiteralPath "$P/content/02-executive-summary.md" -Encoding utf8 -Value "`n`nRevision B."
python "$S/pdf_project.py" quick-verify "$P" --json
$handle = [System.IO.File]::OpenRead($receipt)
try {
    python "$S/render_pdf.py" "$P" --publish-draft --json
    $publishExit = $LASTEXITCODE
} finally {
    $handle.Dispose()
}
[pscustomobject]@{
    ExitCode = $publishExit
    Before = $before
    After = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    Receipt = (Get-Content -LiteralPath $receipt -Raw -Encoding utf8 | ConvertFrom-Json).sha256
} | Format-List
```

### 换图用例 · ISSUE-11、ISSUE-14 至 ISSUE-16

仅在浏览器用例中，复制 `content/10-chapter-1.md` 内含 `assets/flow.png` 的整个图块。两个 `<figure>` 分别设置 `data-figure-id="one"` 和 `data-figure-id="two"`。重新校验并对副本启动 `preview_server.py`。网页只记录请求，后续执行素材命令才写入绑定。将下方请求编号换成实测值。命令行用例保留原始单图位。

```powershell
python "$S/pdf_project.py" quick-verify "$P" --json
python "$S/preview_server.py" "$P" --no-browser --json
```

打开返回的本机地址，完成预览并记录请求。测试结束后关闭本次预览服务。

```powershell
python "$S/figure_assets.py" "$P" request "<request-id>" --confirm --json
python "$S/preview_server.py" "$P" --shutdown --json
```

ISSUE-15 依次运行两条命令。ISSUE-14 仅运行第一条，将图片路径换成超高测试图。

```powershell
python "$S/figure_assets.py" "$P" replace sec-10-fig-1 --file "$R/examples/style-covers.png" --confirm --json
python "$S/figure_assets.py" "$P" undo sec-10-fig-1 --confirm --json
```

### 审阅与发布 · ISSUE-13、ISSUE-18

保存为 `review.json`。ISSUE-13 在两条命令之间修改摘要。ISSUE-18 先准备带水印的母版，再仅运行第一条。

```json
{
  "schema": "pdf-master-delivery-plan/1",
  "outputs": [
    {"name": "read.pdf", "format": "searchable-pdf"},
    {"name": "review.pdf", "format": "searchable-pdf", "watermark": "内部审阅"}
  ]
}
```

```powershell
python "$S/render_pdf.py" "$P" --plan "$T/review.json" --review --json
python "$S/render_pdf.py" "$P" --plan "$T/review.json" --json
```

### 混合保护 · ISSUE-17

保存为 `mixed.json`。两项临时凭据仅通过测试进程环境传入。

```json
{
  "schema": "pdf-master-delivery-plan/1",
  "confidential": false,
  "outputs": [
    {"name": "user.pdf", "format": "searchable-pdf", "protection": {"mode": "open-password"}},
    {"name": "owner.pdf", "format": "searchable-pdf", "protection": {"mode": "owner-only"}}
  ]
}
```

```powershell
python "$S/render_pdf.py" "$P" --plan "$T/mixed.json" --json
```

### 柱状图 · ISSUE-19

保存为 `bar-data.json`。将原始 `<svg>…</svg>` 完整提取到 `$T/chart.svg`，不调整图形。

```json
{
  "categories": ["改造前", "改造后"],
  "series": [{"name": "返工轮次", "values": [4.1, 1.3]}]
}
```

```powershell
python "$S/chart_svg.py" "$P" --type bar --data "$T/bar-data.json" --verify "$T/chart.svg" --json
```

## 关闭条件

逐项记录修复提交、测试名、预期与实测结果、脱敏前后证据。视觉问题附样张，失败用例除退出码外还需核对实际文件或绑定状态。加入新回归用例后重跑全量测试，确保旧稿拒发、长水印、分水印预览和保密交付限制仍通过。

```powershell
python -B -m unittest discover -s "$S/tests" -t "$S" -v
```

## 整改关闭记录

以下修复均位于 `0671e98` 之上的工作区未提交改动中（因此各项的修复位置标记均为 `0671e98` + 工作区改动，而非新的提交哈希）。测试环境：Windows 11、Python `3.11.9`（`python`）、Playwright `1.63.0`、PyMuPDF `1.27.2.3`、Chrome（`chrome (channel chrome)`，HeadlessChrome `159`）。每项问题均在 [examples/evaluation-report](../../examples/evaluation-report) 的全新临时副本上复现；下文不记录任何密码值，复核记录、回执和 `workflow.log` 中也均未存储密码。

验证分为两个阶段：先由四个文件归属互不重叠的实现组并行修复，再由独立的只读对抗审查代理在临时副本上逐条尝试推翻验收条件。ISSUE-10/13/17/18、ISSUE-11/14/15/16、ISSUE-19/20/21 三组在首轮审查中全部通过。ISSUE-12 经历两轮审查修补外加一轮最终加固，关闭了全角冒号/助词分隔型号标签、混合声明端口数量洗白、`purpose`/`question`/`assertion` 上下文绑定，以及 `figure_assets.py` 中独立的换图视觉门禁（含无绑定裸回执字典）等绕过点。交叉复核还使 `pagination.verified` 只取决于重建校验通过与否而不再依赖可选页面指纹，并使用临时副本上的 `quick-verify` 重新生成了已跟踪的样例成品 `examples/evaluation-report/evaluation-report.pdf` 与 `contact_sheet.png`，使成品样例同步展示修正后的图表和带标注流程图。

**全量测试与既有基线回归验证**

新增 **65** 项回归测试后（`test_recheck_delivery.py` 12 项、`test_recheck_preview.py` 11 项、`test_recheck_match.py` 30 项、`test_recheck_visuals.py` 12 项），在所有源码修改落定且无并发测试进程干扰的情况下单独重跑了全量测试：

- 命令：`python -B -m unittest discover -s "D:/pdf-master/skills/pdf-master/scripts/tests" -t "D:/pdf-master/skills/pdf-master/scripts" -v`
- 结果：`Ran 282 tests in 413.368s` —— **`OK`（282/282 通过，0 跳过，0 失败/错误，进程退出码 0）**。相较修复前基线 217/217（`OK`，81.925 秒）新增了全部 65 项回归用例。
- 本次运行中已确认以下既有门禁全部 `... ok`：旧稿/过期输入拒发（`PublishGateTests.test_missing_failing_and_stale_reports_are_refused` 及全部 `StaleInputTests` 输入变更阻断用例）、长水印（`DeliveryFlowTests.test_quick_verify_accepts_short_and_long_watermarks` 与 `PdfSafeAreaRegressionTests.test_long_watermarks_are_exempt_but_same_text_body_overflow_is_not`）、分水印审阅预览与隔离预览（`test_delivery.py` 审阅用例及 `ReviewPreviewIsolationTests`）、保密交付限制（`DeliveryFlowTests.test_confidential_requires_password_pdfs_and_rejects_zip` 与 `MixedProtectionTests.test_mixed_confidential_rejection_missing_credentials_and_rollback`）。

工具契约已更新至归属文件 [`scripts/README.md`](../../skills/pdf-master/scripts/README.md)，并同步更新了 `quick-generate.md`、`SKILL.md`、`workflows/stages/live-preview.md`、`workflows/governance/failure-recovery.md` 和 `references/artifact-ownership.md` 中的指针与归属条目。

### 逐项关闭记录

**ISSUE-10 — 发布失败却覆盖了上一版 PDF**
- **修复（`0671e98` + 工作区改动）：** `pdfm/pipeline.py`（`_commit_release`、`_restore_published_file`）。按备份快照移入、替换 PDF、最后替换回执的顺序提交，全部成功前保留旧 PDF 的回滚副本。任一步失败即恢复旧 PDF（首次发布时删除本次新增的 PDF）、只删除本次尝试新增的备份目录并清理暂存区，抛出 `publish_failed`（退出码 2）。
- **测试：** `test_recheck_delivery.py` → `PublishAtomicityTests`（5 项：模拟备份移动失败、回执替换失败、PDF 替换失败、首次发布失败，以及真实 Windows 打开句柄锁测试 `test_windows_open_receipt_handle_blocks_publish_cli_and_release_retries`）。
- **预期与实测：** 预期失败时非零退出、旧 PDF 与回执逐字节不变、备份集合不变，重试时只增加一份备份。实测：所有失败场景均非零退出（`publish_failed` 退出码 2，`ok: false`，`details.rolled_back: true`），旧 PDF 与回执 SHA-256 不变，备份列表不变，无残留暂存；释放句柄后重试退出码 0，成品 PDF 的 SHA-256 与回执 `sha256` 一致，备份数恰好 +1。
- **脱敏前后证据：** 修复前（`0671e98`）保持回执文件句柄打开时退出码为 3（`WinError 5`），回执仍指向 `71d84663bc69…` 而 PDF 已变为 `7aa9c0b47b82…`，备份增至两份。修复后在临时副本上运行本文档原版 PowerShell 脚本得到 `ExitCode = 2`、`Before == After == Receipt`、备份列表不变；释放句柄重试后摘要一致且只增加一份备份。

**ISSUE-11 — 迟到的预览响应会把图片换到错误位置**
- **修复（`0671e98` + 工作区改动）：** `preview_server/static/app.js`、`preview_server/server.py`、`preview_server/store.py` 与 `figure_assets.py`。预览发起时将 `{figure_id, action, expected_revision, draft_digest, parameters}` 快照保存为服务端 `preview_token`（`pv-<hex>`）。前端维护单调递增的预览序号，丢弃迟到或乱序响应，并在目标图位或参数改变时将旧预览作废。携带 `preview_token` 的 `POST /api/annotations` 会核对目标与规范化参数（不一致返回 `preview_context_mismatch`）；`request` 应用前再次核对存储的 `preview_context`（篡改时报 `figure_request_invalid`）。重复应用返回 `status: "already_applied"`、`binding_written: false` 且不增加版本。
- **测试：** `test_recheck_preview.py` → `BrowserPreviewRecheckTests`（`test_issue11_delayed_two_response_cannot_enable_record_for_one`、`test_issue11_out_of_order_responses_and_forged_http_records_rejected`）与 `RequestConsistencyAndNoLockUnitTests`（模块共 11 项测试，含针对 `preview_server.py` 的真实 Chrome 测试）。
- **预期与实测：** 预期旧响应不能让其他图位的记录按钮生效，重新预览 `two` 并确认后只修改 `two`，重复应用不增加版本。实测：延迟与乱序 Playwright 响应以及伪造的 HTTP 记录要么被忽略要么被拒绝（HTTP 400）；对 `two` 重新预览并记录、应用后，`one` 保持不变，`two` 按原上传文件和图注 `second only race` 更新；第二次应用返回 `already_applied`，修订号不变。
- **脱敏前后证据：** 修复前，在预览返回前从 `two` 切到 `one` 会把 `two` 的上传文件和图注应用到 `one`（`assets/figures.json` 中只改写了 `one`）。修复后，`one` 的绑定条目不存在/不变，新修订只出现在 `two` 上；重复 `request` 的回执 `revision_before` 与 `revision_after` 保持不变。

**ISSUE-12 — 事实矛盾或复核结论过期仍会获批**
- **修复（`0671e98` + 工作区改动）：** `pdfm/figure_match.py`（`_models_equal` 完整规范化标识符比对、`_port_counts_in_text` / `_declared_port_counts` 数值提取、`_declared_model_values` 标签与裸型号提取、使用 `any(...)` 判定冲突以防额外匹配数量洗白冲突值、`_vision_contradiction` 覆盖 `visible` 结论、`review_context` + `context_sha256` 绑定及 `_lookup_vision` 校验）、`pdfm/figures.py`（`normalize_plan` 保留 `assertion`、crop/fit/focus）与 `figure_assets.py`（`_vision_lookup` 绑定校验及换图 `_vision_contradiction` 门禁）。`context` 绑定 `figure_id`、`image_sha256`、`claim`（回退 `assertion`/`purpose`/`question`）、`purpose`、`question`、`subject`、`view`、`aspect_ratio`、`required_details`、`exclusions` 及有效 `crop`（`fit`、`focus`）。
- **测试：** `test_recheck_match.py`（30 项，分布于 `Issue12CandidateGateTests`、`Issue12VisionVisibleGateTests`、`Issue12ReceiptFreshnessTests`、`Issue12MatchFiguresCliTests`、`Issue12PartialCropBindingTests`、`Issue12PortCountFormatGateTests`、`Issue12HardeningGateTests`）。既有 `test_figures.py`（35 项，含全部 25 个离线 `choices.json` 用例 / 51 条候选记录）与 `test_assets.py`（16 项，含 `visible=['plant']` 非矛盾门禁）未做修改且全部通过。
- **预期与实测：** 预期证据一致的 `v3/2` 通过，`v2/2` 及三组冲突候选自动批准数为零；只改论点或裁切并提供旧回执时须重新核图或转人工。实测：`v3/2` 自动批准（`status: approved`）；四组不符候选以及全角冒号（`model：router-v30`）、助词（`model 为 router-v30`）和混合数量（`ports:2` + `ports:20`）变体的自动批准数均为零（`selection: null`，拒绝码 `subject_contradiction` / `port_count_contradiction` / `vision_*`）。只把论点从 `端口紧邻电源口` 改为 `端口和电源口分居两侧`（或只改局部/顶层 crop、`fit`、`focus`）并提供旧回执时：传入回执字典得到 `needs_review` / `deferred` 且 `selection: null`；传入可调用视觉接口会发起一次针对新上下文的重新核图；CLI `--vision-response` 返回 `summary.approved == 0`。无视觉能力时 `status` 保持 `deferred`（人工路径），人工锁定仍直接短路。
- **脱敏前后证据：** 修复前，单候选模拟 `match` 误批了 `v30/2`、`v3/20` 和 `v30/20`，且在请求与图位编号不变时旧回执批准了新论点。修复后，离线矩阵测试 `test_doc_reproduction_single_candidate_matrix` 与 CLI 测试 `test_cli_old_vision_file_does_not_approve_changed_claim_or_crop` 记录每种过期/冲突回执的 `summary.approved` 均从 `1` 降为 `0`。范围说明：25 个离线用例（51 条候选记录）仅检验本地选择策略，无法据此推算线上模型的识图准确率。

**ISSUE-13 — 审阅后的改动可直接进入成品**
- **修复（`0671e98` + 工作区改动）：** `pdfm/delivery.py`（`_write_review_record`、`_require_matching_review`、`_review_input_digest`、`_plan_digest`）与 `render_pdf.py`。`--review`（配合 `--plan` 或 `--deliver`）原子写入不含密码的 `validation/delivery-review.json`（`schema: pdf-master-delivery-review-record/1`），绑定 `input_digest`（源输入摘要 + `assets/` 下除 `candidates/` 外所有文件的 SHA-256）与 `plan_digest`（规范化计划：`name`、`format`、`watermark`、`dpi`、`protection`、`confidential`）。存在审阅记录时，非审阅的计划/默认交付在暂存前和批次提交前两次比对两个摘要，不符即抛出 `review_stale`（退出码 2）。
- **测试：** `test_recheck_delivery.py` → `ReviewBindingTests`（4 项：正文修改、图片/素材修改、计划选项修改，以及未变更交付和无历史审阅时的直接交付路径）。
- **预期与实测：** 预期只改正文、图片或输出参数都要求重新审阅且不创建批次，输入与计划未变时发布已审阅版本。实测：三类修改分别失败，退出码 2、`ok: false`、`error.code: "review_stale"`，`details.input_changed` / `details.plan_changed` 准确置位，`exports/batches/` 目录列表不变且无暂存批次残留。重新运行 `--review` 后即可发布重新审阅的内容；不做修改时交付成功且与已审内容一致；审阅记录和回执中均无密码字符串。无审阅记录的直接交付（`--publish-draft`、`--deliver`、从未审阅的 `--plan`）保持原有行为。
- **脱敏前后证据：** 修复前，审阅后向 `content/02-executive-summary.md` 追加 `审阅以后新增且尚未确认的测试句。`（源摘要前缀从 `e610f683` 变为 `71b417d2`，计划不变）仍能发布成功，且 `read.pdf` 第 3 页出现新句子。修复后，相同流程以 `review_stale`（退出码 2）失败且不创建任何批次；只有重新运行 `--review` 后，`--plan` 才会把新句子发布进 `read.pdf`。

**ISSUE-14 — 换图重建失败却声称分页已验证**
- **修复（`0671e98` + 工作区改动）：** `figure_assets.py`（`apply_proposal`、`_pagination`）。将 `binding_written` 与验证结果分开报告。绑定写入后 `quick-verify` 失败时退出码为 1（`EXIT_CHECK_FAILED`），返回 `ok: false`、`status: "rebuild_failed"`、`applied: false`、`binding_written: true`、`verification.ok: false`、`pagination.verified: false`（`after_pages: null`、`page_delta: null`、变更列表为空）、`error.code: "figure_rebuild_failed"`、`verification_codes` 和 `recovery` 恢复命令；`quick-verify` 抛异常时也以退出码 1 抛出带相同恢复上下文 `details` 的 `figure_rebuild_failed`。重建通过时，`pagination.verified` 依据 `verification.ok` 与已算出的分页数据为 `true`。
- **测试：** `test_recheck_preview.py` → `Issue14RebuildReceiptTests`（`test_oversized_replace_fails_exit_and_pagination_but_keeps_binding`、`test_valid_replace_still_reports_verified_pagination`）。
- **预期与实测：** 预期试排失败时非零退出、顶层失败，不声称分页已验证也不推断页数不变；正常换图仍列出实际受影响页。实测：700 × 4500 图片替换向 `assets/figures.json` 写入修订 1（`binding_written: true`），退出码 1，`verification_codes` 包含 `unbreakable_too_tall`，`pagination.verified: false` 且 `after_pages: null`，不发布失败草稿（`exports/` 不变）。正常换图退出码 0，`ok: true`，`status: "applied"`，`verification.ok: true`，`pagination.verified: true` 且分页字段有效。
- **脱敏前后证据：** 修复前，`replace` 返回退出码 0、`ok: true`、`status: "applied"`、`pagination.verified: true` 和 `9 → 9` 页。修复后，失败回执（落盘与 stdout）为退出码 1、`ok: false`、`status: "rebuild_failed"`，`assets/figures.json` 保留修订 `1`（含 `initial_snapshot`，可立即用 `undo` 恢复）。

**ISSUE-15 — 首次替换原图后无法撤销**
- **修复（`0671e98` + 工作区改动）：** `figure_assets.py`（`build_proposal` 与 `undo` 分支）。首次为无绑定图位写入绑定时保存 `initial_snapshot`（原图 `asset` 与 `asset_sha256`、`fit`、`focus`、`aspect`、`source`、HTML `caption`/`alt`、覆盖值和 `locked` 状态）。当没有更早的历史版本时，`undo` 回退到 `initial_snapshot`，写入更高版本号的新修订，恢复原图与元数据并清空覆盖值使 HTML 原样提供原始图注/替代文字，随后重建并校验。
- **测试：** `test_recheck_preview.py` → `Issue15InitialSnapshotUndoTests`（2 项：首次替换后重开工程撤销并核对共用图位，以及无历史且无快照时仍报不可撤销）。`test_assets.py` 中既有撤销测试同样通过。
- **预期与实测：** 预期首次替换后重开工程再撤销能恢复原图及信息、版本号继续递增且不影响共用该图片的另一处。实测：对无绑定的 `sec-10-fig-1` 替换写入修订 1 后，在新 CLI 进程执行 `undo sec-10-fig-1 --confirm` 退出码 0、`ok: true`，绑定 `revision` 从 `1 → 2`，`asset` 恢复原路径且 `fit`/`focus`/`locked` 恢复初始状态，重建校验通过，共用同一图片的另一图位绑定与原图文件字节均不变；既无历史也无 `initial_snapshot` 的绑定仍报 `figure_undo_unavailable`（退出码 2）。
- **脱敏前后证据：** 修复前，首次替换 `sec-10-fig-1`（`0 → 1`）后立即 `undo` 退出码 2，报 `figure_undo_unavailable`。修复后，重开工程执行 `undo` 返回退出码 0，`assets/figures.json` 显示原图 `asset`（如 `assets/flow.png`）在修订 2 上恢复且重建校验通过。

**ISSUE-16 — 网页勾选不自动锁定后仍被锁定**
- **修复（`0671e98` + 工作区改动）：** `preview_server/static/app.js`、`preview_server/server.py`、`preview_server/store.py`、`figure_assets.py`。`no_lock` 在预览与记录请求中均以布尔值传递，并用 `isinstance(value, bool)` 校验类型（服务端返回 HTTP 400 `invalid_no_lock`；CLI 报 `figure_request_invalid`，`details.reason: "no_lock_type"`），由 `store.py` 持久化，应用时按命令行 `--no-lock` 覆盖 → 存储的 `no_lock` → 旧请求缺省 `False`（即锁定）的优先级传入绑定。
- **测试：** `test_recheck_preview.py` → `BrowserPreviewRecheckTests`（`test_issue16_no_lock_checked_yields_unlocked_binding`、`test_issue16_no_lock_unchecked_yields_locked_binding`）与 `RequestConsistencyAndNoLockUnitTests`（类型校验与服务端应用测试）。
- **预期与实测：** 预期勾选与未勾选重开后分别为 `locked: false` 与 `locked: true`，重复应用保持原结果。实测：在 Chrome 中始终选中 `two`，勾选 `不自动锁定` 时记录 JSONL 存储 `no_lock: true`，`request` 应用写入的绑定 `locked: false`（重开工程从磁盘重读后一致）；不勾选时写入 `locked: true`。非布尔值 `no_lock`（如字符串 `"false"`）被服务端 HTTP 400 / CLI 退出码 2 拒绝；重复应用返回 `already_applied`，`locked` 与修订号不变。
- **脱敏前后证据：** 修复前，预览负载含 `no_lock: true` 但记录漏掉该字段，导致 `assets/figures.json` 中绑定为 `locked: true`。修复后，存储记录与重读的 `assets/figures.json` 一致（勾选 `locked: false`，不勾选 `locked: true`）。

**ISSUE-17 — 两类密码模式混用时整批失败**
- **修复（`0671e98` + 工作区改动）：** `pdfm/pipeline.py`（`encrypt_pdf` 新增仅限关键字参数 `owner_pw` / `user_pw` 覆盖，缺省保留环境变量回退）与 `pdfm/delivery.py`（逐份解析凭据，`owner-only` 显式传入 `user_pw=""`）。不改写 `os.environ`，密码不进入回执与日志。
- **测试：** `test_recheck_delivery.py` → `MixedProtectionTests`（2 项：两种顺序 + 无密码泄漏，以及保密计划拒绝、缺少凭据与后续文件失败回滚）。
- **预期与实测：** 预期 `user.pdf` 仅凭正确密码可打开、`owner.pdf` 任意顺序均可直接打开、保密计划拒绝 `owner-only`、后续出错时整批回滚。实测（两种顺序，临时测试密码仅通过子进程环境传入）：`user.pdf` 无密码或错误密码打不开、正确 `user` 密码可打开；`owner.pdf` 直接用 `fitz` 打开无需密码；含 `owner-only` 的 `confidential: true` 计划报 `confidential_delivery_rejected` 且不产生批次；`open-password` 缺少 `PDF_MASTER_USER_PASSWORD` 时报 `encryption_password_missing` 且 `details.missing` 只列变量名；注入后续输出失败时批次目录与暂存区全部清除。测试密码字符串未出现在任何回执或 `validation/workflow.log` 中。
- **脱敏前后证据：** 修复前，在环境中设置两类密码后运行 `mixed.json` 因 `owner.pdf` 要求打开密码而校验失败（`derived_output_invalid`、`owner_only_open`）。修复后，两种顺序排列均成功生成批次，`fitz` 打开检查确认 `user.pdf` 受密码保护而 `owner.pdf` 可直接读取。

**ISSUE-18 — 第一种水印预览覆盖母版预览**
- **修复（`0671e98` + 工作区改动）：** `pdfm/delivery.py`（`_preview_dir_for_watermark` 与 `deliver` 的审阅分支）。每种不同水印状态都渲染到独立目录：无水印为 `validation/delivery-preview/unmarked/`，有水印为 `validation/delivery-preview/wm-<sha256[:16]>/`，首项无水印变体同样隔离。同一变体目录中上次较大页数遗留的旧页面 PNG 会被清理。`--review` 不写入 `validation/preview/`；`preview` 仍为 `previews[0]`，每个 `options[]` 条目指向对应预览。
- **测试：** `test_recheck_delivery.py` → `ReviewPreviewIsolationTests.test_watermarked_master_preview_untouched_and_order_independent_sharing`。
- **预期与实测：** 预期交换顺序后母版 PDF、拼版与逐页 PNG 摘要不变，各预览可打开，相同水印共用一份预览，审阅不创建批次。实测：审阅前后（含两种输出顺序）母版 PDF、`validation/preview/contact_sheet.png` 及全部母版逐页 PNG 的 SHA-256 完全一致；`previews` 中每个 `contact_sheet` 和 `files` 条目均存在且可作为图片打开；相同水印字符串共用同一目录；`preview == previews[0]`；审阅期间 `exports/batches/` 数量不变，随后确认交付能正确产出各水印成品。
- **脱敏前后证据：** 修复前，先用 `--watermark "内部审阅"` 校验母版再审阅无水印在首位的 `review.json`，`contact_sheet.png` 摘要发生变化（尽管 `previews` 数组正确）。修复后，两种顺序下母版 `contact_sheet.png` 前后摘要完全一致。

**ISSUE-19 — 示例柱状图与标注数值比例不符**
- **修复（`0671e98` + 工作区改动）：** 调整 `examples/evaluation-report/content/20-chapter-2.md` 内联 SVG 的柱形几何，共用零基线 `y=160`（第一柱高 `70`、`y=90`，第二柱高约 `22.2`、`y≈137.8`，数值标签位置同步调整），`chart_svg.py` 未改动。通过临时副本上的 `quick-verify` 重新生成并覆盖了已跟踪的样例成品 `examples/evaluation-report/evaluation-report.pdf` 和 `contact_sheet.png`（未手改 `build/`、`validation/` 下的生成文件）。原始错误 SVG 仅保留在反向测试夹具中。
- **测试：** `test_recheck_visuals.py` → `BarChartProportionsTests`（3 项：几何验算通过、柱高/基线/标注一致、原始错误 SVG 反向用例）。
- **预期与实测：** 预期修正版几何偏差不超过 1 像素，错误样本仍触发 `chart_geometry_mismatch`。实测：修正版 SVG 执行 `--verify` 退出码 0，`ok: true`，`max_error_px: 0.0044`（`issues: []`）；原始错误 SVG 仍退出码 1，报 `chart_geometry_mismatch`（偏差约 `7.0919 px`）。更新后样例在临时副本上的 `quick-verify` 退出码 0，`status: passed`，0 错误、0 警告，共 9 页。
- **脱敏前后证据与样张：** 修复前，柱高为 `70` 和 `30`，标注却为 `4.1` 和 `1.3`。修复后，在重新生成的 `evaluation-report.pdf` 第 7 页实测矢量柱高为 `52.5 pt` 与 `16.6 pt`，共用基线 `y = 384.0 pt`（比值 `16.6/52.5 ≈ 1.3/4.1`）；已将第 7 页渲染为 PNG 并目视核对，柱高比例正确、共用零基线且标签无重叠。

**ISSUE-20 — 流程图的四个空框无法说明步骤**
- **修复（`0671e98` + 工作区改动）：** 新增成品配图 `examples/evaluation-report/assets/flow-labeled.png`（`1800 × 1000`，与原图配色和宽高比一致）：四个编号实心蓝框 `素材输入` → `结构确定` → `渲染成稿` → `交付发布` 依次用箭头相连，另有红色虚线面板 `缺失：复核环节（未执行）` 用箭头指向第 3 → 4 步之间的连线，并附图例区分已执行步骤与缺失环节。`examples/evaluation-report/content/10-chapter-1.md` 仅修改原有 `<figure class="figure" data-size="large">` 内的 `<img src>`、`alt` 与 `<figcaption>`，自动图位编号 `sec-10-fig-1` 保持不变。无标签原图 `assets/flow.png` 原样保留。样例 PDF 与拼版预览同 ISSUE-19 一并重新生成。
- **测试：** `test_recheck_visuals.py` → `FlowchartLabelTests`（4 项：新图存在且原图保留、src/图注/替代文字同步、默认样例校验与渲染、使用原始输入与同名替换测试）。
- **预期与实测：** 预期读者在正常阅读尺寸下能说出每一步、先后顺序及缺失复核位置，且同名换图测试仍用原始输入通过。实测：将 `evaluation-report.pdf` 第 5 页以 110 dpi 渲染并目视检查，四个步骤名称与子说明清晰无重叠，红色缺失标记直接指向第 3 步与第 4 步之间，图注与替代文字完整对应步骤与缺失位置。`quick-verify` 通过（0 错误、0 警告，9 页）；`pdf_project.py figures` 显示 `sec-10-fig-1` 指向 `assets/flow-labeled.png`；临时副本上用 `examples/style-covers.png`、原始 `assets/flow.png` 和当前同名 `assets/flow-labeled.png` 换图均退出码 0 且 `verification.ok: true`。
- **脱敏前后证据与样张：** 修复前，第 5 页为四个空框（`flow.png`）。修复后，`examples/evaluation-report/evaluation-report.pdf` 第 5 页嵌入 `flow-labeled.png`（样张已目视核对）；`assets/flow.png` 前后 SHA-256 完全不变（`c0ec367adcc8a0687cd06eee249738357782b537c9b5c6ba266f0abadaa712a7`）。

**ISSUE-21 — 两款封面将中文词语拆行**
- **修复（`0671e98` + 工作区改动）：** 根因是基础样式 `.cover-title` 的 `text-wrap: balance` 叠加偏窄的 `max-width`，把 10 字中文标题均衡断成 `5 + 5`（`文档生成系` / `统评估报告`）。仅在风格层 CSS 中修复，不对特定标题字符串写特例、也不注入 `<wbr>`：`swiss-minimal/style.css` 的 `.cover-title` 改为 `max-width: 6.5em; line-height: 1.12; text-wrap: pretty`；`editorial/style.css` 改为 `font-size: calc(var(--fs-cover) * 0.82); line-height: 1.18; max-width: 7em; text-wrap: pretty`；因第二个对照标题在 `standard`、`consulting-decision` 和 `technical-deepdive` 基线中也拆开了 `自动化`，对其 `style.css` 做了小幅 `max-width` / `text-wrap: pretty` 调整；`academic` 与 `styles_index.json` 未改动。
- **测试：** `test_recheck_visuals.py` → `CoverLineBreakTests`（5 项：六款风格 × 两个标题的 `quick-verify`、渲染 PDF 断行/末行孤字/裁切检查、与副标题/元信息/kicker 的 DOM 重叠检查、修改后风格工作区校验、风格索引完整性）。
- **预期与实测：** 预期六款封面在两个标题下均语义断行（`系统` 不拆）、无末行单字、无裁切且无副标题重叠。实测：12 次构建（`quick-verify`）全部 `status: passed` 且 `errors: 0`、`warnings: 0`；从 PDF 提取的封面标题行不含 `系\n统`，末行长度 ≥ 2（第二个标题末行 ≥ 4 且不含 `自\n动化`）；DOM 边界框检查显示与 `.cover-subtitle`、`.cover-meta`、`.cover-kicker` 均无重叠且无裁切；修改过的风格工作区执行 `template_tool.py validate` 均为 `problems: []`。
- **脱敏前后证据与样张：** 标题 `文档生成系统评估报告` 修改前后提取的封面行：`swiss-minimal` 由 `['文档生成系', '统评估报告']` 变为 `['文档生成系统', '评估报告']`；`editorial` 由 `['文档生成系', '统评估报告']` 变为 `['文档生成系统', '评估报告']`（`standard`、`academic`、`consulting-decision`、`technical-deepdive` 保持单行 `['文档生成系统评估报告']`）。六款风格在两个标题下的封面均已渲染为 PDF 和 PNG 并在验证阶段目视检查；仓库随附的 `evaluation-report.pdf`（`standard` 风格）封面保持单行且排版整洁。
