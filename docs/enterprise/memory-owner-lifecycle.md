# EA-023 记忆 owner 配置切换生命周期核查（A→B→A）

日期：2026-12-26  
分支：`sol/ea-023-memory-owner-lifecycle`  
基线：EA-022 双审合并提交（完整 SHA 见执行回执）  
新增文件：`tests/unit/test_memory_owner_lifecycle.py`、`docs/enterprise/memory-owner-lifecycle.md`

## 1. 核查目标

用断网本地 SQLite + `TestClient` 走真实企业入口 `create_enterprise_app`，验证同角色（analyst）只更换合成凭据、配置按 A→B→A 切换并关闭重开时：

- 记忆路由仍按 `operator.owner_id` 隔离，A 与 B 的记录互不可见、互不可读删；
- A 的删除标记在 B 写入相同 `thread_id`/`run_id` 与相同 `fact_key` 后不被解除；
- 恢复 A 后保留记录、删除标记与旧重放 409 仍在，B 内容不可见；
- 未更换凭据的另一角色（viewer）作为对照，其记录跨 A/B/A 保持不变。

本卡只新增测试与文档，不改产品代码、配置、权限身份模型、数据与依赖。

## 2. 实测矩阵（A→B→A，三次关闭重开）

| 阶段 | 凭据与配置 | 实测结果 | 证据 |
| --- | --- | --- | --- |
| A | analyst 合成凭据 A + viewer 合成凭据 | A 写入 keep/drop，viewer 写入 view；A 读取 keep 语义/摘要；在 A 删除 drop 之前，viewer 对 drop 语义 ID 的 GET/DELETE 均为 404，随后 A 仍可读取 drop 原内容，再由 A 删除 drop 语义/摘要得 204、GET 404，旧 `thread_id`/`run_id` 重放返回 `409 memory_source_deleted`，列表仅余 keep；viewer 列表仅见自身（上述 viewer 404 是 owner 隔离证据，不是记录缺失） | `test_owner_config_switch_a_b_a_preserves_isolation_and_delete_markers` |
| B | 同角色 analyst 换合成凭据 B，viewer 凭据不变 | 旧 A 凭据访问列表、context、读取/删除 A keep 语义 ID、写会话均 `401`；B 列表为空、context 不含 A 内容，对 A keep 的语义/摘要 ID 读删均 404（A drop 已删，未复测），并尝试删除 viewer 语义 ID 得 404；B 用与 A 相同的 `thread_id`/`run_id` 和 `fact_key` 主动写入成功（201），得到独立新 ID 且列表/context 仅见自身；viewer 列表、自身摘要/语义快照不变；viewer context 仅在 B 阶段核对返回自身语义 ID（无跨阶段比较） | 同上 |
| A 恢复 | 切回 analyst 凭据 A，viewer 凭据不变 | keep 摘要与语义快照逐字段一致；drop 语义/摘要仍 404 且旧重放仍 `409 memory_source_deleted`（证明 B 的相同来源写入未解除 A 的标记）；A 的列表/context 仅见自身 keep 内容，对 B 的两条语义 ID 读删均 404；viewer 列表与自身摘要/语义快照不变 | 同上 |
| B 复开 | 再次切回 analyst 凭据 B | B 的两条语义快照保持不变；仅对 A 的 keep/drop 两个语义 ID 做 GET，均 404（B 复开未再测删除或摘要 ID） | 同上 |

### 隔离与删除标记核对

