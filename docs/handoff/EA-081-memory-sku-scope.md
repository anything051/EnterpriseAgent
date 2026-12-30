# EA-081 记忆来源商品范围交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-081-memory-sku-scope`
基线：`761122b3`（EA-080 候选；认领时 `origin/main` 已一致，完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42`
范围：仅工作台 UI、专项测试、相关契约、演示文档与本交接；未改后端、权限、数据、模型、依赖、锁文件、脚本或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成来源卡商品范围提示、专项 AppTest 双轮回查、文档契约、回归与交接；任务方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **可定位来源卡补充“库存查询商品”请求范围提示**：`ui.py` 新增 `INVENTORY_SKUS` 白名单常量、`_memory_source_sku` 与 `_memory_source_sku_caption`。仅对当前加载窗口内同身份、同会话、归属已核且唯一可定位的 `overview` / `inventory` 任务，在原有来源标签下另起一行显示 `库存查询商品：<SKU> · 仅表示请求范围，不代表销售归属或取数成功`。
- **原文兼容与安全降级**：原 `_memory_source_label` 文案不变，新提示为相邻独立 `st.caption`。仅取结构化任务字段，不读自由文本；单独销售/制度、缺失或非白名单 SKU、报告错配、重复歧义与跨会话来源均不显示；尚未生成报告或库存失败时只表达请求范围，不声称库存已核。
- **专项测试**：新增 `tests/unit/test_memory_sku_scope.py`（6 项）。复用 080 的 `OverviewFailureHarness` 进程内双轮流程：同线程提交 `2026-06-02` 华南 C300 与 B200 两次业务概览，停在 B200 后加载记忆一次，按可见层级与“库存查询商品”提示从情景记忆回查 C300、再从工作记忆返回 B200；断言每次实际选中、口径提示、库存证据与阈值、销售口径不变、历史面板与当前报告隔离、各 3 次只读 GET、无重复记忆加载。另覆盖库存失败、未生成报告、错配、无效 SKU、跨身份/线程清理与窗口请求模式。
- **演示与契约**：`docs/enterprise_agent_demo.md` 新增“记忆来源商品范围（EA-081）”章节；`tests/unit/test_demo_docs_contract.py` 锁定文案与边界。
- **保留既有契约**：未改 075F/076F/078F 与计时归档；相关回归与非 live 全量均通过，`test_memory_locate_timing.py` 含 077/078 固定归档断言保持通过。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench` → `show_thread_runs` → `show_memory`。
- 提示链：`show_memory` 在可定位来源卡内先输出 `_memory_source_label`，再调用 `_memory_source_sku(raw, thread, window_runs)`；命中白名单后输出 `_memory_source_sku_caption(sku)`。
- 校验链：`_memory_source_sku` 依次核对来源记录、会话归属、窗口唯一运行、报告归属（存在报告时）、任务类型（仅 `overview`/`inventory`）与白名单 SKU；任一不满足返回 `None`。
- 测试入口：`tests/unit/test_memory_sku_scope.py`；正例走真实 AppTest、进程内 FastAPI 路由、线程归属与 LangGraph，仅模型/工具/RAG/Redis 为合成替身；负例复用 `FakeWorkbenchAPI` 构造未生成报告、报告错配与无效 SKU。
- 数据流：记忆列表 → `_memory_window_runs` / `_memory_source_label` / `_memory_source_sku` → 卡片说明；不读取种子订单、不新增 API 请求、不读取自由文本。

## 3. 技术决策

