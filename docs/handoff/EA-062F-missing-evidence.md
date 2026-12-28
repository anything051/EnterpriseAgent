# EA-062F 库存缺失声明与阈值冲突退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-062f-missing-evidence`
基准：`4b63e37`（EA-062 候选；完整 40 位 SHA 见最终回执）
父链：`4b63e37` ← `ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d`
范围：仅工作台 `ui.py`、专项测试 `test_workbench_scenarios.py` 与本交接文档；未改 API、存储、执行、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成复现、修复、测试、扫描与文档；用户/团队确认方向与红线；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **先复现**：构造 `status=partial`、`missing_tools=["inventory_status"]`，同时保留合法 C300 快照（摘要校验通过）、唯一章节与成功审计的报告。修复前章节与选中工具两入口均输出 `安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1`，JSON 业务数据含 `安全库存对比`（`阈值对比=高于`），与顶层“无法判断是否低于安全库存”提示冲突；复现输出见第 4 节。
- **传递缺失声明**：新增 `_missing_inventory_declared()`；`show_report()` 将 `missing_tools` 传入 `_show_sections()` 与 `show_tool_trace()`，两入口再传入 `_show_evidence(..., inventory_missing=...)`。
- **抑制肯定阈值结论**：当 `missing_tools` 含 `inventory_status` 时，`_show_evidence()` 不再为库存类 API 生成阈值派生字段（JSON 业务数据不含 `安全库存对比`，不显示“高于/低于/等于安全库存”肯定文案），改为冲突待核提示：`安全库存对比：未形成肯定结论（库存依据声明缺失，与已展示快照冲突，需核对，不给出阈值结论）。`
- **保留安全证据与真实状态**：原始快照字段（商品、快照、在库、预留、安全库存、可用量、接口）、章节原文、真实审计状态、成功关联、其他工具证据与正常报告均保留；不修改原报告对象、不补取证据、不重试。
- **覆盖范围**：新增 2 个 AppTest 用例，覆盖 `partial`、`completed` 矛盾、历史来回切换、恢复后一致报告重新展示；断言无 `POST/PUT/PATCH/DELETE` 请求，原报告字典序列化前后一致。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、网络、模型、PostgreSQL、Redis、库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_thread_runs()` → `show_report()`。
2. `show_report()` 调用 `_show_missing_evidence()`，并把 `report.get("missing_tools")` 传入 `_show_sections(..., missing_tools=...)` 与 `show_tool_trace(..., missing_tools=...)`。
3. `_show_sections()` 与 `show_tool_trace()` 通过 `_missing_inventory_declared()` 得到 `inventory_missing`，传给 `_show_evidence(..., inventory_missing=...)`；重复证据分支同样传递。
4. `_show_evidence()` 以 `verified and not inventory_missing` 调用 `_inventory_threshold_result()`；缺失声明存在时跳过阈值派生字段与肯定文案，只显示冲突待核提示。
5. 专项测试入口：`tests/unit/test_workbench_scenarios.py` 的 `_c300_report()` / `_valid_c300_evidence()` 生成合成报告，经 `ScenarioAPI` 与 Streamlit `AppTest` 验证章节、工具链、历史切换与恢复展示。

## 3. 技术决策

- **展示层最小修复**：仅修改 `ui.py`，不改报告结构、执行、API、存储或权限；缺失声明只在展示层影响阈值结论。AI 提议。
- **缺失声明优先于成功审计的阈值展示**：保留成功审计事实与“关联工具调用：…成功”，但不把成功审计当作可输出肯定阈值结论的依据；二者冲突时提示待核。AI 提议，任务卡要求。
- **仅抑制阈值派生结论，不删除原始安全证据**：保留快照字段与章节原文，便于人工核对，避免隐藏证据。AI 提议。
- **以 `missing_tools` 为唯一缺失声明来源**：不依赖 `stop_reason`，避免把任务级停止原因误判为库存工具失败。AI 提议。
- **历史切换与恢复不引入额外缓存**：每次展示按当前报告重新计算 `inventory_missing`，保证恢复后的一致报告重新显示正常阈值结论。AI 提议。

## 4. 运行与测试

环境：macOS，Python 3.11.15，`UV_CACHE_DIR=/tmp/uv-cache-full`，`uv run --offline --extra agent --extra course`（断网，未安装依赖，未使用外部服务或密钥）。

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 复现（修复前） | 内联合成脚本加载 partial + 缺失声明 + 合法 C300 报告 | `安全库存对比：C300 -> True`、`高于安全库存 -> True`、`安全库存对比：未形成肯定结论 -> False`；JSON 业务数据含 `安全库存对比` 与 `阈值对比=高于` |
| 专项新用例（修复后） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_workbench_scenarios.py -k missing_inventory_declaration` | `2 passed, 6 deselected in 1.77s` |
| 卡面指定测试 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_workbench_scenarios.py` | `8 passed in 4.57s` |
| 阈值/摘要/工作台/恢复回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_inventory_threshold.py tests/unit/test_evidence_digest.py tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_evidence.py tests/unit/test_workbench_trace.py tests/unit/test_workbench_resume.py tests/unit/test_workbench_reconcile.py tests/unit/test_workbench_api.py tests/unit/test_workbench_memory.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_graph_resume.py tests/unit/test_memory_reopen.py tests/unit/test_memory_write_recovery.py tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_status.py tests/unit/test_demo_rehearsal.py tests/unit/test_demo_docs_contract.py` | `261 passed in 56.89s` |
| 非 live 全量（首次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q -m 'not live'` | `1 failed, 914 passed, 40 skipped, 5 deselected, 10 subtests passed in 111.19s`；失败为无关的 `test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时 |
| 失败用例单独复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.93s`，确认属全量并发下的时序波动 |
| 非 live 全量（复跑） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q -m 'not live'` | `915 passed, 40 skipped, 5 deselected, 10 subtests passed in 73.97s`；pass/skip/fail = 915 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 相对 `origin/main` 的累计新增行与新增文件（含 EA-062 父提交、EA-062F 改动与本交接文档） | 见第 8 节 |

