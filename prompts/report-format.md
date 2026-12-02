# 快评版式（Executive Brief）

本文件规定快评 `{报告名}-快评-{日期}.md` 的版式。快评会被投资团队的其他成员阅读，并转成 PDF，因此必须使用本文件定义的版式组件。组件的样式由 `assets/report-style.css` 提供，本文件与样式表同源；样式表改动时必须同步检查本文件。

通用纪律（三段式、计算引用、搜索证据、输出纪律）见 `prompts/rules.md`，本文件不复述。

## 何时使用

| 产物 | 受众 | 版式 |
|---|---|---|
| 快评 `{报告名}-快评-{日期}.md` | 己方投委会成员，做初步是否继续推进的判断 | 使用版式组件（骨架 D），转 PDF |
| 首轮讨论 `{报告名}-首轮讨论-{日期}.md` | 内部，面谈时使用 | 朴素 Markdown，不用组件，转 PDF |
| 问题清单 `{报告名}-问题清单-{日期}.md` | 内部工作文件，翻查推理链与证据 | 朴素 Markdown，不用组件，转 PDF（finalize 写入附录后重渲染） |

快速判断：文件要给团队里更多的人阅读的，用组件；只给自己面谈和翻查的，用朴素 Markdown。

## 组件的写法契约（硬规则）

组件通过 `<div class="…">` 内嵌在 Markdown 中。渲染器不会解析裸 `<div>` 里的 Markdown，必须按下面三条写：

1. 容器 `<div>` 里要放 Markdown 列表、表格或 `[来源](url)` 链接时，该容器必须加 `markdown="1"`。
2. 只含行内 Markdown（粗体、行内链接）的叶子 `<div>`，加 `markdown="span"`；**同时它外面的每一层 `<div>` 都必须加 `markdown="1"`**，否则内层属性不生效（实测：外层 `finding` 不加 `markdown="1"` 时，内层 `finding-body` 的粗体与链接按字面输出）。
3. 不加这两个属性的 `<div>`，内部的 Markdown 会按字面文字输出（星号、短横线、方括号原样显示）。只含纯文字的叶子 `<div>` 不需要属性；也可以直接写 HTML 标签（`<strong>`、`<ul><li>`）代替 Markdown。

渲染限制：

- 不得在报告中使用图片与脚本。渲染器会把所有 `<img>` 换成文字占位，移除 `script`、`iframe`、`object`、`video`。
- 链接只写 `http://`、`https://` 或 `#` 开头的地址，其他地址的 `href` 会被丢弃。
- 不依赖外部字体、外部样式或任何联网资源；渲染全程离线。

组件内引用计算回执时，`[calc:` 标记必须是纯文本，与 display 之间不得有空格，也不得在两者之间插入 `<strong>` 等标签。需要强调数字时，把强调标签包在「display 加标记」整体的外面，或不强调。

## 组件（class 名不可改，不可发明新 class）

### 1. rating-card · 整体评级卡

用途：快评顶部，整份文件只出现 1 次。

三档：

- `rating-card rating-go` 绿色（推荐继续）
- `rating-card rating-hold` 金色（谨慎、暂缓）
- `rating-card rating-stop` 红色（不推荐、放弃）

```html
<div class="rating-card rating-hold">
<div class="rating-label">综合评级</div>
<div class="rating-value">谨慎 · 暂缓</div>
<div class="rating-note">收入口径与现金流存在多处矛盾，核心增长假设暂不成立</div>
</div>
```

评级映射（评级由终裁步骤给出，5 级制）：

| 评级 | rating-card 档 | verdict 档 |
|---|---|---|
| 强烈推荐、推荐 | rating-go | verdict-go |
| 中性 | rating-hold | verdict-hold |
| 谨慎 | rating-hold | verdict-hold |
| 不推荐 | rating-stop | verdict-stop |

### 2. finding · 发现卡

用途：快评「核心发现」中的每一条发现，一条发现一张卡。

三档：

- `finding-critical` 红竖条（🔴 阻断级）
- `finding-warning` 琥珀竖条（⚠️ 警示级）
- `finding-ok` 绿竖条（✅ 已核实的正面确认，快评中少用）

编号：`finding-tag` 用 `F-01`、`F-02` 递增；`finding-conf` 写置信度（高、中、低）；`finding-foot` 写依据位置（报告章节、搜索证据编号 `E-xx`）；用到计算时写「计算明细见问题清单附录」，不列回执编号。

卡内正文写成三行带标签的短段：「事实陈述」「面谈开场问话」「对 go/no-go 的影响」。标签让读者一眼找到要用的那一行，不用在一段话里自己拆。`finding-body` 是叶子，不加 `markdown` 属性，用 `<strong>` 与 `<br>` 写标签和换行，不写 Markdown 语法；`[calc:` 标记仍是纯文本。

