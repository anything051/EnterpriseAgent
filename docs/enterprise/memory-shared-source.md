# EA-018 跨 run 共用事实行删除与来源边界核查

> 分支：`sol/ea-018-memory-shared-source`
> 基线：`0475d036`（EA-017H 合并后提交）
> 基线核对：`HEAD` 与 `origin/main` 均为 `0475d036`；本地 `main` 引用停在旧提交 `16680d42`，未作为任务基线。
> 日期：2026-12-25
> 范围：仅新增 `tests/unit/test_memory_shared_source.py` 与本文件；未修改产品代码、依赖、真实库、权限、删除语义或模型配置。
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自复核或复现。
> 后续更新（EA-019，2026-12-25）：本文件保留 EA-018 当时的实测记录；EA-019 已补充“实际复用被删事实行的来源也纳入来源删除标记”的最小关联，详见 2.3 与 `memory-delete-replay.md`。

## 1. 核查目标与方法

本卡核查跨 run 共用同一语义事实行时的删除、来源归属与重放边界。测试使用 pytest `tmp_path` 下的临时 SQLite、进程内 FastAPI `TestClient`、合成 owner/thread/run 与固定 UTC 时间；不接触真实业务数据、holdout、外部服务或真实模型。

固定测试时钟：写入事件时间 `2026-06-01T09:00:00+00:00`，创建与删除观察时间 `2026-06-02T09:00:00+00:00`，目标事实有效期 `2026-07-01T09:00:00+00:00`。A、B、C 为同一 analyst owner、同一 thread 下不同 run；viewer 为另一 owner，用同键同内容作隔离对照。目标事实与独立对照事实均通过 API 显式提交，避免依赖模型抽取。

## 2. 实测结果矩阵

| 阶段 / 动作 | 响应与层级 | ID / 来源变化 | 有效状态与 context | 结论 |
| --- | --- | --- | --- | --- |
| A 首次提交目标偏好与独立对照事实 | 201；新增摘要 A、目标 semantic、对照 semantic | 目标与对照的 `source` 均指向 `thread:<T>/run:A` | 两者 `active=true`；目标保留固定 `valid_until`；context 返回对应 semantic 与摘要 | 建立来源 A 的共享事实行 |
| B 删除前提交同 owner、同键、同内容、同有效期 | 201；新增摘要 B；目标 semantic 复用 A 的行 | 目标响应 `memory_id` 与 A 相同，`source` 仍为 `run:A`；摘要 B 有独立 ID | 目标仍 `active=true`；context 命中同一目标 ID/source A | **复用已有行**；行归属仍是 A，不是 B |
| viewer 另一 owner 提交同键同内容 | 201；viewer 有独立摘要与 semantic | viewer 目标 ID 与 analyst 不同；owner 隔离 | viewer context 返回 viewer 目标，analyst context 仍返回 analyst 目标 | 跨 owner 同键同内容隔离 |
| 删除 analyst 共享目标行 | 204；目标 semantic 消失 | 删除标记写入 `(owner=analyst, thread=<T>, run:A)`；A/B 摘要均保留；对照事实仍归属 A | 目标不再出现在列表或 context；对照事实仍 `active=true`；viewer 数据不变 | 标记归属实际来源 A，未标记 B 或 viewer |
| 关闭应用并重新打开同一 SQLite | 重开后 GET/context 与删除后一致 | 目标 ID 仍不存在；标记仍在；A/B 摘要与对照 ID/source 不变 | 对照与摘要仍可检索；目标 context 为空；viewer 目标不变 | 正常关闭/重开保持删除与来源边界 |
| A 旧 POST 重放两次 | 两次均 409，错误码 `memory_source_deleted` | 无新 episodic/semantic，无旧目标 ID 重建；标记仍只有 A | 响应不包含目标 ID/内容；列表、context、viewer 均不变 | 来源级阻止对来源 run 生效 |
| B 旧 POST 重放两次 | 第一次 201，第二次 201 幂等 | 第一次复用摘要 B，生成**新目标 ID**，`source` 改为 `run:B`；对照仍复用 A；第二次返回同一新 ID，无重复行 | 新目标 `active=true`，context 命中 `run:B` 新行；A 的标记不变 | **非来源 run 重新创建**；来源级阻止不等于全局遗忘 |
| B 已有报告 resume（会话存储替身） | 本地未实跑：缺少 `langgraph.graph`，用例跳过 | 测试夹具准备验证：摘要 B 命中后不重写目标；标记仍只在 A | 测试断言保留摘要与对照，目标 context 不重建 | 本地**未核实**；仅代码静态推断为保留摘要命中，待锁定 extra CI 实跑 |
| 删除后首次提交新 run C | 201；新增摘要 C、新目标行；对照复用 A | 新目标 ID 与原删除 ID 不同，`source` 为 `run:C`；摘要 C 为新 ID | 新目标 `active=true`，context 命中 `run:C`；A/B 摘要和对照仍在；viewer 不变 | **新 run 主动重供**；新来源可重新写入同键事实 |

