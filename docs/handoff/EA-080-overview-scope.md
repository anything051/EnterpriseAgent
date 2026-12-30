# EA-080 业务概览口径首屏交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-080-overview-scope`
基线：`df11c2ad`（EA-079F 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785`
范围：仅工作台 UI、专项测试、演示文档与契约、本交接；未改后端、权限、数据、模型、依赖、锁文件或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成首屏口径提示、专项 AppTest 演练、文档契约、回归与交接；任务方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **业务概览首屏口径提示**：`ui.py` 新增 `_verified_report_evidence` 与 `_overview_scope_notice`。仅当同一报告的销售汇总与库存快照均通过既有 `evidence_links` 唯一绑定、销售严格契约 `_strict_sales_evidence`、库存阈值严格校验 `_inventory_threshold_result` 时，在 `show_report` 顶部直接显示 `口径提示`，无需展开章节或调用依据。
- **提示内容**：动态给出销售日期/地区的日地区汇总口径、独立库存快照 SKU/可用量/安全库存，并明确“不能据销售汇总归因到该 SKU；低于安全库存本身不证明账实不符，也不触发盘点差异登记”。
- **安全边界**：库存失败、销售或库存声明缺失、证据/任务参数错配、重复/歧义或严格契约失败时不生成提示；不读取种子订单、不新增 API 请求、不发起业务操作。单独销售、库存、制度模式不显示组合口径提示。
- **专项测试**：新增 `tests/unit/test_workbench_overview_scope.py`，复用 `DemoHarness`/`DemoRAG`/AppTest 与进程内 FastAPI，覆盖同线程先查 2026-06-02 华南 C300、再改查 B200，两轮均为 1 单 6 件 ¥480.00，库存分别为可用 10/安全库存 9 与可用 5/安全库存 8；切换历史时提示、章节、调用与依据不串用；库存失败、缺失、接口错配、任务 SKU 错配、单独模式、权限切换与只读计数均纳入断言。
- **演示与契约**：`docs/enterprise_agent_demo.md` 补充首屏口径提示与 B200 改查边界；`tests/unit/test_demo_docs_contract.py` 锁定对应文案与边界。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench` → `show_thread_runs` → `show_report`。
- 首屏提示链：`show_report` 在状态与缺失依据提示之后、章节与工具调用链之前调用 `_overview_scope_notice(report)`；提示以 `st.caption` 直接输出在报告顶部。
- 校验链：`_overview_scope_notice` → `_verified_report_evidence` → `evidence_links` 唯一绑定；销售走 `_strict_sales_evidence`；库存走 `_inventory_threshold_result(..., verified=True)`；同线程调用同时核对任务日期、地区与 SKU。
- 测试入口：`tests/unit/test_workbench_overview_scope.py`；正例走真实 AppTest、进程内路由、线程归属与 LangGraph，仅模型/工具/RAG/Redis 为合成替身；负例用场景 API 替身构造单独模式、接口错配与缺失声明。
- 数据流：报告内 `audit` + `evidence` + `sections` → 唯一绑定与严格校验 → 动态提示；不读取 `migrations/enterprise_agent/005_business_snapshot.sql` 作为界面运行时依据。

## 3. 技术决策

- **选择**：只从当前报告的三类已返回数据派生首屏提示，复用既有绑定和校验函数，不新增请求或后端字段。
- **替代方案**：在库存证据内继续保留静态说明；缺点是必须展开依据才能看到，无法满足首屏口径。另一个方案是后端报告新增字段；超出本卡“不改后端”范围。
- **依据**：现有 `evidence_links`、销售严格契约和库存阈值校验已经覆盖唯一绑定、来源类型、快照、接口、数据摘要与阈值计算；直接复用可保持单一事实来源。
- **局限**：提示只解释口径，不替代真实模型回答；它不证明真实库存来源真实性，也不验证模型是否采纳提示。真实浏览器布局与视觉层级未核实。

## 4. 运行与测试

环境：Python 3.11.15（由 `uv` 创建的项目 venv），`UV_CACHE_DIR=/tmp/uv-cache-full`，断网离线缓存；未使用外部服务或密钥。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 环境自检 | 首次 `uv run --offline pytest -q tests/unit/test_workbench_overview_scope.py`（未装 agent extra） | `3 skipped`，缺少 `langgraph`/`streamlit`，不计通过 |
| 卡面专项（精确命令） | `uv run pytest -q tests/unit/test_workbench_overview_scope.py`（在已准备离线 agent extra 的项目 venv 中） | `3 passed in 3.28s` |
| 相关回归 | `uv run --offline --locked --extra agent pytest -q` 覆盖工作台场景、证据、API、库存阈值、演示、比较、概览失败、文档契约、核对与恢复 | `120 passed in 41.50s` |
| 非 live 全量首轮 | `uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'` | `1113 passed, 40 skipped, 1 failed, 5 deselected, 10 subtests passed in 164.89s`；失败为既有 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时 |
| 失败用例隔离复跑 | `uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.97s` |
| 非 live 全量复跑 | 同上全量命令（最终代码状态） | `1114 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 137.93s` |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描 | 修改/新增文件全文扫描 `sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制 | 7 类均 0 命中 |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。首轮 CourseRAG 流式 AppTest 超时与既有 EA-040/043/044/045/046/046F/047F/064/065/066/070F 记录一致，隔离与完整复跑均通过，本轮未修改无关用例。

## 5. 问题与风险

- 本卡只改工作台 UI、测试、演示与交接，未改后端、权限、数据、模型或依赖；未发现需单报的新产品缺陷。
- 提示依赖报告内证据与章节唯一绑定；若上游报告结构异常或证据歧义，界面选择不显示提示，属于安全降级。
- 非 live 全量存在既有 CourseRAG 流式 AppTest 偶发 15 秒超时；首轮出现、隔离与复跑通过，不作为本卡回归失败，也未修改无关测试。
- 本演练为断网合成 AppTest/进程内路由；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性、性能或真实浏览器体验。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout；runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：先看 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_verified_report_evidence`、`_overview_scope_notice` 与 `show_report`；再看 `tests/unit/test_workbench_overview_scope.py` 的三组用例；最后对照 `_strict_sales_evidence`、`_inventory_threshold_result`、`evidence_links` 与演示文档新增段落。
2. 复现顺序：先运行卡面专项，再运行相关回归，最后运行非 live 全量并分列 pass/skip/fail；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑，再完整复跑。
3. 适合用户亲自做的小改动：把第二轮商品改为 A100，确认提示与库存快照同步更新且不复用 B200；构造一个库存接口错配报告，确认首屏不显示提示；把销售日期改为 2026-06-01 华南，确认提示跟随报告参数而不使用旧值。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 首屏口径提示实现、严格绑定/校验复用、C300→B200 同线程 AppTest 演练、失败/缺失/错配/单独模式与权限只读断言、演示文档与契约、专项/相关/非 live 回归、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-080-overview-scope`
- 基线提交：`df11c2ad`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_workbench_overview_scope.py`、`docs/handoff/EA-080-overview-scope.md`
- 敏感模式扫描：最终 diff 新增行与修改/新增文件全文 7 类模式均 0 命中
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器布局、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