```html
<div class="finding finding-critical" markdown="1">
<div class="finding-head"><span class="finding-sig">🔴</span><span class="finding-tag">F-01 · 财务红旗</span><span class="finding-conf">置信度：高</span></div>
<div class="finding-title">应收账款增速远高于收入增速，回款质量存疑</div>
<div class="finding-body">
<strong>事实陈述</strong> 报告 §4.1 的应收账款增速与 §3.2 的收入增速之比为 4.45x[calc:c-a3f9-0012-ar_vs_revenue_growth]，高于口径阈值，与 §2 中「现金流健康」的表述相互矛盾。<br>
<strong>面谈开场问话</strong> 想请教一下，§4.1 的应收账款增长与 §2 讲的现金流健康，两者在账期上是怎么对应的？<br>
<strong>对 go/no-go 的影响</strong> 若回款质量属实偏弱，收入确认口径与增长假设都要打折，是否进入下一轮取决于此。
</div>
<div class="finding-foot">依据：报告 §2、§3.2、§4.1；计算明细见问题清单附录</div>
</div>
```

（示例为虚构数据，回执编号仅作格式示意。）

### 3. callout · 提示框

用途：数据可信度警示、未验证提示、边注。数据可信度警示一律用 `callout`，不用 `finding`（`finding` 专指挑战发现）。含列表时容器加 `markdown="1"`。

```html
<div class="callout callout-open" markdown="1">
<div class="callout-title">⚠ 未验证提示</div>

- 市场规模：搜索无结果，⚠️ UNVERIFIABLE
- 经营性现金流：报告未披露，⚠️ UNVERIFIABLE

</div>
```

纯文字的警示直接写：

```html
<div class="callout callout-open">
<div class="callout-title">⚠ 数据可信度提示（L2 · 卖方整理数据）</div>
本报告核心财务数字来自卖方整理的材料，未经第三方审计交叉验证，结论仅是基于有限信息的初步判断。
</div>
```

### 4. verdict · 决策块

用途：快评结尾，整份文件只出现 1 次，与顶部的 rating-card 首尾呼应。

三档：`verdict verdict-go`（推进）、`verdict verdict-hold`（暂缓或附条件推进）、`verdict verdict-stop`（放弃）。

```html
<div class="verdict verdict-hold">
<div class="verdict-label">建议</div>
<div class="verdict-value">暂缓</div>
<div class="verdict-cond">首轮面谈中澄清收入确认口径与回款节奏后，再决定是否进入正式尽调</div>
</div>
```

### 5. kpi-row · 四格关键指标（可选）

Pre-DD 的财务数据通常不足以支撑四格完整指标，快评不强制使用。数据充足时可以在综合评级之后酌情加入，必须恰好 4 格，少于 4 项就不用。`kpi-delta` 三档：`neg`（红，下行或负向）、`pos`（绿，上行或正向）、`neu`（琥珀，中性或警示）。`kpi-value` 里的单位用 `<span>` 包起来；`kpi-delta` 写简短对比，不超过 14 字。每个数字同样必须来自报告原文、计算回执或搜索证据；KPI 卡内放不下 `[calc:` 标记时，不要使用该卡，改在正文中引用。

```html
<div class="kpi-row">
<div class="kpi"><div class="kpi-label">报告收入</div><div class="kpi-value">2.1<span>亿元</span></div><div class="kpi-delta neu">口径待核实</div></div>
<div class="kpi"><div class="kpi-label">报告毛利率</div><div class="kpi-value">55<span>%</span></div><div class="kpi-delta neg">明显高于行业</div></div>
<div class="kpi"><div class="kpi-label">报告应收</div><div class="kpi-value">0.5<span>亿元</span></div><div class="kpi-delta neu">需结合账期看</div></div>
<div class="kpi"><div class="kpi-label">报告净利润</div><div class="kpi-value">0.3<span>亿元</span></div><div class="kpi-delta neu">现金流未披露</div></div>
</div>
```

（示例为虚构数据，只放报告原文数字，不放推算值。）

### 6. 项目元数据块

用途：标题下第一个 `>` 引用块，样式表自动渲染为深底等宽字体的信息块。

```markdown
> **项目名称** 示例项目
> **阶段** Pre-DD
> **分析日期** 2026-12-01 　·　 **版本** v1.0
> **密级** 机密 · 仅供内部使用
```

### 7. 标准 Markdown 元素

表格、列表、强调在组件之外不需要 class，样式表自动美化：表格自动套深色表头；`-` 列表自动换成金色标记；`**强调**` 带金色高亮；🔴 ⚠️ ✅ 在表格单元里直接使用。

## 骨架 D · Pre-DD 快评

