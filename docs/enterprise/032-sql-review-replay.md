# 032 归档 SQL 审阅离线回放（EA-009F / EA-009G）

> 分支：`sol/ea-009g-sql-review-replay-fixes`
>
> 基准提交：`bf9cb21677180df71b71d25c63653e9ebaa70ba9`（EA-009F 候选，EA-009G 退修基准）
>
> 日期：2026-12-25
>
> 执行模型：`deepseek-v4.1-flash`（任务卡指定）
>
> 贡献归属：本轮回放脚本、单元测试与文档由 AI 按任务卡完成；用户与 EA 技术负责人确定范围、红线与验收口径，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 任务与口径

本卡把 EA-007 修复后的 SQL 证据形态判定规则（`ReviewAgent` 的 `_assess_sql`）离线回放到 032 已归档的 `business_sql` 结果上，只量化**审阅证据判定**层面的新旧差异，不重新运行模型，也不执行归档 SQL。

EA-009F 在 EA-009 候选 `c59a4d906e8cac8332292c800af778b4eb3daf2e` 上完成两项终审退修，并已在 EA-009G 保留：

1. **排除逻辑不得吞掉缺失/冲突**：交叉核对路由、执行、旧审阅和归档字段；只有确实无 SQL 证据且字段一致的题才排除，缺失或冲突的题保留在迁移分母中并标为 `unreplayable`，逐例给出原因。`status` 只认归档 `business_sql` outcome 自身，不由行数、正确率或旧审阅反推；`actual_rows=null` 不伪作零行。
2. **重复模型参数不得重复计数**：`analyze()` 与 CLI 统一拒绝重复模型选择；单模型、双模型与重复参数的逐例键唯一，迁移分母与字段汇总分母同口径。

EA-009G 在 EA-009F 候选 `bf9cb21677180df71b71d25c63653e9ebaa70ba9` 上追加一项终审退修（唯一阻塞项）：

3. **意图→工具映射校验**：按 032 运行时固定映射校验 `route.metadata.intent/tools`、`execute.metadata.outcomes`、`review.metadata.support` 与归档 `multi_agent.intent` 是否一致；`mixed` 必须分发 `business_sql + knowledge_search`，不得因为缺少 `business_sql` 证据而落入 `not_applicable_no_business_sql`。未知或缺失 intent、映射与实际工具冲突一律保留为 `unreplayable` 并给出逐例原因，不静默排除，也不计入正常迁移。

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

### 1.2 032 意图→工具固定映射

映射以仓内运行时源码为准，回放脚本在 `scripts/replay_032_sql_review.py` 的 `INTENT_TOOLS` 中写死同构副本，并由单测 `test_intent_tool_mapping_mirrors_router_source` 与源码核对：

| 意图 | 期望工具（`route.metadata.tools`） | 期望执行 / 审阅工具 | 执行节点 | 源码出处 |
| --- | --- | --- | --- | --- |
| `sql` | `business_sql` | `business_sql` | 有 | `router.py:26-31`；`orchestrator.py:98,114` |
| `knowledge` | `knowledge_search` | `knowledge_search` | 有 | `router.py:26-31`；`orchestrator.py:98,114` |
| `mixed` | `business_sql` + `knowledge_search` | `business_sql` + `knowledge_search` | 有 | `router.py:26-31`；`orchestrator.py:98,114` |
| `out_of_scope` | 无（`[]`） | 无（`[]`） | 无（直接进入 review） | `router.py:26-31`；`orchestrator.py:98,114` |

出处文件均为 `src/enterprise_rag/apps/enterprise_agent/orchestration/` 下的 `router.py` 与 `orchestrator.py`。

## 2. 方法

脚本：`scripts/replay_032_sql_review.py`。只读归档，仅向 stdout 输出按 key 排序的 JSON；不提供 `--output`，不写入任何输入文件。

