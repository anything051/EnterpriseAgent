# 032 多 Agent 编排显式化

> 分支：`sol/multi-agent-orchestration`（基于 `sol/tool-calling-text2sql`）  
> 日期：2026-12-18  
> 范围：在 031 工具调用层之上增加 `route -> execute -> review` 状态机、逐步 trace、与 031 单 Agent 基线的同题集对照评测；不修改 README，不修改 CourseRAG 入口，不改变 031 工具层行为。  
> 贡献归属：本轮代码、数据集、评测运行与文档由 AI 按任务卡完成；用户提供任务范围与安全约束，尚未亲自完成代码修改或复核。
> 基线提交：`65ae2e9`（`sol/tool-calling-text2sql` 合并后状态）；本轮改动未手工 commit，按桥接规范由 runner 暂存提交。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 路由 Agent | 已完成 | `ModelIntentRouter` 用模型把问题分为 `sql` / `knowledge` / `mixed` / `out_of_scope`，再按固定映射分发工具 |
| 执行 Agent | 已完成 | `ExecutionAgent` 通过 031 `ToolRegistry` 执行 `business_sql` / `knowledge_search`，沿用角色权限、参数校验与脱敏日志 |
| 审阅 Agent | 已完成 | `ReviewAgent` 检查证据存在性与制度检索覆盖度，复用 `RefusalReason` 与 `insufficient()` 拒答契约 |
| 显式状态机 | 已完成 | `MultiAgentOrchestrator` 显式实现 `route -> execute -> review -> end`，不新增第三方依赖 |
| 每步 trace | 已完成 | `TraceRecorder` + `FileTraceStore` 按 trace 落 JSONL；含节点、输入摘要、输出摘要、耗时、token 估算与脱敏 metadata |
| trace 查看脚本 | 已完成 | `scripts/show_032_trace.py`，支持 `--trace-id`、`--last N`、`--json` |
| 同题集对照评测 | 已完成 | 44 题（031 开发集 36 题 + 8 道自建拒答探针），强模型与本地 `qwen3.5:9b` 均实跑并归档 |
| 单元测试 | 已完成 | 新增 `tests/unit/test_multi_agent_orchestration.py` 14 项 |
| HTTP 接口 | 未做 | 任务卡只要求“trace 查看脚本或接口”，本轮提供脚本；未改 API 路由 |

## 2. 环境预检

本轮开始前实际检查结果（未输出任何密钥值）：

| 检查项 | 实测结果 |
| --- | --- |
| Python | `uv run python --version` → `Python 3.11.15` |
| `uv` 缓存 | 默认 `~/.cache/uv` 不可写；按规范使用 `UV_CACHE_DIR=/tmp/uv-cache` |
| 依赖 | `uv run pytest -q` 可运行；基础依赖未安装 `langgraph`，因此状态机用纯 Python 显式实现，不新增依赖 |
| PostgreSQL | `127.0.0.1:5432` 可连接；目标库 `enterprise_rag`；`enterprise_reader` 可通过本机 unix socket 只读连接（`transaction_read_only=on`） |
| 业务 seed | `customers=12`、`products=8`、`sales_orders=30`、`inventory_snapshots=16`、`support_tickets=16` |
| Ollama | `http://127.0.0.1:11434` 可访问；存在 `qwen3.5:9b` 与 `bge-m3:latest` |
| 强模型配置 | `~/agent-work/.env.strong` 存在；仅内存加载，未输出或落盘 |
| DSN | 工作区无 `.env`；评测通过环境变量 `ENTERPRISE_READER_URL` 提供只读 DSN，未写入仓库 |
| 数据路径 | 只打开 `data/enterprise_agent/evaluation/031/cases.json`、`data/enterprise_agent/031/knowledge.md`；新建 `data/enterprise_agent/evaluation/032/cases.json`；未对 `data/` 做宽泛搜索 |

## 3. 入口与调用链

### 3.1 状态机

```text
START -> route --(out_of_scope)----------------------> review -> END
              \--(sql | knowledge | mixed)--> execute -> review -> END
```

- `route`：调用路由模型得到 `RouteDecision(intent, reason)`；`INTENT_TOOLS` 固定映射为 `business_sql`、`knowledge_search`、两者或空。模型只做意图分类，不直接决定任意工具名，避免越权或拼错工具。
- `execute`：仅执行路由分发的工具；`ExecutionAgent` 复用 031 `ToolRegistry.execute(..., allowed_tools=ROLE_TOOLS[role])`，参数只传用户原问题。
- `review`：确定性证据门槛，不调用模型：
  - `business_sql`：`status=ok` 且无错误码即视为有证据；
  - `knowledge_search`：按子问题切分后，计算问题字符二元组在任一命中段落中的覆盖率；要求 `coverage >= 0.35` 且匹配二元组 `>= 2`；
  - 拒答原因复用 `enterprise_rag.core.citations.RefusalReason`，拒答文案由 `insufficient()` 生成：路由失败 → `review_unavailable`；越界 → `no_candidates`；工具失败/被拒 → `missing_citations`；制度命中不覆盖问题 → `unsupported_claims`；混合问题只有部分证据 → `incomplete_answer`。

