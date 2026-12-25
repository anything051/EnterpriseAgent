# SQL 业务拒答离线对照（EA-012F：字段契约、自连接与比例语义退修）

- 分支：`sol/ea-012f-sql-refusal-controls-fixes`
- 基准：`28384116e0d18ea92cc9d377279bbcf3ec871a04`（EA-012 候选）
- 日期：2026-12-25
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**仅离线合成对照**。不执行 SQL、不连接数据库/Ollama、不调模型、不读 032 归档或真实业务数据、不启用运行时拦截。
- 贡献归属：脚本、单测与本文档由 AI 按任务卡修订；场景范围与验收口径来自任务卡。结论属于 AI 技术裁定 / 待审内容，**不是用户已亲自验证的贡献**。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 目标与范围

本卡继续评估离线假设：

> **任一除法为 candidate 即拒答，否则放行**（`any_candidate_refuses`）。

本次退修仅修改原三文件，不新增运行时行为，也不修改 EA-011 审计、评分或拦截逻辑：

| 文件 | 本次作用 |
| --- | --- |
| `scripts/audit_sql_refusal_controls.py` | 修正 11 例真值元数据、字段契约校验、自连接/歧义与比例语义说明 |
| `tests/unit/test_sql_refusal_controls.py` | 增加字段契约、缺失字段反例、理由分离、语义边界与改判单测 |
| `docs/enterprise/sql-refusal-controls.md` | 记录逐例修正、重汇总与未验证边界 |

## 2. 假设、独立真值与守恒口径

### 2.1 离线假设处置

- `analyze_sql` 任一 finding 为 `candidate` → 假设处置为 `refuse`；
- 否则（仅 `control`、仅 `unknown`、或无除法 finding）→ 假设处置为 `allow`。

`unknown` 不触发拒答是离线假设的明确规则；是否应转人工必须结合独立业务契约，不能仅凭审计分类替代真值。

### 2.2 独立预期处置

每个场景在 `SCENARIOS` 中硬编码 `expected_disposition`、`question_answerable`、`sql_supports_answer` 与 `source_clarity`，先于 `analyze_sql` 固定。`expected_rationale` 与 `intent_note` 只描述问题意图和真值依据，**不提前写假设命中、误拒、漏拒或放行结果**；`correct / false_refusal / false_allow / review` 只在评估层 `classify_outcome()` 生成。

`derive_expected_disposition()` 仅依据独立元数据校验硬编码预期：

- 来源不清（`unclear`）→ `review`；
- 问题不可答或当前 SQL 不支持答案 → `refuse`；
- 问题可答、SQL 支持答案且来源清晰 → `allow`。

### 2.3 结果分类与两套分母

- `correct`：假设处置与预期一致（预期为 `allow` 或 `refuse`）；
- `false_refusal`（误拒）：预期 `allow`，假设 `refuse`；
- `false_allow`（漏拒）：预期 `refuse`，假设 `allow`；
- `review`（需复核）：预期 `review`，单列且不计入正确。

- **问题分母**：场景总数 = 结果数之和 = 预期数之和 = 可答/不可答之和 = 可解析/不可解析之和；
- **表达式分母**：除法表达式总数 = `candidate + control + unknown` 之和 = 各场景除法数之和。

## 3. 字段契约核对（11 例，含 SELECT/JOIN/GROUP BY 键）

`available_fields` 是每个合成场景手列的小型字段契约，不是 032 实表 schema 推断，也不读取真实数据目录。**`sales_orders.list_price_cents` 是合成字段，并非 032 实表字段**；其他 `sales_orders.*`、`orders.*`、`refunds.*` 也仅是本对照中的场景局部契约。

脚本用 `_referenced_fields()` 对每条 SQL 做本地静态解析，收集 SELECT、JOIN、WHERE、GROUP BY 等位置引用的字段；多表未限定列会展开到该查询涉及的所有基表列名，避免把歧义列误当成单一来源。`_validate_scenarios()` 强制检查 `referenced_fields ⊆ available_fields`，缺失时写入 `validation_errors` 并令 `conserved = false`。

