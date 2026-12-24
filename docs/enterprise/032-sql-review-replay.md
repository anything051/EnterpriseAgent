# 032 归档 SQL 审阅离线回放（EA-009）

> 分支：`sol/ea-009-sql-review-replay`
>
> 基准提交：`14c0f6e7ac4ad91b84fee3aabe8d2d57ddf74c6d`（EA-008F 候选）
>
> 日期：2026-12-25
>
> 执行模型：`deepseek-v4.1-flash`（任务卡指定）
>
> 贡献归属：本轮回放脚本、单元测试与文档由 AI 按任务卡完成；用户与 EA 技术负责人确定范围、红线与验收口径，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 任务与口径

本卡把 EA-007 修复后的 SQL 证据形态判定规则（`ReviewAgent` 的 `_assess_sql`）离线回放到 032 已归档的 `business_sql` 结果上，只量化**审阅证据判定**层面的新旧差异，不重新运行模型，也不执行归档 SQL。

范围按 EA 技术负责人 2026-12-25 终审信校准：

- 四臂（两模型 × `baseline` / `multi_agent`）按 44 题做字段审计，36 可答 / 8 拒答探针分开。
- 真实判定回放只覆盖两模型 `multi_agent` 臂；`baseline` 没有 `route -> execute -> review` 审阅链，不计入迁移矩阵，单列说明。
- 只读 `data/enterprise_agent/evaluation/032/cases.json`、`docs/evaluation_runs/enterprise/032-multi-agent/{strong-model,local-qwen3.5-9b}/{cases.json,summary.json}`，以及同模型 `traces/` 中与归档 `trace_id` 精确匹配的执行记录。

### 1.1 数据源

| 文件 | SHA-256 |
| --- | --- |
| `data/enterprise_agent/evaluation/032/cases.json` | `218ccf6bab64021cb6f5e3e95711c2891208427bfc1466dc172befe5d01c550b` |
| `strong-model/cases.json` | `9ee42dbd25550e21a9d27d191c9b2a448b3b5d2a311d2fb70317c8cb40009f6c` |
| `strong-model/summary.json` | `19fdfb4b35f2b169986e75dc6fa1649ea50b0b087de019f8104bc47301ee19a8` |
| `local-qwen3.5-9b/cases.json` | `d2f50fd6b5945311d9876005b301869e36db62d30ecbae8cbb569fa6980da381` |
| `local-qwen3.5-9b/summary.json` | `584f6155a5115e5d13a51b2243dd96b41a9c0a6ccdda1faf6afb22823006dfe0` |

归档为 2026-12-18 的单轮 44 题开发集运行：`strong-model` = `openai/deepseek-chat`，`local-qwen3.5-9b` = `ollama/qwen3.5:9b`，`dataset_version=enterprise-multi-agent-v032`，`split=development`。脚本输出还包含 88 个 trace 文件的逐个 SHA-256。

## 2. 方法

脚本：`scripts/replay_032_sql_review.py`。只读归档，仅向 stdout 输出按 key 排序的 JSON；不提供 `--output`，不写入任何输入文件。

1. **对齐校验**：题集与每个模型归档按完整 `id` 对齐；重复、缺失、未知题号、`answerable` 或 `question` 不一致、缺臂、缺 `trace_id`、`trace_id` 重复均显式抛错退出。同时核对 `summary.json` 的题数、可答题数、拒答探针数、数据集版本与 split。
2. **trace 归属校验**：每个 `multi_agent` 题号通过归档 `trace_id` 定位同模型 `traces/<trace_id>.jsonl`；逐行校验 `trace_id` 一致、节点不重复、`sequence` 不重复，节点缺失或重复同样显式失败。
3. **字段审计**：从 `execute.metadata.outcomes` 取 `business_sql` 条目，要求唯一；`status` 只认该条目自身（`ok` / `failed` / `rejected`），不由正确率、`error_codes` 或 `rows` 反推。`rows` 是该条目的行数，行明细取归档 `cases.json` 的 `multi_agent.actual_rows`。以下四类分开记录并计数：
   - **缺失**：必需键不存在（如 `outcome.rows`、`outcome.status`、`execute.metadata.outcomes`、旧审阅 support 缺失）；
   - **冲突**：字段互相矛盾（如 `rows` 与 `actual_rows` 长度不一致、旧审阅状态与旧规则不一致、`business_sql` 条目重复）；
   - **null 未记录**：键存在但值为 `null`（如 `actual_rows=null`，不猜测成 `[]`）；
   - **真实 `[]`**：`actual_rows` 确实是空列表（与 `null` 分开）。
