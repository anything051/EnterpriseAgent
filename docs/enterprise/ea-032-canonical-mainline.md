# EA-032 EnterpriseAgent 唯一 canonical 主链路盘点

> 分支：`sol/ea-032g-canonical-mainline-docs`
> 基准：`caa3a702`（EA-032F 候选，继承 `973e4a5 → b9e0448 → caa3a702`）
> 修订：EA-032G 基于 `caa3a702` 校正 UI/MEMAPI 图边与第 4 节 working_memory 角色校验描述，仅改文档。
> 日期：2026-12-26
> 范围：EA-032 系列新增本架构文档、同步 `README.md` 与专项测试；EA-032G 仅修订本文件，不新增功能、图边、测试或修改产品代码。
> 贡献归属：EA-032 系列代码盘点、文档与测试由 AI 按任务卡完成；EA-032G 仅修订文档。用户确认任务范围与安全红线，尚未亲自复核或复现。

## 1. 结论

EA 技术负责人 2026-12-26 定版的结论与当前代码一致：**唯一企业演示主线是 E2**，即：

```text
企业 Streamlit（ui.py）
  → /agent/threads、/agent/threads/{thread_id}/runs、/resume
  → SessionService（agents/sessions.py）
  → CoordinatedRun（LangGraph：supervisor → data_agent / knowledge_agent → execute → report_agent）
  → BusinessTools（只读 SQL 模板、白名单库存 HTTP、授权制度检索）
  → AgentReport（evidence + audit + agent_steps）
  → PostgreSQL（threads / runs / attempts / LangGraph checkpoints）+ SQLite 记忆
```

其余实现不是第二条演示主线：

| 模块/入口 | 归属 | 启用条件 | 角色与节点 | 证据/审计落点 | 实际引用方 |
| --- | --- | --- | --- | --- | --- |
| `ui.py` → `/agent/threads`、`/agent/threads/{thread_id}/runs`、`/resume` → `SessionService` → `CoordinatedRun` → `BusinessTools` | **canonical 演示主线（E2）** | 生产默认 `create_enterprise_app` 在 `include_policy=True`、`enable_sessions=True` 且 `service=None` 时自动创建 `SessionStore`；`/agent/session` 返回 `threads_enabled=true`，UI 走会话入口 | `analyst` 可查销售、库存、制度；`viewer` 仅制度。节点为 `supervisor`、`data_agent`、`knowledge_agent`、`execute`、`report_agent`（`execute` 是工具执行节点，不写入 `agent_steps`） | `AgentReport.evidence` / `audit`；`enterprise_agent.runs.report`；`enterprise_agent.attempts`；LangGraph 检查点；`/agent/sources/...` 原文回查；working 记忆（`runs`）+ SQLite episodic/semantic | `ui.py`、`api.py`、`agents/sessions.py`、`agents/state_store.py`、`agents/workflow.py`（共享校验与预算）、`tools/`、`memory/`、`evaluate_reliability.py` 的 E2 组 |
| `POST /agent/tasks` → `AgentWorkflow` | **E1 对照** | 路由始终注册；`include_policy` 控制是否开放 `warehouse_policy`；不创建会话、不写检查点 | 同一 `BusinessTools`、`contracts`、`planner`；`AgentWorkflow` 为 `plan` / `use_tools` 单智能体循环；`analyst` 三工具，`viewer` 仅制度 | `AgentReport.evidence` / `audit`；不落 `runs` / `attempts` / 检查点 | `evaluate.py`（E0/E1 开发集）、`evaluate_reliability.py`（E1 组）；UI 仅在 `threads_enabled=false` 时回退此入口 |
| `POST /agent/tool-query` → `ToolCallingAgent` | **条件注入** | 仅当 `create_enterprise_app(..., tool_calling=<ToolCallingAgent>)` 显式传入时注册；默认 `tool_calling=None`，`uvicorn --factory` / Compose / UI 均不暴露 | `analyst`：`knowledge_search`、`business_sql`；`viewer`：`knowledge_search`；默认 `max_rounds=2`、`max_calls=4` | 自有 `ToolOutcome` / `ToolCallRecord`，不生成 `AgentReport`，不写会话或检查点 | `tool_calling/evaluate.py`；`orchestration/evaluate.py` 的 031 基线；单元测试 |
| `orchestration/` → `MultiAgentOrchestrator` | **独立实验** | 无 HTTP 路由、无 UI 调用；仅在评测、脚本或测试中显式构造 | `route`（`ModelIntentRouter`）→ `execute`（`ExecutionAgent`）→ `review`（确定性 `ReviewAgent`）；复用 `tool_calling` 的注册表与 031 角色映射 | 自有 `FileTraceStore` JSONL trace；不接 `AgentReport`、`runs`、`attempts` 或检查点 | `orchestration/evaluate.py`、`scripts/show_032_trace.py`、`scripts/replay_032_sql_review.py`、单元测试 |
| 评测运行器 | **评测** | 命令行显式运行 | 见第 4 节 | 归档到 `docs/evaluation_runs/enterprise/` | `evaluate.py`、`evaluate_reliability.py`、`tool_calling/evaluate.py`、`orchestration/evaluate.py`、`memory/evaluate.py` |

