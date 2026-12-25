# EA-015 记忆单次写入原子化修复（合成临时库、故障注入）

> 分支：`sol/ea-015-memory-atomic-write`
> 基准：`a7eea31a8334c3ce579aa6503a73bc1c9fb66d43`（EA-014 交付；认领时核对 `origin/main` 与该 SHA 一致）
> 日期：2026-12-25
> 范围：仅修改
> `src/enterprise_rag/apps/enterprise_agent/memory/store.py`、
> `src/enterprise_rag/apps/enterprise_agent/memory/service.py`、
> `tests/unit/test_memory_write_recovery.py`、本文件。
> 未修改外部接口、表结构、会话授权、依赖、`uv.lock`、真实库或部署配置。
> 贡献归属：本轮实现、测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自执行或复核。

## 1. 背景与修复口径

EA-014 在基准 `a7eea31` 上实测确认：`MemoryService.record_session` 先独立提交
episodic 摘要，再逐条独立提交语义事实；中途受控异常会留下「episodic 已写、事实部分缺失」
的半写入。`SessionService._record_memory` 以 `has_episodic` 作为完成判据，重入时静默跳过，
无法补齐旧残留。

EA-015 的修复口径是**优先防止新增半写入**：

1. 单次 `record_session` 的摘要、全部事实以及过期/覆盖状态变更放在同一 SQLite 事务和同一连接锁内。
2. 失败时整体回滚并原样传播异常；独立 `save_session` / `add_fact` 的既有提交语义保持不变。
3. 不删除 `has_episodic` 守卫、不用事实条数判断完成，避免重放已删除或过期记忆。
4. 旧版历史残留无法与用户主动删除可靠区分，**不自动回填、不迁移**；本卡只修新写入。

## 2. 修前 / 修后（实现层）

### 2.1 修前（EA-014 基准 `a7eea31`，静态）

- `MemoryService.record_session` 调用 `store.save_session`（内部 `with self._lock, self._conn`，独立提交），
  随后循环调用 `store.add_fact`（每个事实各自 `with self._lock, self._conn`，独立提交）。
- 摘要与事实之间、事实与事实之间没有跨语句事务；任一事实写入抛错时，之前已提交的行不会回滚。
- `SessionService._record_memory` 在 `has_episodic` 为真时直接返回。

### 2.2 修后（本卡，静态）

- `store.py` 拆出事务内辅助方法：
  - `_save_session_locked`：只做查询/插入，不加锁、不进入 `with self._conn`。
  - `_add_fact_locked`：只做过期更新、查重、覆盖与插入，不加锁、不进入 `with self._conn`。
- 公开方法 `save_session` / `add_fact` 仍各自执行 `with self._lock, self._conn`，独立调用时保持原有提交语义。
- 新增 `SQLiteMemoryStore.record_session(owner, thread, run, summary, occurred_at, created_at, turn_count, facts)`：
  在**一次** `with self._lock, self._conn` 内先调用 `_save_session_locked`，再依次调用 `_add_fact_locked`。
  SQLite 连接上下文在异常时回滚整笔事务，异常原样向上传播；成功时一次性提交。
- `MemoryService.record_session` 只负责提取并委托给 `store.record_session`，再组装 `SessionEndResponse`。
- `SessionService._record_memory` 的 `has_episodic` 守卫**未改**（且 `sessions.py` 不在本卡文件范围）。
  因为新写入失败会整体回滚、不留下 episodic，所以异常后重入会重新进入写入；成功完成后的重放仍被守卫跳过。

### 2.3 历史限制（有意不处理）

- 修前代码留下的历史半写入（episodic 存在但事实缺失）与用户主动删除事实在现有表结构下不可区分；
  因此 `has_episodic` 提前返回保留，**不自动回填、不迁移**。需要人工判断时应另立卡设计显式标记/迁移方案。
- 直接调用 `MemoryService.record_session` 仍是幂等写入接口，会按内容查重补齐缺失事实；
  「重放已完成 run 不复活已删除事实」针对的是 `_record_memory` / `resume` 的已完成 run 重入路径。
