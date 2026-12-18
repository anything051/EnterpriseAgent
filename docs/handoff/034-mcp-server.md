# 034 MCP Server 化交接记录

日期：2026-12-18。任务分支：`sol/mcp-server`。未合并 `main`、未推送；提交由 runner 负责。完整接入说明见 [034-mcp-server.md](../enterprise/034-mcp-server.md)。

## 1. 本阶段实际实现

- 已实现只读 MCP stdio 服务，暴露三个工具：`search_knowledge`、`read_evidence`、`ask_question`。
- 工具定义包含说明、Pydantic 参数 schema 与 `readOnlyHint` / `destructiveHint` 等注解。
- 服务启动时固定单一 `Scope(RAG_APP_ID, RAG_MCP_COLLECTION_ID)`；工具不能切换 collection，也不暴露 ingest/publish/delete。
- PostgreSQL 会话层设置 `default_transaction_read_only=on`；检索继续使用只读快照，返回候选再次校验 scope 与原文 span。
- 工具调用日志写 stderr，记录 request ID、工具名、状态、耗时与结果摘要，不记录问题、证据正文或凭据。
- 新增真实 MCP 客户端冒烟脚本 `scripts/smoke_mcp_server.py` 与 6 项单元测试。
- 未修改 README。

待验证：真实数据库与模型服务上的三工具端到端冒烟。当前工作目录缺本地 `RAG_*` 配置，脚本已如实输出缺件清单并以退出码 2 停止。

## 2. 入口和调用链

- 服务入口：`UV_CACHE_DIR=/tmp/uv-cache uv run python -m enterprise_rag.apps.mcp_server`。
- 核心文件：`src/enterprise_rag/apps/mcp_server/server.py`、`__main__.py`。
- 冒烟入口：`UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/smoke_mcp_server.py`。
- 调用链：MCP stdio JSON-RPC → `MCPServer.handle_message` → `MCPTools.call` → `RAGService.retriever.retrieve` / `store.source` / `ask` → `ReadOnlyPostgresStore` 与模型适配器。
- 三个工具：`search_knowledge` 返回证据片段与 locator；`read_evidence` 按 locator 回读原文并校验可选 span；`ask_question` 返回答案与 `answer_status` / `refusal_reason`。

## 3. 技术决策

- **采用**：项目内最小 MCP stdio JSON-RPC 实现，不新增第三方 `mcp` 依赖。
- **替代方案**：官方 `mcp` Python SDK。当前任务默认断网且 `uv.lock` 无该包，无法在本轮安装验证；最小实现覆盖本卡所需 initialize/tools/list/tools/call/ping/通知协议。
- **依据**：离线可测试、无新增依赖、三工具 schema 和调用日志可控。
- **局限**：未覆盖 prompts/resources 等非本卡 MCP 能力；未与第三方 MCP SDK 客户端联调。
- **归属**：方案与实现由 AI 按任务卡范围提议并完成，待用户/审查方复核。

## 4. 运行与测试

环境：工作目录 `wt-034-mcp-server`，Python 3.11.15，`UV_CACHE_DIR=/tmp/uv-cache`，本地无 `.env`。

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_mcp_server.py
6 passed, 3 warnings in 0.02s

$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
103 passed, 31 skipped, 10 subtests passed in 0.88s

$ UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/smoke_mcp_server.py
[FAIL] MCP smoke preflight: configuration is incomplete or invalid
[MISSING] RAG_DATABASE_URL: Field required
[MISSING] RAG_COLLECTION_TOKENS: Field required
[MISSING] RAG_CHAT_MODEL: Field required
[MISSING] RAG_EMBEDDING_MODEL: Field required
[MISSING] RAG_EMBEDDING_REVISION: Field required
[MISSING] RAG_EMBEDDING_DIMENSION: Field required
[MISSING] RAG_MCP_COLLECTION_ID: Field required
exit=2
```

结论：单元测试与全量回归通过；真实服务三工具冒烟因配置缺件未验证，未用 mock 冒充。跳过项为既有数据库/真实模型集成测试与未安装的可选 `langgraph` 测试。

## 5. 问题与风险

- 真实 PostgreSQL 上 `default_transaction_read_only=on` 与检索事务尚未实测；当前仅用单元测试核对连接参数。
- 真实模型服务下的 `search_knowledge`、`read_evidence`、`ask_question` 链路尚未实测；需按主文档准备本地配置后运行冒烟脚本。
- 当前实现未使用官方 MCP SDK，第三方客户端兼容性未核实；协议字段按 MCP 2024-11-05 至 2025-11-25 核心工具流程实现。
- 默认冒烟查询为 `系统`；若目标 collection 无相关文档，需设置 `RAG_MCP_SMOKE_QUERY` 后重跑。

## 6. 后续接手

1. 准备本地 `.env`，确认 PostgreSQL 已迁移、目标 collection 有已发布文档，且 `RAG_MCP_COLLECTION_ID` 在 `RAG_COLLECTION_TOKENS` 中。
2. 运行 `scripts/smoke_mcp_server.py`，确认 `initialize`、`tools/list` 与三工具真实调用通过。
3. 按主文档示例接入实际 MCP 客户端，检查 schema、只读注解与 stderr 日志。
4. 适合用户亲自做的小改动：调整工具 `k` 上限或描述、补一份真实客户端运行记录、比较不同 `k` 下的检索结果。

## 7. 个人贡献账本

- **AI 已完成**：MCP stdio 协议实现、三工具与 schema、只读存储适配、调用日志、冒烟脚本、单元测试、文档与交接记录。证据为本次 diff、测试输出和主文档。
- **用户已亲自完成**：提供任务卡并确认本阶段范围；未由用户亲自修改代码或执行实验。
- **计划用户以后完成**：准备本地服务、亲自运行真实冒烟与客户端联调，并完成上列小改动；尚未发生。
