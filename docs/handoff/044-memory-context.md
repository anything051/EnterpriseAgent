# EA-044 记忆上下文真实路径交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-044-memory-context`
基准：`00c06dc`（完整 40 位 SHA 与父链见最终回执；父链短 SHA：`00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：仅新增专项测试 `tests/unit/test_memory_context_path.py` 与本交接文档；未修改 `src/`、依赖、锁文件、迁移、配置或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测试实现、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写测试或逐卡复核。

## 1. 本阶段实际实现

- 新增 `tests/unit/test_memory_context_path.py`（4 个用例）：复用 EA-043 的进程内真实路由与 AppTest 重定向，使用真实 `create_enterprise_app`、Bearer 鉴权、线程所有权校验、`MemoryService`（临时 SQLite 文件）、`SessionService` 与 LangGraph 真实图；合成替身仅限外部依赖（`RecordingPlanner`、`SyntheticTools`、`_FakeRedisFactory`、`InMemorySessionStore`）。
- 用例一（主路径）：固定分析员身份、线程、合成追问与提交前快照；通过真实 `POST /agent/memories/sessions` 与 `PUT /agent/threads/{thread}/runs/{run}` 构造当前线程工作项、同身份其他线程情景、活跃语义正例、过期语义、被替代语义、无关项与异身份记录；透传式观察真实 `MemoryService.context` 与 `SessionService._memory_context`，逐条比对提交前 `GET /agent/memories?include_inactive=true` 快照、实际 `_memory_context` 选中项与两次规划器（`data_agent`、`knowledge_agent`）收到的 `HumanMessage.memory_context`；另核 `thread_history`，与 `memory_context` 分开计数。
- 用例二（超限）：12 条同分相关情景记忆触发超限，验证 `limit=8` 且按时间倒序取最新 8 条。
- 用例三（无命中）：无匹配查询验证 `memory_context=[]`，但 `thread_history` 仍保留当前线程历史。
- 用例四（重绘与历史回看）：Streamlit AppTest 真实 UI 路径，验证首轮空上下文、追问注入上下文；连续两次重绘与切换历史运行均不新增规划器调用或 PUT。
- 未完成/待验证：真实浏览器、真实网络/模型/数据库/库存服务、live 用例、runner 推送后的同版双 job、候选提交 SHA 与初审/终审流程。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_context_path.py
   ```

   环境说明：`langgraph` 属 `agent` 可选依赖；本机先离线安装 agent extra 后运行，未安装时相关用例按既有约定 skip。

2. 调用链：
   - `WorkbenchHarness.build_app()` → `create_enterprise_app(...)`，注入真实 `SQLiteMemoryStore(tmp_path/...)`、`InMemorySessionStore`（含真实 LangGraph `InMemorySaver` 检查点）、`RecordingPlanner`、`SyntheticTools`。
   - 提交追问：`PUT /agent/threads/{thread}/runs/{run}` → `SessionService.start` → `CoordinatedRun` 真实图 → `SessionService._memory_context` → `MemoryService.context(owner, question, thread_id=..., working=store.memory(...), limit=8)` → `select_relevant_memories` 真实筛选 → 初始 state。
   - 规划器：`supervisor` → `data_agent`/`knowledge_agent` → `CoordinatedRun.plan` 构造 `HumanMessage` JSON（含 `scope`、`question`、`completed_tools`、`thread_history`、`memory_context`）→ `RecordingPlanner` 记录每次载荷。
   - 完成后：`save_report` → `MemoryService.record_session` 记录本轮情景（及可抽取语义）；测试另取提交后快照确认本轮新记录未进入本轮上下文。
3. 关键文件/函数：`tests/unit/test_memory_context_path.py`（`RecordingPlanner`、`_spy_memory_selection`、4 个 `test_*`）；只读产品文件 `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py`、`src/enterprise_rag/apps/enterprise_agent/memory/service.py`、`src/enterprise_rag/apps/enterprise_agent/api.py`。

## 3. 技术决策

- **复用 043 进程内路由 vs 另建测试服务**：复用 `tests/unit/test_workbench_api.py` 的 `WorkbenchHarness`、`InMemorySessionStore`、`SyntheticTools`、`_FakeRedisFactory` 与 AppTest 重定向，保留真实 FastAPI 路由/鉴权/序列化与真实 `SessionService`/图；替代方案是预置 HTTP 响应或直接调用 `MemoryService`，会绕过本次要验的路由与状态传递，未采用。AI 提议，任务卡确认范围。
- **真实筛选 vs 预置选择**：不 mock `select_relevant_memories`，只对 `MemoryService.context` 与 `SessionService._memory_context` 做透传式观察（调用原实现后记录返回值与参数），确保选中结果来自真实数据源与真实筛选。AI 提议，符合任务卡红线。
- **临时 SQLite 文件 vs 内存库**：用 `tmp_path` 下临时 SQLite 文件，贴近真实持久化与线程使用方式，测试结束关闭。AI 提议。
- **超限排序验证**：构造 12 条同分情景记忆并固定 `occurred_at`，利用既有排序规则（分数、层级、时间倒序）验证 `limit=8` 取最新 8 条，避免依赖随机 ID 排序。AI 提议。
- **脱敏对照**：文档只记录层级、数量、分数、来源类别与排除结果，不落合成查询原文、令牌、owner 摘要、记忆/运行内部 ID。AI 执行，任务卡要求。

## 4. 运行与测试

环境：macOS ARM64，Python 3.11.15，`UV_CACHE_DIR=/tmp/uv-cache`，断网；`uv run --offline --extra agent` 已安装 `langgraph`。未配置测试数据库、真实模型或外部服务。

