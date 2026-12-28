# EA-065 销售拆分连贯演练（华东两项均变化）交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-065-breakdown-rehearsal`
基准：`fae462cf`（EA-064F 合并后；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce`
范围：仅新增专项演练测试、更新 `docs/enterprise_agent_demo.md` 与其文档契约测试、新增本交接；未修改产品代码、种子、迁移、依赖、锁文件、历史归档或 README。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成华东拆分演练测试、演示步骤与常见追问、文档契约同步、回归、非 live 全量、扫描与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **新增同线程华东拆分连贯演练**：`tests/unit/test_breakdown_rehearsal.py` 复用 EA-048/EA-052 的 `ComparisonHarness`（`DemoHarness` 子类）与真实 AppTest、进程内 FastAPI 路由、Bearer 认证、线程归属、会话存储和 LangGraph 工作流；工具替身只从 `migrations/enterprise_agent/005_business_snapshot.sql` 只读解析并计算 2026-06-01/2026-06-02 华东（及华南）汇总，不预置报告、不直接调用 `_sales_comparison`/`_sales_breakdown` 代替界面联动。
- **界面同线程提交与证据核对**：通过界面在同一线程依次提交 2026-06-01 华东、2026-06-02 华东、2026-06-01 华南三条销售汇总；读取 `GET /agent/threads/{thread_id}/runs` 核对华东两条报告的 SQL 证据（`snapshot=qh-2026-06-v1`、`query_id=daily_sales_v1`、日期/地区参数、`order_count/units/revenue_cents`、`content_hash` 与 `SalesData` 摘要一致）、审计（`sales_summary` 成功且 `evidence_id` 对应）、章节（第 1 节「销售汇总」文本与 `evidence_id`）及 `missing_tools` 为空。
- **正反向比较与精确拆分**：当前记录为 2026-06-02 华东、显式选择 2026-06-01 华东时，显示 1450 元/2 笔 → 600 元/1 笔、均值 725→600、笔数项 -¥725.00、每单金额项 -¥125.00、总计 -¥850.00、无尾差；切到 2026-06-01 华东再显式选择 2026-06-02 华东，仍按后日减前日得到同一差额与分项。断言固定先变笔数、再变每单金额、按订单不按客户或 SKU、仅为算术拆分不推断因果、不是模型自行归因，且不出现“模型自行归因”。
- **切换清除、只读与跨区拒算**：新提交后比较选择清空且不显示旧差额/拆分；切换“会话记录”后旧拆分（平均每单金额、笔数项、每单金额项）清除；显式比较华东与华南（两个方向）均显示“不出差额（地区不同（…），只能比较同地区）”；比较、定位对应章节/调用、切换身份前后 `_work_snapshot` 不变（PUT、resume、planner、tools、attempts、runs 均不增加），不调用 `/agent/tasks`、不读取/写入记忆；切换为制度查阅令牌后看不到原会话、报告、比较区与销售数据，切回分析员后恢复。
- **演示文档与常见追问**：在 `docs/enterprise_agent_demo.md` 新增“可选加演：同线程销售变化算术拆分（华东）”，给出 5 步可复现操作、预期结果与“常见追问”，讲清固定替换顺序、按订单口径、非因果、零笔边界（不拆分、不补零）、尾差归属，以及“不是模型自行归因”；并在“断网合成验证”说明中补充新专项测试文件。
- **文档契约同步**：在 `tests/unit/test_demo_docs_contract.py` 新增 `test_demo_optional_sales_breakdown_encore_locks_east_numbers_and_boundaries`，锁定演示段落、预期数字、边界与 UI 实际文案；并在离线验证契约中断言文档提及 `tests/unit/test_breakdown_rehearsal.py`。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项（沙盒需指定可写缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_breakdown_rehearsal.py
   ```

