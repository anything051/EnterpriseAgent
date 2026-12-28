# EA-062 缺失依据关联展示交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-062-missing-evidence`
基准：`ed22d03`（EA-061 候选；完整 40 位 SHA 见最终回执）
父链：`ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d`
范围：仅工作台 `ui.py`、专项测试 `test_workbench_scenarios.py` 与本交接文档；未改 API、存储、执行、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户/团队确认方向与红线；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **缺失依据关联**：`show_report` 通过 `_show_missing_evidence` 保留原有“缺少依据：…”摘要，并在 `partial` / `incomplete`（以及“已完成但仍声明缺少依据”的矛盾报告）中，逐项关联缺失依据与同工具审计记录。
- **真实审计序号与顺序**：新增 `missing_evidence_rows` 与 `_missing_audit_record`，按报告 `audit` 原顺序输出全局 1 起始“审计序号”、状态（成功/失败/已拒绝/未知状态）及白名单安全原因；多次尝试不合并、不重排。
- **区分失败、拒绝与无记录**：失败/拒绝只显示白名单状态码标签（未知码显示“其他状态码”，缺失显示“原因未记录”）；无同工具记录时明确显示“没有可核记录，无法确认失败或拒绝原因”；不根据 `stop_reason` 推断单工具根因，并提示全局停止原因不等同具体工具失败。
- **库存缺失口径**：库存快照缺失时明确提示“无法判断是否低于安全库存，不给出补货结论”，并说明报告中已有的销售与制度证据仍按原样保留。
- **完整报告不误报**：`completed` 且 `missing_tools=[]` 时不再渲染任何缺失关联或库存缺失提示；已成功重试的库存恢复场景不会因历史失败审计误报。
- **矛盾与安全降级**：成功审计与缺失声明并存时提示“需核对，不认定失败”；`completed` 但 `missing_tools` 非空时增加报告级矛盾提示。未知缺失工具统一显示“未知工具”，畸形审计行、非字符串/不可哈希状态、未知状态码均安全降级；不回显原始工具名、参数、标识、错误或正文，不新增请求或自动重试。
- **拒权不泄露**：`denied` 报告不输出缺失依据审计关联，仅保留原有缺失摘要与通用库存口径提示，避免向无权角色泄露历史或内部数据。
- **测试补充**：扩展进程内合成库存永久失败与超时恢复场景，新增无记录/多次尝试顺序/未知工具/畸形审计安全降级、成功与缺失声明矛盾、已完成但缺失声明矛盾、权限拒绝及历史切换 AppTest 断言；保留 EA-060F 审计汇总与 EA-061 步骤展示相关回归。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、网络、模型、PostgreSQL、Redis、库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_thread_runs()` → `show_report()` → `_show_missing_evidence()`。
2. 关联计算：`_show_missing_evidence()` → `missing_evidence_rows()` → `_missing_audit_record()`；只读取报告内的 `missing_tools` 与 `audit`，通过 `_safe_tool_label()` / `_missing_code_label()` 做白名单映射。
3. 报告来源：`sessions.CoordinatedRun.report_agent()` 生成 `AgentReport.missing_tools`、`audit`、`status` 与全局 `stop_reason`；展示层不修改报告、不补调用、不重试。
4. 专项测试入口：`tests/unit/test_workbench_scenarios.py` 的 `_SyntheticTools` → `_service_report()` 生成真实进程内报告，再经 `ScenarioAPI` 与 Streamlit `AppTest` 验证展示。

## 3. 技术决策

- **只改展示层**：现有报告已保存 `missing_tools` 与完整 `audit`，本卡需求属于展示关联与安全降级，最小改动为 `ui.py` 与专项测试；未改执行、API、存储或权限。AI 提议。
- **不把全局停止原因映射为单工具错误**：`stop_reason` 可能来自任务级预算、模型或权限，不能证明某个工具失败；单工具原因只取同工具审计记录，无记录则标“没有可核记录”。AI 提议，任务卡明确要求。
- **成功审计与缺失声明并列时只提示核对**：不因缺失声明把成功审计改判为失败，也不因成功审计自动补造证据；保留矛盾事实交由人工核对。AI 提议，任务卡明确要求。
- **复用白名单安全文案**：工具名、状态与状态码均经既有白名单映射，未知值降级为通用文案，避免回显原始字段。AI 提议，任务卡明确要求。
- **拒权报告不做缺失审计关联**：`denied` 场景下展示同工具审计关联没有业务价值且增加泄露面，因此只保留原有摘要与通用口径。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15；断网；本工作区 `.venv` 从本地离线缓存 `/tmp/uv-cache-full` 同步 `agent` 与 `course` extras；仅合成数据，无外部服务与密钥。首次直接 `uv run` 会创建不含 extras 的环境，已用离线缓存同步后验证；未访问网络。

实测（2026-12-28，断网）：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项（卡面命令，离线） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_scenarios.py` | `6 passed in 3.04s`，0 failed |
| 工作台回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_workbench_*.py` | `94 passed in 40.28s`，0 failed |
| 恢复回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_workbench_resume.py tests/unit/test_workbench_reconcile.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_memory_reopen.py tests/unit/test_memory_write_recovery.py` | `69 passed in 14.03s`，0 failed |
| 非 live 全量（首次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q -m 'not live'` | `1 failed, 912 passed, 40 skipped, 5 deselected, 10 subtests passed in 119.19s`；失败为无关的 `test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时 |
| 失败用例单独复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.88s`，确认属全量并发下的时序波动 |
| 非 live 全量（复跑） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --extra agent --extra course pytest -q -m 'not live'` | `913 passed, 40 skipped, 5 deselected, 10 subtests passed in 73.03s`；pass/skip/fail = 913 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 相对 `origin/main` 的累计新增行与新增文件 | 见第 8 节 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例；未修改无关用例。首次全量中的课程前端超时与本次改动无关，单独复跑及第二次全量均通过，已如实记录。

