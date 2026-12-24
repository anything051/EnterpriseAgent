# 032 SQL 生成/修复共享提示契约补齐（EA-008）

> 分支：`sol/ea-008-sql-prompt`
> 基准提交：`1bed603eaadb7573ccaa909533967a7985f0aec0`（EA-007 候选）
> 日期：2026-12-24
> 执行模型：`deepseek-v4.1-flash`
> 贡献归属：本轮提示文本、离线契约测试与文档由 AI 按任务卡完成；用户确定缺陷范围与验收约束，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 查重表（先查重、后补缺口）

查重范围：`src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py` 的 `SQL_SYSTEM` 与 `ModelSQLGenerator._prompt`，以及随问题注入的 `schema.py` 表/列描述。四项契约逐项核对如下。

| 契约项 | 原覆盖证据 | 判定 | 补齐内容 |
| --- | --- | --- | --- |
| 1. 限定投影 | `model.py:31-37` 仅禁止“未列出的表或列”（白名单），未约束投影最小化；`model.py:319-326` 的生成/修复用户提示无投影要求；`schema.py:42-50` 只渲染表结构。 | **缺口** | `SQL_CONTRACT_RULES[0]`：只 SELECT 问题所需列/指标，不多带列；排序、分组、辅助计算列不得进入投影。 |
| 2. 区分在库与可用 | `schema.py:154` 已写“可用库存 = on_hand - reserved”，`schema.py:160-161` 注明 `on_hand` 在库数量、`reserved` 预留数量；但模型提示没有“按问题所问选字段、不得混用”的选择规则。 | **部分覆盖，缺选择规则** | `SQL_CONTRACT_RULES[1]`：区分在库量与可用量/可售状态，按问题所问选对字段，不得混用；不重复定义公式。 |
| 3. 全部工单不擅加过滤 | `model.py:34` 只规定销售额/销量统计仅计入 `status='completed'`（业务口径要求）；无“问全部/所有时不得擅自加过滤”的通用规则。 | **缺口** | `SQL_CONTRACT_RULES[2]`：问全部/所有时不得擅自加状态、时间等过滤；仅在问题明确要求或业务口径规定时过滤。与既有销售口径规则兼容。 |
| 4. 按型号依 schema 关联 | `schema.py:121` 说明型号在产品名称中、`product_id` 是编号；`schema.py:144,159` 注明 `product_id` 关联 `products.product_id`。仅提供事实，未禁止凭名称/前缀猜关联。 | **部分覆盖，缺禁止猜关联规则** | `SQL_CONTRACT_RULES[3]`：涉及型号时按 schema 声明的关联键 JOIN 后再匹配，不得凭名称或前缀猜测关联。 |

结论：四项并非全部已有等价覆盖，按“仅补缺口”补齐；契约 2 的公式、契约 4 的关联键事实保留在原 schema 描述中，不重复添加。

## 2. 实际实现与调用链

改动仅涉及三个文件：

- `src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py`：新增 `SQL_CONTRACT_RULES`（四项规则）与 `SQL_CONTRACT = "\n".join(SQL_CONTRACT_RULES)`，并将其拼入 `SQL_SYSTEM` 的“查询契约”段。`SQL_CONTRACT` 是唯一来源，未在其它位置复制规则文本。
- `tests/unit/test_sql_prompt_contract.py`：新增离线契约测试，不调用模型。
- `docs/enterprise/032-sql-prompt.md`：本交接文档。

调用链（单一来源）：

1. `text2sql.py:66` 首次生成调用 `ModelSQLGenerator.generate`；校验/执行失败后 `text2sql.py:104` 调用 `ModelSQLGenerator.repair`。
2. `model.py:358-362` 的 `generate` 与 `repair` 均经 `_prompt` 组装用户消息，再进入同一个 `_generate`。
3. `_generate` 在 Ollama 路径（`model.py:333`）与 OpenAI 路径（`model.py:339`）都把同一个 `SQL_SYSTEM` 作为 system 消息发送。因此生成与修复两条路径天然共享同一契约文本，不会分叉。

技术决策（AI 提议，任务卡已限定范围）：契约文本放在共享 `SQL_SYSTEM` 而非分别写入 `_prompt` 的生成/修复分支；理由是两条路径都经过 `_generate` 注入 system 消息，可保证单一来源并避免后续只改一条路径。替代方案是在 `_prompt` 内按参数拼接，但会产生两处引用或条件分支，故未采用。

## 3. 错例类型映射

映射依据 `docs/enterprise/032-sql-deviation.md` 的 032 归档错例分析（EA-004）；本轮不读取 holdout、不重跑模型、不改归档数据。