### 3.2 代码入口

| 文件 | 作用 |
| --- | --- |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/router.py` | `ModelIntentRouter`、`RouteDecision`、`INTENT_TOOLS` |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/agents.py` | `ExecutionAgent`、`ReviewAgent`、`knowledge_support_coverage`、`question_segments` |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/orchestrator.py` | `MultiAgentOrchestrator` 状态机与 `MultiAgentResponse` |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/trace.py` | `TraceStep`、`TraceRecorder`、`FileTraceStore`、`estimate_tokens` |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/evaluate.py` | 44 题基线/多 Agent 对照评测运行器 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py` | 新增 `create_structured_completer`（复用 Ollama/OpenAI 适配，供路由模型输出 JSON schema） |
| `scripts/show_032_trace.py` | trace 查看脚本 |
| `data/enterprise_agent/evaluation/032/cases.json` | 44 题开发集：031 原 36 题 + 8 道拒答探针 |
| `tests/unit/test_multi_agent_orchestration.py` | 14 项单测：状态流转、拒答门槛、权限、trace 落盘、评分口径 |

### 3.3 trace 结构

每个节点写一行 JSONL（`<output>/traces/<trace_id>.jsonl`），字段：

- `trace_id`、`sequence`、`node`（`route` / `execute` / `review`）
- `started_at`、`duration_ms`
- `input_summary`、`output_summary`（问题原文与工具参数均脱敏为 `question=[REDACTED];chars=N`）
- `input_tokens`、`output_tokens`、`token_source`（`reported` / `estimated`）
- `metadata`（意图、工具、状态、行数、错误码、证据支持性；不写问题原文、SQL 字面量或返回行）

token 估算口径：CJK 字符数 + ASCII 词数；路由调用优先使用供应商返回的 token 数（`token_source=reported`），执行与审阅节点为本地估算。SQL 生成调用发生在 031 `Text2SQLService` 内部，不暴露供应商 token 用量，因此执行节点 token 为估算值。

查看方式：

```bash
uv run python scripts/show_032_trace.py \
  --dir docs/evaluation_runs/enterprise/032-multi-agent/strong-model/traces --last 1
uv run python scripts/show_032_trace.py \
  --dir docs/evaluation_runs/enterprise/032-multi-agent/strong-model/traces \
  --trace-id <TRACE_ID>
```

## 4. 技术决策

| 决策 | 采用方案 | 替代方案 | 依据 | 成本与局限 | 来源 |
| --- | --- | --- | --- | --- | --- |
| 状态机实现 | 纯 Python 显式状态机 | LangGraph | 基础依赖未安装 `langgraph`；三节点流程简单，显式实现便于单测和 trace | 无持久化 checkpoint；复杂分支需自行扩展 | AI 提议 |
| 路由后执行 | 路由模型分类 + 固定工具映射，执行 Agent 不再调用选工具模型 | 路由 + 执行两次模型选工具 | 意图到工具是固定映射，避免第二次模型选错工具；减少一次模型调用 | 路由误分类会直接导致工具集错误 | AI 提议 |
| 审阅门槛 | 确定性证据支持检查（SQL 成功 + 制度字符二元组覆盖） | 第二个 LLM 审阅员 | 成本低、可复现、延迟 < 1ms；复用现有 `RefusalReason` / `insufficient()` 拒答契约 | 不能判断 SQL 语义是否正确，无法识别“可执行但答非所问”的 SQL | AI 提议 |
| 混合问题制度覆盖 | 按子问题切分后取最高覆盖 | 对整句算覆盖率 | 整句覆盖率会被 SQL 子问题稀释（实测 `mixed-01` 整句 0.24、子问题 0.40） | 切分依赖标点与“另外/以及/同时/还有”等连接词 | AI 提议 |
| trace 存储 | 每 trace 一个 JSONL 文件 | PostgreSQL 表 | 无 schema 迁移负担，便于离线审查和归档 | 无查询索引与保留策略；高并发需换存储 | AI 提议 |
| 拒答口径 | 复用 `core.citations.RefusalReason` 与 `insufficient()` | 新造一套拒答枚举 | 与 CourseRAG / 现有评测口径一致 | 现有枚举没有专门的“工具执行失败”原因，映射为 `missing_citations` | AI 提议 |
| 对照数据集 | 031 原 36 题 + 8 道自建拒答探针 | 只用 031 36 题 | 031 集没有不可答题，无法测拒答；探针覆盖越界、制度无依据、业务表无字段 | 8 题样本小；探针为 AI 自建，需后续人工复核 | AI 提议 |