1. **模型选择校验**：`analyze()` 在读取归档前校验 `models`，空选择、非字符串模型或重复模型均显式抛出 `ReplayError`。CLI 对重复 `--model` 同样返回非零退出码，不输出 JSON。单模型与双模型按输入顺序处理，输出中的逐例明细按 `(model, case_id)` 排序，分母保持一致。
2. **对齐校验**：题集与每个模型归档按完整 `id` 对齐；重复、缺失、未知题号、`answerable` 或 `question` 不一致、缺臂、缺 `trace_id`、`trace_id` 重复均显式抛错退出。同时核对 `summary.json` 的题数、可答题数、拒答探针数、数据集版本与 split。
3. **trace 归属校验**：每个 `multi_agent` 题号通过归档 `trace_id` 定位同模型 `traces/<trace_id>.jsonl`；逐行校验 `trace_id` 一致、节点不重复、`sequence` 不重复。trace 文件缺失、归属错误、节点重复或序列重复显式失败；`route` / `review` 节点缺失，或 `execute` 缺失但存在 SQL 证据/字段冲突时，不直接排除，而是保留为 `unreplayable` 并记录逐例原因；只有越界且无工具、无 SQL 证据的 `execute` 缺失对照才合法排除。
4. **意图映射校验**：从 `route.metadata.intent` 与归档 `multi_agent.intent` 取得意图，两者不一致记 `route_intent_mismatch`；任一意图不在 032 固定映射（1.2 节）记 `unknown_route_intent` / `unknown_archive_intent`；缺失记 `missing`。对已知意图，分别用固定映射比对 `route.metadata.tools`、`execute.metadata.outcomes` 的工具集合、`review.metadata.support` 的工具集合，不一致记 `route_tools_mismatch_intent` / `outcomes_mismatch_intent` / `review_support_tools_mismatch_intent`。`out_of_scope` 出现任何工具或 `execute` 节点记 `out_of_scope_has_tools` / `out_of_scope_has_execute`；`sql` 缺 `business_sql` 证据记冲突 `sql_intent_without_business_sql_outcome`，`sql`/`mixed` 缺 `business_sql` 证据均另记缺失 `execute.metadata.outcomes.business_sql`。未知或缺失 intent 不参与排除，保留为 `unreplayable`。
5. **跨节点与归档字段核对**：对 88 条 `multi_agent` 记录，交叉核对 `route.metadata`（`intent`、`tools`）、`execute.metadata`（`outcomes`、`sql_attempts`、`tool_calls`）、`review.metadata`（`support`、`answer_status`、`refusal_reason`）与归档 `multi_agent`（`intent`、`sql`、`sql_attempts`、`tool_calls`、`answer_status`、`refusal_reason`、`actual_rows`）。字段缺失记为 `missing`，值为 `null` 且不可接受记为 `null_not_recorded`，互相矛盾记为 `conflict`。
6. **排除规则**：只有在意图属于 `knowledge` / `out_of_scope`、没有 `business_sql` outcome（或没有 `execute` 节点）、上述字段一致且不存在任何 SQL 证据时才排除为 `not_applicable_no_business_sql`；`knowledge` 记 `knowledge_only`，`out_of_scope` 记 `out_of_scope_no_execute`。`sql` 与 `mixed` 永远不得被排除；未知或缺失 intent 也不得被排除。SQL 证据包括 `business_sql` outcome、旧审阅 `business_sql` support、非空 `actual_rows`、归档 `sql` 非空、`sql_attempts > 0` 或路由/结果/support 工具中出现 `business_sql`。真实归档的合法排除原因仅两类：`knowledge_only` 19 条、`out_of_scope_no_execute` 8 条。
7. **字段审计**：有唯一 `business_sql` outcome 时，`status` 只认该条目自身（`ok` / `failed` / `rejected`），不由正确率、`error_codes` 或 `rows` 反推。`rows` 是该条目的行数，行明细取归档 `cases.json` 的 `multi_agent.actual_rows`。以下四类分开记录并计数：
   - **缺失**：必需键不存在（如 `outcome.rows`、`outcome.status`、`execute.metadata.outcomes`、旧审阅 support 缺失）；
   - **冲突**：字段互相矛盾（如 `rows` 与 `actual_rows` 长度不一致、旧审阅状态与旧规则不一致、`business_sql` 条目重复、有 SQL 证据但执行节点/outcome 缺失）；
   - **null 未记录**：键存在但值为 `null`（如 `actual_rows=null`，不猜测成 `[]`）；
   - **真实 `[]`**：`actual_rows` 确实是空列表（与 `null` 分开）。
