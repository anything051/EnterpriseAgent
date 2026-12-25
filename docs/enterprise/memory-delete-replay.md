# EA-016F 记忆删除后重放核查（三时点观测 / 固定时钟 / 证据分列）

> 分支：`sol/ea-016f-memory-delete-replay-fixes`
> 基准：`2bc3e0f3d63b0c36ddc2f0c3f7046f34e68c6776`（EA-016 退修前候选；其核查基准为 `acf9a267dc3500ab4c9e306885a14671a154266e`，`main` 未改动）
> 日期：2026-12-25
> 卡面模型：`deepseek-v4.1-flash`（执行方按卡面指定；未调用任何模型服务）
> 范围：仅修订 `tests/unit/test_memory_delete_replay.py` 与本文件；不修改产品代码、依赖、`uv.lock`、表结构或部署配置。
> 贡献归属：本轮修订、测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核。

## 1. 核查结论（限合成临时 SQLite + 进程内夹具）

在基准 `acf9a267dc3500ab4c9e306885a14671a154266e` 上，**重放会把已删除内容写回**；本卡在 `2bc3e0f3d63b0c36ddc2f0c3f7046f34e68c6776` 上补齐三时点观测与固定时钟断言：

- `POST /agent/memories/sessions` 相同请求重放：**两态都重建**。删目标事实保留摘要时，摘要 ID 不变、目标事实以**新 ID** 重建；删摘要 + 目标事实时，摘要与目标事实均以**新 ID** 重建；保留的对照事实 ID 始终不变。
- 已有报告 `resume` 重放：**删事实仅（摘要保留）不重建**（阴性结果）；**删摘要 + 目标事实时重建两层**（摘要与目标事实均以新 ID 重建，对照事实 ID 不变）。
- 两种路径下**旧 ID 均未复活**（DELETE 物理删除，重放插入的是新 UUID）；复活表现为「同内容以新 ID 回来」。
- 另一 owner 使用相同 `thread_id` / `run_id` 时，全程 ID、内容与目标查询结果不受 owner A 删除与重放影响。
- 删除单条事实不等于全局遗忘：保留的摘要/对照事实仍在，且 `context()` 仍可能从**保留摘要**中返回被删事实的字面内容——这是未删摘要仍在，不是事实层重建。
- 固定时钟下核对实际写入时间：API 路径 `occurred_at=T0`、`created_at=CLOCK_NOW`；resume 路径 `_record_memory` 不传 `occurred_at`，实际写入为 `occurred_at=created_at=CLOCK_NOW`，并非替身行中的 `started_at=T0`（本地缺 `langgraph`，该断言待锁定 CI 实跑）。

根因（静态推断，与 API 实测一致）：`MemoryService.record_session` 无条件走 `store.record_session`；`SQLiteMemoryStore._save_session_locked` 查不到已删 episodic 就以新 UUID 重插，`_add_fact_locked` 查不到已删事实就同样重插，表内没有删除墓碑。`SessionService._record_memory` 只用 `has_episodic` 守卫：摘要还在就提前返回（因此删事实不重建），摘要被删就重新进入写入并重建两层。

## 2. 核查口径与证据分列

### 2.1 四组合与三时点

- 两条重放路径，**分别独立建库**：
  1. API 路径：`POST /agent/memories/sessions`，同一 owner/thread/run 的完全相同请求体重放两次。
  2. 已有报告 resume 路径：`SessionService.resume` → `_run` → 已完成报告分支 → `_record_memory` 重放两次（使用合成 `SessionStore` 替身，真实 `SessionService` / `MemoryService` / 临时 SQLite）。
- 两态：
  1. 删目标事实（`preference:response_style`，内容「以后回答风格是简洁」），保留摘要与对照事实（`identity:name`，内容「Alice」）。
  2. 删摘要与目标事实，保留对照事实「Alice」。
- 四个组合（API / resume × 两态）都在以下三个时点观测：
  1. **删除前**；
  2. **关闭重开后且尚未重放**（新建 `SQLiteMemoryStore` / 新 `TestClient` 指向同一临时库）；
  3. **原请求重放两次后**。
- 每个时点核对：episodic/semantic 层状态、旧 ID 是否复活、同内容是否以新 ID 回来、目标查询 `context("回答风格是什么？")` 实际返回的 `tier`、`memory_id`、`source`、`content`。
- 摘要 `source` 固定为 `thread:{thread}/run:{run}/episodic:{memory_id}`，事实 `source` 固定为 `thread:{thread}/run:{run}/semantic:{memory_id}`；自动断言逐项核对，不以最终态倒推重开后中间态。
- 隔离对照：另一 owner 使用相同 `thread_id=thread-delete-replay`、`run_id=run-delete-replay`，写入不同合成标记（Bob / 详细），在删除前与重放后比对层状态和目标查询。

