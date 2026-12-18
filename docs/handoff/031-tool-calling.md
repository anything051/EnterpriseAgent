# 031 企业侧工具调用层 + Text2SQL 交接记录

> 主文档：[docs/enterprise/031-tool-calling.md](../enterprise/031-tool-calling.md)  
> 分支：`sol/tool-calling-text2sql`  
> 日期：2026-12-18

## 1. 本阶段实际实现

- **已完成**：工具注册表、知识库检索适配、只读业务 SQL 执行器、SQL 静态校验、schema linking、Text2SQL 一次自纠、脱敏工具调用日志、Ollama/OpenAI 兼容模型适配、可选 `/agent/tool-query` 路由。
- **已完成**：5 张业务表 seed（`007_tool_calling_seed.sql`）、36 题开发集（22 SQL + 8 知识 + 6 混合）、真实 PostgreSQL gold 生成脚本、强模型与本地 9b 评测运行器。
- **已完成**：新增单测 16 项；强模型与本地 9b 全量评测均已归档。
- **未完成/未验证**：未改动 CourseRAG 入口、未改 README；未验证生产部署、并发压测、跨日期模型稳定性；BGE reranker 未参与本任务。
- **提交**：当前由 runner 在密钥扫描后自动暂存提交；本会话未推送、未合并 main。

## 2. 入口和调用链

- 组装：`enterprise_rag.apps.enterprise_agent.tool_calling.factory.build_tool_calling_agent`
- 请求入口：`POST /agent/tool-query`（需将 `ToolCallingAgent` 传入 `create_enterprise_app`；旧 `/agent/tasks` 默认不变）
- 调用链：`ToolCallingAgent.run` → 模型选工具 → `ToolRegistry.execute` → `knowledge_search` 或 `business_sql` → `SchemaLinker` → `ModelSQLGenerator` → `validate_sql` → `SQLExecutor` → 失败最多一次 repair → 脱敏 `ToolCallRecord`。
- 评测入口：`python -m enterprise_rag.apps.enterprise_agent.tool_calling.evaluate`。
- 数据入口：`migrations/enterprise_agent/007_tool_calling_seed.sql`、`data/enterprise_agent/evaluation/031/cases.json`、`data/enterprise_agent/031/knowledge.md`。

## 3. 技术决策

| 决策 | 方案 | 替代方案 | 依据/局限 | 决策归属 |
| --- | --- | --- | --- | --- |
| SQL 解析 | 引入 `sqlglot==30.41.0` + 原始文本扫描 | 手写正则 | 需要可靠识别多语句、写操作、表/列白名单；仍非完整沙箱 | AI 初选，待用户复核 |
| schema linking | 确定性词项/列名评分，最多 3 张表 | 向量检索表结构 | 可解释、离线可复现；同义词覆盖有限 | AI 初选，待用户复核 |
| 执行隔离 | 只读账号 + `SET TRANSACTION READ ONLY` + 角色/权限检查 + 2500ms 超时 + 100 行外层 LIMIT | 仅 SQL 模板 | 支持模型自由生成 SQL；依赖数据库角色与超时兜底 | AI 按任务约束实现 |
| 自纠 | 静态校验/执行失败后最多 1 次修复，修复后重新校验 | 多次重试 | 控制成本和延迟；避免循环重试与无效 token | AI 初选 |
| 离线知识检索 | `LocalKnowledgeSearch`（落仓 Markdown 的 BM25） | 启动完整 RAG/Embedding | 隔离 SQL 评测变量；生产应换 `RAGKnowledgeBackend` | AI 初选 |
| 强模型配置 | 从 `~/agent-work/.env.strong` 内存读取 | 写入仓库配置 | 密钥零入库；不记录值和 DSN | 任务卡指定 |

## 4. 运行与测试

- 环境：`uv` Python 3.11.15；`UV_CACHE_DIR=/tmp/uv-cache`；Ollama `qwen3.5:9b`；PostgreSQL 17.12 `enterprise_rag`；`enterprise_reader` 只读角色；强模型 `deepseek-chat`。
- seed 实测：`customers=12`、`products=8`、`sales_orders=30`、`inventory_snapshots=16`、`support_tickets=16`；5 张表 `SELECT=true`、写权限 `false`。
- 单测：`uv run pytest -q tests/unit/test_tool_calling_text2sql.py` → `16 passed`。
- 强模型评测：36/36 工具选择、28/28 执行准确、14/14 知识命中；归档 `docs/evaluation_runs/enterprise/031-tool-calling/strong-model/summary.json`。
- 本地 9b 评测：36/36 工具选择、22/28 执行准确（78.57%）、14/14 知识命中；1 次自纠后成功；归档 `docs/evaluation_runs/enterprise/031-tool-calling/local-qwen3.5-9b/summary.json`。
- 全量测试：`uv run pytest -q` → `113 passed, 45 skipped, 10 subtests passed in 0.99s`；跳过项为未配置测试数据库/实时模型开关的既有用例，新增单测 16 项全通过。
- 可选路由冒烟：`POST /agent/tool-query` 授权返回 200、无 token 返回 401（假 Agent，不调用真实模型）。

## 5. 问题与风险

- 模型可能生成语义错误的 SQL；本地 9b 的失败样例原样归档，不调参掩盖。
- 静态校验不是完整数据库沙箱；依赖只读角色、事务只读、超时和行数上限共同兜底。
- `LocalKnowledgeSearch` 是离线评测后端，不是生产 RAG；生产接线需使用 `RAGKnowledgeBackend`。
- 强模型结果依赖外部服务；本轮未验证模型版本漂移和成本上限。
- `/agent/tool-query` 为显式注入路由，未改变旧启动默认行为；如需默认启用，需要部署层组装并传入。

## 6. 后续接手

1. 先读 `docs/enterprise/031-tool-calling.md` 的调用链和安全控制，再打开 `schema.py`、`sql.py`、`text2sql.py`。
2. 用本机只读 DSN 复跑 `scripts/build_031_eval.py` 和两个 `evaluate` 命令，核对 `summary.json` 与 `cases.json`。
3. 选 1 个失败 SQL 样例手工改写并复跑；再对比 `max_repairs=0/1` 的差异。
4. 适合用户亲自完成的小改动：新增 1 张业务表/1 道 SQL 题；修正 1 条 schema 描述；比较不同 schema linking 规则。

## 7. 个人贡献账本

| 事项 | 执行者 | 状态 | 证据 |
| --- | --- | --- | --- |
| 工具层、Text2SQL、seed、评测集、评测脚本、测试、文档 | AI | 已完成 | 本轮 diff；`docs/evaluation_runs/enterprise/031-tool-calling/` |
| 任务范围、安全红线、强模型配置路径 | 用户 | 已提供 | 任务卡 |
| 逐行理解、独立复跑、代码修改、方案取舍复核 | 用户 | 计划考后完成 | 尚未发生，不记为已完成 |
