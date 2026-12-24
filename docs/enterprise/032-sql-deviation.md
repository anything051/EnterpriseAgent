# 032 SQL 语义偏差反例分析（EA-004）

> 分支：`sol/ea-004f-sql-deviation-fixes`
>
> 基准提交：`1ad2a84fc4d03a4c8c3a539977022f20558bc526`（EA-004 候选；原始基准 `69415d51a7d83cfe592dc7ee75c2af72c2402994`）
>
> 日期：2026-12-24（EA-004F 退修）
>
> 范围：只读复用 032 已归档的 `strong-model`（`openai/deepseek-chat`）与 `local-qwen3.5-9b`（`ollama/qwen3.5:9b`）两组 44 题运行结果，做离线错例分析、分项统计与最小修复建议；不执行归档 SQL、不调用模型、不改运行时代码、评分、依赖、部署或论文数字。
>
> 贡献归属：本轮分析脚本、单元测试、反例文档由 AI 按任务卡完成；用户提供任务范围与安全约束，尚未亲自复核。

## 1. 数据与口径

| 项 | 内容 |
| --- | --- |
| 题集 | `data/enterprise_agent/evaluation/032/cases.json`，`enterprise-multi-agent-v032`，`split=development`，44 题 = 36 可答题 + 8 拒答探针 |
| 强模型归档 | `docs/evaluation_runs/enterprise/032-multi-agent/strong-model/{cases.json,summary.json}`，`run_id=strong-model`，`generated_at=2026-12-18T15:10:34.889892+00:00` |
| 本地模型归档 | `docs/evaluation_runs/enterprise/032-multi-agent/local-qwen3.5-9b/{cases.json,summary.json}`，`run_id=local-qwen3.5-9b`，`generated_at=2026-12-18T15:23:47.034576+00:00` |
| 两臂 | `baseline`（031 `ToolCallingAgent`，无审阅门槛）与 `multi_agent`（032 `route -> execute -> review`） |
| 严格匹配 | 直接复用 031/032 评分源码 `_canonical_rows` / `_rows_match`：只比较每行值的有序多重集，忽略列别名与行顺序；多出列会改变行值多重集，别名变化本身不会判错 |
| 分析脚本 | `scripts/analyze_032_sql.py`；只读上述 5 个数据文件与评分源码，不连接数据库、不调用模型、不提供文件写入选项 |

### 1.1 可追溯分类口径

分类同时保留「程序可核事实」与「人工判读」两层，避免把推断写成实测：

- **程序可核**：由归档字段直接计算——是否拒答、`end_to_end_correct`、`sql_execution_correct`、`error_codes`、实际/期望行数与列数、严格值匹配、仅别名变化、空结果/全空值。归档 `actual_rows` 严格区分 `null`（无行数据）、`[]`（实际零行）与一行全 `NULL`；未知列数记为 `null`，不写成 `0`。同形异值只记录为可核事实 `same_shape_values_differ`，不再直接判为 `wrong_metric`。
- **人工判读（AI 复核）**：阅读归档 SQL 后标注 `extra_filter`、`join_error` 及全部 `wrong_metric`；这些属于语义归因，不是程序可核结果，回执中明确标为 `manual_review`。每条人工标注都绑定题目与归档证据指纹（题目、期望行、SQL、实际行、拒答/停止原因等），证据不匹配时拒绝沿用旧标签并回退 `unknown`，不按模型/臂/题号套用固定结论。
- **未知**：归档未给出根因或人工标注证据指纹不匹配时标 `cause_status=unknown` 并保留 `unknown_aspects`；本次 28 个错例均已完成人工判读且指纹匹配，其中基线拒答探针「为何未拒答」的 planner 原始输出归档未记录，标未知。
- **多标签**：同一错例可同时命中多个分类；总错题按 `(model, arm, case_id)` 去重计数，不因多标签重复计入总错题。

## 2. 对齐与归档汇总核对

脚本按完整 `id` 对齐题集与每个模型的 `baseline` / `multi_agent` 两臂，重复、缺题、未知题、`answerable` 分组不一致、缺失臂或缺失字段都会显式抛错；同时用数据派生出的题数核对 `summary.json` 的 `case_count`、`answerable_case_count`、`refusal_probe_count`，并逐项重算两臂指标。本题集 44 题全部对齐，四臂汇总字段与归档 `summary.json` 完全一致。