### 2.2 测试局部固定时钟（不改产品）

- `T0 = 2026-06-01T09:00:00Z`：作为 API 请求的 `occurred_at`，以及 resume 替身行的 `started_at`。
- `CLOCK_NOW = 2026-06-02T09:00:00Z`：测试通过 `monkeypatch` 替换 `enterprise_rag.apps.enterprise_agent.memory.service.datetime` 的 `now()`，只影响当前测试进程，不改产品代码。
- API 写入核对：`occurred_at == T0`、`created_at == CLOCK_NOW`；重放重建的新事实/新摘要同样按固定时钟写入。
- resume 写入核对：`occurred_at == created_at == CLOCK_NOW`，且不等于 `T0`；这区分了替身 `started_at` 与实际记忆写入时间。本地缺 `langgraph` 时该断言跳过，待 CI 实跑确认。

### 2.3 证据分列

- **独立观察的 API 样例**：§4 中的 UUID/内容是 EA-016 退修前一次本地独立观察的历史记录，用于说明形态；本轮自动断言不复用这些随机 UUID，只核不变量。
- **自动断言**：`tests/unit/test_memory_delete_replay.py` 固化四组合 × 三时点、固定时钟、隔离对照与显式新 run 重供；断言不依赖样例 UUID。
- **本地**：本轮实际执行卡面专项与三项回归；缺 `langgraph` 的 resume 用例本地跳过。
- **锁定 CI**：同版 CI 使用 `--locked --extra course --extra agent` 运行关键路径；本轮本地无法离线取得 `pyarrow`，未实跑，待 runner 推送后 CI 复核。
- **静态推断**：根因与 resume 路径的源码推演；resume 的本地结论不是实跑结果，不冒充 CI 证据。

## 3. 结果矩阵（四组合 × 三时点）

表中「新 ID」表示该层新 UUID；`source` 与 `content` 的精确值由自动断言按 §2.1 的固定格式核对。API 行写入时间为 `occurred_at=T0 / created_at=CLOCK_NOW`；resume 行为 `occurred_at=created_at=CLOCK_NOW`。

| 路径 | 删除态 | 删除前 | 关闭重开后、重放前 | 重放两次后 | 判定 |
| --- | --- | --- | --- | --- | --- |
| API `POST /memories/sessions` | 删目标事实，保留摘要 | 摘要原 ID；语义层对照 + 目标；目标查询返回 semantic 目标 + episodic 摘要 | 摘要原 ID；目标 semantic 消失；对照不变；目标查询仅返回 **episodic 摘要**（摘要命中，不是事实恢复） | 摘要原 ID；目标以**新 ID** 重建；对照不变；目标查询返回 semantic 新目标 + episodic 原摘要；两次重放 ID 稳定 | **真正重建**（事实层；摘要为保留非重建） |
| API `POST /memories/sessions` | 删摘要 + 目标事实，保留对照事实 | 摘要原 ID；语义层对照 + 目标；目标查询返回 semantic 目标 + episodic 摘要 | 摘要层空；目标 semantic 消失；对照不变；目标查询为空；`context("消息摘要")` 为空 | 摘要以**新 ID** 重建；目标以**新 ID** 重建；对照不变；目标查询返回新 semantic + 新 episodic；两次重放 ID 稳定 | **真正重建**（摘要层 + 事实层） |
| 已有报告 `resume` | 删目标事实，保留摘要 | 摘要原 ID；语义层对照 + 目标；目标查询返回 semantic 目标 + episodic 摘要；写入时间为 `CLOCK_NOW/CLOCK_NOW` | 摘要原 ID；目标 semantic 消失；对照不变；目标查询仅返回 **episodic 摘要** | `has_episodic` 为真，`_record_memory` 提前返回；两次 resume 后目标事实仍不存在，摘要/对照 ID 与内容不变；目标查询仍仅返回 episodic 摘要 | **保留摘要**（阴性：未重建；本地跳过，待 CI 实跑） |
| 已有报告 `resume` | 删摘要 + 目标事实，保留对照事实 | 摘要原 ID；语义层对照 + 目标；目标查询返回 semantic 目标 + episodic 摘要；写入时间为 `CLOCK_NOW/CLOCK_NOW` | 摘要层空；目标 semantic 消失；对照不变；目标查询与 `context("消息摘要")` 均为空；`context("Alice")` 仅返回对照 semantic | `has_episodic` 为假，重新进入 `record_session`：摘要与目标以**新 ID** 重建；对照事实 ID 不变；第 2 次 resume 提前返回、ID 稳定；目标查询返回新 semantic + 新 episodic | **真正重建**（摘要层 + 事实层；本地跳过，待 CI 实跑） |

