# EA-016 记忆删除后重放核查（删事实 / 删摘要两态）

> 分支：`sol/ea-016-memory-delete-replay`
> 基准：`acf9a267dc3500ab4c9e306885a14671a154266e`（认领时 `HEAD` 与该 SHA 一致，`main` 未改动）
> 日期：2026-12-25
> 卡面模型：`deepseek-v4.1-flash`（执行方按卡面指定；未调用任何模型服务）
> 范围：仅新增 `tests/unit/test_memory_delete_replay.py` 与本文件；不修改产品代码、依赖、`uv.lock`、表结构或部署配置。
> 贡献归属：本轮核查、测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核。

## 1. 核查结论（限合成临时 SQLite + 进程内夹具）

在基准 `acf9a267dc3500ab4c9e306885a14671a154266e` 上，**重放会把已删除内容写回**：

- `POST /agent/memories/sessions` 相同请求重放：**两态都重建**。删目标事实保留摘要时，摘要 ID 不变、目标事实以**新 ID** 重建；删摘要 + 目标事实时，摘要与目标事实均以**新 ID** 重建；保留的对照事实 ID 始终不变。
- 已有报告 `resume` 重放：**删事实仅（摘要保留）不重建**（阴性结果）；**删摘要 + 目标事实时重建两层**（摘要与目标事实均以新 ID 重建，对照事实 ID 不变）。
- 两种路径下**旧 ID 均未复活**（DELETE 物理删除，重放插入的是新 UUID）；复活表现为「同内容以新 ID 回来」。
- 另一 owner 使用相同 `thread_id` / `run_id` 时，全程 ID 与内容不受 owner A 删除与重放影响。
- 删除单条事实不等于全局遗忘：保留的摘要/对照事实仍在，且 `context()` 仍可能从**保留摘要**中返回被删事实的字面内容——这是未删摘要仍在，不是事实层重建。

根因（静态推断，与 API 实测一致）：`MemoryService.record_session` 无条件走 `store.record_session`；`SQLiteMemoryStore._save_session_locked` 查不到已删 episodic 就以新 UUID 重插，`_add_fact_locked` 查不到已删事实就同样重插，表内没有删除墓碑。`SessionService._record_memory` 只用 `has_episodic` 守卫：摘要还在就提前返回（因此删事实不重建），摘要被删就重新进入写入并重建两层。

## 2. 核查口径

- 两条重放路径，**分别独立建库**：
  1. API 路径：`POST /agent/memories/sessions`，同一 owner/thread/run 的完全相同请求体重放两次。
  2. 已有报告 resume 路径：`SessionService.resume` → `_run` → 已完成报告分支 → `_record_memory` 重放两次（使用合成 `SessionStore` 替身，真实 `SessionService` / `MemoryService` / 临时 SQLite）。
- 两态：
  1. 删目标事实（`preference:response_style`，内容「以后回答风格是简洁」），保留摘要与对照事实（`identity:name`，内容「Alice」）。
  2. 删摘要与目标事实，保留对照事实「Alice」。
- 每态三个时点：删除前、删除后重开（新建 `SQLiteMemoryStore` / 新 `TestClient` 指向同一临时库）、原请求重放两次后。
- 核对项：旧 ID 是否复活、同内容是否以新 ID 回来、摘要层/事实层各自状态、`context()` 实际返回的来源内容与 `source` 字段。
- 隔离对照：另一 owner 使用相同 `thread_id=thread-delete-replay`、`run_id=run-delete-replay`，写入不同合成标记（Bob / 详细），全程比对 ID 与内容。
- 固定时间 `T0=2026-06-01T09:00:00Z`，合成 owner 与合成文本；不接触真实库、holdout、业务/个人数据或外部服务。
- 证据分列：**API 实测** / **替身**（合成 `SessionStore` 替身，仅用于 resume 分支）/ **静态推断**（源码路径推演）。本地缺 `langgraph` extra，resume 用例本地跳过（见 §6），其结论在本地属静态推断，CI 锁定 extra 下由同一测试实跑复核。

## 3. 结果矩阵（两路径 × 两态）

