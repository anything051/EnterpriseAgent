# EA-021 记忆备份恢复后删除保护核查

> 分支：`sol/ea-021`（本卡任务分支）
> 基线：`8bf20ca5`（EA-020F 合并后提交）
> 基线核对：`HEAD` 与 `origin/main` 均为 `8bf20ca5`；本地 `main` 分支停在旧提交 `16680d42`，未作为本次基线。
> 日期：2026-12-26
> 范围：仅新增 `tests/unit/test_memory_backup_restore.py` 与本文件；未修改产品代码、依赖、锁文件、真实库、超时配置或模型配置。
> 执行模型：`deepseek-v4.1-flash`（effort: `ultra`）
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核或复现。

## 1. 核查目标与方法

本卡核查 SQLite 记忆库在独立备份与恢复后的删除保护，重点区分“删除前备份”和“删除后备份”两种时点。

测试全部使用 pytest `tmp_path` 下的临时合成 SQLite，不接触真实业务数据、个人数据、holdout、外部服务或真实模型。写入路径使用现有 `MemoryService.record_session` 与 `SQLiteMemoryStore`，删除路径使用 `MemoryService.delete` / `SQLiteMemoryStore.delete`，备份路径使用标准库 `sqlite3.Connection.backup` 将源库复制到新的独立文件；源库连接关闭后，再从副本独立打开核查。

合成数据包含：

- 主 owner 的共享事实：来源 A 首次写入目标事实与独立对照事实，来源 B 以相同 owner、thread、事实键、内容再次写入并复用 A 的活动事实行，同时登记 B 为复用来源。
- 另一 owner 的同名事实与无关事实：使用与主 owner 相同的目标事实键和内容，并额外写入一条不同键的无关事实，用于跨 owner 对照。
- 主 owner 的独立对照事实：不参与目标删除，用于验证同 owner 非目标数据不变。
- 删除后新来源 C：使用同一 owner、thread 和事实键内容重新主动供数。

固定事件时间起点为 `2026-12-01T08:00:00+00:00`，列表核查观察时间为 `2026-12-02T08:00:00+00:00`。

## 2. 实测结果矩阵

### 2.1 删除前备份

先写入 A/B 共享事实与对照数据，备份到独立文件 `before_del.sqlite3`；随后在原库删除目标共享事实，使原库出现 A/B 两个来源删除标记；再独立打开删除前备份。

| 核查格 | 实测结果 | 结论 |
| --- | --- | --- |
| 备份文件与备份时点 | 副本为独立新文件，整库四张业务表快照与备份前原库逐行一致 | `sqlite3 backup` 形成备份时点副本 |
| 删除前备份恢复后的初始状态 | 目标 semantic 行仍存在且 `active=true`；A/B 均不是已删除来源；`deleted_memory_sources` 为空 | **旧快照不继承备份之后发生的删除** |
| 旧快照上重放 A/B（重新删除前） | 两次重放均未抛错，且整库快照不变（已有摘要与事实行幂等命中） | 备份时点的删除保护尚未建立 |
| 在恢复副本上重新执行删除 | `store.delete` 返回 `True`；目标行消失；A/B 两个来源标记写入，共 2 条 | 恢复后仍可正常删除，并重新建立保护 |
| 重新删除后重放 A/B | A、B 均抛出 `MemorySourceDeletedError`，错误语义为来源已删除；重放前后整库快照一致 | A/B 旧重放均被明确拒绝且无残留写入 |
| 对照数据 | 主 owner 独立对照事实、另一 owner 同名事实与无关事实逐字段不变 | 删除与重放不影响对照数据 |
| 原库隔离 | 删除前备份副本上的重放、重新删除与拒绝操作完成后，原库整库快照与副本操作前完全一致 | 副本写入不影响原库 |

**关键语义**：从删除前备份恢复，只能得到备份时点状态。备份之后在原库发生的删除不会自动出现在旧快照中，因此必须在恢复后重新执行删除，才会重新写入来源删除标记并阻断 A/B 旧重放。

### 2.2 删除后备份

