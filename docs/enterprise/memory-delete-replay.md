# EA-017 删除后旧会话重放保护（来源删除标记）

> 分支：`sol/ea-017-memory-replay-guard`
> 基准：`38c357eb686b66c19f55244f8fbfb3974eadf5b5`（EA-016F 候选；认领时 `HEAD` 与卡面一致）
> 本卡（EA-017H）分支：`sol/ea-017h-memory-replay-guard-fixes`；基准：`9cf86b70`（EA-017 候选，产品改动基准为 `38c357eb`）
> 日期：2026-12-25
> 卡面模型：`deepseek-v4.1-flash`（执行方按卡面指定；本轮未调用任何模型服务）
> 范围：EA-017 修改 `memory/store.py`、`api.py`、`agents/sessions.py`、专项测试、本文件与 `033-tiered-memory.md`；本卡（EA-017H）仅修订专项测试与本文件，未改产品代码、依赖、`uv.lock`、部署配置或真实数据库。
> 贡献归属：EA-017 实现与本卡退修、测试和文档均由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核。

## 1. 结论

修前缺陷须按路径区分，不能笼统写成“都会重建”：

- **已复现重建（EA-016/EA-016F 本地实跑）**：显式 `DELETE` 只物理删除单行，没有留下删除痕迹；`POST /agent/memories/sessions` 以同一 `(owner_id, thread_id, run_id)` 重放时会把已删内容以新 ID 写回（删目标事实保留摘要→重建目标事实；删摘要+目标事实→两层都重建）。
- **EA-016 未测、本卡补证（受控分支）**：任务入口 `POST /agent/tasks`（记忆来源 `thread=task:<task_id>`、`run_id=task_id`）在 EA-016 中未覆盖。本卡用工作流替身固定运行时构造的合成 `task_id` 实跑 4 组合（删目标事实保留摘要 / 删摘要+目标事实 × `completed` / `partial`），确认删除冲突触发 `MemorySourceDeletedError` 且被局部跳过，响应仍返回原报告、目标与摘要均不重建、未删对照不变；另注入非删除异常确认返回 `500 internal_error`、不伪成功。该固定 ID 仅用于受控分支覆盖，**不声称真实工作流会自动复用 `task_id`**。
- **不得列为已复现重建**：已有报告 `resume` 且保留摘要（只删目标事实）时，修前 `SessionService._record_memory` 的 `has_episodic` 守卫会在摘要仍存在时直接返回，**不会重建**目标事实（静态推断；EA-016 与本地本轮均因缺 `langgraph` 未实跑）。只有“删摘要+目标事实”的 `resume` 在修前静态推断会重建两层，同样未在本地实跑。

EA-017 在本地 SQLite 增加最小来源删除标记，并让写入在同一事务内检查该标记：

- 成功删除自己的记忆行时，与删除同事务写入 `(owner_id, thread_id, run_id)` 的稳定摘要；语义行取 `source_thread_id/source_run_id`，情景摘要取自身 `thread_id/run_id`。
- 已标记来源的会话写入被原子阻止：显式 `POST /agent/memories/sessions` 返回脱敏 `409`（`error.code=memory_source_deleted`，提示使用新的 `run_id`）；自动 `resume` 与任务记录路径只对该冲突跳过记忆写入，正常返回报告（任务入口的冲突触发、报告返回与非删除异常传播由本卡新增用例实跑覆盖）。
- 未删除的正常重复请求保持原有 `201` 与稳定 ID；保留的摘要、对照事实、其他层与其他 owner 不受影响；显式新 `run_id` 可以重新供述。

边界与限制：这是**来源级重放保护**，不是全局遗忘。保留摘要仍可能被检索到并包含被删事实的字面内容；标记不跨来源、跨 owner/thread/run 生效；旧版本不读取标记，旧库不补写历史删除记录；显式新 `run_id` 可重新供述，且既有跨 run 去重可能复用其他 run 的有效事实行。

## 2. 来源删除标记

### 2.1 表结构与摘要

```sql
CREATE TABLE IF NOT EXISTS deleted_memory_sources (
    source_digest TEXT PRIMARY KEY,
    deleted_at TEXT NOT NULL
);
```

- `source_digest = SHA-256("enterprise-memory-source-v1\0" || 8字节长度前缀 || UTF-8(owner_id) || ... )`，按 `(owner_id, thread_id, run_id)` 顺序对三元组做无歧义编码后求摘要。
- 表中不保存 owner/thread/run 原文、事实值、摘要文本、memory_id 或令牌；`source_digest` 为主键，保证同一三元组唯一。
- `CREATE TABLE IF NOT EXISTS` 仅做非破坏性建表；旧库打开时自动补建空表，不扫描、不回填历史删除记录。
- 标记只写本地 SQLite，不进入 git，也不操作用户实际库；本轮所有测试使用临时合成 SQLite 文件。