| 偏差类型 | 归档错例（类型） | 对应契约 |
| --- | --- | --- |
| `multi_column` 多余列 | `sql-04` / `sql-05` 多投影 `total_quantity`；`mixed-03` 多投影补货状态等；`mixed-04` 多投影响应时长；`mixed-06` 投影仅用于排序的销售额 | 契约 1 限定投影 |
| `wrong_metric` 错指标 | `sql-13` 问在库总量却用 `SUM(on_hand - reserved)` | 契约 2 区分在库与可用 |
| `extra_filter` 多余过滤 | `sql-15` “全部工单”额外加 `status='resolved'`；`mixed-04` 额外加 `status='open'` | 契约 3 全部工单不擅加过滤 |
| `join_error` 关联错误 | `mixed-03` 直接对 `product_id` 做型号 `LIKE`，未 `JOIN products` | 契约 4 按型号依 schema 关联 |

## 4. 证据边界

- 本轮只验证**提示文本契约**：生成与修复路径都收到同一组四项规则，且规则不含题号、答案或归档数值。
- 提示契约通过**不代表模型准确率提升**。本轮断网且未调用任何真实模型，未重跑 44 题开发集，也没有新的正确率、误答率或 `multi_column` 计数；任何“已改善/已修复”说法均不成立。
- 未修改白名单、金标、评分、归档数据、审阅逻辑（EA-007 范围）、依赖、部署或论文数字；未接触 holdout、真实业务数据库或付费服务。
- 契约 2 的“可用量按 schema 定义计算”依赖既有 `schema.py` 描述；若未来 schema 变更公式，应同步复核提示语义。

## 5. 运行与测试

环境：`UV_CACHE_DIR=/tmp/uv-cache`，CPython 3.11.15，pytest 9.2.0；测试仅使用合成输入与记录型假 endpoint，不联网。

环境自检：受限沙盒中首次直接执行卡面命令时，`uv` 试图新建 `.venv` 并从 PyPI 获取构建依赖 `hatchling`，因断网退出（退出码 1，未进入 pytest）。随后执行 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 完成离线依赖安装（退出码 0），再运行测试。`.venv/` 已被仓库忽略，不进入提交。

卡面测试：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_prompt_contract.py tests/unit/test_multi_agent_orchestration.py
17 passed in 0.07s
exit code: 0
```

相邻回归（Text2SQL 与模型适配器）：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_prompt_contract.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_model_adapters.py
37 passed in 0.70s
exit code: 0
```

无跳过项。新增契约测试覆盖：

- 四项规则均存在、数量为 4、`SQL_CONTRACT` 在 `SQL_SYSTEM` 中只出现一次；
- `generate` 与 `repair` 发送的 system 消息完全相同且等于 `SQL_SYSTEM`，两条路径都包含四项契约；用户提示中不重复塞入契约文本，修复提示额外包含上一次 SQL 与失败代码；
- 契约文本不含 `sql-N` / `mixed-N` 题号，也不含归档数值（如 `1480000`、`1.166666`、`1.375` 等）。

## 6. 问题、风险与后续接手

- 未核实项：真实模型是否遵循新契约、是否降低 032 开发集错例、CI 结果；本轮断网，未调用模型、未查 GitHub Actions。
- 风险：提示约束属于软约束，模型仍可能违反；本轮未增加 SQL 结果后校验或评分器改动，因此不能替代结果层约束。
- 后续接手顺序：先读 `model.py:23-38` 的共享契约与 `model.py:319-362` 的生成/修复调用链，再读 `tests/unit/test_sql_prompt_contract.py` 复现离线契约断言；如需验证效果，应在具备模型服务时用同一 44 题开发集复跑并单独报告指标，不得沿用 EA-004 的归档数字当作新结果。
- 适合用户以后亲自做的小改动：在 `SQL_CONTRACT_RULES` 中补充一条“别名应使用问题中的业务名称”的通用规则，并先为该规则补契约测试；或增加一个不联网的结果层投影列校验原型（需另立任务卡，避免越界改审阅/评分）。

### 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 提示查重、四项契约补齐、离线契约测试、交接文档 | 本轮 diff：`model.py`、`tests/unit/test_sql_prompt_contract.py`、本文件；测试 17 passed / 37 passed |
| 用户已亲自完成 | 尚未发生代码修改或复核；用户仅确认任务范围与安全约束 | 任务卡约束；无用户代码提交证据 |
| 计划用户以后完成 | 考试后阅读调用链、复现离线测试，并在有模型服务时验证提示效果 | 本文件第 6 节接手顺序 |