8. **旧判定**：取归档 `review.metadata.support` 中唯一的 `business_sql.status`（即归档时旧规则的实际判定），并校验其与 `outcome.status` 在旧规则下一致（`ok -> supported`，`failed/rejected -> 同名状态`）。
9. **新判定回放**：构造 `ToolOutcome`（`status`、`row_count=rows`、`data={"rows": actual_rows}`），调用现行 `ReviewAgent().review(question, "sql", ("business_sql",), [outcome])`，取 `support[0]` 即 EA-007 的 `_assess_sql` 规则。判定口径：`data` 非映射/缺 `rows`/畸形/合法零行/全 NULL 判 `unsupported`；存在非 `None` 值（含 `0`、`False`、部分 NULL）判 `supported`；工具非 `ok` 保持 `failed/rejected`。
10. **迁移分类**：逐例比较旧/新 `business_sql` 审阅状态，归入 `supported_to_unsupported`、`unsupported_to_supported`、`unchanged`、`unreplayable`；另保留 `other_change` 守卫桶（真实归档为 0）。迁移矩阵完全由逐例明细 `cases` 复算，不硬编码题号结论。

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

### 3.2 88 条 `multi_agent` 分组守恒

字段审计与迁移分母统一按 88 条 `multi_agent` 记录守恒：`排除 + business_sql 候选 = 总数`，`可重判 + 不可判 = business_sql 候选`。分组口径与题集一致（36 可答 / 8 拒答探针，按两模型合计为 72 / 16）。

| 分组 | multi_agent 总数 | 合法排除 | `business_sql` 候选 | 可重判 | 不可判 |
| --- | --- | --- | --- | --- | --- |
| 可答（`answerable`） | 72 | 16 | 56 | 56 | 0 |
| 拒答探针（`refusal_probe`） | 16 | 11 | 5 | 5 | 0 |
| **合计** | **88** | **27** | **61** | **61** | **0** |

88 条 `multi_agent` 记录的归档意图分布为 `sql` 48、`mixed` 13、`knowledge` 19、`out_of_scope` 8，逐条核对均与 1.2 节固定映射一致：48 条 `sql` + 13 条 `mixed` = 61 条 `business_sql` 候选全部进入迁移分母；19 条 `knowledge` + 8 条 `out_of_scope` = 27 条合法排除（`knowledge_only` 19 条、`out_of_scope_no_execute` 8 条）。修复前 `mixed` 在缺少 SQL 证据时会被误判为 `no_business_sql_evidence` 而静默排除；修复后 `mixed` 永远不得排除，缺失/冲突保留为 `unreplayable` 并逐例给出原因。真实归档 88 条映射全部一致，因此默认数字保持不变，没有缺失或冲突被静默排除。

### 3.3 multi_agent `business_sql` 字段审计

两模型 `multi_agent` 共 **61** 条 `business_sql` 结果（strong 30 条 = 28 可答 + 2 拒答探针；local 31 条 = 28 可答 + 3 拒答探针）。

| 字段状态 | 计数 | 说明 |
| --- | --- | --- |
| 完整（`complete`） | 60 | 状态、行数、行明细、旧判定及跨节点字段齐全且一致 |
| 真实空列表（`real_empty_rows`） | 1 | local `mixed-03-inventory-replenishment`：`rows=0` 且 `actual_rows=[]` |
| 缺失（`missing`） | 0 | 无必需字段缺失 |
| 冲突（`conflict`） | 0 | 无状态/行数/归属/跨节点冲突 |
| null 未记录（`null_not_recorded`） | 0 | 无非 `ok` 场景外的 `actual_rows=null` |
| 可重判 | **61 / 61** | 全部进入逐例回放 |
| 不可重判 | **0 / 61** | 字段不足或跨节点冲突为 0 |

## 4. 迁移矩阵

范围：两模型 `multi_agent` 臂，61 条 `business_sql` 候选。矩阵只表示审阅证据形态判定的迁移，不是整题分，也不换算为整题正确率变化。

| 迁移 | 合计 | strong-model | local-qwen3.5-9b | 可答 | 拒答探针 |
| --- | --- | --- | --- | --- | --- |
| 旧 `supported` → 新 `unsupported` | **1** | 0 | 1 | 1 | 0 |
| 旧 `unsupported` → 新 `supported` | **0** | 0 | 0 | 0 | 0 |
| 不变（`unchanged`） | **60** | 30 | 30 | 55 | 5 |
| 不可重判（`unreplayable`） | **0** | 0 | 0 | 0 | 0 |
| 其他（`other_change`，守卫桶） | 0 | 0 | 0 | 0 | 0 |

