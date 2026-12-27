# EA-043 工作台真实路由端到端交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-043-workbench-api`
基准：`9267c65`（完整 40 位 SHA 与父链见最终回执；父链短 SHA：`9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：仅新增专项测试 `tests/unit/test_workbench_api.py` 与本交接文档；未修改 `src/`、依赖、锁文件、迁移、配置、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测试实现、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写测试或逐卡复核。

## 1. 本阶段实际实现

- 新增 `tests/unit/test_workbench_api.py`：用 Streamlit `AppTest` 从真实 `src/enterprise_rag/apps/enterprise_agent/ui.py` 入口运行，UI 的 `httpx.Client.request` 仅做地址重定向到进程内 `fastapi.testclient.TestClient`；后端为真实 `create_enterprise_app`，覆盖真实路由、Bearer 鉴权、线程所有权校验、Pydantic 序列化与异常映射，不使用预置整段 HTTP 响应，不绕过鉴权。
- 合成替身仅限外部依赖与存储：`InMemorySessionStore`（含真实 LangGraph `InMemorySaver` 检查点，复刻线程/运行/所有权/尝试日志语义）、`SQLiteMemoryStore(":memory:")`、`SyntheticPlanner`（按真实 `HumanMessage` scope 生成工具调用并记录线程历史）、`SyntheticTools`（返回真实 `SQLEvidence`/`APIEvidence`/`PolicyEvidence` 模型并提供 `policy_source`）、`_FakeRedis`（固定窗口限流计数，断网）。
- 用例一 `test_apptest_real_routes_two_rounds_history_evidence_memory_and_rerun`：覆盖初始未登录态、分析员登录、同线程两轮提交（销售 → 综合）、同线程历史传入 planner、会话记录历史回看、工具调用 ↔ 报告章节双向定位、读取完整原文单元、显式点击加载记忆及工作/情景/语义三层展示、记忆来源运行定位、重绘无重复提交、请求与业务执行次数核对、字段脱敏。
- 用例二 `test_apptest_identity_switch_rejects_and_does_not_leak`：覆盖分析员报告展示后切换查阅员身份、旧结果不串页、查阅员仅可选仓库制度、跨身份线程读取/写入 404、无令牌 401、查阅员调用综合任务 `/agent/tasks` 被拒、查阅员独立线程运行、无效令牌清空旧结果、切回分析员只恢复本人历史。
- 未完成/待验证：真实浏览器渲染、真实网络、真实模型/数据库/库存服务、live 用例、runner 推送后的同版双 job CI、候选提交 SHA 与双审流程。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_api.py
   ```

2. 调用链：
   - `WorkbenchHarness.build_app()` 调 `create_enterprise_app(settings, _SyntheticRAG(), tools=..., planner=..., analyst_token=..., viewer_token=..., session_store=..., memory_store=...)`。
   - `AppTest.from_file(ui.py)` 执行工作台脚本；`ui.request()` 构造 `httpx.Client` 请求 `ENTERPRISE_AGENT_API_URL`，测试只把该地址重定向到 `TestClient(app)`，真实进入 FastAPI 路由。
   - 登录：`GET /agent/session` → `GET /agent/threads`（线程模式下）；未带/错误令牌由 `operator()` 返回 401。
   - 提交：UI 线程模式先 `POST /agent/threads`（如需）再 `PUT /agent/threads/{thread}/runs/{run}`；路由进入 `SessionService.start` → `CoordinatedRun` LangGraph 图（`supervisor`/`data_agent`/`knowledge_agent`/`execute`/`report_agent`）→ `save_report` → `MemoryService.record_session`。
   - 历史与证据：`GET /agent/threads/{thread}/runs` 返回 `SessionRun` 列表；UI 用 `evidence_links` 做工具调用与报告章节双向定位；原文按钮 `GET /agent/sources/{document_id}/{version_id}/{unit_id}` 走真实路由与 `business.policy_source`。
   - 记忆：只有点击“加载记忆”才发 `GET /agent/memories?include_inactive=true&thread_id=...`；来源定位通过 `MEMORY_PENDING_RUN_KEY` 切回对应 `run_id`。
   - 身份切换：新令牌触发 `GET /agent/session`，UI 清空旧身份状态；服务端按令牌派生的 owner 隔离线程，跨身份线程请求返回 404。
