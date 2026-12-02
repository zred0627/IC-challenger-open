> 本文件全部口径待维护者复核

# 计算口径规格书（calc-spec）

本文件规定 `python tools/ic.py calc <calc_id>` 的全部确定性计算：每个计算的公式、输入的名称与形状、适用条件、单位与符号、缺数时的处理、口径依据，以及一组固定输入和独立算出的预期结果（供测试逐项核对）。分析正文中任何带「计算」标注的数字，必须出自这里定义的计算回执，不得由模型心算。

每节标题 `## calc:<id>` 中的 `<id>` 就是 `calc` 命令的 `calc_id`，也是计算库注册表的键。

## 总则

**§1 数值与单位**
- 比率一律存小数（0.32 表示 32%），展示时才换成百分数；百分点差（`pp`）存数值（13.0 表示 13 个百分点）。
- 金额沿用报告披露的单位，不换算。同一次计算内所有「金额」类输入的 `unit` 字符串必须逐字相同，否则停算 `unit_mismatch`；单位不一致时不得自行换算，该项标 ⚠️ UNVERIFIABLE。
- 「单客金额」类输入（`arpu`、`cac`、`ltv`）的单位写成 `<金额单位>/客户`（如 `万元/客户`），`arpu` 的「年」只体现在输入名与 `period`；`cac` 的结果单位为 `<费用的金额单位>/客户`。
- 比率类输入的 `unit` 写 `比率`，倍数类写 `倍`，时间类写 `年` / `月` / `天`，计数类写数量单位（`客户`、`项` 等）。

**§2 输入契约**
- 输入名即后续代码的输入键（英文 snake_case）。`scalar` 输入的 `value` 为有限数值；`series` 输入的 `value` 为非空数值数组。
- 每个输入必须带 `unit`、`period`、`source`；任一输入带 `candidates` 字段即停算 `conflict`。
- 标注「可选」的输入可以不出现，出现时按声明校验；其余输入全部必需。
- 「期间关系」一行规定输入之间 `period` 必须满足的关系，不满足即 `period_mismatch`。

**§3 阈值判定**
- 所有 `flags` 在 `round(value, 10)` 上做判定，避免浮点噪声（如 `0.6 / 0.4` 在浮点中是 `1.4999999999999998`，按 1.5 判定）。除另有说明外，阈值比较均为严格不等号，恰等于阈值不触发。
- `flags` 为空对象表示该计算没有口径阈值。

**§4 显示规则**（`display` 与回执逐字相同，正文照抄）
- `比率`：`format(value × 100, ".1f") + "%"`；`倍`：`format(value, ".2f") + "x"`；`pp`：`format(value, ".1f") + "pp"`；`天`：`".1f" + "天"`；`月`：`".1f" + "个月"`；金额：`".2f" + 单位`；`HHI`：`".0f"`；`PEG`：`".2f"`。
- 四舍五入采用 Python `format` 的语义；结果为 `-0.0`、`-0.00` 时去掉负号。
- 回执中的 `value` 保持未舍入的浮点数；测试对 `value` 的容差为 1e-9。

**§5 缺数与停算**（各节「缺数处理」在此基础上补充）
- 输入缺失 → `missing_input`；单位不符 → `unit_mismatch`；期间关系不符 → `period_mismatch`；候选值冲突 → `conflict`；分母非正、数值越界或定义域不满足 → `invalid_value`；口径尚未确定 → `spec_pending`（本版没有整项 `spec_pending` 的计算，阈值级的待定项见「口径决议」与「复核清单」）。
- 停算回执的正文写法与交付物展示规则见 `prompts/rules.md`「停算怎么写」。`relative_multiple`、`part_share`、`per_unit_value` 的每个输入 `source` 缺少归属标签时，`detail` 以 `source must start with` 开头，属于填写错误：补上标签后重算，不按数据缺失处理。

**§6 无穷与不消耗现金**：`cash_runway_months` 与 `revenue_shock_runway` 在不消耗现金时没有有限的月数，回执中 `value` 写 `null`（内存中可用无穷大），以 `display = 不消耗现金` 和 `flags.no_burn = true` 表达。

**§7 算例的写法**：算例的 `inputs` 只列各输入的 `value`；单位、期间、来源在测试里按括号说明补齐。`value` 保留 12 位有效数字，由独立公式（浮点与高精度十进制各算一遍）得出。


## calc:yoy

- **公式**：`yoy = current_value / previous_value − 1`。
- **输入形状**：`previous_value`（scalar，金额或数量，上一期）；`current_value`（scalar，同单位，本期）。期间关系：两者为同一指标的相邻两期，current 比 previous 晚一期，period 须分别写明。
- **适用条件**：`previous_value > 0`。`current_value` 可为 0 或负（结果 ≤ −100% 时照实输出，由分析正文解释）。不用于利润率之差（用 `margin_change_pp`）。
- **单位与符号**：结果单位 `比率`（小数，0.32 = 32%）；显示为百分数 1 位小数，如 `74.3%`。无阈值判定，`flags` 为空。
- **缺数处理**：任一输入缺失 → `missing_input`；两输入单位不同 → `unit_mismatch`；period 不是相邻两期 → `period_mismatch`；`previous_value ≤ 0` → `invalid_value`（增速无意义，分析正文改写为「基期非正，增速不可计算」）。（默认规则见「总则 §5」）
- **依据**：本工具约定：各年收入增长率 = (当年 − 上年) ÷ 上年；同比增长率的通用定义（CFA 财务报表分析教材）。
- **对应维度要点**：财务红旗 · 应收账款×收入增幅勾稽（提供 ar_growth、revenue_growth）、存货×收入勾稽；投资逻辑 · 增长假设的可实现性（历史增速）；估值合理性 · 隐含增长倒推（净利增速）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"previous_value": 120.5, "current_value": 210.0}` → `value` = 0.742738589212，`unit` = 比率，`display` = "74.3%"，`flags` = `{}`。
  - 算例 2（停算）：`inputs` = `{"previous_value": 0, "current_value": 210.0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:cagr

- **公式**：`cagr = (end_value / start_value) ^ (1 / years) − 1`。
- **输入形状**：`start_value`（scalar，金额或数量，首期）；`end_value`（scalar，同单位，末期）；`years`（scalar，单位 年）。期间关系：`years` = 末期会计年度 − 首期会计年度（如 FY2022→FY2024 为 2，不是 3），period 写成 `FY2022-FY2024` 的形式。
- **适用条件**：`start_value > 0` 且 `end_value > 0` 且 `years > 0`。`years` 可为非整数。
- **单位与符号**：结果单位 `比率`；显示百分数 1 位小数，如 `32.0%`。无阈值判定，`flags` 为空。
- **缺数处理**：任一输入缺失 → `missing_input`；`start_value`、`end_value` 单位不同 → `unit_mismatch`；`years` 与两个 period 推出的年数不符 → `period_mismatch`；`start_value ≤ 0`、`end_value ≤ 0` 或 `years ≤ 0` → `invalid_value`（起点为负或零时 CAGR 无定义，不得改用算术平均增速替代）。（默认规则见「总则 §5」）
- **依据**：Excel `RRI(nper, pv, fv)` = (fv/pv)^(1/nper) − 1；`numpy_financial.rate(nper, 0, −pv, fv)` 同值；本工具约定：Revenue CAGR = (末年 / 首年)^(1/年数) − 1。
- **对应维度要点**：投资逻辑 · 增长假设的可实现性（历史复合增速）；投资逻辑 · 三段式结构（赛道 CAGR 与公司 CAGR 对照）；财务红旗 · 毛利/EBITDA 趋势。
- **算例**：
  - 算例 1（金额单位均为百万元；years 的单位为年）：`inputs` = `{"start_value": 120.5, "end_value": 210.0, "years": 2}` → `value` = 0.320128247259，`unit` = 比率，`display` = "32.0%"，`flags` = `{}`。
  - 算例 2（停算）：`inputs` = `{"start_value": -10, "end_value": 210.0, "years": 2}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:growth_vs_history_ratio

- **公式**：`growth_vs_history_ratio = forecast_growth / history_growth`；`flags.gt_1_5 = (round(value,10) > 1.5)`。
- **输入形状**：`forecast_growth`（scalar，比率，预测期复合增速）；`history_growth`（scalar，比率，历史复合增速）。期间关系：两者须为同一指标（如同为收入）、同一口径的复合增速，history 在 forecast 之前，两个 period 的增长年份不得重叠（共用基年不算重叠：`FY2022-FY2024` 与 `FY2024-FY2027E` 合法）。
- **适用条件**：`history_growth > 0`。两个增速应来自 `cagr` 回执或报告原文披露的复合增速。
- **单位与符号**：结果单位 `倍`，显示 `2.25x`（2 位小数）；`flags.gt_1_5`：比值严格大于 1.5 即为真。
- **缺数处理**：缺输入 → `missing_input`；两增速不是同一指标或期间重叠 → `period_mismatch`；`history_growth ≤ 0` → `invalid_value`（历史零增长或下滑而预测为正增长，本身即为红旗，由分析正文用文字表述，不得估算比值）。（默认规则见「总则 §5」）
- **依据**：本工具预警线：预测期增速 > 历史复合增速的 1.5 倍。
- **对应维度要点**：投资逻辑 · 增长假设的可实现性（预测 vs 历史）。
- **算例**：
  - 算例 1（均为比率）：`inputs` = `{"forecast_growth": 0.45, "history_growth": 0.2}` → `value` = 2.25，`unit` = 倍，`display` = "2.25x"，`flags` = `{"gt_1_5": true}`。
  - 算例 2（停算）：`inputs` = `{"forecast_growth": 0.3, "history_growth": -0.05}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:gross_profit_from_cost

- **公式**：`gross_profit_from_cost = revenue − cost_of_revenue`；`flags.negative = (round(value,10) < 0)`。
- **输入形状**：`revenue`（scalar，金额，营业收入）；`cost_of_revenue`（scalar，金额，营业成本）。期间关系：同一会计期间（同年度、同口径）。
- **适用条件**：`revenue > 0` 且 `cost_of_revenue ≥ 0`。只在报告披露了收入与营业成本、未直接披露毛利时使用；报告直接披露毛利时直接引用，不重算。
- **单位与符号**：结果单位与 `revenue` 的金额单位相同，显示 2 位小数加单位，如 `67.20百万元`；结果可为负（毛亏），`negative` 标记。
- **缺数处理**：缺输入 → `missing_input`；两输入单位不同 → `unit_mismatch`；period 不一致 → `period_mismatch`；`revenue ≤ 0` 或 `cost_of_revenue < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：毛利 = 营业收入 − 营业成本（通用定义）。本口径存在的目的是让这一次相减也由脚本完成并留回执，作为 `gross_margin` 的 `gross_profit` 输入时，`source` 写本回执编号。
- **对应维度要点**：财务红旗 · 毛利率趋势异常（毛利未直接披露时的前置计算）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"revenue": 210.0, "cost_of_revenue": 142.8}` → `value` = 67.2，`unit` = 百万元，`display` = "67.20百万元"，`flags` = `{"negative": false}`。
  - 算例 2：`inputs` = `{"revenue": 0, "cost_of_revenue": 10.0}` → 停算 `invalid_value`。

## calc:ev_from_equity

- **公式**：`ev_from_equity = equity_value + interest_bearing_debt − cash`；`flags.negative = (round(value,10) < 0)`。
- **输入形状**：`equity_value`（scalar，金额，股权价值 / 投后估值）；`interest_bearing_debt`（scalar，金额，有息负债）；`cash`（scalar，金额，现金及等价物）。期间关系：`interest_bearing_debt` 与 `cash` 取同一资产负债表日；`equity_value` 为估值时点，不参与期间比较。
- **适用条件**：`equity_value > 0`，`interest_bearing_debt ≥ 0`，`cash ≥ 0`。只在报告给出股权价值、未直接给出 EV 时使用。
- **单位与符号**：结果单位与 `equity_value` 的金额单位相同，显示 2 位小数加单位，如 `420.00百万元`；净现金充裕时结果可为负，`negative` 标记，此时 EV 倍数无意义（`ev_to_*` 会因 `ev ≤ 0` 停算）。
- **缺数处理**：缺任一输入 → `missing_input`（缺有息负债或现金时 EV 无法确定，不得把股权价值直接当 EV，见 [决议-10]）；单位不同 → `unit_mismatch`；负债与现金期间不一致 → `period_mismatch`；输入超出适用条件 → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：CFA 教材企业价值 = 股权价值 + 净负债（有息负债 − 现金）。作为 `ev_to_revenue`、`ev_to_ebitda` 的 `ev` 输入时，`source` 写本回执编号。
- **对应维度要点**：估值合理性 · 估值倍数对标（只有投后估值时的前置计算）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"equity_value": 400.0, "interest_bearing_debt": 50.0, "cash": 30.0}` → `value` = 420.0，`unit` = 百万元，`display` = "420.00百万元"，`flags` = `{"negative": false}`。
  - 算例 2（金额单位均为百万元）：`inputs` = `{"equity_value": 100.0, "interest_bearing_debt": 0.0, "cash": 130.0}` → `value` = -30.0，`unit` = 百万元，`display` = "-30.00百万元"，`flags` = `{"negative": true}`。

## calc:gross_margin

- **公式**：`gross_margin = gross_profit / revenue`。
- **输入形状**：`gross_profit`（scalar，金额，毛利）；`revenue`（scalar，金额，营业收入）。期间关系：同一会计期间（同年度、同口径）。
- **适用条件**：`revenue > 0`。
- **单位与符号**：结果单位 `比率`；显示百分数 1 位小数。无阈值判定，趋势判断用 `margin_change_pp`。
- **缺数处理**：缺输入 → `missing_input`；两输入单位不同 → `unit_mismatch`；period 不一致 → `period_mismatch`；`revenue ≤ 0` → `invalid_value`。报告只披露营业成本、未披露毛利时，先调用 `gross_profit_from_cost` 取得毛利回执，`gross_profit` 的 `source` 写该回执编号；不得自行相减。无法取得则停算 `missing_input` 并标 UNVERIFIABLE。（默认规则见「总则 §5」）
- **依据**：毛利率 = 毛利 ÷ 营业收入（CFA 财务报表分析教材通用定义）。
- **对应维度要点**：财务红旗 · 毛利率趋势异常；商业模式 · 可规模化性（规模效应）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"revenue": 300, "gross_profit": 165}` → `value` = 0.55，`unit` = 比率，`display` = "55.0%"，`flags` = `{}`。