2. 文档契约 + 新专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_docs_contract.py tests/unit/test_breakdown_rehearsal.py
   ```

3. 演示、比较、拆分与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_breakdown_rehearsal.py tests/unit/test_demo_docs_contract.py \
     tests/unit/test_demo_rehearsal.py tests/unit/test_comparison_rehearsal.py \
     tests/unit/test_sales_comparison.py tests/unit/test_sales_breakdown.py \
     tests/unit/test_comparison_status.py tests/unit/test_comparison_timing.py \
     tests/unit/test_evidence_digest.py tests/unit/test_workbench_api.py \
     tests/unit/test_workbench_evidence.py tests/unit/test_workbench_memory.py \
     tests/unit/test_workbench_reconcile.py tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_trace.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs` → `show_sales_comparison` → `_sales_comparison`（双侧严格校验、早晚日排序、原差额）→ `_sales_breakdown`（精确分数、笔数项半分远离零舍入、尾差归入每单金额项）→ 工作台展示；演练测试只驱动界面按钮与真实路由，不绕过 UI 调用拆分函数。工具替身 `ComparisonTools`/`DemoTools` 从 005 种子计算 `sales_summary`，`DemoPlanner` 只生成工具调用，`ComparisonHarness` 提供进程内 API 与 Redis 替身。

## 3. 技术决策

- **复用 EA-048/EA-052 的 `ComparisonHarness`**：不另造一套 API/UI 替身，直接沿用已有的真实 AppTest、进程内 FastAPI 路由、线程归属与 LangGraph 工作流；工具替身继续从 005 固定种子计算全部四个日期/地区组合，保证华东两日数据可追溯。替代方案是手写 FakeWorkbenchAPI，但那样不经过真实路由与工作流，无法满足卡面“真实路由、线程归属和工作流”的要求。
- **演练只通过界面提交，不直接调用拆分函数**：测试用 `_submit` 选择任务类型、日期、地区、填写问题并点击“生成报告”，再从返回运行中读取证据、审计和章节；拆分断言全部落在 AppTest 渲染文本与报告 JSON 上。替代方案是直接构造报告字典，但会绕过联动，卡面明确禁止。
- **跨区拒算用第三条华南运行**：华东两日各提交一次后，为验证“保留跨区拒算”，在同一线程再提交一次 2026-06-01 华南销售汇总，分别以华南/华东为当前记录核对两个方向的拒绝文案；不新增产品逻辑。
- **零笔边界沿用现有产品规则与测试**：工作台在任一日订单笔数为零时不拆分、不补零；本次未改产品，新增文档 FAQ 与契约断言说明边界，既有 `tests/unit/test_sales_breakdown.py` 的零笔 AppTest 用例继续作为回归证据。
- **文档只加可选加演，不改三分钟主流程**：新段落明确“不改变三分钟演示与同线程销售比较的既有步骤”，避免演示预算和 README 契约漂移；README 不在本卡允许改动范围内，因此未改 README，离线命令块保持与 README 一致，新测试文件仅在演示文档正文中说明。
- 决策归属：以上均为 AI 按任务卡与既有代码结构作出的工程决定；任务卡方向、范围与红线由团队/用户确认。

## 4. 运行与测试

环境：macOS（Asia/Shanghai）、`uv 0.11.10`、项目 Python 3.11.15（由 `uv` 管理）、离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未启动 PostgreSQL、Redis、Ollama、库存服务或网络。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 环境同步 | `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --locked --extra agent` | 通过，使用本地缓存，无网络 |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_breakdown_rehearsal.py` | 1 passed，0 failed，1.86s |
| 文档契约 + 新专项 | 同环境 `pytest -q tests/unit/test_demo_docs_contract.py tests/unit/test_breakdown_rehearsal.py` | 13 passed，0 failed，2.00s |
| 演示/比较/拆分/工作台回归 | 见第 2 节命令 | 267 passed，0 failed，67.90s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，973 passed，40 skipped，5 deselected，10 subtests passed，119.60s；失败为未改动的 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.94s |
| 非 live 全量复跑 | 同首次命令 | 974 passed，40 skipped，0 failed，5 deselected，10 subtests passed，84.69s |
| 语法编译 | `python -m compileall -q tests/unit/test_breakdown_rehearsal.py tests/unit/test_demo_docs_contract.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 7 类模式，覆盖本卡改动/新增文件全文与相对基准累计新增行 | 见第 8 节 |