### 2.1 四种结果归类

1. **复用已有行**：B 在删除前提交相同偏好时，API 返回 A 创建的目标 ID 与来源 A；`_add_fact_locked` 只在同 owner、同键、同内容、同有效期下复用活动行。
2. **非来源 run 重新创建**：删除只标记实际来源 A；B 的旧 POST 重放未被标记，首次重放生成归属 B 的新目标行，第二次重放幂等复用该新行。
3. **保留摘要命中**：resume 路径先检查该 run 是否已有 episodic 摘要；若摘要仍在，`_record_memory` 直接返回，不重新提交语义事实。该路径的替身测试在本地因缺 `langgraph` 跳过，结论仅列为静态推断，未冒充实测。
4. **新 run 主动重供**：新 run C 未被标记且没有旧摘要，首次提交会新建摘要 C 与归属 C 的目标事实，属于显式的新来源写入。

### 2.2 删除标记与来源边界

- 删除目标 semantic 行后，`deleted_memory_sources` 仅新增一条标记；`is_source_deleted` 对 analyst/A 为真，对 analyst/B 与 viewer/A 为假。
- 删除不删除同来源或同 owner 的其他行：摘要 A、摘要 B、独立对照事实和 viewer 的目标事实均保留。
- 重开后的标记仍只阻止来源 A；B 重放和 C 首次提交都能重新写入同一 `fact_key`（EA-018 当时口径；EA-019 已把实际复用来源也纳入标记，见 2.3）。因此语义仍是“来源级删除与重放保护”，不是“按 owner + fact_key 全局遗忘”。
- 若未来需要全局遗忘，应另行评估删除范围、跨来源历史清理和恢复策略；本卡不修改产品删除语义，也不扩大删除范围。

### 2.3 EA-019 后续修订（当前口径）

- **实际复用来源一并标记**：语义事实行被另一来源复用时，`semantic_memory_reusers` 在同一事务内记录 `(memory_id, 复用方 source_digest)`，按主键去重，不保存内容或令牌。删除该事实行时，原来源与已记录复用来源一并写入 `deleted_memory_sources`，并清理该行关联；任一步失败整体回滚。
- **旧 B 重放改为拒绝**：因此 EA-018 矩阵中“B 旧 POST 重放生成新目标 ID”的旧行为在 EA-019 后变为 `409 memory_source_deleted`；旧 A、旧 B 同来源重放均被拒绝且无新增事实。已有摘要的 B 走 `resume` 时仍由 `has_episodic` 命中短路，不重建目标事实，报告可恢复。
- **仍非全局遗忘**：标记只覆盖被删事实行的原来源与实际复用来源，不按 `owner + fact_key` 或内容全局屏蔽；未复用该行的其他 run、新 run 主动重供、不同 owner、不同有效期仍可写入，已被替代的不同事实 ID 不受牵连；删除摘要也不会把标记传播给语义行复用方。
- **兼容与边界**：旧库打开时自动补建空的关联表，不回填无证据历史；未验证边界仍包括真实 Postgres、多进程并发、断电/WAL 崩溃恢复与真实模型抽取。

## 3. 证据分列

### 3.1 API 实测

已通过进程内 API 实跑并断言：