```text
# {标的} Pre-DD 投资初判

> 项目元数据块（项目名称 / 阶段 = Pre-DD / 分析日期 / 版本 / 密级）

[图片页声明]                  报告有图片页时，在元数据块之后写一次「本报告第 a–b 页为图片页，数字取自转写稿」，正文页码不再逐处加「（图）」
[数据可信度警示 callout]      非 L0 必须有；L3 时标题写明「严重警示」并置于最前；因无财务报表定为 L2 时写明「无财务报表」
[未验证提示 callout]          有 ⚠️ UNVERIFIABLE 项时必须有；列出未验证的要点与缺失字段

## 综合评级

<rating-card rating-{go|hold|stop}>
是否继续推进的初判一句话（与结尾 verdict 呼应）

## 各维度结论

标准 Markdown 表格，六个维度各一行：
商业模式 / 投资逻辑 / 财务红旗 / 估值合理性 / 团队与执行力 / 外部环境与合规红旗
列：维度 | 判定（✅ / ⚠️ / 🔴 纯符号）| 一句话结论
某维度经自我反驳后没有成立的发现，写「无成立发现」

## 核心发现

<finding finding-{critical|warning}> × N
只收经过自我反驳仍然成立的发现，一条发现一张卡，卡内三行带标签
外部证据只引 `E-xx` 编号，不写检索词、网址等四项

## 跨维度交叉验证（可选）

同一主题在 ≥2 个维度独立出现时才加，标准 Markdown 表格：
主题 | 出现维度 | 一致性描述

## 决策建议

决策块之前写一行：外部证据四项明细见问题清单「外部证据索引」
<verdict verdict-{go|hold|stop}>
继续推进的条件，或暂缓、放弃的原因
```

骨架约束：

- 核心发现一般为 5 到 10 条；单个维度不超过 3 条。
- 不为凑维度、凑条数而保留已被自我反驳驳倒的条目：某维度无成立发现时，在「各维度结论」中写「无成立发现」；存活发现不足 5 条时，在「核心发现」开头用一句话如实说明，不补写。
- 未验证提示中的未验证占比，数字必须带计算回执（`unverified_ratio`）；占比大于 60% 时，callout 标题写明「显著警示」，并在正文说明本快评以方向性判断为主。
- 无资料清单，无各章节攻防摘要，不使用 `priority-grid`。
- 骨架是推荐写法，不是强制：实际内容要求偏离时，可以按语义自由组合，但仍必须遵守下面的禁用条款与自检。

## 禁用条款

1. 不发明新 class：只能使用上面列出的组件与档位，不得新增任何 `rating-*`、`verdict-*`、`finding-*`、`kpi-delta-*` 之类的 class。
2. 不改样式表已定义的 class 名，原样使用。
3. 不混用语义：`rating-*` 只出现在顶部评级卡，`verdict-*` 只出现在结尾决策块，不得互换位置。
4. 不套娃：`finding` 内不嵌 `finding`；`callout` 内不嵌 `verdict`；一个组件的 `<div>` 之内不再开另一个版式组件。
5. 数据可信度警示、未验证提示一律用 `callout`，不用 `finding`。
6. 不得在没有 `markdown` 属性的 `<div>` 内部使用 Markdown 语法（见「组件的写法契约」）。
7. 不使用图片、脚本、外部字体与外部资源。
8. 首轮讨论与问题清单是朴素 Markdown，不得使用本文件的任何组件。

## 产出前自检

- [ ] 首行是 `#` 标题，紧接着是项目元数据块？
- [ ] 非 L0 时，顶部有数据可信度警示 callout？有未验证项时，有未验证提示 callout？
- [ ] 全文恰好 1 个 `rating-card` 和 1 个 `verdict`，档位与评级映射一致？
- [ ] 每条核心发现都是 `<div class="finding …">`，不是普通列表？
- [ ] 全文至少含 1 个 `rating-card`、1 个 `verdict` 和（存在成立发现时）至少 1 个 `finding`？缺失则回退重写。
- [ ] 含 Markdown 列表、表格或链接的容器 `<div>`，是否都加了 `markdown="1"`？用了 `markdown="span"` 的叶子，外层每一层 `<div>` 是否都有 `markdown="1"`？
- [ ] 所有数字都来自报告原文、计算回执、搜索证据或写明的情景假设（`假设：`）？带回执的数字写作 `<display>[calc:<receipt_id>]`，中间没有空格或标签？
- [ ] 没有任何资料请求式的措辞（见 `prompts/rules.md` 禁用清单）？
- [ ] 全文无 `计算停止` 字样，也没有停算回执的 `[calc:` 标记？
- [ ] 外部证据只引 `E-xx` 编号，没有检索词、网址、访问日期、原文摘录四项？
