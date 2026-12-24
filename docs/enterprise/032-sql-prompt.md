# 032 SQL 生成/修复共享提示契约（EA-008 → EA-008F 退修）

> 分支：`sol/ea-008f-sql-prompt-fixes`
> 基准提交：`538b8842881abb914d50e32b9f725ce96b43f969`（EA-008 候选，基于 EA-007 候选 `1bed603e`）
> 日期：2026-12-24
> 执行模型：`deepseek-v4.1-flash`
> 贡献归属：EA-008 与本次 EA-008F 退修的提示文本、离线契约测试与文档均由 AI 按任务卡完成；用户确定缺陷范围与验收约束，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 0. EA-008F 退修原因

EA-008 候选 `538b8842881abb914d50e32b9f725ce96b43f969` 经技术负责人终审不放行：原规则 4 写成「涉及型号时必须按 schema 定义的关联键 JOIN 相关表后再匹配」，属于**全局强制 JOIN**；当输入只有 `products` 单表且该表字段已足够回答型号问题时，该规则会强迫模型做无意义的跨表关联，与单表 schema 冲突。

本次退修只改提示文本、契约测试与本文档，不改白名单、金标、评分、归档、审阅逻辑、依赖或部署。核心变化：规则 4 改为条件式，单表可答则直接单表查询，仅在涉及库存/销售等跨表数据时才按 `product_id` 关联；生成与修复两条路径继续共享同一份 `SQL_CONTRACT` 文本（单一来源）。

## 1. 查重表（先查重、后补缺口）

查重范围：`src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py` 的 `SQL_SYSTEM` 与 `ModelSQLGenerator._prompt`，以及随问题注入的 `schema.py` 表/列描述。四项契约逐项核对如下。

| 契约项 | 原覆盖证据 | 判定 | 补齐内容 |
| --- | --- | --- | --- |
| 1. 限定投影 | `model.py:31-37` 仅禁止“未列出的表或列”（白名单），未约束投影最小化；`model.py:319-326` 的生成/修复用户提示无投影要求；`schema.py:42-50` 只渲染表结构。 | **缺口** | `SQL_CONTRACT_RULES[0]`：只 SELECT 问题所需列/指标，不多带列；排序、分组、辅助计算列不得进入投影。 |
| 2. 区分在库与可用 | `schema.py:154` 已写“可用库存 = on_hand - reserved”，`schema.py:160-161` 注明 `on_hand` 在库数量、`reserved` 预留数量；但模型提示没有“按问题所问选字段、不得混用”的选择规则。 | **部分覆盖，缺选择规则** | `SQL_CONTRACT_RULES[1]`：区分在库量与可用量/可售状态，按问题所问选对字段，不得混用；不重复定义公式。 |
| 3. 全部工单不擅加过滤 | `model.py:34` 只规定销售额/销量统计仅计入 `status='completed'`（业务口径要求）；无“问全部/所有时不得擅自加过滤”的通用规则。 | **缺口** | `SQL_CONTRACT_RULES[2]`：问全部/所有时不得擅自加状态、时间等过滤；仅在问题明确要求或业务口径规定时过滤。与既有销售口径规则兼容。 |
| 4. 按型号条件关联 | `schema.py:121` 说明型号在产品名称中、`product_id` 是编号；`schema.py:144,159` 注明 `product_id` 关联 `products.product_id`。仅提供事实，未区分单表与跨表，原 EA-008 措辞又过度强制 JOIN。 | **部分覆盖，需条件化** | `SQL_CONTRACT_RULES[3]`：单表可答的型号问题直接查单表，不得强制 JOIN；仅当涉及库存/销售等跨表数据时，才按 schema 声明的关联键（如 `product_id`）关联后再匹配型号，不得凭名称或前缀猜关联。 |

结论：三项只读契约（限定投影、在库≠可用、全部工单不擅加过滤）保持 EA-008 文本不变，不回退；规则 4 按退修要求改为条件式。

## 2. 型号条件规则表