## calc:expense_ratio

- **公式**：`expense_ratio = expense / revenue`。
- **输入形状**：`expense`（scalar，金额，某一类期间费用：销售、管理或研发，一次调用只传一类）；`revenue`（scalar，金额，营业收入）。期间关系：同一会计期间，实际期与预测期分别调用。
- **适用条件**：`revenue > 0` 且 `expense ≥ 0`。
- **单位与符号**：结果单位 `比率`；显示百分数 1 位小数。费用率变化用 `margin_change_pp`（把两期费用率当作 margin 传入）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；period 不一致 → `period_mismatch`；`revenue ≤ 0` 或 `expense < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：费用率 = 期间费用 ÷ 营业收入（通用定义）；本工具关注的异常形态：费用率预测期突然下降。
- **对应维度要点**：财务红旗 · 费用率异常与「期间费用跳水」；商业模式 · 单位经济性（营销费用率）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"expense": 75, "revenue": 300}` → `value` = 0.25，`unit` = 比率，`display` = "25.0%"，`flags` = `{}`。

## calc:margin_change_pp

- **公式**：`margin_change_pp = (margin_end − margin_start) × 100`（单位：百分点 pp，可为负）；`flags.abs_gt_10pp = (abs(round(value,10)) > 10)`。
- **输入形状**：`margin_start`（scalar，比率，前期利润率或费用率）；`margin_end`（scalar，比率，后期同口径比率）。期间关系：同一指标、同一口径，end 晚于 start。
- **适用条件**：两输入均为比率（0–1 之间的小数，不得传百分数）。`abs_gt_10pp` 的 10pp 阈值只对毛利率定义；用于费用率时该标志仅作提示，本工具不设费用率阈值（见「口径决议」[决议-12]）。
- **单位与符号**：结果单位 `pp`，显示 `13.0pp`（1 位小数，下降为负，如 `-10.0pp`）。
- **缺数处理**：缺输入 → `missing_input`；period 不是同一指标的先后两期 → `period_mismatch`；输入明显不是小数比率（如 55）→ `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具预警线：毛利率波动幅度 > 10 pct；利润率之差以百分点计是通用约定。
- **对应维度要点**：财务红旗 · 毛利率趋势异常；财务红旗 · 费用率异常；商业模式 · 可规模化性。
- **算例**：
  - 算例 1（均为比率）：`inputs` = `{"margin_start": 0.55, "margin_end": 0.68}` → `value` = 13，`unit` = pp，`display` = "13.0pp"，`flags` = `{"abs_gt_10pp": true}`。
  - 算例 2（均为比率；下降恰 10pp，不触发（严格大于 10））：`inputs` = `{"margin_start": 0.25, "margin_end": 0.15}` → `value` = -10，`unit` = pp，`display` = "-10.0pp"，`flags` = `{"abs_gt_10pp": false}`。

## calc:dso

- **公式**：`dso = ar / revenue × 365`。
- **输入形状**：`ar`（scalar，金额，期末应收账款余额）；`revenue`（scalar，金额，同一会计年度全年营业收入）。期间关系：ar 为该年度期末时点余额，revenue 为该年度全年；半年或季度收入不得与年末应收相配。
- **适用条件**：`revenue > 0` 且 `ar ≥ 0`。按 365 天为一年。
- **单位与符号**：结果单位 `天`；显示 1 位小数，如 `60.8天`。
- **缺数处理**：缺输入 → `missing_input`；两输入单位不同 → `unit_mismatch`；revenue 不是全年口径 → `period_mismatch`；`revenue ≤ 0` 或 `ar < 0` → `invalid_value`。同一指标跨年比较时对每年分别调用。（默认规则见「总则 §5」）
- **依据**：本工具约定：DSO = 应收 / 收入 × 365；CFA 教材应收账款天数 = 365 ÷ 应收周转率，周转率分母为平均应收，本规格取期末余额，见 [决议-14]。
- **对应维度要点**：财务红旗 · 应收账款×收入增幅勾稽；估值合理性 / 财务韧性 · 营运资金压力。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"ar": 50, "revenue": 300}` → `value` = 60.8333333333，`unit` = 天，`display` = "60.8天"，`flags` = `{}`。

## calc:dio

- **公式**：`dio = inventory / cost_of_revenue × 365`。
- **输入形状**：`inventory`（scalar，金额，期末存货余额）；`cost_of_revenue`（scalar，金额，同一会计年度全年营业成本）。期间关系：同 `dso`。
- **适用条件**：`cost_of_revenue > 0` 且 `inventory ≥ 0`。适用制造、零售等有存货的标的；按 365 天。
- **单位与符号**：结果单位 `天`；显示 1 位小数。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；cost_of_revenue 不是全年口径 → `period_mismatch`；`cost_of_revenue ≤ 0` 或 `inventory < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：CFA 教材存货天数 = 365 ÷ 存货周转率，存货周转率 = 营业成本 ÷ 存货（本规格取期末余额）；本规格的取法见 [决议-14]。
- **对应维度要点**：财务红旗 · 存货×收入勾稽。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"inventory": 90, "cost_of_revenue": 270}` → `value` = 121.666666667，`unit` = 天，`display` = "121.7天"，`flags` = `{}`。

## calc:ar_vs_revenue_growth

