# EA-083 库存恢复后重新比较交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-083-requery-comparison`
基线：`4260d88a`（EA-082 候选；认领时分支 `HEAD` 与该基准完整 40 位 SHA 一致，`origin/main` 已到同一提交）
父链（短 SHA，最近 8 个）：`4260d88a` ← `cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7`
范围：仅新增专项业务演练、演示文档、文档契约与本交接；未改产品代码、后端、权限、数据、模型、依赖、锁文件、脚本或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成三轮回查演练、演示契约、回归与交接；任务方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **新增专项业务演练**：`tests/unit/test_requery_comparison.py`（1 项）复用 `OverviewFailureHarness`，在同一进程内 AppTest 会话、真实 FastAPI 路由、认证、线程归属、SQLite 记忆与 LangGraph 图上执行；仅模型/工具/RAG/Redis 为合成替身，销售与库存数值只读解析固定演示种子。
- **三轮独立运行**：首轮 `2026-06-01` 华南销售汇总（1 单 3 件 ¥300.00）；次轮 `2026-06-02` 华南 C300 概览在库存持续 `inventory_timeout` 下生成部分报告（销售 1 单 6 件 ¥480.00 + 制度，失败审计两次 `inventory_timeout`，缺库存依据），与首轮比较拒算；恢复合成库存后第三轮以相同业务参数重新提交，生成独立运行、独立证据标识与执行标识（`reused_results=0`），未预置报告、未替换旧记录、未走 resume。
- **第三轮可比且不归因**：第三轮含 C300 库存证据（在库 11、预留 1、可用 10、安全库存 9、固定快照），与首轮按日期比较为 0 笔、+3 件、+180 元；比较文案明确“不按 SKU”“不推断趋势、库存变化或因果关系”，差额口径不含 C300；原部分报告仍不可比。
- **记忆回查与当前依据分离**：加载记忆一次后，按可见“库存查询商品：C300”与“来源报告状态：已取得部分结果”回到第二轮；旧比较差额与当前库存依据清除，失败审计与部分状态保留；历史记忆面板仍保留第三轮完整来源卡，当前报告只显示本轮销售与制度；再定位回第三轮并重新选择首轮，差额复现。
- **只读与增量边界**：每次记忆定位只发出 3 次只读 GET（会话、会话列表、运行列表），不重复加载记忆；导航、比较与加载记忆不写入、不提交、不恢复，`_work_snapshot` 保持 `puts=3, thread_posts=1, resumes=0, planner=5, tools=8, attempts=8, runs=3`；原报告在全程前后一致。
- **演示与契约**：`docs/enterprise_agent_demo.md` 新增“库存恢复后重新比较（EA-083）”章节；`tests/unit/test_demo_docs_contract.py` 新增契约用例锁定文案与边界。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench` → `show_thread_runs` → `show_report` / `show_sales_comparison` / `show_memory`。
- 提交链：工作台“生成报告” → `PUT /agent/threads/{thread}/runs/{run}` → `SessionService` → LangGraph 规划/工具/报告保存 → 会话记忆写入；第三轮与第二轮使用同一业务参数但新 `run_id`，不复用第二轮失败记录。
- 比较链：`show_sales_comparison` → `_sales_comparison` → `_sales_record_from_run`；部分报告因 `status != completed` 返回不可比原因，不生成差额；第三轮完成报告仅按同地区日销售证据计算差额。
- 记忆链：`show_memory` → `_memory_source_label` / `_memory_source_report_status` / `_memory_source_sku_caption` → “定位来源运行”写待处理意图 → 下一次重绘 `_consume_memory_locate_intent` 清空旧证据/比较状态并选中目标运行，只读重取会话、线程与运行列表。
- 测试入口：`tests/unit/test_requery_comparison.py`；`RequeryTools` 通过 `inventory_timeout` 开关在 `inventory_status` 上抛出 `ToolFailure("inventory_timeout")` 注入持续超时并在第三轮前关闭。

## 3. 技术决策

- **独立演练而非直接调用比较函数**：通过真实 AppTest 提交与页面选择复现业务路径，避免绕过 UI 校验与状态清理。
- **复用既有失败演练与记忆卡片辅助**：复用 `OverviewFailureHarness`、`_card`、`_window_requests` 与比较文案常量，保持与前卡同口径。
- **“历史面板 vs 当前依据”用当前章节/证据 JSON 断言**：记忆卡正文本身会包含第三轮库存摘要，故不能用整页文本判断当前库存依据是否清除；改为核对当前报告章节块、`库存 HTTP API` 展开项与当前证据 JSON。
- **只读导航用 `_work_snapshot` 锁定**：将执行增量限定在三次业务提交，后续加载记忆、定位与比较均要求快照不变。
- **未改产品代码**：本卡演练未发现需要单报的产品缺陷；未放宽既有比较、记忆与状态规则。

## 4. 运行与测试

环境：macOS（Asia/Shanghai），`uv 0.11.10`，Python `3.11.15`，断网，`UV_CACHE_DIR=/private/tmp/uv-cache-full`。

| 类别 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `uv run pytest -q tests/unit/test_requery_comparison.py` | `1 passed in 2.11s` |
| 专项 + 文档契约 | `uv run --offline --no-sync pytest -q tests/unit/test_requery_comparison.py tests/unit/test_demo_docs_contract.py` | `19 passed in 2.20s` |
| 相关回归（16 文件） | `uv run --offline --no-sync pytest -q` 上述 16 个比较/概览/记忆/演示测试 | `131 passed in 50.73s` |
| 非 live 全量首轮 | `uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1126 passed, 40 skipped, 5 deselected, 10 subtests passed in 186.82s`；失败为既有 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时 |
| 失败用例隔离 | 同上失败用例单独运行 | `1 passed in 1.00s` |
| 非 live 全量复跑 | 同上全量命令（最终代码状态） | `1127 passed, 40 skipped, 5 deselected, 10 subtests passed in 151.45s`（pass 1127 / skip 40 / fail 0 / deselected 5） |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描 | 修改/新增文件扫描 7 类模式 | 自查 `hits=0`（详见第 8 节） |

相关回归命令（16 文件）：

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_requery_comparison.py tests/unit/test_comparison_rehearsal.py \
  tests/unit/test_overview_failure_rehearsal.py tests/unit/test_memory_report_status.py \
  tests/unit/test_memory_sku_scope.py tests/unit/test_demo_docs_contract.py \
  tests/unit/test_memory_source_labels.py tests/unit/test_memory_trace_rehearsal.py \
  tests/unit/test_workbench_overview_scope.py tests/unit/test_workbench_memory.py \
  tests/unit/test_memory_locate_window.py tests/unit/test_memory_locate_timing.py \
  tests/unit/test_memory_rehearsal.py tests/unit/test_workbench_api.py \
  tests/unit/test_workbench_scenarios.py tests/unit/test_demo_rehearsal.py
```

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。非 live 首轮命中的 CourseRAG 流式 AppTest 超时与 EA-040/043/044/045/046/046F/047F/064/065/066/070F/075F/076F/077/078/080/081/082 记录一致，隔离与完整复跑均通过，本轮未修改无关用例。

