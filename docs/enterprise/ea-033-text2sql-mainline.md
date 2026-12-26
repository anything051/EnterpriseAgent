# EA-033 Text2SQL 与 canonical 主链路边界（独立评测路线）

> 分支：`sol/ea-033-text2sql-mainline`  
> 基准：`72e7c25a`（EA-032G 候选；父链 `973e4a5 → b9e0448 → caa3a702 → 72e7c25a`）  
> 日期：2026-12-26  
> 范围：仅文档与新增 `tests/unit/test_text2sql_mainline.py`；不改产品代码、评分语义、依赖、锁文件或 `docs/evaluation_runs/` 历史归档。  
> 贡献归属：技术路线由 EA 技术负责人定版为“独立评测路线”；AI 按任务卡完成边界文档、专项测试与本地验证；用户确认任务范围与安全红线，尚未亲自复核或复现。

## 1. 结论（定版）

EA-033 采用技术负责人 2026-12-26 定版的**独立评测路线**：`Text2SQLService` 保留既有能力与入口，不接入 canonical E2/E1 主链路，也不成为默认演示入口。代码归属如下：

| 入口/模块 | 是否使用 Text2SQL | 定位 |
| --- | --- | --- |
| canonical E2（`/agent/threads` → `SessionService` → `CoordinatedRun` → `BusinessTools`） | 否 | 唯一演示主线；只使用类型化工具 `sales_summary`、`inventory_status`、`warehouse_policy` |
| E1 对照（`POST /agent/tasks` → `AgentWorkflow` → `BusinessTools`） | 否 | 复用同一 `BusinessTools` 与 `contracts`，无动态 SQL |
| `POST /agent/tool-query`（`ToolCallingAgent` + `ToolRegistry`） | 是（显式注入） | 可选工具入口；仅 `create_enterprise_app(..., tool_calling=...)` 时注册，默认 `None` |
| `tool_calling/evaluate.py`（031） | 是 | 独立评测运行器（031 单 Agent 基线） |
| `orchestration/evaluate.py`（032） | 是 | 独立评测运行器（032 基线与多 Agent 对照，共享同一 `ToolRegistry`） |
| `evaluate.py`（E0/E1）与 `evaluate_reliability.py`（E1/E2/E2-no-retry） | 否 | canonical 分组评测，走 `/agent/tasks` 或会话路由 |

## 2. 为何不接入 canonical E2（降级理由）

技术负责人已定版；依据是当前代码契约差异，而非实现缺陷：

1. **返回契约不同**：`Text2SQLService` 返回动态 `columns` / `rows`（模型可投影任意白名单列）以及 `attempts` / `repair_count` / `parameter_summary`；E2 只接受 `sales_summary` 的有限日期/区域（`day ∈ {2026-06-01, 2026-06-02}`、`region ∈ {华东, 华南}`）→ `SalesData` 固定三字段，并绑定 `SQLEvidence(query_id="daily_sales_v1", snapshot, parameters, data, content_hash)`。两者无法等价映射。
2. **授权模型不同**：E2 在 `workflow.authorized_arguments` 将工具参数与 `TaskInput` 逐字段比对（不一致为 `outside_task`），并按 `ROLE_TOOLS` 判权（`viewer` 仅 `warehouse_policy`）；Text2SQL 接收自由文本 `question` 后由模型生成 SQL，接入需要重设“谁能问什么、允许哪些表/列组合”的授权契约。
3. **证据与报告契约不同**：E2 的 `AgentReport` 依赖 `SQLEvidence` / `APIEvidence` / `PolicyEvidence` 与 `ToolAudit(evidence_id, execution_key, attempt, reused)`；Text2SQL 的 `ToolOutcome` / `ToolCallRecord` 不生成 `AgentReport`，也没有 `execution_key` 与持久化复用。
4. **持久化与重试语义不同**：E2 通过 `SessionStore` 的 `attempts` 与 LangGraph 检查点复用已完成工具结果、仅对瞬态故障重试一次；Text2SQL 内部是独立的“生成 → 静态校验 → 执行失败后最多一次 repair”，混用会改变恢复与重试口径。
5. **评分契约不同**：031 以 `gold_sql is not None` 判定 SQL 样本、执行正确性为 `status=ok` 且 `expected_rows` 行匹配；032 以 `expected_rows is not None` 判定 SQL 样本、以任一成功 `business_sql` 行匹配 `expected_rows` 判定；两者均比较行集合而非 SQL 文本。E2 可靠性评测按会话路由、`AgentReport` 证据与拒答口径评分。直接接入需重设评分口径，超出最小接线范围。