## 4. 独立观察的 API 样例（与自动断言分列）

> 以下 UUID 为 EA-016 退修前本地一次独立观察的历史样例，不是本轮自动断言输出；自动断言不引用这些 UUID。历史样例未保存 `created_at`/`occurred_at`，本节不补写时间字段；固定时钟的自动断言结果见 §6.4。
> 对应测试：`tests/unit/test_memory_delete_replay.py::test_api_replay_after_deleting_fact_only_keeps_summary_then_rebuilds_fact` 与 `::test_api_replay_after_deleting_summary_and_fact_rebuilds_both_layers`。

### 4.1 API × 删目标事实保留摘要（状态 1）

| 时点 | episodic | semantic（对照 / 目标） | context("回答风格是什么？") |
| --- | --- | --- | --- |
| 删除前 | `ep-5e0c67678f364324a854d955129939d0` | 对照 `sem-9d5d6d846d77487fa6fec88931f64ee0`（Alice）；目标 `sem-54740311a4f94825b10c5fa6ee283ba0`（简洁） | 返回目标 semantic（`source=thread:thread-delete-replay/run:run-delete-replay/semantic:sem-5474...`，内容「以后回答风格是简洁」）+ episodic（内容含「简洁」） |
| 删除后重开 | `ep-5e0c67678f364324a854d955129939d0`（不变） | 对照 `sem-9d5d...`（不变）；目标 `sem-5474...` 不存在 | 仅返回 episodic `ep-5e0c...`（`source=thread:thread-delete-replay/run:run-delete-replay/episodic:ep-5e0c...`，内容含「简洁」）；目标 semantic 不返回 |
| 重放 1 次 | `ep-5e0c...`（不变） | 对照 `sem-9d5d...`（不变）；目标 **新 ID** `sem-afafc8ea7e944fb886b5ca575912722a` | 返回新 semantic `sem-afaf...`（内容「以后回答风格是简洁」）+ 原 episodic `ep-5e0c...` |
| 重放 2 次 | `ep-5e0c...`（不变） | 对照 `sem-9d5d...`（不变）；目标仍为 `sem-afaf...`（稳定） | 同重放 1 次，来源 ID 不变 |

判定：旧 ID `sem-5474...` 未复活；同内容以新 ID `sem-afaf...` 回来 → **真正重建（事实层）**；删除后 `context` 仍见「简洁」来自未删的摘要，属**保留摘要**。

隔离对照：owner B（viewer token，独立 owner，同 thread/run）删除前 `ep-6018b6...`、`sem-c701d6...`（Bob）、`sem-154d4d...`（详细）在 owner A 删除与两次重放后逐项不变。

### 4.2 API × 删摘要 + 目标事实（状态 2）

| 时点 | episodic | semantic（对照 / 目标） | context("回答风格是什么？") |
| --- | --- | --- | --- |
| 删除前 | `ep-2394ef2b0b2e47438f82b3e046b9167b` | 对照 `sem-2129347ef83e4cf28e86fe22407d55d1`（Alice）；目标 `sem-7837775ba3f04f6d8e4342e795c20cea`（简洁） | 返回目标 semantic + episodic |
| 删除后重开 | 无（已删） | 对照 `sem-2129...`（不变）；目标 `sem-7837...` 不存在 | 空列表；`context("消息摘要")` 亦为空；`context("Alice")` 仅返回对照 semantic `sem-2129...` |
| 重放 1 次 | **新 ID** `ep-b66cf26e72e342ceac7a2021eb2cb1d3` | 对照 `sem-2129...`（不变）；目标 **新 ID** `sem-4c193df789234dcdb0d20e8ea0184995` | 返回新 semantic `sem-4c19...`（`source=thread:thread-delete-replay/run:run-delete-replay/semantic:sem-4c19...`，内容「以后回答风格是简洁」）+ 新 episodic `ep-b66c...`（内容含「简洁」） |
| 重放 2 次 | `ep-b66c...`（不变） | 对照 `sem-2129...`（不变）；目标 `sem-4c19...`（不变） | 同重放 1 次 |