3. 关键文件/函数：`tests/unit/test_workbench_api.py`（`InMemorySessionStore`、`SyntheticPlanner`、`SyntheticTools`、`WorkbenchHarness`、两个 `test_apptest_*`）；产品文件只读使用 `src/enterprise_rag/apps/enterprise_agent/api.py` 与 `ui.py`。

## 3. 技术决策

- **进程内 TestClient 重定向 vs 预置响应**：任务卡要求真实路由/鉴权/序列化，选择只重定向 `httpx.Client.request` 的 URL 到 `TestClient(app)`，保留真实请求头、查询参数、JSON 编解码、状态码与异常处理；替代方案是像既有 EA-038~040 用例那样用 `ScenarioAPI` 返回预置响应，但会绕过本次要验证的真实 API 层，故不采用。
- **存储与外部服务替身边界**：会话存储用内存双实现 + 真实 `InMemorySaver`；记忆用真实 `SQLiteMemoryStore(":memory:")` 与真实 `MemoryService`；planner/tools 返回真实契约模型；Redis 仅替换为计数假实现以避免断网连接失败。替代方案是连接 PostgreSQL/Redis/真实模型，但卡面禁止外部服务与联网，且会引入环境依赖。
- **线程锁与所有权**：内存存储保留 owner/role 校验并抛出 `DocumentNotFound`，确保跨身份 404 与真实 `SessionStore` 行为一致；未实现真实 PostgreSQL advisory lock 的并发阻塞语义，因为本卡不验证并发恢复。
- **脱敏断言口径**：不只看 UI 文本，还先通过真实 API 响应确认 `execution_key`、`call_id`、`content_hash`、内部 `evidence_id`、记忆 `memory_id`/`source`/`source_session`/`fact_key` 以及带 query token 的 endpoint 确实存在于服务端响应中，再断言这些值不出现在工作台渲染文本与 JSON 中，避免“本来就没返回”的空断言。
- **决策归属**：范围、断网合成、禁改产品、验收项来自任务卡；重定向方式、替身边界、断言组织与用例拆分由 AI 提议并实现。

## 4. 运行与测试

