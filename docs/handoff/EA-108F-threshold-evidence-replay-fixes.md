# EA-108F 交接：阈值依据回查测试退修（离线合成）

- 任务卡：EA-108F-threshold-evidence-replay-fixes（依赖 EA-108-threshold-evidence-replay）
- 分支：`sol/ea-108f-threshold-evidence-replay-fixes`
- 基准（父提交）：`e26cd056ef25d586f53ddd3a2686120ca0d7fe60`（EA-108，与卡面 `base:` 一致）
- 累计审查基准（main）：`1c0118815bc27aad5dd9ecfea89fe6516d999258`
- 状态：仅改测试并新增本交接；本地无预置 Python 环境，按卡面硬约束未建/未装/未同步、未裸跑 `uv run`；pytest/AppTest 与同版 CI 双 job 未在本地验证，待 runner 推送后实跑。

## 1. 本阶段实际实现

1. **修复 `tests/unit/test_inventory_coverage_replay.py:820` 唯一失败（`查询参数` 误伤产品说明）**：
   - 原 `assert "查询参数" not in call_text` 误伤 `ui.py` 的 `CONTENT_HASH_DISCLAIMER`（正常说明含“不覆盖查询参数”）。现保留该产品说明并显式断言它出现在选中调用块、反向定位后的库存章节块与调用块中；仅在剔除该说明文本后断言不出现 `查询参数`，既不删断言也不误伤免责声明。
   - 新增 `_block_json_objects(block)`：只在目标可见块子树内解析实际 `st.json`（不依赖整页 `_all_json_objects`）。新增 `_assert_b200_inventory_payloads(payloads)`：要求非空 B200 库存依据，核对接口 `/inventory/B200`、商品 `B200`、固定快照 `qh-2026-06-v1`、在库/预留/安全库存 `7/2/8`，独立回算 `7−2=5`、`5−8=−3`，并禁止销售查询字段（`查询`、`daily_sales_v1`）、`查询参数` 字段、订单/销售件数字段以及 A100/C300 其他商品。
   - 在“定位对应调用”后的选中调用块、“定位对应章节”反向定位后的库存章节块与调用块三处执行同一块内 JSON 核对；`PostgreSQL 销售汇总` 与 `daily_sales_v1` 的排除限定在对应块内，不靠整页其他区块通过。
2. **补同 ID 跨报告合成隔离对照**（`test_same_evidence_id_across_reports_binds_within_report`）：构造 B200 与 C300 两份合成报告，二者库存局部依据复用同一个 `evidence_id`（`ev-stock-shared`），逐份调用真实 `workbench_ui.evidence_links` 与 `_inventory_threshold_summary`，核对各自唯一绑定到本报告的库存调用/章节/依据并回算各自阈值；断言两份依据共享同一 ID 但数据与接口不同。保留原 `:971` 不同证据 ID 场景，不把跨报告 ID 全局唯一当作绑定前提。
3. **复核 820 中断后的既有断言（静态走查，未本地实跑）**：双向定位（定位对应调用 ↔ 定位对应章节）、同报告内章节/成功调用/唯一库存证据同 ID 唯一绑定、旧 A100 部分结果与当前报告隔离、切换后章节焦点与 `trace-call-` 状态清除、两次 `inventory_timeout` 失败审计与双向重试关联、EA-108 阶段 4 次逻辑操作 = 6 遍渲染 × 3 只读 GET = 18 条 GET 的分母与只读/快照/报告/记忆不变。
4. 未改产品代码、业务规则、权限、控件、请求、依赖或 CI 配置；未下载或运行公开集、未触 holdout；EA-036 未动；未合并 main、未推送。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay`（EA-104 四轮 AppTest 场景末尾的 EA-108 段）。
- 关键辅助：`_block_json_objects`（块内 JSON 解析）、`_assert_b200_inventory_payloads`（B200 库存依据与禁项）、`_synthetic_inventory_report` / `test_same_evidence_id_across_reports_binds_within_report`（同 ID 跨报告隔离对照）。
- 产品调用链未改：`show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence`（渲染 `CONTENT_HASH_DISCLAIMER` 与 `st.json`）→ `evidence_links` / `_inventory_threshold_summary`。
- 回归入口：`tests/unit/test_inventory_threshold_brief.py`（107F）、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_memory_*.py`、`tests/unit/test_workbench_*.py`。

## 3. 技术决策

- **保留免责声明而非删除断言**：`CONTENT_HASH_DISCLAIMER` 是产品正常说明，直接删断言会丢失“调用块不含查询参数字段”的回归；改为“说明必须存在 + 剔除说明后无 `查询参数` + 块内 JSON 无 `查询参数` 键”三层，既保留产品文案又保留禁项。
- **块内解析而非整页解析**：用 AppTest `Block.json` 只取目标容器子树（含其中展开的章节依据），避免被整页其他区块（归纳、销售章节）带过；对应块反向定位同样核对。
- **同 ID 合成对照**：`evidence_links` 本就按单份报告的 `audit/evidence/sections` 解析，跨报告不共享索引；用共享 `ev-stock-shared` 的 B200/C300 合成报告验证绑定仍在报告内成立，避免把“跨报告 ID 全局唯一”误当绑定前提。未发现真实错绑，未改业务代码。

