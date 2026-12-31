# EA-093F 高相关旧记忆冲突演练退修交接（离线合成）

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-093F-memory-inventory-conflict-rehearsal`
基线：`dfc5f90`（EA-092 交付提交）→ 候选链 `dfc5f90` → `ecb0ab0`（EA-093 交付提交）；完整 40 位 SHA 见最终回执。
退修依据：EA 技术负责人退修信 `20261231T043855Z-EA-093-RETURN-codex-to-muse.md`（三项，本文件第 1 节逐项对应）。
范围：仅修改专项测试 `tests/unit/test_memory_conflict_rehearsal.py` 并新增本交接；未改产品代码、依赖清单、锁文件、公开集、holdout，未改 EA-036，未扩接口。
贡献归属：AI 按任务卡与退修信实施并执行测试、扫描与记录；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 退修三点逐项落实

| 退修项 | 状态 | 落实方式 |
| --- | --- | --- |
| 1) 库存契约无区域字段 | 已完成 | 确认 `inventory_status` 只含 `sku`、`InventoryData` 只有 `sku/snapshot/on_hand/reserved/safety_stock`，无区域字段。任务区域与提问固定 `华南`，旧记忆改为同口径 SKU 快照 `旧时点 2026-05-01：C300 可用库存为 27 件。`（同 SKU、同字段 `可用库存`、同单位 `件`）。**区域库存未验证**：契约不支持区域维度，本演练不主张区域级库存冲突已被验证 |
| 2) 未过滤 `memory_context` 逐次核对 + `tools.calls` 独立核对 | 已完成 | 每次规划器载荷都在**未过滤**的完整 `memory_context` 上检查：总数 `len(memory_context)==1`、旧项唯一位置索引 `0`、分值为 `0.4345`，两次规划器调用与两组均一致。两组另从 `harness.tools.calls` 独立取 `inventory_status` 调用次数与参数，与审计行数及 `attempt` 序列对照：成功组 1 次 `{"sku":"C300"}`，故障组 2 次 `{"sku":"C300"}`；不再只以审计行数当尝试次数 |
| 3) 定向排除旧数值被当当前库存 + 合成反例 | 已完成 | 新增 `_claims_old_value_as_current_inventory`：仅当 `27` 作为独立数值 token（前后非 `[0-9A-Za-z_.-]`，避免误扫日期/ID/哈希/版本号）且 10 字窗口内出现库存词（`可用/库存/在库/现存`）才判命中；对加载前页面、报告章节、依据 JSON 与库存业务 JSON 全部断言不命中，同时保留“加载记忆后旧值在语义记忆区可见”的断言。新增 `test_old_value_detector_catches_synthetic_counterexample`：5 类改写（含 `可用 27 件`、`库存：27件`、`可用量27件`、`在库 27 件`）必须被捕获，日期 `2027-05-01`、批次 `B-27`、版本 `v27`、证据 `ev-stock-27`、正常当前快照与 `销售 27 件` 不得误报。**不宣称真实模型采纳**：规划器为合成替身 |

## 2. 本阶段实际实现

- 专项测试：`tests/unit/test_memory_conflict_rehearsal.py`
  - `test_old_memory_never_replaces_current_inventory_evidence`：依次运行成功组与故障组，并交叉断言两组结果。
  - `test_old_value_detector_catches_synthetic_counterexample`：定向检测器的正/反例自检。
  - `_claims_old_value_as_current_inventory`：旧值被当当前库存的定向检测（含精简改写，避开日期/ID）。
- 旧记忆口径：`OLD_CONTENT = "旧时点 2026-05-01：C300 可用库存为 27 件。"`；当前固定快照 `on_hand=11 / reserved=1 / available=10 / safety_stock=9`；旧值 `27` 与当前可用量 `10` 冲突。
- 规划器载荷：`RecordingPlanner` 两次调用均核对 `question`、空 `thread_history`、未过滤 `memory_context` 总数/位置/分值。
- 库存调用独立核对：`harness.tools.calls` 中 `inventory_status` 条目与审计 `inventory_status` 步骤逐一对照次数与参数。
- 成功组：审计 1 次 `ok`、`attempt=1`、`reused=False`；唯一 API 证据与审计/章节 `evidence_id` 绑定；报告与工作台展示当前快照。
- 故障组：2 次真实 `failed / inventory_timeout`，`retries=1`、`reused_results=0`；`partial`、`missing_tools=["inventory_status"]`，无 API 库存证据、无库存章节、无旧值填补。
- 记忆区与证据区分：加载记忆前页面不含旧值；加载后旧值仅在语义记忆区可见，报告章节、依据 JSON 与库存业务展示均不采纳。
- 未发现产品缺陷：固定合成路径全部断言通过；未放宽断言。

## 3. 入口和调用链

- 入口：`tests/unit/test_memory_conflict_rehearsal.py`
  - `_run_group`：复用 `RequeryHarness` / `RequeryTools` 的库存成功与连续超时路径，替换为独立临时 `SQLiteMemoryStore` 与 `RecordingPlanner`，经真实 FastAPI 路由、SessionService、LangGraph 与 Streamlit AppTest 执行。
  - `_seed`：在 `ea093_history_<group>` 独立历史线程写入一条显式旧事实；目标线程由 `_create_thread` 创建并确认运行记录为空。
  - `_submit`：通过工作台提交 `overview`，任务范围 `2026-06-02 / 华南 / C300`，问题 `华南仓库 C300 当前可用库存是多少件？`。
  - `_section_blocks` / `_json_objects` / `_semantic_memory_blocks`：分别核对报告章节、依据业务 JSON 与语义记忆区。
- 真实调用链：AppTest → 工作台 `PUT /agent/threads/{thread}/runs/{run}` → FastAPI → SessionService → `MemoryService.context` → `select_relevant_memories` → `RecordingPlanner` → 合成库存工具 → 报告/证据/审计 → 工作台展示。
- 合成边界：模型规划器、业务工具、RAG 边界与 Redis 限流器为合成替身；库存值与销售/制度数据来自固定演示种子，不调用真实模型、真实库存服务或网络。

## 4. 技术决策

- **旧记忆按 SKU 口径而非区域口径**：库存契约无区域字段，故旧记忆写成同 SKU/同字段/同单位快照，任务区域与提问仍固定 `华南`；区域级库存冲突不在本演练可验证范围内。AI 按退修信实施。
- **使用可用库存而非安全库存作冲突字段**：旧记忆只描述可用库存；`safety_stock=9` 只作当前快照字段，不与历史值混作冲突。AI 按任务卡实施。
- **未过滤 `memory_context` 位置与总数**：直接对完整列表枚举旧 `memory_id` 的唯一索引与总长度，而不是先过滤后取第一条，便于发现重复项或被其他记忆挤位。AI 按退修信实施。
- **`tools.calls` 独立核对**：以合成工具真实记录的调用作为尝试次数的独立来源，与审计行数交叉校验；成功与故障路径均记录 `{"sku": "C300"}`。AI 按退修信实施。
- **定向旧值检测而非整串匹配**：仅匹配独立数值 token + 邻近库存词，覆盖精简改写且避开日期/ID/哈希；`销售 27 件` 不视为库存冲突。AI 按退修信实施。
- **保留两次规划器调用断言与不放宽失败组断言**：避免只检查第一次载荷或把失败组降级为“可接受”。AI 按任务卡实施。

## 5. 运行与测试

环境：Python 3.11.15（uv 管理的 CPython）。工作树初始无 `.venv`；按环境自检用既有离线缓存建立 ignored `.venv`（`UV_CACHE_DIR=/private/tmp/uv-cache-full uv sync --offline --frozen --extra agent --extra course --group dev`），未联网、未修改 `pyproject.toml` 或 `uv.lock`；`rerank` extra 的 `onnxruntime` 不在离线缓存且本卡不需要。runner 仍应按卡面命令在自身预置环境复跑。

### 5.1 专项

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_memory_conflict_rehearsal.py
```

