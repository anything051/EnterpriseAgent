# EA-073H 工具轨迹重试关联补证交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-073h-trace-retry-links`
基线：`04c06fdc`（EA-073G 候选；完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`04c06fdc` ← `80f3d425` ← `8c2962d3` ← `dcc3ef74` ← `2f80e6b5` ← `2f785577`
范围：仅修改专项测试 `tests/unit/test_trace_retry_links.py` 并新增本交接文档；未改产品代码、执行、API、持久化、权限、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成补证、专项/回归/非 live 全量复跑与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **复用恢复后场景补交互前后执行计数对比**：在 `test_apptest_reused_fail_then_success_workflow_keeps_first_failure_evidence_empty` 中，于首次选择前记录 `test_demo_rehearsal._work_snapshot` 基线（`puts=1, thread_posts=1, resumes=1, planner=2, tools=3, attempts=4, runs=1`），并在选第 2 条首败、选第 3 条成功、点击“定位对应章节”三步之后分别断言快照与基线完全一致，至少覆盖 `puts`、`resumes`、`planner`、`tools`、`attempts`、`runs` 不增。
- **补点击“定位对应章节”与库存第 2 节焦点断言**：选第 3 条成功后点击“定位对应章节”，断言无 `app.exception`/`app.error`，页面出现“▶ 当前定位章节”，`库存 HTTP API` 展开器 `expanded is True`，同时 `PostgreSQL 销售汇总` 与 `仓库制度原文` 展开器 `expanded is False`，确认焦点落在第 2 节库存快照。
- **保留既有断言**：首败行无成功证据、采纳判定“未采纳（该次调用未成功）”；重试成功行定位“对应报告章节：第 2 节 · 库存快照”、显示“对应依据：库存 HTTP API”与重试关联；审计条数/成功失败/重试/复用汇总计数不变。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()` → `_show_sections()`。
2. 焦点写入：选中第 3 条重试成功后，`show_tool_trace()` 渲染“定位对应章节”按钮；点击后写入 `session_state["section-focus-<key_hash>"] = section_index` 并 `st.rerun()`；`_show_sections()` 读取该焦点，对第 2 节库存快照渲染“▶ 当前定位章节”并将对应 `库存 HTTP API` 展开器设为 `expanded=True`。
3. 计数来源：`test_demo_rehearsal._work_snapshot(harness)` 读取 `harness.requests()`（PUT、线程创建、resume）、`harness.planner.calls`、`harness.tools.calls`、`harness.store.attempt_rows` 与 `harness.store.runs`；本卡未改这些生产/夹具逻辑。
4. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py
   ```

## 3. 技术决策

- **整快照相等而非仅比较单键**：新增 `_assert_no_work_side_effects` 先逐键核对 `puts`、`resumes`、`planner`、`tools`、`attempts`、`runs`，再断言整个 `_work_snapshot` 相等（含 `thread_posts`）。替代方案是只比对部分计数，但整快照相等更能证明纯 UI 交互无副作用。AI 提议，任务卡要求“至少”这些键不增。
- **焦点以真实渲染状态核验**：断言“▶ 当前定位章节”文本、库存展开器展开、其余两个章节展开器未展开，而不是只检查 `session_state` 键。替代方案是直接读会话状态，但无法证明渲染结果正确。AI 提议，任务卡要求确认库存第 2 节焦点。
- **不新增或改动产品代码**：073G 已实现重试关联与复用证据逻辑，本卡为终审补证，仅补测试断言与交接记录。AI 提议，任务卡明确“仅专项和交接，不改产品”。

## 4. 运行与测试

环境：Python 3.11.15（项目 `.venv`，断网离线同步缓存 `/tmp/uv-cache-full`；本工作树初始无 `.venv`，已按 `uv sync --offline --extra agent --extra course --group dev` 从缓存同步）。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py` | `10 passed in 4.89s`（pass 10 / skip 0 / fail 0），退出码 0 |
| 工作台/轨迹回归 | 同上，运行 `test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_scenarios.py`、`test_overview_failure_rehearsal.py`、`test_agent_recovery_report.py`、`test_comparison_rehearsal.py` | `54 passed in 23.01s`（pass 54 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1049 passed, 40 skipped, 5 deselected, 10 subtests passed in 147.62s`；失败为既有 CourseRAG AppTest 15s 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 上述失败隔离复跑 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.93s`，退出码 0 |
| 非 live 全量复跑 | 同首轮全量命令 | `1050 passed, 40 skipped, 5 deselected, 10 subtests passed in 123.27s`（pass 1050 / skip 40 / fail 0），退出码 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离与全量复跑均通过，按原始结果保留记录。

### 各步脱敏计数（`_work_snapshot`）

| 步骤 | puts | thread_posts | resumes | planner | tools | attempts | runs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 首次选择前基线 | 1 | 1 | 1 | 2 | 3 | 4 | 1 |
| 选第 2 条（首败）后 | 1 | 1 | 1 | 2 | 3 | 4 | 1 |
| 选第 3 条（成功）后 | 1 | 1 | 1 | 2 | 3 | 4 | 1 |
| 点“定位对应章节”后 | 1 | 1 | 1 | 2 | 3 | 4 | 1 |

## 5. 问题与风险

- 本卡只补测试与交接，不改变 073G 已实现的重试关联与复用证据逻辑；产品行为风险同 073G 第 5 节。
- 计数基线依赖当前合成夹具（4 次审计、1 次首败、1 次恢复复用、1 次 resume）；若后续夹具或 planner 调用次数调整，需同步更新本用例的基线数值。
- 新增工作流证据复用 EA-045/EA-070F 的合成 planner、业务工具、内存存储与进程内 FastAPI/AppTest/LangGraph 路径；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 的固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `tests/unit/test_trace_retry_links.py` 的 `_assert_no_work_side_effects` 与 `test_apptest_reused_fail_then_success_workflow_keeps_first_failure_evidence_empty`，对照 `test_demo_rehearsal._work_snapshot` 与 `ui.py` 的 `_show_sections()` 焦点逻辑。
2. 复现顺序：先跑卡面专项，再跑工作台/轨迹回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把基线中 `planner` 改为错误数值，确认用例失败并指出差异；把“定位对应章节”点击去掉，确认焦点断言失败；把库存展开器断言改为 `expanded is False`，确认用例能捕获焦点回归。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 补交互前后执行计数对比、点击“定位对应章节”与库存第 2 节焦点断言，运行专项/回归/非 live 全量并撰写交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现计数与焦点断言，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-073h-trace-retry-links`
- 当前 HEAD / 基线：`04c06fdc`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- 本卡 diff 清单：修改 `tests/unit/test_trace_retry_links.py`；新增 `docs/handoff/EA-073H-trace-retry-links.md`；未修改产品代码、执行、API、持久化、权限或依赖
- 073 链累计 diff 清单（自 `dcc3ef74` 起，含 073/073F/073G/073H）：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_trace_retry_links.py`；新增 `docs/handoff/EA-073-trace-retry-links.md`、`docs/handoff/EA-073F-trace-retry-links.md`、`docs/handoff/EA-073G-trace-retry-links.md`、`docs/handoff/EA-073H-trace-retry-links.md`
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=2 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