### 2.2 写入与事务边界

- `SQLiteMemoryStore.delete(owner_id, memory_id)` 在 `BEGIN IMMEDIATE` 事务内定位并删除属于该 owner 的行；删除成功后调用 `INSERT OR IGNORE` 写标记，二者同事务提交。标记写入失败会使删除一并回滚。
- 重复删除、越权删除、不存在的 ID 不删除任何行，也不生成标记。
- `record_session`、`save_session`、`add_fact` 在 `BEGIN IMMEDIATE` 后、任何写入前检查标记；检查与写入在同一锁与同一事务内完成，不存在“先查再脱锁写”的窗口。冲突时整个会话写入回滚，不留下半条 episodic 或 semantic 记录，保留 EA-015 的整体回滚语义。

### 2.3 持久化范围、成本与局限

- **范围**：仅阻止同一 `owner_id + thread_id + run_id` 的后续写入重建；同一线程的其他 `run_id`、其他 owner、其他线程不受影响。
- **持久化与成本**：标记持久化在本地 SQLite，每个被删除来源三元组占一行（64 位十六进制摘要 + 时间戳），随删除来源数量线性增长；当前不设过期或清理任务。
- **旧版本**：旧代码不读取 `deleted_memory_sources`，仍会按旧行为重放；升级后旧库无需迁移即可读取该表。
- **跨 run 去重**：新 `run_id` 允许重新供述；若其他 run 仍有相同 `fact_key + content` 的有效事实，现有 `_add_fact_locked` 去重逻辑可能复用该行，这是既有跨来源去重语义，不是标记失效。
- **非全局遗忘**：标记不删除保留的摘要、对照事实或其他层；被删事实的字面内容仍可能出现在未删摘要中并被检索到。

## 3. 行为矩阵与证据口径

证据按“本地实跑 / 锁定 CI / 静态推断”分列：`本地实跑` 指本轮断网临时 SQLite 实跑；`静态推断` 指本地缺 `langgraph` 未实跑、仅按代码路径推断，不能当作已复现；`锁定 CI` 需 runner 推送后在同一候选 SHA 上实跑，本轮未核实。

### 3.1 修后行为（删除后）

| 路径 | 删除态 | 修后重放结果 | 证据 |
| --- | --- | --- | --- |
| API `POST /memories/sessions` | 删目标事实，保留摘要 | 返回脱敏 `409 memory_source_deleted`；两次重放均不重建目标事实，摘要原 ID 与对照事实不变 | 本地实跑（EA-017 / 本卡沿用） |
| API `POST /memories/sessions` | 删摘要 + 目标事实，保留对照事实 | 返回脱敏 `409`；摘要与目标事实均不重建，对照事实不变 | 本地实跑 |
| API `POST /memories/sessions` | 只删摘要，保留目标与对照事实 | 返回脱敏 `409`；摘要不重建，两条 semantic 不变 | 本地实跑 |
| 任务入口 `POST /agent/tasks`（工作流替身固定合成 `task_id`，受控分支） | 删目标事实，保留摘要 | `200` 返回原报告；`MemorySourceDeletedError` 触发并被局部跳过；两次重放不重建目标，摘要与对照事实不变 | 本地实跑（本卡 4 组合 × 2 次重放） |
| 任务入口 `POST /agent/tasks`（同上） | 删摘要 + 目标事实，保留对照事实 | `200` 返回原报告；删除冲突被局部跳过；两次重放不重建摘要与目标，对照事实不变 | 本地实跑（本卡 4 组合 × 2 次重放） |
| 任务入口 `POST /agent/tasks` | 注入非删除异常 | 返回 `500 internal_error`，不伪成功；移除故障后重试成功写入 | 本地实跑（本卡） |
| 已有报告 `resume` | 删目标事实，保留摘要 | 报告正常返回；修前 `has_episodic` 守卫已跳过重建，修后仍不重建目标事实 | 静态推断（本地缺 `langgraph` 未实跑） |
| 已有报告 `resume` | 删摘要 + 目标事实，保留对照事实 | 报告正常返回；`record_session` 命中删除冲突并被局部捕获，摘要与目标事实均不重建 | 静态推断（本地缺 `langgraph` 未实跑） |
| 已有报告 `resume` | 只删摘要，保留目标与对照事实 | 报告正常返回；摘要不重建，semantic 不变 | 静态推断（本地缺 `langgraph` 未实跑） |