环境：macOS arm64，CPython 3.11.15（uv 0.11.10），`UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent` 还原 `.venv`；全程断网，未连接真实模型、数据库、库存服务或外部网络。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_api.py` | `2 passed in 1.64s`（专项，最终复跑） |
| 相关回归：`pytest -q tests/unit/test_workbench_api.py tests/unit/test_workbench_evidence.py tests/unit/test_workbench_memory.py tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_trace.py tests/unit/test_e2_timing.py tests/unit/test_agent_evidence_binding.py tests/unit/test_memory_api_privacy.py` | `88 passed in 12.20s` |
| 首次非 live 全量：`pytest -q -m "not live"` | `1 failed, 643 passed, 40 skipped, 5 deselected, 10 subtests passed in 53.42s`；失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 上述失败单测复跑 | `1 passed in 0.87s` |
| 最终非 live 全量：`pytest -q -m "not live"` | `644 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 23.99s`；40 个 skip 均因未配置迁移后测试数据库，5 个 deselected 为显式 `live` 标记 |
| `git diff --check` | 通过，无空白错误 |
| 新增文件敏感模式自查（常见密钥前缀、连字符后长 slug、私钥 PEM 头、UUID、32 位以上十六进制） | 0 命中 |

### 关键实测断言（来源：`tests/unit/test_workbench_api.py`）

- 第一轮销售任务：1 次 `POST /agent/threads`、1 次 `PUT /agent/threads/{thread}/runs/{run}`、planner 1 次、工具 1 次（`sales_summary`），表单选择 `2026-06-02`/`华南` 真实进入 `sales_summary` 参数与报告章节。
- 第二轮综合任务：复用同一 `thread_id`（`POST /agent/threads` 仍为 1），新增 1 次 `PUT`、planner 2 次、工具 3 次（销售/库存/制度）；planner 收到的 `thread_history` 含第一轮 `run_id`；两轮累计 planner 3 次、工具 4 次、运行 2 条。
- 证据互定位与原文读取：章节→调用、调用→章节均切换状态；`GET /agent/sources/{document_id}/{version_id}/{unit_id}` 返回 200，`policy_source` 仅调用 1 次；这些交互不新增 `PUT`、planner 或工具执行。
- 显式记忆读取：点击前 0 次 `GET /agent/memories`；点击后恰好 1 次且查询参数为 `include_inactive=true` 与当前 `thread_id`；页面显示“工作记忆 2 条 · 情景记忆 2 条 · 语义记忆 1 条”；定位来源运行后切到对应历史 `run_id`，不新增记忆请求或 `PUT`。
- 重绘无重复提交：连续两次 `app.run()` 后 `PUT`、planner、工具、运行条数均不变，且无 `POST /agent/tasks`。
- 换身份：查阅员切换后无分析员报告/章节/调用链残留；跨身份 `GET`/`PUT` 线程路由为 404，无令牌为 401；查阅员调用 `/agent/tasks` 综合任务返回 `status=denied` 且无报告章节；无效令牌清空旧结果；切回分析员只恢复本人 1 个线程/1 条运行。
- 脱敏：API 响应确认存在 `execution_key`、`call_id`、`content_hash`、内部 `evidence_id`、记忆 `memory_id`/`source`/`source_session`/`fact_key` 以及带 query token 的 endpoint；这些值均未出现在渲染文本或 JSON；页面 JSON 仅含“查询/查询参数/业务数据/接口”白名单键。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化与真实 `SessionService`/`CoordinatedRun` 控制流；未验证真实浏览器、网络、模型、PostgreSQL、Redis、库存服务或线上环境。
- `InMemorySessionStore` 未实现真实 PostgreSQL advisory lock 的并发阻塞语义；本卡不覆盖并发恢复/争用场景。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发失败（与 EA-042 记录一致），单独复跑与第二次全量均通过；属于上游测试稳定性风险，本卡未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 候选提交 SHA、父链末端的自动提交与初审/终审结果需由 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_workbench_api.py` 的 `InMemorySessionStore` → `SyntheticPlanner`/`SyntheticTools` → `WorkbenchHarness.redirect` → 两个 `test_apptest_*`；对照 `src/enterprise_rag/apps/enterprise_agent/api.py` 与 `ui.py` 的实际路由/渲染逻辑。
2. 复现：先按第 4 节运行专项与相关回归，再运行 `pytest -q -m "not live"`；确认 40 个 skip 仅来自未配置测试数据库，5 个 deselected 为 live 标记。
3. 适合用户亲自做的小改动：在 `SyntheticTools` 中加入一次库存瞬态失败并验证 UI“继续任务”恢复路径；增加第三轮提交验证线程历史长度与记忆来源定位；在具备真实服务时把 `WorkbenchHarness` 的 TestClient 重定向换成真实 HTTP 地址做对照验证。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `tests/unit/test_workbench_api.py`、本交接文档、专项/相关回归/非 live 全量、敏感模式扫描与 `git diff --check` | 本文件、测试输出与仓库 diff |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改产品、禁止合并/推送等红线；未记录用户亲自编写测试、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境做浏览器/网络/模型对照；决定是否扩展并发恢复与更多轮次场景 | 待办 |

## 8. 回执信息

- 基准短 SHA：`9267c65`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_workbench_api.py`；新增 `docs/handoff/043-workbench-api.md`；未修改产品代码
- 未验证边界：真实浏览器/网络/模型/数据库/库存服务、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