- **选择相邻独立说明而非改写来源标签**：满足“可用相邻独立说明保留原文兼容”，避免破坏既有 075F/076F 标签契约与测试。
- **选择结构化任务白名单**：`task["kind"]` 限定 `overview`/`inventory`，`task["sku"]` 限定 `A100`/`B200`/`C300`；缺失或异常一律不显示，不拼接原始问题或任意字符串。
- **复用 080 进程内双轮流程**：沿用 `OverviewFailureHarness`、`_submit`、`_work_snapshot`、`_memory_api`，仅替换场景为同日同区 C300/B200，避免另造 mock 或预置记忆载荷。
- **依据**：现有来源标签、报告归属校验、记忆状态清理与窗口唯一性已经覆盖“同身份同会话唯一可定位”，直接复用可保持单一事实来源。
- **局限**：提示只解释请求范围，不证明真实库存来源真实性、库存取数成功或模型采纳；真实浏览器布局与视觉层级未核实。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 项目 venv），离线依赖缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；`uv sync --offline --locked --extra course --extra agent` 完成；`network=false`，未使用外部服务或密钥。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 环境自检 | 初次 `uv run --offline --no-sync pytest -q tests/unit/test_workbench_overview_scope.py`（空 venv） | 缺 pytest，不计通过；随后离线同步项目依赖 |
| 卡面专项（离线等价） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_sku_scope.py` | `6 passed in 3.36s`（pass 6 / skip 0 / fail 0） |
| 相关回归（13 文件） | 见下方命令 | `123 passed in 45.14s`（pass 123 / skip 0 / fail 0） |
| 扩展相关回归 | 见下方命令 | `312 passed in 98.07s`（pass 312 / skip 0 / fail 0） |
| 非 live 全量首轮 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1120 passed, 40 skipped, 5 deselected, 10 subtests passed in 180.06s`；失败为既有 CourseRAG AppTest 超时 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.94s` |
| 非 live 全量复跑 | 同上全量命令（最终代码状态） | `1121 passed, 40 skipped, 5 deselected, 10 subtests passed in 153.26s`（pass 1121 / skip 40 / fail 0 / deselected 5） |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描 | 修改/新增文件全文扫描 7 类模式 | 见第 8 节；自查 `hits=0` |

相关回归命令（13 文件）：

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_memory_sku_scope.py tests/unit/test_demo_docs_contract.py \
  tests/unit/test_memory_source_labels.py tests/unit/test_memory_trace_rehearsal.py \
  tests/unit/test_workbench_overview_scope.py tests/unit/test_workbench_memory.py \
  tests/unit/test_memory_locate_window.py tests/unit/test_memory_locate_timing.py \
  tests/unit/test_memory_rehearsal.py tests/unit/test_workbench_api.py \
  tests/unit/test_workbench_scenarios.py tests/unit/test_demo_rehearsal.py \
  tests/unit/test_overview_failure_rehearsal.py
```

扩展相关回归命令（312 项）：

```sh
UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_memory_*.py tests/unit/test_workbench_*.py tests/unit/test_demo_*.py \
  tests/unit/test_overview_failure_rehearsal.py tests/unit/test_comparison_*.py \
  tests/unit/test_history_report_binding.py
```

说明：40 个 skip 来自缺少迁移后的测试数据库；5 个 deselected 为 live 用例。首轮 CourseRAG 流式 AppTest 超时与既有 EA-040/043/044/045/046/046F/047F/064/065/066/070F/075F/076F/077/078/080 记录一致，隔离与完整复跑均通过，本轮未修改无关用例。

## 5. 问题与风险

- 本卡只改工作台 UI、测试、演示契约与交接；未改后端、权限、数据、模型或依赖；未发现需单报的新产品缺陷。
- 提示依赖报告/窗口唯一绑定；上游任务结构异常时界面整体拒绝加载（`_valid_run_rows`）或单卡降级不显示，不会回显未知 SKU 或原始问题。
- 非 live 全量存在既有 CourseRAG 流式 AppTest 偶发 15 秒超时；首轮出现、隔离与复跑通过，不作为本卡回归失败，也未修改无关测试。
- 本演练为断网合成 AppTest/进程内路由；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性、性能或真实浏览器体验。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout；runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：先看 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `INVENTORY_SKUS`、`_memory_source_sku`、`_memory_source_sku_caption` 与 `show_memory` 卡片渲染；再看 `tests/unit/test_memory_sku_scope.py` 的 6 组用例；最后对照 `docs/enterprise_agent_demo.md` 的“记忆来源商品范围（EA-081）”与文档契约。
2. 复现顺序：先运行卡面专项，再运行 13 文件相关回归与扩展回归，最后运行非 live 全量并分列 pass/skip/fail；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑，再完整复跑。
3. 适合用户亲自做的小改动：把 `INVENTORY_SKUS` 临时改成不含 `C300`，确认情景 C300 卡不再显示商品提示且专项失败；把测试中的第二次概览改为 `2026-06-01` 华东，确认来源标签与商品提示同步更新；给 `_memory_source_sku` 增加一个非字符串 SKU 用例，确认安全降级且不回显。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 来源卡“库存查询商品”请求范围提示、白名单与安全降级、复用 080 双轮 AppTest 演练（C300→B200→C300→B200）、失败/未生成报告/错配/无效 SKU/跨身份线程断言、演示文档与契约、专项/相关/扩展回归、非 live 全量、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-081-memory-sku-scope`
- 基线提交：`761122b3`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7` ← `5da55008` ← `923ccf42`
- 候选提交：本分支最终提交（完整 40 位 SHA 见最终回执）；本地未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_sku_scope.py`、`docs/handoff/EA-081-memory-sku-scope.md`
- 敏感模式扫描：7 类模式（`sk`+`-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