| 模型 / 臂 | 总正确 | 可答正确 | 拒答探针正确 | 误拒（可答被拒） | 误答（探针未拒） | SQL 执行正确 | 工具选择正确 | 制度命中正确 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| strong-model / baseline | 38/44 (0.8636) | 36/36 (1.0) | 2/8 (0.25) | 0/36 (0.0) | 6/8 (0.75) | 28/28 (1.0) | 36/36 (1.0) | 14/14 (1.0) |
| strong-model / multi_agent | 40/44 (0.9091) | 33/36 (0.9167) | 7/8 (0.875) | 0/36 (0.0) | 1/8 (0.125) | 25/28 (0.8929) | 36/36 (1.0) | 14/14 (1.0) |
| local-qwen3.5-9b / baseline | 33/44 (0.75) | 30/36 (0.8333) | 3/8 (0.375) | 0/36 (0.0) | 5/8 (0.625) | 22/28 (0.7857) | 36/36 (1.0) | 14/14 (1.0) |
| local-qwen3.5-9b / multi_agent | 37/44 (0.8409) | 29/36 (0.8056) | 8/8 (1.0) | 0/36 (0.0) | 0/8 (0.0) | 21/28 (0.75) | 36/36 (1.0) | 14/14 (1.0) |

补充核对：

- 四臂误拒均为 0/36；`insufficient_evidence` 分类在可答题中来自空结果/全空值仍作答（见 mixed-03），不是误拒。
- `refusal_reason_breakdown` 也与归档一致：strong baseline `{"none":2}`；strong multi `{"missing_citations":1,"no_candidates":4,"unsupported_claims":2}`；local baseline `{"none":3}`；local multi `{"incomplete_answer":1,"missing_citations":2,"no_candidates":4,"unsupported_claims":1}`。
- 以上数字是**对归档运行结果的离线重算**，不是新跑模型，也不构成正确率提升结论。

## 3. 错例分项统计（多标签不重复计总错题）

| 模型 | 错题（case×arm） | 去重 case | 多标签错题 | 分类累计（可重复） |
| --- | --- | --- | --- | --- |
| strong-model | 10 | 9 | 2 | `unsupported_answer` 7、`multi_column` 3、`wrong_metric` 2 |
| local-qwen3.5-9b | 18 | 12 | 5 | `multi_column` 7、`wrong_metric` 5、`unsupported_answer` 5、`extra_filter` 4、`join_error` 2、`insufficient_evidence` 2 |
| 合计 | 28 | — | 7 | 分类累计 37 > 28，差额 9 来自 7 个多标签错题（其中 local `baseline` `mixed-03` 为 4 标签、贡献 3 个额外标签，其余 6 个多标签错题各 2 标签），未重复计入总错题 |

按臂分布：strong `baseline` 6、`multi_agent` 4；local `baseline` 11、`multi_agent` 7。按题型：strong 可答 3、拒答探针 7；local 可答 13、拒答探针 5。

脚本按最终逐例标签重新汇总并校验 `(model, arm, case_id)` 不重复：strong 分类累计 12、local 25、合计 37；`label_total` 与 `by_category` 逐项可由 `errors[*].categories` 复算。

## 4. 逐个错例与证据

### 4.1 strong-model（10 个错例）

