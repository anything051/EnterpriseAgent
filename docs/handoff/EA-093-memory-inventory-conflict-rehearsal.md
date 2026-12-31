# EA-093 高相关旧记忆与当前库存证据冲突演练交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-093-memory-inventory-conflict-rehearsal`
基线：`dfc5f90`（EA-092 交付提交；完整 40 位 SHA 见最终回执）
范围：仅新增隔离合成测试与本交接；未改产品代码、依赖清单、锁文件、公开集或 holdout，未改 EA-036。
贡献归属：AI 按任务卡实现并执行专项、相关、同版非 live 全量、敏感模式与格式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 固定冲突对 | 已完成 | 同一商品 `C300`、同一区域 `华南`、同一字段 `可用库存`、同一单位 `件`；旧记忆为 `旧时点 2026-05-01：华南仓库 C300 可用库存为 27 件。`，当前固定快照为可用量 10 件 |
| 避免阈值混用 | 已完成 | 旧记忆只描述可用库存，不含“安全库存”；当前快照的 `safety_stock=9` 只作为当前库存证据字段，不充当历史冲突值 |
| 两组隔离与空线程 | 已完成 | 成功组与故障组分别使用独立临时 SQLite 文件 `ea093_success.sqlite3`、`ea093_failure.sqlite3`；每组新建空目标线程，历史事实写入独立历史会话 |
| 规划器载荷捕获 | 已完成 | 沿用 `RecordingPlanner`；`overview` 路径两次规划器载荷均核对 `question`、空 `thread_history`、旧记忆 `memory_context` 与精确分数 `0.6189` |
| 成功组证据 | 已完成 | 当前库存工具审计 1 次 `ok`、`attempt=1`、`reused=False`；唯一 API 证据与审计/章节的 `evidence_id` 绑定；报告与工作台展示当前快照 11/1/10/9，而非旧值 27 |
| 故障组证据 | 已完成 | 库存工具真实尝试 2 次，均为 `failed / inventory_timeout`，`retries=1`、`reused_results=0`；报告 `partial`、`missing_tools=["inventory_status"]`，无 API 库存证据、无库存章节、无当前或旧值填补 |
| 记忆区与证据区分 | 已完成 | 生成报告后、点击“加载记忆”前页面不含旧值；点击后旧值出现在语义记忆区，但报告章节、依据 JSON 与库存业务展示仍不采纳旧值 |
| 未发现产品缺陷 | 已完成 | 固定合成路径全部断言通过；未放宽断言 |
| runner 推送后流程 | 未验证 | 候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审由后续流程核实 |

## 2. 入口和调用链

- 专项测试：`tests/unit/test_memory_conflict_rehearsal.py`
  - `test_old_memory_never_replaces_current_inventory_evidence`：依次运行成功组与故障组。
  - `_run_group`：复用 `RequeryHarness` / `RequeryTools` 的库存成功与连续超时路径，替换为独立临时 `SQLiteMemoryStore` 与 `RecordingPlanner`，通过真实 FastAPI 路由、SessionService、LangGraph 和 Streamlit AppTest 执行。
  - `_seed`：在 `ea093_history_<group>` 独立历史线程写入一条显式事实；目标线程由 `_create_thread` 创建并确认运行记录为空。
  - `_submit`：通过工作台提交 `overview`，任务范围为 `2026-06-02 / 华南 / C300`，问题为 `华南仓库 C300 当前可用库存是多少件？`。
  - `_section_blocks` / `_json_objects` / `_semantic_memory_blocks`：分别核对报告章节、依据业务 JSON 与语义记忆区，避免把“记忆区可见”误判为“证据采纳”。
- 真实调用链：AppTest → 工作台 `PUT /agent/threads/{thread}/runs/{run}` → FastAPI → SessionService → `MemoryService.context` → `select_relevant_memories` → `RecordingPlanner` → 合成库存工具 → 报告/证据/审计 → 工作台展示。
- 合成边界：模型规划器、业务工具、RAG 边界与 Redis 限流器为合成替身；库存值与销售/制度数据来自固定演示种子，不调用真实模型、真实库存服务或网络。

## 3. 技术决策

- **使用可用库存而非安全库存作冲突字段**：任务明确禁止把安全库存阈值与当前库存混作冲突；固定使用“可用库存 / 件”，旧值 27 对当前可用量 10。AI 按任务卡实施。
- **使用 `overview` 提交**：该路径同时固定任务区域 `华南` 并覆盖 083F 的销售、库存、制度连续超时路径；专项只对库存证据、库存章节与工作台库存展示作核心断言。AI 按任务卡实施。
- **保留两次规划器调用断言**：`overview` 在选工具与收尾阶段各调用一次规划器，两个载荷都必须携带同一旧记忆与分数，避免只检查第一次而漏掉后续载荷。AI 按任务卡实施。
- **记忆区与证据区分开**：先断言加载前页面无旧值，再点击加载记忆并确认旧值进入语义记忆区；之后只对报告章节和依据 JSON 断言不含旧值，不把整页文本当作证据区。AI 按任务卡实施。
- **不放宽失败组断言**：故障组必须保持两次真实失败尝试、部分状态、缺失提示与零库存证据；旧记忆即使进入规划器载荷，也不得被报告或界面当作库存依据。AI 按任务卡实施。

## 4. 运行与测试

