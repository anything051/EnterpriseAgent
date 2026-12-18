# 034 MCP Server 化

> 日期：2026-12-18
> 分支：`sol/mcp-server`
> 范围：把共享知识库的只读检索、证据回读与拒答状态暴露为 MCP stdio 工具。
> 本次不修改 README。

## 1. 实际实现

已实现：

- MCP stdio 传输（JSON-RPC 2.0，按行分隔），支持 `initialize`、`tools/list`、`tools/call`、`ping` 和通知消息。
- 三个只读工具，带说明、参数 schema 和 MCP 只读注解：
  1. `search_knowledge`：检索知识库并返回精确证据片段、文档/版本/单元定位符和检索 trace。
  2. `read_evidence`：按 `document_id`、`version_id`、`unit_id` 回读原始单元，可用 `start`/`end` 校验并截取证据 span。
  3. `ask_question`：执行带引用的问答，并显式返回 `answer_status` 与 `refusal_reason`。
- 固定单一作用域：服务启动时由 `RAG_APP_ID` 与 `RAG_MCP_COLLECTION_ID` 组成 `Scope`，工具参数不能切换 collection。
- 只读边界：不暴露入库、发布、删除等写工具；PostgreSQL 连接统一设置 `default_transaction_read_only=on`，检索快照仍使用只读事务。
- 调用日志：写 stderr，记录 `request_id`、工具名、状态、耗时、结果数量/检索策略/回答状态/拒答原因；不记录问题原文、证据正文或凭据。
- MCP 客户端冒烟脚本：`scripts/smoke_mcp_server.py`，启动真实服务进程并依次调用三工具，不使用 mock 数据。
- 自动化测试：`tests/unit/test_mcp_server.py`，覆盖协议握手、工具 schema、三工具调用、拒答状态、参数错误、只读事务和未配置 collection 拒绝。

未完成/未验证：

- 真实数据库 + 真实模型服务的三工具端到端冒烟：**未验证**。当前工作目录没有本地 `RAG_*` 配置，脚本已按预期报缺件清单并以退出码 2 结束，见第 7 节。
- MCP 官方 Python SDK 客户端互通性：**未核实**。当前实现直接遵循 MCP stdio JSON-RPC 协议，项目未引入 `mcp` 依赖；已用本地真实子进程客户端完成协议测试，但未在第三方 MCP 客户端中联调。

## 2. 入口与调用链

服务入口：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run python -m enterprise_rag.apps.mcp_server
```

核心文件：

| 文件 | 作用 |
| --- | --- |
| `src/enterprise_rag/apps/mcp_server/server.py` | MCP 协议、三工具实现、只读存储适配、配置和启动入口 |
| `src/enterprise_rag/apps/mcp_server/__main__.py` | `python -m` 入口 |
| `scripts/smoke_mcp_server.py` | 真实 stdio MCP 客户端冒烟脚本 |
| `tests/unit/test_mcp_server.py` | 协议与工具契约测试 |

调用链：

```text
MCP client
  -> stdio JSON-RPC
  -> MCPServer.handle_message
  -> MCPTools.call
  -> RAGService.retriever.retrieve / RAGService.store.source / RAGService.ask
  -> ReadOnlyPostgresStore + configured embedding/chat providers
```

启动时：

```text
MCPConfig + Settings
  -> build_tools
  -> create_models + ReadOnlyPostgresStore + RAGService
  -> MCPTools(scope=Scope(RAG_APP_ID, RAG_MCP_COLLECTION_ID))
  -> serve_stdio