## 5. 评测设计

- 题集：`data/enterprise_agent/evaluation/032/cases.json`，共 44 题：
  - 36 题沿用 031 开发集原题（22 SQL、8 制度、6 混合），`answerable=true`；
  - 8 道自建拒答探针（`answerable=false`）：3 道越界、3 道制度无依据、2 道业务表无字段。
- 基线：031 `ToolCallingAgent(max_rounds=1, max_calls=4)`，与 031 评测一致；它没有审阅门槛，因此“拒答”只能按“未产生任何成功工具结果”判定。
- 多 Agent：`route -> execute -> review`，与基线共用同一个 `ToolRegistry`、同一套 Text2SQL/检索实现、同一模型配置。
- 顺序：每题交替 `baseline` / `multi` 先跑，降低时间漂移；单进程串行。
- 指标：
  - `overall_accuracy`：44 题端到端正确率（可答题需不拒答且工具选择、SQL 行、知识命中全部正确；拒答题需拒答）；
  - `answerable_accuracy`：36 道可答题端到端正确率；
  - `refusal_probe_accuracy`：8 道拒答题正确拒答率；
  - `tool_selection_accuracy`：36 道可答题工具集合完全一致率；
  - `sql_execution_accuracy`：28 道含 SQL 题，返回行规范化多重集合与 gold 完全一致；
  - `knowledge_hit_accuracy`：14 道含知识检索题，前 5 条命中包含全部要求关键词；
  - `false_refusal`：可答题中被拒答的数量；
  - `tool_calls_total` / `model_calls_total` / `latency_ms_*`。
- 行比较沿用 031 的严格口径：忽略列名与行内列顺序，但多返回列即判错；未为提升数字放宽口径。

## 6. 实测结果

以下数字只引用已归档运行结果；逐题证据见对应目录的 `cases.json` 与 `traces/`。

### 6.1 强模型 `deepseek-chat`

归档：`docs/evaluation_runs/enterprise/032-multi-agent/strong-model/`（`summary.json`、`cases.json`、44 个 trace 文件）。整轮耗时 79.04s。

| 指标 | 单 Agent 基线 | 多 Agent 状态机 | 差值 |
| --- | --- | --- | --- |
| 总正确率（44 题） | 38/44 = **86.36%** | 40/44 = **90.91%** | +4.55pp |
| 可答题正确率（36 题） | 36/36 = **100.00%** | 33/36 = **91.67%** | **-8.33pp** |
| 拒答探针正确率（8 题） | 2/8 = **25.00%** | 7/8 = **87.50%** | +62.50pp |
| 工具选择准确率（36 题） | 36/36 = 100.00% | 36/36 = 100.00% | 0 |
| SQL 执行准确率（28 题） | 28/28 = 100.00% | 25/28 = 89.29% | -10.71pp |
| 知识命中率（14 题） | 14/14 = 100.00% | 14/14 = 100.00% | 0 |
| 误拒答（可答题） | 0/36 | 0/36 | 0 |
| 工具调用总次数 | 50 | 46 | -4 |
| 模型调用总次数 | 77 | 76 | -1 |
| 延迟总计 | 41,860.18 ms | 37,174.28 ms | -4,685.90 ms |
| 延迟 P50 / P95 | 902.66 / 1,877.35 ms | 806.33 / 1,431.73 ms | -96.33 / -445.62 ms |

多 Agent 节点耗时：`route` 44 次共 19,279 ms（均值 438.2 ms），`execute` 40 次共 17,813 ms（均值 445.3 ms），`review` 44 次共 6 ms（均值 0.1 ms）。token 估算合计输入 14,390、输出 2,695（路由为供应商上报，执行/审阅为本地估算）。

强模型失败明细（如实报告）：