- **公式**：`ar_vs_revenue_growth = ar_growth / revenue_growth`；`flags.gt_1_5 = (round(value,10) > 1.5)`。
- **输入形状**：`ar_growth`（scalar，比率，应收账款期末余额的同比增幅；检验存货口径时传存货增幅，须在 `source` 注明）；`revenue_growth`（scalar，比率，同期收入同比增幅）。期间关系：两增速为同一对相邻年度，period 相同。
- **适用条件**：`revenue_growth > 0`。两增速宜取自 `yoy` 回执。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `4.45x`；`flags.gt_1_5`：比值严格大于 1.5 即为真，恰为 1.5 不触发。
- **缺数处理**：缺输入 → `missing_input`；两增速 period 不同 → `period_mismatch`；`revenue_growth ≤ 0` → `invalid_value`（收入不增长而应收或存货增长，本身即强红旗，分析正文用文字写明，不得估算比值）。（默认规则见「总则 §5」）
- **依据**：本工具预警线：应收增幅 > 收入增幅 1.5 倍；存货增幅 > 收入增幅 1.5 倍（阈值相同）。
- **对应维度要点**：财务红旗 · 应收账款×收入增幅勾稽；财务红旗 · 存货×收入勾稽。
- **算例**：
  - 算例 1（均为比率（187% 记 1.87））：`inputs` = `{"ar_growth": 1.87, "revenue_growth": 0.42}` → `value` = 4.45238095238，`unit` = 倍，`display` = "4.45x"，`flags` = `{"gt_1_5": true}`。
  - 算例 2（均为比率；比值恰 1.5，按 round(value,10) 判定，不触发（浮点 0.6/0.4=1.4999999999999998））：`inputs` = `{"ar_growth": 0.6, "revenue_growth": 0.4}` → `value` = 1.5，`unit` = 倍，`display` = "1.50x"，`flags` = `{"gt_1_5": false}`。
  - 算例 3（停算）：`inputs` = `{"ar_growth": 0.2, "revenue_growth": -0.05}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:ocf_to_ni

- **公式**：`ocf_to_ni = ocf / net_income`；`flags.lt_0_7 = (round(value,10) < 0.7)`，`flags.lt_0_5 = (round(value,10) < 0.5)`，`flags.gt_1_5 = (round(value,10) > 1.5)`。
- **输入形状**：`ocf`（scalar，金额，经营活动现金流量净额）；`net_income`（scalar，金额，净利润）。期间关系：同一期间；可传单年值，也可传多年累计值（两者累计的年份区间须相同，period 写成 `FY2022-FY2024`）。
- **适用条件**：`net_income > 0`。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；flags：`lt_0_7` 利润质量差，`lt_0_5` 更严重，`gt_1_5` 利润可能被低估或依赖预收款、应付拖长（均严格不等）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；两输入的期间区间不同 → `period_mismatch`；`net_income ≤ 0` → `invalid_value`（亏损或零利润时比值无意义，分析正文改用文字并标 🔴 或 UNVERIFIABLE，不得估算）。「持续 2 年以上」由正文对多次调用的结果判断。（默认规则见「总则 §5」）
- **依据**：本工具预警线：累计 OCF / 累计 NI < 0.7，更严重 < 0.5；< 0.5 持续 2+ 年；> 1.5。OCF/NI 与 OCF/EBITDA 并列检验。
- **对应维度要点**：财务红旗 · 现金流与净利润背离；财务红旗 · OCF/EBITDA 现金转换质量。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"ocf": 30, "net_income": 60}` → `value` = 0.5，`unit` = 比率，`display` = "50.0%"，`flags` = `{"lt_0_7": true, "lt_0_5": false, "gt_1_5": false}`。
  - 算例 2（停算）：`inputs` = `{"ocf": 30, "net_income": -5}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:ocf_to_ebitda

- **公式**：`ocf_to_ebitda = ocf / ebitda`；`flags.lt_0_6 = (round(value,10) < 0.6)`，`flags.lt_0_4 = (round(value,10) < 0.4)`，`flags.grade = top_candidate（<0.4）| discount（0.4 ≤ x < 0.6）| normal（≥ 0.6）`。
- **输入形状**：`ocf`（scalar，金额，经营活动现金流量净额）；`ebitda`（scalar，金额，EBITDA，口径与报告披露一致且须说明是否已含 add-back）。期间关系：同一期间（LTM 或同一会计年度）。
- **适用条件**：`ebitda > 0`。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`grade`：`top_candidate` 表示列入 Top 发现候选，`discount` 表示触发估值折让建议。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；`ebitda ≤ 0` → `invalid_value`。数据不足时标 ⚠️ UNVERIFIABLE，缺失字段列「现金流量表逐年数据、NWC 科目明细」。（默认规则见「总则 §5」）
- **依据**：本工具预警线：< 0.6 估值折让；< 0.4 Top 发现候选。
- **对应维度要点**：财务红旗 · OCF/EBITDA 现金转换质量。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"ocf": 30, "ebitda": 80}` → `value` = 0.375，`unit` = 比率，`display` = "37.5%"，`flags` = `{"grade": "top_candidate", "lt_0_6": true, "lt_0_4": true}`。
  - 算例 2（金额单位均为百万元；0.6875 不触发折让）：`inputs` = `{"ocf": 55, "ebitda": 80}` → `value` = 0.6875，`unit` = 比率，`display` = "68.8%"，`flags` = `{"grade": "normal", "lt_0_6": false, "lt_0_4": false}`。

## calc:subsidy_to_ebitda