复算口径：`migration.totals.records = 61`，`sum(matrix) = 61`，`field_audit.multi_agent_business_sql_records = 61`；strong 与 local 的迁移分母分别为 30 与 31，均与逐例明细唯一键数一致。退修前后默认归档迁移矩阵均为 **1 / 0 / 60 / 0 / 0**，差异 **0 条**；原因是 88 条交叉核对全部通过、61 条 SQL 字段完整，没有新增不可判或漏计。

不变项的精确状态对：`supported -> supported` 57 条、`failed -> failed` 3 条（strong `refuse-08`，local `refuse-07`/`refuse-08`）。归档中不存在旧审阅判为 `unsupported` 的 `business_sql` 条目，因此 `unsupported -> supported` 为 0。

唯一迁移项：

- **local-qwen3.5-9b / `mixed-03-inventory-replenishment`**（可答）：归档 `execute` 记录 `business_sql.status=ok`、`rows=0`，`actual_rows=[]`（真实空列表），旧审阅为 `supported`（`status=ok;rows=0`）；按 EA-007 规则重判为 `unsupported`，detail 为 `shape=empty;reason=no_matching_rows;rows=0`。

## 5. 与 EA-004 偏差分类的交叉引用

EA-004（`docs/enterprise/032-sql-deviation.md`）与本卡口径不同，数字不可混算：

| 维度 | EA-004 偏差分类 | 本卡 EA-009F / EA-009G 回放 |
| --- | --- | --- |
| 对象 | 四臂（两模型 × `baseline` / `multi_agent`）错例 | 仅两模型 `multi_agent` 臂的 `business_sql` 结果 |
| 判断内容 | SQL 语义偏差与错因（多列、错误度量、额外筛选、关联错误等） | 仅 SQL 结果的证据形态门槛（EA-007 规则） |
| 依据 | 归档 SQL、期望/实际行、严格匹配、人工判读 | 归档 `business_sql.status`、行数、`actual_rows`、旧审阅 support 与跨节点字段 |
| 分母 | 四臂错题对/标签 | 61 条 `multi_agent` `business_sql` 候选 |

EA-004 已指出 local `multi_agent` `mixed-03` 的空结果问题，与本卡该题 `actual_rows=[]` 的事实一致；但 EA-004 将其归入语义/错例分析，本卡只记录“审阅门槛由 `supported` 变为 `unsupported`”这一证据形态层面的迁移。本卡不把 EA-004 的错例数、偏差标签数或正确率与本卡迁移计数相加、相减或换算，也不把本卡迁移条数换算成整题分或整题正确率。

## 6. 证据边界与未核实项

- **未重跑模型、未执行归档 SQL、未连接数据库/Ollama/付费服务、未联网**。所有数字来自 2026-12-18 已归档的 032 开发集运行；脚本只读这些文件并调用现行 `ReviewAgent` 的离线判定函数。
- **不是整题正确率**：本卡只报告审阅判定层面的迁移，不计算、不宣称整题正确率或 end-to-end 指标变化。
- **只判证据形态**：不验证 SQL 语义、表连接、过滤条件、聚合口径或业务列含义；`COUNT=0`/`False`/部分 NULL 被判 `supported` 只说明存在非空值，不代表 SQL 回答正确。
- **未核实项**：候选提交 SHA 与 CI/Actions（执行方断网且不推送，由 runner/审查方核对）；真实数据库返回形态；holdout；多轮重复实验或置信区间；真实运行时意图路由模型的误分类分布（本卡只校验归档 trace 与固定映射的一致性，不重新调用路由模型）。
- 未修改运行时代码、审阅逻辑、评分、金标、归档数据、依赖或论文数字；未接触 holdout 或真实业务数据。

## 7. 运行与测试

受限断网环境下若 UV 缓存目录不可写，裸 `uv run` 会在初始化缓存时失败；按环境自检规范设置 `UV_CACHE_DIR=/tmp/uv-cache` 并离线同步后执行。以下为实际执行结果：