判定：旧 ID `ep-2394...` 与 `sem-7837...` 均未复活；摘要与事实均以新 ID 回来 → **真正重建（摘要层 + 事实层）**。

隔离对照：owner B 删除前 `ep-14188e...`、`sem-a26c9d...`（Bob）、`sem-8d2480...`（详细）在 owner A 删除与两次重放后逐项不变。

### 4.3 显式新 run 重供（不算复活）

独立新建库：先写入 `run-delete-replay`（摘要 + Alice + 简洁），删除摘要与目标事实，再用**新 run_id** `run-delete-replay-explicit-supply` 提交相同内容。历史观察结果：

- 新 episodic ID ≠ 旧 episodic ID，`run_id` 为新 run；
- 目标事实 ID ≠ 旧目标事实 ID，内容相同；
- 对照事实（同 key 同内容、仍 active）被复用，ID 不变。

本轮测试在同一场景下还固定核对了新 episodic/目标事实的 `source`、`created_at=CLOCK_NOW`、`occurred_at=T0`，以及旧 run 的 episodic/目标事实不再出现。判定：这是**显式新 run 重供**，新 run 写入不算旧请求重放复活；与状态 2 的「原 run 重放重建」分开记录。对应测试 `test_explicit_new_run_resupply_is_not_old_run_replay`。

## 5. resume 路径（替身 + 静态推断；本地未实测）

测试已写入 `test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild` 与 `test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers`，使用：

- 替身：`_FakeSessionStore` 仅实现已完成报告分支（`lock_run` / `prepare` 返回含 `report` 的行；`save_report` 与 `checkpointer` 被调用即失败），不连接真实 Postgres。
- 真实：`SessionService`、`MemoryService`、`SQLiteMemoryStore`（临时文件）、同一 `thread_id` / `run_id` 的 owner B 隔离对照。
- 三个时点：删除前、关闭重开后重放前、重放两次后；重开后先独立读取层状态与目标查询，再调用 `resume`，不由最终态倒推中间态。

本地因缺 `langgraph` extra 跳过（见 §6.5），下列结论为**静态推断（未核实）**：

1. 删除目标事实保留摘要：`resume` → `_record_memory` 查 `has_episodic(owner, thread, run)` 为真 → 直接返回；两次 resume 均不调用 `record_session`，目标事实保持删除。目标查询仅返回保留摘要。**阴性：未重建。**
2. 删除摘要 + 目标事实：`has_episodic` 为假 → `record_session` → `_save_session_locked` 重插新 episodic，`_add_fact_locked` 重插新目标事实，仍存在的对照事实按 `(owner, source_thread, source_run, fact_key, content)` 命中 duplicate 被复用。第 2 次 resume 时 `has_episodic` 已为真，提前返回、ID 稳定。**真正重建两层。**
3. 写入时间：`_record_memory` 调用 `memory_service.record_session` 时未传 `occurred_at`；`MemoryService.record_session` 使用 `datetime.now(timezone.utc)`，在测试固定时钟下为 `CLOCK_NOW`，因此 `occurred_at=created_at=CLOCK_NOW`，不是替身行 `started_at=T0`。该结论及两条 resume 用例需在锁定 CI 中实跑确认。

同版 CI（`uv run --locked --extra course --extra agent pytest -m 'not live'`）会执行这两条用例；本轮本地不宣称已实测。

## 6. 自动断言与本地/CI 执行记录

### 6.1 自动断言覆盖

- 四个组合（API/resume × 删事实保留摘要/删摘要及目标事实）均覆盖删除前、关闭重开后未重放、重放两次后三个时点。
- 每个时点核对层状态（ID、内容、`source`、`created_at`、`occurred_at`、active）和目标查询实际返回的 `tier`/`memory_id`/`source`/`content`。
- 对照事实、另一 owner 隔离对照、旧 ID 未复活、同内容新 ID 重建、显式新 run 重供分别断言。
- 保留摘要时明确区分摘要命中（episodic）与事实恢复（semantic）；双删后重放前明确断言目标查询为空。

### 6.2 卡面专项（本地）

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py`
- 结果：**3 passed, 2 skipped**，退出码 0（0.15s）。
- 跳过 2 条：`test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild`、`test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers`，原因均为 `pytest.importorskip("langgraph.graph")`：本地默认环境无 `langgraph`。

### 6.3 回归（本地）

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py`
- 结果：**30 passed, 9 skipped**，退出码 0（0.32s），不回退。
- 跳过 9 条：`test_memory_write_recovery.py` 7 条（6 条参数化 + 1 条 resume）、`test_tiered_memory.py` 2 条，均因缺 `langgraph`；`test_memory_reopen.py` 全通过。

