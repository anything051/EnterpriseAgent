# EA-014 记忆写入中断恢复核查（合成临时库、故障注入）

> 分支：`sol/ea-014-memory-write-recovery`
> 基准：`c1f4529388e427832e1499b351ec55b7ec3b0694`
> 日期：2026-12-25
> 范围：仅新增 `tests/unit/test_memory_write_recovery.py` 与本文件；未修改产品代码、依赖、真实库或部署配置。
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自执行或复核。

## 1. 核查目标与方法

本任务核查 EnterpriseAgent 记忆写入在**中途抛错后**的残留状态与重试语义，重点是
`agents/sessions.py` 的 `SessionService._record_memory` 中 `has_episodic` 提前返回与直接
`MemoryService.record_session` 重试两条路径的差异。

- 数据库：pytest `tmp_path` 下的真实 SQLite 文件，合成 owner（`synthetic-recovery-owner-*`）、合成会话文本与固定 UTC 时间 `T0=2026-06-01T09:00:00Z`；不接触真实用户库、holdout、敏感数据或外部服务。
- 故障注入：测试替身包装 `SQLiteMemoryStore.add_fact`，在第 1 次或第 2 次事实写入**委派前**抛 `InjectedFault`（`RuntimeError` 子类）。两个注入点分别成测。
- 每次注入后 `store.close()`，再用全新 `SQLiteMemoryStore`/`MemoryService` 重开同一文件，逐项断言 episodic/semantic 实际残留。
- 重试：同一 owner/thread/run、同一 `occurred_at=T0` 连续调用两次，核对条数、有效值、来源、`supersedes`/`superseded_by`/`invalidation_reason`。
- 写入顺序（静态）：`record_session` 先 `save_session`（episodic，独立事务提交），再逐个 `add_fact`（每个事实一个独立事务提交）。二者之间无跨表事务，故中途异常必然留下已提交的 episodic 及部分事实。

## 2. 实测结果（合成临时库、受控故障）

### 2.1 两个注入点的异常传播与重开残留

| 注入点 | 异常是否传播 | 重开后 episodic | 重开后 semantic（含 inactive） | 具体残留 |
| --- | --- | --- | --- | --- |
| 第 1 条事实写入前 | 是（`InjectedFault` 未被吞） | 1 条 | 0 条 | 仅 episodic 摘要（含 "Alice"），无任何事实 |
| 第 2 条事实写入前 | 是（`InjectedFault` 未被吞） | 1 条 | 1 条 | 第 1 条事实 `identity:name`=`Alice` 已提交且 `active=True`，`source_session="thread-recovery/run-recovery"`，`source` 前缀正确；第 2 条 `preference:response_style` 缺失 |

对应用例：`test_fault_before_first_fact_propagates_and_leaves_episodic_only`、
`test_fault_before_second_fact_propagates_and_leaves_first_fact_only`。

### 2.2 直接 `record_session` 重试两次

在 1 条或 0 条事实残留后重开，用相同 `(owner, thread, run, occurred_at)` 连续调用
`record_session` 两次：

- episodic：仍 1 条，两次返回相同 `memory_id`（`save_session` 命中已有行）。
- semantic：2 条且均 `active=True`，`fact_key` 为 `identity:name`（`Alice`）与
  `preference:response_style`（`以后回答风格是简洁`）。
- 无重复、无覆盖、无冲突历史：`list_semantic(include_inactive=True)` 仅 2 条，
  `supersedes`/`superseded_by`/`invalidation_reason` 均为 `None`，`superseded=[]`。
- 来源正确：两条事实 `source_session="thread-recovery/run-recovery"`，`source` 以
  `thread:thread-recovery/run:run-recovery/semantic:` 开头，`occurred_at==T0`。

结论：`record_session` 重试具备幂等补齐能力——`add_fact` 先按
`(owner, source_thread, source_run, fact_key, content)` 查重，命中即返回原行；因此缺失的事实会被补齐，已存在的事实不会重复插入或触发冲突历史。

对应用例：`test_direct_record_session_retry_twice_repairs_and_dedups`、
`test_direct_record_session_retry_after_first_fact_fault_repairs_all`。

### 2.3 另一 owner 隔离（同 thread/run）