- 共享事实删除前，A/B 目标返回同一 ID 与来源 A；摘要 A/B 各自独立。
- 删除后，标记只归属 A；摘要 A/B 与对照事实保留；viewer 隔离不变。
- 正常关闭并重开 SQLite 后，上述删除、标记、摘要、对照与 context 状态保持。
- A 旧 POST 两次均 409 且无重建；B 旧 POST 首次重建归属 B 的新行、第二次幂等；新 run C 首次提交创建归属 C 的新行。
- 每次操作后核对响应状态、列表层级、ID、`source`、`source_session`、内容、`active`、`valid_until` 与 context 实际返回。

### 3.2 测试替身

- 已有报告 resume B 使用 `SessionService` + `_FakeSessionStore`，只覆盖 completed report 分支，不调用真实图执行或模型。
- 该用例在本地因缺少 `langgraph.graph` 被 pytest 跳过，未取得本地实测通过证据；需由具备锁定 extra 的同版 CI 实跑。

### 3.3 静态推断

- `SQLiteMemoryStore.delete` 从被删 semantic 行读取 `source_thread_id/source_run_id` 后写入删除标记；因此标记对应事实行的实际来源，而不是删除请求方或同键的其他 run。
- `SQLiteMemoryStore._add_fact_locked` 先检查当前来源是否被删除；未删除时先查同来源重复行，再查同 owner 活动行是否可复用，否则创建新行。
- `SessionService._record_memory` 在 `has_episodic(owner, thread, run)` 为真时提前返回；因此已有摘要的旧 run resume 静态上不会重新提交事实。该结论待 CI 实跑确认。

## 4. 测试与命令

本地环境：Python 3.11.15，`uv 0.11.10`，离线缓存；未联网安装，未改 `uv.lock`。

### 4.1 卡面专项

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_shared_source.py
```

- 退出码：0
- 结果：`4 passed, 1 skipped`
- 跳过：resume B 用例，原因 `No module named 'langgraph'`

### 4.2 回归

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_delete_replay.py \
  tests/unit/test_memory_write_recovery.py \
  tests/unit/test_memory_reopen.py \
  tests/unit/test_tiered_memory.py
```

- 退出码：0
- 结果：`44 passed, 12 skipped`
- 跳过均为本地缺少 `langgraph.graph`；未将跳过计为通过。
- 合并复跑专项与四组回归：`48 passed, 13 skipped`，退出码 0。

### 4.3 锁定 extra 同版 CI 入口尝试

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent \
  pytest -q tests/unit/test_memory_shared_source.py
```

- 退出码：1
- 失败阶段：依赖解析；本地离线缓存缺少 `pyarrow==26.0.1`（`streamlit==1.67.0` 依赖）的 macOS arm64 cp311 wheel。
- 按卡面未联网安装、未临时安装、未改锁文件；锁定 extra 与 resume 用例留待同版 CI 实跑。

### 4.4 提交前 diff 扫描

- 对两份新增文件按等价密钥形态正则检查：短横线前缀长 slug、代码托管令牌前缀、云访问密钥前缀、私钥标题词、通用唯一标识符与长十六进制字面量均 **0 命中**。
- 新增文件行尾空白检查通过；未改动既有 token 夹具行。

## 5. 未验证边界与兼容取舍

未验证：真实 Postgres、多进程并发删除/重放、断电/WAL 崩溃恢复、真实 LLM 抽取、真实工作流是否复用同一 run ID、锁定 extra 下的 resume 实测。

兼容取舍：EA-018 当时只标记原来源；EA-019 将来源级阻止扩展到该行的实际复用来源，但仍不扩大为 owner + fact_key 的全局遗忘。未复用该行的其他 run 或新 run 主动重供仍可重新建立同键事实；该取舍避免破坏其他来源的合法历史，但意味着“删除一个共享行”不保证该事实在所有 run 中永久消失。

## 6. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_shared_source.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_delete_replay.py \
  tests/unit/test_memory_write_recovery.py \
  tests/unit/test_memory_reopen.py \
  tests/unit/test_tiered_memory.py
```

在具备锁定 `course`/`agent` extra 的同版 CI 环境：

```bash
uv run --locked --extra course --extra agent pytest -q tests/unit/test_memory_shared_source.py
```

## 7. 改动文件

- `tests/unit/test_memory_shared_source.py`：新增共享事实来源、删除标记、重开、A/B/C 重放、resume 替身与跨 owner 隔离测试。
- `docs/enterprise/memory-shared-source.md`：记录实测矩阵、证据分列、兼容取舍与未验证边界。