| 路径 | 删除态 | 删除后重开 | 原请求重放两次后 | 判定 |
| --- | --- | --- | --- | --- |
| API `POST /memories/sessions` | 删目标事实，保留摘要 | 摘要 ID 不变；目标事实消失；对照事实不变；`context("回答风格是什么？")` 仅返回**保留摘要**（episodic，内容仍含「简洁」） | 摘要 ID 不变；目标事实以**新 ID** 重建；对照事实 ID 不变；重放 1/2 次 ID 稳定；`context` 返回新 semantic + 原 episodic | **真正重建**（事实层；摘要为保留非重建） |
| API `POST /memories/sessions` | 删摘要 + 目标事实，保留对照事实 | 摘要层空；目标事实消失；对照事实不变；`context("回答风格是什么？")` 与 `context("消息摘要")` 均为空 | 摘要以**新 ID** 重建；目标事实以**新 ID** 重建；对照事实 ID 不变；重放 1/2 次 ID 稳定；`context` 返回新 semantic + 新 episodic | **真正重建**（摘要层 + 事实层） |
| 已有报告 `resume` | 删目标事实，保留摘要 | 摘要 ID 不变；目标事实消失；对照事实不变；`context` 仅返回保留摘要（episodic） | `has_episodic` 为真，`_record_memory` 提前返回；两次 resume 后目标事实仍不存在，摘要与对照事实 ID 不变 | **保留摘要**（阴性：未重建；本地未实测，静态推断） |
| 已有报告 `resume` | 删摘要 + 目标事实，保留对照事实 | 摘要层空；目标事实消失；对照事实不变；`context` 无相关返回 | `has_episodic` 为假，重新进入 `record_session`：摘要与目标事实以**新 ID** 重建；对照事实 ID 不变；第 2 次 resume 提前返回、ID 稳定 | **真正重建**（摘要层 + 事实层；本地未实测，静态推断） |

## 4. 实测记录（API 路径，本地一次运行）

> 说明：ID 为随机 UUID，每次运行不同；下列为本轮一次实测的代表值。对应断言固化在 `tests/unit/test_memory_delete_replay.py`，可重复运行复现同样的不变量（旧 ID 不再出现、新 ID 与旧 ID 不同、重放 1/2 次 ID 相同、对照 owner 不变）。
> 来源：本文件；对应测试 `tests/unit/test_memory_delete_replay.py::test_api_replay_after_deleting_fact_only_keeps_summary_then_rebuilds_fact` 与 `::test_api_replay_after_deleting_summary_and_fact_rebuilds_both_layers`。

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

独立新建库：先写入 `run-delete-replay`（摘要 + Alice + 简洁），删除摘要与目标事实，再用**新 run_id** `run-delete-replay-explicit-supply` 提交相同内容。实测结果：

- 新 episodic ID ≠ 旧 episodic ID，`run_id` 为新 run；
- 目标事实 ID ≠ 旧目标事实 ID，内容相同；
- 对照事实（同 key 同内容、仍 active）被复用，ID 不变。

判定：这是**显式新 run 重供**，新 run 写入不算旧请求重放复活；与状态 2 的「原 run 重放重建」需分开记录。对应测试 `test_explicit_new_run_resupply_is_not_old_run_replay`。

## 5. resume 路径（替身 + 静态推断；本地未实测）

测试已写入 `test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild` 与 `test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers`，使用：

- 替身：`_FakeSessionStore` 仅实现已完成报告分支（`lock_run` / `prepare` 返回含 `report` 的行；`save_report` 与 `checkpointer` 被调用即失败），不连接真实 Postgres。
- 真实：`SessionService`、`MemoryService`、`SQLiteMemoryStore`（临时文件）、同一 `thread_id` / `run_id` 的 owner B 隔离对照。

本地因缺 `langgraph` extra 跳过（见 §6），下列结论为**静态推断（未核实）**：

1. 删除目标事实保留摘要：`resume` → `_record_memory` 查 `has_episodic(owner, thread, run)` 为真 → 直接返回；两次 resume 均不调用 `record_session`，目标事实保持删除。`context` 仅返回保留摘要。**阴性：未重建。**
2. 删除摘要 + 目标事实：`has_episodic` 为假 → `record_session` → `_save_session_locked` 重插新 episodic，`_add_fact_locked` 重插新目标事实，仍存在的对照事实按 `(owner, source_thread, source_run, fact_key, content)` 命中 duplicate 被复用。第 2 次 resume 时 `has_episodic` 已为真，提前返回、ID 稳定。**真正重建两层。**