需要特别区分两个容易混淆的“多角色/多 Agent”口径：

- **canonical E2 的四角色**：`supervisor`、`data_agent`、`knowledge_agent`、`report_agent` 是服务端受控的 LangGraph 节点，不进行自由协商，也不等同于四个自主 Agent。
- **032 的历史多 Agent 实验**：`route` / `execute` / `review` 是独立实验状态机，不在企业 API 或 UI 主链路上。

## 2. 主链路一图

```mermaid
flowchart TB
    subgraph Canonical["Canonical 演示主线（E2）"]
        UI["ui.py Streamlit 工作台"]
        SESSION["GET /agent/session"]
        THREADS["POST / GET /agent/threads"]
        RUN["PUT /agent/threads/{thread_id}/runs/{run_id}"]
        RESUME["POST .../runs/{run_id}/resume"]
        HISTORY["GET /agent/threads/{thread_id}/runs"]
        SS["SessionService"]
        STORE["SessionStore"]
        CR["CoordinatedRun<br/>supervisor / data_agent / knowledge_agent / execute / report_agent<br/>按需分支"]
        BT["BusinessTools"]
        SQL["SalesRepository<br/>固定只读 SQL 模板"]
        INV["InventoryClient<br/>127.0.0.1 白名单 HTTP"]
        RAG["RAGService<br/>制度检索与原文回查"]
        REPORT["AgentReport<br/>evidence + audit + agent_steps"]
        PG[("PostgreSQL<br/>threads / runs / attempts + LangGraph checkpoints")]
        MEMSVC["MemoryService<br/>API working_loader → SessionStore.working_memory()"]
        SQLITE[("SQLiteMemoryStore<br/>episodic / semantic")]
        SRC["GET /agent/sources/... 原文回查"]
    end

    MEMAPI["/agent/memories* 独立可选 API<br/>enable_memory=True 时注册；工作台未调用"]

    subgraph Control["E1 对照（同一业务栈）"]
        TASKS["POST /agent/tasks"]
        WF["AgentWorkflow<br/>plan → use_tools"]
    end

    subgraph Conditional["条件注入"]
        TQ["POST /agent/tool-query"]
        TCA["ToolCallingAgent"]
        REG["ToolRegistry<br/>knowledge_search + business_sql"]
    end

    subgraph Experiment["独立实验"]
        ORCH["MultiAgentOrchestrator<br/>route → execute → review"]
        TRACE["FileTraceStore JSONL"]
    end

    subgraph Eval["评测运行器"]
        EV1["evaluate.py E0/E1"]
        EV2["evaluate_reliability.py E1/E2/E2-no-retry"]
        EV3["tool_calling/evaluate.py 031"]
        EV4["orchestration/evaluate.py 032"]
    end

    UI --> SESSION
    UI --> THREADS
    UI --> RUN
    UI --> RESUME
    UI --> HISTORY
    THREADS --> STORE
    RUN --> SS
    RESUME --> SS
    HISTORY --> STORE
    STORE --> PG
    SS -->|lock_run / prepare / save_report| STORE
    SS -->|working 直读| STORE
    SS --> CR
    CR --> BT
    BT --> SQL
    BT --> INV
    BT --> RAG
    CR --> REPORT
    REPORT --> PG
    SS --> MEMSVC
    MEMAPI --> MEMSVC
    MEMSVC -->|working_memory 包装| STORE
    MEMSVC --> SQLITE
    UI --> SRC
    SRC --> BT

    UI -. "threads_enabled=false 时回退" .-> TASKS
    TASKS --> WF
    WF --> BT
    WF --> REPORT

    TQ -. "仅显式注入 tool_calling 时注册" .-> TCA
    TCA --> REG

    ORCH --> REG
    ORCH --> TRACE

    EV1 --> TASKS
    EV2 --> TASKS
    EV2 --> RUN
    EV3 --> TCA
    EV4 --> ORCH
```