- 本次只覆盖单连接 SQLite 事务语义；不改变多进程竞争、断电/WAL 恢复或真实 Postgres 会话存储行为。

## 3. 测试设计（静态说明）

- 数据库：pytest `tmp_path` 下的真实 SQLite 文件；合成 owner（`synthetic-recovery-owner-*`）、
  合成会话文本；直接路径使用固定 UTC 时间 `T0=2026-06-01T09:00:00Z`，钩子路径不传时间、
  按实际事件时间（调用前后墙钟区间）核对。不接触真实用户库、holdout、敏感数据或外部服务。
- 故障注入：测试包装事实写入缝。修复后优先包装事务内 `_add_fact_locked`；同一套测试在修前代码上
  自动回退包装 `add_fact`。分别在**第 1 条**和**第 2 条**事实写入委派前抛 `InjectedFault`。
- 每次注入后先在**同一连接**断言无残留，再 `store.close()` 并用全新 `SQLiteMemoryStore` 重开同一文件复核。
- 冲突链种子：先写入 `identity:name=OldAlice`，再写入 `identity:name=MidAlice`（带 `valid_until`，
  形成 `supersedes` / `superseded_by` / `invalidation_reason` / `invalidated_at` 历史），
  然后让新会话的第一条事实覆盖 `MidAlice`、第二条事实注入失败，比较失败前后原始 semantic 行完全一致。
- `resume → _run` 已有报告分支：使用合成 `SessionStore` 替身（`lock_run` / `prepare` 返回已完成报告行，
  `save_report` 与 `checkpointer` 被调用即失败），配合真实 `MemoryService` 与临时 SQLite 库；
  **不连接真实 Postgres**，也不构成端到端会话编排验证。

## 4. 实测结果

### 4.1 红绿对照（同一套新测试）

