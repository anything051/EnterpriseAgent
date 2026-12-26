# EA-027 Agent 图终态报告/记忆写入间隙恢复核查

日期：2026-12-26
分支：`sol/ea-027f-agent-report-recovery`（EA-027 原分支 `sol/ea-027-agent-report-recovery`，基线 `5316b860`）
基线：EA-026 合并提交 `f3290a7` → EA-027 提交 `5316b860` → 本卡（EA-027F）；完整 SHA 见执行回执
本卡范围：`tests/unit/test_agent_report_recovery.py`、`docs/enterprise/agent-report-recovery.md`（仅此两文件）

## 1. 核查目标与边界

本卡只新增断网合成单元测试与核查文档，不改产品代码、依赖、配置或 CI。与 EA-026（未完成检查点续跑）和既有“手工预置 report”分支不同，本卡聚焦**图已到达终态、运行报告与记忆尚未全部写入**的间隙：图执行已经结束，检查点里已有完整报告，但 `SessionService` 在 `save_report` 或 `_record_memory` 前后中断。

测试真实构造 `CoordinatedRun`，经 `SessionService.start` 生成终态检查点与报告，再由存储替身 `save_report` 在写入前、写入后返回前各一次性抛错；随后保留同一 `thread`/`run`、同一配置（`f"{thread}:{run}"`）、同一 `InMemorySaver` 与存储记录，重建 `SessionService` 调用 `resume`。

边界声明：

- 检查点为 LangGraph `InMemorySaver`，只证明**进程内合成恢复**；不证明真实进程崩溃、PostgreSQL 事务/竞态或断电恢复。
- 存储替身只实现本卡所需的运行记录、模型额度、尝试日志与报告落库接口；不模拟真实 SQL 约束与并发锁，也不证明跨存储（PostgreSQL 报告表与 SQLite 记忆库）原子性。
- 记忆侧使用临时 SQLite 文件（`tmp_path`）的真实 `MemoryService`/`SQLiteMemoryStore`；不连接真实数据库、模型、网络服务，不读取 holdout 或真实数据。
- 报告写入与记忆写入是两个独立步骤，本卡只核“恢复后补齐且不重复”，**不宣称恰好一次（exactly-once）**；例如进程在 `save_report` 返回后、`_record_memory` 前再次中断，仍依赖下一次 `resume` 重入补齐。
- 未发现需要单报的产品偏差。

## 2. 场景与断言矩阵

任务固定为单一合法销售调用（`kind="sales"`，`sales_summary`），`CALL_ID="job-call-s"`、`EVIDENCE_ID="job-sale-a"` 为短合成标识；问题为 `我叫 Alice。请记住：以后回答风格是简洁。`。故障点为存储替身 `save_report` 一次性抛错，图本身已完整执行到 `report_agent` 之后。

| 用例 | 故障点 | 异常时运行行 report | 异常时记忆 | 首次 resume 行为 | `save_report` 调用/实际写入 | 再次 resume | 记忆写入 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `test_resume_fills_report_from_terminal_state_or_reuses_saved_row[before_write]` | 写入前 | 空 | 空 | 从终态检查点补存报告 | 异常时 1/0 → 首次 resume 后 2/1 | 直接使用已存报告，不再补存 | 记录型替身：0 → 1 → 1 |
| `test_resume_fills_report_from_terminal_state_or_reuses_saved_row[after_write]` | 写入后返回前 | 已存 | 空 | 直接使用运行行已有报告 | 异常时 1/1 → 首次 resume 后 1/1 | 直接使用已存报告 | 记录型替身：0 → 1 → 1 |
| `test_resume_writes_sqlite_memory_once_and_preserves_report[before_write]` | 写入前 | 空 | 空 | 从终态补存 + 写入 SQLite 记忆 | 首次 resume 后 2/1 | 不重复写记忆、不再保存 | SQLite：0 → 1 条 episodic / 2 条 semantic → 不变 |
| `test_resume_writes_sqlite_memory_once_and_preserves_report[after_write]` | 写入后返回前 | 已存 | 空 | 复用已有报告 + 写入 SQLite 记忆 | 首次 resume 后 1/1 | 不重复写记忆、不再保存 | SQLite：0 → 1 条 episodic / 2 条 semantic → 不变 |