## 3. 入口、启用条件、角色与节点

### 3.1 UI 与会话入口

- `ui.py` 先请求 `GET /agent/session` 获取 `role` 和 `threads_enabled`。
- `threads_enabled=true` 时：`GET/POST /agent/threads` 选择或创建会话；`PUT /agent/threads/{thread_id}/runs/{run_id}` 提交任务；`GET /agent/threads/{thread_id}/runs` 查看历史；未生成报告时 `POST .../resume` 继续。
- `threads_enabled=false` 时：回退到 `POST /agent/tasks`，并把报告放在 `st.session_state` 中。
- `GET /agent/session` 的 `threads_enabled` 等价于 `store is not None`。`create_enterprise_app` 中：
  - `store = session_store if include_policy and enable_sessions else None`；
  - 若 `store is None` 且 `include_policy and enable_sessions and service is None`，自动构造 `SessionStore`。
  - 因此生产 `uvicorn enterprise_rag.apps.enterprise_agent.api:create_enterprise_app --factory`（以及 `compose.release.yaml` 的 enterprise-api 命令）默认启用会话；测试或评测注入 `service` 且不传 `session_store` 时，会话入口关闭。

图中 `UI` 出边逐条核对（定位到 `ui.py` 函数）：

| 图中出边 | 真实调用 | 函数定位 |
| --- | --- | --- |
| `UI --> SESSION` | `GET /agent/session` | `ui.py: main()` |
| `UI --> THREADS` | `GET/POST /agent/threads` | `ui.py: select_thread()`；`main()` 无会话时 `POST` |
| `UI --> RUN` | `PUT /agent/threads/{thread_id}/runs/{run_id}` | `ui.py: main()` |
| `UI --> RESUME` | `POST .../runs/{run_id}/resume` | `ui.py: show_thread_runs()` |
| `UI --> HISTORY` | `GET /agent/threads/{thread_id}/runs` | `ui.py: main()` |
| `UI --> SRC` | `GET /agent/sources/...`（原文按钮） | `ui.py: show_report()` |
| `UI -.-> TASKS` | `POST /agent/tasks`（仅 `threads_enabled=false`） | `ui.py: main()` |

原 `UI` 到 `MEMAPI` 的图边已删除：`ui.py` 的 `request` 调用不含 `/agent/memories*`；`api.py: register` 仅在 `enable_memory=True` 时注册该路由，注册接口不等于工作台使用。`ui.py: main()` 另调用 `POST /agent/demo/policy`（分析员手动载入演示制度），本图不新增对应节点/图边。`SS --> MEMSVC` 为服务端调用边，保留。

### 3.2 E2 会话与节点

- 路由：`POST /agent/threads`、`GET /agent/threads`、`GET /agent/threads/{thread_id}/runs`、`PUT /agent/threads/{thread_id}/runs/{run_id}`、`POST /agent/threads/{thread_id}/runs/{run_id}/resume`；仅当 `store is not None` 注册。
- 存储边界：创建/列会话与查看历史在 `api.py` 直接调用 `SessionStore`（`create_thread` / `list_threads` / `history`），只有提交 `start` 与 `resume` 进入 `SessionService`；`SessionService` 内部再通过 `SessionStore` 完成 `lock_run`、`prepare`、`attempts`、`save_report` 与记忆读取。
- 所有权：`operator` 依赖由角色与令牌派生 `owner_id`（不可逆摘要，不记录明文令牌）；`SessionStore.history` 通过 `_role` 限定 `app_id` / `owner_id` / `thread_id` 校验归属，`lock_run` 在此基础上额外比对角色；同一线程同时只允许一个未完成 run（迁移中的部分唯一索引）。
- `SessionService.start/resume` 串行化同一线程，检查 `state_version`；已有报告直接返回；未完成时从检查点恢复，已完成工具结果通过 `attempts` 复用。
- `CoordinatedRun` 四角色五节点，按需分支：
  - `supervisor`：按 `TaskInput.kind` 展开 `REQUIRED`，校验当前角色是否具备所需工具；拒绝时写 `authorize_task` 审计。
  - `data_agent`：规划 `sales_summary` / `inventory_status` 调用。
  - `knowledge_agent`：规划 `warehouse_policy` 调用（固定 `topic=discrepancy`）。
  - `execute`：再次执行服务端 `authorized_arguments`，按 `execution_key` 写 `attempts`，仅对 `TRANSIENT` 故障最多重试一次。
  - `report_agent`：生成 `AgentReport`，写入 sections、evidence、missing_tools、audit、agent_steps、retries、reused_results。
  - 分支顺序：拒绝（`permission_denied`）或预算耗尽直接进 `report_agent`；需要数据工具时先进 `data_agent`，`overview` 这类同时需要制度证据的任务在数据执行后再进入 `knowledge_agent`；只有制度任务则直接从 `supervisor` 进 `knowledge_agent`。