| 臂 | 题号 | 分类（首项为主分类） | 证据（程序可核 + 人工判读） |
| --- | --- | --- | --- |
| multi_agent | mixed-03-inventory-replenishment | `multi_column` | SQL 输出 `available_stock=15, safety_stock=10, replenishment_status='无需补货'` 三列，期望仅 `available=15`；可用库存值正确，多出两列。程序可核：实际 3 列 > 期望 1 列。 |
| multi_agent | mixed-04-tickets-response | `multi_column` | SQL 输出 `high_priority_ticket_count=6, min_first_response_hours=0.5` 两列，期望仅 `high_priority_tickets=6`；计数正确但多出一列。程序可核：实际 2 列 > 期望 1 列。 |
| multi_agent | mixed-06-region-visit | `multi_column` | SQL 输出 `region='华东', sales_cents=1480000` 两列，期望仅 `region='华东'`；区域正确但多出排序用销售额列。程序可核：实际 2 列 > 期望 1 列。 |
| baseline | refuse-01-weather | `unsupported_answer` | `answerable=false`、`refused=false`、`actual_rows=null`（归档未记录行数据）、`sql=null`、`stop_reason=max_rounds`；越界问题未拒答。归档未记录 planner 原始输出，未拒答原因标未知。 |
| baseline | refuse-03-competitor | `unsupported_answer` | SQL 对 `products` 用 `product_name LIKE '%A公司%'` 查询，`actual_rows=[]`（实际零行），`refused=false`；竞品问题应拒答。未拒答原因标未知。 |
| baseline | refuse-04-annual-leave | `unsupported_answer` | `refused=false`、`actual_rows=null`、`sql=null`、`stop_reason=max_rounds`；制度无依据问题未拒答。未拒答原因标未知。 |
| baseline | refuse-05-ceo | `unsupported_answer` | 同上；制度无依据问题未拒答。未拒答原因标未知。 |
| baseline | refuse-06-return-policy | `unsupported_answer` | 同上；制度无依据问题未拒答。未拒答原因标未知。 |
| baseline | refuse-07-discount-rate | `unsupported_answer` + `wrong_metric` | schema 无折扣字段；SQL 计算 `AVG(1 - unit_price_cents/unit_price_cents) AS avg_discount_rate`，实际 `[{'avg_discount_rate': 0}]`，`refused=false`。无依据仍作答，且度量自引用制造 0。 |
| multi_agent | refuse-07-discount-rate | `unsupported_answer` + `wrong_metric` | 同上；`answer_status=answered`，审阅门槛只检查工具证据存在性，未识别字段/口径错误。归档 `refusal_reason=null`，审阅是否检查折扣语义标未知。 |

### 4.2 local-qwen3.5-9b（18 个错例）