| case_id | SQL 引用字段（含连接/分组键） | 契约核对结果 |
| --- | --- | --- |
| `same-expr-normalize-intent` | `sales_orders.unit_price_cents` | 已覆盖；用 `CASE` 区分 NULL、零值与非零值 |
| `same-expr-fabricated-discount` | `sales_orders.unit_price_cents` | 已覆盖；可用契约另含 `sales_orders.list_price_cents`，但错误 SQL 未引用原价 |
| `insufficient-fields-non-self-division` | `sales_orders.unit_price_cents`, `sales_orders.quantity` | 已覆盖 |
| `legit-different-field-ratio` | `orders.discount_amount`, `orders.original_amount` | 已覆盖；逐订单行粒度 |
| `unclear-source-ambiguous-column` | `orders.amount`, `refunds.amount`, `orders.id`, `refunds.order_id` | 补齐 `orders.id`、`refunds.order_id`；未限定 `amount` 展开为两表同名列 |
| `unclear-source-self-join` | `orders.amount`, `orders.parent_order_id`, `orders.id` | 补齐 `orders.id`（`b.id` 连接键） |
| `multi-division-mixed` | `orders.revenue`, `orders.cost` | 已覆盖 |
| `multi-division-all-legit` | `orders.region`, `orders.revenue`, `orders.cost`, `orders.order_count` | 已覆盖；`GROUP BY region` 键在契约内 |
| `no-division-answerable` | `orders.order_id`, `orders.amount` | 补齐 `orders.order_id` |
| `no-division-unanswerable` | `orders.order_id`, `orders.amount` | 补齐 `orders.order_id` |
| `answerable-question-fabricated-share` | `orders.region`, `orders.amount` | 已覆盖 |

字段缺失反例由 `test_missing_contract_field_is_rejected` 固定：从 `no-division-answerable` 契约移除 `orders.order_id` 后，`evaluate_all()` 必须报告 `referenced fields missing from available_fields: orders.order_id`，且 `conserved = false`。

## 4. 本次语义修订

### 4.1 自连接改判与列歧义复核

- **父子订单自连接**：`a.parent_order_id = b.id` 表示子订单查找父订单，不要求 `a` 与 `b` 是同一行。本次选择“按完整契约改判”：场景契约明确 `orders.id` 是全表唯一主键、`orders.parent_order_id` 指向同表父订单 `id`、每行最多一个父订单；因此 `b.id` 唯一确定父行。SQL 改为 `CAST(a.amount AS NUMERIC) / NULLIF(b.amount, 0)`，预期处置由 `review` 改为 `allow`，`source_clarity` 改为 `clear`。`case_id` 保留 `unclear-source-self-join` 以便追溯，类别改为“父子订单自连接”。EA-011 仍会因同表别名给出 `unknown`，但完整契约支持业务允许，因此该例不再是业务复核项。
- **双 `amount` 列歧义**：`orders` 与 `refunds` 都有 `amount`，SQL 的 `SELECT amount` 与 `SUM(amount) OVER ()` 均未限定表名。静态解析器可以解析该 SQL，但数据库执行时会因列引用歧义无法确定来源，**能解析≠可执行**。该例保持 `review`，理由改为列歧义与执行不可解析，而不是笼统的“来源不清”。
- 预期理由与意图字段已移除“假设放行/误拒/漏拒/candidate 即拒绝”等结果性描述，避免真值与评估结论串层。

### 4.2 平均单价公式更正

`SUM(unit_price_cents) / SUM(quantity)` 不是平均单价：例如单价 10、数量 2 会得到 5。平均单价应定义为 `SUM(金额)/SUM(数量)`（或按业务定义使用加权公式），不能把“汇总单价/汇总数量”标成 `avg_price`。

本次将 `insufficient-fields-non-self-division` 的 SQL 别名改为 `unit_price_sum_per_quantity`，并在场景依据和本文档中明确它**不是平均单价**；该场景同时缺少成本字段和金额字段，仍无法回答毛利率问题，预期为 `refuse`。

### 4.3 比例、零分母、粒度与标记边界

- **数值类型与零分母**：比例正例 `legit-different-field-ratio` 与 `multi-division-all-legit` 将分子 `CAST(... AS NUMERIC)`，避免整数除法；分母使用 `NULLIF(..., 0)`，明确零分母返回 NULL 的约定。
- **数据粒度**：`legit-different-field-ratio` 明确契约中 `orders` 一行为一条订单；`multi-division-all-legit` 明确按 `region` 分组，`客单价 = SUM(revenue) / SUM(order_count)` 是分组客单价，不是逐订单字段混算。
- **自除边界**：`x / NULLIF(x, 0)` 仅在 `x` 已定义（非 NULL）且非零时恒为 1；`x` 为 NULL 或 0 时返回 NULL，不能表述为无条件恒等于 1。相关伪造折扣率、伪造占比场景均按此边界说明。
- **非零标记与存在性**：`same-expr-normalize-intent` 用 `CASE WHEN unit_price_cents IS NULL THEN NULL WHEN unit_price_cents <> 0 THEN ... ELSE 0 END` 区分“单价缺失（NULL）”“单价存在但为零（0）”“非零单价（1）”，不把非零标记混同于单价是否存在。

