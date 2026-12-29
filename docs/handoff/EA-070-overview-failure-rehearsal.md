# EA-070 概览持续失败连贯演练交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-070-overview-failure-rehearsal`
基准：`be5bc1b3`（已核对工作树 HEAD 一致；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d`
范围：仅新增概览持续失败专项演练测试、更新演示文档的可选步骤/预期/边界、同步文档契约与 README 离线命令、新增本交接；未修改产品代码、种子、迁移、依赖、锁文件、权限或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成专项演练测试、文档加演、契约同步、回归、非 live 全量、扫描与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **同线程连续两次同 SKU 概览**：新增 `tests/unit/test_overview_failure_rehearsal.py`，复用 `DemoHarness`/`ComparisonHarness` 的真实 AppTest、进程内 FastAPI 路由、Bearer 认证、线程归属、会话存储与 LangGraph 工作流；不预置报告载荷，不直接调用内部选择函数代替界面联动。
- **首轮成功、次轮仅库存持续失败**：首轮提交 2026-06-02 华南 C300 业务概览并成功取得销售、库存与制度三章；随后在离线工具替身打开库存失败开关，同线程、同日期、同区域、同 SKU 再提交一次概览。第二轮 `inventory_status` 在两次尝试中均抛出 `ToolFailure("inventory_unavailable")`，`sales_summary` 与 `warehouse_policy` 保持成功。
- **部分报告与缺失工具**：第二轮报告为 `partial`、`stop_reason=missing_evidence`、`missing_tools=["inventory_status"]`；仅保留“销售汇总”和“仓库制度原文”两章，不包含 API 库存证据，界面显示“已取得部分结果。部分工具未能提供可核查的证据。”“缺少依据：库存快照”“缺失依据关联：库存快照”与库存缺失边界提示，不给出肯定或否定的安全库存阈值结论。
- **两次失败尝试审计**：第二轮审计共 4 条（成功 2、拒绝 0、失败 2、已确认复用 0 条）；两条库存调用分别为第 1、2 次尝试，状态 `failed`、代码 `inventory_unavailable`、`evidence_id=null`、`reused=false`，报告 `retries=1`、`reused_results=0`；界面逐条显示“审计序号 2/3 · 失败 · 库存服务不可用”，选中失败调用时显示对应尝试次数、状态码与“采纳判定：未采纳（该次调用未成功）”“未匹配到报告依据：该次调用未成功，不参与报告采纳”。
- **证据定位**：第二轮销售与制度调用仍分别对应第 1 节“销售汇总”和第 2 节“仓库制度原文”；界面可切换“查看单次调用依据”、点击“定位对应章节”与“定位对应调用”，定位到正确章节与调用序号，不新增执行。
- **首轮库存不得作次轮依据**：核对两轮 `execution_key` 按 `run_id` 隔离；第二轮库存两次尝试的执行键相同但与首轮不同，第二轮报告证据、章节与审计均不含首轮库存证据标识或执行键；会话存储中第二轮库存尝试行的 `evidence` 均为 `null`，不因同 SKU 复用首轮结果。切回首轮仍显示 C300 库存与安全库存阈值对比。
- **往返切换不重复执行**：两轮完成后基线为 `puts=2, thread_posts=1, resumes=0, planner=4, tools=7, attempts=7, runs=2`；在“会话记录”中往返切换首轮与第二轮、选择失败调用、定位章节与调用前后，基线不变，无 `POST /agent/tasks`、无 resume、无额外工具执行或记忆写入；未点击“加载记忆”前无 `/agent/memories` GET。
- **演示文档与边界**：`docs/enterprise_agent_demo.md` 新增“可选加演：同线程同 SKU 概览的库存持续失败”，写明离线合成前置、6 步可选流程、预期状态/审计/定位与只读边界，明确只在断网合成 AppTest 演练中注入故障，不在真实演示环境停止服务或制造故障；同步离线命令清单与说明段落。
- **文档契约同步**：`tests/unit/test_demo_docs_contract.py` 新增概览库存失败加演契约测试，并把新专项加入聚焦离线命令与路径清单；`README.md` 同步离线命令与描述。未重复已有单点测试。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项（沙盒使用已准备离线缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_overview_failure_rehearsal.py
   ```

2. 文档契约 + 演示/比较/拆分/记忆/概览失败演练 + 工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_docs_contract.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_comparison_rehearsal.py \
     tests/unit/test_breakdown_rehearsal.py \
     tests/unit/test_memory_rehearsal.py \
     tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_workbench_reconcile.py \
     tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 调用链：`AppTest` 工作台 → `httpx.Client` 重定向到进程内 FastAPI `TestClient` → 会话路由 `SessionService._run` → `CoordinatedRun` LangGraph（`supervisor` → `data_agent` → `execute` → `knowledge_agent` → `execute` → `report_agent`）→ `_journaled` 以“线程 + 运行 + 快照 + 工具 + 参数”生成 `execution_key` 并记录尝试 → `inventory_status` 两次抛出 `ToolFailure("inventory_unavailable")` → `report_agent` 产出 `partial` 与 `missing_tools` → UI `show_report`、`_show_missing_evidence`、`_show_sections`、`show_tool_trace`、`show_thread_runs`。