- 预算与限制：`MAX_CALLS=6`、`MAX_MODEL_CALLS=3`、`WALL_BUDGET_SECONDS=90`，由 `agents/workflow.py` 的常量统一提供。

### 3.3 E1 对照

- `POST /agent/tasks` 始终注册，不依赖会话存储。
- `AgentWorkflow` 使用同一个 `BusinessTools`、`contracts` 与 `planner`，但只有 `plan` → `use_tools` 循环；没有 `supervisor` / `report_agent` 节点，也没有 `threads` / `runs` / `attempts` 持久化。
- `include_policy=False` 时从启用工具中排除 `warehouse_policy`；`evaluate.py` 用它构造 E0（仅 SQL/API）与 E1（SQL/API + 制度）对照。

### 3.4 条件注入：`/agent/tool-query`

- 仅当 `create_enterprise_app` 收到非 `None` 的 `tool_calling` 时，才注册 `POST /agent/tool-query`。
- 默认 `tool_calling=None`：`ui.py`、`compose.release.yaml` 的 `--factory` 启动、`api.py` 的默认工厂路径均不会暴露该路由。
- 该层使用 `tool_calling` 自己的工具名与契约：`knowledge_search`、`business_sql`（Text2SQL）；与 canonical 的 `sales_summary`、`inventory_status`、`warehouse_policy` 不是同一组工具，也不产生 `AgentReport` 或证据绑定。
- `tool_calling/factory.py` 提供 `build_tool_calling_agent` 组装辅助，但当前 `api.py`、`evaluate.py`、`evaluate_reliability.py` 均未调用它；`tool_calling/evaluate.py` 与 `orchestration/evaluate.py` 各自显式组装。
- EA-033 已定版 Text2SQL 走独立评测路线、不接入 canonical E2；降级理由、实际审计边界与专项证据见 [EA-033 Text2SQL 与 canonical 主链路边界](ea-033-text2sql-mainline.md)。

### 3.5 独立实验：`orchestration/`

- `MultiAgentOrchestrator` 是 `route → execute → review` 状态机，不是 LangGraph 图，也不接企业 API。
- 依赖方向：`orchestration` → `tool_calling`（`ToolRegistry`、`ROLE_TOOLS`、模型适配器）与 `agents.planner`；反向无引用。
- 实际引用方只有 `orchestration/evaluate.py`、两个 032 分析/回放脚本和单元测试；`api.py`、`ui.py`、`agents/`、`tools/`、`memory/` 均不导入 `orchestration`。
- 其 trace 落在 `FileTraceStore` 的 JSONL 文件中，不写 `AgentReport`、PostgreSQL 会话表或检查点。

### 3.6 角色与工具差异

| 层次 | `analyst` | `viewer` | 备注 |
| --- | --- | --- | --- |
| E2 / E1（`agents/workflow.py`、`agents/sessions.py`） | `sales_summary`、`inventory_status`、`warehouse_policy` | 仅 `warehouse_policy` | `overview` 需要三者；`sales` / `inventory` / `policy` 分别需要对应工具；越权在 `supervisor` / `AgentWorkflow.run` 直接 `permission_denied` |
| `/agent/tool-query`（`tool_calling/agent.py`） | `knowledge_search`、`business_sql` | 仅 `knowledge_search` | 与 canonical 工具集不同，且无 `AgentReport` 证据绑定 |

## 4. 证据与审计落点