| 问题类型 | 判定依据 | 提示要求 | 是否 JOIN |
| --- | --- | --- | --- |
| 单表型号问题（如只查 `products` 的型号、名称、目录单价、是否在售） | 所需字段全部在单表内即可回答 | 直接查询该单表 | **不 JOIN**；不得为了匹配型号而强制 JOIN |
| 跨表库存型号问题（如某型号当前库存/在库/可用量） | 需库存表与产品表数据 | 按 schema 关联键（`product_id`）关联后再匹配型号 | **JOIN**，键为 `product_id` |
| 跨表销售型号问题（如某型号销售额/销量） | 需销售订单表与产品表数据 | 按 schema 关联键（`product_id`）关联后再匹配型号 | **JOIN**，键为 `product_id` |
| 任意型号问题 | 禁止凭名称或前缀猜测关联 | 使用 schema 声明的关联键，不得用 `LIKE` 猜测关联 | 视是否跨表而定 |

规则文本位置：`src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py` 的 `SQL_CONTRACT_RULES[3]`，经 `SQL_CONTRACT = "\n".join(SQL_CONTRACT_RULES)` 拼入 `SQL_SYSTEM`。

## 3. 实际实现与调用链

改动仅涉及三个文件：

- `src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py`：更新 `SQL_CONTRACT_RULES[3]` 为条件式型号关联规则；其余三项规则不变。`SQL_CONTRACT` 仍是唯一来源，未在其它位置复制规则文本。
- `tests/unit/test_sql_prompt_contract.py`：新增单表/跨表合成契约用例与无条件强制 JOIN 残留检查，其余三项契约断言保留。
- `docs/enterprise/032-sql-prompt.md`：本交接文档。

调用链（单一来源）：

1. `text2sql.py:66` 首次生成调用 `ModelSQLGenerator.generate`；校验/执行失败后 `text2sql.py:104` 调用 `ModelSQLGenerator.repair`。
2. `model.py` 的 `generate` 与 `repair` 均经 `_prompt` 组装用户消息，再进入同一个 `_generate`。
3. `_generate` 在 Ollama 路径与 OpenAI 路径都把同一个 `SQL_SYSTEM` 作为 system 消息发送。因此生成与修复两条路径天然共享同一契约文本，不会分叉。

技术决策（AI 提议，任务卡已限定范围）：条件规则仍放在共享 `SQL_SYSTEM`，不按问题类型在 `_prompt` 中动态拼接；理由是两条路径都经过 `_generate` 注入 system 消息，可保证单一来源并避免后续只改一条路径。替代方案是按单表/跨表动态选择规则文本，但会引入第二处规则来源与分支，故未采用。

## 4. 错例类型映射

映射依据 `docs/enterprise/032-sql-deviation.md` 的 032 归档错例分析（EA-004）；本轮不读取 holdout、不重跑模型、不改归档数据。

| 偏差类型 | 归档错例（类型） | 对应契约 |
| --- | --- | --- |
| `multi_column` 多余列 | `sql-04` / `sql-05` 多投影 `total_quantity`；`mixed-03` 多投影补货状态等；`mixed-04` 多投影响应时长；`mixed-06` 投影仅用于排序的销售额 | 契约 1 限定投影 |
| `wrong_metric` 错指标 | `sql-13` 问在库总量却用 `SUM(on_hand - reserved)` | 契约 2 区分在库与可用 |
| `extra_filter` 多余过滤 | `sql-15` “全部工单”额外加 `status='resolved'`；`mixed-04` 额外加 `status='open'` | 契约 3 全部工单不擅加过滤 |
| `join_error` 关联错误 | `mixed-03` 直接对 `product_id` 做型号 `LIKE`，未 `JOIN products` | 契约 4 按型号条件关联 |

## 5. 证据边界