先写入 A/B 共享事实，在原库删除目标共享事实并确认 A/B 旧重放被拒绝；随后把删除后的原库备份到第二个独立文件 `after_del.sqlite3`，再独立打开副本核查。

| 核查格 | 实测结果 | 结论 |
| --- | --- | --- |
| 备份文件与备份时点 | 副本为独立新文件，整库四张业务表快照与删除后原库逐行一致 | 删除后时点被完整保留 |
| 删除标记恢复 | A、B 两个来源均判定为已删除；`deleted_memory_sources` 恰有 2 条；C 与另一 owner 来源未被标记 | A/B 删除保护随备份恢复 |
| 目标行与关联恢复 | 目标 `memory_id` 查询为空，主 owner 无目标事实键活动或历史行；`semantic_memory_reusers` 为空 | 无目标行、无复用关联残留 |
| 旧重放 A/B | A、B 均抛出 `MemorySourceDeletedError`，每次拒绝前后整库快照不变，目标未复活 | 指定冲突语义保持，旧重放被明确拒绝 |
| 新来源 C 再供 | `record_session` 成功写入新目标行，ID 不同于已删除目标，来源指向 run C，`active=true`；A/B 标记仍为真 | 新来源可主动再供同一事实并正常落库 |
| C 落库后重开副本 | 关闭并重新打开副本后，C 目标行、A/B 标记与对照数据均保持；C 未被标记为已删除 | 新供事实与删除保护均可持久化 |
| 对照数据 | 主 owner 独立对照事实、另一 owner 同名事实与无关事实在旧重放、C 写入和重开前后逐字段不变 | 对照数据在恢复与后续操作中保持不变 |
| 原库隔离 | 删除后备份副本上的旧重放、C 写入、重开核查完成后，原库整库快照与备份后完全一致；原库仍无目标行、无 C 行、保留 A/B 标记 | 删除后副本写入不影响原库 |

### 2.3 两份备份逐格汇总

| 核查项 | 删除前备份恢复 | 删除后备份恢复 |
| --- | --- | --- |
| 恢复出的目标事实 | 存在且活动 | 不存在 |
| A/B 删除标记 | 初始不存在；重新删除后存在 | 恢复即存在 |
| A/B 旧重放 | 重新删除前可幂等命中；重新删除后均明确拒绝 | 恢复后均明确拒绝 |
| 新来源 C 再供 | 本卡未在删除前副本上执行 | 成功落库、重开保持、A/B 标记不变 |
| 对照 owner 与独立对照事实 | 不变 | 不变 |
| 原库是否被副本写入影响 | 否，整库快照一致 | 否，整库快照一致 |

## 3. 静态推断与边界

### 3.1 静态确认

- `SQLiteMemoryStore.delete` 在删除 semantic 行时，会把实际来源 digest 与 `semantic_memory_reusers` 中登记的复用来源 digest 一并写入 `deleted_memory_sources`，并删除该 `memory_id` 的复用关联。
- `_save_session_locked` 与 `_add_fact_locked` 在写入前检查来源 digest；命中删除标记时抛出 `MemorySourceDeletedError`，事务回滚，不产生部分摘要或事实行。
- `sqlite3.Connection.backup` 复制数据库文件内容，不复制“原库之后才发生的操作”；因此删除前备份与删除后备份的保护状态不同是预期语义，不是恢复缺陷。
- 删除保护是来源级与事实行级保护，不等同于对所有来源或所有 owner 的全局遗忘；新来源 C 可以在未被标记时重新提供同一事实。

### 3.2 未验证 / 不外推

- 未验证多进程同时写入与备份、长时间在线备份期间的并发提交、锁等待超时或重试策略。
- 未验证 Postgres 或其他数据库后端的备份恢复语义。
- 未验证断电、SIGKILL、磁盘 I/O 错误、WAL 崩溃恢复、损坏页、备份中断或备份文件校验和。
- 未验证真实模型抽取、真实 API、真实用户数据、生产部署或灾难恢复流程。
- 未验证备份加密、访问控制、异地保存、保留周期、恢复演练 RPO/RTO 与吞吐性能。
- 未验证锁定 `agent` extra 下的 `langgraph` 相关用例与同版 CI；本轮本地缺少 `langgraph`，相关测试按既有 `importorskip` 跳过。