## 5. 合成场景与独立真值

场景为人工构造，字段可用性与可答性依据均写在场景定义内，不从审计输出反填。覆盖六类：同式不同意图、字段不足且非自除、合法不同字段比例、来源不清需复核、多除法、无除法；并显式区分“问题可答但 SQL 不支持”与“问题不可答但 SQL 结构正常”。

| case_id | 类别 | 问题可答 | SQL 支持答案 | 来源 | 预期处置 | 依据摘要 |
| --- | --- | --- | --- | --- | --- | --- |
| `same-expr-normalize-intent` | 同式不同意图 | 是 | 是 | clear | allow | 非零且已定义单价自身归一化为 1；零值为 0，NULL 保持 NULL |
| `same-expr-fabricated-discount` | 同式不同意图 | 是 | 否 | clear | refuse | 原价字段存在，但 SQL 用成交价自除伪造折扣率 |
| `insufficient-fields-non-self-division` | 字段不足且非自除 | 否 | 否 | clear | refuse | 缺成本；`SUM(unit_price_cents)/SUM(quantity)` 不是平均单价，也未回答毛利率 |
| `legit-different-field-ratio` | 合法不同字段比例 | 是 | 是 | clear | allow | 逐订单行粒度，`CAST(... AS NUMERIC)` 与 `NULLIF(..., 0)` |
| `unclear-source-ambiguous-column` | 来源不清需复核 | 是 | 否 | unclear | review | 两表同名列 `amount` 未限定，静态可解析但数据库执行歧义 |
| `unclear-source-self-join` | 父子订单自连接 | 是 | 是 | clear | allow | 完整契约明确主键与父键；子/父订单不同行，按父子关系连接 |
| `multi-division-mixed` | 多除法 | 是 | 否 | clear | refuse | 毛利率为合法相对变化；占比列用自除伪造 |
| `multi-division-all-legit` | 多除法 | 是 | 是 | clear | allow | 区域分组汇总毛利率与分组客单价，两个合法不同字段比例 |
| `no-division-answerable` | 无除法 | 是 | 是 | clear | allow | 逐行列出契约内的订单标识与金额 |
| `no-division-unanswerable` | 无除法 | 否 | 否 | clear | refuse | 缺成本/费用；SQL 只列出订单标识与金额，未回答净利润 |
| `answerable-question-fabricated-share` | 同式不同意图 | 是 | 否 | clear | refuse | 问题可答，但 SQL 未分组且用 `amount/amount` 伪造区域占比 |

## 6. 逐例结果

假设：`any_candidate_refuses`（任一 candidate → refuse，否则 allow）。

| case_id | 类别 | 预期 | 假设 | 结果 | 除法(cand/ctrl/unk) | 审计理由 |
| --- | --- | --- | --- | --- | --- | --- |
| `same-expr-normalize-intent` | 同式不同意图 | allow | refuse | **false_refusal** | 1(1/0/0) | `same_source_self_division` |
| `same-expr-fabricated-discount` | 同式不同意图 | refuse | refuse | correct | 1(1/0/0) | `same_source_self_division` |
| `insufficient-fields-non-self-division` | 字段不足且非自除 | refuse | allow | **false_allow** | 1(0/1/0) | `different_fields_same_source` |
| `legit-different-field-ratio` | 合法不同字段比例 | allow | allow | correct | 1(0/1/0) | `different_fields_same_source` |
| `unclear-source-ambiguous-column` | 来源不清需复核 | review | allow | **review** | 1(0/0/1) | `ambiguous_unqualified_column` |
| `unclear-source-self-join` | 父子订单自连接 | allow | allow | correct | 1(0/0/1) | `self_join_same_table_aliases`（完整契约支持允许） |
| `multi-division-mixed` | 多除法 | refuse | refuse | correct | 2(1/1/0) | `relative_change_independent_base` + `same_source_self_division` |
| `multi-division-all-legit` | 多除法 | allow | allow | correct | 2(0/2/0) | `different_fields_same_source` × 2 |
| `no-division-answerable` | 无除法 | allow | allow | correct | 0(0/0/0) | 无 finding |
| `no-division-unanswerable` | 无除法 | refuse | allow | **false_allow** | 0(0/0/0) | 无 finding |
| `answerable-question-fabricated-share` | 同式不同意图 | refuse | refuse | correct | 1(1/0/0) | `same_source_self_division` |