### 6.4 固定时钟核对结果

- **API（本地实跑）**：删除前与重放重建后，episodic/semantic 的 `created_at` 均为 `CLOCK_NOW=2026-06-02T09:00:00Z`，`occurred_at` 均为请求值 `T0=2026-06-01T09:00:00Z`；重放返回的新 ID 也按该时钟写入，二次重放不改变时间。
- **resume（断言已写入，本地跳过）**：测试断言初始写入及双删后重建的 episodic/semantic 均为 `occurred_at=created_at=CLOCK_NOW`，且 `row.started_at` 为 `T0`；待锁定 CI 实跑确认。
- 历史独立样例（§4）未记录时间字段，未据此倒推固定时钟结果。

### 6.5 环境与锁定 extra 说明

- 环境：CPython 3.11.15（项目 `.venv`，由 `uv` 依据 `requires-python >=3.11,<3.12` 创建），断网运行；未调用模型、Ollama、数据库或任何外部服务。
- 本地卡面专项与回归均使用 `UV_CACHE_DIR=/tmp/uv-cache` + `--offline`；未修改依赖声明、`uv.lock` 或部署配置。
- 尝试离线同步锁定 extra（`UV_CACHE_DIR=/tmp/uv-cache uv sync --offline --locked --extra course --extra agent`）失败：`pyarrow==26.0.1`（`streamlit` 依赖）的 cp311 macOS wheel 不在本地缓存中，断网无法下载；按卡面要求**未联网安装、未临时安装其他版本、未改 `uv.lock`**。本地同时缺 `langgraph==1.2.23`，故 resume 用例跳过。
- 因此**同版 CI 锁定 extra 未在本地实跑（未核实）**，待 runner 推送后由 CI 复核；本轮不把静态推断写成实跑结果。

### 6.6 本地 / 锁定 CI / 静态推断分列

| 证据类型 | 覆盖内容 | 本地状态 | 可信范围 |
| --- | --- | --- | --- |
| 独立 API 观察样例 | §4 的历史 UUID/内容样例 | 退修前历史记录；本轮未重新生成 | 仅说明形态，不作为本轮断言或时间证据 |
| 自动断言：API 路径 | 两态 × 三时点、目标查询、隔离对照、固定时钟、显式新 run | **本地实跑通过**（3 passed） | 临时 SQLite 文件 + 进程内 FastAPI `TestClient` + 规则抽取器；不含真实 Postgres/跨进程/并发 |
| 自动断言：resume 路径 | 两态 × 三时点、目标查询、隔离对照、固定时钟 | **本地跳过**（缺 `langgraph`） | 锁定 CI 实跑前不得宣称已核实 |
| 替身 | `_FakeSessionStore` 已完成报告分支 | 随 resume 用例本地跳过 | 仅替代会话存储，不替代 `SessionService` / `MemoryService` / SQLite |
| 静态推断 | resume 两态结果、固定时钟写入、重放重建根因 | 已记录，未核实 | 基于基准源码阅读；待 CI 实跑确认 |
| 锁定 CI | `--locked --extra course --extra agent` 关键路径 | **本轮未本地实跑** | 待 runner 推送后复核 |

## 7. 未验证边界

- 真实 Postgres / `SessionStore`（`langgraph-checkpoint-postgres`）与跨库事务/一致性：未验证。
- 多进程/多连接并发删除与重放、锁竞争、WAL 恢复、断电/崩溃窗口：未验证。
- 真实数据分布、真实 LLM 抽取（本卡用确定性 `RuleBasedMemoryExtractor`）、生产配置与部署：未验证。
- 删除语义结论仅限**合成临时 SQLite + 进程内夹具**；不外推到全局遗忘、跨 owner 数据泄露或真实业务数据。
- 本卡不修产品：修复方案（如删除墓碑/代际标记、重放前检查删除记录、统一 API 与 resume 守卫）需另排卡，并同步更新本文件的「当前行为」断言；EA-017 不预做。

## 8. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py
```

在具备锁定 `agent`/`course` extra 的环境（CI）中执行卡面与关键路径：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_memory_delete_replay.py
```

## 9. 改动文件

- 修订 `tests/unit/test_memory_delete_replay.py`
- 修订 `docs/enterprise/memory-delete-replay.md`

未修改任何产品代码、测试夹具、依赖、`uv.lock`、部署配置或既有文档。