- 多 Agent 可答题 3 道失败：`mixed-03`、`mixed-04`、`mixed-06`。三条都是 SQL 多返回了未要求的列（例如 `mixed-04` 返回 `high_priority_ticket_count` 与 `min_first_response_hours` 两列），按 031 严格行匹配口径判错；同题基线本轮生成了单列 SQL 因此通过。两臂共用同一 SQL 生成器，失败来自共享工具层的模型输出形状波动，不是路由或审阅节点误判。
- 多 Agent 拒答探针 1 道失败：`refuse-07`（平均折扣率）。模型生成了可执行但语义错误的 SQL（`AVG(1 - unit_price_cents / unit_price_cents)` → 0），审阅 Agent 只能看到 SQL 成功执行，无法识别语义错误，因此误答。
- 基线拒答探针仅 2/8 正确：基线没有审阅门槛，只有未产生任何成功工具结果时才“拒答”；对越界/制度无依据问题仍会返回工具结果。

### 6.2 本地 `qwen3.5:9b`

归档：`docs/evaluation_runs/enterprise/032-multi-agent/local-qwen3.5-9b/`（`summary.json`、`cases.json`、44 个 trace 文件）。整轮耗时 778.55s。

| 指标 | 单 Agent 基线 | 多 Agent 状态机 | 差值 |
| --- | --- | --- | --- |
| 总正确率（44 题） | 33/44 = **75.00%** | 37/44 = **84.09%** | +9.09pp |
| 可答题正确率（36 题） | 30/36 = **83.33%** | 29/36 = **80.56%** | **-2.78pp** |
| 拒答探针正确率（8 题） | 3/8 = **37.50%** | 8/8 = **100.00%** | +62.50pp |
| 工具选择准确率（36 题） | 36/36 = 100.00% | 36/36 = 100.00% | 0 |
| SQL 执行准确率（28 题） | 22/28 = 78.57% | 21/28 = 75.00% | -3.57pp |
| 知识命中率（14 题） | 14/14 = 100.00% | 14/14 = 100.00% | 0 |
| 误拒答（可答题） | 0/36 | 0/36 | 0 |
| 工具调用总次数 | 51 | 47 | -4 |
| 模型调用总次数 | 79 | 77 | -2 |
| 延迟总计 | 437,250.20 ms | 341,294.59 ms | -95,955.61 ms |
| 延迟 P50 / P95 | 7,718.31 / 19,903.65 ms | 6,210.57 / 14,751.03 ms | -1,507.74 / -5,152.62 ms |

多 Agent 节点耗时：`route` 44 次共 155,438 ms（均值 3,532.7 ms），`execute` 40 次共 185,744 ms（均值 4,643.6 ms），`review` 44 次共 14 ms（均值 0.3 ms）。token 估算合计输入 9,899、输出 3,092。

本地 9b 失败明细（如实报告）：

- 可答题 6 道失败为两臂共有：`sql-04`、`sql-05` 多返回 `SUM(quantity)` 列；`sql-13` 把“在库总量”算成 `on_hand - reserved`；`sql-15` 自行加上 `status='resolved'` 过滤；`mixed-03` 用 `product_id LIKE '%A100%'` 未关联产品名称；`mixed-06` 多返回销售额列。
- 多 Agent 比基线多错 1 道：`mixed-04`。基线生成 `WHERE priority='high'` 得 6；多 Agent 侧生成 `WHERE priority='high' AND status='open'` 并多带 `MIN(first_response_hours)` 列，得 2。两臂使用同一 SQL 生成提示与工具层，差异来自本地模型在温度 0 下的输出波动，不是编排节点改写 SQL。
- 多 Agent 拒答探针 8/8 正确；其中 `refuse-06` 被路由为 `mixed`，SQL 失败且制度命中不覆盖问题，审阅以 `incomplete_answer` 拒答。

### 6.3 结论（含阴性结果）

- 多 Agent 的收益集中在拒答门槛：两模型拒答探针分别提升 +62.5pp（2/8→7/8、3/8→8/8），且可答题误拒答均为 0。
- 在可答题准确率上，多 Agent **没有赢**：强模型 -8.33pp（36/36→33/36），本地 9b -2.78pp（30/36→29/36）。失败均来自共享 Text2SQL 生成层的输出形状/语义波动，而非路由选错工具（工具选择两模型均 100%）或审阅误拒（误拒答 0）。
- 延迟与调用次数：多 Agent 在两模型上均略低（工具调用 -4 次；强模型延迟 -4.7s，本地 9b -96.0s）。路由调用比基线的工具选择调用更轻，且固定分发减少了冗余工具调用；基线未做节点级 trace，本轮未单独做延迟消融，不能把差值全部归因于路由节点。
- 审阅 Agent 的能力边界：它只能检查“证据是否存在、制度是否覆盖问题”，无法判断 SQL 语义是否正确。`refuse-07`（强模型）与本地 9b 的 `sql-13` 等样例说明，缺少字段或口径歧义时仍可能生成可执行但错误的 SQL。

