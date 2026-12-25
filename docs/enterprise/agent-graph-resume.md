# EA-026 Agent 编译图检查点续跑核查（未完成检查点恢复）

日期：2026-12-26
分支：`sol/ea-026-agent-graph-resume`
基线：EA-025 合并提交（18e6796，完整 SHA 见执行回执）
新增文件：`tests/unit/test_agent_graph_resume.py`、`docs/enterprise/agent-graph-resume.md`

## 1. 核查目标与边界

本卡只新增断网合成单元测试与核查文档，不改产品代码、依赖、配置或 CI。测试真实构造 `CoordinatedRun`，经 `SessionService.start` 与 `SessionService.resume` 驱动编译图 `invoke`：首次运行在工具返回后、`finish_attempt` 写入前由存储替身一次性故障；随后保留原 thread、run、配置、起始时间、存储与内存检查点，重新构造执行器，从未完成检查点续跑。

边界声明：

- 检查点为 LangGraph `InMemorySaver`，只证明**进程内合成恢复**；不证明真实进程崩溃、PostgreSQL 事务/竞态或断电恢复。
- 工具为只读内存替身，只记录调用次数；允许重试时工具可能**实际执行两次**（首次已返回但结果未落，续跑再次执行），不等同 exactly-once。
- 存储替身只实现本卡所需的运行记录、模型额度、尝试日志与报告落库接口，不模拟真实 SQL 约束与并发锁。
- 时间由受控时钟注入（`sessions.time`、`sessions.perf_counter`、`sessions.sleep`、`workflow.perf_counter`），不依赖真实等待。
- 不连接真实数据库、模型、网络服务，不读取 holdout 或真实数据；未发现需要单报的产品偏差。

## 2. 场景与断言矩阵

任务固定为单一合法销售调用（`kind="sales"`，`sales_summary`），`CALL_ID`、`EVIDENCE_ID` 为短合成标识。故障点为存储替身 `finish_attempt` 首次调用抛错，此时工具已返回、尝试行已预留但未写入结果。

| 用例 | retry | 恢复前预算 | 规划次数 | 工具实际执行 | 检查点 pending / next | 审计尝试 | 状态 | stop_reason | missing_tools | 证据/章节 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `test_resume_retries_read_only_tool_after_unfinished_checkpoint` | 开 | 充足 | 1 | 2（重复执行） | 有调用；`("execute",)` | 1 interrupted + 2 ok | completed | done | 空 | 1 条 sales 证据与 1 个章节 |
| `test_resume_with_retry_disabled_reports_missing_evidence` | 关 | 充足 | 1 | 1 | 有调用；`("execute",)` | 1 interrupted | incomplete | missing_evidence | sales_summary | 无证据、无章节 |
| `test_resume_after_time_budget_exhausted_reports_incomplete` | 开 | 已耗尽（推进到起始 + 95 秒） | 1 | 1 | 有调用；`("execute",)` | 1 interrupted | incomplete | time_budget | sales_summary | 无证据、无章节 |

## 3. 检查点与续跑机制

1. 首次 `start` 经 `supervisor → data_agent → execute` 运行。`data_agent` 产出 `pending` 后落检查点；`execute` 在 `finish_attempt` 抛错，节点未完成，因此 `graph.invoke` 把异常向外传播，最后一份检查点仍是 `data_agent` 之后的状态。
2. 故障后重构图并读取 `graph.get_state(config)`：`next == ("execute",)`，`values["pending"]` 保留待执行的单一销售调用，`values["audit"] == []`、`values["evidence"] == {}`、`values["report"] is None`；尝试日志有 1 行预留记录且 `audit`/`evidence` 均为 `None`。
3. `resume` 重建 `CoordinatedRun`，沿用原 `thread`、`run`、`thread_id` 配置、`started_at`（起始时间）与 `retry_enabled`，调用 `graph.invoke(None, config, durability="sync")` 从该检查点继续。已完成的 `supervisor` 与 `data_agent` 不会重跑，因此规划只发生 1 次。
4. 续跑先进入 `execute`，`_journaled` 把未完成尝试补记为 `interrupted`；随后按 `retry` 与剩余预算决定是否再执行工具，最后由 `report_agent` 组装报告并落库。
5. 续跑完成后再次读取检查点：`next` 为空、`pending` 为空、`report` 非空，说明图已到达终态并落库。

## 4. 计数口径