1. 专项：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_context_path.py
   ....                                                                     [100%]
   4 passed in 0.91s
   ```

2. 相关回归（043 工作台、tiered_memory、工作台记忆、记忆 API 隐私/生命周期/共享来源、工作台场景）：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_api.py tests/unit/test_tiered_memory.py tests/unit/test_workbench_memory.py tests/unit/test_memory_api_privacy.py tests/unit/test_memory_owner_lifecycle.py tests/unit/test_memory_shared_source.py tests/unit/test_workbench_scenarios.py
   .............................................                            [100%]
   45 passed in 5.92s
   ```

3. 非 live 全量第一次：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q -m "not live"
   FAILED tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal
   1 failed, 647 passed, 40 skipped, 5 deselected, 10 subtests passed in 52.49s
   ```

   失败为既有 CourseRAG AppTest 15 秒超时（043/042 已记录偶发，与本卡改动无关，未修改无关用例）。单独复跑：`1 passed in 0.87s`。

4. 非 live 全量第二次：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q -m "not live"
   648 passed, 40 skipped, 5 deselected, 10 subtests passed in 24.56s
   ```

   pass / skip / fail：648 / 40 / 0；deselected 5 为 live 标记。

5. 关键实测断言（来源：`tests/unit/test_memory_context_path.py`）：
   - 主场景：固定身份/线程/追问；提交前快照含工作 1、情景 8、语义 5（其中 2 条失效）；真实 `_memory_context` 与两次规划器载荷完全一致，共选中 6 条，`limit=8`；分数降序为 0.8313、0.6459、0.3722、0.3402、0.3043、0.2901；层级顺序为 working、episodic、semantic、semantic、semantic、episodic。
   - 逐条来源：工作项来自当前线程已完成运行；情景来自同身份其他线程；活跃语义来自同身份其他线程；替代后语义来自较新运行；每条选中项与提交前可列出快照的 tier/content/source/source_session/thread_id/run_id/fact_key/kind/active/supersedes/superseded_by/invalidation_reason 一致。
   - 排除项：当前线程情景、过期语义及其来源情景摘要、被替代语义及其来源情景摘要、无关情景、异身份情景与语义均未选中；异身份双向快照互不包含。
   - `thread_history`：两次规划器载荷均仅含 1 条当前线程已完成运行，与 6 条 `memory_context` 分开校验、未合并计数；提交后新增的本轮记录未进入本轮上下文。
   - 超限：12 条同分相关情景记忆 → 选中 8 条，恰为最新 8 条（时间倒序），分数均为 0.8018，`limit=8`。
   - 无命中：`memory_context=[]`，两次规划器载荷均为空，但 `thread_history` 仍为 1 条。
   - UI 重绘/历史回看：首轮 `memory_context=[]`，追问两次规划器载荷均含工作项与其他线程情景；连续两次重绘与切换历史运行后，规划器调用数、PUT 数与运行数均不变。
6. 敏感模式自查：对完整 diff 运行等价扫描（常见密钥前缀、连字符后 16 位以上 slug、代码托管令牌前缀、云访问密钥前缀、私钥 PEM 头、UUID、32 位以上连续十六进制），结果 **0 命中**；扫描命令未写入仓库文件。
7. `git diff --check`：无输出（通过）。
8. 干净推送/同版双 job：待 runner 扫描后自动提交推送；同版双 job CI 需推送后核实，当前**未核实**。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化、真实 `MemoryService` 筛选、真实 `SessionService` 与 LangGraph 图；未验证真实浏览器、网络、模型、PostgreSQL、Redis、库存服务或线上环境。
- 本卡未发现记忆上下文契约偏差；同一当前线程工作运行会同时出现在 `thread_history`（原始最近运行）与 `memory_context`（working 层筛选结果）中，属既有设计，测试分别计数、不混算。
- `langgraph` 属 `agent` 可选依赖；若运行环境未安装该 extra，相关用例按既有约定 skip，不代表通过。runner 环境需确保已装 agent extra。
- 非 live 全量首次出现既有 CourseRAG AppTest 偶发超时，单独复跑与第二次全量均通过；未修改无关用例。
- 未验证真实模型是否“采纳”注入的记忆；本卡只验证数据源 → 筛选 → 规划器载荷的注入路径，不把“传入”表述为“采纳”。
- 同版双 job、候选提交 SHA、初审/终审结果需 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_memory_context_path.py` 的 `RecordingPlanner` → `_spy_memory_selection` → 4 个用例；对照 `agents/sessions.py` 的 `_memory_context` 与 `CoordinatedRun.plan`、`memory/service.py` 的 `context`/`select_relevant_memories`。
2. 复现：先跑专项与相关回归，再跑 `pytest -q -m "not live"`；确认 40 个 skip 来自未配置测试数据库，5 个 deselected 为 live。
3. 适合用户亲自做的小改动：在超限用例中混入不同层级同分项验证层级排序；增加同线程第三轮验证工作项截断为最近 3 条；在具备真实模型时把 `RecordingPlanner` 换成真实 planner 做注入对照（不改变筛选断言）。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `tests/unit/test_memory_context_path.py`、本交接文档、专项/相关回归/非 live 全量、敏感模式扫描与 `git diff --check` | 本文件、测试输出与仓库 diff |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改产品、禁止合并/推送等红线；未记录用户亲自编写测试、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境做浏览器/网络/模型对照；扩展层级排序与第三轮场景 | 待办 |

## 8. 回执信息

- 基准短 SHA：`00c06dc`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_memory_context_path.py`；新增 `docs/handoff/044-memory-context.md`；未修改产品代码
- 未验证边界：真实浏览器/网络/模型/数据库/库存服务、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
