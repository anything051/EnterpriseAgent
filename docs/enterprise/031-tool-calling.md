# 031 企业侧工具调用层 + Text2SQL

> 分支：`sol/tool-calling-text2sql`  
> 日期：2026-12-18  
> 范围：EnterpriseAgent 独立工具调用层；不修改 CourseRAG 入口，不修改 README。  
> 贡献归属：本轮代码、seed、评测集、运行与文档由 AI 按任务卡完成；用户仅提供任务范围与安全约束，尚未亲自完成代码修改或复核。

## 1. 目标与实现边界

本任务把企业侧从固定模板查询扩展为“模型自主选工具”：

- 模型在 `knowledge_search`（知识库检索）与 `business_sql`（只读业务 SQL）之间选择，支持混合问题一次选择多个工具。
- `business_sql` 使用 schema linking 只把相关业务表结构交给模型，生成 SQL 后先做静态安全校验，再交给只读数据库账号执行。
- SQL 执行失败或静态校验失败时最多自纠一次；任何未经校验的 SQL 都不会被执行。
- 每次工具调用记录工具名、脱敏参数摘要、耗时、结果行数、状态和错误码。
- 新增 36 题自建开发集（22 SQL、8 知识库、6 混合）与可复现评测脚本，实际运行强模型和本地 `qwen3.5:9b` 对照。
- 原有 `/agent/tasks` 固定工作流与 CourseRAG 入口行为保持不变；`/agent/tool-query` 仅在显式传入 `ToolCallingAgent` 时注册。

## 2. 环境预检清单

本轮开始前实际检查结果如下（未输出任何密钥值）：

| 检查项 | 实测结果 |
| --- | --- |
| Python | `uv run python --version` → `Python 3.11.15`；系统 `python3` 为 3.15.3，实际测试使用项目 `uv` 环境 |
| `uv` 缓存 | 默认 `~/.cache/uv` 不可写；按规范使用 `UV_CACHE_DIR=/tmp/uv-cache` |
| 依赖 | `uv lock` 成功，新增 `sqlglot==30.41.0`；`psycopg`、`fastapi`、`pydantic`、`langchain_core` 可导入 |
| Ollama | `http://127.0.0.1:11434` 可访问；存在 `qwen3.5:9b`（digest `6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7`）与 `bge-m3:latest`（digest `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`） |
| PostgreSQL | `/tmp:5432` 与 `127.0.0.1:5432` 均接受连接；版本 PostgreSQL 17.12；目标库 `enterprise_rag` 存在 |
| 角色 | `enterprise_reader` 存在、可登录、非超级用户；`rag_app` 存在 |
| 业务 seed | 已应用 `migrations/enterprise_agent/007_tool_calling_seed.sql`；实测行数：`customers=12`、`products=8`、`sales_orders=30`、`inventory_snapshots=16`、`support_tickets=16` |
| 只读权限 | `enterprise_reader` 对 5 张业务表均 `SELECT=true`、`INSERT/UPDATE/DELETE/TRUNCATE=false` |
| DSN | 工作区无 `.env`；评测使用本机临时 `ENTERPRISE_READER_URL`（密码仅存 `/tmp`，未写入仓库或日志） |
| 强模型配置 | `~/agent-work/.env.strong` 存在，含 `STRONG_MODEL_BASE_URL`、`STRONG_MODEL_NAME`、`STRONG_MODEL_API_KEY`；仅内存加载，未输出或落盘 |
| 缺失项 | 无影响本轮运行的必要缺件；BGE reranker 未用于本轮评测，未做 reranker 预检 |

## 3. 入口与调用链

### 3.1 代码入口

| 文件 | 作用 |
| --- | --- |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/schema.py` | 5 张业务表 schema catalog；`SchemaLinker` 按问题词项只返回相关表结构 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/sql.py` | `validate_sql` 静态校验；`SQLExecutor` 只读事务、角色/权限检查、超时、行数上限 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/text2sql.py` | schema linking → 生成 SQL → 静态校验 → 执行 → 最多一次自纠 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/knowledge.py` | `RAGKnowledgeBackend`（生产检索）与 `LocalKnowledgeSearch`（离线评测 BM25） |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/registry.py` | 工具注册表、Pydantic 参数校验、脱敏调用日志 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/agent.py` | 模型自主选工具、角色授权、轮次/调用预算 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/model.py` | Ollama 原生工具调用与 OpenAI 兼容强模型适配；SQL 生成/修复 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/factory.py` | 组装 `ToolCallingAgent` 的辅助函数 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/evaluate.py` | 36 题真实模型 + PostgreSQL 评测运行器 |
| `src/enterprise_rag/apps/enterprise_agent/api.py` | 可选注册 `POST /agent/tool-query`；默认不改变旧入口 |
| `scripts/build_031_eval.py` | 用真实只读库执行 gold SQL，生成并归档 `expected_rows` |
| `migrations/enterprise_agent/007_tool_calling_seed.sql` | 业务表、样例数据、只读授权与角色约束 |
| `data/enterprise_agent/031/knowledge.md` | 制度知识库样例 |
| `data/enterprise_agent/evaluation/031/cases.json` | 36 题开发集与 gold SQL / 期望结果 |

### 3.2 请求调用链

```text
POST /agent/tool-query (可选，需显式传入 ToolCallingAgent)
  -> ToolCallingAgent.run(question, role)
     -> planner(messages, [knowledge_search, business_sql])
        -> knowledge_search(query)
           -> RAGKnowledgeBackend / LocalKnowledgeSearch
        -> business_sql(question)
           -> SchemaLinker.link(question)
           -> ModelSQLGenerator.generate(question, linked_schema)
           -> validate_sql(sql, catalog)
           -> SQLExecutor.execute(validated_sql)
              -> SET TRANSACTION READ ONLY + timeout + role/privilege check
              -> SELECT * FROM (<validated_sql>) AS _bounded_query LIMIT 101
           -> 失败时最多一次 repair -> 重新静态校验 -> 执行
     -> ToolRegistry 记录脱敏 ToolCallRecord 并返回 ToolQueryResponse