- **工具证据**：`BusinessTools.execute` 生成 `SQLEvidence`（固定模板 `daily_sales_v1`、绑定参数、`content_hash`）、`APIEvidence`（`/inventory/{sku}`、数据、`content_hash`）或 `PolicyEvidence`（`Evidence` 含来源版本、定位、内容与哈希）。`workflow._section` 把证据转成报告章节。
- **工具审计**：每次工具执行尝试生成 `ToolAudit`（`call_id`、`tool`、`status`、`code`、`elapsed_ms`、`evidence_id`、`execution_key`、`attempt`、`reused`）。E2 中 `execution_key` 由线程、run、快照、工具名和参数哈希得到，执行尝试写入 `enterprise_agent.attempts`；成功证据同时保存，供恢复复用。`authorize_task` 的权限拒绝记录只出现在报告的 `audit` 中，不写 `attempts`。E1 只把审计放在返回的 `AgentReport` 中，不落库。
- **报告持久化**：E2 在 `report_agent` 后由 `SessionService` 调用 `SessionStore.save_report` 写入 `enterprise_agent.runs.report`；LangGraph 检查点由 `SessionStore.checkpointer` 使用 `PostgresSaver` 写入 `enterprise_agent` schema；`/readyz` 在启用会话时检查 `enterprise_agent.runs` 与 `enterprise_agent.checkpoints`。
- **原文回查**：`GET /agent/sources/{document_id}/{version_id}/{unit_id}` → `BusinessTools.policy_source` → `RAGService.store.source`；校验 passage 哈希与“盘点异常”标题，再返回原文切片。该路由使用 `authenticate` 校验角色，不按线程 owner 再隔离；`/agent/demo/policy` 仅 `analyst` 可写入演示制度。
- **记忆**：`enable_memory=True` 时 `api.py` 构造 `MemoryService` 并注册 `/agent/memories*` 路由；`MemoryService` 使用 `SQLiteMemoryStore`（默认 `runs/enterprise-memory/<app_id>.sqlite3`）持久化 episodic/semantic。working 层并非 SQLite：`SessionStore.memory(conn, thread)` 直接读取该线程最近 3 条 `report IS NOT NULL` 的 runs（不限 `completed` 状态）；API 记忆路由在带 `thread_id` 时经 `working_loader` 调用 `SessionStore.working_memory(owner, thread)`，其中 `_role(conn, owner, thread)` 只按 `app_id` / `owner_id` / `thread_id` 查询线程并返回已存角色，未与调用方角色比对，因此 `working_memory` 仅校验归属。`SessionService._run` 先进入 `SessionStore.lock_run(owner, role, thread)`，此时才将 `_role` 取得的线程角色与传入 `role` 比对（不一致时抛 `DocumentNotFound`），随后 `_memory_context` 直接把 `SessionStore.memory(conn, thread)` 结果传给 `MemoryService.context(working=...)`。E2 在报告保存后通过 `_record_memory` 写入，E1 的 `/agent/tasks` 路径仅在 `completed` / `partial` 时写入。
- **日志**：`/agent/tasks` 与 `/agent/tool-query` 在 API 层记录结构化日志；会话路由的审计主要落在数据库与检查点，API 层未提供同等结构化日志（见风险项）。
- **评测证据**：`evaluate.py` 的 `_score` 要求同一条 `ok` 审计同时匹配 `evidence_id` 与正确工具名（EA-031）；`evaluate_reliability.py` 的 E2 组直接调用真实会话路由，E1 组调用 `/agent/tasks`。

## 5. 实际引用核查