- 红（把 `store.py` / `service.py` 临时还原为基准 `a7eea31`，保留新测试；环境：项目 `.venv`，
  缓存 `langgraph==1.3.4`）：
  - 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_write_recovery.py`
  - 结果：**9 failed, 6 passed**（退出码 1，0.17s）。
  - 失败项覆盖：第 1/2 条事实故障后同连接/重开残留、覆盖旧事实后失败未回滚、钩子两注入点残留、
    钩子冲突链被提前覆盖、跨 owner 失败残留、`resume` 已有报告分支失败残留。
- 绿（修复后，同一缓存 `langgraph==1.3.4`）：
  - 卡面测试：**15 passed**（退出码 0，0.76s）。
  - 回归：`tests/unit/test_memory_reopen.py tests/unit/test_tiered_memory.py` → **24 passed**（退出码 0，0.31s）。

### 4.2 无 `agent` extra 时的跳过情况（同一修复后代码）

- 卡面测试：**8 passed, 7 skipped**（退出码 0）。
  - 跳过 7 条：`_record_memory` / `resume` 相关用例因 `pytest.importorskip("langgraph.graph")` 跳过
    （2 条钩子重试参数化、1 条钩子冲突链、1 条零事实钩子路径、1 条历史残留、1 条删除重放、1 条 resume）。
- 回归：**22 passed, 2 skipped**（`test_tiered_memory.py` 中 2 条 langgraph 用例跳过）。
- 无 extra 的跳过**不计入关键路径实跑**；上述钩子/resume 关键路径以 4.1 的临时 `langgraph==1.3.4` 实跑为准。

### 4.3 环境与锁定 extra 说明

- 环境：CPython 3.11.15，项目 `.venv`，断网（`UV_CACHE_DIR=/tmp/uv-cache`，`--offline`），
  未联网、未调用模型或外部服务。
- `uv.lock` 锁定 `langgraph==1.2.23`、`langgraph-checkpoint-postgres==3.2.1`；本机离线缓存只有
  `langgraph==1.3.4`、`langgraph-checkpoint-postgres==3.3.0`，缺少锁定版本 wheel。
  因此**锁定 `agent` extra 未在本地实跑（未核实）**；本地钩子/resume 实跑使用的是缓存中的
  `langgraph==1.3.4`、`langgraph-checkpoint==4.4.1`、`langgraph-prebuilt==1.1.3`、
  `langgraph-sdk==0.3.14`、`ormsgpack==1.13.1`，版本差异如实记录，未改 `uv.lock`。
- 同版 CI：本轮未在本地运行，**未核实**；需 runner 推送后由 CI 在锁定 `agent` extra 下复核。

## 5. 实测覆盖点（合成临时库）

1. 第 1/2 条事实写入前注入异常：异常传播；同连接与重开后 episodic、semantic 均为空，`has_episodic` 为 False。
2. 预置旧事实被第一条覆盖后第二条失败：同连接与重开后原始 semantic 行（内容、`active`、`valid_until`、
   `supersedes`、`superseded_by`、`invalidation_reason`、`invalidated_at`）与失败前逐字段一致，无新增摘要。
3. 直接 `record_session` 两注入点各重试两次：1 条 episodic + 2 条 semantic，两次返回 memory_id 稳定，
   来源、`occurred_at=T0` 正确，无 inactive/冲突；另覆盖已有冲突链时只保留一条链（共 4 行、2 条 active）。
4. `_record_memory` 钩子两注入点各重试两次：1/2 结果、稳定 ID、来源正确，`occurred_at` 落在实际调用墙钟区间
   且语义事实与摘要时间一致；冲突链场景只保留一条链。
5. 跨 owner 同 thread/run 隔离：失败后 owner A 无残留，owner B 正常写入，两侧 ID 与 `context()` 不串入。
6. 零事实会话：直接路径与钩子路径均正常完成（仅 episodic，无 semantic），重放不重复。
7. 历史残留：人工构造 episodic + 1 条事实的旧式残留，重入 `_record_memory` 不自动补齐（有意保留限制）。
8. 删除单条事实后重放已完成 run：事实保持删除状态，不复活。
9. `resume → _run` 已有报告分支：合成 `SessionStore` 替身 + 真实记忆服务/临时库；故障后同连接无残留，
   重入补齐 1/2，报告对象保持不变，`save_report` 与 `checkpointer` 均未被调用（不重新生成报告）。

## 6. 证据等级与边界

- **已实测**：上述合成临时 SQLite + 受控应用层异常场景；不含任何真实业务数据。
- **静态确认**：事务边界、独立 `save_session` / `add_fact` 提交语义、`_record_memory` 守卫未变。
- **未验证 / 不外推**：
  - 锁定 `agent` extra 与同版 CI 未在本地实跑；
  - `SessionStore` 为合成替身，未连接真实 Postgres，不构成端到端会话编排验证；
  - 未验证 SIGKILL、断电、磁盘 I/O 失败、WAL 损坏、多线程/多进程并发写同一 `(owner, thread, run)`；
  - 未验证真实用户库或生产部署。

## 7. 入口、调用链与后续接手

- 写入入口：`MemoryService.record_session`（`memory/service.py`）→
  `SQLiteMemoryStore.record_session`（`memory/store.py`）→ `_save_session_locked` + 循环 `_add_fact_locked`。
- 会话重入入口：`SessionService.resume` / `_run`（`agents/sessions.py`，本卡未改）→
  `_record_memory`（`has_episodic` 守卫）→ `MemoryService.record_session`。
- 考试后建议按以下顺序阅读与复现：
  1. 读 `store.py` 的 `_save_session_locked` / `_add_fact_locked` / `record_session` 与 `service.py` 的委托关系；
  2. 跑卡面测试并分别用「无 extra」与「锁定 agent extra」观察跳过/执行差异；
  3. 亲自做的小改动候选：为 `record_session` 增加多线程并发写测试；或设计显式的历史残留标记/迁移方案并评估风险。
