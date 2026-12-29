# EA-070F 概览持续失败演练退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-070f-overview-failure-rehearsal`
基线：`68de456f`（EA-070 终审退修候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`68de456f` ← `be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf`
范围：仅修改概览持续失败专项测试、演示文档、文档契约并新增本交接；未修改产品代码、种子、迁移、依赖、锁文件、权限或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成退修补丁、文档/契约同步、聚焦回归、非 live 全量复跑、扫描与交接；任务卡方向、范围与红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **保留同输入对照**：`tests/unit/test_overview_failure_rehearsal.py` 仍保留两轮均为 `2026-06-02` 华南、`C300` 的对照；首轮成功，次轮仅库存工具持续失败，问题、日期、区域与商品控件保持同口径。
- **补充销售日期变化组**：同一参数化用例新增首轮 `2026-06-01` 华南、次轮 `2026-06-02` 华南、两轮均为 `C300` 的界面演练；首轮问题与控件同步为 6 月 1 日，次轮同步为 6 月 2 日。首轮销售正文为“2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。”，次轮为“2026-06-02 华南：1 笔订单，共 6 件，销售额 ¥480.00。”，库存工具从第二轮起两次尝试均失败。
- **两轮销售绑定核验**：新增 `_assert_sales_binding`，逐轮核对唯一 SQL 证据、固定快照 `qh-2026-06-v1`、`daily_sales_v1`、`parameters={day, region}`、由种子快照派生的汇总数据与内容摘要、唯一成功 `sales_summary` 审计及其 `evidence_id`、第 1 节“销售汇总”的正文与 `evidence_id`；同时核对尝试记录中的销售证据与报告证据一致，两轮销售执行键不同。
- **当前报告与合法历史/记忆隔离**：变化组中，首轮界面只出现 6 月 1 日销售正文、不出现 6 月 2 日正文；次轮界面只出现 6 月 2 日正文、不出现 6 月 1 日正文；往返切换重复核验。与此同时核对第二轮规划器载荷的 `scope` 与 `thread_history`，以及服务端记忆 `episodic` 合法保留两轮销售记录，但未点击“加载记忆”前界面不发起 `/agent/memories` GET。
- **保留既有断言**：继续覆盖部分报告、`missing_tools`、两次失败库存尝试审计、缺失依据提示、库存证据与执行键不得跨轮复用、制度证据定位与调用定位、无比较差额、无泄漏、无 `POST /agent/tasks`、无 resume、只读计数基线不增加。
- **演示与契约同步**：`docs/enterprise_agent_demo.md` 更新可选加演前置与步骤，写明同输入对照、销售日期变化组、控件同步、两轮销售绑定、当前报告正文隔离与合法历史/记忆边界；`tests/unit/test_demo_docs_contract.py` 同步锁定这些表述。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项（沙盒使用已准备离线缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_overview_failure_rehearsal.py
   ```

2. 文档契约 + 演示/比较/拆分/记忆/失败/工作台聚焦回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_demo_docs_contract.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_comparison_rehearsal.py \
     tests/unit/test_breakdown_rehearsal.py \
     tests/unit/test_memory_rehearsal.py \
     tests/unit/test_failure_timing.py \
     tests/unit/test_workbench_api.py \
     tests/unit/test_workbench_reconcile.py \
     tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 调用链：`AppTest` 工作台 → `httpx.Client` 重定向到进程内 FastAPI `TestClient` → 会话路由 `SessionService._run` → `CoordinatedRun` LangGraph（`supervisor` → `data_agent` → `execute` → `knowledge_agent` → `execute` → `report_agent`）→ `_journaled` 以“线程 + 运行 + 快照 + 工具 + 参数”生成 `execution_key` 并记录尝试 → 第二轮 `inventory_status` 两次抛出 `ToolFailure("inventory_unavailable")` → `report_agent` 产出 `partial` 与 `missing_tools` → UI `show_report`、`_show_missing_evidence`、`_show_sections`、`show_tool_trace`、`show_thread_runs`。
5. 输入输出：输入为 `kind=overview`、当轮 `day`、`region`、`sku=C300` 与同步问题；首轮输出 `completed` 三章报告，次轮输出 `partial` 两章报告（销售、制度）及 `missing_tools=["inventory_status"]`；两轮报告均按 `run_id` 独立保存证据、审计与章节绑定。

## 3. 技术决策

- **参数化而非复制整段用例**：在既有专项上增加同输入对照与销售日期变化两个参数，保留原对照并复用同一套界面/审计/只读断言。替代方案是复制一条独立测试，但会重复大量断言且后续容易漂移，未采用。
- **从种子快照派生销售预期**：`_assert_sales_binding` 使用 `_snapshot_rows` 与 `_aggregate_sales` 计算当轮汇总，并校验正文与快照一致；避免只写死正文而无法发现参数与快照不一致。替代方案是只断言固定字符串，覆盖较弱，未采用。
- **显式区分当前报告与历史/记忆**：测试既要求当前报告不出现另一轮销售正文，又核对规划器 `thread_history` 与服务端 `episodic` 合法保留两轮记录；避免把合法历史误判为串值，也避免只测“当前界面没有”而漏掉历史来源。替代方案是禁止历史出现，但会破坏既有记忆契约，未采用。
- **故障注入仅限离线专项**：沿用 `OverviewFailureTools.fail_inventory` 开关，只在断网 AppTest 中打开；文档明确真实演示环境不注入故障，未改产品代码或新增真实故障开关。
- **决策归属**：上述工程实现细节由 AI 按任务卡自行决定并记录；任务范围、红线与“036 暂缓”来自任务卡及团队确认。

## 4. 运行与测试

环境：macOS 沙盒，`uv 0.11.10`，CPython 3.11.15；断网；离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未连接真实 PostgreSQL/Redis/库存服务/Ollama，未使用任何密钥。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent pytest -q tests/unit/test_overview_failure_rehearsal.py` | `2 passed in 3.70s`；最终卡面命令复跑 `2 passed in 3.80s` |
| 第 2 节聚焦回归（11 文件） | `84 passed in 33.01s` |
| 非 live 全量首轮 | `1 failed, 1001 passed, 40 skipped, 5 deselected, 10 subtests passed in 127.51s`；唯一失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15 秒超时 |
| 失败用例隔离复跑 | `1 passed in 0.93s` |
| 非 live 全量复跑 | `1002 passed, 40 skipped, 5 deselected, 10 subtests passed in 102.67s` |
| `git diff --check` | 无输出（退出码 0） |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。首轮非 live 的 CourseRAG 流式 AppTest 超时与 EA-040/043/044/045/046/046F/047F/064/065/066 记录一致，隔离复跑与完整复跑均通过，本轮未修改无关用例。首次在本工作树执行时默认缓存不可写且空 `.venv` 无法离线建环境，改用已准备的可写离线缓存后通过。