## 4. 运行与测试

| 项目 | 结果 | 证据/说明 |
|---|---|---|
| base 核对 | 通过 | `git rev-parse HEAD` = `e26cd056ef25d586f53ddd3a2686120ca0d7fe60`，与卡面 `base:` 一致；工作树开工时干净 |
| Python 语法编译 | 通过 | `python3 -m py_compile tests/unit/test_inventory_coverage_replay.py` 退出 0（CPython 3.13.13） |
| AST 顶层结构自查 | 通过 | 顶层函数为辅助函数、`harness` 与两个测试函数，主测试函数体连续 |
| `git diff --check` | 通过 | 退出 0 |
| 新增行敏感形状扫描 | 0 命中 | 对 `git diff 1c011881` 新增行（含本交接）用等价凭据形状正则扫描，命中 0 |
| pytest / AppTest 专项与回归 | **本地未验证** | 工作区无 `.venv`，系统 Python 无 pytest/streamlit/langgraph；按卡面硬约束未建/未装/未同步、未裸跑 `uv run`；交同版 CI 实跑 |
| 同版非 live 双 job | **未触发（待 runner）** | 本地不能推送；`test`（`uv run --locked --extra course --extra agent pytest -m 'not live'`）与 `release-containers` 由 runner 推送后的 CI 生成 |
| 真实浏览器 / 模型 / 库存服务 | **未验证** | 本卡仅离线合成，无对应服务 |

## 5. 问题与风险

- 本地无预置依赖环境，新增块内 JSON 解析与同 ID 对照未本地实跑；以同版 CI 实跑为准。
- 820 之后的既有断言此前被中断未执行；本次已逐条静态走查（渲染次数 1+2+2+1=6 → 18 GET 与既有 `_click_card_locate`=1、`_click(..., 定位对应调用)`=2 的已过断言一致），仍需 CI 实跑确认。
- 若 CI 暴露真实错绑或块内 JSON 结构差异，应保留失败证据回报，不放宽断言、不改业务代码。
- 未运行公开集或 holdout，未下载数据，EA-036 未动。

## 6. 后续接手

1. 先读本文件与 `tests/unit/test_inventory_coverage_replay.py` 的 EA-108/EA-108F 段，再读 `docs/handoff/EA-108-threshold-evidence-replay.md`。
2. 在已备环境按顺序运行：`test_inventory_coverage_replay.py` 专项 → `test_inventory_threshold_brief.py` → `test_inventory_snapshot_comparison.py` → 记忆/调用定位回归 → 同版非 live 全量。
3. 适合用户亲自做的小改动：把同 ID 合成对照中的共享 `evidence_id` 改成另一字符串并观察绑定结果不变；在 B200 固定种子中改在库/预留值并核对 `7−2=5`、`5−8=−3` 的回算断言同步更新。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 修复 `查询参数` 误伤断言、新增块内 JSON 解析与 B200 依据核对、反向定位同样核对、补同 ID 跨报告合成隔离对照、静态复核 820 后断言、写本交接、完成语法/diff/敏感形状自查 | 本文件、`tests/unit/test_inventory_coverage_replay.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后按第 6 节在已备环境复现专项与回归、核对同版 CI 双 job，并独立完成至少一项小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：仅改 `tests/unit/test_inventory_coverage_replay.py` 并新增本交接。删除会误伤 `CONTENT_HASH_DISCLAIMER` 的整块 `查询参数` 禁用断言，改为保留产品说明 + 剔除说明后无 `查询参数` + 选中调用块/反向定位章节块内解析实际 JSON 并核 B200 接口/商品/固定快照/`7−2=5`、`5−8=−3`、禁销售查询/`查询参数`/A100·C300；另补 B200/C300 共享 `ev-stock-shared` 的同 ID 跨报告合成隔离对照，保留 `:971` 不同 ID 场景；未改业务/权限/控件/依赖。
- **证据（测试输出与关键数字）**：base `e26cd056ef25d586f53ddd3a2686120ca0d7fe60` 一致；`py_compile` 退出 0；`git diff --check` 退出 0；全 diff 新增行凭据形状扫描 0 命中；EA-108 阶段 4 次逻辑操作 = 6 遍渲染 × 3 只读 GET = 18 条 GET（静态核对，未本地实跑）；同 ID 对照两份依据共享同一 `evidence_id` 但数据/接口不同。pytest/AppTest 专项与回归、同版非 live 双 job、真实浏览器/模型/库存服务均**未本地验证（未核实）**，以 runner 推送后的同版 CI 为准。
- **风险与未核实项**：本地无预置环境未运行 pytest/AppTest；820 后既有断言与新增块内解析/同 ID 对照待 CI 实跑确认；未发现真实错绑（仅走查）；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