- 规划次数：`PlannerDouble.calls`，跨首次运行与续跑累计；断言恒为 1，验证不重复规划。
- 工具实际执行次数：`ReadOnlyToolDouble.calls`，跨两次运行累计；重试开启为 2，关闭或预算耗尽为 1。
- 尝试行：存储替身的预留/完成记录；重试开启共 2 行（attempt 1 interrupted、attempt 2 ok），其余路径 1 行。
- 报告字段：`report.retries = sum(attempt > 1)`；`report.reused_results` 仅在复用已落证据时为 1，本卡三条路径均未复用已存结果，故为 0。
- 起始时间与预算：`report.elapsed_ms` 从原始 `started_at` 起算；重试开启路径约 150 毫秒（受控时钟叠加一次重试退避），预算耗尽路径约 95000 毫秒，证明起始时间与已耗预算未被重置。

## 5. 缺证终态与停止原因

- 重试开启且预算充足：工具第二次执行成功，`status="completed"`、`stop_reason="done"`、`missing_tools=[]`，证据与章节均对应同一合成销售证据。
- 重试关闭：仅补记 `interrupted`，不再执行工具；`status="incomplete"`、`stop_reason="missing_evidence"`、`missing_tools=["sales_summary"]`，证据与章节为空。
- 恢复前预算已耗尽：补记 `interrupted` 后因剩余预算非正数而中止；`status="incomplete"`、`stop_reason="time_budget"`、`missing_tools=["sales_summary"]`，证据与章节为空。
- 未存结果不得伪成功：三条路径在续跑前都没有已落证据；重试关闭与预算耗尽路径的 `status` 均不为 `completed`，且 `missing_tools` 与 `stop_reason` 一致。

## 6. 本地实测与回归（口径分列）

环境：CPython 3.11.15（uv 管理），`.venv` 由 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。本地离线缓存缺少 `agent` extra 的锁定依赖（例如 `pyarrow==26.0.1`、`langgraph==1.2.23`），`uv sync --offline --extra course --extra agent` 在离线下载阶段失败（缺 `pyarrow` 缓存 wheel）；按卡面未联网安装、未临时安装、未改锁文件、未用占位桩代验。依赖 `langgraph` 的用例按既有 `importorskip` 机制跳过，skip 不计通过。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_graph_resume.py` | 3 skipped（缺 langgraph，skip 不计通过） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_recovery_report.py` | 5 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py` | 5 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py` | 1 skipped（缺 langgraph.checkpoint.postgres） | 5 |

本地无 langgraph 环境无法实跑上述用例的断言体，结论标「未核实」。

CI 口径（与本地分开）：锁定 `agent` extra 的 `test` job（带 `--extra course --extra agent`）与双应用 `release-containers` job 须在最终候选 SHA 上专项及回归全实跑；本卡不把任何既有 CI 编号写成本卡候选 CI。本地未实跑这两个 job，相关结果在 runner 推送后核实，当前标未核实。

## 7. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_graph_resume.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_recovery_report.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py
```

安装锁定 `agent` extra 的环境或 CI 中应实跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_graph_resume.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_recovery_report.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_interrupted_attempt.py
```

## 8. 未核实项

- 真实 langgraph 图执行路径与 `InMemorySaver` 续跑断言体（本地缺依赖，仅锁定环境或 CI 可核实）。
- 真实进程崩溃、PostgreSQL 事务与并发竞态、断电/WAL 恢复。
- 锁定 `agent` extra 的 CI `test` job 与 `release-containers` job 在候选 SHA 上的结果。
- 真实模型、数据库、工具服务与 holdout 数据未触及。

## 9. 改动范围与提交前自查

- 新增：`tests/unit/test_agent_graph_resume.py`
- 新增：`docs/enterprise/agent-graph-resume.md`
- 未改：`src/`、`pyproject.toml`、`uv.lock`、CI 配置、真实数据或既有测试。
- 提交前对完整 diff 运行等价敏感模式自查（短横线/前缀长标识、代码托管令牌、云访问密钥、私钥标题词、UUID、长十六进制字面量），结论 0 命中；扫描命令未写入 diff。

## 10. 个人贡献账本

- **AI 已完成**：编写检查点续跑测试与核查文档、运行卡面与回归测试、记录实测输出与未核实项、提交前 diff 自查；证据为本文件与 `tests/unit/test_agent_graph_resume.py`。
- **用户已亲自完成**：确认本卡范围、断网限制、仅两文件范围、禁止占位桩代验与禁止改产品/依赖；尚未亲自运行测试或复核实现。
- **计划用户以后完成**：复核三条续跑路径与文档边界，在锁定 `agent` extra 的本地环境或 CI 复跑第 7 节命令，并核对候选 SHA 上的 CI 结果。