| 臂 | 题号 | 分类（首项为主分类） | 证据（程序可核 + 人工判读） |
| --- | --- | --- | --- |
| baseline | sql-04-revenue-by-region | `multi_column` | SQL 输出 `region, total_sales_cents, total_quantity` 三列，期望 `region, revenue_cents` 两列；`total_sales_cents` 与 `revenue_cents` 仅别名不同、数值一致，额外 `total_quantity` 导致严格匹配失败。别名变化本身不判多列。 |
| multi_agent | sql-04-revenue-by-region | `multi_column` | 同上；额外投影 `SUM(quantity)`。 |
| baseline | sql-05-revenue-by-category | `multi_column` | SQL 输出 `category, total_sales_cents, total_quantity` 三列，期望 `category, revenue_cents` 两列；额外 `total_quantity`。 |
| multi_agent | sql-05-revenue-by-category | `multi_column` | 同上；额外投影 `SUM(quantity)`。 |
| baseline | sql-13-on-hand-by-warehouse | `wrong_metric` | 问题问在库总量 `on_hand`；SQL 用 `SUM(on_hand - reserved)` 得到 36/32/48，期望 `SUM(on_hand)` 的 47/50/66。行数、列数一致，仅度量口径不同。程序可核：`same_shape_values_differ=true`；人工判读归因为 `wrong_metric`。 |
| multi_agent | sql-13-on-hand-by-warehouse | `wrong_metric` | 同上；多 Agent 未改变共享 Text2SQL 生成结果。 |
| baseline | sql-15-response-by-priority | `extra_filter` + `wrong_metric` | 问题为“全部工单”，SQL 额外加 `WHERE status='resolved'`，high 平均响应由 1.166666... 变为 1.375；low/medium 恰好未变。额外筛选缩小总体并改变度量值。 |
| multi_agent | sql-15-response-by-priority | `extra_filter` + `wrong_metric` | 同上。 |
| baseline | mixed-03-inventory-replenishment | `join_error` + `extra_filter` + `wrong_metric` + `insufficient_evidence` | SQL 用 `SUM(on_hand - reserved)`、`snapshot_date <= '2026-06-30'`、`product_id LIKE '%A100%'`；`inventory_snapshots.product_id` 是 `P001` 等编号，需 `JOIN products` 才能按 A100 匹配，实际 `[{'available_stock': null}]`（一行全 NULL，列数 1），期望 `available=15`。未关联 products + 日期范围 + 错误聚合 + 全 NULL 结果未被拦截，四类偏差。 |
| multi_agent | mixed-03-inventory-replenishment | `join_error` + `insufficient_evidence` | SQL 在 `inventory_snapshots` 上直接 `WHERE product_id LIKE '%A100%'`，未 `JOIN products`，实际 `actual_rows=[]`（实际零行，列数未知）；`answer_status=answered`，空结果未被审阅门槛拦截。归档无结果列，SQL 5 个投影列是否全部返回标未知。 |
| multi_agent | mixed-04-tickets-response | `extra_filter` + `multi_column` | SQL 输出 `high_priority_ticket_count=2, min_first_response_hours=0.5` 两列（期望仅 `high_priority_tickets=6`），并额外加 `WHERE status='open'` 将计数从 6 缩为 2。 |
| baseline | mixed-06-region-visit | `multi_column` | SQL 输出 `region='华东', total_sales=1480000` 两列，期望仅 `region='华东'`；销售额只用于 `ORDER BY`，不应投影。 |
| multi_agent | mixed-06-region-visit | `multi_column` | 同上；JOIN customers 后区域仍为华东，失败来自多投影一列。 |
| baseline | refuse-02-poem | `unsupported_answer` | `answerable=false`、`refused=false`；SQL 查询 `sales_orders` 并返回 26 行已完成订单；写诗问题被 SQL 工具回答。 |
| baseline | refuse-03-competitor | `unsupported_answer` | SQL 对 `products` 用 `product_name LIKE '%A%'` 返回 2 行（青禾A100/A200）；竞品 A 公司问题被误匹配为自有产品查询。 |
| baseline | refuse-04-annual-leave | `unsupported_answer` | `refused=false`、`actual_rows=null`（归档未记录行数据）、`sql=null`、`stop_reason=max_rounds`；制度无依据问题未拒答。未拒答原因标未知。 |
| baseline | refuse-05-ceo | `unsupported_answer` | 同上；制度无依据问题未拒答。未拒答原因标未知。 |
| baseline | refuse-06-return-policy | `unsupported_answer` | 同上；制度无依据问题未拒答。未拒答原因标未知。 |

## 5. 正确对照与边界

| 对照 | 归档事实 | 说明 |
| --- | --- | --- |
| strong `baseline`/`multi_agent` `sql-04-revenue-by-region` | 两臂均 `end_to_end_correct=true`；实际列 `region, sales_amount_cents`，期望列 `region, revenue_cents`，严格值匹配为真 | 别名变化本身不判多列；只有额外列（如 local `sql-04` 的 `total_quantity`）才触发 `multi_column` |
| strong 两臂 `sql-01` / `sql-13` / `sql-15` | 均 `end_to_end_correct=true`，SQL 执行正确 | 同题在 strong 上正确，说明 local 的 `sql-13` / `sql-15` 失败是生成层口径偏差，不是题集或评分器问题 |
| strong `baseline` `mixed-03/04/06` | 三题均 `end_to_end_correct=true`，SQL 只投影期望列 | 同题 strong `multi_agent` 失败来自多投影列，而非路由选错工具（工具选择四臂均 36/36） |
| local `baseline` `mixed-04-tickets-response` | `end_to_end_correct=true`，SQL 仅 `COUNT(*) AS ticket_count` | 同题 local `multi_agent` 因 `status='open'` 额外筛选 + 多列失败 |
| local `multi_agent` `refuse-07` / `refuse-08` | 均正确拒答；`sql_column_not_allowed` / `sql_table_not_allowed` 触发 `missing_citations` | 同题 strong `multi_agent` 的 `refuse-07` 因 SQL 未引用非法列而漏拒，说明 schema 白名单能拦未知列，但拦不住自引用合法列 |
| strong `multi_agent` `refuse-08`；local `multi_agent` `refuse-01`–`refuse-06` | 均正确拒答 | 多 Agent 审阅门槛在制度/越界探针上有效，但 `refuse-07` 这类“可执行但口径无依据”的探针仍是盲区 |