owner A 在第 2 条事实注入失败后残留 1 条 episodic + 1 条 semantic（`Alice`）；owner B 使用**相同** `thread-recovery`/`run-recovery` 写入（`Bob` + `详细`）：

- `has_episodic(OWNER_A, thread, run)=True`，`has_episodic(OWNER_B, thread, run)=False`（按 owner 隔离）。
- B 写入成功：A 保持 1 episodic + 1 semantic（`identity:name`=`Alice`）；B 为 1 episodic + 2 semantic（`identity:name`=`Bob`、`preference:response_style`=`以后回答风格是详细`）。
- 两侧 `memory_id` 集合互不相交；`context()` 读取互不串入对方内容；两侧无 inactive 行，同 `fact_key` 跨 owner 不触发覆盖。

对应用例：`test_owner_isolation_after_partial_write_same_thread_and_run`。

## 3. `has_episodic` 路径结论（静态 / 受控实测 / 未验证分列）

### 静态路径分析

- `has_episodic` 全仓唯一调用方：`src/enterprise_rag/apps/enterprise_agent/agents/sessions.py:334`，位于 `SessionService._record_memory`。
- `_record_memory` 逻辑：若 `memory_service.store.has_episodic(owner, thread, run)` 为真则**直接返回**，不再调用 `record_session`。即只要 episodic 已落库，后续任何语义事实的补齐都会被跳过。
- `_record_memory` 的调用点：`SessionService._run` 中两处——(a) `resume` 时 `row["report"] is not None` 的分支（`sessions.py:292`）；(b) `graph.invoke` 完成后（`sessions.py:318`）。由于 `save_report` 在 `_record_memory` 之前，若 `_record_memory` 中途抛错，下一次 `start`/`resume` 会走到分支 (a)，此时 episodic 已存在，`_record_memory` 提前返回，run 表现为完成但事实永久缺失。

### 受控实测（已实际执行）

在 `_record_memory` 直接入口上注入故障并重开，实测确认缺陷：

| 场景 | 注入 | 首次 `_record_memory` 后（重开） | 再调 `_record_memory` 两次后 | 改走 `record_session` 重试后 |
| --- | --- | --- | --- | --- |
| 第 2 条事实前失败 | `InjectedFault` 传播 | episodic 1 + semantic 1（`identity:name`） | episodic 1 + semantic **仍为 1**，无异常、无补齐 | episodic 1 + semantic 2，无 inactive |
| 第 1 条事实前失败 | `InjectedFault` 传播 | episodic 1 + semantic 0 | episodic 1 + semantic **仍为 0** | 未在用例内再测（同 2.2 路径可补齐） |

无残留时（基线）：`_record_memory` 调用两次仍为 episodic 1 + semantic 2，第二次因 `has_episodic` 提前返回。

对应用例：`test_record_memory_skips_fact_repair_when_episodic_residue_exists`、
`test_record_memory_skips_all_facts_when_fault_hit_first_fact`、
`test_record_memory_writes_once_and_skips_repeat_without_residue`。

**结论（已实测）**：中断残留 episodic 记录时，`_record_memory` 的 `has_episodic` 提前返回会**跳过事实修复**，且不抛异常、不返回错误；直接 `record_session` 重试则能幂等补齐。两条路径语义不一致。

### 未验证入口

以下调用链**未实际执行**，仅由静态路径分析推断，不作为实测结论外推：

- `SessionService._run` → `start`/`resume` → `_record_memory` 的完整编排（含 `SessionStore` checkpoint、`save_report` 顺序、LangGraph 持久化与重入）。本轮只直接调用 `_record_memory`，未跑 `_run` 编排；该入口需 `agent` extra（`langgraph`）及 Postgres/SQLite checkpoint 装配。
- API 层 `create_enterprise_app` 的 `record_session` 封装（`api.py:202/295`）在中断场景下的行为。
- 并发写、多进程竞争、真实进程崩溃（SIGKILL/断电）后 WAL 恢复。

## 4. 下一项修复候选（仅登记，本卡不改产品代码）

**候选缺陷**：`_record_memory` 的 `has_episodic` 守卫只判断 episodic 是否存在，无法区分「整次写入完整成功」与「episodic 已写、事实部分缺失」的中断残留；重入时静默跳过事实修复，导致记忆永久不完整且无告警。

