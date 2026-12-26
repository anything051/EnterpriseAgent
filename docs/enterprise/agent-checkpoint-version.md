# EA-028 Agent 检查点版本不匹配恢复安全核查

日期：2026-12-26
分支：`sol/ea-028-agent-checkpoint-version`
基线：EA-027F 合并提交 `33908c7`（完整 SHA 见执行回执，卡面基准一致）
前置依赖：`EA-027F-agent-report-recovery`（已包含在基线历史中）
新增文件：`tests/unit/test_agent_checkpoint_version.py`、`docs/enterprise/agent-checkpoint-version.md`（仅此两文件）

## 1. 核查目标与边界

本卡只新增断网合成单元测试与核查文档，不改产品代码、配置、依赖或 CI。测试沿用 EA-026/EA-027 的真实 `SessionService`、`CoordinatedRun` 与编译图、内存存储 `InMemorySaver`、受控时钟和只读工具替身，以**真实未完成检查点**为起点：

- 首次 `start` 在存储替身 `finish_attempt` 处一次性抛错，图停在 `data_agent` 之后、`execute` 之前（`next == ("execute",)`，`pending` 保留单一销售调用，`audit == []`、`evidence == {}`、`report is None`）。
- 在该未完成检查点上，分别只在**合成数据层**修改版本字段，不替换任何校验逻辑或产品节点：
  1. 运行行 `state_version` 不匹配；
  2. 运行行正常、但检查点状态 `version` 不匹配。
- 另设同版对照，确认同一夹具在版本一致时可正常续跑。
- 另设“已有报告直接读取”分支，区分它与“恢复未完成图”两条路径。

边界声明：

- 检查点为 LangGraph `InMemorySaver`，只证明**进程内合成恢复**；不证明真实 PostgreSQL 迁移、跨版本兼容承诺、真实进程崩溃或生产恢复。
- 检查点版本字段通过修改 `InMemorySaver` 中合成通道数据实现，不改变 `SessionService` 的校验分支，也不改写产品节点。
- 存储替身只实现本卡所需的运行记录、模型额度、尝试日志与报告落库接口；不模拟真实 SQL 约束与并发锁。
- 不连接真实数据库、模型、网络服务，不读取 holdout 或真实数据；未发现需要单报的产品偏差。

## 2. 场景与断言矩阵

任务固定为单一合法销售调用（`kind="sales"`，`sales_summary`），`CALL_ID="job-call-s"`、`EVIDENCE_ID="job-sale-a"` 为短合成标识。故障后统一断言 `planner.calls == 1`、`tools.calls == [TOOL]`、尝试行 1 行且 `audit`/`evidence` 均为 `None`、`save_report` 0 次、运行行 `report is None`、`model_calls == 1`、记忆记录 0 次、检查点 `next == ("execute",)` 且 `values` 不变。

| 用例 | 合成变更 | `resume` 结果 | 规划/工具 | 尝试行 | `save_report` | `model_calls` | 记忆 | 检查点 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `test_row_version_mismatch_blocks_resume_without_side_effects` | 未完成检查点；运行行 `state_version = STATE_VERSION + 1` | 抛 `SessionConflict("This run uses an unsupported checkpoint version.")` | 1 / 1 | 1 行，未推进 | 0 | 1（未新增） | 0 次写入 | 保持 `next == ("execute",)`、`values` 不变 |
| `test_checkpoint_version_mismatch_blocks_resume_without_side_effects` | 运行行正常；检查点 `version` 通道值改为 `STATE_VERSION + 1` | 同上 | 1 / 1 | 1 行，未推进 | 0 | 1（未新增） | 0 次写入 | 版本保持不匹配值，`next` 与 `values` 不变 |
| `test_same_version_control_resumes_unfinished_checkpoint` | 无变更 | 续跑完成：`status="completed"`、`stop_reason="done"`、`missing_tools=[]` | 1 / 2 | 2 行（`interrupted`、`ok`） | 1 | 1 | 未接入 | `next == ()`、`pending == []`、`report` 非空 |
| `test_completed_report_is_returned_without_checkpoint_version_validation` | 已完成运行；运行行与检查点 `version` 同时改为不匹配 | 直接返回已存报告，无 `SessionConflict` | 1 / 1 | 1 行 | 1（仅首次 `start`） | 1 | `has_episodic` 2 次、`record_session` 1 次（幂等） | `next` 与 `values` 不变 |

## 3. 校验路径与调用链

入口：`SessionService.resume(owner, role, thread, run)` → `SessionService._run(...)`。

1. `store.prepare(...)` 返回运行行。
2. 若 `row["report"] is not None`：直接 `_record_memory(...)` 并返回运行行；**不进入**版本校验与图恢复（已有报告分支）。
3. 否则先校验运行行：`row["state_version"] != STATE_VERSION` → 抛 `SessionConflict("This run uses an unsupported checkpoint version.")`（运行行不匹配分支）。
4. 运行行通过后构造 `CoordinatedRun` 并 `graph.get_state(config)`；若 `snapshot.values` 非空且 `snapshot.values.get("version") != STATE_VERSION` → 抛同一 `SessionConflict`（检查点不匹配分支）。
5. 仅当两处版本一致时才继续：`snapshot.next` 为空则直接读取终态，否则 `graph.invoke(initial, config, durability="sync")` 续跑，随后 `save_report` 与 `_record_memory`。

两条不匹配分支都在 `graph.invoke`、`save_report`、`_record_memory` 之前抛错，因此没有额外规划、工具执行、尝试推进、报告写入或记忆写入；检查点版本不匹配分支只做只读 `get_state`，不写检查点。

## 4. 计数口径