所有用例在异常发生时断言：检查点 `next == ()`、`pending == []`、`report` 可反序列化为有效 `AgentReport`（`status="completed"`、`stop_reason="done"`、`missing_tools=[]`、`agent_steps=["supervisor","data_agent","report_agent"]`、1 条证据/1 个章节、1 条 `ok` 审计、`model_calls=1`、`input_tokens=7`、`output_tokens=3`、`retries=0`、`reused_results=0`），且规划 1 次、工具执行 1 次、尝试行 1 行。

## 3. 恢复路径与调用链

1. **图终态**：`SessionService.start` → `CoordinatedRun.graph.invoke` 依次执行 `supervisor → data_agent → execute → report_agent`，`report_agent` 把 `report` 写入检查点后图到达终态（`next == ()`）。
2. **异常点**：`_run` 在 `graph.invoke` 之后执行 `self.store.save_report(conn, thread, run, report)`，再执行 `self._record_memory(...)`。替身在 `save_report` 写入前或写入后返回前抛错，异常向外传播，`_record_memory` 未被执行。
3. **写入前故障恢复（before_write）**：`resume` 读到 `row["report"] is None`，重建 `CoordinatedRun` 并 `graph.get_state(config)`；检查点 `values` 非空且 `next` 为空，于是 `final = snapshot.values`，**不重新 `invoke`**，直接校验终态 `report`、调用 `save_report` 补存，再写记忆。
4. **写入后故障恢复（after_write）**：`resume` 读到 `row["report"] is not None`，走早退分支：直接把运行行报告反序列化为 `AgentReport`，调用 `_record_memory` 后返回，**不重建图、不调用 `save_report`**。
5. **再次恢复**：两种故障在首次 `resume` 成功后，`row["report"]` 均已非空；再次 `resume` 只检查并跳过已存在的 episodic 记忆，不再保存报告、不再写记忆。

## 4. 计数口径

- **保存调用次数 / 实际写入次数**：存储替身 `save_report` 每次进入即 `save_calls += 1`；写入 `row["report"]` 成功后才 `save_writes += 1`。因此写入前故障计 1 次调用、0 次写入；写入后故障计 1 次调用、1 次写入。二者分开统计，避免把“调用过”误当“已写入”。
- **记忆写入**：记录型替身以 `record_session` 调用次数计（0 → 1 → 1）；SQLite 用例以 `list_episodic`/`list_semantic` 行数与 `memory_id` 稳定性计（首次恢复后 1 条 episodic、2 条 semantic；再次恢复 ID 与数量不变）。
- **无额外执行**：断言 `planner.calls == 1`、`tools.calls == ["sales_summary"]`、`len(store.attempt_rows) == 1`，且恢复前后检查点 `values` 完全相等（步骤、审计、证据、报告均未变），证明恢复只做报告/记忆补齐，不重跑规划与工具。
- **报告一致性**：`resumed.report == original` 且 `resumed.report.model_dump(mode="json") == snapshot.values["report"]`，并逐项核对证据 ID、章节文本、审计条目、模型调用数、重试与复用计数。

## 5. 记忆内容核对（临时 SQLite）

首次 `resume` 后由 `SessionService._record_memory` 写入：

- episodic：1 条，`thread_id`/`run_id` 与本次运行一致，摘要以 `2条消息；用户：` 开头，包含用户问题原文、助手前缀 `助手：` 与本短例完整 `section.text`（含金额 `123.45`）。销售章节标题 `销售汇总` 属于 `section.title`，`_record_memory` 仅拼接 `section.text`，因此摘要不含标题；标题在报告 `sections` 中单独精确断言。
- semantic：2 条，`{"identity:name": "Alice", "preference:response_style": "以后回答风格是简洁"}`。
- 再次 `resume`：`_record_memory` 先检查 `has_episodic`，已存在即返回，episodic/semantic 的 `memory_id` 与数量均不变。