### 3.2 修前重建口径（不得混淆）

| 路径 | 删目标事实保留摘要 | 删摘要 + 目标事实 | 证据 |
| --- | --- | --- | --- |
| API `POST /memories/sessions` | 重建目标事实（新 ID） | 两层均重建 | EA-016/EA-016F 本地实跑 |
| 任务入口 `POST /agent/tasks` | EA-016 未测；本卡红绿对照显示旧基准重建 | 同左 | 本卡红绿对照本地实跑（旧基准 exit 1） |
| 已有报告 `resume` | **不重建**（`has_episodic` 守卫） | 静态推断会重建两层 | 静态推断（本地缺 `langgraph` 未实跑） |

其他对照（均为本地实跑）：

- **正常幂等**：未删除的同一请求重复提交保持 `201`、相同 episodic/semantic ID，不产生标记。
- **显式新 run**：使用新 `run_id` 可重新写入；旧 `run_id` 仍返回 `409`，新 `run_id` 重复提交保持稳定 ID。
- **owner 隔离**：owner A 删除并标记后，owner B 使用相同 `thread_id/run_id` 仍可正常重放/写入；双方删除生成不同摘要标记。
- **失败回滚**：注入标记表插入失败时，删除行仍在、标记数为 0；移除故障后重试删除成功并生成一条标记。
- **旧库打开**：无 `deleted_memory_sources` 的旧库可直接打开，已有行不变，标记表为空；删除一行后才生成一条标记，不补写历史。

## 4. 测试与实测证据

### 4.1 环境

- CPython 3.11.15（项目 `.venv`，由 `uv` 按 `requires-python >=3.11,<3.12` 创建）。
- 断网运行（`--offline` + `UV_CACHE_DIR=/tmp/uv-cache`）；仅使用临时 SQLite、合成账号与确定性 `RuleBasedMemoryExtractor`，未调用模型、Ollama、Postgres 或任何外部服务。
- 实际模型：按卡面 `deepseek-v4.1-flash` 执行；未调用模型推理服务。

### 4.2 卡面专项

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_delete_replay.py
```

- 结果：**14 passed, 3 skipped**，退出码 **0**（0.36s）。另以 `uv run --offline pytest -q tests/unit/test_memory_delete_replay.py` 复核，同样为 **14 passed, 3 skipped**、退出码 **0**（0.51s）。
- 本地通过的 14 条：既有 9 条（三条 API 重放、owner 隔离、正常幂等、显式新 run、标记失败回滚、直接写入守卫、旧库打开不回填）+ 本卡新增 5 条（任务入口 4 组合 × 2 次重放、任务入口非删除异常传播 1 条）。
- 跳过 3 条（均为 `resume` 路径）：`test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild`、`test_resume_replay_after_deleting_summary_and_fact_does_not_rebuild`、`test_resume_replay_after_deleting_summary_only_does_not_rebuild`；原因均为 `pytest.importorskip("langgraph.graph")`，本地默认环境无 `langgraph`。
- 夹具说明：任务入口用例的固定合成 `task_id` 在运行时由 `uuid.UUID(int=...)` 构造；源码、文档与本回执均不含 UUID 形态或 32 位以上连续十六进制夹具字面量。该 ID 仅用于受控分支覆盖，不声称真实工作流会自动复用 `task_id`。

### 4.3 回归（原子写入 / 重开 / 分级记忆）

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py
```

- 结果：**30 passed, 9 skipped**，退出码 **0**（0.41s），与修复前基线一致，不回退。
- 跳过 9 条：`test_memory_write_recovery.py` 7 条（6 条参数化 + 1 条 resume）、`test_tiered_memory.py` 2 条，均因缺 `langgraph`；`test_memory_reopen.py` 全部通过。

### 4.4 锁定 extra 与未核实项