同版 CI（`uv run --locked --extra course --extra agent pytest -m 'not live'`）会执行这两条用例；需 runner 推送后复核，本轮本地不宣称已实测。

## 6. 测试执行与证据

### 6.1 卡面测试

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py`
- 结果：**3 passed, 2 skipped**，退出码 0（0.16s）。
- 跳过 2 条：`test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild`、`test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers`，原因均为 `pytest.importorskip("langgraph.graph")`：本地默认环境无 `langgraph`。

### 6.2 回归

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py`
- 结果：**30 passed, 9 skipped**，退出码 0（0.32s），不回退。
- 跳过 9 条：`test_memory_write_recovery.py` 7 条（6 条参数化 + 1 条 resume）、`test_tiered_memory.py` 2 条，均因缺 `langgraph`；`test_memory_reopen.py` 全通过。

### 6.3 环境与锁定 extra 说明

- 环境：CPython 3.11.15（项目 `.venv`，由 `uv` 依据 `requires-python >=3.11,<3.12` 创建），断网运行；未调用模型、Ollama、数据库或任何外部服务。
- 首次 `uv run` 因默认缓存 `/Users/anything/.cache/uv` 在沙盒不可写失败，改用 `UV_CACHE_DIR=/tmp/uv-cache` + `--offline` 后正常；非代码失败。
- 尝试离线同步 CI 锁定 extra（`uv sync --offline --extra course --extra agent`）失败：`pyarrow==26.0.1`（cp311 macOS wheel）与锁定 `langgraph==1.2.23` 不在本地可写缓存中。按卡面要求**未联网安装、未临时安装其他版本、未改 `uv.lock`**。
- 因此本地 `resume` 用例与 `test_memory_write_recovery.py` 中依赖 `langgraph` 的用例跳过；**同版 CI 锁定 extra 未在本地实跑（未核实）**，待 runner 推送后由 CI 复核。
- 说明：`uv sync` 失败未修改依赖声明与锁文件；`.venv` 为未跟踪的本地环境目录。

### 6.4 证据分类

| 证据类型 | 覆盖内容 | 可信范围 |
| --- | --- | --- |
| API 实测 | API 路径两态、三时点、两次重放、context 内容/来源、owner 隔离、显式新 run 重供 | 临时 SQLite 文件 + 进程内 FastAPI `TestClient` + 规则抽取器；不含真实 Postgres/跨进程/并发 |
| 替身 | resume 路径的 `SessionStore` 已完成报告分支（`_FakeSessionStore`） | 仅替代会话存储，不替代 `SessionService` / `MemoryService` / SQLite；本地因缺 `langgraph` 未执行 |
| 静态推断 | resume 路径两态结果、重放重建根因（`record_session` → `_save_session_locked` / `_add_fact_locked` 无墓碑） | 基于基准源码阅读；resume 待 CI 实跑确认 |

## 7. 未验证边界

- 真实 Postgres / `SessionStore`（`langgraph-checkpoint-postgres`）与跨库事务/一致性：未验证。
- 多进程/多连接并发删除与重放、锁竞争、WAL 恢复、断电/崩溃窗口：未验证。
- 真实数据分布、真实 LLM 抽取（本卡用确定性 `RuleBasedMemoryExtractor`）、生产配置与部署：未验证。
- 删除语义结论仅限**合成临时 SQLite + 进程内夹具**；不外推到全局遗忘、跨 owner 数据泄露或真实业务数据。
- 本卡不修产品：修复方案（如删除墓碑/代际标记、重放前检查删除记录、统一 API 与 resume 守卫）需另排卡，并同步更新本文件的「当前行为」断言。

## 8. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_delete_replay.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py
```

在具备锁定 `agent` extra 的环境（CI）中，卡面测试命令同样会执行两条 `resume` 用例。

## 9. 改动文件

- 新增 `tests/unit/test_memory_delete_replay.py`
- 新增 `docs/enterprise/memory-delete-replay.md`

未修改任何产品代码、测试夹具、依赖、`uv.lock`、部署配置或既有文档。