- **公式**：`subsidy_to_ebitda = one_time_subsidy / ebitda`；`flags.gt_0_15 = (round(value,10) > 0.15)`。
- **输入形状**：`one_time_subsidy`（scalar，金额，一次性政府补助：产业补贴、专项奖励等；增值税返还、出口退税等经常性补助不计入）；`ebitda`（scalar，金额，含补助的报告 EBITDA）。期间关系：同一会计期间。
- **适用条件**：`ebitda > 0` 且 `one_time_subsidy ≥ 0`。补助的经常性 / 一次性分类由分析正文依据补助明细作出，并写入 `source`。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`gt_0_15` 为真时估值应按剔除后 EBITDA 重新定价。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；`ebitda ≤ 0` 或补助为负 → `invalid_value`。补助明细缺失时标 ⚠️ UNVERIFIABLE，缺失字段列「补助收支明细表、补助文件/批文」。（默认规则见「总则 §5」）
- **依据**：本工具预警线：一次性补助 / EBITDA > 15% → FLAG；见 [决议-13]。
- **对应维度要点**：财务红旗 · 政府补助依赖剔除。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"one_time_subsidy": 20, "ebitda": 100}` → `value` = 0.2，`unit` = 比率，`display` = "20.0%"，`flags` = `{"gt_0_15": true}`。

## calc:ev_to_revenue

- **公式**：`ev_to_revenue = ev / revenue`；`flags.gt_10 = (round(value,10) > 10)`。
- **输入形状**：`ev`（scalar，金额，企业价值 EV）；`revenue`（scalar，金额，收入）。期间关系：revenue 的期间（LTM、上一财年或预测年）须在 period 写明，并在正文标出倍数类型（LTM / Forward）。
- **适用条件**：`ev > 0` 且 `revenue > 0`。`gt_10` 的原始条件为「EV/Revenue > 10 而公司未盈利」，是否盈利由分析正文判定，脚本只判定数值部分。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `10.00x`；`gt_10` 严格大于 10。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；`ev` 与 `revenue` 不是同一币种口径 → `unit_mismatch`；`ev ≤ 0` 或 `revenue ≤ 0` → `invalid_value`。报告只给投后估值（股权价值）时，先调用 `ev_from_equity` 取得 EV 回执，`ev` 的 `source` 写该回执编号，不得自行加减；缺负债、现金数据则 EV 无法确定，停算 `missing_input`，不得把股权价值直接当 EV（见 [决议-10]）。（默认规则见「总则 §5」）
- **依据**：CFA 教材估值倍数：EV 倍数以企业价值为分子；本工具约定：估值倍数计算 EV/Revenue、EV/EBITDA、P/E。
- **对应维度要点**：估值合理性 · 估值倍数对标。
- **算例**：
  - 算例 1（金额单位均为百万元；恰为 10x，不触发（严格大于 10））：`inputs` = `{"ev": 900, "revenue": 90}` → `value` = 10，`unit` = 倍，`display` = "10.00x"，`flags` = `{"gt_10": false}`。
  - 算例 2（金额单位均为百万元）：`inputs` = `{"ev": 1200, "revenue": 90}` → `value` = 13.3333333333，`unit` = 倍，`display` = "13.33x"，`flags` = `{"gt_10": true}`。

## calc:ev_to_ebitda

- **公式**：`ev_to_ebitda = ev / ebitda`。
- **输入形状**：`ev`（scalar，金额，企业价值 EV）；`ebitda`（scalar，金额，EBITDA，口径须与倍数类型一致）。期间关系：同 `ev_to_revenue`。
- **适用条件**：`ev > 0` 且 `ebitda > 0`。
- **单位与符号**：结果单位 `倍`，显示 2 位小数。本工具不设 EV/EBITDA 绝对阈值，`flags` 为空；与可比的偏离用 `premium_to_comps`。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；`ev ≤ 0` 或 `ebitda ≤ 0` → `invalid_value`（EBITDA 为负时倍数无意义，正文改用文字）。EV 的推导同 `ev_to_revenue`。（默认规则见「总则 §5」）
- **依据**：CFA 教材估值倍数。
- **对应维度要点**：估值合理性 · 估值倍数对标；估值合理性 · 可比交易的选择偏差。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"ev": 900, "ebitda": 45}` → `value` = 20，`unit` = 倍，`display` = "20.00x"，`flags` = `{}`。
  - 算例 2（停算）：`inputs` = `{"ev": 900, "ebitda": -45}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:pe

- **公式**：`pe = equity_value / net_income`；`flags.gt_30 = (round(value,10) > 30)`。
- **输入形状**：`equity_value`（scalar，金额，股权价值：投后估值或市值，不是 EV）；`net_income`（scalar，金额，归属于母公司股东的净利润）。期间关系：net_income 的期间（LTM 或预测年）须在 period 写明。
- **适用条件**：`equity_value > 0` 且 `net_income > 0`。分子必须是股权价值；以 EV 代入属口径错误。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `32.00x`；`gt_30` 严格大于 30。该标志本身不含「净利增速 < 20%」的条件，复合判断由 `peg` 承担（见 [决议-9]）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；`equity_value ≤ 0` 或 `net_income ≤ 0` → `invalid_value`（亏损时 P/E 无意义，改用文字并考虑 `ev_to_revenue`）。（默认规则见「总则 §5」）
- **依据**：CFA 教材 P/E = 股价 ÷ 每股收益 = 股权市值 ÷ 净利润；本工具预警线：P/E > 30。分子取股权价值见 [决议-10]。
- **对应维度要点**：估值合理性 · 估值倍数对标。
- **算例**：
  - 算例 1（金额单位均为百万元；注意与 EV=900 的区别：分子为股权价值 800，不是 EV）：`inputs` = `{"equity_value": 800, "net_income": 25}` → `value` = 32，`unit` = 倍，`display` = "32.00x"，`flags` = `{"gt_30": true}`。

## calc:peg

- **公式**：`peg = (equity_value / net_income) / (net_income_growth × 100)`；`flags.gt_1_5 = (round(value,10) > 1.5)`。
- **输入形状**：`equity_value`（scalar，金额，股权价值）；`net_income`（scalar，金额，净利润）；`net_income_growth`（scalar，比率，净利润增速，0.15 表示 15%，口径须写明为历史同比或预测复合）。期间关系：net_income 与 net_income_growth 对应同一期间口径。
- **适用条件**：三个输入均 > 0。
- **单位与符号**：结果单位 `无量纲`，显示 2 位小数，如 `2.13`（不带 x）；`gt_1_5` 严格大于 1.5。
- **缺数处理**：缺输入 → `missing_input`；两金额单位不同 → `unit_mismatch`；期间口径不一致 → `period_mismatch`；任一输入 ≤ 0 → `invalid_value`（净利增速 ≤ 0 时 PEG 无意义，P/E 本身须作定性红旗）。（默认规则见「总则 §5」）
- **依据**：CFA 教材 PEG = P/E ÷ 盈利增长率（增长率以百分数计）；见 [决议-9]。
- **对应维度要点**：估值合理性 · 估值倍数对标。
- **算例**：
  - 算例 1（金额单位均为百万元；net_income_growth 为比率）：`inputs` = `{"equity_value": 800, "net_income": 25, "net_income_growth": 0.15}` → `value` = 2.13333333333，`unit` = 无量纲，`display` = "2.13"，`flags` = `{"gt_1_5": true}`。
  - 算例 2（停算）：`inputs` = `{"equity_value": 800, "net_income": 25, "net_income_growth": 0.0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:implied_cagr

- **公式**：`implied_cagr = (exit_value / current_value) ^ (1 / years) − 1`；若提供了可选输入 `industry_cagr`：`flags.gt_2x_industry = (round(value,10) > round(2 × industry_cagr, 10))`。
- **输入形状**：`current_value`（scalar，金额，当前要求估值）；`exit_value`（scalar，金额，退出估值，同单位同口径）；`years`（scalar，单位 年，持有期）；`industry_cagr`（scalar，比率，**可选**，行业 CAGR，来自联网搜索，须带来源）。期间关系：years 为投资到退出的年数；industry_cagr 的统计区间须覆盖同一时段并在 period 写明。
- **适用条件**：`current_value > 0`、`exit_value > 0`、`years > 0`。`industry_cagr` 缺省时不输出 `gt_2x_industry`，`flags` 为空；提供了但是 ≤ 0 → `invalid_value`。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`gt_2x_industry` 严格大于行业 CAGR 的 2 倍即为真（隐含增速方向见 [决议-1]）。
- **缺数处理**：缺必需输入 → `missing_input`；估值单位不同 → `unit_mismatch`；年数口径冲突 → `period_mismatch`；输入非正 → `invalid_value`。未取得行业 CAGR 时不传 `industry_cagr`，正文标 ⚠️ UNVERIFIABLE（搜索不可用或无结果），不得自行估计行业增速。（默认规则见「总则 §5」）
- **依据**：与 `cagr` 同构：Excel `RRI`；`numpy_financial.rate(years, 0, −current_value, exit_value)`；本工具约定：隐含年化增长 = (X/Y)^(1/5) − 1；预警线：隐含增速 > 行业 CAGR × 2。
- **对应维度要点**：估值合理性 · 隐含增长倒推；投资逻辑 · 退出路径粗判（所需年化增速）。
- **算例**：
  - 算例 1（估值金额单位均为百万元；industry_cagr 为比率）：`inputs` = `{"current_value": 8, "exit_value": 24, "years": 5, "industry_cagr": 0.1}` → `value` = 0.245730939616，`unit` = 比率，`display` = "24.6%"，`flags` = `{"gt_2x_industry": true}`。
  - 算例 2（估值金额单位均为百万元；未提供可选输入 industry_cagr，flags 为空）：`inputs` = `{"current_value": 8, "exit_value": 24, "years": 5}` → `value` = 0.245730939616，`unit` = 比率，`display` = "24.6%"，`flags` = `{}`。

## calc:required_multiple_for_irr

- **公式**：`required_multiple_for_irr = (1 + target_irr) ^ years`。
- **输入形状**：`target_irr`（scalar，比率，目标年化内部收益率）；`years`（scalar，单位 年，持有期）。期间关系：years 为投资到退出的整年数或小数年数。
- **适用条件**：`target_irr > −1` 且 `years > 0`。假设单笔投入、单笔退出、持有期内无中间分红，所得倍数是退出股权价值 ÷ 入场股权价值的最低要求（MOIC 口径），不是 EV 倍数。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `3.05x`。无阈值判定，`flags` 为空；与退出估值的比较由正文引用 `implied_cagr` 的结果完成。
- **缺数处理**：缺输入 → `missing_input`；`target_irr ≤ −1` 或 `years ≤ 0` → `invalid_value`。报告与用户都未给出目标 IRR 或持有期时，可用写明的假设：该输入的 `source` 以 `假设：` 开头，正文称之为「假设的回报要求」，它是门槛，不是预测，也不是标的的预期回报。（默认规则见「总则 §5」）
- **依据**：Excel `FV(rate, nper, 0, −1)` = (1 + rate)^nper；`numpy_financial.fv(rate, nper, 0, −1)`；示例：IRR 25%、5 年 → 1.25^5 ≈ 3.05。
- **对应维度要点**：估值合理性 · 隐含增长倒推；投资逻辑 · 退出路径粗判。
- **算例**：
  - 算例 1（target_irr 为比率；years 为持有年数）：`inputs` = `{"target_irr": 0.25, "years": 5}` → `value` = 3.0517578125，`unit` = 倍，`display` = "3.05x"，`flags` = `{}`。

## calc:premium_to_comps

- **公式**：`premium_to_comps = subject_multiple / comps_multiple − 1`；`flags.ratio_ge_2x = (round(subject_multiple / comps_multiple, 10) ≥ 2)`，即溢价 ≥ 100%。
- **输入形状**：`subject_multiple`（scalar，倍，标的的倍数）；`comps_multiple`（scalar，倍，可比公司或可比交易的同口径倍数，取中位数）。期间关系：两倍数须为同一类型（EV/Revenue、EV/EBITDA 或 P/E）、同一期间口径（LTM 或 Forward）。
- **适用条件**：两输入均 > 0。可比集的选取与中位数来自联网搜索，须在 `source` 写明可比名单、中位数来源与访问日期；可比集不得只含头部公司（见维度要点的选择偏差检验）。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数，如 `122.2%`；`ratio_ge_2x` 即 2 倍及以上溢价（「2x+ 溢价」），含等号（见 [决议-15]）。
- **缺数处理**：缺输入 → `missing_input`；倍数类型或期间口径不同 → `period_mismatch`；输入 ≤ 0 → `invalid_value`。未取得可比倍数时标 ⚠️ UNVERIFIABLE（搜索不可用或无结果）。（默认规则见「总则 §5」）
- **依据**：本工具预警线：与公开可比相比有 2x+ 溢价（示范：10x 对 4–5x）；溢价 = 倍数 ÷ 可比倍数 − 1 为通用定义。
- **对应维度要点**：估值合理性 · 估值倍数对标；估值合理性 · 可比交易的选择偏差。
- **算例**：
  - 算例 1（均为同一倍数口径（如 EV/Revenue），单位 倍）：`inputs` = `{"subject_multiple": 10, "comps_multiple": 4.5}` → `value` = 1.22222222222，`unit` = 比率，`display` = "122.2%"，`flags` = `{"ratio_ge_2x": true}`。
  - 算例 2（比值恰 2.0，按「≥2 倍」触发（含等号））：`inputs` = `{"subject_multiple": 9, "comps_multiple": 4.5}` → `value` = 1，`unit` = 比率，`display` = "100.0%"，`flags` = `{"ratio_ge_2x": true}`。

## calc:top_n_share

- **公式**：`top_n_share = Σ 份额降序排列后的前 n 项`；阈值标志按 n 取值，见下。
- **输入形状**：`shares`（series，比率，逐客户收入占总收入的份额，顺序不限，函数内降序）；`n`（scalar，客户数，取 1、3 或 5）。期间关系：shares 为同一会计年度的客户份额。
- **适用条件**：每个份额 ≥ 0，份额合计 ≤ 1（容差 1e-9）；`len(shares) ≥ n`；`n ∈ {1, 3, 5}`。报告直接披露「前五大客户占比」时，直接引用原文数字，不必调用本项。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数。`flags.warn` / `flags.severe`（严格大于）：n=1：warn > 0.30，severe > 0.50；n=3：warn > 0.50，severe 恒为假；n=5：warn > 0.60，severe > 0.70（见 [决议-5]）。
- **缺数处理**：缺输入 → `missing_input`；份额单位不是比率 → `unit_mismatch`；份额跨年度混用 → `period_mismatch`；份额为负、合计超过 1、`n` 不在 {1,3,5} 或列表长度小于 n → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具预警线：Top 1 > 30% 或 Top 5 > 60%；Top1 > 30%；Top5 > 70%；Top1 > 50% 甲方依赖型；Top3 > 50%。
- **对应维度要点**：商业模式 · 客户质量与集中度；外部环境与合规红旗 · 供应与客户依赖。
- **算例**：
  - 算例 1（shares 为比率序列）：`inputs` = `{"shares": [0.4, 0.3, 0.2, 0.1], "n": 1}` → `value` = 0.4，`unit` = 比率，`display` = "40.0%"，`flags` = `{"warn": true, "severe": false}`。
  - 算例 2（同上）：`inputs` = `{"shares": [0.4, 0.3, 0.2, 0.1], "n": 3}` → `value` = 0.9，`unit` = 比率，`display` = "90.0%"，`flags` = `{"warn": true, "severe": false}`。
  - 算例 3（停算：列表长度小于 n）：`inputs` = `{"shares": [0.4, 0.3, 0.2, 0.1], "n": 5}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:hhi

- **公式**：`hhi = Σ(share_i²) × 10000`（份额以小数输入，刻度 0–10000）；`flags.gt_1800 = (round(value,10) > 1800)`，`flags.gt_2500 = (round(value,10) > 2500)`，`flags.partial_coverage = (Σ share_i < 1 − 1e-6)`。
- **输入形状**：`shares`（series，比率，逐客户或逐竞争者份额，顺序不限）。期间关系：同一会计年度或同一统计期间。
- **适用条件**：每个份额 ≥ 0 且合计 ≤ 1（容差 1e-9）；列表非空。客户集中度与市场集中度共用本项，分析正文须写明是哪一种。
- **单位与符号**：结果单位 `HHI(0-10000)`，显示取整（`.0f`），如 `3000`；`gt_1800`、`gt_2500` 严格大于；`partial_coverage` 为真表示份额合计不足 1（只列了前几名），HHI 是下限，不得据此宣称「集中度不高」。刻度与阈值见 [决议-2]。
- **缺数处理**：缺输入 → `missing_input`；份额不是比率（如传了 40）→ `invalid_value`；跨期间混用 → `period_mismatch`；合计超过 1 或有负值 → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：HHI = 各市场主体份额（以百分数计）平方之和，最大 10000（美国 DOJ 官方说明）；美国 DOJ/FTC 2023 年《合并指南》以 HHI > 1,800 为高度集中；中国《经营者集中审查暂行规定》第 6 条（已被 2023 年《经营者集中审查规定》取代，现行条号待核对）以 HHI 与 CRn 衡量市场集中度；本工具预警线：HHI > 0.25（即 2500）。
- **对应维度要点**：商业模式 · 客户质量与集中度；外部环境与合规红旗 · 市场集中度。
- **算例**：
  - 算例 1（shares 为比率序列）：`inputs` = `{"shares": [0.4, 0.3, 0.2, 0.1]}` → `value` = 3000，`unit` = HHI(0-10000)，`display` = "3000"，`flags` = `{"gt_1800": true, "gt_2500": true, "partial_coverage": false}`。
  - 算例 2（只列出前 3 名（合计 0.6），结果为下限，partial_coverage=true）：`inputs` = `{"shares": [0.3, 0.2, 0.1]}` → `value` = 1400，`unit` = HHI(0-10000)，`display` = "1400"，`flags` = `{"gt_1800": false, "gt_2500": false, "partial_coverage": true}`。

## calc:cac

- **公式**：`cac = sales_marketing_expense / new_customers`。
- **输入形状**：`sales_marketing_expense`（scalar，金额，当期销售与营销费用合计，单位如 万元）；`new_customers`（scalar，计数，当期新增客户数，单位 客户）。期间关系：同一会计期间。
- **适用条件**：`new_customers > 0` 且 `sales_marketing_expense ≥ 0`。报告未披露 CAC 时才反推；费用口径（是否含销售人员薪酬）在 `source` 注明。
- **单位与符号**：结果单位 `<金额单位>/客户`（如 `万元/客户`），显示保留 2 位小数并附单位，如 `2.00万元/客户`。无阈值判定。
- **缺数处理**：缺输入 → `missing_input`；`new_customers` 单位不是客户数 → `unit_mismatch`；期间不一致 → `period_mismatch`；`new_customers ≤ 0` 或费用为负 → `invalid_value`。不得把总客户数当新增客户数。（默认规则见「总则 §5」）
- **依据**：本工具约定：CAC = 销售 + 营销费用 / 新增客户数；CAC 为行业通行指标，无统一的监管或教材标准。
- **对应维度要点**：商业模式 · 单位经济性。
- **算例**：
  - 算例 1（sales_marketing_expense 单位 万元；new_customers 单位 客户）：`inputs` = `{"sales_marketing_expense": 100, "new_customers": 50}` → `value` = 2，`unit` = 万元/客户，`display` = "2.00万元/客户"，`flags` = `{}`。

## calc:ltv

- **公式**：`ltv = arpu × gross_margin × retention_years`。
- **输入形状**：`arpu`（scalar，单客金额，单客户年收入，单位 `<金额单位>/客户`，如 `万元/客户`）；`gross_margin`（scalar，比率，毛利率）；`retention_years`（scalar，单位 年，预期留存年数）。期间关系：arpu 与 gross_margin 为同一会计年度。
- **适用条件**：`arpu ≥ 0`，`0 < gross_margin ≤ 1`，`retention_years > 0`。`retention_years` 须有报告依据（留存率、流失率或合同期），来源写入 `source`。
- **单位与符号**：结果单位 `<金额单位>/客户`，显示 2 位小数并附单位。无阈值判定；与 CAC 比较用 `ltv_to_cac`。
- **缺数处理**：缺输入 → `missing_input`；`arpu` 的单位不是「金额/客户」形式 → `unit_mismatch`；期间不一致 → `period_mismatch`；数值越界 → `invalid_value`。报告未披露留存或流失数据时停算 `missing_input`，不得假设留存年数。（默认规则见「总则 §5」）
- **依据**：本工具约定：LTV = ARPU × 毛利率 × 预期留存年数；LTV 为行业通行指标，无统一标准。
- **对应维度要点**：商业模式 · 单位经济性。
- **算例**：
  - 算例 1（arpu 单位 万元/客户；gross_margin 比率；retention_years 单位 年）：`inputs` = `{"arpu": 12, "gross_margin": 0.6, "retention_years": 3}` → `value` = 21.6，`unit` = 万元/客户，`display` = "21.60万元/客户"，`flags` = `{}`。

## calc:ltv_to_cac

- **公式**：`ltv_to_cac = ltv / cac`；`flags.lt_3 = (round(value,10) < 3)`，`flags.lt_2 = (round(value,10) < 2)`，`flags.lt_4_saas_only = (round(value,10) < 4)`。
- **输入形状**：`ltv`（scalar，单客金额，单位 `<金额单位>/客户`，取自 `ltv` 回执）；`cac`（scalar，单客金额，同单位，取自 `cac` 回执）。期间关系：同一业务口径，期间相同或相邻。
- **适用条件**：`cac > 0` 且 `ltv ≥ 0`。`lt_4_saas_only` 仅对订阅制 / SaaS 标的有意义，其余标的忽略（见 [决议-16]）。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `10.80x`；`lt_3` 表示低于健康阈值 3，`lt_2` 表示商业模式大概率不可规模化（均严格小于）。
- **缺数处理**：缺输入 → `missing_input`；`ltv` 与 `cac` 的单位字符串不逐字相同 → `unit_mismatch`；`cac ≤ 0` 或 `ltv < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具预警线：健康阈值 > 3，SaaS 行业 > 4；LTV/CAC < 2 大概率不可规模化。
- **对应维度要点**：商业模式 · 单位经济性。
- **算例**：
  - 算例 1（ltv 与 cac 单位均为 万元/客户）：`inputs` = `{"ltv": 21.6, "cac": 2.0}` → `value` = 10.8，`unit` = 倍，`display` = "10.80x"，`flags` = `{"lt_3": false, "lt_2": false, "lt_4_saas_only": false}`。
  - 算例 2（同上；2.5 倍 → lt_3 触发、lt_2 不触发）：`inputs` = `{"ltv": 5.0, "cac": 2.0}` → `value` = 2.5，`unit` = 倍，`display` = "2.50x"，`flags` = `{"lt_3": true, "lt_2": false, "lt_4_saas_only": true}`。

## calc:cac_payback_months

- **公式**：`cac_payback_months = cac / (arpu × gross_margin / 12)`；`flags.gt_24 = (round(value,10) > 24)`。
- **输入形状**：`cac`（scalar，单客金额，单位 `<金额单位>/客户`）；`arpu`（scalar，单客金额，单客户年收入，单位字符串与 cac 逐字相同）；`gross_margin`（scalar，比率）。期间关系：arpu 与 gross_margin 为同一会计年度。
- **适用条件**：`cac ≥ 0`，`arpu > 0`，`0 < gross_margin ≤ 1`。
- **单位与符号**：结果单位 `月`，显示 1 位小数并附「个月」，如 `3.3个月`；`gt_24` 严格大于 24 个月。
- **缺数处理**：缺输入 → `missing_input`；cac 与 arpu 单位字符串不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；数值越界 → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具约定：回收期 = CAC / 月毛利 / 客户，即 CAC / (ARPU × gross_margin / 12)；预警线：回收期 > 24 个月。
- **对应维度要点**：商业模式 · 单位经济性。
- **算例**：
  - 算例 1（cac 与 arpu 单位均为 万元/客户（arpu 为年值）；gross_margin 比率）：`inputs` = `{"cac": 2.0, "arpu": 12, "gross_margin": 0.6}` → `value` = 3.33333333333，`unit` = 月，`display` = "3.3个月"，`flags` = `{"gt_24": false}`。
  - 算例 2（同上；回收期 50 个月）：`inputs` = `{"cac": 30.0, "arpu": 12, "gross_margin": 0.6}` → `value` = 50，`unit` = 月，`display` = "50.0个月"，`flags` = `{"gt_24": true}`。

## calc:post_round_ownership

- **公式**：`post_round_ownership = holder_shares / (total_shares_before + new_shares_issued)`；`flags.lt_0_20 = (round(value,10) < 0.20)`。
- **输入形状**：`holder_shares`（scalar，计数，本轮前持股方（创始人或创始团队）所持股数）；`total_shares_before`（scalar，计数，本轮前总股本，含已授予的期权池）；`new_shares_issued`（scalar，计数，本轮新增股数，含本轮新增的期权池）。三者股数单位相同。期间关系：本轮前的时点与本轮完成时点。
- **适用条件**：`0 ≤ holder_shares ≤ total_shares_before`，`total_shares_before > 0`，`new_shares_issued ≥ 0`。只有持股百分比时，令 `total_shares_before = 100`、`holder_shares = 持股百分数`、`new_shares_issued = 100 × r / (1 − r)`（r 为本轮新增股份占投后总股本的比例），并在 `source` 注明该折算；`lt_0_20` 仅在 holder 为创始人或创始团队时有意义。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`lt_0_20` 严格小于 20%。
- **缺数处理**：缺输入 → `missing_input`；股数单位不同 → `unit_mismatch`；时点不一致 → `period_mismatch`；越界 → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：稀释后持股 = 原持股 ÷ (原总股本 + 新增股本)（股权稀释通用算法）；本工具预警线：本轮后创始人 < 20%。
- **对应维度要点**：估值合理性 · 资金用途与稀释；团队与执行力 · 股权结构与激励。
- **算例**：
  - 算例 1（三者股数单位相同（如 万股））：`inputs` = `{"holder_shares": 18, "total_shares_before": 100, "new_shares_issued": 25}` → `value` = 0.144，`unit` = 比率，`display` = "14.4%"，`flags` = `{"lt_0_20": true}`。
  - 算例 2（同上；恰 20%，不触发（严格小于 20%））：`inputs` = `{"holder_shares": 25, "total_shares_before": 100, "new_shares_issued": 25}` → `value` = 0.2，`unit` = 比率，`display` = "20.0%"，`flags` = `{"lt_0_20": false}`。

## calc:old_share_ratio

- **公式**：`old_share_ratio = secondary_amount / (secondary_amount + primary_amount)`；`flags.gt_0_30 = (round(value,10) > 0.30)`。
- **输入形状**：`secondary_amount`（scalar，金额，老股转让金额）；`primary_amount`（scalar，金额，新增发行（增资）金额）。期间关系：同一轮融资。
- **适用条件**：两输入 ≥ 0 且合计 > 0。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`gt_0_30` 严格大于 30%，表示该部分本质是退出而非成长资金。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；不属于同一轮融资 → `period_mismatch`；负值或合计为 0 → `invalid_value`。融资款用途分拆缺失时标 ⚠️ UNVERIFIABLE。（默认规则见「总则 §5」）
- **依据**：本工具预警线：老股 > 30% 部分本质是退出而非 growth capital。
- **对应维度要点**：估值合理性 · 资金用途与稀释。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"secondary_amount": 36, "primary_amount": 64}` → `value` = 0.36，`unit` = 比率，`display` = "36.0%"，`flags` = `{"gt_0_30": true}`。
  - 算例 2（金额单位均为百万元；恰 30%，不触发（严格大于 30%））：`inputs` = `{"secondary_amount": 30, "primary_amount": 70}` → `value` = 0.3，`unit` = 比率，`display` = "30.0%"，`flags` = `{"gt_0_30": false}`。

## calc:cash_runway_months

- **公式**：`cash_runway_months = cash / monthly_net_burn`（`monthly_net_burn > 0` 时）；`monthly_net_burn ≤ 0` 时不消耗现金。
- **输入形状**：`cash`（scalar，金额，期末可动用现金及等价物，已剔除受限资金，剔除情况写入 `source`）；`monthly_net_burn`（scalar，金额，月均净现金流出，单位字符串与 cash 相同，语义为「每月」）。期间关系：cash 为期末时点；monthly_net_burn 为同一期间的月均值，period 写明，二者不要求期间相同，但 burn 的期间不得晚于 cash 的时点。
- **适用条件**：`cash ≥ 0`。月均净流出由报告披露的年度经营现金流与资本开支得出，推导过程写入 `source`；月净流出 ≤ 0 视为不消耗现金。
- **单位与符号**：结果单位 `月`，显示 1 位小数并附「个月」，如 `12.0个月`；不消耗现金时 `value = null`（JSON）、`display = 不消耗现金`、`flags.no_burn = true`。本工具不设跑道阈值，不输出预警标志（见 [决议-17]）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；burn 期间晚于 cash 时点 → `period_mismatch`；`cash < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：现金跑道 = 现金余额 ÷ 月均净烧钱额（创投与财务分析通行定义，无统一标准）；财务韧性要点包含对现金流与融资需求的检查，本规格取上述公式。
- **对应维度要点**：财务红旗 · 9. 财务韧性。
- **算例**：
  - 算例 1（金额单位均为百万元（monthly_net_burn 为月均值））：`inputs` = `{"cash": 120, "monthly_net_burn": 10}` → `value` = 12，`unit` = 月，`display` = "12.0个月"，`flags` = `{"no_burn": false}`。
  - 算例 2（月净流出 ≤ 0：不消耗现金）：`inputs` = `{"cash": 120, "monthly_net_burn": 0}` → `value` = null，`unit` = 月，`display` = "不消耗现金"，`flags` = `{"no_burn": true}`。