4. **旧判定**：取归档 `review.metadata.support` 中唯一的 `business_sql.status`（即归档时旧规则的实际判定），并校验其与 `outcome.status` 在旧规则下一致（`ok -> supported`，`failed/rejected -> 同名状态`）。
5. **新判定回放**：构造 `ToolOutcome`（`status`、`row_count=rows`、`data={"rows": actual_rows}`），调用现行 `ReviewAgent().review(question, "sql", ("business_sql",), [outcome])`，取 `support[0]` 即 EA-007 的 `_assess_sql` 规则。判定口径：`data` 非映射/缺 `rows`/畸形/合法零行/全 NULL 判 `unsupported`；存在非 `None` 值（含 `0`、`False`、部分 NULL）判 `supported`；工具非 `ok` 保持 `failed/rejected`。
6. **迁移分类**：逐例比较旧/新 `business_sql` 审阅状态，归入 `supported_to_unsupported`、`unsupported_to_supported`、`unchanged`、`unreplayable`；另保留 `other_change` 守卫桶（真实归档为 0）。迁移矩阵完全由逐例明细 `cases` 复算，不硬编码题号结论。

## 3. 字段审计

### 3.1 四臂对齐

44 题 × 4 臂 = **176** 条记录（144 可答 + 32 拒答探针）。四臂均完成题号对齐：每模型 `baseline` 44 条、`multi_agent` 44 条；`multi_agent` 44 条均链接到唯一同模型 trace，`baseline` 无 trace、无审阅链。

| 模型 / 臂 | 记录数 | `actual_rows` 非空列表 | `actual_rows=[]` | `actual_rows=null` | 缺失/其他 | 审阅链 |
| --- | --- | --- | --- | --- | --- | --- |
| strong-model / baseline | 44 | 29 | 1 | 14 | 0 | 无（不计迁移） |
| strong-model / multi_agent | 44 | 29 | 0 | 15 | 0 | 有 |
| local-qwen3.5-9b / baseline | 44 | 30 | 0 | 14 | 0 | 无（不计迁移） |
| local-qwen3.5-9b / multi_agent | 44 | 28 | 1 | 15 | 0 | 有 |

`baseline` 共 88 条记录，全部标为 `not_applicable_no_review_chain`，回放数 0，不进入迁移矩阵。

### 3.2 multi_agent `business_sql` 字段审计

两模型 `multi_agent` 共 **61** 条 `business_sql` 结果（strong 30 条 = 28 可答 + 2 拒答探针；local 31 条 = 28 可答 + 3 拒答探针）。其余 27 条 `multi_agent` 记录未调用 `business_sql`（knowledge / out_of_scope 等），单列 `not_applicable_no_business_sql`。

| 字段状态 | 计数 | 说明 |
| --- | --- | --- |
| 完整（`complete`） | 60 | 状态、行数、行明细、旧判定齐全且一致 |
| 真实空列表（`real_empty_rows`） | 1 | local `mixed-03-inventory-replenishment`：`rows=0` 且 `actual_rows=[]` |
| 缺失（`missing`） | 0 | 无必需字段缺失 |
| 冲突（`conflict`） | 0 | 无状态/行数/归属冲突 |
| null 未记录（`null_not_recorded`） | 0 | 无非 `ok` 场景外的 `actual_rows=null` |
| 可重判 | **61 / 61** | 全部进入逐例回放 |
| 不可重判 | **0 / 61** | 字段不足为 0 |

## 4. 迁移矩阵

范围：两模型 `multi_agent` 臂，61 条 `business_sql` 结果。矩阵只表示审阅证据形态判定的迁移，不是整题分，也不换算为整题正确率变化。

| 迁移 | 合计 | strong-model | local-qwen3.5-9b | 可答 | 拒答探针 |
| --- | --- | --- | --- | --- | --- |
| 旧 `supported` → 新 `unsupported` | **1** | 0 | 1 | 1 | 0 |
| 旧 `unsupported` → 新 `supported` | **0** | 0 | 0 | 0 | 0 |
| 不变（`unchanged`） | **60** | 30 | 30 | 55 | 5 |
| 不可重判（`unreplayable`） | **0** | 0 | 0 | 0 | 0 |
| 其他（`other_change`，守卫桶） | 0 | 0 | 0 | 0 | 0 |

不变项的精确状态对：`supported -> supported` 57 条、`failed -> failed` 3 条（strong `refuse-08`，local `refuse-07`/`refuse-08`）。归档中不存在旧审阅判为 `unsupported` 的 `business_sql` 条目，因此 `unsupported -> supported` 为 0。

唯一迁移项：

- **local-qwen3.5-9b / `mixed-03-inventory-replenishment`**（可答）：归档 `execute` 记录 `business_sql.status=ok`、`rows=0`，`actual_rows=[]`（真实空列表），旧审阅为 `supported`（`status=ok;rows=0`）；按 EA-007 规则重判为 `unsupported`，detail 为 `shape=empty;reason=no_matching_rows;rows=0`。