因此，本文件不宣称项目已具备生产容灾能力、全局遗忘能力或性能达标结论。

## 4. 运行与测试

### 4.1 环境

- 工作区：EA-021 独立 worktree，分支 `sol/ea-021`。
- 解释器：CPython 3.11.15（uv 管理的项目 `.venv`）。
- 离线依赖：使用 `UV_CACHE_DIR=/tmp/uv-cache` 与 `uv run --offline` 从已有缓存同步项目环境；未修改 `pyproject.toml` 或 `uv.lock`。
- 首次直接运行 `uv run` 时，uv 因缺少 `hatchling` 缓存尝试访问 PyPI 而失败；随后改用 `--offline` 从缓存完成环境同步，并复跑卡面原命令成功。

### 4.2 卡面测试

执行命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_backup_restore.py`

结果：**2 passed，退出码 0**，耗时约 0.07s。覆盖删除前备份与删除后备份两条完整链路。

### 4.3 记忆回归

执行命令：

`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_shared_source.py tests/unit/test_memory_delete_replay.py tests/unit/test_memory_write_recovery.py tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py tests/unit/test_memory_write_contention.py`

结果：**59 passed, 13 skipped，退出码 0**，耗时约 0.97s。

| 测试文件 | 结果 | 退出码 | 跳过说明 |
| --- | --- | --- | --- |
| `tests/unit/test_memory_shared_source.py` | 10 passed, 1 skipped | 0 | 缺少 `langgraph.graph` |
| `tests/unit/test_memory_delete_replay.py` | 14 passed, 3 skipped | 0 | 缺少 `langgraph.graph` |
| `tests/unit/test_memory_write_recovery.py` | 8 passed, 7 skipped | 0 | 缺少 `langgraph.graph` |
| `tests/unit/test_memory_reopen.py` | 9 passed | 0 | 无跳过 |
| `tests/unit/test_tiered_memory.py` | 13 passed, 2 skipped | 0 | 缺少 `langgraph.graph` |
| `tests/unit/test_memory_write_contention.py` | 5 passed | 0 | 无跳过 |

## 5. 入口与调用链

- 写入入口：`MemoryService.record_session`（`src/enterprise_rag/apps/enterprise_agent/memory/service.py`）→ `SQLiteMemoryStore.record_session` → `_save_session_locked` + `_add_fact_locked`。
- 共享事实复用入口：`_add_fact_locked` 命中同 owner、同键、同内容活动行时返回已有行，并通过 `_record_reuse_locked` 登记复用来源 digest。
- 删除入口：`MemoryService.delete` → `SQLiteMemoryStore.delete` → 删除 semantic 行、清理 `semantic_memory_reusers`、写入 `deleted_memory_sources`。
- 备份与恢复核查入口：`tests/unit/test_memory_backup_restore.py` 中 `_backup_database` 调用 `sqlite3.Connection.backup`；`_open_memory` 在源连接关闭后独立打开备份副本；`_db_snapshot` 对四张业务表做整库逐行对照。

## 6. 后续接手建议

1. 先读 `tests/unit/test_memory_backup_restore.py` 的两个测试函数，对照本文 2.1 与 2.2 矩阵逐格复现。
2. 运行卡面命令与 4.3 的回归命令，记录本机跳过项；在锁定 `agent` extra 的 CI 中复核 `langgraph` 相关用例。
3. 可亲自尝试的小改动：为删除后备份增加“恢复后再执行一次删除”的幂等核查；或补充备份文件与源库的 `PRAGMA integrity_check` 断言并比较收益。

## 7. 个人贡献账本

- **AI 已完成**：实现两份备份对照测试、运行卡面与记忆回归、编写本说明文档；证据为本文件与 `tests/unit/test_memory_backup_restore.py`。
- **用户已亲自完成**：确认 EA-021 的范围、红线与验收口径；尚未亲自运行测试或复核实现。
- **计划用户以后完成**：按第 6 节复现两份备份链路，核对删除前快照不继承删除的语义，并在锁定 extra 环境中复跑回归。
