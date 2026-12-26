> 本文件是英文原件 [docs/html-pdf-mapping.md](../html-pdf-mapping.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 分页 HTML 到 PDF —— 能力映射

交付的 PDF 实际包含什么，逐项说明，并沿用项目通行的保真度标签：`Native`（原生：真正的 PDF 特性）、`Normalized`（归一化：以更简单但可编辑的形式保留）、`Approximate`（近似：视觉接近，需核验）、`Out of scope`（不在范围）。这些陈述在参考环境上测得，并在有检查项名称时由 `pdf_check.py` 再次核验。

## 文本与字体

| 特性 | 标签 | 说明 |
|---|---|---|
| 可选、可搜索文本 | Native | 每一页都是真实文本；纯图片页会报告为 `image_only_page` |
| 嵌入字体 | Native | 静态字体以 `Identity-H` 嵌入为 Type0/CID 子集 |
| 可变字体 | Approximate | Chromium 回退为 Type 3 轮廓；文本仍可提取。报告为 `font_type3` |
| 中日韩文本 | Native | 已用 SimSun、Microsoft YaHei、DengXian、KaiTi、FangSong、SimHei 验证 |
| 拉丁文本 | Native | 已用 Times New Roman、Arial、Georgia、Segoe UI、Consolas 验证 |
| 页眉页脚 | Native, untagged | 渲染后用嵌入的静态字体绘制；真实文本，位于结构树之外 |
| 首字下沉、小型大写、字距 | Native | CSS 文本特性打印为矢量文本 |

## 结构与导航

| 特性 | 标签 | 说明 |
|---|---|---|
| 标题层级 | Native | 每节一个一级标题；层级跳跃由 `heading_level_skip` 警告 |
| 书签大纲 | Native | 从清单与页码映射重建；检查一致性（`outline_mismatch`） |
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
| 图片裁剪、圆角 | Native | 图形上使用 CSS `border-radius` 与 `clip-path` |
| 表格 | Native | 真实文本；表头行重复；行不拆分；斑马纹与紧凑变体 |
| 透明度 | Native | 通过 ExtGState |
| 由 DSL 生成的图（Mermaid、Graphviz） | Out of scope | 请撰写内联 SVG 或使用图表 |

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
| 加密 | Native | 发布时 AES-256；密码只来自环境变量 |
| 权限 | Native | 打印、复制、批注、修改、无障碍、表单 |
| 水印 | Native | 渲染后绘制的对角文本 |
| 保源编辑 | Native | `pdf_edit.py`：元数据、书签大纲、页码、水印、合并、拆分、提取、旋转、重排、涂黑、页面标签 |
| 重建页面编辑后的标签结构 | Lost | 合并、拆分、提取、删除与重排会丢弃结构树；工具会报告 |
| 表单字段、JavaScript、嵌入式媒体 | Out of scope | 不产出 |

## 如何重新测量

```bash
python3 skills/pdf-master/scripts/pdf_project.py quick-verify <project> --json
python3 -c "import fitz; d = fitz.open('<project>/build/draft.pdf'); print(d.get_toc()); print([f for p in d for f in p.get_fonts(full=True)][:8])"
```

报告的 `pdf` 阶段每次运行都会重新检查页面几何、字体、映射页上的文本、大纲、链接、页面标签、元数据、标签与安全边距。
