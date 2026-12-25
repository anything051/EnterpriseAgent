# EA-020 记忆写入双连接事务可见性与写竞争核查

> 分支：`sol/ea-020-memory-write-contention`
> 基线：`e9961145`（EA-019 交付）
> 基线核对：认领时 `HEAD` 与 `origin/main` 均为 `e9961145`；本地 `main` 引用停在旧提交 `16680d42`，未作为本任务基线。
> 日期：2026-12-25
> 范围：仅新增 `tests/unit/test_memory_write_contention.py` 与本文件；未修改产品代码、依赖、锁文件、真实库、超时配置或模型配置。
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核或复现。

## 1. 核查目标与夹具

本卡核查同一临时 SQLite 文件上两个独立 `SQLiteMemoryStore` 连接的事务可见性与写竞争，不涉及真实业务数据、holdout、外部服务或真实模型。测试使用 `tmp_path` 下的临时 SQLite、合成 owner/thread/run、固定 UTC 时间 `2026-06-01T09:00:00+00:00` 与显式 `FactCandidate`。

共享来源夹具包含：

- 同一 analyst owner 下，A 会话写入目标事实与独立对照事实；
- B 会话提交同 owner、同键、同内容的旧目标事实，复用 A 的目标语义行，并写入实际复用来源关联；
- 另一 owner 写入同键、同内容的目标与对照事实，用作跨 owner 隔离；
- 两个独立连接在竞争开始前均已打开，竞争通过 `threading.Event`、事件日志与有界等待编排，不使用 `sleep` 猜测顺序。

所有等待均有上限：事件等待 5 秒、线程回收 10 秒。异常在线程内捕获并回传，清理阶段总是释放事件并等待线程退出。业务冲突只认 `MemorySourceDeletedError` 或 API 的 `409 memory_source_deleted`；`sqlite3.OperationalError` 中的 busy/timeout 不会被当作业务拒绝。

## 2. 实测结果

### 2.1 事务可见性（提交 / 回滚）

| 场景 | 暂停点与观察 | 结束状态 | 关闭重开 | 结果 |
| --- | --- | --- | --- | --- |
| 提交 | 首连接在摘要和第一事实已写、第二事实未写时暂停；第二连接以纯 `SELECT` 观察，只见基线摘要与对照事实，无半写 | 释放后提交：2 条摘要、3 条语义事实，目标键与第二事实均完整可见 | 重开快照与提交后完全一致 | 通过 |
| 回滚 | 同一暂停点后由首连接抛出受控异常；第二连接纯 `SELECT` 仍只见基线 | 回滚后仍为基线：无新增摘要、无新增语义事实 | 重开快照与基线完全一致 | 通过 |

观察连接额外设置了 `PRAGMA query_only = ON`，并直接执行 `SELECT`，避免 `list_semantic` 等可能触发过期更新的读取方法影响结论。提交与回滚两格均确认：暂停期间未提交内容不可见，事务结束后要么完整出现，要么完全无新增。

### 2.2 删除与旧 B 重放的双序写竞争

预置后，目标语义行同时关联来源 A 与实际复用来源 B；目标行 ID 在 A/B 间复用，B 的复用来源已写入关联表。两种顺序都由第二个连接先记录“已尝试进入事务”，再由主线程释放第一个连接，事件顺序由测试断言固定。

| 先获得写事务的一方 | 实测事件顺序 | 竞争结果 | 最终状态 |
| --- | --- | --- | --- |
| 删除 | `delete_markers_written` → `replay_attempted` → `delete_released` → `replay_entered` | 删除返回 `True`；旧 B 重放抛出 `MemorySourceDeletedError`，无新增行 | A/B 来源均被标记；目标键所有语义行（含非活动行）为空；目标复用关联计数为 0；A/B 摘要、对照事实及其他 owner 快照不变；重开后一致 |
| 旧 B 重放 | `replay_fact_done` → `delete_attempted` → `replay_released` → `delete_entered` | 重放先提交并复用原目标行 ID；删除随后返回 `True` | 与删除先手相同的最终边界：A/B 被标记、目标无重建、关联清空、对照及其他 owner 不变；重开后一致 |

两种顺序在最终状态上均额外通过 API 回放旧 B 会话，响应为 HTTP `409`，错误码为 `memory_source_deleted`。这表明连接级竞争结束后，来源级删除语义与 API 冲突映射保持一致。

### 2.3 删除回滚后等待方复用

在临时库安装“第二条删除标记写入即中止”的 SQLite 触发器。删除事务先删除目标行并写入第一条来源标记，在第二条标记写入前暂停；此时旧 B 重放连接已尝试 `BEGIN IMMEDIATE` 并阻塞。释放删除连接后：

- 第二条标记触发 `sqlite3.IntegrityError`，删除事务整体回滚并返回异常；
- 等待中的旧 B 重放随后进入事务，正常返回原目标行 ID，未产生新语义行；
- 最终删除标记为空，目标行与对照事实保持原样，A/B 复用关联仍为 1 条，其他 owner 快照不变；
- 关闭重开后状态一致，`is_source_deleted` 对 A/B 均为 `False`。

