# EA-082 记忆来源报告状态交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-082-memory-report-status`
基线：`cf57803b`（EA-081 候选；认领时 `HEAD` 与基准完整 40 位 SHA 一致，完整 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008`
范围：仅工作台 UI、专项测试、相关契约、演示文档与本交接；未改后端、权限、数据、模型、依赖、锁文件、脚本或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成来源报告状态说明、专项 AppTest 双轮回查、文档契约、回归与交接；任务方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **可定位来源卡新增报告状态说明**：`ui.py` 新增 `_memory_source_report_status`，在原有来源标签下、商品范围提示之前另起一行输出 `来源报告状态：<状态> · 仅描述来源报告，不代表库存状态已确认或本轮采纳`。
- **复用既有映射与白名单**：状态直接复用 `_sales_report_state_label`；部分报告仅在明确 `missing_tools` 时追加 `（缺少依据：<白名单工具中文名>）`，工具名经 `_sales_missing_evidence_label` / `TOOL_NAMES` 白名单映射，未知值降级为“未知工具”，不回显自由文本或原始值。
- **安全边界**：仅对当前加载窗口内同身份、同会话、归属已核且唯一可定位的来源卡显示；无报告保留“来源运行（尚未生成报告）”原提示且不追加状态；报告错配、重复歧义、跨会话来源、切换会话或身份时不显示或清除旧状态；报告完成不等同于库存状态已确认或本轮采纳。
- **专项测试**：新增 `tests/unit/test_memory_report_status.py`（3 项）。纯映射用例覆盖完成/部分/未知/缺项/无报告/错配/跨线程/歧义/损坏字段；主路径复用 `OverviewFailureHarness` 进程内 AppTest，同线程同日同区 C300 先成功、再持续 `inventory_timeout`，加载记忆一次后按可见层级、C300 商品提示与报告状态唯一选卡，从部分回查完整，再返回部分；断言选中、销售与制度保留、部分报告不继承旧库存/阈值/依据/焦点/口径提示、历史记忆保留、各 3 次只读 GET、无重复加载或写入；边界用例覆盖非库存缺项不误报库存、无报告、错配、跨线程、窗口外与身份切换。
- **演示与契约**：`docs/enterprise_agent_demo.md` 新增“记忆来源报告状态（EA-082）”章节；`tests/unit/test_demo_docs_contract.py` 锁定文案与边界。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench` → `show_thread_runs` → `show_memory`。
- 状态链：`show_memory` 对已核可定位来源卡先输出 `_memory_source_label`，再调用 `_memory_source_report_status(raw, thread, window_runs)`；命中时输出状态说明，随后仍按 081 逻辑输出 `_memory_source_sku_caption` 与“定位来源运行”按钮。
- 校验链：`_memory_source_report_status` 核对来源记录、会话归属、窗口唯一运行与报告归属（`_report_matches_run`），再复用 `_sales_report_state_label`；任一不满足返回 `None`。
- 测试入口：`tests/unit/test_memory_report_status.py`；主路径走真实 AppTest、进程内 FastAPI 路由、线程归属、SQLite 记忆存储与 LangGraph，仅模型/工具/RAG/Redis 为合成替身；库存超时通过包装 `harness.tools.execute` 抛出 `ToolFailure("inventory_timeout")` 注入，不预置双轮结果。
- 数据流：记忆列表 → `_memory_window_runs` / `_memory_source_label` / `_memory_source_report_status` → 卡片说明；不读取种子订单、不新增 API 请求、不读取自由文本。

## 3. 技术决策