- owner 隔离：`owner_id` 由角色与凭据共同派生，换 analyst 凭据即换 owner；B 的列表为空、context 不含 A 内容，且对 A keep 的语义/摘要 ID 读删 404（A drop 已删）；A 恢复后的列表/context 仅见自身，且对 B 的两条语义 ID 读删 404。
- 标记隔离：删除标记按 owner + `thread_id` + `run_id` 的摘要存储。B 在相同 `thread_id`/`run_id` 写入成功，且 A 恢复后旧重放仍 409，说明 B 的写入不解除 A 的标记、B 自身也不被 A 的标记阻塞。
- viewer 对照：viewer 凭据在 A 初次、B、A 恢复三个阶段被核对（B 复开未再核对 viewer）；三阶段列表均仅见自身，A 初次、B、A 恢复均读取自身摘要/语义快照且保持一致，B 阶段 context 仅返回自身语义记录（无跨阶段比较）；A 初次在 A 删除 drop 之前断言 viewer 对 drop 语义 ID 的 GET/DELETE 均为 404，随后 A 仍可读取 drop 原内容，再由 A 删除成功 204，该 404 属 owner 隔离证据而非记录缺失；B 阶段另有 analyst B 删除 viewer 语义 ID 为 404。
- 口径纪律：上述「不可见」均指 API 按 owner 过滤后的不可见，不等于物理删除；A 的 keep 记录在数据库中仍存在，drop 删除是显式删除并留下来源删除标记。

## 3. 实测证据

环境：CPython 3.11.15，`.venv` 由 `uv sync --offline` 按既有 `uv.lock` 还原；断网，无外部服务、模型或真实数据。  
测试数据：临时目录 SQLite + 短合成标识；未使用 holdout、真实业务/个人数据或凭据原值。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `uv run --offline pytest -q tests/unit/test_memory_owner_lifecycle.py` | 1 passed | 0 |
| `uv run --offline pytest -q tests/unit/test_memory_api_privacy.py` | 1 passed | 0 |
| `uv run --offline pytest -q tests/unit/test_tiered_memory.py` | 13 passed, 2 skipped（缺 `langgraph`） | 0 |
| `uv run --offline pytest -q tests/unit/test_memory_delete_replay.py` | 14 passed, 3 skipped（缺 `langgraph`） | 0 |
| `uv run --offline pytest -q tests/unit/test_memory_shared_source.py` | 10 passed, 1 skipped（缺 `langgraph`） | 0 |
| `uv run --offline pytest -q tests/unit/test_memory_backup_restore.py` | 2 passed | 0 |

跳过项均因本地离线缓存缺少可选依赖 `langgraph`，非断言失败；未临时安装或修改锁文件。

## 4. 静态推断与未验证边界

### 静态推断（未实跑）

- 生产默认入口 `create_enterprise_app` 的 `operator` 依赖同样由角色与 bearer 凭据派生 `owner_id`，本卡使用同一真实入口，故同一机制适用于配置化凭据切换。
- 新测试未标记 `live`，会被 CI 的 `tests/` 收集；`.github/workflows/ci.yml` 现有两个 job：`test` 以 `uv run --locked --extra course --extra agent pytest -m 'not live'` 运行，`release-containers` 做双应用容器认证冒烟。本卡未修改 CI 配置。

### 未验证边界

- 未验证真实部署中同角色多用户共用同一凭据或同一 owner 的场景（本卡只用同角色单凭据切换）。
- 未验证生产凭据轮换流程、密钥托管与回滚操作；配置从 B 回切到 A 只是隔离测试手段，不构成生产凭据恢复建议。
- 未验证代理、容器或数据库层日志在切换期间是否泄露 owner 或凭据；本卡不覆盖日志采集链路。
- 未验证带 `course`/`agent` extra 的完整本地运行：离线缓存缺 `pyarrow` 等 wheel，故 CI 双 job 与 extra 用例仅在静态配置层核对，未在本地实跑。
- 未验证真实数据库（PostgreSQL）后端；本卡使用断网临时 SQLite。

## 5. 复现

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync --offline
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_owner_lifecycle.py
```

如需完整回归：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_memory_api_privacy.py \
  tests/unit/test_tiered_memory.py \
  tests/unit/test_memory_delete_replay.py \
  tests/unit/test_memory_shared_source.py \
  tests/unit/test_memory_backup_restore.py
```