```

## 4. 安全控制

### 4.1 SQL 静态校验

`validate_sql` 使用 SQLGlot（PostgreSQL 方言）并叠加原始文本扫描，拒绝：

- 非单条 `SELECT`：`INSERT`、`UPDATE`、`DELETE`、DDL、`COPY`、`GRANT`、`SET`、`INTO`、`LOCK`、`FOR UPDATE` 等；
- 多语句：任何字符串/引号外分号后仍有内容，或解析出多个 statement；
- 注释注入：引号外出现 `--`、`/*`、`*/`；
- 非白名单表/列：表必须属于 `enterprise_demo` 且位于 5 张表白名单；列必须在 schema 白名单或查询别名内；
- 危险函数：`pg_sleep`、`pg_read_file`、`pg_ls_dir`、`set_config`、`dblink`、`lo_import` 等；
- 系统表（如 `pg_catalog`、`information_schema`）与未列出的 schema。

### 4.2 只读执行

`SQLExecutor` 在每次执行时：

1. 以 `enterprise_reader` 连接，`SET TRANSACTION READ ONLY`；
2. 设置 `statement_timeout=2500ms`、`lock_timeout=800ms`；
3. 检查当前角色等于 `enterprise_reader`、无超级用户/建库/建角色/复制/绕过 RLS/角色成员关系、无 schema `CREATE`、5 张表有 `SELECT` 且无写权限；
4. 用外层 `SELECT * FROM (<validated_sql>) AS _bounded_query LIMIT 101` 强制最多返回 100 行，并用 `truncated` 标记；
5. 仅返回 `rows`、`row_count`、`columns`、`truncated`；异常只暴露安全错误码。

### 4.3 参数脱敏

- `knowledge_search` 日志只记录 `query=[REDACTED];chars=N`；
- `business_sql` 日志记录 `tables=...;columns=...;values=[REDACTED]`，不记录问题原文、SQL 字面量或返回行内容；
- 日志同时进入 Python logger 和返回的 `audit`，不写密钥。

## 5. 评测设计

### 5.1 数据集

- 36 题，全部为开发集：22 道 SQL、8 道制度检索、6 道混合问题。
- 业务数据由 `007_tool_calling_seed.sql` 自造并落仓，包含客户、产品、销售订单、库存快照、支持工单 5 张表。
- 知识库样例由 `data/enterprise_agent/031/knowledge.md` 提供，覆盖盘点差异、退款、工单响应、数据访问、报价审批、库存安全、客户回访、工单关闭。
- `scripts/build_031_eval.py` 使用真实只读 DSN 执行每道 gold SQL，把 `expected_rows` 写入 `data/enterprise_agent/evaluation/031/cases.json`，不手工编造结果。

### 5.2 指标口径

- **工具选择准确率**：模型实际调用的工具集合与 `expected_tools` 集合完全一致，分母 36。
- **执行准确率**：对 28 道含 `business_sql` 的题，要求 `business_sql` 成功执行，且返回行的规范化多重集合与 gold `expected_rows` 一致。比较时忽略列别名和行内列顺序，保留行内值配对；不使用模糊匹配。分母 28。
- **知识命中率（辅助）**：14 道含 `knowledge_search` 的题，前 5 条命中文本包含题目要求的全部关键词；分母 14。
- 两个模型使用同一套 prompt、schema linking、静态校验、只读执行器、数据集、`max_rounds=1`、100 行上限与 2500ms 超时。
- 强模型为 `~/agent-work/.env.strong` 指向的 `deepseek-chat`；本地对照为 Ollama `qwen3.5:9b`。

## 6. 实测结果

以下数字只引用已归档运行结果；原始逐题证据见对应目录的 `cases.json`。

| 模型 | 工具选择 | 执行准确率 | 知识命中（辅助） | 总模型调用 | 自纠次数 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| 强模型 `deepseek-chat` | 36/36 = **100.00%** | 28/28 = **100.00%** | 14/14 = 100.00% | 64（36 选工具 + 28 生成 SQL） | 0 | 30.44s |
| 本地 `qwen3.5:9b` | 36/36 = **100.00%** | 22/28 = **78.57%** | 14/14 = 100.00% | 65（36 选工具 + 29 次 SQL 生成/修复） | 1（修复后成功） | 437.53s |

归档位置：

- 强模型：`docs/evaluation_runs/enterprise/031-tool-calling/strong-model/summary.json`、`cases.json`
- 本地 9b：`docs/evaluation_runs/enterprise/031-tool-calling/local-qwen3.5-9b/summary.json`、`cases.json`

本地 9b 的 6 个执行失败均为模型语义/输出形状问题：`sql-04`、`sql-05`、`mixed-06` 多返回了未要求的列；`sql-13` 把“在库总量”算成 `on_hand - reserved`；`sql-15` 在“全部工单”上自行加了 `status='resolved'` 过滤；`mixed-03` 用 `product_id LIKE '%A100%'` 解析型号，未关联产品名称。`sql-12` 第一次生成失败，经一次自纠后执行正确。以上均原样归档，未为提升数字调参或补写。

## 7. 复现命令

先准备本机只读 DSN（不要写入仓库）：

```bash
export UV_CACHE_DIR=/tmp/uv-cache
export ENTERPRISE_READER_URL='postgresql://enterprise_reader:<LOCAL_PASSWORD>@127.0.0.1:5432/enterprise_rag'
```

应用 seed 迁移（幂等；密码由本地环境提供）：

```bash
psql -X -d enterprise_rag -v ON_ERROR_STOP=1 \
  -f migrations/enterprise_agent/007_tool_calling_seed.sql