说明：40 个 skip 均为未配置迁移测试数据库或业务测试库（`RAG_TEST_DATABASE_URL` / `ENTERPRISE_TEST_READER_URL`）的用例；5 个 deselected 为 live 用例；未修改无关用例。首次全量中的课程前端超时与本次改动无关，单独复跑及第二次全量均通过，已如实记录。

## 5. 问题与风险

- 首次非 live 全量出现 1 次无关课程前端 AppTest 时序超时，单独复跑与第二次全量通过；仍提示全量并发下 Streamlit AppTest 存在时序波动风险。
- 本机 `uv run` 默认缓存路径在沙盒内不可写，需显式设置 `UV_CACHE_DIR=/tmp/uv-cache-full`；runner 环境需确保已同步 `agent` 与 `course` extras。
- 冲突提示以 `missing_tools` 中的 `inventory_status` 为触发条件；若未来新增库存工具名或调整缺失声明结构，需要同步更新 `_missing_inventory_declared()`。
- 展示基于合成报告与本地 AppTest，不能外推为真实浏览器布局、线上延迟或端到端业务结论。
- 真实网络/模型/PostgreSQL/Redis/库存服务、live 用例、holdout、runner 推送后同版双 job、初审与固定 SHA 终审均未验证。

## 6. 后续接手

1. 先读 `ui.py` 中 `_missing_inventory_declared`、`_show_evidence`、`show_tool_trace`、`_show_sections` 与 `show_report`，再对照 `test_workbench_scenarios.py` 的两个新用例及 `_c300_report` / `_valid_c300_evidence`。
2. 复现顺序：先跑 `-k missing_inventory_declaration`，再跑专项文件，再跑阈值/摘要/工作台/恢复回归，最后跑非 live 全量；核对 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把 `missing_tools` 从 `["inventory_status"]` 改为 `[]`，确认同一 C300 报告恢复显示肯定阈值对比；把 `missing_tools` 改为含 `inventory_status`，确认章节与工具链两入口都改为冲突待核；把 `status` 改为 `completed`，确认出现“报告标记已完成但声明缺少依据”提示；把库存证据的 `content_hash` 改错，确认即使无缺失声明也只显示“未形成肯定结论”。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现缺失声明与成功审计冲突时的肯定阈值输出；实现章节与工具链两入口的缺失声明传递、阈值抑制与冲突待核提示；补充 2 个 AppTest 用例覆盖 partial、completed 矛盾、历史切换与恢复重展示；运行专项/回归/非 live 全量、空白检查与敏感扫描；撰写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现缺失声明冲突与恢复场景，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-062f-missing-evidence`
- 基准/父提交短 SHA：`4b63e37`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 7 个）：`4b63e37` ← `ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_scenarios.py`；新增 `docs/handoff/EA-062F-missing-evidence.md`
- 累计扫描结果：相对 `origin/main` 的累计新增行与新增文件（含 EA-062 父提交、EA-062F 改动与本交接文档）`files_scanned=4 patterns=7 lines_scanned=802 hits=0`；EA-062F 单卡改动 `files_scanned=3 patterns=7 lines_scanned=412 hits=0`；最近 20 个父链提交同样 `hits=0`
- 未验证边界：真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