## 5. 问题与风险

- 本卡只新增专项测试、演示文档、契约与交接，未改产品代码；未发现需单报的新产品缺陷。
- 本演练为断网合成 AppTest/进程内路由；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性、性能或真实浏览器体验。
- 记忆卡正文会保留第三轮库存摘要，页面整页文本同时包含历史面板与当前报告；审查时应按当前章节/证据 JSON 区分“当前依据”，不要用整页文本判断库存依据是否清除。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout；runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_requery_comparison.py` 的三轮提交与记忆回查断言；再看 `ui.py` 的 `show_sales_comparison`、`_sales_record_from_run`、`show_memory` 与 `_consume_memory_locate_intent`；最后对照演示文档新增章节与契约用例。
2. 复现顺序：先运行卡面专项，再运行 16 文件相关回归，最后运行非 live 全量并分列 pass/skip/fail；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑，再完整复跑。
3. 适合用户亲自做的小改动：把第二轮超时改为 `inventory_unavailable`，确认部分报告仍拒算且第三轮恢复后可比较；把第三轮商品改为 B200，确认比较差额仍只按销售口径、不归因于商品；在第二轮回查后手动切换比较记录，确认旧差额与库存依据始终清除。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 三轮回查演练、记忆定位与当前依据分离断言、只读与执行增量断言、演示文档与契约、专项/相关/非 live 回归、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-083-requery-comparison`
- 基线提交：`4260d88a`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`4260d88a` ← `cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae` ← `15f687d7`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_requery_comparison.py`、`docs/handoff/EA-083-requery-comparison.md`
- 敏感模式扫描：修改/新增文件全文 7 类模式均 0 命中
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器布局、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