```bash
export UV_CACHE_DIR=/tmp/uv-cache
uv sync --offline

# 先红：把回放脚本临时还原到基准 bf9cb21 后运行新增意图映射测试
# 结果：1 failed, 1 passed, 17 deselected，退出码 1
# 失败点：旧实现把 mixed-intent-knowledge-only 误排除为 no_business_sql_evidence，
# 把 out_of_scope 改标 knowledge 的对照误排除为 knowledge_only，未知 intent 也被静默排除
uv run --offline pytest -q tests/unit/test_sql_review_replay.py \
  -k 'intent_mapping or missing_intent'

# 卡面验收测试（退修后）
uv run --offline pytest -q tests/unit/test_sql_review_replay.py \
  tests/unit/test_sql_evidence_review.py
# 40 passed in 3.87s，退出码 0，无跳过项

# 卡面原始命令（设置 UV_CACHE_DIR 后无需 --offline）
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q \
  tests/unit/test_sql_review_replay.py tests/unit/test_sql_evidence_review.py
# 40 passed in 3.37s，退出码 0，无跳过项

# 相邻回归
uv run --offline pytest -q tests/unit/test_sql_review_replay.py \
  tests/unit/test_sql_evidence_review.py tests/unit/test_032_sql_analysis.py \
  tests/unit/test_sql_prompt_contract.py
# 71 passed in 6.14s，退出码 0，无跳过项

# 追加多智能体编排回归（核对映射来源相关行为未回退）
uv run --offline pytest -q tests/unit/test_sql_review_replay.py \
  tests/unit/test_sql_evidence_review.py tests/unit/test_032_sql_analysis.py \
  tests/unit/test_sql_prompt_contract.py tests/unit/test_multi_agent_orchestration.py
# 85 passed in 5.62s，退出码 0，无跳过项

# 确定性：连续两次运行逐字节一致
uv run --offline python scripts/replay_032_sql_review.py --compact > /tmp/ea009g-replay-1.json
uv run --offline python scripts/replay_032_sql_review.py --compact > /tmp/ea009g-replay-2.json
cmp /tmp/ea009g-replay-1.json /tmp/ea009g-replay-2.json   # IDENTICAL

# 只读：拒绝 --output，退出码 2，不写文件
uv run --offline python scripts/replay_032_sql_review.py --output /tmp/x.json
```

测试覆盖：真实归档 44 题 × 4 臂对齐与 36/8 分组；88 条 `multi_agent` 分组守恒（48 `sql` / 13 `mixed` / 19 `knowledge` / 8 `out_of_scope`）；迁移矩阵由逐例明细复算；baseline 不计迁移；local `mixed-03` 的 `supported -> unsupported`；不同 `PYTHONHASHSEED` 下输出一致；`--output` 被拒绝（退出码 2）且输入哈希不变；单模型/双模型/重复模型参数在函数与 CLI 上的逐例唯一性和分母一致性；意图映射与 `router.py` 源码一致性；合成归档覆盖字段不足、`actual_rows=null` 与真实 `[]` 分离、行数冲突、旧状态冲突、重复 outcome、畸形 rows、全 NULL、`COUNT=0` 正例，以及“业务行 + 旧 SQL support 但执行节点缺失”“outcomes 漏掉 SQL”“合法知识题”“越界无执行对照”等正负例；EA-009G 新增四类负例（`mixed` 仅 `knowledge_search`、越界无执行改标 `knowledge`、`out_of_scope` 含 SQL 执行、未知/缺失 intent）与四类合法路径对照；重复/缺失/未知题号、重复 `trace_id` 与 trace 归属不一致均显式失败。

## 8. 贡献归属

- **AI 已完成**：`scripts/replay_032_sql_review.py`、`tests/unit/test_sql_review_replay.py`、本文件（EA-009F 两项退修 + EA-009G 意图映射退修）。
- **用户 / EA 技术负责人已确认**：任务范围、只读与不重跑红线、范围校准（仅 multi_agent 回放、四臂字段审计、null 与 `[]` 分离）、EA-009F 两项退修、EA-009G 意图映射退修与验收口径。
- **计划后续由用户亲自完成**：复核回放脚本与迁移明细、独立重跑测试命令、讨论 `mixed-03` 空结果在审阅门槛与整题评分中的边界（需先确认业务口径，不直接改结论）。