## 5. 问题与风险

- 首次非 live 全量出现 1 次无关课程前端 AppTest 时序超时，单独复跑与第二次全量通过；仍提示全量并发下 Streamlit AppTest 存在时序波动风险。
- 本机 `uv run` 默认缓存路径在沙盒内不可写，需显式设置 `UV_CACHE_DIR=/tmp/uv-cache-full`；runner 环境需确保已同步 `agent` 与 `course` extras。
- 线程模式仍由 `_valid_report_shape` 在展示前拒绝非字符串 `missing_tools` 等畸形报告；`show_report` 及新增辅助函数本身对畸形输入已做安全降级。
- `denied` 报告会显示通用“库存依据缺失：无法判断是否低于安全库存”口径，不包含任何历史数据或内部标识。
- 展示基于合成报告与本地 AppTest，不能外推为真实浏览器布局、线上延迟或端到端业务结论。
- 真实网络/模型/PostgreSQL/Redis/库存服务、live 用例、holdout、runner 推送后同版双 job、初审与固定 SHA 终审均未验证。

## 6. 后续接手

1. 先读 `ui.py` 中 `_show_missing_evidence`、`missing_evidence_rows`、`_missing_audit_record` 与 `_safe_tool_label` / `_missing_code_label`，再对照 `test_workbench_scenarios.py` 新增用例。
2. 复现顺序：先跑专项，再跑工作台回归与恢复回归，最后跑 `python -m pytest -q -m 'not live'`；核对 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把某条缺失工具的审计状态改为 `rejected` / `ok`，确认文案分别变为“已拒绝”与“需核对，不认定失败”；删除该工具的全部审计记录，确认显示“没有可核记录”；把缺失工具名改为未知字符串，确认只显示“未知工具”且不回显原值；切换历史会话，确认缺失关联与库存提示不串到其他报告。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现缺失依据与审计关联展示、矛盾与安全降级、库存缺失口径；扩展 2 个 AppTest 用例并补充断言；运行专项/回归/非 live 全量、敏感扫描与空白检查；撰写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现缺失关联、矛盾、无记录、权限与历史切换场景，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-062-missing-evidence`
- 基准/父提交短 SHA：`ed22d03`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：`ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_scenarios.py`；新增 `docs/handoff/EA-062-missing-evidence.md`
- 累计扫描结果：相对 `origin/main` 的累计新增行与新增文件（含本交接文档）`files_scanned=3 patterns=7 lines_scanned=393 hits=0`
- 未验证边界：真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