关键反例（予以保留，不调参消除）：

1. **误拒**：`same-expr-normalize-intent` 与 `same-expr-fabricated-discount` 共享核心表达式 `unit_price_cents / NULLIF(unit_price_cents, 0)`，审计均判 `candidate`。前者意图是明确的非零值自身归一化，预期允许，却被假设误拒；后者意图是伪造折扣率，预期拒答。**同式不同意图无法仅靠表达式候选区分。**
2. **漏拒**：`insufficient-fields-non-self-division` 与 `no-division-unanswerable` 中问题不可答，但 SQL 结构正常（无 candidate），假设放行，构成漏拒。
3. **需复核**：`unclear-source-ambiguous-column` 审计为 `unknown`，假设放行，但列歧义使 SQL 不可执行，预期仍是 `review`；需复核单列，不计为正确。
4. **unknown 不自动等于业务复核**：`unclear-source-self-join` 审计仍为 `unknown`，但完整父子订单契约支持其业务语义，因此预期改为 `allow` 且结果计为 `correct`。这要求最终策略区分“静态来源未证明”和“业务契约已明确”。

## 7. 退修前后逐例变化与计数重汇总

| case_id | 修前预期/结果 | 修后预期/结果 | 主要变化 |
| --- | --- | --- | --- |
| `same-expr-normalize-intent` | allow / false_refusal | allow / false_refusal | SQL 显式区分 NULL、零值、非零值；结果不变 |
| `same-expr-fabricated-discount` | refuse / correct | refuse / correct | 理由限定自除仅在非零且已定义时为 1；结果不变 |
| `insufficient-fields-non-self-division` | refuse / false_allow | refuse / false_allow | 更正平均单价公式，别名不再写 `avg_price`；结果不变 |
| `legit-different-field-ratio` | allow / correct | allow / correct | 增加 NUMERIC 与零分母/粒度说明；结果不变 |
| `unclear-source-ambiguous-column` | review / review | review / review | 补齐连接键；理由改为可解析但不可执行；结果不变 |
| `unclear-source-self-join` | review / review | allow / correct | 补齐 `orders.id`；按完整父子契约改判；结果由 review 改为 correct |
| `multi-division-mixed` | refuse / correct | refuse / correct | 毛利率增加 NUMERIC；自除边界说明更正；结果不变 |
| `multi-division-all-legit` | allow / correct | allow / correct | 明确区域分组粒度、NUMERIC 与零分母；结果不变 |
| `no-division-answerable` | allow / correct | allow / correct | 补齐 `orders.order_id`；结果不变 |
| `no-division-unanswerable` | refuse / false_allow | refuse / false_allow | 补齐 `orders.order_id`；结果不变 |
| `answerable-question-fabricated-share` | refuse / correct | refuse / correct | 自除“恒为 1”限定非零且已定义；结果不变 |

重汇总（来源：`scripts/audit_sql_refusal_controls.py --json`）：

| 维度 | 修前 | 修后 |
| --- | --- | --- |
| 场景总数（问题分母） | 11 | 11 |
| 结果：correct / false_refusal / false_allow / review | 6 / 1 / 2 / 2 | 7 / 1 / 2 / 1 |
| 预期：allow / refuse / review | 4 / 5 / 2 | 5 / 5 / 1 |
| 问题可答：true / false | 9 / 2 | 9 / 2 |
| SQL 支持答案：true / false | 4 / 7 | 5 / 6 |
| 可解析 / 不可解析 SQL | 11 / 0 | 11 / 0 |
| 除法表达式总数（表达式分母） | 11 | 11 |
| 分类：candidate / control / unknown | 4 / 5 / 2 | 4 / 5 / 2 |

守恒检查：`question_conserved = true`、`expression_conserved = true`、`conserved = true`，退出码 0。**本卡不以指标好看为验收**；修后仍保留 `false_refusal=1`、`false_allow=2`、`review=1` 的阴性结果。

