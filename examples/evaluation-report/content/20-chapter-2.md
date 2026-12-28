---
subtitle: 用受约束的中间语言把判断与执行分开
---

# 方案设计

方案的核心是引入一层项目规范化的中间语言：内容只表达语义，主题负责外观，脚本负责确定性步骤，模型负责判断。

## 三层分工

<div class="columns" data-cols="3">
<div class="col"><p class="lead">内容层</p><p>只写语义与结构，不写样式。</p></div>
<div class="col"><p class="lead">主题层</p><p>颜色、字号、页边距全部来自令牌。</p></div>
<div class="col"><p class="lead">脚本层</p><p>构建、渲染、质检、发布都可重复。</p></div>
</div>

## 实施节奏

<div class="timeline">
<div class="timeline-item" data-state="done"><p class="small muted">第 1 周</p><p>契约与脚本</p><p>冻结中间语言与质检规则。</p></div>
<div class="timeline-item" data-state="current"><p class="small muted">第 2–3 周</p><p>模板库</p><p>沉淀风格、版式与文档类型。</p></div>
<div class="timeline-item" data-state="upcoming"><p class="small muted">第 4 周</p><p>接入验收</p><p>用真实报告跑通端到端。</p></div>
</div>

## 关键步骤

<ol class="steps">
<li>导入素材并生成结构化摘要。</li>
<li>在活动上下文里完成结构设计，直接写作。</li>
<li>一键构建、质检、渲染并查看拼版预览。</li>
<li>最多一轮修复后发布。</li>
</ol>

## 效果对比

<figure class="figure chart">
<svg class="chart-svg" viewBox="0 0 360 180" width="360" height="180" role="img" aria-label="改造前后返工轮次对比柱状图" data-chart="bar">
<rect x="40" y="90" width="50" height="70" fill="#8a9099"></rect>
<rect x="120" y="137.8" width="50" height="22.2" fill="#1456c8"></rect>
<text x="40" y="80" font-size="11" fill="#5b6169">改造前 4.1 轮</text>
<text x="120" y="127.8" font-size="11" fill="#5b6169">改造后 1.3 轮</text>
<line x1="30" y1="160" x2="330" y2="160" stroke="#d5d9df" stroke-width="1"></line>
</svg>
<figcaption>平均返工轮次：改造前 4.1 轮，改造后 1.3 轮</figcaption>
</figure>

<blockquote class="pull">
<p>让模型做判断，让脚本做执行，让人类在闸口做决定。</p>
</blockquote>