该格同时证明：删除事务内的部分写入不会泄漏为假标记，回滚释放锁后等待方可以正常复用原行。

### 2.4 busy / timeout 记录

5 个专项用例全部通过，未出现 `sqlite3.OperationalError`、busy 或 timeout；没有使用 `sleep` 或固定延时。第二连接在释放前均已到达 `BEGIN IMMEDIATE` 尝试点，并由事件顺序证明其进入事务发生在第一连接释放之后。若出现 busy/timeout，线程异常会被测试按非业务冲突暴露，不会误记为 `MemorySourceDeletedError`。

## 3. 证据分列

### 3.1 实测证据

- 提交与回滚两格的暂停快照、结束快照、重开快照均满足预期；
- 删除先手与重放先手两格均完成真实双连接写锁竞争，事件顺序断言通过；
- 两格最终均核验 A/B 删除标记、目标键无行、复用关联清空、摘要/对照/其他 owner 不变及重开持久性；
- 两格均通过 API 核验旧 B 回放返回 `409 memory_source_deleted`；
- 删除回滚格由真实 SQLite 触发器制造回滚，等待方旧 B 成功复用且无假标记；
- 全部 5 个专项用例退出码 0。

### 3.2 静态推断

- `SQLiteMemoryStore` 的写入口使用 `BEGIN IMMEDIATE`，写事务之间由 SQLite 写锁串行化；WAL 下独立读连接只能看到最近已提交快照。
- 删除语义行的同一事务内会写入实际来源与复用来源标记，并清理该行的复用关联；因此删除先提交时，等待方重放会在来源检查处被拒绝。
- 删除事务回滚会撤销同事务内的行删除、标记写入与关联清理，等待方恢复后可继续复用未删除行。
- 上述静态结论仅解释本次单进程双连接实测，不等价于对多进程、网络文件系统或数据库故障恢复的证明。

### 3.3 未验证边界

- 真实 Postgres 的事务隔离、锁等待与冲突映射；
- 多进程或多主机并发访问同一 SQLite 文件；
- 断电、WAL 损坏或崩溃恢复；
- 真实模型抽取、真实工作流复用同一 run ID 的并发行为；
- 性能、吞吐、锁等待分布与高并发下的超时比例。

## 4. 测试命令与结果

本地环境：Python 3.11.15，`uv 0.11.10`（macOS arm64），离线缓存 `UV_CACHE_DIR=/tmp/uv-cache`；未联网安装，未修改 `uv.lock`。

### 4.1 卡面专项

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_write_contention.py
```

- 退出码：0
- 结果：`5 passed`

离线缓存复跑：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_write_contention.py
```

- 退出码：0
- 结果：`5 passed`

### 4.2 回归

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_shared_source.py \
  tests/unit/test_memory_delete_replay.py \
  tests/unit/test_memory_write_recovery.py \
  tests/unit/test_memory_reopen.py \
  tests/unit/test_tiered_memory.py
```

- 退出码：0
- 结果：`54 passed, 13 skipped`
- 跳过原因均为本地缺少 `langgraph.graph`（`No module named 'langgraph'`），未将跳过计为通过；共享来源、删除重放、原子写入、重开与分级记忆回归均未回退。

### 4.3 锁定 extra 尝试

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent \
  pytest -q tests/unit/test_memory_write_contention.py
```

- 退出码：1
- 失败阶段：依赖解析，测试尚未启动
- 原因：离线缓存缺少 `pyarrow==26.0.1` 的 macOS arm64 cp311 wheel（由 `streamlit==1.67.0` 依赖）
- 处理：按卡面未联网安装、未临时安装、未改锁文件；锁定 extra 的 CI 实跑结果待同版 CI 补充，本地标记为未核实

## 5. 扫描与改动范围

- 交付前对两份新增文件的完整新增内容做了等价密钥形态自查：短横线前缀长标识、常见代码托管令牌前缀、云访问密钥前缀、私钥标题词、通用唯一标识符与长十六进制字面量均 0 命中。
- 完整新增内容行尾空白检查通过；未改动既有 token 夹具行。
- 仅新增 `tests/unit/test_memory_write_contention.py` 与 `docs/enterprise/memory-write-contention.md`。
- 未修改产品代码、依赖、锁文件或实际数据库；未合并 `main`，未推送；工作区改动由 runner 自动暂存提交、扫描并代推。

## 6. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_write_contention.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_shared_source.py \
  tests/unit/test_memory_delete_replay.py \
  tests/unit/test_memory_write_recovery.py \
  tests/unit/test_memory_reopen.py \
  tests/unit/test_tiered_memory.py
```

具备锁定 extra 的同版 CI 环境可复跑：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_memory_write_contention.py
```