| 文件 | 实际引用/行为 | 归属判断 |
| --- | --- | --- |
| `src/enterprise_rag/apps/enterprise_agent/api.py` | `register` 中无条件注册 `/agent/session`、`/agent/tasks`、`/agent/demo/policy`、`/agent/sources/...`；`if tool_calling is not None` 才注册 `/agent/tool-query`；`if store is not None` 才注册会话路由；`store` 由 `session_store`、`enable_sessions`、`include_policy` 与 `service is None` 共同决定 | canonical 路由边界与 E1 对照 |
| `src/enterprise_rag/apps/enterprise_agent/ui.py` | 请求 `/agent/session`；`threaded` 时调用 `/agent/threads`、`/agent/threads/{thread}/runs`、`PUT` run、`/resume`；原文按钮调用 `/agent/sources/...`；分析员可调用 `/agent/demo/policy`；否则调用 `/agent/tasks`；不调用 `/agent/memories*` | E2 主入口，E1 回退 |
| `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` | `SessionService`、`CoordinatedRun`；调用 `workflow.REQUIRED`、`workflow.ROLE_TOOLS`、`workflow.authorized_arguments`、`workflow._section`、`BusinessTools.execute` | canonical E2 核心 |
| `src/enterprise_rag/apps/enterprise_agent/agents/workflow.py` | `AgentWorkflow`、`authorized_arguments`、`REQUIRED`、`ROLE_TOOLS`、预算常量；无会话依赖 | E1 对照 + E2 共享底层 |
| `src/enterprise_rag/apps/enterprise_agent/agents/state_store.py` | `threads` / `runs` / `attempts`、`lock_run`、`prepare`、`save_report`、`PostgresSaver` 检查点 | canonical E2 持久化 |
| `src/enterprise_rag/apps/enterprise_agent/tools/__init__.py` | `SalesRepository` 固定只读 SQL、`InventoryClient` 白名单 HTTP、`RAGService` 制度检索、`BusinessTools.policy_source` | canonical 工具与证据 |
| `src/enterprise_rag/apps/enterprise_agent/tool_calling/agent.py` | `ToolCallingAgent`、`ROLE_TOOLS`（`knowledge_search` / `business_sql`） | 条件注入/实验共用 |
| `src/enterprise_rag/apps/enterprise_agent/orchestration/orchestrator.py` | `MultiAgentOrchestrator`、`route` / `execute` / `review` | 独立实验 |
| `src/enterprise_rag/apps/enterprise_agent/evaluate.py` | `GROUPS = ("E0", "E1")`；`enable_sessions=False`；调用 `/agent/tasks`；`include_policy=group == "E1"` | E0/E1 评测 |
| `src/enterprise_rag/apps/enterprise_agent/evaluate_reliability.py` | `GROUP_EXECUTION`：E1 → `POST /agent/tasks`（`enable_sessions=False`）；E2 / E2-no-retry → `PUT /agent/threads/{thread_id}/runs/{run_id}`（`enable_sessions=True`） | E1/E2 可靠性评测 |
| `compose.release.yaml` | `uvicorn enterprise_rag.apps.enterprise_agent.api:create_enterprise_app --factory`，未传 `tool_calling`，未覆盖 `enable_sessions` | 生产默认走 canonical E2，`/tool-query` 不暴露 |
| `tests/unit/test_canonical_mainline.py` | 断言真实路由注册与调用、默认注入边界、模块导入方向、评测组路由、真实 `SessionService` 运行与恢复 | 本卡新增专项测试 |

## 6. 简历/PPT 口径核对（不改仓库外材料）

已核对仓库内求职材料 `career/resume-sections.md`、`career/resume-sections.tex` 与 `career/interview-bank.md` 中与 EnterpriseAgent 相关的表述：

- “LangGraph 编排 Supervisor、Data、Knowledge、Report 四角色受控流程”——与 canonical E2 一致；建议在口头/PPT 追问时说明这是服务端受控节点，不是四个自主协商 Agent，也不是 032 的 `route` / `execute` / `review` 实验。
- “只读 SQL、白名单库存 API 和授权制度检索”——与 canonical `BusinessTools` 一致；canonical 的 `sales_summary` 走 `SalesRepository` 固定只读 SQL 模板并返回 `SQLEvidence`，`inventory_status` 走 `InventoryClient` 白名单 HTTP 并返回 `APIEvidence`，二者都不是 031 的 Text2SQL `business_sql`。若简历或 PPT 写到“Text2SQL / schema linking”，应明确归属 031/032 实验层。
- “PostgreSQL 检查点与执行记录支持会话中断恢复”——与 canonical E2 的 `threads` / `runs` / `attempts` + `PostgresSaver` 一致。
- “单智能体保留作对照”——与 `/agent/tasks`（E1）一致。
- “V1.0 历史验收 90 项常规测试、11/11 端到端、6/6 双库恢复”——是历史 V1.0 验收数字，不是本卡重跑结果；保留“历史验收记录”限定，不外推为当前全量回归。

需要同步到仓库外简历/PPT 的表述（本卡不修改外部文件）：

