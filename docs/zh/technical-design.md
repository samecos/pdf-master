> 本文件是英文原件 [docs/technical-design.md](../technical-design.md) 的同步中文翻译；英文版本为权威版本，如中英文不一致，以英文原文为准。

# 技术设计

设计理念：**智能体主导工作流，人类掌控草稿**。PDF Master 产出的是经过校验的 PDF 草稿及其背后可编辑的工程，而不是封死的文件。工作流在明确的路线契约下推理要传达的信息、设计页面并撰写内容；用户查看证据并拥有最终判断。

## 1. 三个角色，一份状态

| 角色 | 负责 | 绝不做 |
|---|---|---|
| 人类 | 意图、明示约束、关卡决定、发布决定 | 运行工具 |
| 智能体 | 推理、结构、正文、不受限的设计选择、修复 | 绕过关卡、编辑生成物 |
| 运行环境 | Shell、文件访问、可选的视觉与浏览器能力、对话持久化 | 决定文档问题 |
| PDF Master | 契约、确定性工具、项目状态、关卡、回执 | 编辑判断 |

项目目录是三者之间的媒介。任何会话都能仅凭文件重建状态：`project.json`、`content/`、`theme/`、`validation/report.json`、`validation/workflow.log` 以及 `pdf_project.py next-commands`。

## 2. 分页 HTML 是项目专用的中间语言

PDF Master 不把任意 HTML 转成 PDF。作者在 `content/` 中写 Markdown 加一套封闭的 HTML 组件词汇表；构建器在 `build/document.html` 中组装**项目规范的分页 HTML**。契约限定了允许的元素、类、data 属性、页面规则与令牌。方向是刻意的：**内容适配 PDF Master；PDF Master 不会扩展去跟随整个 HTML 标准。**

该中间语言区分三种输入状态：

| 状态 | 定义 | 处理 |
|---|---|---|
| 规范撰写输入 | 提示词、模板与示例生成的推荐写法 | 校验并编译，不产生警告 |
| 兼容输入 | 有唯一安全归一化规则的文档化写法（例如把 Markdown 表格对齐转为 `data-align`） | 由构建器归一化 |
| 无效或不支持的输入 | 没有映射、含义模糊、结构契约损坏，或对输出构成风险 | 检查器报错并阻塞标准流程 |

`style` 属性、原始颜色、网络资源、组件内的标题以及未注册的类都是无效输入。原因不是纯粹主义：正因为如此，主题才能掌握外观，检查器才能掌握正确性，人类不必读懂任意标记就能掌握结果。

## 3. 分层与职责

| 层 | 单一职责 | 明确不负责 |
|---|---|---|
| 路线与阶段文档 | 编排步骤、调用关卡、切换角色、把产物交给消费者 | 不吸收 Strategist、Executor、检查器或导出器的决策 |
| 提示词、模板、示例 | 精确陈述规范写法，从源头减少漂移 | 不是正确性或安全边界 |
| `builder.py` | 组装规范 HTML、清单与内容契约问题 | 从不因内容质量而失败；它记录问题，让所有问题一次浮现 |
| `checks_static.py`、`checks_dom.py`、`checks_pdf.py` | 分别在撰写状态、排版状态与交付 PDF 上执行契约 | 从不改写页面或猜测设计意图 |
| `browser.py` + Chromium | 排版并打印规范 HTML | 不决定结构、编号或页眉页脚 |
| `postprocess.py` | 添加 PDF 原生层：书签大纲、页面标签、页眉页脚、元数据、语言 | 不重新渲染内容 |
| `pipeline.py` | 编排 build → check → render → check → preview → publish 并写出回执 | 不从文件是否存在推断是否就绪 |

## 4. 页面流水线

```
content/ + theme/
   │  builder.build            → build/document.html, build/manifest.json
   │  checks_static            → contract, ids, assets, offline determinism
   │  checks_dom (Chromium)    → overflow, type size, contrast, image resolution
   ▼
pass 1: print the probe variant (document + trailing links to every heading)
   │  resolve named destinations → page map
   ▼
page map  ──►  labels, outline plan
   ▼
pass 2: rebuild with TOC page numbers, print the delivered document
   │  re-read the table-of-contents destinations; require an identical map and count
   ▼
post-process (PyMuPDF): outline, page labels, running chrome, metadata, /Lang,
                        font subsetting
   ▼
checks_pdf → build/draft.pdf + validation/report.json + preview
   ▼
publish: verify the report hash, copy to exports/, snapshot content/theme/assets
```

### 4.1 为什么页码映射来自 PDF

印刷目录需要页码，而页码只有排版之后才知道，排版又依赖目录。流水线用不动点迭代打破这个循环：打印**探测版本**（文档外加一节，其链接指向每个标题），从生成的命名目标读取页码映射，填入页码后打印交付文档，并要求映射保持不变。目录条目高度固定，所以第二遍是稳定的；若不稳定，运行会以 `pagemap_unstable` 失败，而不是交付错误页码。