## 5. 与 EA-004 偏差分类的交叉引用

EA-004（`docs/enterprise/032-sql-deviation.md`）与本卡口径不同，数字不可混算：

| 维度 | EA-004 偏差分类 | 本卡 EA-009 回放 |
| --- | --- | --- |
| 对象 | 四臂（两模型 × `baseline` / `multi_agent`）错例 | 仅两模型 `multi_agent` 臂的 `business_sql` 结果 |
| 判断内容 | SQL 语义偏差与错因（多列、错误度量、额外筛选、关联错误等） | 仅 SQL 结果的证据形态门槛（EA-007 规则） |
| 依据 | 归档 SQL、期望/实际行、严格匹配、人工判读 | 归档 `business_sql.status`、行数、`actual_rows` 与旧审阅 support |
| 分母 | 四臂错题对/标签 | 61 条 `multi_agent` `business_sql` 结果 |

EA-004 已指出 local `multi_agent` `mixed-03` 的空结果问题，与本卡该题 `actual_rows=[]` 的事实一致；但 EA-004 将其归入语义/错例分析，本卡只记录“审阅门槛由 `supported` 变为 `unsupported`”这一证据形态层面的迁移。本卡不把 EA-004 的错例数、偏差标签数或正确率与本卡迁移计数相加、相减或换算。

## 6. 证据边界与未核实项

- **未重跑模型、未执行归档 SQL、未连接数据库/Ollama/付费服务、未联网**。所有数字来自 2026-12-18 已归档的 032 开发集运行；脚本只读这些文件并调用现行 `ReviewAgent` 的离线判定函数。
- **不是整题正确率**：本卡只报告审阅判定层面的迁移，不计算、不宣称整题正确率或 end-to-end 指标变化。
- **只判证据形态**：不验证 SQL 语义、表连接、过滤条件、聚合口径或业务列含义；`COUNT=0`/`False`/部分 NULL 被判 `supported` 只说明存在非空值，不代表 SQL 回答正确。
- **未核实项**：候选提交 SHA 与 CI/Actions（执行方断网且不推送，由 runner/审查方核对）；真实数据库返回形态；holdout；多轮重复实验或置信区间。
- 未修改运行时代码、审阅逻辑、评分、金标、归档数据、依赖或论文数字；未接触 holdout 或真实业务数据。

## 7. 运行与测试

受限沙盒下裸 `uv run` 会因 `~/.cache/uv` 不可写而在启动前失败（退出码 2）；按环境自检规范设置 `UV_CACHE_DIR=/tmp/uv-cache` 后执行。以下为实际执行结果：

```bash
export UV_CACHE_DIR=/tmp/uv-cache
uv sync --offline

# 卡面验收测试
uv run pytest -q tests/unit/test_sql_review_replay.py tests/unit/test_sql_evidence_review.py
# 34 passed in 1.72s，退出码 0，无跳过项

# 确定性：连续两次运行逐字节一致
uv run --offline python scripts/replay_032_sql_review.py --compact > /tmp/032-replay-1.json
uv run --offline python scripts/replay_032_sql_review.py --compact > /tmp/032-replay-2.json
cmp /tmp/032-replay-1.json /tmp/032-replay-2.json   # identical

# 相邻回归
uv run --offline pytest -q tests/unit/test_sql_review_replay.py tests/unit/test_sql_evidence_review.py \
  tests/unit/test_032_sql_analysis.py tests/unit/test_sql_prompt_contract.py
# 65 passed in 4.18s，退出码 0
```

测试覆盖：真实归档 44 题×4 臂对齐与 36/8 分组；迁移矩阵由逐例明细复算；baseline 不计迁移；local `mixed-03` 的 `supported -> unsupported`；不同 `PYTHONHASHSEED` 下输出一致；`--output` 被拒绝（退出码 2）且输入哈希不变；合成归档覆盖字段不足、`actual_rows=null` 与真实 `[]` 分离、行数冲突、旧状态冲突、重复 outcome、畸形 rows、全 NULL、`COUNT=0` 正例；重复/缺失/未知题号、重复 `trace_id` 与 trace 归属不一致均显式失败。

## 8. 贡献归属

- **AI 已完成**：`scripts/replay_032_sql_review.py`、`tests/unit/test_sql_review_replay.py`、本文件。
- **用户 / EA 技术负责人已确认**：任务范围、只读与不重跑红线、范围校准（仅 multi_agent 回放、四臂字段审计、null 与 `[]` 分离）、验收口径。
- **计划后续由用户亲自完成**：复核回放脚本与迁移明细、独立重跑测试命令、讨论 `mixed-03` 空结果在审阅门槛与整题评分中的边界（需先确认业务口径，不直接改结论）。