- 本轮只验证**提示文本契约**：生成与修复路径都收到同一组四项规则，型号规则为条件式，且规则不含题号、答案或归档数值。
- 提示契约通过**不代表模型准确率提升**。本轮断网且未调用任何真实模型，未重跑 44 题开发集，也没有新的正确率、误答率或 `multi_column` 计数；任何“已改善/已修复”说法均不成立。
- 单表直接查询、跨表按 `product_id` 关联目前仅为提示约束，不是结果层强制校验；模型仍可能违反，后续需在具备模型服务时复跑验证。
- 未修改白名单、金标、评分、归档数据、审阅逻辑（EA-007 范围）、依赖、部署或论文数字；未接触 holdout、真实业务数据库或付费服务。
- 契约 2 的“可用量按 schema 定义计算”依赖既有 `schema.py` 描述；若未来 schema 变更公式，应同步复核提示语义。

## 6. 运行与测试

环境：`UV_CACHE_DIR=/tmp/uv-cache`，CPython 3.11.15，pytest 9.2.0；测试仅使用合成输入与记录型假 endpoint，不联网。

环境自检：受限沙盒中首次直接执行卡面命令时，`uv` 试图新建 `.venv` 并从 PyPI 获取构建依赖 `hatchling`，因断网退出（退出码 1，未进入 pytest）。随后执行 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 完成离线依赖安装（退出码 0），再运行测试。`.venv/` 已被仓库忽略，不进入提交。

卡面测试：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_prompt_contract.py tests/unit/test_multi_agent_orchestration.py
21 passed in 0.07s
exit code: 0
```

相邻回归（Text2SQL 与模型适配器）：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_prompt_contract.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_model_adapters.py
41 passed in 1.50s
exit code: 0
```

无跳过项。新增/保留契约测试覆盖：

- 四项规则均存在、数量为 4、`SQL_CONTRACT` 在 `SQL_SYSTEM` 中只出现一次；前三项只读规则关键词保持完整；
- `generate` 与 `repair` 发送的 system 消息完全相同且等于 `SQL_SYSTEM`，两条路径都包含四项契约；用户提示中不重复塞入契约文本，修复提示额外包含上一次 SQL 与失败代码；
- 型号规则为条件式（含“单表”“跨表”“仅当”“product_id”），且无“涉及型号时必须”“必须 JOIN”等无条件强制 JOIN 残留；
- 单表型号问题（合成 `products` schema）断言提示允许并直接查询单表、用户提示只含产品表；
- 跨表库存/销售型号问题（合成 `products` + `inventory_snapshots` / `sales_orders` schema）断言按 `product_id` 关联；
- 契约文本不含 `sql-N` / `mixed-N` 题号，也不含归档数值（如 `1480000`、`1.166666`、`1.375` 等）。

## 7. 问题、风险与后续接手

- 未核实项：真实模型是否遵循条件规则、是否降低 032 开发集错例、CI 结果；本轮断网，未调用模型、未查 GitHub Actions。
- 风险：提示约束属于软约束，模型仍可能在单表问题上过度 JOIN 或在跨表问题上漏 JOIN；本轮未增加 SQL 结果后校验或评分器改动，因此不能替代结果层约束。
- 后续接手顺序：先读 `model.py` 的共享契约与生成/修复调用链，再读 `tests/unit/test_sql_prompt_contract.py` 复现离线契约断言；如需验证效果，应在具备模型服务时用同一 44 题开发集复跑并单独报告指标，不得沿用 EA-004 的归档数字当作新结果。
- 适合用户以后亲自做的小改动：在 `SQL_CONTRACT_RULES` 中补充一条“别名应使用问题中的业务名称”的通用规则，并先为该规则补契约测试；或增加一个不联网的结果层投影列校验原型（需另立任务卡，避免越界改审阅/评分）。

### 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | EA-008 提示查重与四项契约补齐；EA-008F 型号规则条件化、单表/跨表契约测试、文档退修记录 | 本轮 diff：`model.py`、`tests/unit/test_sql_prompt_contract.py`、本文件；测试 21 passed / 41 passed |
| 用户已亲自完成 | 尚未发生代码修改或复核；用户仅确认任务范围与安全约束，并给出终审不放行结论 | 任务卡约束；无用户代码提交证据 |
| 计划用户以后完成 | 考试后阅读调用链、复现离线测试，并在有模型服务时验证条件规则效果 | 本文件第 7 节接手顺序 |