- 规划次数：`PlannerDouble.calls`。首次故障运行已规划 1 次；两条不匹配 `resume` 均保持 1；同版对照续跑仍为 1，证明未重复规划。
- 工具执行次数：`ReadOnlyToolDouble.calls`。首次故障运行已执行 1 次；不匹配 `resume` 保持 1；同版对照续跑累计 2 次（首次已返回但未落库，续跑重试）。
- 尝试行：`store.attempt_rows`。故障后 1 行且 `audit`/`evidence` 为 `None`；不匹配 `resume` 不新增；同版对照结束后 2 行（attempt 1 `interrupted`、attempt 2 `ok`）。
- 模型额度：`reserve_model` 在首次规划时把 `model_calls` 置 1；不匹配 `resume` 保持 1，未新增保留。
- 报告写入：`save_report` 在故障运行中 0 次；不匹配 `resume` 仍 0 次；同版对照 1 次；已有报告分支只在首次 `start` 写入 1 次。
- 记忆写入：不匹配分支 `record_session`/`has_episodic` 均为 0；已有报告分支首次 `start` 写入 1 次，`resume` 直接读取时再次 `has_episodic` 命中后返回，不重复写。

## 5. 分支边界

- “已有报告直接读取”是产品的既有分支：`row["report"] is not None` 时先返回，不校验运行行或检查点版本。本卡只证明该分支返回已存报告且不推进检查点，**不外推**为“任何版本不匹配都应直接返回”。
- 未测试、不外推的分支：运行行与检查点同时不匹配的未完成恢复（按代码顺序会先命中运行行校验，本卡未单列）、终态检查点但报告未落库（EA-027 覆盖）、真实 PostgreSQL 行与检查点、跨版本迁移、`STATE_VERSION` 数值升级流程。
- 本卡未发现需要单报的产品偏差。

## 6. 本地实测与回归（口径分列）

环境：CPython 3.11.15（uv 管理），`.venv` 由 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。离线缓存缺少锁定 `agent` extra 的依赖（`langgraph==1.2.23`、`langgraph-checkpoint==4.3.2`），`uv sync --offline --extra course --extra agent` 无法完成；按卡面未联网安装、未临时安装、未改锁文件、未用占位桩代验。依赖 `langgraph` 的用例按既有 `importorskip` 机制跳过，skip 不计通过。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_checkpoint_version.py` | 4 skipped（缺 langgraph，skip 不计通过） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_graph_resume.py` | 3 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_report_recovery.py` | 4 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/integration/test_agent_resume.py` | 1 skipped（缺 langgraph.checkpoint.postgres） | 5 |

本地锁定环境无 `langgraph`，卡测 4 条与回归 7 条（EA-026 3 条、EA-027 4 条）的断言体均未在锁定版本下实跑，结论标「未核实」。

辅助自检（非锁定版本，不计通过）：离线缓存归档中仅有 `langgraph 1.0.10` / `langgraph-checkpoint 4.0.3`，未安装、未改锁，仅以 `PYTHONPATH` 只读挂载缓存目录运行：

- `tests/unit/test_agent_checkpoint_version.py`：4 passed。
- 三条单元测试文件合计 11 passed（本卡 4 条、EA-026 3 条、EA-027 4 条）。

该自检只用于验证测试断言体与检查点合成变更逻辑，版本与锁定环境不同，**不作为锁定环境或 CI 通过证据**。

CI 口径（与本地分开）：同版锁定的双 job（`test` 带 `--extra course --extra agent`、`release-containers`）须在最终候选 SHA 上对专项、EA-026、EA-027 及 `test_agent_resume` 全实跑，跳过不计通过；本地未实跑这两个 job，本卡不把任何既有 CI 编号写成本卡候选 CI，候选 SHA 上的 CI 结果在 runner 推送后核实，当前标未核实。

## 7. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_checkpoint_version.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_graph_resume.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_report_recovery.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/integration/test_agent_resume.py
```

安装锁定 `agent` extra 的环境或 CI 中应实跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_checkpoint_version.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_graph_resume.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_report_recovery.py
uv run --locked --extra course --extra agent pytest -q tests/integration/test_agent_resume.py
```

## 8. 未核实项

- 锁定 `langgraph==1.2.23` / `langgraph-checkpoint==4.3.2` 下卡测与回归断言体的真实运行结果（本地缺依赖，仅锁定环境或 CI 可核实）。
- 真实 PostgreSQL 迁移、跨版本兼容承诺、进程崩溃与生产恢复。
- 候选 SHA 上锁定 `agent` extra 的 CI `test` job 与 `release-containers` job 结果。
- 真实模型、数据库、工具服务与 holdout 数据未触及。

## 9. 改动范围与提交前自查

- 新增：`tests/unit/test_agent_checkpoint_version.py`
- 新增：`docs/enterprise/agent-checkpoint-version.md`
- 未改：`src/`、`pyproject.toml`、`uv.lock`、CI 配置、真实数据或既有测试。
- 提交前对完整 diff 运行等价敏感模式自查（短横线/前缀长标识、代码托管令牌、云访问密钥、私钥标题词、UUID、长十六进制字面量），结论 0 命中；扫描命令未写入 diff。

## 10. 个人贡献账本

- **AI 已完成**：编写检查点版本不匹配恢复测试与核查文档、运行卡测与回归、记录本地实测输出与未核实项、提交前 diff 自查；证据为本文件与 `tests/unit/test_agent_checkpoint_version.py`。
- **用户已亲自完成**：确认本卡范围、断网限制、仅两文件范围、禁止占位桩代验与禁止改产品/依赖；尚未亲自运行测试或复核实现。
- **计划用户以后完成**：复核运行行不匹配、检查点不匹配与同版对照三条路径及“已有报告直接读取”边界，在锁定 `agent` extra 的本地环境或 CI 复跑第 7 节命令，并核对候选 SHA 上的 CI 结果。