- **新增独立状态行而非改写来源标签**：保留 075F/076F/081 既有标签与商品提示契约，状态作为相邻独立 `st.caption`。
- **复用 `_sales_report_state_label`**：该映射已处理 `completed`/`partial`/`incomplete`/`denied`、未知状态与部分报告缺项白名单，避免第二套状态语义；名称虽含 sales，但逻辑只依赖报告结构。
- **仅对已核可定位来源显示**：沿用 `_memory_source_label` 的线程、窗口唯一性与报告归属门槛，不新增宽松入口；无报告直接返回 `None`，保持原文提示。
- **措辞避免“库存已核”子串**：081 既有契约断言卡片不得出现“库存已核”，因此使用“库存状态已确认”表达同一否定边界，避免破坏旧契约。
- **局限**：说明只描述来源报告状态，不证明真实库存来源真实性、库存取数成功、真实模型采纳或当前轮次采纳；真实浏览器布局与视觉层级未核实。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 项目 venv），离线依赖缓存 `UV_CACHE_DIR=/private/tmp/uv-cache-full`；`network=false`，未使用外部服务或密钥。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 卡面专项（离线等价） | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_report_status.py` | `3 passed in 1.97s`（pass 3 / skip 0 / fail 0） |
| 相关回归（14 文件，含新专项） | 见下方命令 | `127 passed in 46.58s`（pass 127 / skip 0 / fail 0） |
| 非 live 全量首轮 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1124 passed, 40 skipped, 5 deselected, 10 subtests passed in 224.78s`；失败为既有 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时 |
| 失败用例隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 1.01s` |
| 非 live 全量复跑 | 同上全量命令（最终代码状态） | `1125 passed, 40 skipped, 5 deselected, 10 subtests passed in 147.71s`（pass 1125 / skip 40 / fail 0 / deselected 5） |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描 | 修改/新增文件扫描 7 类模式 | 见第 8 节；自查 `hits=0` |

相关回归命令（14 文件）：

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_memory_report_status.py tests/unit/test_memory_sku_scope.py \
  tests/unit/test_demo_docs_contract.py tests/unit/test_memory_source_labels.py \
  tests/unit/test_memory_trace_rehearsal.py tests/unit/test_workbench_overview_scope.py \
  tests/unit/test_workbench_memory.py tests/unit/test_memory_locate_window.py \
  tests/unit/test_memory_locate_timing.py tests/unit/test_memory_rehearsal.py \
  tests/unit/test_workbench_api.py tests/unit/test_workbench_scenarios.py \
  tests/unit/test_demo_rehearsal.py tests/unit/test_overview_failure_rehearsal.py
```

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。首轮 CourseRAG 流式 AppTest 超时与既有 EA-040/043/044/045/046/046F/047F/064/065/066/070F/075F/076F/077/078/080/081 记录一致，隔离与完整复跑均通过，本轮未修改无关用例。

## 5. 问题与风险

- 本卡只改工作台 UI、测试、演示与交接，未改后端、权限、数据、模型或依赖；未发现需单报的新产品缺陷。
- 状态说明依赖报告归属校验与既有状态映射；若上游报告结构异常，未知值降级为“状态未知/未知工具”，不猜测、不回显原文。
- 非 live 全量存在既有 CourseRAG 流式 AppTest 偶发 15 秒超时；首轮出现、隔离与复跑通过，不作为本卡回归失败，也未修改无关测试。
- 本演练为断网合成 AppTest/进程内路由；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性、性能或真实浏览器体验。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout；runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：先看 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_memory_source_label`、`_memory_source_report_status`、`_sales_report_state_label` 与 `show_memory`；再看 `tests/unit/test_memory_report_status.py` 的纯映射与双轮 AppTest；最后对照演示文档新增章节与 `test_demo_docs_contract.py` 契约。
2. 复现顺序：先运行卡面专项，再运行相关回归，最后运行非 live 全量并分列 pass/skip/fail；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑，再完整复跑。
3. 适合用户亲自做的小改动：把第二轮库存故障改为 `inventory_unavailable`，确认部分报告仍显示“缺少依据：库存快照”且不继承首轮库存；把缺项改为 `sales_summary`，确认卡片只显示“销售汇总”且不误报库存；构造未知 `missing_tools` 字符串，确认只显示“未知工具”且不回显原文。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 来源报告状态说明实现、既有映射/白名单复用、完成/超时双轮 AppTest 往返、边界与归属异常用例、演示文档与契约、专项/相关/非 live 回归、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-082-memory-report-status`
- 基线提交：`cf57803b`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_report_status.py`、`docs/handoff/EA-082-memory-report-status.md`
- 敏感模式扫描：修改/新增文件全文 7 类模式均 0 命中
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器布局、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