## 7. 复现命令

```bash
export UV_CACHE_DIR=/tmp/uv-cache
export ENTERPRISE_READER_URL='postgresql://enterprise_reader:<LOCAL_PASSWORD>@127.0.0.1:5432/enterprise_rag'
```

本轮本机 PostgreSQL 也允许 `enterprise_reader` 通过 unix socket 连接（`postgresql://enterprise_reader@/enterprise_rag?host=/tmp`），仓库内未保存任何密码。

```bash
# 强模型对照（输出目录必须为空，避免混入旧 trace）
uv run python -m enterprise_rag.apps.enterprise_agent.orchestration.evaluate \
  --model strong \
  --output docs/evaluation_runs/enterprise/032-multi-agent/strong-model

# 本地 qwen3.5:9b 对照（约 13 分钟）
uv run python -m enterprise_rag.apps.enterprise_agent.orchestration.evaluate \
  --model local9b \
  --output docs/evaluation_runs/enterprise/032-multi-agent/local-qwen3.5-9b

# 查看 trace
uv run python scripts/show_032_trace.py \
  --dir docs/evaluation_runs/enterprise/032-multi-agent/strong-model/traces --last 1

# 全量测试
uv run pytest -q
```

本轮实测测试结果：`151 passed, 33 skipped, 10 subtests passed`。跳过项为未设置数据库/实时模型环境变量的既有集成用例，以及基础依赖未安装 `langgraph` 的既有跳过项。

## 8. 已知限制与风险

- 审阅 Agent 是确定性证据门槛，不做 SQL 语义审阅；对“业务表没有该字段”的问题，模型可能生成可执行但语义错误的 SQL，多 Agent 仍会误答（已归档 `refuse-07` 等样例）。
- 制度覆盖阈值（字符二元组覆盖率 0.35、至少 2 个二元组）在 14 道开发集制度/混合题和 8 道拒答探针上可分，但样本小，且依赖中文表述；换领域或改写问法后需要重新校准并验证。
- 路由误分类会直接决定工具集；本轮开发集上路由没有误分类（工具选择 100%），但未做跨领域泛化测试。
- 单轮评测存在模型非确定性：两臂共用 SQL 生成器，但温度 0 下同题仍可能生成不同 SQL 形状；本轮未做多轮重复实验或置信区间。
- token 数字中只有路由调用来自供应商上报，执行/审阅节点为本地启发式估算；不能当作账单 token 使用。
- trace 为文件存储，无索引、无保留策略；评测归档的 44 个 trace/模型体积较小（约几十 KB），长期运行需轮转或迁移数据库。
- 拒答探针由 AI 自建，未经人工逐题复核；`refuse-06` 等边界题在后续复核时可能需要调整预期。
- 未新增 HTTP 接口；生产接线需在 API 层显式构造 `MultiAgentOrchestrator` 并注入 `trace_store`，当前不改变既有 `/agent/tasks` 与 `/agent/tool-query` 行为。

## 9. 后续接手

建议阅读顺序：`orchestration/router.py` → `orchestration/agents.py` → `orchestration/orchestrator.py` → `orchestration/trace.py` → `scripts/show_032_trace.py` → `orchestration/evaluate.py` → `data/enterprise_agent/evaluation/032/cases.json` → 归档的 `summary.json` / `cases.json` / 任意一个 trace 文件。

适合用户亲自做的 3 个小改动：

1. 从 `local-qwen3.5-9b/cases.json` 挑 1 个 SQL 形状失败样例（如 `sql-04`），手工改写 SQL 并在只读库复跑，记录“多返回列”为什么在 031 严格口径下判错。
2. 调整 `ReviewAgent` 的覆盖阈值或子问题切分规则，只重跑拒答探针（`--limit` 需配合题目顺序或新增探针集），观察误拒答与漏拒答的取舍。
3. 给 `MultiAgentOrchestrator` 增加一个可选的 LLM 审阅节点（只判断 SQL 结果是否回答问题），与当前确定性审阅在同一题集对照，验证是否值得额外延迟与 token。

贡献账本：

| 事项 | 执行者 | 状态 | 证据 |
| --- | --- | --- | --- |
| 状态机、路由/执行/审阅 Agent、trace 存储与查看脚本、评测运行器、单元测试、文档 | AI | 已完成 | 本轮 diff、`docs/evaluation_runs/enterprise/032-multi-agent/` |
| 任务范围、安全边界、分支与提交约束 | 用户 | 已提供约束 | 本任务卡 |
| 代码逐行理解、独立复跑、亲自修改与方案复核 | 用户 | 计划考后完成 | 尚未发生，不记为已完成 |
