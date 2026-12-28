# EA-066 记忆演示连贯演练交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-066-memory-rehearsal`
基准：`cddfcdfe`（已核对 `origin/main` 一致；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41`
范围：仅新增记忆连贯演练测试、更新演示文档与文档契约测试、同步 README 的 EnterpriseAgent 离线命令、新增本交接；未修改产品代码、种子、迁移、依赖、锁文件或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成记忆演练测试、演示步骤与边界、文档契约同步、回归、非 live 全量、扫描与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **新增同线程记忆连贯演练**：`tests/unit/test_memory_rehearsal.py` 复用 EA-048 的 `DemoHarness`、真实 AppTest、进程内 FastAPI 路由、Bearer 认证、线程归属、会话存储、隔离 SQLite 记忆存储与 LangGraph 工作流；不预置报告或记忆载荷，不直接调用内部记忆选择函数代替界面联动。
- **第二轮提交前无需界面加载**：通过界面在同一线程先提交 2026-06-01 华东销售汇总，再提交 2026-06-02 华南业务概览（C300 与盘点差异制度）；两轮提交前均未点击“加载记忆”，界面 `http_log` 中无 `/agent/memories` 或 `/agent/memories/context` 请求。
- **规划器载荷核对**：复用 `DemoPlanner.payloads` 记录三轮规划调用（首轮 1 次；次轮 data_agent 与 knowledge_agent 各 1 次）。用提交时公共只读路由 `/agent/memories` 与 `/agent/memories/context` 按真实问题取快照，核对次轮两处 `memory_context` 均与快照一致，且与 `thread_history`（仅含首轮同线程任务概要）分列；真实空结果允许并解释。
- **显式列表与固定题预览**：次轮完成后点击“加载记忆”一次，核对列表顺序与可见序号（本次运行工作记忆 2 条、情景记忆 2 条、语义记忆 0 条）；再点击“预览示例问题的记忆召回”一次，核对请求固定 `query`、当前 `thread_id`、`limit=8`，并按实际响应计算“第 N 条 · 层级 · 对应已加载列表第 M 条 / 未关联”，不假设预览与列表相同（本次预览实际返回 1 条工作记忆，对应已加载列表第 2 条）。
- **来源跳转、刷新与身份切换**：点击“定位来源运行”定位回首轮报告，预览保持；点击“刷新记忆”重新 GET 列表并清除旧预览；切换制度查阅令牌再切回分析员令牌，已加载列表与预览均清除，切回后需重新点击“加载记忆”，期间无自动记忆 GET。
- **只读边界**：预览、定位来源运行、刷新与身份切换前后 `_work_snapshot` 不变（`puts=2, thread_posts=1, resumes=0, planner=3, tools=4, attempts=4, runs=2`），无 `/agent/tasks`、无 `/agent/memories/sessions` 写入，记忆列表内容不变。
- **演示文档与边界**：`docs/enterprise_agent_demo.md` 新增“可选加演：记忆显式列表、固定题预览与规划器上下文”，将记忆读取改为“三条读取路径必须区分”（普通加载与刷新、固定题预览 GET、服务端任务读取），明确预览不证明本次/历史任务实际载荷或模型采纳、`memory_context` 可与 `thread_history` 分列且允许真实为空；同步 065 问答“模型只负责触发工具调用”为 `DemoPlanner` 替身、跨区提示按“当前 / 另一条”顺序；离线聚焦命令补入 052/065 与本专项。
- **文档契约同步**：`tests/unit/test_demo_docs_contract.py` 新增记忆加演与三条读取路径契约测试，补充跨区顺序与 `DemoPlanner` 口径断言，并更新 README/demo 离线命令清单；不重复已有单点测试。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项（沙盒需指定可写缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_rehearsal.py
   ```