```

生成 gold 结果并运行评测：

```bash
uv run python scripts/build_031_eval.py
uv run python -m enterprise_rag.apps.enterprise_agent.tool_calling.evaluate \
  --model local9b \
  --output docs/evaluation_runs/enterprise/031-tool-calling/local-qwen3.5-9b
uv run python -m enterprise_rag.apps.enterprise_agent.tool_calling.evaluate \
  --model strong \
  --output docs/evaluation_runs/enterprise/031-tool-calling/strong-model
```

测试：

```bash
uv run pytest -q
```

本轮实测：`113 passed, 45 skipped, 10 subtests passed in 0.99s`。跳过项均为未设置 `RAG_TEST_DATABASE_URL`、`ENTERPRISE_TEST_READER_URL` 或 `RAG_RUN_LIVE=1` 的数据库/实时模型用例；新增 `tests/unit/test_tool_calling_text2sql.py` 为 16 项全通过。

可选路由冒烟（假 Agent，不调用真实模型）：带 analyst token 请求 `POST /agent/tool-query` 返回 `200`，无 token 返回 `401`。

## 8. 已知限制与风险

- 静态校验是白名单 + AST + 文本扫描的组合防线，不是完整的 PostgreSQL 沙箱；允许的普通函数集合仍可能包含高开销表达式，依赖 `statement_timeout` 和行数上限兜底。
- 模型仍可能生成语义错误的 SQL；本地 9b 的失败样例已归档在 `cases.json`，没有通过调参隐藏或补写。
- 自纠最多一次；若模型修复后仍失败，工具返回失败状态，不循环重试。
- 离线评测的 `knowledge_search` 使用 `LocalKnowledgeSearch`（对落仓 Markdown 的 BM25），不是生产 RAG 服务；生产接线应使用 `RAGKnowledgeBackend` 并复用已验证证据路径。
- 强模型结果依赖外部服务可用性与模型版本；本轮配置来自 `~/agent-work/.env.strong`，密钥未入库。未验证跨日期/跨供应商的稳定性。
- 原有 `/agent/tasks` 工作流默认不变；`/agent/tool-query` 需要调用方通过 `build_tool_calling_agent` 组装并显式传入 `create_enterprise_app(..., tool_calling=...)`，未改变既有启动方式。

## 9. 考后接手与个人贡献

建议阅读顺序：`schema.py` → `sql.py` → `text2sql.py` → `registry.py` → `agent.py` → `evaluate.py` → `007_tool_calling_seed.sql` → `cases.json`。

适合用户亲自做的 3 个小改动：

1. 在 seed 中新增一张业务表，更新 schema catalog，并补 1 道 SQL 题验证 schema linking 与静态白名单。
2. 从 `local-qwen3.5-9b/cases.json` 挑 1 个失败样例，手工改写 SQL 并复跑，记录模型错因。
3. 对比 `max_repairs=0` 与 `max_repairs=1` 在同一批 SQL 题上的失败分布，判断自纠收益是否值得额外模型调用。

贡献账本：

| 事项 | 执行者 | 状态 | 证据 |
| --- | --- | --- | --- |
| 工具注册表、SQL 校验/执行、Text2SQL、模型适配、评测脚本与文档 | AI | 已完成 | 本轮 diff、`docs/evaluation_runs/enterprise/031-tool-calling/` |
| 任务范围、安全边界、强模型配置路径 | 用户 | 已提供约束 | 本任务卡 |
| 代码逐行理解、独立复跑、亲自修改与方案复核 | 用户 | 计划考后完成 | 尚未发生，不记为已完成 |
