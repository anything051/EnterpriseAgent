# EA-030 可靠性评测分组执行配置记录

> 分支：`sol/ea-030-reliability-group-config`
> 基准：`9f9868c7`（EA-029 合并后提交，与卡面 base 一致；完整 SHA 见回执）
> 日期：2026-12-26
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/evaluate_reliability.py`，新增 `tests/unit/test_reliability_group_config.py` 与本文件。未修改历史归档、EA-029 测试、评分/预算/样本/提示词/业务逻辑、依赖、锁文件或 CI。
> 贡献归属：本轮代码与文档由 AI 按任务卡完成；用户确认任务范围与约束，尚未亲自复核或复现。

## 1. 本阶段实际实现

- 在 `evaluate_reliability.py` 新增单一分组配置表 `GROUP_EXECUTION`，并新增 `group_configs()` 生成可写入 `config.json` 的只读快照。
- `run()` 写 `config.json` 时增量增加 `groups` 字段，逐组记录：
  - `enable_sessions`：实际传给 `create_enterprise_app` 的开关值；
  - `session_retry`：实际传给 `create_enterprise_app` 的开关值；
  - `session_retry_effective`：该开关在本次执行路径上是否可达，计算为 `enable_sessions and session_retry`；
  - `method`：任务请求使用的 HTTP 方法；
  - `route`：静态路由模板，不含具体线程或运行标识。
- 现有客户端构造、线程创建、任务请求方法与结果解包全部改为读取 `GROUP_EXECUTION`，严格保持原有行为。
- 未改动 `summarize()` 的指标、预算、样本或报告口径；旧 `config.json` 没有 `groups` 字段时仍可离线复算。

## 2. 分组配置与语义

| 组别 | enable_sessions | session_retry | session_retry_effective | method | route |
| --- | --- | --- | --- | --- | --- |
| E1 | false | true | false | POST | `/agent/tasks` |
| E2 | true | true | true | PUT | `/agent/threads/{thread_id}/runs/{run_id}` |
| E2-no-retry | true | false | false | PUT | `/agent/threads/{thread_id}/runs/{run_id}` |

- E1 虽传入 `session_retry=true`，但未启用会话，不注册线程路由，因此该开关不生效，直接 `POST /agent/tasks`。
- E2 与 E2-no-retry 均启用会话：先 `POST /agent/threads` 建线程，再 `PUT /agent/threads/{thread_id}/runs/{run_id}` 执行，结果从响应体的 `report` 字段解包。
- `session_retry_effective` 只描述开关在执行路径上是否可达，**不表示实际发生了重试**。实际重试次数仍以 `samples.jsonl` 中 `report.retries`、`inventory_attempts` 与 `injections` 为准；`config.json` 不记录动态线程 ID、运行 ID、凭据或原始请求。
- `route` 是静态模板；运行时才用 `thread_id` 与 `run_id` 格式化，二者不写入 `config.json`。

## 3. 历史脚本比对口径

- 历史归档 `docs/evaluation_runs/enterprise/enterprise-reliability-20261120/config.json` 没有 `groups` 字段。
- 历史脚本比对以 **EA-029 候选**（`tests/unit/test_agent_reliability_audit.py` 及其独立复算口径）为准：离线复算不补造历史开关，也不向旧 `config.json` 回填 `groups`。
- 专项测试在临时目录复制历史归档，分别验证：旧配置复算结果与归档 `metrics.json` 一致且 `config.json` 字节不变；临时副本仅追加 `groups` 后，`metrics.json`、`report.md`、`failures.md` 与旧版逐字节一致。

## 4. 测试与实测证据

环境：Python 3.11.15，`uv 0.11.10`，本地缓存 `UV_CACHE_DIR=/tmp/uv-cache`；未联网安装、未临时安装、未修改 `uv.lock`。

### 4.1 卡面专项

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_reliability_group_config.py
```

- 退出码：0
- 结果：`4 skipped`（0 passed）
- 跳过原因：`could not import 'langgraph.graph': No module named 'langgraph'`；按卡面不使用占位桩代验，skip 不计通过。

### 4.2 锁定 extra 本地尝试

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent \
  pytest -q tests/unit/test_reliability_group_config.py
```

- 退出码：1
- 失败阶段：离线依赖解析；缓存缺少 `pyarrow==26.0.1` 的 cp311 macOS arm64 wheel（`streamlit` 依赖）。未联网安装、未临时安装、未改锁文件。

### 4.3 回归实跑（基础依赖）

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_reliability_audit.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_evaluation.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/integration/test_agent_resume.py
```

| 测试 | 退出码 | 结果 | 本地跳过 |
| --- | --- | --- | --- |
| EA-029 专项 `test_agent_reliability_audit.py` | 0 | 9 passed | 2 skipped（缺 `langgraph.graph`，临时副本 `summarize` 复现与反例） |
| `test_evaluation.py` | 0 | 12 passed | 0 |
| `test_agent_resume.py` | 5 | 0 collected / 1 skipped | 1 skipped（模块级缺 `langgraph.checkpoint.postgres`，未收集到用例） |

注：EA-029 交接文档记录 `test_agent_resume.py` 退出码为 0；本次在相同基础依赖下实测为 0 collected / 1 skipped、退出码 5，本文按本次实际结果记录，未修改 029 测试或文档。

### 4.4 同版锁定双 job CI

- 状态：**未核实**。
- 原因：执行方不推送，CI 需由 runner 推送候选 SHA 后在 GitHub Actions 触发；本地缺少 `course`/`agent` extra 的离线 wheel，且不临时安装。
- 待核验：最终候选 SHA 上的 `test` job（`--locked --extra course --extra agent`，含专项、EA-029、`test_evaluation`、`test_agent_resume` 全实跑，skip 不计通过）与 `release-containers` job。

## 5. 风险与未核实项

- 本地基础依赖缺少 `langgraph`，专项 4 项与回归中的 agent 相关用例在本机均为 skip；其通过结论需由同版锁定 CI 实跑补证，本文件不预填 CI 结果。
- 同版锁定双 job CI 与 `release-containers` 未在本地验证。
- `session_retry_effective` 仅表达配置开关在执行路径上可达，不代表实际重试发生；实际重试证据仍来自样本级字段。
- 合成替身测试只验证配置写出、客户端实参、路由、结果解包、交替顺序与 E2-no-retry 样本筛选，不验证真实模型、真实数据库或故障注入后的业务重试效果。
- 未运行真实评测、服务、模型、付费调用、真实库或 holdout；未向历史归档或原数据目录写入。

## 6. 后续接手

- 复现顺序：先看 `GROUP_EXECUTION` 与 `group_configs()`，再看 `run()` 中 `groups` 写入、客户端构造与循环路由，最后看专项测试的临时目录合成替身。
- 具备 agent extra 的环境（CI 或本地缓存完整时）运行卡面命令即可执行全部 4 项专项测试。
- 适合用户亲自做的小改动：在临时副本中把 `E2-no-retry` 的 `session_retry` 改为 `true`，观察 `config.json` 与客户端实参同步变化，并核对 `session_retry_effective` 的取值。