## 6. 本地实测与回归（口径分列）

环境：CPython 3.11.15（uv 管理），`.venv` 由 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。本地离线缓存缺少 `agent` extra 的锁定依赖（`pyarrow==26.0.1`、`langgraph==1.2.23`），`uv sync --offline --extra course --extra agent` 在离线下载阶段失败（缺 `pyarrow` 缓存 wheel）；按卡面未联网安装、未临时安装、未改锁文件、未用占位桩代验。依赖 `langgraph` 的用例按既有 `importorskip` 机制跳过，skip 不计通过。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_report_recovery.py` | 4 skipped（缺 langgraph，skip 不计通过） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_graph_resume.py` | 3 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_write_recovery.py` | 8 passed，7 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py` | 1 skipped（缺 langgraph.checkpoint.postgres） | 5 |

本地无 `langgraph` 环境无法实跑本卡 4 个用例的断言体，结论标「未核实」。EA-027F 修正了此前未执行到的第 351 行标题断言：`before_write` 与 `after_write` 两个参数均须在锁定环境或 CI 实跑确认，本地 skip 不计通过。

CI 口径（与本地分开）：同版锁定的双 job（`test` 带 `--extra course --extra agent`、`release-containers`）须在最终候选 SHA 上专项及回归全实跑；本卡不把任何既有 CI 编号写成本卡候选 CI。既有 `#168`（run 51870220002 / release-containers job 160365370529）只对应基线 `5316b860`，不是本卡候选 CI。本地未实跑这两个 job，相关结果在 runner 推送后核实，当前标未核实。

## 7. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_report_recovery.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_graph_resume.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_write_recovery.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py
```

安装锁定 `agent` extra 的环境或 CI 中应实跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_report_recovery.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_graph_resume.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_memory_write_recovery.py
```

## 8. 未核实项

- 真实 langgraph 图执行路径与 `InMemorySaver` 终态恢复断言体（本地缺依赖，仅锁定环境或 CI 可核实）。
- 真实进程崩溃、PostgreSQL 事务与并发竞态、断电/WAL 恢复。
- 报告表（PostgreSQL）与记忆库（SQLite）之间的跨存储原子性、恰好一次语义。
- 锁定 `agent` extra 的 CI `test` job 与 `release-containers` job 在候选 SHA 上的结果。
- 真实模型、数据库、工具服务与 holdout 数据未触及。

## 9. 改动范围与提交前自查

- 修改：`tests/unit/test_agent_report_recovery.py`
- 修改：`docs/enterprise/agent-report-recovery.md`
- 未改：`src/`、`pyproject.toml`、`uv.lock`、CI 配置、真实数据或既有其他测试。
- 提交前对完整 diff 运行等价敏感模式自查（短横线/前缀长标识、代码托管令牌、云访问密钥、私钥标题词、UUID、长十六进制字面量），结论 0 命中；扫描命令未写入 diff。

## 10. 个人贡献账本

- **AI 已完成**：编写终态报告/记忆间隙恢复测试与核查文档、运行卡面与回归测试、记录实测输出与未核实项、提交前 diff 自查；EA-027F 按终审口径修正标题/摘要断言与文档说明（标题属 `section.title`，摘要仅拼接 `section.text`）；证据为本文件与 `tests/unit/test_agent_report_recovery.py`。
- **用户已亲自完成**：确认本卡范围、断网限制、仅两文件范围、禁止占位桩代验与禁止改产品/依赖；尚未亲自运行测试或复核实现。
- **计划用户以后完成**：复核写入前/写入后两条恢复路径与文档边界，在锁定 `agent` extra 的本地环境或 CI 复跑第 7 节命令，并核对候选 SHA 上的 CI 结果。