1. 如出现“多 Agent 路由-执行-审阅”“自主多 Agent”作为企业演示主线，应改为“独立实验（032）”；企业演示主线统一写 E2 的四角色受控流程。
2. 如出现“`/agent/tool-query` 默认启用”“Text2SQL 为生产演示入口”，应改为“条件注入/031 评测层”；默认工厂不注册该路由。
3. 如引用本卡测试或架构图，应注明“EA-032 盘点，2026-12-26，基于 `973e4a5` 之后代码”，不要与旧版 V0.5/V1.0 数字混算。

## 7. 运行与测试

环境：本地 `.venv`，Python 3.11.15，`uv 0.11.10`，`UV_CACHE_DIR=/tmp/uv-cache`，断网、未临时安装、未改 `uv.lock`。本地基础依赖缺少 `langgraph` / `streamlit`，相关测试按 `importorskip` 记为 skip，不计通过。

| 命令 | 退出码 | 实测结果 | 说明 |
| --- | --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_canonical_mainline.py`（EA-032G 复跑；另以 `--offline` 复跑同结果） | 0 | `11 passed, 1 skipped` | 跳过项为真实 `SessionService` 链路的 langgraph 依赖测试；其余路由、注入边界、导入方向、评测组路由、UI 入口均实跑 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_canonical_mainline.py tests/unit/test_agent_evidence_binding.py tests/unit/test_reliability_group_config.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_sql_evidence_review.py` | 0 | `84 passed, 27 skipped` | 相关专项与回归，无失败 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit` | 0 | `470 passed, 44 skipped` | 全量单元测试；skip 均来自缺少 `langgraph` / `streamlit` extra，不计通过 |

未核实项：

- 本地缺 `langgraph`，`test_canonical_thread_chain_runs_and_resumes_through_session_service` 未在本地执行，仅在同版 CI（`--extra course --extra agent`）实跑后生效。
- 未启动 PostgreSQL、Redis、Ollama 或真实模型，未重跑 E0/E1/E2 评测与 031/032 归档；本卡不修改业务代码与评分。
- 同版 CI 双 job（`test` 与 `release-containers`）未在本机执行，待 runner/CI 实跑确认。

## 8. 风险、局限与后续接手

- 本卡只做收敛与标注，未删除 `tool_calling` / `orchestration` 或任何历史评测代码；它们仍是独立实验/条件注入层，后续若合并或删除需另开卡并评估归档引用。
- 会话路由目前没有与 `/agent/tasks` 同等粒度的 API 层结构化日志；审计以 PostgreSQL 的 `runs` / `attempts` / 检查点为主。若需要按请求 ID 追踪会话任务，可作为后续小改动。
- `/agent/sources/...` 仅按角色鉴权，不按线程 owner 再隔离；制度 scope 固定在 `warehouse-policy`，当前演示数据为合成样例，未验证多租户隔离。
- `evaluate_reliability.py` 的 E2 组依赖真实 PostgreSQL 会话表与检查点；本地无 `langgraph` 时只做静态配置断言，不把 skip 计为通过。
- 后续阅读顺序：`api.py` 的 `register` → `ui.py` → `agents/sessions.py` → `agents/state_store.py` → `agents/workflow.py` → `tools/__init__.py` → `tool_calling/agent.py` → `orchestration/orchestrator.py` → `tests/unit/test_canonical_mainline.py`。
- 适合用户亲自做的小改动：
  1. 在 `api.py` 的会话路由中补充一条带请求 ID 的结构化日志，并写测试断言日志字段。
  2. 给 `tests/unit/test_canonical_mainline.py` 增加 `viewer` 访问 `overview` 被 `permission_denied` 的会话级用例。
  3. 将仓库外简历/PPT 中“多 Agent 路由-执行-审阅”改为“独立实验（032）”，并保留 E2 四角色受控流程表述。

贡献账本：

| 事项 | 执行者 | 状态 | 证据 |
| --- | --- | --- | --- |
| 代码引用盘点、canonical 架构文档、README 同步、专项测试 | AI | 已完成 | 本文件、`README.md`、`tests/unit/test_canonical_mainline.py` |
| 任务范围、红线与“只收敛不删功能”约束 | 用户 | 已提供约束 | 本任务卡 |
| 代码逐行理解、独立复跑、亲自修改与方案复核 | 用户 | 计划考后完成 | 尚未发生，不记为已完成 |