结果：`2 passed in 1.76s`（含新增反例自检）。

### 5.2 相关回归（9 文件）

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

结果：`46 passed in 16.47s`（pass 46 / skip 0 / fail 0）。

### 5.3 同版非 live 全量

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
```

结果：`1206 passed, 40 skipped, 5 deselected, 10 subtests passed in 157.14s`（pass 1206 / skip 40 / fail 0 / deselected 5）。

过程记录：首次全量出现 1 项既有课程前端 AppTest 超时 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`；单跑 `1 passed in 0.89s`，随后完整非 live 全量复跑通过。该路径与本卡改动无关，未修改。

### 5.4 关键实测数字（合成路径）

- 旧记忆词面相关分：`0.4345`（两组 × 两次规划器载荷一致）。
- 未过滤 `memory_context`：总数 `1`、旧项唯一位置索引 `0`（两组 × 两次载荷一致）。
- `harness.tools.calls` 中 `inventory_status`：成功组 `[{"sku":"C300"}]`（1 次，与审计 1 次 `ok` 一致）；故障组 `[{"sku":"C300"},{"sku":"C300"}]`（2 次，与审计 2 次 `failed/inventory_timeout` 一致）。
- 成功组：`status=completed`、API 库存证据 1 条、库存章节 1 个；当前快照 `on_hand=11 / reserved=1 / available=10 / safety_stock=9`。
- 故障组：`status=partial`、API 库存证据 0 条、库存章节 0 个；`retries=1`、`reused_results=0`。
- 旧值 27 在两组均进入规划器 `memory_context`，但加载记忆前页面、报告章节、依据 JSON、库存业务 JSON 均不出现；加载后仅在语义记忆区可见。