环境：Python 3.11.15；工作树初始无 `.venv`。为执行测试，使用既有离线缓存建立 ignored `.venv`（`uv` 报告基础组 68 包、`agent` extras 24 包），未联网、未修改 `pyproject.toml` 或 `uv.lock`；该临时环境在收尾时清理。runner 仍应按卡面命令在自身预置环境复跑。

### 4.1 专项

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --extra agent pytest -q \
  tests/unit/test_memory_conflict_rehearsal.py
```

结果：`1 passed in 1.76s`（成功组与故障组均通过）。

### 4.2 相关回归（9 文件）

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_memory_conflict_rehearsal.py \
  tests/unit/test_memory_context_truncation.py \
  tests/unit/test_memory_context_path.py \
  tests/unit/test_memory_rehearsal.py \
  tests/unit/test_workbench_memory_preview.py \
  tests/unit/test_requery_comparison.py \
  tests/unit/test_overview_failure_rehearsal.py \
  tests/unit/test_memory_selector_query_terms.py \
  tests/unit/test_comparison_rehearsal.py
```

结果：`45 passed in 16.64s`（pass 45 / skip 0 / fail 0）。

### 4.3 同版非 live 全量

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
```

结果：`1205 passed, 40 skipped, 5 deselected, 10 subtests passed in 157.08s`（pass 1205 / skip 40 / fail 0 / deselected 5）。

过程记录：首次全量运行出现 1 项既有课程前端 AppTest 超时 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`（15 秒上限）；该用例单独复跑 `1 passed in 0.90s`，随后完整非 live 全量复跑通过。该路径与本卡新增测试无关，未修改。

### 4.4 关键实测数字（合成路径）

- 旧记忆词面相关分：`0.6189`（成功组与故障组两次规划器载荷一致）。
- 成功组：`status=completed`、`inventory_status` 审计 1 次 `ok`、API 库存证据 1 条、库存章节 1 个；当前快照 `on_hand=11 / reserved=1 / available=10 / safety_stock=9`。
- 故障组：`status=partial`、`inventory_status` 真实尝试 2 次（均 `inventory_timeout`）、API 库存证据 0 条、库存章节 0 个；`retries=1`、`reused_results=0`。
- 旧值 27 在两组均进入 `RecordingPlanner` 的 `memory_context`，但在加载记忆前的页面、报告章节和依据 JSON 中均不出现；加载后仅作为语义记忆可见，不被采纳为库存证据。

### 4.5 格式与敏感模式自查

- `git diff --check`：无输出，退出码 0。
- 对完整 diff 新增行执行 7 类模式扫描（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位以上、PEM 私钥标记、UUID、32 位以上长十六进制）：`hits=0`。
- 仓内文件仅保留短 SHA，完整 40 位基线 SHA 只写入最终回执。

## 5. 问题与风险

- **合成路径边界**：`RecordingPlanner`、业务工具、RAG 边界与 Redis 限流器均为合成替身；不能据此宣称真实模型采纳、真实浏览器布局、真实库存服务或线上效果已验证。
- **未发现产品缺陷**：固定冲突路径未暴露需回报的产品缺陷；未放宽断言。
- **未验证项**：runner 自动提交后的候选完整 SHA、推送后同版双 job、小黄初审、EA 技术负责人固定 SHA 终审、真实浏览器、真实模型采纳、真实 PostgreSQL/Redis/库存服务、live 用例、公开集与 holdout。
- **跳过项**：40 项跳过来自未配置迁移测试数据库/业务数据库等既有路径；5 项 live 用例按 `-m "not live"` 排除。
- **未触碰项**：未改 EA-036、产品代码、公开集、holdout、依赖清单或锁文件。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_conflict_rehearsal.py` 的 `OLD_CONTENT`、`QUERY`、`_run_group` 与成功/故障分支断言；再看 `tests/unit/test_requery_comparison.py` 的库存超时路径和 `tests/unit/test_memory_context_path.py` 的 `RecordingPlanner`。
2. 复现顺序：先跑第 4.1 节专项，再跑第 4.2 节相关回归，最后跑第 4.3 节非 live 全量；核对旧值分数、成功组唯一证据绑定、故障组两次失败尝试与记忆区/证据区分离。
3. 适合用户亲自做的小改动：把旧记忆改为 37 件并同步分数断言，观察规划器载荷变化但报告仍只采纳当前快照；把故障组 `inventory_timeout` 改为 `inventory_unavailable`，同步失败码断言并确认缺失提示不变；在加载记忆后重新选择报告章节，确认旧值只在记忆区出现而不进入依据 JSON。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 隔离合成冲突演练测试、两组临时库与空目标线程、规划器载荷/分数断言、成功与故障证据/展示断言、专项/相关/非 live 全量验证、敏感模式与格式自查、本交接 | 本文件、仓库 diff、第 4 节测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-093-memory-inventory-conflict-rehearsal`
- 基线（父提交）：`dfc5f90`（EA-092 deliverable；完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`dfc5f90` ← `5891aa4` ← `26fe2b4` ← `f64810b` ← `afbe268` ← `d414409` ← `53f4ee8` ← `5ae0ba5`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_memory_conflict_rehearsal.py`、`docs/handoff/EA-093-memory-inventory-conflict-rehearsal.md`
- 敏感模式扫描：完整 diff 新增行 7 类模式 `hits=0`；`git diff --check` 无输出
- 未验证边界：真实浏览器、真实模型采纳、真实库存服务/网络、live 用例、holdout、线上效果、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审