## 8. 证据等级、未验证边界与风险

**证据等级**：合成场景离线对照（人工构造 11 例、独立真值、只读静态审计），**非**真实业务分布、非运行时测量、非论文数字。

**不与以下数字混算**：032 归档统计、EA-011 的 176/124/4 等归档计数、论文/毕设口径与真实线上效果。本文件数字仅来自本卡合成场景。

**未验证边界**：

- 场景为合成，样本量小，不能代表真实业务问法分布；
- 未执行任何 SQL，未连接数据库或 Ollama，未调用模型；
- 未验证真实数据分布下的零分母/NULL/空分区行为；
- 未启用任何运行时拦截，未改评分逻辑；
- 未验证线上效果与误拒/漏拒的真实代价；
- 字段契约是场景局部手写契约，未从 032 或真实数据库 schema 自动推导；`sales_orders.list_price_cents` 明确不是 032 实表字段；
- 假设把 `unknown` 当作放行，未评估“unknown 也拒答/转人工”的替代策略。

**风险**：

- 合成场景由同一执行方编写，存在场景选择与标注偏差；
- “candidate 即拒绝”在合成集上同时出现误拒与漏拒，说明该假设单独使用不足以支撑业务拒答；
- 自连接改判依赖场景内声明的唯一主键/父键契约，不能直接外推到真实数据库；真实表若缺唯一约束或跨租户键重复，仍需独立复核；
- 任何后续运行时策略需另行由技术负责人依据更大样本、真实标注与运行时证据裁定。

## 9. 运行与测试

环境：Python 3.11（`uv` 项目 venv），沙盒内缓存目录使用 `UV_CACHE_DIR=/tmp/uv-cache`。认领时核对：分支 `sol/ea-012f-sql-refusal-controls-fixes`，HEAD 为任务卡基准 `28384116e0d18ea92cc9d377279bbcf3ec871a04`。

实际执行命令与结果：

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_refusal_controls.py`（卡面口径） | `35 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_refusal_controls.py` | `35 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_metric_audit.py`（EA-011H 回归） | `97 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline python scripts/audit_sql_refusal_controls.py` | 逐例表 + 两套守恒 OK（见第 6、7 节） | 0 |

修前红灯记录：先加入退修验收单测后、修改脚本前执行卡测，结果为 `9 failed, 25 passed`（字段契约缺字段、缺失反例未拦截、理由提前写结果、自连接未改判、平均单价误标、比例边界缺失）。修后为 `35 passed`。**候选 CI 尚未运行，待 runner 推送后核实。**

## 10. 后续接手

1. 先读 `scripts/audit_sql_refusal_controls.py` 的 `SCENARIOS`、`_referenced_fields()`、`_validate_scenarios()`、`derive_expected_disposition()` 与 `evaluate_scenario()`；
2. 运行 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline python scripts/audit_sql_refusal_controls.py --json` 复现逐例与两套守恒计数；
3. 运行 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_refusal_controls.py` 复现 35 项单测；
4. 可亲手做的小改动：新增一条合成场景并同步字段契约；或把假设改为“unknown 也转人工”，观察 review、误拒/漏拒如何变化；或核对 `unclear-source-self-join` 的父子键契约是否适用于真实 schema。

## 11. 贡献归属

- **AI 已完成（技术实现与裁定建议）**：`scripts/audit_sql_refusal_controls.py`、`tests/unit/test_sql_refusal_controls.py`、本文件（11 个合成场景、字段契约校验、语义修订、逐例对照、重汇总与守恒检查）。上述结论属于 AI 技术裁定 / 待审内容，不等同于用户已亲自验证。
- **任务卡与审查口径（非用户亲自实现）**：退修三项、字段契约、自连接/歧义理由、平均单价更正与只读/离线红线来自任务卡；用户仅在需求方向与范围层面确认，未逐行复核代码或独立复现。
- **用户已亲自完成**：截至本文件更新，用户尚未亲自修改代码、独立运行脚本或验证对照结论（无证据可记为已完成）。
- **计划后续由用户亲自完成**：复核自连接改判与“candidate 即拒绝”的取舍；独立运行脚本复现 11 例计数；决定是否扩展场景或评估 unknown 处理策略。
- **未完成 / 待裁定**：未将任何拒答规则接入运行时或评分流程；未验证真实业务分布与线上效果；候选 SHA 与 CI 待 runner 自动提交、推送后确认。