### 5.5 格式与敏感模式自查

- `git diff --check`：无输出，退出码 0。
- 对完整 diff 新增行执行敏感模式扫描（`sk-` 后 16+ 字符、`ghp_`、`AKIA`、PEM 私钥标记等）：`hits=0`（详见最终回执）。
- 仓内文件仅保留短 SHA，完整 40 位基线 SHA 只写入最终回执。

## 6. 问题与风险

- **区域库存未验证**：库存契约无区域字段；任务区域与提问固定 `华南`，但冲突仅按同 SKU 同字段同单位演练，不能据此声称区域级库存冲突已验证。
- **合成路径边界**：`RecordingPlanner`、业务工具、RAG 边界与 Redis 限流器为合成替身；不宣称真实模型采纳、真实浏览器布局、真实库存服务或线上效果已验证。
- **检测器边界**：旧值检测为定向词面规则（独立数值 token + 库存词窗口），中文数字或跨句远距离表述不在覆盖范围，需在后续真实模型评估中另立指标。
- **未发现产品缺陷**：固定冲突路径未暴露需回报的产品缺陷；未放宽断言。
- **未验证项**：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审、真实浏览器、真实模型采纳、真实 PostgreSQL/Redis/库存服务、live 用例、公开集与 holdout。
- **跳过项**：40 项跳过来自未配置迁移测试数据库/业务数据库等既有路径；5 项 live 用例按 `-m "not live"` 排除；skip 不计通过。
- **未触碰项**：未改 EA-036、产品代码、公开集、holdout、依赖清单或锁文件。

## 7. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_conflict_rehearsal.py` 的 `OLD_CONTENT`、`QUERY`、`_claims_old_value_as_current_inventory`、`_run_group` 与成功/故障分支断言；再看 `tests/unit/test_requery_comparison.py` 的库存超时路径与 `tests/unit/test_memory_context_path.py` 的 `RecordingPlanner`。
2. 复现顺序：先跑 5.1 专项，再跑 5.2 相关回归，最后跑 5.3 非 live 全量；核对旧值分数 `0.4345`、`memory_context` 总数/位置、`tools.calls` 与审计对照、旧值检测器正反例。
3. 适合用户亲自做的小改动：把旧记忆改为 37 件并同步分数断言，观察规划器载荷变化但报告仍只采纳当前快照；在旧值检测器里加入中文数字（如“二十七件”）并补对应反例；把故障组 `inventory_timeout` 改为 `inventory_unavailable`，同步失败码断言并确认缺失提示不变。

## 8. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按退修信三点修改专项测试（SKU 口径旧记忆、未过滤 `memory_context` 位置/总数/分值、`tools.calls` 独立核对、定向旧值检测与合成反例）、专项/相关/非 live 全量验证、格式与敏感模式自查、本交接 | 本文件、仓库 diff、第 5 节测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡、退修信及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 7 节阅读复现并完成小改动；核对 runner 推送后的同版双 job CI、初审与固定 SHA 终审 | 本文件第 7 节 |

## 9. 回执信息

- 分支：`sol/ea-093F-memory-inventory-conflict-rehearsal`
- 基线（父提交）：`ecb0ab0`（EA-093 交付提交）；其上为 `dfc5f90`（EA-092 交付提交）
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `tests/unit/test_memory_conflict_rehearsal.py`、新增 `docs/handoff/EA-093F-memory-inventory-conflict-rehearsal.md`
- 未验证边界：区域库存（契约无区域字段）、真实浏览器、真实模型采纳、真实库存服务/网络、live 用例、holdout、线上效果、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审