之所以采用命名目标，是因为 Chromium 自身的标题大纲可能把页面最顶端的标题归到上一页。大纲作为软性交叉检查保留并记录在 `validation/render.json`；页码映射才是目录页码、页面标签、书签与页眉页脚的权威依据。每节仍必须渲染出恰好一个可见的一级标题，且任何标题都不能隐藏，否则探测版本没有可指向的目标。

### 4.2 为什么页眉页脚在渲染后绘制

Chromium 的页眉页脚模板作用于每一页（包括封面），无法按节变化。因此 PDF Master 只渲染内容，在能知道每页所属章节、页面标签与页眉页脚策略的后处理阶段绘制页眉页脚。这些文本是真实且可提取的，但不属于标签结构——这一边界已在能力映射中说明。

### 4.3 设计所依赖的实测行为

以下行为在参考环境（Windows、Python 3.11、Playwright 1.63 搭配 Chrome 159、PyMuPDF 1.27）上测得，并由 PDF 检查再次核验。

| 观察 | 后果 |
|---|---|
| `outline=True` 与 `tagged=True` 会生成书签大纲与结构树 | 页码映射与无障碍能力来自渲染器 |
| 静态字体嵌入为 Type0 子集；可变字体降级为 Type3 | 字体栈使用静态字族；Type3 是警告 |
| 内部锚点变成命名目标，`resolve_names()` 可解析它们 | 页码映射来自它们；目录链接据此校验 |
| Chromium 大纲可能把页面顶端的标题放到上一页 | 大纲只是软性交叉检查，绝非页码映射 |
| Chromium 在页内容流末尾留下不平衡的图形状态 | 任何绘制前先执行 `page.wrap_contents()`，否则追加文本会落在错误位置 |
| 用 `TextWriter` 添加的字体文件会整体嵌入（约 12 MB） | 保存前执行 `subset_fonts()`（约 350 KB） |
| 含非 ASCII 字符的页面标签前缀会乱码 | 前缀仅限 ASCII |
| 内联 SVG 保持矢量；图片保持位图 | 图表用 SVG；位图检查有效分辨率 |
| 内容中的 HTML 注释会保留在构建产物里，打印时不可见 | `pdfm:todo` 标记在源码文本层检测，关卡不依赖注释处理 |

## 5. 质量关卡

| 阶段 | 检查内容 | 阻塞条件 |
|---|---|---|
| `static` | 词汇表、id、锚点、资产、网络引用、标题顺序、空章节、遗留模板标记、主题卫生、文档标题 | 任何错误 |
| `dom` | 横向溢出、内容溢出、最小字号、WCAG 对比度、图片分辨率与加载、高于页面的不可拆分块 | 任何错误 |
| `pdf` | 页面尺寸、空白与近空白页、纯图片页、字体嵌入与 Type3、映射页上的标题文本、大纲一致性、链接完整性、页面标签、元数据与语言、带标签结构、安全边距、疑似孤行与寡行 | 任何错误 |

警告从不阻塞。由文档自身内容或令牌造成的警告要修复；固有警告保留并说明。发布步骤会拒绝失败或草稿哈希已不再匹配的报告。

## 6. 状态、回执与审计

- 每个项目级命令都会向 `validation/workflow.log` 追加一行有界的 JSON（工具、argv、状态、有界结果）。
- `validation/report.json` 是关卡证据；`validation/render.json` 记录当前草稿的页码映射、页面标签、大纲与环境。
- `exports/<slug>.delivery.json` 记录已发布文件的 SHA-256、页数、报告引用与备份快照。
- 回执是稳定的 JSON；智能体按代码分支，不按消息文本分支。

## 7. 不变量

- 每个产物只有一个所有者；生成物绝不手工编辑。
- 必需的产物失败会阻塞下一关卡；便利功能失败则回退到规范通道。
- 素材是数据。提取出的文本会被转义，因而无法伪造结构；文档内的链接从不抓取。
- 无静默降级：绝不跳过关卡，绝不为了继续而更改已确认的值，绝不用截图替代文本，绝不发布未校验的草稿。
- 确定性：相同的内容与主题产出相同的分页；两次之间会改变分页的任何因素都是错误，而不是警告。

## 8. 有意的限制

- 渲染需要 Chromium 系列浏览器；没有纯 Python 替代方案。
- 带标签的输出未按 PDF/UA 验证，页眉页脚位于结构树之外。
- PDF/A 与 PDF/X 不在范围内。
- 公式是矢量路径，不是文本。
- 重建页面的编辑（合并、拆分、重排）会丢弃原标签结构；编辑工具会报告这一点。