因此保留 Text2SQL 既有能力，文档明确其为“独立评测 + 可选工具入口”，不增加执行权限、不改产品。

## 3. 默认 E2 无动态 SQL 的证据

- `create_enterprise_app` 的 `tool_calling` 参数默认 `None`；`api.py` 仅当 `if tool_calling is not None:` 时注册 `POST /agent/tool-query`。`compose.release.yaml` 的 `--factory` 启动不传 `tool_calling`，`ui.py` 不调用 `/agent/tool-query`。
- canonical 模块（`agents/sessions.py`、`agents/workflow.py`、`agents/state_store.py`、`tools/__init__.py`、`contracts.py`、`evaluate.py`、`evaluate_reliability.py`、`ui.py`）不引用 `Text2SQL`、`business_sql`、`tool_calling` 或 `orchestration`。
- E2/E1 工具边界是类型化契约：`workflow.TOOLS` 仅 `sales_summary`、`inventory_status`、`warehouse_policy`；`BusinessTools.execute` 按类型分发，不接受自由 SQL 字符串。
- `SalesRepository` 使用模块常量 `SALES_SQL`（3 个 `%s` 参数占位符，无字符串拼接/格式化），执行时绑定 `(params.day, params.region, SNAPSHOT)`；证据固定 `query_id="daily_sales_v1"`。

## 4. 合成合法查询与违规写入拒绝（执行器零调用）

专项测试在断网、无数据库、无模型调用的替身下实跑 `Text2SQLService`：

- **合法查询**：合成生成器输出 `SELECT count(*) AS total FROM enterprise_demo.sales_orders WHERE status = 'completed' AND region = '华东秘密值'`；`SchemaLinker` 只链接 `sales_orders`，`validate_sql` 通过，记录型执行器被调用 1 次；结果为 `status=ok`、`attempts=1`、`repair_count=0`，`parameter_summary` 为 `tables=enterprise_demo.sales_orders;columns=region,status;values=[REDACTED]`，不含字面值 `华东秘密值`。
- **违规写入**：对 `DELETE` / `UPDATE` / `INSERT` / `DROP TABLE` / `TRUNCATE` 的合成生成与修复输出，`validate_sql` 以 `sql_not_select` 拒绝；`Text2SQLService` 在最多一次 repair 后返回 `status=failed`、`error_code=sql_not_select`、`attempts=2`、`repair_count=1`，记录型执行器调用次数为 **0**，`parameter_summary == "statement=[REDACTED]"`。

## 5. 实际审计边界

- **Text2SQL 路径**（`tool_calling/registry.py` + `text2sql.py`）：
  - `ToolCallRecord` / `ToolOutcome` 的 `arguments_summary` 在成功时取 `Text2SQLResult.parameter_summary`（仅 `tables=...;columns=...;values=[REDACTED]`），失败时通常为 `statement=[REDACTED]`（已通过静态校验后执行失败时为 `validated.parameter_summary`）；`ToolOutcome.arguments_summary` 不记录自由文本问题、SQL 字面值或结果行。
  - 结构化日志（`tool_call ... arguments=... duration_ms=... row_count=... status=... error=...`）同样不记录自由文本问题、SQL 字面值或结果行。
  - **但** `Text2SQLResult.as_dict()` / `ToolOutcome.data` 仍包含完整 `sql`、`columns`、`rows`；031/032 评测归档的 `cases.json` 也按设计保存每题 `sql` 与 `actual_rows`。因此脱敏只覆盖调用审计日志，不是结果载荷或评测归档的脱敏。
  - Text2SQL 路径没有 `AgentReport` 证据绑定、没有 `execution_key` / `attempt` / `reused`，也不写入 PostgreSQL `attempts` 或检查点；032 仅额外写 `FileTraceStore` JSONL trace。
