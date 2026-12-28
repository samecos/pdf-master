> 本文件是英文原件 [docs/html-pdf-mapping.md](../html-pdf-mapping.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 分页 HTML 到 PDF —— 能力映射

交付的 PDF 实际包含什么，逐项说明，并沿用项目通行的保真度标签：`Native`（原生：真正的 PDF 特性）、`Normalized`（归一化：以更简单但可编辑的形式保留）、`Approximate`（近似：视觉接近，需核验）、`Out of scope`（不在范围）。这些陈述在参考环境上测得，并在有检查项名称时由 `pdf_check.py` 再次核验。

## 文本与字体

| 特性 | 标签 | 说明 |
|---|---|---|
| 可选、可搜索文本 | Native | 每一页都是真实文本；纯图片页会报告为 `image_only_page` |
| 文字被裁切或重叠 | Checked | `text_clipped` 与 `text_overlap` 在浏览器中实测 |
| 嵌入字体 | Native | 静态字体以 `Identity-H` 嵌入为 Type0/CID 子集 |
| 可变字体 | Approximate | Chromium 回退为 Type 3 轮廓；文本仍可提取。报告为 `font_type3` |
| 中日韩文本 | Native | 已用 SimSun、Microsoft YaHei、DengXian、KaiTi、FangSong、SimHei 验证 |
| 拉丁文本 | Native | 已用 Times New Roman、Arial、Georgia、Segoe UI、Consolas 验证 |
| 页眉页脚 | Native, untagged | 渲染后用嵌入的静态字体绘制；真实文本，位于结构树之外 |
| 首字下沉、小型大写、字距 | Native | CSS 文本特性打印为矢量文本 |

## 结构与导航

| 特性 | 标签 | 说明 |
|---|---|---|
| 标题层级 | Native | 每节一个一级标题；从壳标题 `h1`（或前一标题）起发生层级跳跃时由 `heading_level_skip` 报错误 |
| 标题断行 | Native | 章节标题与封面标题自动均衡各行；末行只剩一个字时报告 `title_last_line_short`（建议性） |
| 书签大纲 | Native | 从清单与页码映射重建，规整跳级层级并写入标题首行精确落点；检查一致性（`outline_mismatch`），落点偏离标题行时报告 `outline_dest_off_target`（警告） |
| 目录 | Native | 生成时带引导点、可用链接与印刷页码；检查链接目标（`toc_link_mismatch`） |
| 页面标签 | Native | 通过 PDF 页面标签范围支持罗马、十进制与字母样式；前缀仅限 ASCII |
| 印刷页码 | Native | 按标签规则绘制；`page_label_mismatch` 检查它们 |
| 内部链接 | Native | 锚点变成命名目标；`broken_internal_link` 检查可解析性 |
| 外部链接 | Native | URI 注释；`http://` 会标记为 `insecure_link` |
| 带页码的交叉引用（“见第 7 页”） | Out of scope | 不生成 |

## 页面几何

| 特性 | 标签 | 说明 |
|---|---|---|
| 页面尺寸与方向 | Native | A4、A3、B5、16k、Letter、Legal；`page_size_mismatch` 检查每一页 |
| 页边距、装订线、镜像边距 | Native | 来自令牌；双面使用 `:left` / `:right` 页面规则 |
| 命名页（封面、出血页） | Native | 零边距的 `@page cover` 与 `@page fullbleed` |
| 分页、奇数页起始 | Native | `break: page`、`odd`、`none`；奇数页起始前的空白左页是有意为之 |
| 短序列跨页 | Checked | 不超过四项的步骤、清单或时间线序列跨页时报告 `sequence_split`（建议性） |
| 孤行与寡行 | Native | `orphans: 2; widows: 2`；从 PDF 报告疑似违规 |
| 出血与裁切框 | Out of scope | Chromium 只设置 MediaBox 与 CropBox |
| 安全边距 | Checked | `text_outside_margins` 报告越过边距的文本 |

## 图形与数据

| 特性 | 标签 | 说明 |
|---|---|---|
| 内联 SVG | Native | 保持矢量；其中的文本保持 `<text>` |
| CSS 形状、线条、渐变 | Native | 打印为矢量 |
| 图表 | Native | `chart_svg.py` 输出带真实文本的令牌配色 SVG |
| 公式 | Approximate | `formula_svg.py` 输出矢量路径，不是可选文本 |
| 位图 | Native | 原样嵌入；检查有效分辨率（`image_low_resolution`、`image_resolution_warning`） |
| 图注与图同页 | Checked | 图注必须可提取（`caption_text_missing`）；图离开提出它的段落时报告 `figure_context_split`（建议性） |
| 图片裁剪、圆角 | Native | 图形上使用 CSS `border-radius` 与 `clip-path` |
| 表格 | Native | 真实文本；表头行重复（`table_header_not_repeated`）；行不拆分；斑马纹与紧凑变体 |
| 透明度 | Native | 通过 ExtGState |
| 由 DSL 生成的图（Mermaid、Graphviz） | Out of scope | 请撰写内联 SVG 或使用图表 |

### 图位绑定、裁切与替换

`assets/figures.json`（schema `pdf-master-figures/1`）把每个稳定图位编号（`<figure>` 上的 `data-figure-id`，或自动编号 `<section-id>-fig-<ordinal>`）绑定到一个素材、它的出处、规划和裁切（`fit`、`focus`、`aspect`）。构建器会解析该记录，被绑定的素材因此成为构建的输入；没有记录的内容照常构建。绑定的素材缺失时报告 `figure_asset_missing`（绑定已锁定时为错误）。`pdf_project.py figures` 列出图位，`match-figures` 离线排序本地候选：没有视觉响应就不批准任何图，并且从不使用网络。`chart_svg.py` 生成的图表会按数据校验几何，误差不超过一个像素（`--verify`）。

`figure_assets.py` 是该记录的唯一写入者。它替换、裁切、锁定、解锁和撤销单个图位，写出前后对比与并排图片，并在应用后重建整份草稿。`contain` 显示整张图；`cover` 需要显式的 `aspect`，以构建文档中的一条生成样式规则输出（绝不使用内联样式），因此图片围绕焦点裁切且不变形。有效分辨率按裁切后仍可见的像素估算；过低或裁掉过多会给出警告，裁切证据图需要显式确认。换用不同的图片时，必须先有视觉结论或人工确认才能应用。

预览页列出图位，通过仅限本机回环的暂存入口上传替换图（限制字节数与像素数、实际解码、会话令牌、服务端分配文件名），显示试算对比，并记录带图位编号、预期版本和草稿摘要的请求。只有 `figure_assets.py request <id>` 会应用它，每个请求只应用一次；版本或摘要已过期时拒绝。

## 无障碍与元数据

| 特性 | 标签 | 说明 |
|---|---|---|
| 带标签 PDF 结构树 | Native | Chromium 的 `tagged` 输出；`not_tagged` 是错误 |
| 替代文本 | Checked | 图片必须有 `alt`，SVG 必须有 `role="img"` 与 `aria-label`，由词汇表要求 |
| 文档语言 | Native | 目录 `/Lang`；`metadata_lang_missing` 是错误 |
| 标题、作者、主题、关键词 | Native | 来自项目元数据 |
| 标题层级顺序 | Checked | 报告跳过的层级 |
| PDF/UA 合规 | Out of scope | 不验证也不声称 |
| PDF/A、PDF/X | Out of scope | 不转换 |

## 交付

| 特性 | 标签 | 说明 |
|---|---|---|
| 草稿与发布产物 | Native | `build/draft.pdf` 与带 SHA-256 回执的 `exports/<slug>.pdf` |
| 草稿与输入绑定 | Native | 报告记录带版本号的输入摘要（`pdf-master-inputs/1`）；输入已变化或缺少该记录的报告会被拒绝发布（`inputs_stale`、`inputs_unverified`） |
| 交付配置与命名输出 | Native | `render_pdf.py --plan` / `--deliver`：每个输出可选可搜索 PDF、纯图片 PDF 或逐页图片 ZIP；写入唯一的 `exports/batches/<batch>/` 与 `delivery.json`；旧发布路径不变 |
| 纯图片 PDF | Normalized（无文本） | 按 150/300 dpi 逐页渲染已校验页面，放入物理尺寸与方向相同的新页面；页数、顺序与尺寸一致；没有隐藏文字层、书签、链接、页面标签与结构树；重新打开时校验（`derived_output_invalid`） |
| 逐页图片 | Native | ZIP 内为补零的 `page-001.png`…，150/300 dpi；核对数量、顺序与像素尺寸；不混入预览图 |
| 保密交付 | Native（策略） | 与 `document.confidentiality` 分开保存；只接收需要打开密码的 PDF；拒绝 ZIP、未保护与仅所有者密码的输出；缺少凭据时停止交付 |
| 交付审阅 | Native | `--review` 校验草稿并返回文件名、预估大小、能否检索、是否需要打开密码与预览，不发布 |
| 本地工程可读 | Note | 批次只含交付文件；原件、预览、备份、草稿与暂存目录留在本地且可读，回执会说明这一点 |
| 打开密码与权限 | Native | AES-256；`open-password` 需要两个环境变量密码，没有密码无法打开页面，错误密码被拒绝；权限位在重新打开时核对；`owner-only` 无需密码即可打开并给出警告 |
| 权限 | Native | 打印、复制、批注、修改、无障碍、表单 |
| 水印 | Native, untagged | 每页（含封面）一个居中的 45° 文字水印；每种水印一份已校验草稿，在栅格化之前加盖 |
| 保源编辑 | Native | `pdf_edit.py`：元数据、书签大纲、页码、水印、合并、拆分、提取、旋转、重排、涂黑、页面标签 |
| 重建页面编辑后的标签结构 | Lost | 合并、拆分、提取、删除与重排会丢弃结构树；工具会报告 |
| 表单字段、JavaScript、嵌入式媒体 | Out of scope | 不产出 |

## 如何重新测量

```bash
python3 skills/pdf-master/scripts/pdf_project.py quick-verify <project> --json
python3 -c "import fitz; d = fitz.open('<project>/build/draft.pdf'); print(d.get_toc()); print([f for p in d for f in p.get_fonts(full=True)][:8])"
```

报告的 `pdf` 阶段每次运行都会重新检查页面几何、字体、映射页上的文本、大纲、链接、页面标签、元数据、标签与安全边距。