- 尝试离线锁定 extra：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_memory_delete_replay.py`。退出码 **1**，解析阶段即失败：`pyarrow==26.0.1`（`streamlit==1.67.0` 依赖）的 macOS arm64 cp311 wheel 不在本地缓存，断网无法下载；本地同时缺 `langgraph`。按卡面未联网安装、未临时安装、未改 `uv.lock`。
- 因此 **resume 三条用例与锁定 extra 关键路径在本轮本地未实跑（未核实）**；同版 CI 结果需 runner 推送后在候选 SHA 上实跑，本轮断网无法查询，不引用未核实的 CI 编号。
- 未验证边界：真实 Postgres / `SessionStore`、多进程并发删除与重放、断电/WAL 崩溃恢复、真实数据与真实 LLM 抽取、真实工作流是否自动复用 `task_id` 均未验证。

### 4.5 红绿对照（任务入口业务断言）

使用本卡新增的 `test_task_entry_replay_after_delete_returns_report_without_rebuild`（模块顶层不导入 `MemorySourceDeletedError`，冲突检测按异常类名）分别对旧基准 `38c357eb` 与修后代码运行。旧基准源码通过 `git archive 38c357eb` 解到临时目录，`PYTHONPATH` 指向旧 `src`。

```bash
OLD=$(mktemp -d /tmp/ea017h-old.XXXXXX) && git archive 38c357eb | tar -x -C "$OLD"
PYTHONPATH="$OLD/src" UV_CACHE_DIR=/tmp/uv-cache .venv/bin/python -m pytest -q \
  tests/unit/test_memory_delete_replay.py \
  -k test_task_entry_replay_after_delete_returns_report_without_rebuild -p no:cacheprovider
UV_CACHE_DIR=/tmp/uv-cache .venv/bin/python -m pytest -q \
  tests/unit/test_memory_delete_replay.py \
  -k test_task_entry_replay_after_delete_returns_report_without_rebuild -p no:cacheprovider
```

- **红灯（旧基准 `38c357eb`）**：退出码 **1**，`4 failed, 13 deselected`。失败在业务断言 `_layer_state(...) == after_delete`：重放把已删目标 semantic / 摘要以新随机 ID 重建（`delete-fact-only` 与 `delete-summary-and-fact` × `completed`/`partial` 四组合全失败），不是导入错误或跳过。
- **绿灯（修后）**：退出码 **0**，`4 passed, 13 deselected`。

### 4.6 证据分列

- **本地实跑**：卡面专项 `14 passed, 3 skipped`（exit 0）；三组回归 `30 passed, 9 skipped`（exit 0）；任务入口 4 组合 × 2 次重放与 1 条非删除异常传播（exit 0）；红绿对照（旧基准 4 failed / exit 1，修后 4 passed / exit 0）。
- **锁定 CI**：本轮 `network: false` 且本地缺锁定 extra 缓存，**未核实**；需 runner 推送后在候选 SHA 上由 CI 实跑 `--locked --extra course --extra agent`，重点补 `resume` 3 条与锁定 extra 关键路径。
- **静态推断**：`resume` 路径的修前/修后行为（含“保留摘要时不重建”与“删摘要+目标事实修前静态推断会重建”）、真实工作流是否复用 `task_id`（不声称会复用）、跨 run 去重与未删摘要的检索风险。

## 5. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py
```

在具备锁定 `course`/`agent` extra 的 CI 环境：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_memory_delete_replay.py
```

红绿对照（旧基准 `38c357eb` 与修后）：

```bash
OLD=$(mktemp -d /tmp/ea017h-old.XXXXXX) && git archive 38c357eb | tar -x -C "$OLD"
PYTHONPATH="$OLD/src" UV_CACHE_DIR=/tmp/uv-cache .venv/bin/python -m pytest -q \
  tests/unit/test_memory_delete_replay.py \
  -k test_task_entry_replay_after_delete_returns_report_without_rebuild -p no:cacheprovider
UV_CACHE_DIR=/tmp/uv-cache .venv/bin/python -m pytest -q \
  tests/unit/test_memory_delete_replay.py \
  -k test_task_entry_replay_after_delete_returns_report_without_rebuild -p no:cacheprovider
```

## 6. 改动文件

本卡（EA-017H，基于 `9cf86b70`）仅修改：

- `tests/unit/test_memory_delete_replay.py`：新增任务入口冲突 4 组合（各重放两次）与非删除异常传播 1 条；新异常类改为用例内惰性导入，便于旧基准红绿对照。
- `docs/enterprise/memory-delete-replay.md`：纠正修前矩阵口径，补任务入口实测矩阵、红绿对照与证据分列。

EA-017 产品改动（已随候选 `9cf86b70` 提交，本卡未改）：

- `src/enterprise_rag/apps/enterprise_agent/memory/store.py`：`deleted_memory_sources` 表、摘要函数、事务内删除标记与写入守卫、`MemorySourceDeletedError`。
- `src/enterprise_rag/apps/enterprise_agent/api.py`：脱敏 `409 memory_source_deleted` 异常处理；任务记录路径局部跳过删除冲突。
- `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py`：自动 `resume` 路径局部跳过删除冲突，不吞其他异常。
- `docs/enterprise/033-tiered-memory.md`：行为、边界与局限说明。