## calc:debt_to_ebitda

- **公式**：`debt_to_ebitda = total_interest_bearing_debt / ebitda`；`flags.grade = low（< 2）| moderate（2 ≤ x < 3）| elevated（3 ≤ x ≤ 5）| high（> 5）`。
- **输入形状**：`total_interest_bearing_debt`（scalar，金额，总有息负债，含短期借款、长期借款、应付债券、租赁负债等报告列示项）；`ebitda`（scalar，金额，EBITDA）。期间关系：负债为期末余额，EBITDA 为同一会计年度全年。
- **适用条件**：`ebitda > 0` 且债务 ≥ 0。
- **单位与符号**：结果单位 `倍`，显示 2 位小数；`grade` 四档（档界取警示侧，见 [决议-7]）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；EBITDA 非全年口径 → `period_mismatch`；`ebitda ≤ 0` → `invalid_value`（EBITDA 为负或零而有息负债为正，是比任何杠杆档都严重的状态，正文用文字写明）。（默认规则见「总则 §5」）
- **依据**：本工具分档：< 2x 低杠杆，2–3x 适中，3–5x 偏高，> 5x 高杠杆；与「安全阈值 < 3x」说法的关系见 [决议-7]。
- **对应维度要点**：财务红旗 · 9. 财务韧性。
- **算例**：
  - 算例 1（金额单位均为百万元；恰 3.0x 落入 elevated（档界取警示侧））：`inputs` = `{"total_interest_bearing_debt": 270, "ebitda": 90}` → `value` = 3，`unit` = 倍，`display` = "3.00x"，`flags` = `{"grade": "elevated"}`。
  - 算例 2（金额单位均为百万元；恰 2.0x 落入 moderate）：`inputs` = `{"total_interest_bearing_debt": 180, "ebitda": 90}` → `value` = 2，`unit` = 倍，`display` = "2.00x"，`flags` = `{"grade": "moderate"}`。
  - 算例 3（停算）：`inputs` = `{"total_interest_bearing_debt": 90, "ebitda": 0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:interest_coverage

- **公式**：`interest_coverage = ebit / interest_expense`；`flags.grade = warning（< 2）| moderate（2 ≤ x ≤ 4）| safe（> 4）`。
- **输入形状**：`ebit`（scalar，金额，息税前利润 EBIT，不得以 EBITDA 代替）；`interest_expense`（scalar，金额，利息费用）。期间关系：同一会计年度。
- **适用条件**：`interest_expense > 0`；EBIT 可为负（结果为负，`grade` 为 warning）。
- **单位与符号**：结果单位 `倍`，显示 2 位小数；`grade` 三档（见 [决议-8]）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；`interest_expense ≤ 0` → `invalid_value`（无利息负担时比率不适用，正文用文字写明）。（默认规则见「总则 §5」）
- **依据**：CFA 教材利息保障倍数 = EBIT ÷ 利息费用；分档与「安全阈值 > 2x」说法的关系见 [决议-8]。
- **对应维度要点**：财务红旗 · 9. 财务韧性。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"ebit": 60, "interest_expense": 20}` → `value` = 3，`unit` = 倍，`display` = "3.00x"，`flags` = `{"grade": "moderate"}`。
  - 算例 2（金额单位均为百万元；恰 4.0x 仍为 moderate（档为 2–4，safe 须 >4））：`inputs` = `{"ebit": 80, "interest_expense": 20}` → `value` = 4，`unit` = 倍，`display` = "4.00x"，`flags` = `{"grade": "moderate"}`。
  - 算例 3（停算）：`inputs` = `{"ebit": 30, "interest_expense": 0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:current_ratio

- **公式**：`current_ratio = current_assets / current_liabilities`；`flags.grade = alarm（< 1）| moderate（1 ≤ x ≤ 2）| ample（> 2）`。
- **输入形状**：`current_assets`（scalar，金额，期末流动资产合计）；`current_liabilities`（scalar，金额，期末流动负债合计）。期间关系：同一资产负债表日。
- **适用条件**：`current_liabilities > 0` 且 `current_assets ≥ 0`。
- **单位与符号**：结果单位 `倍`，显示 2 位小数；`grade`：`alarm` 为短期偿债警报，`ample` 为充裕。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；报表日不同 → `period_mismatch`；`current_liabilities ≤ 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：CFA 教材流动比率 = 流动资产 ÷ 流动负债；本工具分档：> 2 充裕，1–2 适中，< 1 警报。
- **对应维度要点**：财务红旗 · 9. 财务韧性。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"current_assets": 150, "current_liabilities": 100}` → `value` = 1.5，`unit` = 倍，`display` = "1.50x"，`flags` = `{"grade": "moderate"}`。
  - 算例 2（金额单位均为百万元）：`inputs` = `{"current_assets": 90, "current_liabilities": 100}` → `value` = 0.9，`unit` = 倍，`display` = "0.90x"，`flags` = `{"grade": "alarm"}`。

## calc:revenue_shock_runway

- **公式**：`shocked_ebitda = annual_ebitda − annual_revenue × revenue_decline × contribution_margin_rate`；`shocked_ebitda < 0` 时 `revenue_shock_runway = cash / (−shocked_ebitda / 12)`，否则不消耗现金。
- **输入形状**：`cash`（scalar，金额，期末可动用现金，已剔除受限资金）；`annual_revenue`（scalar，金额，基准年全年收入）；`annual_ebitda`（scalar，金额，基准年 EBITDA）；`revenue_decline`（scalar，比率，收入下降幅度，取正数，如下降 30% 记 0.3）；`contribution_margin_rate`（scalar，比率，边际贡献率）。期间关系：annual_revenue 与 annual_ebitda 为同一基准年度；cash 为该年度期末。
- **适用条件**：`cash ≥ 0`，`annual_revenue > 0`，`0 < revenue_decline ≤ 1`，`0 < contribution_margin_rate ≤ 1`。边际贡献率未披露时可用毛利率代替，须在 `source` 写明「以毛利率代替边际贡献率」，该代替会低估固定成本杠杆，结果偏乐观。以 EBITDA 近似现金流，忽略利息、维护性资本开支、税与营运资金，结果是跑道的上限（见 [决议-18]）。
- **单位与符号**：结果单位 `月`，显示 1 位小数并附「个月」；冲击后 EBITDA 不为负时 `value = null`、`display = 不消耗现金`；`flags.shocked_ebitda_negative`、`flags.no_burn`。不输出预警线。
- **缺数处理**：缺输入 → `missing_input`；金额单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；越界 → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具约定：调整后 EBITDA = Base_EBITDA + (调整后收入 − Base 收入) × 边际贡献率，用于识别收入下降的生死线；与另一种写法的取舍见 [决议-18]。
- **对应维度要点**：财务红旗 · 9. 财务韧性。
- **算例**：
  - 算例 1（金额单位均为百万元；revenue_decline、contribution_margin_rate 为比率）：`inputs` = `{"cash": 15, "annual_revenue": 300, "annual_ebitda": 30, "revenue_decline": 0.3, "contribution_margin_rate": 0.5}` → `value` = 12，`unit` = 月，`display` = "12.0个月"，`flags` = `{"shocked_ebitda_negative": true, "no_burn": false}`。
  - 算例 2（金额单位均为百万元；冲击后 EBITDA 仍为正 → 不消耗现金）：`inputs` = `{"cash": 15, "annual_revenue": 300, "annual_ebitda": 60, "revenue_decline": 0.2, "contribution_margin_rate": 0.4}` → `value` = null，`unit` = 月，`display` = "不消耗现金"，`flags` = `{"shocked_ebitda_negative": false, "no_burn": true}`。

## calc:customer_loss_impact

- **公式**：`revenue_gap = revenue × customer_share`；`customer_loss_impact = (revenue_gap − revenue_gap × variable_cost_rate) / ebitda`；`flags.gt_0_20 = (round(value,10) > 0.20)`，`flags.gt_0_35 = (round(value,10) > 0.35)`。
- **输入形状**：`revenue`（scalar，金额，全年营业收入）；`customer_share`（scalar，比率，流失客户（或流失的一组客户）占收入的份额）；`variable_cost_rate`（scalar，比率，变动成本占收入的比例）；`ebitda`（scalar，金额，EBITDA）。期间关系：同一会计年度。
- **适用条件**：`revenue > 0`，`0 < customer_share ≤ 1`，`0 ≤ variable_cost_rate ≤ 1`，`ebitda > 0`。变动成本率报告未披露时停算，不得以营业成本率代替。
- **单位与符号**：结果单位 `比率`（EBITDA 降幅），显示百分数 1 位小数；`gt_0_20` 表示 FLAG 并计入估值影响，`gt_0_35` 表示 deal-breaker 候选（均严格大于）。
- **缺数处理**：缺输入 → `missing_input`；金额单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；越界 → `invalid_value`。数据不足时标 ⚠️ UNVERIFIABLE，缺失字段列「前 5 大客户逐年收入及合同到期表、变动成本率」。（默认规则见「总则 §5」）
- **依据**：本工具约定：降幅 = (收入缺口 − 可削减变动成本) / EBITDA；预警线：> 20% FLAG，> 35% deal-breaker 候选；另一种客户冲击检验口径不同，取舍见 [决议-19]。
- **对应维度要点**：财务红旗 · 9. 财务韧性；商业模式 · 客户质量与集中度。
- **算例**：
  - 算例 1（金额单位均为百万元；其余为比率）：`inputs` = `{"revenue": 300, "customer_share": 0.25, "variable_cost_rate": 0.6, "ebitda": 90}` → `value` = 0.333333333333，`unit` = 比率，`display` = "33.3%"，`flags` = `{"gt_0_20": true, "gt_0_35": false}`。
  - 算例 2（金额单位均为百万元；降幅 66.7%）：`inputs` = `{"revenue": 300, "customer_share": 0.25, "variable_cost_rate": 0.6, "ebitda": 45}` → `value` = 0.666666666667，`unit` = 比率，`display` = "66.7%"，`flags` = `{"gt_0_20": true, "gt_0_35": true}`。

## calc:relative_multiple

- **公式**：`relative_multiple = numerator / denominator`。
- **输入形状**：`numerator`（scalar，金额、数量或比率，被比较的数）；`denominator`（scalar，同单位，基准数；两个输入的 `unit` 逐字相同，比率时都写「比率」）。期间关系：无（`period` 照实填写，不做比较）。每个输入的 `source` 必须以 `标的：`、`外部：`、`假设：` 之一开头，标明这个数是谁的。
- **适用条件**：`denominator > 0` 且 `numerator ≥ 0`。用于情景推算中「A 是 B 的几倍」，如竞品单价对标的单价；已有专门口径的比较（如 `ev_to_revenue`、`premium_to_comps`）不用本口径。
- **单位与符号**：结果单位 `倍`，显示 2 位小数，如 `3.54x`。无阈值判定，`flags` 为空。
- **缺数处理**：缺输入 → `missing_input`；两输入单位不逐字相同 → `unit_mismatch`；`source` 缺归属标签、`denominator ≤ 0` 或 `numerator < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具约定：情景推算的通用除法，输入须带归属标签。
- **对应维度要点**：商业模式 · 收入引擎/单价；估值合理性 · 规模对比；外部环境与合规红旗 · 价值链毛利对照；外部环境与合规红旗 · 主体与经营真实性核对（声称金额相对实缴资本）。
- **算例**：
  - 算例 1（两输入单位均为 元）：`inputs` = `{"numerator": 520, "denominator": 160}` → `value` = 3.25，`unit` = 倍，`display` = "3.25x"，`flags` = `{}`。
  - 算例 2（停算）：`inputs` = `{"numerator": 520, "denominator": 0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:part_share

- **公式**：`part_share = part / whole`；`flags.gt_whole = (round(value,10) > 1)`。
- **输入形状**：`part`（scalar，金额或数量，局部）；`whole`（scalar，同单位，整体）。期间关系：无（`period` 照实填写，不做比较）。每个输入的 `source` 必须以 `标的：`、`外部：`、`假设：` 之一开头。
- **适用条件**：`whole > 0` 且 `part ≥ 0`。`part` 大于 `whole` 时照实输出并置 `gt_whole = true`，它只表示结果大于 100%：用于「局部占整体」时说明口径不一致，用于「实际对目标」（如兑现率）时表示超额完成，由使用场景解释；`flags.gt_whole` 总是输出。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数，如 `4.0%`。
- **缺数处理**：缺输入 → `missing_input`；两输入单位不逐字相同 → `unit_mismatch`；`source` 缺归属标签、`whole ≤ 0` 或 `part < 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具约定：情景推算的通用除法，输入须带归属标签。
- **对应维度要点**：投资逻辑 · 增长假设/市占率对照；团队与执行力 · 兑现率；外部环境与合规红旗 · 价值链毛利对照；外部环境与合规红旗 · 主体与经营真实性核对（参保人数占声称员工数）。
- **算例**：
  - 算例 1（两输入单位均为 家）：`inputs` = `{"part": 36, "whole": 600}` → `value` = 0.06，`unit` = 比率，`display` = "6.0%"，`flags` = `{"gt_whole": false}`。
  - 算例 2（part 大于 whole，照实输出）：`inputs` = `{"part": 660, "whole": 600}` → `value` = 1.1，`unit` = 比率，`display` = "110.0%"，`flags` = `{"gt_whole": true}`。

