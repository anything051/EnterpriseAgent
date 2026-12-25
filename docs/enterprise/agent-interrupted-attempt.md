# EA-024 Agent 工具调用中断恢复核查（已 reserve 未落结果）

日期：2026-12-26
分支：`sol/ea-024-agent-interrupted-attempt`
基线：EA-023 双审合并提交（完整 SHA 见执行回执）
新增文件：`tests/unit/test_agent_interrupted_attempt.py`、`docs/enterprise/agent-interrupted-attempt.md`

## 1. 核查目标与边界

本卡只新增断网合成单元测试与核查文档，不改产品代码、依赖、配置或数据库结构。测试使用只读工具替身与记录型内存 store，实际调用 `CoordinatedRun.execution_key` 和 `CoordinatedRun._journaled`，并保留真实的 `workflow.authorized_arguments` 参数校验与 `EVIDENCE` 证据校验。

核查对象是合法中断状态：`attempts` 行已经 reserve，但 `audit` 与 `evidence` 均未落。重点验证补记 `interrupted`、重试上限、证据复用、重试关闭、额度耗尽与相同执行键更换 `call_id` 拒绝，不把未完成尝试记作成功。

## 2. 核查矩阵（测试断言）

下表记录每个用例对工具调用数、reserve/finish 顺序、attempt、审计码与证据的断言。`job-sale-a` 为短合成证据 ID。

| 场景 | 初始 journal 行 | 工具调用数 | reserve / finish 顺序 | attempt、审计码与证据 | 结果 |
| --- | --- | --- | --- | --- | --- |
| `retry=True`，attempt 1 已 reserve 未落，首次进入 | `1: audit=None, evidence=None` | 1 | `finish(1, interrupted)` → `reserve(2)` → `finish(2, ok)` | `1: failed/interrupted/evidence=None`；`2: ok/ok/evidence=job-sale-a` | 返回 `job-sale-a` 证据 |
| 同一 run 再次进入，已存在成功证据 | `1: interrupted`；`2: ok + evidence` | 0（累计仍为 1） | 无新增 reserve/finish | `1: failed/interrupted/evidence=None, reused=False`；`2: ok/ok/evidence=job-sale-a, reused=True` | 复用已校验证据，工具不再执行 |
| `retry=False`，attempt 1 已 reserve 未落 | `1: audit=None, evidence=None` | 0 | 仅 `finish(1, interrupted)` | `1: failed/interrupted/evidence=None` | 返回 `None`，不新增 attempt 2 |
| 防御性上限：人工预置两条均已 reserve 未落，额度已尽 | `1`、`2` 均为 `audit=None, evidence=None`（测试人工预置，非正常串行路径可达） | 0 | `finish(1, interrupted)` → `finish(2, interrupted)` | `1`、`2` 均为 `failed/interrupted/evidence=None` | 不新增 attempt 3，返回 `None` |
| `retry=True`，attempt 1 未落，attempt 2 执行报 `sql_timeout` | `1: audit=None, evidence=None` | 1 | `finish(1, interrupted)` → `reserve(2)` → `finish(2, sql_timeout)` | `1: failed/interrupted/evidence=None`；`2: failed/sql_timeout/evidence=None` | 不新增 attempt 3，返回 `None` |
| 相同 execution key 更换 `call_id` | `1: audit=None, evidence=None, call_id=job-call-a` | 0 | 无 reserve/finish | 原行保持 `audit=None, evidence=None` | 抛出 `ToolFailure("already_attempted")`，不发生写入 |

关键约束：只有带已落证据的行会进入复用分支；所有 `interrupted` 与 `sql_timeout` 行均为 `status="failed"`、`evidence=None`，对应返回值也为 `None`。成功证据再次进入时只标记 `reused=True`，不增加工具调用或 journal 写入。

上表中“两条均已 reserve 未落”是人工同时预置两条未完成行的防御性上限测试，用于覆盖额度耗尽分支；正常串行路径总是先 `finish(1)` 再 `reserve(2)`，不能据此推断正常路径可达两条同时未完成的状态。其余中断恢复用例均为单条已预留未完成行。

## 3. 只读重试边界与未验证项

- journal 先 reserve 再执行工具，完成后才 finish；因此 reserve 前崩溃没有 journal 行，reserve 后、finish 前崩溃会留下 `audit=None, evidence=None` 的行。仅凭该记录无法区分“工具从未执行”与“工具已执行但结果未落”。
- `_journaled` 对这类行补记 `interrupted`，并在 `retry=True` 且预算未耗尽时最多新增 attempt 2。该行为依赖工具只读，属于可重放的至多一次重试，不是 exactly-once 保证。
- 本卡未验证真实进程崩溃、PostgreSQL 事务或并发竞态、真实数据库、真实模型、网络服务或 holdout 数据；也未修改产品实现。本次核查未观察到需要单独上报的产品缺陷。

## 4. 本地实测与回归

环境：CPython 3.11.15；`.venv` 由 `uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。本地离线缓存缺少可选依赖 `langgraph`，因此依赖它的用例按既有 `importorskip` 机制跳过，未临时安装或修改锁文件。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py` | 5 skipped（缺 `langgraph`） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/integration/test_agent_resume.py` | 1 skipped（缺 `langgraph.checkpoint.postgres`；既有模块级 `importorskip` 导致无已收集用例） | 5 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_tiered_memory.py` | 13 passed, 2 skipped（缺 `langgraph`） | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_owner_lifecycle.py` | 1 passed | 0 |

锁定 `agent` extra 的 CI 用例本次本地未实跑，不能用本地跳过结果代替。`.github/workflows/ci.yml` 未修改；runner 推送后需核对锁定 `extra` 的 `test` job 与双应用 `release-containers` job 均实际执行。

## 5. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_interrupted_attempt.py
```

安装锁定 `agent` extra 的环境或 CI 中应逐项实跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_agent_interrupted_attempt.py
```

## 6. EA-023 文档勘误范围

仅修订 `docs/enterprise/memory-owner-lifecycle.md` 的实测矩阵与 viewer 口径，按实际断言收窄表述：

- A 行：viewer 仅断言对 A 已删 drop 语义 ID 的 GET/DELETE 为 404，不写成“对 A 记录读删均 404”。
- B 行：旧 A 凭据只断言读取/删除 A keep 语义 ID；B 对 A 的跨 owner 读删只覆盖 keep 语义/摘要 ID，drop 已删未复测；另断言 analyst B 删除 viewer 语义 ID 为 404。
- A 恢复行：A 对 B 的读删仅覆盖 B 的两条语义 ID，不扩写为全部记录。
- B 复开行：仅对 A 的 keep/drop 两个语义 ID 做 GET，均 404；未再测删除或摘要 ID。
- viewer 口径：逐项列明 A 初次、B、A 恢复三个阶段实际执行的列表、快照与 context 断言，并注明 B 复开未再核对 viewer。

未为排版改动该文档的其他内容。
