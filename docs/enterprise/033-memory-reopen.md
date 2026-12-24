# 033 分级记忆同库重开验证（EA-005）

> 分支：`sol/ea-005-memory-reopen`
> 基准：`be5cb3c701370724bf3ab45e5b0b8b6b09d8275e`
> 日期：2026-12-24
> 范围：仅新增 `tests/unit/test_memory_reopen.py` 与本文件；未修改运行时代码、评分、依赖、数据或部署配置。
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自执行或复核。

## 1. 验证目标与方法

本任务验证 EnterpriseAgent 分级记忆在**正常关闭、重新打开同一 SQLite 文件**后的持久化语义与证据边界，不把测试结果表述为完整进程/系统崩溃恢复能力。

- 使用 pytest `tmp_path` 下的真实 SQLite 文件；测试结束不保留数据库。
- 使用合成 owner、合成会话文本与固定 UTC 时间；不接触真实用户库、holdout、敏感数据或外部服务。
- 写端通过 `SQLiteMemoryStore` 与 `MemoryService` 写入，调用 `store.close()` 正常关闭；随后创建全新的 store 与 service 实例打开同一路径。
- API 路径通过两个独立的 `TestClient` 应用生命周期验证：第一个应用关闭后，第二个应用使用同一 `memory_db_path` 重开。
- 独立进程用例使用两个顺序执行的 Python 子进程：子进程 A 写入并正常退出，子进程 B 重新打开同一数据库读取；两个子进程都使用仓库 `src` 作为导入路径，不依赖测试进程内对象。
- 过期用例使用可控的 `occurred_at` 与 `valid_until`：写入时仍有效，重开后按当前时间惰性过期，验证失效事实保留但不注入。

## 2. 覆盖矩阵

| 验收点 | 测试用例 | 重开后的断言 |
| --- | --- | --- |
| 情景/语义记忆恢复与来源 | `test_reopen_restores_episodic_and_semantic_sources` | 恢复相同 `memory_id`、内容、时间、`source`、`source_session`、`fact_key`、`kind`、`confidence` 与 `active`；注入上下文保留来源标注 |
| 冲突历史与有效值 | `test_reopen_retains_conflict_history_and_injects_effective_value` | 旧行仍可查询且 `active=False`、`superseded_by` 指向新行、`invalidation_reason='superseded'`；新行 `supersedes` 指向旧行；上下文只注入新值 |
| 过期不注入 | `test_reopen_expires_stale_fact_and_does_not_inject_it` | 重开后惰性标记为 `active=False`、`invalidation_reason='expired'`，保留 `valid_until` 与来源；活动列表和上下文均不包含该事实 |
| 跨 owner 读删隔离 | `test_reopen_preserves_cross_owner_read_context_and_delete_isolation`、`test_api_shutdown_and_reopen_keep_owner_scope_and_deletions` | 每个 owner 只读到自身 episodic/semantic；跨 owner 的 get/delete 不生效；API 侧 viewer 读取与删除返回空/404，且不改变 analyst 数据 |
| 重复写幂等 | `test_reopen_duplicate_session_and_fact_writes_are_idempotent` | 重开后重放同一 `(owner, thread, run)` 返回相同 episodic/semantic id 且不新增行；同一事实从另一会话写入时复用原语义行 |
| 删除后重开不复现 | `test_deleted_persistent_memory_does_not_reappear_after_reopen`、`test_api_shutdown_and_reopen_keep_owner_scope_and_deletions` | 删除 episodic/semantic 后再次重开，get 为 `None`/404，列表为空，上下文不再注入 |
| 工作记忆与持久层分离 | `test_working_memory_is_separate_from_reopened_persistent_layers` | 重开前可从当前线程 loader 读到 working；重开后无 loader 时 working 为空，但 episodic/semantic 仍恢复 |
| 独立进程边界 | `test_independent_process_reopen_restores_persistent_memory` | 写入进程正常关闭并退出后，另一 Python 进程读取到相同 episodic/semantic id、来源、有效事实与上下文标注 |
| 应用生命周期重开 | `test_api_shutdown_and_reopen_keep_owner_scope_and_deletions` | `TestClient` 关闭应用并执行 owned store shutdown 后，新应用打开同一数据库可恢复数据；删除后的数据在第三次重开仍不存在 |

## 3. 工作记忆与持久层边界