## calc:per_unit_value

- **公式**：`per_unit_value = total / units`。
- **输入形状**：`total`（scalar，金额或数量，总量，单位如 万元、个）；`units`（scalar，计数，份数，单位如 席、月）。期间关系：无（`period` 照实填写，不做比较）。每个输入的 `source` 必须以 `标的：`、`外部：`、`假设：` 之一开头。
- **适用条件**：`units > 0`。两个输入的单位各自照实填写，不要求相同。
- **单位与符号**：结果单位 `<total 的单位>/<units 的单位>`（如 `万元/席`、`个/月`）；`|value| ≥ 1` 显示 2 位小数；小于 1 时保留 3 位有效数字，不用科学计数法（如 `0.778`、`0.00417`；四舍五入后到 1 的按 `1.00` 显示）；后接单位，如 `0.150万元/席`、`1.50个/月`。无阈值判定，`flags` 为空。
- **缺数处理**：缺输入 → `missing_input`；`source` 缺归属标签或 `units ≤ 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具约定：情景推算的通用除法，输入须带归属标签。
- **对应维度要点**：商业模式 · 收入引擎/单价；投资逻辑 · 增长假设；团队与执行力 · 兑现率。
- **算例**：
  - 算例 1（total 单位 万元；units 单位 席）：`inputs` = `{"total": 90, "units": 600}` → `value` = 0.15，`unit` = 万元/席，`display` = "0.150万元/席"，`flags` = `{}`。
  - 算例 2（total 单位 个；units 单位 月）：`inputs` = `{"total": 36, "units": 24}` → `value` = 1.5，`unit` = 个/月，`display` = "1.50个/月"，`flags` = `{}`。
  - 算例 3（小于 1，3 位有效数字；total 单位 家；units 单位 月）：`inputs` = `{"total": 7, "units": 9}` → `value` = 0.777777777778，`unit` = 家/月，`display` = "0.778家/月"，`flags` = `{}`。
  - 算例 4（停算）：`inputs` = `{"total": 36, "units": 0}` → `status` = stopped，`stop_reason` = invalid_value。

## calc:triangulation_deviation

- **公式**：`triangulation_deviation = (reported_value − rebuilt_value) / rebuilt_value`；`flags.abs_gt_0_20 = (abs(round(value,10)) > 0.20)`。
- **输入形状**：`reported_value`（scalar，金额或数量，报告披露的关键数字）；`rebuilt_value`（scalar，同单位，独立重建值，直接取自独立来源或已有回执，如第三方对同一指标的估算；本工具不做乘法重建）。期间关系：两者为同一指标、同一期间。
- **适用条件**：`rebuilt_value > 0`。重建所用的各输入须各自有独立来源，来源不能是报告自身的同一数字；重建链须先用其他计算项或联网来源逐步产生，推算链必须显式标注（反自我论证规则）。
- **单位与符号**：结果单位 `比率`（带符号，报告高于重建值为正），显示百分数 1 位小数；`abs_gt_0_20` 严格大于 20% 即为发现（见 [决议-4]）。
- **缺数处理**：缺输入 → `missing_input`；单位不同 → `unit_mismatch`；期间不一致 → `period_mismatch`；`rebuilt_value ≤ 0` → `invalid_value`。无法独立重建时标 ⚠️ UNVERIFIABLE，不得用报告内未经验证的数字充当重建值。（默认规则见「总则 §5」）
- **依据**：本工具预警线：独立重建与报告偏差 > 20% 即为发现，多来源冲突不取平均；分母取重建值见 [决议-4]。
- **对应维度要点**：估值合理性 · 估值倍数对标（市场规模、增速的三角验证）；投资逻辑 · 三段式结构（赛道规模）。
- **算例**：
  - 算例 1（金额单位均为百万元）：`inputs` = `{"reported_value": 300, "rebuilt_value": 200}` → `value` = 0.5，`unit` = 比率，`display` = "50.0%"，`flags` = `{"abs_gt_0_20": true}`。
  - 算例 2（金额单位均为百万元；报告低于重建值同样触发）：`inputs` = `{"reported_value": 150, "rebuilt_value": 200}` → `value` = -0.25，`unit` = 比率，`display` = "-25.0%"，`flags` = `{"abs_gt_0_20": true}`。

## calc:unverified_ratio

- **公式**：`unverified_ratio = unverified_count / activated_count`；`flags.gt_0_60 = (round(value,10) > 0.60)`。
- **输入形状**：`unverified_count`（scalar，计数，单位 项，标为 ⚠️ UNVERIFIABLE 的检验项数）；`activated_count`（scalar，计数，单位 项，本次运行实际激活的检验项总数，含 UNVERIFIABLE 项）。期间关系：同一次运行。
- **适用条件**：两输入均为非负整数，`activated_count > 0`，`unverified_count ≤ activated_count`。条件触发库中未命中激活条件的项不计入分母。
- **单位与符号**：结果单位 `比率`，显示百分数 1 位小数；`gt_0_60` 严格大于 60%，触发时快评顶部「未验证提示」升级为显著警示（分母口径见 [决议-3]）。
- **缺数处理**：缺输入 → `missing_input`；输入不是整数或 `activated_count ≤ 0` → `invalid_value`。（默认规则见「总则 §5」）
- **依据**：本工具预警线：占比 > 60% 升级为显著警示，分母为快评实际激活的检验项数。
- **对应维度要点**：跨维度：快评顶部「未验证提示」（终裁步骤）。
- **算例**：
  - 算例 1（均为非负整数，单位 项）：`inputs` = `{"unverified_count": 7, "activated_count": 10}` → `value` = 0.7，`unit` = 比率，`display` = "70.0%"，`flags` = `{"gt_0_60": true}`。
  - 算例 2（恰 60%，不触发（严格大于 60%））：`inputs` = `{"unverified_count": 6, "activated_count": 10}` → `value` = 0.6，`unit` = 比率，`display` = "60.0%"，`flags` = `{"gt_0_60": false}`。
  - 算例 3（停算）：`inputs` = `{"unverified_count": 3, "activated_count": 0}` → `status` = stopped，`stop_reason` = invalid_value。

### 口径决议

规则：有一手标准照标准；无标准取更易触发警示的一边；定不下标 `spec_pending`。以下为口径存在冲突或未写明处的决议。

- [决议-1] 隐含增速方向：存在两种方向相反的表述：「隐含增速如果跑不赢行业 CAGR 2x，估值就过高」，与「隐含增速 > 行业 CAGR × 2 = 需要公司在行业中持续抢份额」。决定：采用后一种，隐含增速 > 行业 CAGR × 2 → 标记（`implied_cagr` 的 `gt_2x_industry`），因为隐含增速越高对公司的要求越高，前一种表述与估值逻辑相悖；无一手标准，取与估值逻辑一致且更易触发警示的一边。
- [决议-2] HHI 刻度与阈值：存在 0–1 刻度（HHI > 0.25）与 0–10000 刻度（报告摘要字段与监管惯例）两种用法。决定：统一用 0–10000（份额以小数输入，结果 × 10000），有一手标准（DOJ 官方定义、监管实践）。阈值：0.25 折合 2500（`gt_2500`）；美国 2023 年《合并指南》的高度集中线 1800 更易触发，同时输出（`gt_1800`）。两条线原本用于市场集中度，用于客户集中度属类比，只作提示，不单独构成发现。另有「HHI 增量超过 100」的说法，属并购前后增量判断，本规格不计算，也不得由模型心算。
- [决议-3] 未验证占比分母：分母为快评实际激活的检验项数（轻量的 OCF/EBITDA、政府补助两项，加命中触发的其他项）。决定：`activated_count` = 本次运行实际激活并执行的检验项数（含被标 UNVERIFIABLE 的项；条件触发库中未命中激活条件的项不计入，作为误触发防护），触发条件为严格大于 60%。「检验项」的具体计数规则由 `prompts/rules.md` 定义；本工具是否把全部维度要点都计作检验项，属口径扩大，待维护者复核。
- [决议-4] 三角验证偏差：「与报告偏差 > 20% 即为发现」的说法没有给出分母。决定：以独立重建值为分母，`(reported − rebuilt) / rebuilt`，绝对值 > 20% 标记；理由是重建值是本次检验的基准，且报告值偏高时分母取较小的重建值，比值更大，更易触发。无一手标准。
- [决议-5] 客户集中度阈值：Top 5 有两种写法：> 60% 与 > 70%。决定：warn 取 60%，severe 取 70%，两者并存（无标准取更易触发的一边）；Top 1：warn > 30%、severe > 50%；Top 3 > 50%（仅此一处）。`n` 只允许 1、3、5。
- [决议-6] OCF/NI 的期间口径：有两种口径：累计 OCF / 累计 NI，以及 LTM 与三年趋势。决定：计算既接受单年值也接受多年累计值，两输入的期间区间必须相同；阈值（0.7 / 0.5 / 1.5）对两种口径通用，「持续 2 年以上」由正文对逐年结果判断。
- [决议-7] 杠杆分档：有两种写法：四档（< 2x、2–3x、3–5x、> 5x），与汇总表只写「安全阈值 < 3x」。决定：采用四档，汇总表的 3x 解读为「可接受上限」，不是「安全」的另一条线。档界重叠处取警示侧：恰 2.0x 为 moderate，恰 3.0x 为 elevated，恰 5.0x 为 elevated（「> 5x」才是 high）。
- [决议-8] 利息保障倍数分档：有两种写法：「> 4x 安全，2–4x 适中，< 2x 警示」，与汇总表「安全阈值 > 2x」。决定：采用三档，汇总表的 2x 解读为「可接受下限」。恰 4.0x 为 moderate（safe 须 > 4），恰 2.0x 为 moderate。EBIT 不得以 EBITDA 代替。
- [决议-9] PEG 触发条件：有一种写法为「P/E > 30 而净利增长 < 20% = PEG > 1.5」，把两个条件的合取与 PEG 阈值并列。决定：`peg` 的标志以 PEG > 1.5 为准（净利增速按百分数计入分母）；该合取条件是它的子集（P/E > 30 且增速 < 20% 必然 PEG > 1.5），取更易触发的一边。`pe` 同时单独输出 `gt_30`。
- [决议-10] EV 与股权价值：有一种做法把「要求投后估值」同时用于 EV/Revenue、EV/EBITDA、P/E 三个倍数，口径混用。决定（有一手标准，CFA 教材估值倍数）：EV 倍数用 EV，`pe` 与 `peg` 用股权价值；只有投后估值时，EV = 股权价值 + 有息负债 − 现金，由 `ev_from_equity` 计算，缺负债或现金数据则停算，不得把股权价值当 EV。
- [决议-11] 倍数的显示与阈值：倍数类 `display` 统一保留 2 位小数，避免 `1.46` 显示成 `1.5x` 而标志为假造成误读；标志始终按未舍入的 `round(value, 10)` 判定。
- [决议-12] 毛利率与费用率的波动阈值：阈值只对毛利率给出「波动幅度 > 10 pct」；对费用率只有定性描述；另有「某年指标变动 > 前 3 年平均变动的 2 倍」的序列判断。决定：`margin_change_pp` 的 10pp 阈值只对毛利率有效，用于费用率时仅作提示；该序列规则不在 35 项之内，本版不检验，标 `spec_pending`（口径待定，不得由模型心算）。
- [决议-13] 政府补助的分子：有一处写「补助 / EBITDA 占比」，而阈值却只对「一次性补助 / EBITDA」。决定：输入名定为 `one_time_subsidy`，只对一次性补助计算并判定 > 15%；总补助占比不设阈值，不单独调用。
- [决议-14] DSO、DIO 的余额与分母：DSO 常见写法只有「应收 / 收入 × 365」，DIO 没有公式；CFA 教材用平均余额。决定：DSO 用期末应收 ÷ 全年收入，DIO 用期末存货 ÷ 全年营业成本，均 × 365；用期末余额更能暴露年末压货。DSO「明显拉长」（如 60 天 → 150 天）与 DIO 的变化没有数值阈值，不输出标志，阈值定不下，标 `spec_pending`（阈值级，计算本身口径已定）。
- [决议-15] 「2x+ 溢价」：「2x 溢价」指标的倍数 ÷ 可比倍数 ≥ 2（溢价 ≥ 100%）。决定：`ratio_ge_2x` 含等号（「2x+」），是本规格中少数含等号的阈值；可比取中位数。
- [决议-16] LTV/CAC 阈值：有两种阈值写法：「健康阈值 > 3，SaaS 行业 > 4」，另有 < 2 大概率不可规模化。决定：通用线 3（`lt_3`）与 2（`lt_2`）；SaaS 线 4 作为 `lt_4_saas_only` 输出，仅订阅制标的适用（更易触发的一边）。
- [决议-17] 现金跑道预警线：现金跑道没有月数阈值（只要求检查「是否需要额外融资」）。决定：`cash_runway_months` 与 `revenue_shock_runway` 只输出数值，不输出预警标志，预警线定不下，标 `spec_pending`（阈值级）。
- [决议-18] 收入冲击公式：有两种写法：「调整后 EBITDA = 调整后收入 × 毛利率 − 固定成本」与「Base_EBITDA + (调整后收入 − Base 收入) × 边际贡献率」。决定：采用后者，因为前者需要固定成本，报告通常不披露；以 EBITDA 近似现金流（忽略利息、维护性资本开支、税与营运资金）会使跑道偏长，属偏乐观口径，已在适用条件中声明，待维护者复核是否需要把利息与维护性资本开支作为必需输入。
- [决议-19] 客户流失冲击：有两种口径：EBITDA 降幅 = (收入缺口 − 可削减变动成本) / EBITDA，阈值 20% / 35%；以及「最大客户影响 = 占比」与「剩余收入是否覆盖固定成本」。决定：`customer_loss_impact` 采用前者（有阈值）；后者需要固定成本，不在 35 项之内。
- [决议-20] 存货增幅检验：存货增幅 > 收入增幅 1.5 倍与应收的阈值相同，没有冲突。决定：不另设计算项，`ar_vs_revenue_growth` 的输入 `ar_growth` 也可传存货增幅，须在 `source` 注明，标志含义相同。

### 复核清单

- 复核-1：全部阈值的严格不等号与含等号约定（唯一含等号的是 `premium_to_comps` 的 `ratio_ge_2x`）。
- 复核-2：[决议-2] HHI 的 1800 线用于客户集中度是否合适，以及中国现行《经营者集中审查规定》中 HHI 条款的条号。
- 复核-3：[决议-3] 未验证占比的分母范围（法证检验项，还是全部维度要点）。
- 复核-4：`spec_pending` 的阈值级待定项：现金跑道预警线（[决议-17]）、DSO / DIO 数值阈值（[决议-14]）、序列跳变规则（[决议-12]）。
- 复核-5：[决议-18] 收入冲击跑道是否需要纳入利息与维护性资本开支。
- 复核-6：`implied_cagr` 的可选输入 `industry_cagr` 与 `cash_runway_months` 的 `value = null` 约定，需要计算库的输入契约与回执契约支持。