说明：非 live 首轮失败与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。新演练为断网合成 AppTest，不代表真实模型、数据库、库存服务或浏览器验收。

### 关键断言

- 华东种子汇总：2026-06-01 为 2 笔、12 件、145000 分；2026-06-02 为 1 笔、4 件、60000 分；金额差额 -85000 分（-¥850.00）。
- 拆分文本：均值 725.00→600.00，笔数项 -¥725.00，每单金额项 -¥125.00，分项核对 -¥725.00 + (-¥125.00) = -¥850.00，无尾差。
- 两条华东报告：各 1 条 SQL 证据、`daily_sales_v1`、日期/地区参数与 `SalesData` 摘要一致、`sales_summary` 审计成功、章节「销售汇总」唯一绑定。
- 正反向选择：当前 0602 选 0601，与当前 0601 选 0602，均按后日减前日；切换运行后旧拆分清除。
- 跨区拒算：华南/华东两个方向均“不出差额”，不显示差额与拆分。
- 只读边界：比较、定位对应章节/调用、切换身份前后 `puts=3, thread_posts=1, resumes=0, planner=3, tools=3, attempts=3, runs=3` 不变；无 `/agent/tasks`、无记忆读写。

## 5. 问题与风险

- 仅验证 Streamlit AppTest 合成路径与固定 005 种子；真实 PostgreSQL 聚合、真实模型输出、真实浏览器渲染与 live 服务未验证。
- 零笔边界由既有 `tests/unit/test_sales_breakdown.py` 与文档 FAQ 覆盖；本卡未修改产品拆分规则。
- 非 live 全量首轮的 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 为既有偶发失败（EA-064/064F 交接亦有同类记录），与本次改动无交集；复跑通过，但仍建议后续关注该用例稳定性。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审和固定 SHA 终审均待后续流程核实。
- 本卡未改 README；演示文档中的离线聚焦命令块保持与 README 一致，新专项测试文件在演示文档正文中说明。

## 6. 后续接手

1. 先读 `tests/unit/test_breakdown_rehearsal.py` 的 `_east_seed_aggregates`、`_assert_east_reports` 与主用例，再对照 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_sales_comparison`/`_sales_breakdown`/`show_sales_comparison`。
2. 复现顺序：先跑卡面专项，再跑文档契约 + 新专项，再跑演示/比较/拆分/工作台回归，最后跑非 live 全量；手工核对华东 1450→600 的 -725/-125/-850 与切换清除。
3. 适合用户亲自做的小改动：把新演练中的当前记录改为 2026-06-01 华东再观察反向选择；在真实浏览器中复核拆分文案、负数括号与常见追问；构造零笔销售记录确认保留原比较但不显示拆分。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增华东两项均变化的同线程 AppTest 演练测试；补齐两条 SQL 证据/摘要/审计/章节、正反向比较、-725/-125/-850 拆分、切换清除、跨区拒算与只读断言；新增演示步骤与常见追问；同步文档契约；执行卡面测试、13 项文档契约+专项、267 项回归、非 live 全量首轮与复跑、编译、空白检查与敏感扫描；编写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现华东拆分与反向选择、核对真实浏览器展示与零笔边界，并决定是否补充真实环境验收 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-065-breakdown-rehearsal`
- 基准提交：`fae462cf`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_breakdown_rehearsal.py`、`docs/handoff/EA-065-breakdown-rehearsal.md`；修改 `docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`
- 敏感模式扫描：7 类模式（`sk-`/`sk_` 前缀、连字符后 16 位以上字母数字 slug、`ghp_` 后 20 位以上、`AKIA` 后 16 位、PEM 私钥头标记、UUID、32 位以上长十六进制）：本卡改动/新增 4 个文件全文 `files_scanned=4 lines_scanned=1154 hits=0`；相对基准累计新增行 `lines_scanned=592 hits=0`；父链最近 20 个非合并提交新增行 `lines_scanned=14003 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