2. 文档契约 + 新专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_docs_contract.py tests/unit/test_memory_rehearsal.py
   ```

3. 演示、记忆与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_rehearsal.py tests/unit/test_demo_docs_contract.py \
     tests/unit/test_demo_rehearsal.py tests/unit/test_comparison_rehearsal.py \
     tests/unit/test_breakdown_rehearsal.py tests/unit/test_memory_api_privacy.py \
     tests/unit/test_memory_backup_restore.py tests/unit/test_memory_context_path.py \
     tests/unit/test_memory_delete_replay.py tests/unit/test_memory_owner_lifecycle.py \
     tests/unit/test_memory_reopen.py tests/unit/test_memory_shared_source.py \
     tests/unit/test_memory_write_contention.py tests/unit/test_memory_write_recovery.py \
     tests/unit/test_tiered_memory.py tests/unit/test_workbench_api.py \
     tests/unit/test_workbench_evidence.py tests/unit/test_workbench_memory.py \
     tests/unit/test_workbench_reconcile.py tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_trace.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`AppTest.from_file(ui.py)` → `main` → 表单提交 `PUT /agent/threads/{thread}/runs/{run}` → `SessionService._run` → `_memory_context` → `MemoryService.context` → 规划器载荷 `memory_context`（同时保留 `thread_history`）；显式列表 `加载记忆` → `_load_memory` → `GET /agent/memories` → `show_memory`；固定题预览 → `_load_memory_preview` → `GET /agent/memories/context`（固定 `MEMORY_PREVIEW_QUERY`、`limit=8`）→ `_memory_preview_rows` → `_show_memory_preview`；定位来源运行复用 `MEMORY_PENDING_RUN_KEY`，刷新复用 `_load_memory`，身份切换复用 `_clear_identity_state`。

## 3. 技术决策

- **复用 `DemoHarness` 并捕获真实响应体**：在既有真实 AppTest/进程内路由上仅增加 `MemoryRehearsalHarness.redirect` 包装，记录 `/agent/memories` 与 `/agent/memories/context` 的实际响应，用于按响应核对预览顺序与可见序号。替代方案是手写 Fake API，但那会绕过真实路由、工作流与 SQLite 记忆存储，不符合卡面要求。
- **以提交时公共只读路由作为期望值**：次轮提交前直接调用 `/agent/memories` 与 `/agent/memories/context`（真实问题、当前线程、`limit=8`）取快照，再与 `DemoPlanner.payloads` 中的 `memory_context` 比对；不手填条目、不硬编码数量，并允许真实空结果。本次固定流程返回空列表，原因是两轮问题都未抽取 semantic 事实、当前线程 episodic 不进入 `context()`、唯一工作记忆候选相关度低于阈值；测试在空结果分支显式核对这三项前提。
- **预览序号按实际响应推导**：`_expected_preview_lines` 从已加载列表与预览响应的实际内容、层级、有效期、线程归属计算匹配位置，并断言 `preview_ids != loaded_ids`，避免把“预览等于列表”写成假设；本次实测预览返回 1 条工作记忆（次轮），渲染为“第 1 条 · 工作记忆 · 对应已加载列表第 2 条”。
- **只读断言落在快照与记忆存储**：预览、定位、刷新、身份切换前后比较 `_work_snapshot`、`/agent/memories` 内容与请求方法，确认无新执行、写入或模型调用。
- **文档保留可选加演、不改三分钟主流程**：新增可选段落，明确“不改变三分钟演示及其余加演的既有步骤”；将记忆读取改为三条路径分别说明；065 问答把“模型只负责触发工具调用”限定为 `DemoPlanner` 替身；跨区提示明确按“当前 / 另一条”顺序。
- **同步 README 离线命令**：文档契约测试要求 README 与演示文档的聚焦离线命令一致；为满足卡面“离线演练命令补入 052/065 及本次专项”，同时更新 README 的 EnterpriseAgent 演示小节、演示文档与契约测试。README 其他内容未改。
- 决策归属：以上均为 AI 按任务卡与既有代码结构作出的工程决定；任务卡方向、范围与红线由团队/用户确认。

## 4. 运行与测试

环境：macOS（Asia/Shanghai）、`uv 0.11.10`、项目 Python 3.11.15（由 `uv` 管理）、离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未启动 PostgreSQL、Redis、Ollama、库存服务或网络。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 环境同步 | `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --locked --extra agent` | 通过，使用本地缓存，无网络 |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_rehearsal.py` | 1 passed，0 failed，1.37s |
| 文档契约 + 新专项 | 同环境 `pytest -q tests/unit/test_demo_docs_contract.py tests/unit/test_memory_rehearsal.py` | 14 passed，0 failed，1.39s |
| 演示/记忆/工作台回归 | 见第 2 节命令 | 196 passed，0 failed，51.64s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，975 passed，40 skipped，5 deselected，10 subtests passed，114.43s；失败为未改动的 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.82s |
| 非 live 全量复跑 | 同首次命令 | 976 passed，40 skipped，0 failed，5 deselected，10 subtests passed，85.60s |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感形态扫描 | 扫描最终 diff 新增行与新增文件 | 7 类模式（`sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制）：新增行/新增文件 `hits=0`；修改文件全文另见下方说明 |

### 关键断言

- 同线程两轮：首轮 2026-06-01 华东销售汇总（2 笔、12 件、¥1,450.00）；次轮 2026-06-02 华南业务概览（销售 + C300 库存 + 盘点差异制度）；两轮提交前无界面记忆 GET。
- 规划器载荷：`DemoPlanner.payloads` 共 3 条（首轮 1 条；次轮 data_agent 与 knowledge_agent 各 1 条）；首轮 `memory_context=[]`、`thread_history=[]`；次轮两处 `memory_context` 均等于提交时公共路由结果，`thread_history` 仅含首轮运行且与 `memory_context` 结构分列。
- 真实空结果：本次次轮 `memory_context=[]`；空分支核对无 semantic 事实、情景记忆均属当前线程、工作记忆仅 1 条。
- 列表：加载后工作记忆 2 条、情景记忆 2 条、语义记忆 0 条；可见序号顺序为工作记忆 1/2、情景记忆 1/2。
- 预览：固定题 GET 仅 1 次（`query=MEMORY_PREVIEW_QUERY`、当前 `thread_id`、`limit=8`）；本次返回 1 条工作记忆（次轮），显示“第 1 条 · 工作记忆 · 对应已加载列表第 2 条”；预览与列表不假设相等。
- 只读：预览、定位、刷新、身份切换前后 `puts=2, thread_posts=1, resumes=0, planner=3, tools=4, attempts=4, runs=2` 不变；无 `/agent/tasks`、无记忆写入。
- 清理：定位来源运行跳回首轮并保留预览；刷新后旧预览清除、列表 GET 增加一次；切换制度查阅令牌与切回分析员后均显示“尚未读取”，预览按钮消失，切回后需重新加载；切换期间无非 GET 请求。

### 扫描说明

- 最终 diff 新增行与新增文件：7 类模式 0 命中。
- 修改文件全文扫描：`README.md` 既有模型下载地址含 1 处 40 位十六进制 Hugging Face 模型 revision（本卡未改动该行，不是密钥）；本卡新增/修改行仍为 0 命中。
- 40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。新演练为断网合成 AppTest，不代表真实模型、数据库、库存服务或浏览器验收。

## 5. 问题与风险

- 本卡只改测试、文档、契约与交接，未改产品代码或种子；未发现需单报的产品缺陷。
- 卡面原命令在本机沙盒因默认 uv 缓存不可写而未直接进入测试；使用已准备缓存 `UV_CACHE_DIR=/tmp/uv-cache-full` 后通过。runner 需在已准备缓存环境中执行卡面命令。
- 非 live 全量首次出现既有 CourseRAG AppTest 偶发超时（与 EA-040/043/044/045/046/046F/047F/064/065 记录一致），单跑与最终全量复跑均通过；本轮未修改无关用例。
- 本次固定流程的次轮 `memory_context` 为空是真实结果，不补造非空；若后续调整问题或记忆抽取规则，测试会按公共路由结果重新核对，而不是硬编码数量。
- README 的既有 Hugging Face 模型 revision 会被“长十六进制”全文扫描命中，但不在本卡新增行内，也不是凭据；已在扫描说明中单列。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout。
- runner 推送后的同版双 job、候选提交 SHA、初审与固定 SHA 终审尚未发生。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_memory_rehearsal.py` 的 `MemoryRehearsalHarness` → 主用例的两轮提交与 `DemoPlanner.payloads` 核对 → 列表/预览/清理断言；再对照 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_load_memory`、`_load_memory_preview`、`_memory_preview_rows`、`show_memory` 与 `agents/sessions.py` 的 `_memory_context`；最后看演示文档的“可选加演：记忆显式列表、固定题预览与规划器上下文”和契约测试。
2. 复现：先在已准备缓存下跑卡面专项，再跑文档契约 + 新专项，再跑第 2 节 22 文件回归，最后跑非 live 全量并分列通过、跳过、失败。
3. 适合用户亲自做的小改动：把次轮问题改为显式“记住……”确认 `memory_context` 非空并仍与 `thread_history` 分列；把预览返回内容改成另一条或空列表，确认界面按实际响应显示“未关联”或“本次示例问题未召回记忆。”；在真实浏览器复核刷新与身份切换后的记忆区状态。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增同线程记忆连贯演练测试；核对提交前无需界面加载、规划器 `memory_context` 与 `thread_history`、真实空结果、显式列表与固定题预览顺序/可见序号、来源跳转/刷新/身份切换清理与只读边界；更新演示文档三条读取路径、可选加演、065 口径、跨区顺序与离线命令；同步文档契约；执行专项/回归/非 live 全量、空白检查与敏感扫描；编写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并验证非空/空预览与真实浏览器；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-066-memory-rehearsal`
- 基准提交：`cddfcdfe`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_rehearsal.py`、`docs/handoff/EA-066-memory-rehearsal.md`
- 敏感模式扫描：最终 diff 新增行与新增文件 7 类模式 `hits=0`；修改文件全文在 README 既有模型 revision 处有 1 处非密钥长十六进制（未改动行）
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