工作记忆不是 `SQLiteMemoryStore` 中的持久表项。它由 `MemoryService.working_loader` 从当前会话的 run 数据动态提供；SQLite 重开只恢复 `episodic_memories` 与 `semantic_memories` 中的持久记录。

因此，本测试证明的是：

- 正常关闭后，重新构造 `SQLiteMemoryStore`/`MemoryService` 可以恢复情景记忆与语义记忆；
- 同一数据库重开不会把当前线程的工作记忆自动恢复；工作记忆是否可见取决于会话层/线程 run 数据是否仍然存在；
- 工作记忆与持久层在 `list_memories` 中分列返回，不能用持久层重开测试替代工作记忆恢复验证。

## 4. 证据边界与未验证项

### 已实测边界

- `store.close()` 正常关闭后，顺序新建实例重开同一文件。
- `TestClient` 应用正常关闭（触发 owned memory store 关闭）后，顺序新建应用重开同一文件。
- 两个独立 Python 进程顺序执行：写进程正常退出后，读进程重开同一文件。
- 以上场景均使用临时目录内合成数据与本地 SQLite，不涉及网络或外部服务。

### 未验证边界

以下内容**未验证**，不得由本报告外推为已支持：

- 进程崩溃、`SIGKILL`、异常退出、断电或磁盘 I/O 失败后的恢复；
- WAL 未完成写入、未 checkpoint 或损坏后的恢复行为；
- SQLite 文件损坏、磁盘满、只读文件系统、锁等待/忙错误与超时；
- 多进程并发写、并发重开、跨机器共享文件或高并发读写；
- 操作系统重启、整机重启、容器重建与卷挂载恢复；
- 数据库 schema 升级、降级、迁移与旧版本兼容；
- 备份/恢复、加密存储、保留策略、归档清理与合规删除；
- 真实用户数据、生产数据量、长期运行性能与内存占用；
- 本卡未联网检查 GitHub Actions；候选 CI 需由小黄与技术负责人推送后核对。

独立进程用例只证明“写进程正常关闭退出后，另一进程可重开读取”，不证明崩溃一致性或 WAL 崩溃恢复。

## 5. 测试执行记录

环境：工作区 `.venv` 使用 `uv` 管理的 Python `3.11.15`，SQLite 为标准库实现；默认网络关闭，uv 缓存置于 `/tmp/uv-cache`。

实际执行命令与结果：

1. `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_reopen.py`
   退出码 `1`。首次在空白 worktree 创建 `.venv` 时，因断网且缓存未包含构建依赖 `hatchling`，uv 尝试访问 PyPI 失败；这是环境引导失败，不是测试断言失败。
2. `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_reopen.py`
   退出码 `0`：`9 passed`，无跳过项。
3. 卡面测试命令（补充 uv 临时缓存环境变量）：
   `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py`
   退出码 `0`：`22 passed, 2 skipped in 0.28s`。

跳过项均来自既有 `tests/unit/test_tiered_memory.py`，原因是当前环境未安装可选依赖 `langgraph`：

- `tests/unit/test_tiered_memory.py:281`：`could not import 'langgraph.graph': No module named 'langgraph'`
- `tests/unit/test_tiered_memory.py:305`：`could not import 'langgraph.graph': No module named 'langgraph'`

本轮新增的 `test_memory_reopen.py` 没有跳过项。上述两次跳过对应既有 LangGraph 可选路径，本卡未安装依赖，因此该路径在本轮为**未验证**。

## 6. 缺陷与风险

- 本轮未发现需要修改业务代码的缺陷，未修改运行时实现、断言口径、依赖或数据。
- 测试只覆盖本地 SQLite 正常关闭与顺序重开；不覆盖崩溃、并发、损坏、迁移或系统重启恢复。
- 过期测试依赖系统当前时间晚于合成 `valid_until`（2020-01-01）；这是为固定测试时间线而设计的合成边界，不涉及真实业务数据。
- 本地 SQLite 文件未加密，生产使用仍需依赖文件权限与磁盘保护；测试未接触任何真实用户库。

## 7. 复现入口

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q \
  tests/unit/test_memory_reopen.py \
  tests/unit/test_tiered_memory.py
```

相关实现与前置背景见 [033-tiered-memory.md](033-tiered-memory.md)；本轮仅新增测试与文档，不改变既有分级记忆行为。
