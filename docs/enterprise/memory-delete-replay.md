# EA-017 删除后旧会话重放保护（来源删除标记）

> 分支：`sol/ea-017-memory-replay-guard`
> 基准：`38c357eb686b66c19f55244f8fbfb3974eadf5b5`（EA-016F 候选；认领时 `HEAD` 与卡面一致）
> 日期：2026-12-25
> 卡面模型：`deepseek-v4.1-flash`（执行方按卡面指定；本轮未调用任何模型服务）
> 范围：仅修改 `memory/store.py`、`api.py`、`agents/sessions.py`、专项测试与本文件、`033-tiered-memory.md`；未改依赖、`uv.lock`、部署配置或真实数据库。
> 贡献归属：本轮实现、测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核。

## 1. 结论

EA-016/EA-016F 记录的缺陷是：显式 `DELETE` 只物理删除单行，没有留下删除痕迹；同一 `(owner_id, thread_id, run_id)` 的旧会话再次写入（显式 `POST /agent/memories/sessions` 或已完成报告的自动 `resume` / 任务记录路径）会把已删内容以新 ID 重建。

EA-017 在本地 SQLite 增加最小来源删除标记，并让写入在同一事务内检查该标记：

- 成功删除自己的记忆行时，与删除同事务写入 `(owner_id, thread_id, run_id)` 的稳定摘要；语义行取 `source_thread_id/source_run_id`，情景摘要取自身 `thread_id/run_id`。
- 已标记来源的会话写入被原子阻止：显式 `POST /agent/memories/sessions` 返回脱敏 `409`（`error.code=memory_source_deleted`，提示使用新的 `run_id`）；自动 `resume` / 任务记录路径只对该冲突跳过记忆写入，正常返回报告。
- 未删除的正常重复请求保持原有 `201` 与稳定 ID；保留的摘要、对照事实、其他层与其他 owner 不受影响；显式新 `run_id` 可以重新供述。

这是**来源级重放保护**，不是全局遗忘。保留摘要仍可能被检索到并包含被删事实的字面内容；不承诺跨来源、跨 run 或历史库的全局抹除。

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

## 3. 修复后行为矩阵

四条主组合（API / resume × 删目标事实保留摘要 / 删摘要+目标事实）均在删除前、关闭重开后重放前、重放两次后三个时点核对层状态、`source`、时间戳与目标查询。

| 路径 | 删除态 | 关闭重开后、重放前 | 重放结果 |
| --- | --- | --- | --- |
| API `POST /memories/sessions` | 删目标事实，保留摘要 | 摘要原 ID 与对照事实保留；目标 semantic 消失；目标查询仅返回 episodic 摘要 | 返回脱敏 `409 memory_source_deleted`；两次重放均不重建目标事实，状态不变 |
| API `POST /memories/sessions` | 删摘要 + 目标事实，保留对照事实 | 摘要层空；目标 semantic 消失；对照事实保留；目标查询为空 | 返回脱敏 `409`；摘要与目标事实均不重建，对照事实不变 |
| API `POST /memories/sessions` | 只删摘要，保留目标与对照事实 | 摘要层空；两条 semantic 保留；目标查询返回 semantic 目标 | 返回脱敏 `409`；摘要不重建，两条 semantic 不变 |
| 已有报告 `resume` | 删目标事实，保留摘要 | 摘要与对照事实保留；目标 semantic 消失 | 报告正常返回；`has_episodic` 命中，记忆写入跳过；两次 resume 不重建目标事实 |
| 已有报告 `resume` | 删摘要 + 目标事实，保留对照事实 | 摘要层空；对照事实保留；目标查询为空 | 报告正常返回；`record_session` 命中删除冲突并被局部捕获，摘要与目标事实均不重建 |
| 已有报告 `resume` | 只删摘要，保留目标与对照事实 | 摘要层空；两条 semantic 保留 | 报告正常返回；摘要不重建，semantic 不变 |

其他对照：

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
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py
```

- 结果：**9 passed, 3 skipped**，退出码 **0**（0.23s）。
- 本地通过的 9 条：三条 API 重放（删事实 / 删摘要+事实 / 只删摘要）、owner 隔离、正常幂等、显式新 run、标记失败回滚、直接写入守卫、旧库打开不回填。
- 跳过 3 条（均为 `resume` 路径）：`test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild`、`test_resume_replay_after_deleting_summary_and_fact_does_not_rebuild`、`test_resume_replay_after_deleting_summary_only_does_not_rebuild`；原因均为 `pytest.importorskip("langgraph.graph")`，本地默认环境无 `langgraph`。

### 4.3 回归（原子写入 / 重开 / 分级记忆）

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py
```

- 结果：**30 passed, 9 skipped**，退出码 **0**（0.32s），与修复前基线一致，不回退。
- 跳过 9 条：`test_memory_write_recovery.py` 7 条（6 条参数化 + 1 条 resume）、`test_tiered_memory.py` 2 条，均因缺 `langgraph`；`test_memory_reopen.py` 全部通过。

### 4.4 锁定 extra 与未核实项

- 尝试离线锁定 extra：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_memory_delete_replay.py`。失败原因：`pyarrow==26.0.1`（`streamlit` 依赖）的 macOS arm64 cp311 wheel 不在本地缓存，断网无法下载；本地同时缺 `langgraph`。按卡面未联网安装、未临时安装、未改 `uv.lock`。
- 因此 **resume 三条用例与同版 CI 锁定 extra 关键路径本地未实跑（未核实）**，待 runner 推送后由 CI 复核；本轮不把静态推断写成实跑结果。
- 真实 Postgres / `SessionStore`、多进程并发删除与重放、WAL 崩溃恢复、真实数据与真实 LLM 抽取均未验证。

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

## 6. 改动文件

- `src/enterprise_rag/apps/enterprise_agent/memory/store.py`：`deleted_memory_sources` 表、摘要函数、事务内删除标记与写入守卫、`MemorySourceDeletedError`。
- `src/enterprise_rag/apps/enterprise_agent/api.py`：脱敏 `409 memory_source_deleted` 异常处理；任务记录路径局部跳过删除冲突。
- `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py`：自动 `resume` 路径局部跳过删除冲突，不吞其他异常。
- `tests/unit/test_memory_delete_replay.py`：修复后断言与新增覆盖。
- `docs/enterprise/memory-delete-replay.md`、`docs/enterprise/033-tiered-memory.md`：行为、边界与局限说明。