- **Canonical E2/E1 路径**：`ToolAudit` 仅含 `call_id`、`tool`、`status`、`code`、`elapsed_ms`、`evidence_id`、`execution_key`、`attempt`、`reused`，不含原始 SQL 文本或结果行；E2 的 `attempts` 落库、报告落 `runs.report`，E1 审计仅随 `AgentReport` 返回。固定 SQL `SALES_SQL` 以参数绑定执行。

## 6. 验证与回归

环境：本地 `.venv`，Python 3.11.15，`uv 0.11.10`，`UV_CACHE_DIR=/tmp/uv-cache`，断网（`--offline`），未临时安装、未改 `uv.lock`。

| 命令 | 退出码 | 实测结果 | 说明 |
| --- | --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_text2sql_mainline.py` | 0 | `12 passed` | 卡面测试命令，无 skip |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_canonical_mainline.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_text2sql_mainline.py` | 0 | `53 passed, 1 skipped` | 相关专项与回归；skip 为本地缺 `langgraph` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit` | 0 | `482 passed, 44 skipped` | 全量单元测试；skip 均来自缺少 `langgraph` / `streamlit` extra，不计通过 |

未核实项：

- 同版 CI 双 job（`test` 与 `release-containers`）未在本机执行，待 runner/CI 实跑确认。
- 未连接 PostgreSQL、Redis、Ollama 或真实模型，未重跑 031/032/E0/E1/E2 评测或历史归档；本卡不修改产品与评分。
- 本卡未验证真实模型输出分布；合法/违规 SQL 均为合成替身，不代表真实模型成功率。

## 7. 风险、局限与后续接手

- Text2SQL 仍保留为条件注入与独立评测能力；若未来要接入 E2，应另开卡明确授权、证据、报告、持久化复用与评分契约，并重新评估安全边界。
- 静态校验 + 只读角色 + 超时/行数限制不是完整数据库沙箱；动态列行结果与自由问题仍可能产生语义错误。
- 结果载荷与评测归档（`ToolOutcome.data`、`cases.json`）含 SQL 与行数据，不能当作脱敏审计材料对外分享。
- 后续阅读顺序：`tool_calling/text2sql.py` → `tool_calling/sql.py` → `tool_calling/registry.py` → `api.py` 的 `if tool_calling is not None` → `agents/workflow.py` 的 `TOOLS` / `authorized_arguments` → `tools/__init__.py` 的 `SALES_SQL` / `BusinessTools.execute` → `orchestration/evaluate.py` 的 `_build_registry` → `tests/unit/test_text2sql_mainline.py`。
- 适合用户亲自做的小改动：
  1. 把测试中的合成合法查询改成非法列或非法表，观察 `sql_column_not_allowed` / `sql_table_not_allowed` 与执行器零调用。
  2. 在 `ToolCallRecord` 日志断言中加入敏感字面值，确认日志不泄露而 `ToolOutcome.data["sql"]` 仍可见，理解审计边界。
  3. 对照 `SALES_SQL` 与 `Text2SQLService` 的输出，写一页笔记说明为什么 E2 不能直接接受动态列行。

## 8. 改动范围与提交前自查

- 新增：`docs/enterprise/ea-033-text2sql-mainline.md`
- 新增：`tests/unit/test_text2sql_mainline.py`
- 文档：`docs/enterprise/ea-032-canonical-mainline.md` 第 3.4 节补充 EA-033 定版指针（仅文档）。
- 未改：`src/`、`pyproject.toml`、`uv.lock`、CI 配置、评分逻辑、`docs/evaluation_runs/` 历史归档。
- 提交前对完整 diff 运行等价敏感模式自查（短横线/前缀长标识、代码托管令牌、云访问密钥、私钥标题词、UUID、长十六进制字面量），结论 0 命中；扫描命令未写入 diff。

## 9. 个人贡献账本

| 事项 | 执行者 | 状态 | 证据 |
| --- | --- | --- | --- |
| 技术路线定版（独立评测路线、不接 E2） | EA 技术负责人 | 已定版 | 任务卡 |
| 边界文档、专项测试、本地验证与 diff 自查 | AI | 已完成 | 本文件、`tests/unit/test_text2sql_mainline.py` |
| 任务范围与安全红线确认 | 用户 | 已提供约束 | 任务卡 |
| 逐行复核、独立复跑与亲自修改 | 用户 | 计划考后完成 | 尚未发生，不记为已完成 |