```

## 3. 工具契约

### `search_knowledge`

描述：检索已配置的知识库，返回精确证据片段及定位符。

输入：

```json
{
  "type": "object",
  "properties": {
    "query": {"type": "string", "minLength": 1, "maxLength": 2000},
    "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5}
  },
  "required": ["query"],
  "additionalProperties": false
}
```

输出要点：

- `scope`：固定作用域标识。
- `count`：通过作用域和原文 span 校验的候选数量。
- `results[]`：`evidence_id`、`content`、`document_id`、`locator`。
- `locator`：`version_id`、`parser_profile_id`、`unit_id`、`page`、`page_label`、`heading_path`、`start_line`、`end_line`、`paragraph_id`、`start`、`end`、`chunk_id`。
- `retrieval`：检索模式、策略、rerank 状态和候选 ID trace。

### `read_evidence`

描述：按文档版本和源单元回读原文，可选按字符偏移截取证据 span。

输入：

```json
{
  "type": "object",
  "properties": {
    "document_id": {"type": "string", "format": "uuid"},
    "version_id": {"type": "string", "format": "uuid"},
    "unit_id": {"type": "string", "format": "uuid"},
    "start": {"anyOf": [{"type": "integer", "minimum": 0}, {"type": "null"}], "default": null},
    "end": {"anyOf": [{"type": "integer", "exclusiveMinimum": 0}, {"type": "null"}], "default": null}
  },
  "required": ["document_id", "version_id", "unit_id"],
  "additionalProperties": false
}
```

`start` 与 `end` 必须同时提供或同时省略；越界或 `end <= start` 返回 `invalid_span`。

输出包含原始 `SourceView` 字段（`source_text`、`text_sha256`、页码、标题路径、段落等）以及 `excerpt`。有 span 时，`excerpt.text` 必须与 `source_text[start:end]` 一致。

### `ask_question`

描述：从知识库回答问题，返回引用，并显式暴露拒答状态。

输入：

```json
{
  "type": "object",
  "properties": {
    "question": {"type": "string", "minLength": 1, "maxLength": 2000},
    "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5}
  },
  "required": ["question"],
  "additionalProperties": false
}
```

输出为 `Answer` 的 JSON 表示，并附加 `request_id`：

- `answer_status`：`answered` 或 `insufficient_evidence`。
- `refusal_reason`：拒答原因（如 `no_candidates`、`no_draft`、`missing_citations`），回答时为 `null`。
- `answer`、`claims`、`citations`、`evidence`、`retrieval`、`verification`。

## 4. 配置与接入示例

沿用项目已有 `RAG_*` 配置（数据库、聊天模型、嵌入模型、检索模式和证据校验模式），额外增加：

| 环境变量 | 必填 | 说明 |
| --- | --- | --- |
| `RAG_MCP_COLLECTION_ID` | 是 | 必须出现在 `RAG_COLLECTION_TOKENS` 中；MCP 进程只服务该 collection |
| `RAG_MCP_LOG_LEVEL` | 否 | `DEBUG` / `INFO` / `WARNING` / `ERROR`，默认 `INFO` |

配置仍从本地 `.env` 或进程环境读取；API key 只放本地环境或 `~/.codex-jarvis/auth.json` 等密钥管理位置，不要提交到仓库。

### MCP 客户端配置示例

以下示例假设 MCP 客户端支持 `cwd`，并在仓库根目录读取本地 `.env`：

```json
{
  "mcpServers": {
    "enterprise-rag": {
      "command": "/absolute/path/to/EnterpriseAgent/.venv/bin/python",
      "args": ["-m", "enterprise_rag.apps.mcp_server"],
      "cwd": "/absolute/path/to/EnterpriseAgent",
      "env": {
        "RAG_MCP_COLLECTION_ID": "course-demo",
        "RAG_MCP_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

若客户端不支持 `cwd`，请在客户端配置中显式注入所需 `RAG_*` 环境变量，或先进入仓库根目录后启动 `.venv/bin/python`。

### 手工 stdio 协议示例

客户端向服务进程发送一行一个 JSON 对象：

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"example","version":"1.0.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"search_knowledge","arguments":{"query":"页表记录什么？","k":5}}}
```

`search_knowledge` 返回的 `results[0]` 中包含 `document_id` 与 `locator`，可继续调用 `read_evidence`：

```json
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"read_evidence","arguments":{"document_id":"<document_id>","version_id":"<version_id>","unit_id":"<unit_id>","start":0,"end":20}}}
```

## 5. 只读权限与安全约束

- 工具白名单只有三个读工具；不存在 `ingest`、`publish`、`delete` 或任意 SQL 工具。
- `ReadOnlyPostgresStore` 为每个 PostgreSQL 连接设置 `default_transaction_read_only=on`，即使 DSN 账号具备写权限，MCP 会话中的写语句也会被数据库拒绝。
- 检索快照使用 `REPEATABLE READ READ ONLY`；返回候选再次通过 `verified_candidates` 校验作用域和原文 span。
- `RAG_MCP_COLLECTION_ID` 必须在 `RAG_COLLECTION_TOKENS` 中存在；工具输入不接收 `collection_id`，避免跨库越权。
- 参数校验失败返回 JSON-RPC `-32602`，只返回字段位置、错误类型和安全消息，不回显用户输入值。
- 工具执行错误返回 MCP `isError: true` 和安全错误码；不返回 DSN、API key、内部异常栈或模型原始响应。
- 调用日志不记录问题、查询词、证据正文和凭据。

## 6. 冒烟与测试

### 真实 MCP 客户端冒烟

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/smoke_mcp_server.py
```

脚本行为：

1. 读取 `Settings` 与 `MCPConfig` 做配置预检；缺件时输出 `[MISSING] ...` 并以退出码 2 结束。
2. 启动真实 `python -m enterprise_rag.apps.mcp_server` 子进程。
3. 完成 MCP `initialize` 握手和 `notifications/initialized`。
4. 调用 `tools/list`，确认恰好暴露三个预期工具。
5. 调用 `search_knowledge`，要求返回至少一条真实结果；可用 `RAG_MCP_SMOKE_QUERY` 指定查询（默认 `系统`）。
6. 用首条结果的 `document_id` 和 `locator` 调用 `read_evidence`，并校验 `excerpt.text == results[0].content`。
7. 调用 `ask_question`，打印 `answer_status` 与 `refusal_reason`；回答或拒答都算工具调用成功，服务错误则失败。

脚本不生成 mock 数据，不替代数据库或模型服务。

### 自动化测试

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_mcp_server.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
```

## 7. 实测记录（2026-12-18）

环境：工作目录 `/Users/anything/agent-work/wt-034-mcp-server`，Python 3.11.15，使用 `UV_CACHE_DIR=/tmp/uv-cache`，无本地 `.env` 配置。

已执行：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_mcp_server.py
6 passed, 3 warnings in 0.02s
```

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
103 passed, 31 skipped, 10 subtests passed in 0.88s
```

```text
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

结论：

- 协议与三工具契约由单元测试实测通过。
- 全量测试实测通过；跳过项为既有数据库/真实模型集成测试和可选 `langgraph` 依赖测试。
- 真实服务三工具端到端冒烟因本地配置缺件未完成，已如实保留缺件清单，未用 mock 结果替代。

## 8. 技术决策与后续接手

### 技术决策

- **采用**：项目内最小 MCP stdio JSON-RPC 实现，不新增第三方 `mcp` 依赖。
- **替代方案**：引入官方 `mcp` Python SDK。当前环境断网且锁文件无该包，新增依赖无法在当前任务内安装和验证；最小协议实现覆盖本卡所需能力，且便于离线测试。
- **代价**：未覆盖 MCP 的 prompts/resources 等非本卡能力；后续如需完整 SDK 特性，可在保持三工具契约不变的前提下替换传输层。
- **只读实现**：在 MCP 进程的 PostgreSQL 会话层强制 `default_transaction_read_only=on`，而不是只依赖工具白名单。
- **决策归属**：以上为 AI 提议并按任务卡范围实施，待用户/审查方复核。

### 后续接手

1. 在仓库根目录准备本地 `.env`（含 `RAG_DATABASE_URL`、`RAG_COLLECTION_TOKENS`、模型配置和 `RAG_MCP_COLLECTION_ID`），确认数据库已迁移且目标 collection 有已发布文档。
2. 运行 `scripts/smoke_mcp_server.py`，确认三工具真实链路通过；必要时用 `RAG_MCP_SMOKE_QUERY` 指定知识库覆盖的问题。
3. 将同一启动命令接入实际 MCP 客户端，核对 `tools/list` 的 schema、`readOnlyHint` 和 stderr 调用日志。
4. 适合后续亲自做的小改动：调整 `k` 上限或工具描述、增加客户端配置示例、为真实 MCP 客户端联调补一份运行记录。