## 3. 技术决策

- **复用既有演练底座**：使用 `ComparisonHarness`/`DemoHarness` 与 `OverviewFailureTools`，不新建独立假接口；理由是可同时覆盖真实 AppTest、进程内认证/归属、真实 `SessionService`/LangGraph 与存储，符合“证据定位/往返切换”要求。替代方案是只做服务层单测，但无法锁定工作台界面行为，未采用。
- **同线程同日期/区域/SKU 的第二次概览**：把第二轮与首轮设为完全相同范围，使“首轮库存不得作次轮依据”成为最强隔离检查；执行键仍因 `run_id` 不同而不同。替代方案是只换 SKU，隔离验证较弱，未采用。
- **按调用序号生成唯一证据标识**：离线工具替身返回 `ev-sales-N`/`ev-stock-N`/`ev-policy-N`，便于断言首轮库存证据未出现在第二轮报告；避免在源码写长十六进制或 UUID 字面量。替代方案是沿用固定 `ev-stock-demo`，但无法用证据标识直接观察跨轮隔离，未采用。
- **故障注入仅限离线专项**：在 `OverviewFailureTools` 上显式开关，只用于断网 AppTest；文档明确真实演示环境不注入故障，避免与“正常演示不停止服务”契约冲突。未改产品代码或新增真实故障开关。
- **决策归属**：上述工程实现细节由 AI 按任务卡自行决定并记录；任务范围、红线与“036 暂缓”来自任务卡及团队确认。

## 4. 运行与测试

环境：macOS 沙盒，`uv 0.11.10`，CPython 3.11.15；断网；离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未连接真实 PostgreSQL/Redis/库存服务/Ollama，未使用任何密钥。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_overview_failure_rehearsal.py`（卡面原命令） | `1 passed in 1.96s` |
| 第 2 节聚焦回归（9 文件） | `54 passed in 27.51s` |
| 非 live 全量首轮 | `1 failed, 1000 passed, 40 skipped, 5 deselected, 10 subtests passed in 128.78s`；唯一失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15 秒超时 |
| 失败用例隔离复跑 | `1 passed in 0.89s` |
| 非 live 全量复跑 | `1001 passed, 40 skipped, 5 deselected, 10 subtests passed in 99.82s` |
| `git diff --check` | 无输出（退出码 0） |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。首轮非 live 的 CourseRAG 流式 AppTest 超时与 EA-040/043/044/045/046/046F/047F/064/065/066 记录一致，隔离复跑与完整复跑均通过，本轮未修改无关用例。卡面原命令在设置可写离线缓存后直接通过。

## 5. 问题与风险

- 本卡只改测试、文档、契约与交接，未改产品代码或种子；未发现需单报的产品缺陷。
- 非 live 全量首轮出现既有 CourseRAG 流式 AppTest 偶发 15 秒超时，隔离与完整复跑通过；不作为本卡回归失败，也未修改无关测试。
- 本演练为断网合成 AppTest/进程内路由路径；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性或性能。
- 文档加演明确标注仅限离线合成；若在真实演示环境照做库存故障注入，将违反“正常演示不停止服务、不注入故障”的边界。
- 本机 `uv run` 在沙盒中需要可写缓存；使用 `/tmp/uv-cache-full` 后卡面命令与全量均通过。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout。
- runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_overview_failure_rehearsal.py` 的 `OverviewFailureTools`、`OverviewFailureHarness`、`_assert_first_report`、`_assert_second_report` 与主用例；再对照 `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` 的 `_journaled`、`execute`、`report_agent` 与 `agents/workflow.py` 的 `REQUIRED`、`_section`；最后看 `ui.py` 的 `_show_missing_evidence`、`show_report`、`show_tool_trace`、`_show_sections`、`show_thread_runs` 和演示文档的“可选加演：同线程同 SKU 概览的库存持续失败”。
2. 复现顺序：先跑卡面专项，再跑第 2 节聚焦回归，最后跑非 live 全量并分列通过、跳过、失败；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑该用例，再完整复跑。
3. 适合用户亲自做的小改动：把第二轮 SKU 改为另一个商品，确认首轮库存仍不会作次轮依据；把失败代码改为 `inventory_timeout`，确认界面超时摘要与两次尝试审计仍成立；在第三轮关闭失败开关，确认新运行恢复库存而旧部分报告保持不变。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增同线程同 SKU 概览库存持续失败专项演练测试；核对部分报告、两次失败尝试审计、缺失工具、证据定位、首轮库存不作次轮依据、往返切换与定位不重复执行；更新演示文档可选步骤/预期/边界、README 离线命令与文档契约；执行卡面专项、聚焦回归、非 live 全量首轮与复跑、空白检查与敏感扫描；编写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-070-overview-failure-rehearsal`
- 基准提交：`be5bc1b3`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_overview_failure_rehearsal.py`、`docs/handoff/EA-070-overview-failure-rehearsal.md`
- 敏感模式扫描：最终 diff 新增行与新增文件：7 类模式 0 命中（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）；修改文件全文 `full_files=5, full_hits=1`，仅 `README.md` 第 148 行既有 Hugging Face 模型 revision 的 40 位十六进制（本卡未改动该行，不是密钥），本卡新增/修改行仍 0 命中
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