## 5. 问题与风险

- 本卡只改测试、文档、契约与交接，未改产品代码或种子；未发现需单报的产品缺陷。
- 非 live 全量首轮出现既有 CourseRAG 流式 AppTest 偶发 15 秒超时，隔离与完整复跑通过；不作为本卡回归失败，也未修改无关测试。
- 本演练为断网合成 AppTest/进程内路由路径；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性或性能。
- 文档加演明确标注仅限离线合成；若在真实演示环境照做库存故障注入，将违反“正常演示不停止服务、不注入故障”的边界。
- 本机默认 `uv` 缓存在沙盒中不可写；需使用已准备的可写离线缓存（如 `/tmp/uv-cache-full`）运行。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout。
- runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_overview_failure_rehearsal.py` 的 `_sales_text`、`_assert_sales_binding`、`_assert_first_report`、`_assert_second_report`、参数化主用例；再对照 `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` 的 `_journaled`、`execute`、`report_agent` 与 `agents/workflow.py` 的 `REQUIRED`、`_section`；最后看 `ui.py` 的 `_show_missing_evidence`、`show_report`、`show_tool_trace`、`_show_sections`、`show_thread_runs` 和演示文档的“可选加演：同线程同 SKU 概览的库存持续失败”。
2. 复现顺序：先跑卡面专项，再跑第 2 节聚焦回归，最后跑非 live 全量并分列通过、跳过、失败；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑该用例，再完整复跑。
3. 适合用户亲自做的小改动：把变化组次轮改为 `2026-06-02` 华东、保持 `C300`，确认区域与销售正文同步且不串轮；把失败代码改为 `inventory_timeout`，确认界面超时摘要与两次尝试审计仍成立；在第三轮关闭失败开关，确认新运行恢复库存而旧部分报告保持不变。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 参数化同输入对照与销售日期变化两组概览失败演练；补充两轮销售参数、快照汇总、证据/审计/章节绑定、控件同步、当前报告正文隔离与合法历史/记忆区分断言；同步演示文档与文档契约；执行卡面专项、聚焦回归、非 live 全量首轮与复跑、隔离复跑、空白检查与敏感扫描；编写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-070f-overview-failure-rehearsal`
- 基线提交：`68de456f`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`68de456f` ← `be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、`tests/unit/test_overview_failure_rehearsal.py`；新增 `docs/handoff/EA-070F-overview-failure-rehearsal.md`
- 敏感模式扫描：最终 diff 新增行与新增文件 7 类模式 0 命中；修改/新增文件全文 7 类模式 0 命中（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