**最小复现**（合成临时库，约 12 行）：

```python
from pathlib import Path
from datetime import datetime, timezone
from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService
from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore

store = SQLiteMemoryStore(Path("/tmp/ea014-repro.sqlite3"))
service = object.__new__(SessionService); service.memory_service = MemoryService(store)
task = TaskInput(kind="sales", question="我叫 Alice。请记住：以后回答风格是简洁。")
report = AgentReport(task_id=__import__("uuid").uuid4(), status="completed", stop_reason="done",
    sections=[], evidence=[], missing_tools=[], audit=[], model_calls=0, dropped_calls=0,
    elapsed_ms=0.0, input_tokens=None, output_tokens=None)
original = store.add_fact; n = [0]
def flaky(*a, **k):
    n[0] += 1
    if n[0] == 2: raise RuntimeError("injected")
    return original(*a, **k)
store.add_fact = flaky
try: service._record_memory("owner", "t", "r", task, report)
except RuntimeError: pass
store.add_fact = original
service._record_memory("owner", "t", "r", task, report)   # 提前返回，不补齐
print(len(store.list_semantic("owner")))                 # 实测输出 1，期望 2
```

**修复方向（待另派卡确认范围）**：让 `_record_memory` 重试不再以 `has_episodic` 作为唯一完成判据（例如统一走幂等 `record_session`，或在 episodic 存在时仍补齐语义事实），并为 `_run` 编排层补一条故障注入集成测试。具体方案与改动范围待证据确定后另派，不在本卡实施。

## 5. 运行与测试记录

环境：Python 3.11.15，项目 `.venv`，断网（`UV_CACHE_DIR=/tmp/uv-cache`）。

- 卡面测试：`uv run pytest -q tests/unit/test_memory_write_recovery.py`
  - 结果：**8 passed**（退出码 0）。
  - 说明：`SessionService` 相关 3 条用例依赖可选 `agent` extra（`langgraph`）。本机离线环境下用缓存中的 `langgraph==1.3.4`、`langgraph-checkpoint==4.4.1`、`langgraph-prebuilt==1.1.3`、`langgraph-sdk==0.3.14`、`ormsgpack==1.13.1` 临时安装后实测（`uv.lock` 固定的是 `langgraph==1.2.23`，本轮未改依赖；`_record_memory` 不触碰 langgraph API，但版本差异如实记录）。
  - 在**无** `agent` extra 的环境中重跑同一文件：**5 passed, 3 skipped**（3 条 `_record_memory` 用例因 `pytest.importorskip("langgraph.graph")` 跳过，与仓库既有 `test_tiered_memory.py` 约定一致）。CI 使用 `uv run --locked --extra course --extra agent pytest -m 'not live'`，会执行全部 8 条。
- 回归：
  - `uv run pytest -q tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py` → **24 passed**（退出码 0）。
  - 未运行全量测试；未联网、未调用模型或外部服务。

## 6. 证据等级与边界

### 已实测（合成临时库受控故障）

- 上述 8 条用例覆盖：两注入点异常传播、重开残留逐项断言、直接 `record_session` 重试两次的幂等/去重/来源、跨 owner 同 thread/run 隔离、`_record_memory` 提前返回跳过事实修复及其与 `record_session` 的对照。

### 未验证 / 不外推

- **不宣称断电恢复**：本轮仅验证应用层受控异常 + `store.close()` 正常关闭后重开；未验证 SIGKILL、断电、磁盘 I/O 失败、WAL 未 checkpoint/损坏等场景。
- **不外推真实库**：全部使用 `tmp_path` 合成 owner 与合成文本；未接触生产/真实用户库。
- **不外推并发**：未验证多线程/多进程并发写同一 `(owner, thread, run)` 或并发重试。
- **不外推整机重启**：未验证操作系统重启后 SQLite 文件与锁状态。
- **未验证 `_run` 编排入口**：见第 3 节「未验证入口」。

## 7. 待审清单

- 新增：`tests/unit/test_memory_write_recovery.py`（8 条用例）
- 新增：`docs/enterprise/memory-write-recovery.md`（本文件）
- 未修改：产品代码、依赖、`uv.lock`、真实数据、其他文档。