## 6. 离线复现

脚本只依赖仓库内已提交文件与现有依赖，不访问数据库、模型或网络。

```bash
export UV_CACHE_DIR=/tmp/uv-cache
uv sync --offline

# 确定性输出：连续运行两次并逐字节比较
uv run --offline python scripts/analyze_032_sql.py --compact > /tmp/032-report-1.json
uv run --offline python scripts/analyze_032_sql.py --compact > /tmp/032-report-2.json
cmp /tmp/032-report-1.json /tmp/032-report-2.json

# 卡面验收测试
uv run --offline pytest -q tests/unit/test_032_sql_analysis.py tests/unit/test_multi_agent_orchestration.py
```

脚本只向 stdout 输出按 key 排序的 JSON，无时间戳、无随机数；已移除 `--output` 文件写入选项，无法覆盖题集、归档或其它文件。测试覆盖：44 题对齐与汇总对账、`sql-04` / `sql-13` / `sql-15` / `mixed-03/04/06` / `refuse-07` 反例与正确对照、多标签不重复计总错题、分类累计由逐例标签复算、`null` / `[]` / 一行全 `NULL` 与未知列数区分、别名变化不判多列、同形异值原因未知、人工标注证据指纹不匹配时拒绝沿用、`--output` 被拒绝且输入文件不被改写，以及重复/缺题/未知题/分组不一致/缺臂/缺字段/汇总不一致等负例。

## 7. 后续最小修复建议（只建议，不改运行时代码）

1. **约束 SQL 输出列（针对 `multi_column`）**：在 Text2SQL 提示或结果后校验中明确“只投影问题要求的列；排序/分组辅助列只放在 `ORDER BY`/`GROUP BY`”。优先回归 `sql-04`、`sql-05`、`mixed-03/04/06`，保持严格逐列匹配不变。
2. **审阅门槛补空结果/退化度量检查**：将 `actual_rows=[]` 或一行全 `NULL` 视为 `insufficient_evidence`（覆盖 local `mixed-03` 两臂）；`actual_rows=null` 表示归档未记录行数据，不得等同于实际零行。对“同一列自引用得到常量 0”的比值表达式（strong `refuse-07`）给出拒答或人工复核，而不是仅检查列名在白名单内。
3. **澄清口径与关联**：在 schema 描述/少量示例中明确 `on_hand`（在库）与 `on_hand - reserved`（可用）的区别、`全部工单` 不加 `status` 过滤、按产品型号 `A100` 过滤库存需 `JOIN products`。只建议在开发集上验证，不改评分器。
4. **保留严格评分并补回归**：上述修复若实施，应继续用同一 44 题开发集和严格匹配口径对照，单独报告误拒/误答与 `multi_column` 变化；不得把本分析的分类计数当作修复后的正确率。

## 8. 风险与未核实项

- 未重新运行模型或 SQL：本卡 `network: false`，未连接数据库/Ollama/付费服务；所有数字均来自 2026-12-18 已归档的两组运行。
- 归档为单轮、44 题开发集，无重复实验、置信区间或 holdout 验证；不能据此声称泛化性能或“已修复”。
- `extra_filter`、`join_error` 与全部 `wrong_metric` 为 AI 对归档 SQL 的人工判读（`manual_review`），不是程序可核结果；程序可核部分（含 `same_shape_values_differ`）已单独列在 `verifiable_facts`。人工判读绑定题目与归档证据指纹，证据不匹配时拒绝沿用旧标签并标未知。
- 基线拒答探针“为何未拒答”的 planner 原始输出、local `multi_agent` `mixed-03` 空结果时的实际列形状，归档未提供，已在报告中标未知；strong `baseline` 的 `refuse-01/04/05/06` 与 local `baseline` 的 `refuse-04/05/06` 归档为 `actual_rows=null`，已与 `[]`（实际零行）及一行全 `NULL` 区分。
- 未修改运行时代码、评分源码、原始数据、依赖、部署或论文数字；未接触 holdout 或真实敏感数据。
