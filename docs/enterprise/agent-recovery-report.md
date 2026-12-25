# EA-025 Agent 中断补记与预算/最终报告联动核查

日期：2026-12-26
分支：`sol/ea-025-agent-recovery-report`
基线：EA-024F 合并提交（完整 SHA 见执行回执）
新增文件：`tests/unit/test_agent_recovery_report.py`、`docs/enterprise/agent-recovery-report.md`

## 1. 核查目标与边界

本卡只新增断网合成单元测试与核查文档，不改产品代码、依赖、配置或 CI。测试用记录型内存 store 与只读工具替身，经 `CoordinatedRun.plan → execute → report_agent` 覆盖真实参数校验、`_journaled` 中断补记、`EVIDENCE` 证据校验、预算判断与 `AgentReport` 组装；不连接真实数据库、模型、网络服务，不读取 holdout 数据。时间由受控时钟注入，不依赖真实等待。

边界声明：

- 仅合成内存记录 + 只读替身，不证明真实进程中断、PostgreSQL 竞态或真实系统恰好执行一次。
- 已预留未落行无法区分“工具从未执行”与“已执行但结果未落”；补记 `interrupted` 表示终态未知，不代表工具确实失败或确实执行。
- 只读重试复用不等同 exactly-once；本卡只断言单进程内计数与报告一致，不构成跨故障域的强一致保证。
- 本卡未修改产品实现；核查未发现需要单报的产品偏差。

## 2. 场景与断言矩阵

`job-sale-a`、`job-stock-a`、`job-policy-a` 为短合成证据 ID；`job-call-s`、`job-call-i`、`job-call-p`、`job-call-d` 为短合成调用 ID。

| 用例 | 初始状态 | 本次实际工具执行 | 历史尝试记录 | 报告 reused_results | retries | audit 长度 | status | stop_reason | missing_tools | 证据与章节 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `test_last_call_slot_backfill_report` | audit 已有 5 条；sales、stock 证据在 state；policy 仅有 attempt 1 已预留未落；剩 1 个调用名额 | 0 | 5（sales 2 + stock 2 + policy 1） | 0 | 2 | 6 | partial | call_budget | policy | 2 个章节对应 sales、stock，不含 policy 措辞 |
| `test_time_budget_exhausted_report` | 计划已产出 1 个 pending，执行前时钟推进超过 90 秒 | 0 | 0 | 0 | 0 | 0 | incomplete | time_budget | sales、stock、policy | 无章节、无证据 |
| `test_retry_then_reuse_report`（首次） | sales 仅 attempt 1 已预留未落；额度充足 | 1 | 2 | 0 | 1 | 2 | completed | done | 空 | 1 个章节对应 sales |
| `test_retry_then_reuse_report`（再次） | 复用同一 journal 的 attempt 1 中断 + attempt 2 成功证据 | 0 | 2 | 1 | 1 | 2 | completed | done | 空 | 1 个章节对应同一 sales 证据 |
| `test_permanent_failure_missing_evidence` | retry 关闭；工具报 sql_unavailable | 1 | 1 | 0 | 0 | 1 | incomplete | missing_evidence | sales | 无章节、无证据 |
| `test_model_budget_report` | 模型调用计数已达上限 3 | 0 | 0 | 0 | 0 | 0 | incomplete | model_budget | sales | 无章节、无证据 |

## 3. 三类计数口径

- 本次实际工具执行次数：只统计本次 `execute` 调用中工具替身实际被调用的次数（`tools.calls`）。
- 历史尝试记录：journal 中该 run 已有行数（含 interrupted、失败与成功尝试），不随报告复用而增加。
- 报告复用次数：`AgentReport.reused_results`，仅统计本次审计条目中 `reused=True` 的行。
- `retries = sum(attempt > 1)`，统计审计条目中尝试序号大于 1 的行；复用路径仍保留历史 attempt 2，因此 `retries=1` 与 `reused_results=1` 分别计数、不合并。
- 三个口径分开断言：首次重试成功为执行 1、记录 2、复用 0；再次进入为执行 0、记录 2、复用 1；中断补记占满最后名额为执行 0、记录 5、复用 0，报告 audit 长度为 6（5 条历史 + 1 条 interrupted 补记）。

## 4. 缺证终态与报告一致性

- partial：有部分证据且仍有缺失工具。示例为 2/3 证据、`missing_tools=["warehouse_policy"]`、`status="partial"`、`stop_reason="call_budget"`；sections 只包含已有 2 条证据，标题与证据 ID 一一对应，不出现缺失工具的章节措辞。
- incomplete：全无证据。time_budget、model_budget 与永久失败路径均为 `status="incomplete"`、sections 与 evidence 为空，`missing_tools` 列出缺失工具。
- 缺证不得伪成功：任何缺证路径的 status 都不为 completed，`stop_reason` 分别落在 call_budget、time_budget、model_budget、missing_evidence，并与缺失原因一致。
- 证据与章节对应：章节顺序遵循 `required` 中已有证据的顺序，章节 `evidence_id` 与报告 `evidence` 列表逐项一致。

## 5. 本地实测与回归（口径分列）

环境：CPython 3.11.15，`.venv` 由 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。本地离线缓存缺少可选依赖 langgraph，因此依赖它的用例按既有 `importorskip` 机制跳过，未临时安装或修改锁文件。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_recovery_report.py` | 5 skipped（缺 langgraph，skip 不计通过） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py` | 5 skipped（缺 langgraph） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py` | 1 skipped（缺 langgraph.checkpoint.postgres，模块级 importorskip 导致未收集到用例） | 5 |

本地无 langgraph 环境无法实跑上述用例的断言体。另用不入库的临时 import 占位桩自查测试逻辑得到 5 passed；该结果不替代真实 langgraph，也不计入验收通过。

CI 口径（与本地分开）：锁定 `agent` extra 的 `test` job 与双应用 `release-containers` job 须在最终候选 SHA 上实际执行；本卡不把任何既有 CI 编号写成本卡候选 CI。本地未实跑这两个 job，相关结果在 runner 推送后核实，当前标未核实。

## 6. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_recovery_report.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py
```

安装锁定 `agent` extra 的环境或 CI 中应实跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_recovery_report.py
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_interrupted_attempt.py
```

## 7. 未核实项

- 真实 langgraph 图执行路径（本地缺依赖，仅锁定环境或 CI 可核实）。
- 真实进程中断、PostgreSQL 事务与并发竞态。
- 锁定 `agent` extra 的 CI test job 与 release-containers job 在候选 SHA 上的结果。
- 真实模型、数据库、工具服务与 holdout 数据未触及。
