# EA-045 工作台中断恢复与重复提交交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-045-workbench-resume`
基准：`b4d4c00`（完整 40 位 SHA 与父链见最终回执；短父链：`b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：仅新增专项测试 `tests/unit/test_workbench_resume.py` 与本交接文档；未修改 `src/`、依赖、锁文件、迁移、配置、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测试实现、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写测试或逐卡复核。

## 1. 本阶段实际实现

- 新增 `tests/unit/test_workbench_resume.py`，复用 EA-043 的 `WorkbenchHarness`（真实 `create_enterprise_app` 路由、Bearer 鉴权、线程所有权、Pydantic 序列化、`SessionService`、真实 LangGraph 图与 `InMemorySaver` 检查点），仅将外部依赖与存储替换为合成替身，不预置 HTTP 整段响应、不绕过鉴权。
- 三组条件均已落成用例：
  1. `test_apptest_interrupted_after_committed_tool_resumes_same_run_without_retrying_successful_tool`：销售工具结果已写入 attempts 日志、图检查点尚未推进时单次注入合成中断；AppTest 重绘识别未完成运行、禁用“生成报告”、显示“继续任务”；实际点击“继续任务”经 `TestClient` 到真实 `/resume` 路由；核同一运行恢复、销售不重做、库存与制度补齐、证据/章节/工具链完整、界面可追溯；区分库存重试（本次为 0）、恢复（1 次）与重绘（无写操作）。
  2. `test_same_id_put_and_resume_replay_existing_report_without_replanning_or_memory_write`：完成后同 ID 同载荷 `PUT` 与重复 `/resume` 均复取既有报告，不重规划、不重复工具执行、不新增记忆；同 ID 异载荷返回 409；新运行 ID 正常创建并再次执行，区分同 ID 重放与用户新提交。
  3. `test_unfinished_run_blocks_new_run_cross_identity_resume_rejected_and_user_click_creates_new_id`：未完成运行存在时同线程新运行返回 409，同 ID 异载荷返回 409；查阅员身份跨身份恢复返回 404 且原运行/检查点/记忆不被污染；分析员随后可恢复原运行；AppTest 再次点击“生成报告”生成新运行 ID 并完整执行，与同 ID 重放区分。
- 未完成/待验证：真实进程崩溃、真实 PostgreSQL advisory lock 并发争用、全局恰好一次语义、真实浏览器渲染、真实网络/模型/数据库/库存服务、live 用例、runner 推送后的同版双 job CI、候选提交 SHA 与双审流程。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_resume.py
   ```

2. 调用链：
   - `WorkbenchHarness.build_app()` 调 `create_enterprise_app(...)`；`AppTest.from_file(ui.py)` 执行真实工作台脚本；`httpx.Client.request` 仅把地址重定向到进程内 `TestClient(app, raise_server_exceptions=False)`。
   - 表单提交：`POST /agent/threads`（如需）→ `PUT /agent/threads/{thread}/runs/{run}` → 路由进入 `SessionService.start` → `CoordinatedRun` 图（`supervisor` → `data_agent` → `execute` → `knowledge_agent` → `execute` → `report_agent`）→ `save_report` → `MemoryService.record_session`。
   - 中断注入：测试包装 `CoordinatedRun.execute`，在原方法返回后（`_journaled` 已把成功工具结果写入 attempts）若目标工具证据已提交则抛一次 `SyntheticInterruption`，使节点未返回、LangGraph 检查点停在 `execute` 之前；真实路由把未处理异常映射为 500，工作台显示请求失败，运行记录保留为未完成。
   - 重绘：`app.run()` 重新执行 `ui.py`；`GET /agent/threads/{thread}/runs` 返回未完成运行，`busy` 为真，表单提交按钮禁用；`show_thread_runs` 弹出 `pending_run` 选中该运行并显示“继续任务”。
   - 恢复：点击“继续任务” → `POST /agent/threads/{thread}/runs/{run}/resume` → `SessionService.resume` → `store.prepare` 取回既有运行 → 图从 `execute` 前的检查点继续 → `_journaled` 命中 attempts 中已提交证据并标记 `reused=True`，不再次调用 `tools.execute` → 继续后续工具与报告 → `save_report` → `MemoryService.record_session`（`has_episodic` 去重）。
   - 重放/冲突：`store.prepare` 对既有同 ID 同载荷返回原行；同 ID 异载荷抛 `SessionConflict`；同线程存在 `report IS NULL` 运行且新运行 ID 时抛 `SessionConflict`；`lock_run` 先校验线程归属，跨身份返回 404。
3. 关键文件/函数：`tests/unit/test_workbench_resume.py`（`_arm_interruption`、`_graph_snapshot`、`_memory_snapshot`、`_memory_rows`、三个 `test_*`）；只读复用 `tests/unit/test_workbench_api.py` 的 `WorkbenchHarness`、`InMemorySessionStore`、`SyntheticPlanner`、`SyntheticTools`；产品文件只读使用 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`api.py`、`agents/sessions.py`、`agents/state_store.py`。

## 3. 技术决策

- **中断点选择**：选择在 `CoordinatedRun.execute` 返回前抛一次异常，而不是让工具失败或伪造证据。这样 attempts 日志中已有成功工具结果，而图检查点未推进，精确对应任务卡“成功工具结果已写入、图检查点未推进”。替代方案是在检查点 `put` 处注入，但 LangGraph 的 pending writes 细节会使“已写入但检查点未推进”的边界不够直观。
- **HTTP 500 而非逃逸异常**：测试用 `TestClient(app, raise_server_exceptions=False)` 把未处理中断映射为 500，使工作台通过既有 `UIError` 路径展示失败并保留未完成运行；不修改产品代码或替身逻辑。替代方案是直接捕获异常后手工写入未完成运行，但那会绕过真实路由异常路径。
- **复用 043 替身 vs 新建替身**：复用 `WorkbenchHarness` 与 `InMemorySessionStore`，避免复制并漂移线程/运行/检查点语义；未修改 `test_workbench_api.py`，未为让用例通过而调整替身。
- **记忆前后差异**：同时读取真实 `GET /agent/memories?include_inactive=true&thread_id=...` 与 `SQLiteMemoryStore` 的 episodic/semantic 行，比较 ID、内容、来源运行、fact_key、active/superseded 状态；不只看接口计数。
- **决策归属**：范围、断网合成、禁改产品、验收项来自任务卡；中断注入位置、异常映射、断言组织与用例拆分由 AI 提议并实现。

## 4. 运行与测试

环境：macOS arm64，CPython 3.11.15（uv 0.11.10），`UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent` 还原 `.venv`；全程断网，未连接真实模型、数据库、库存服务或外部网络。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_resume.py`（卡面专项命令） | `3 passed in 1.06s` |
| 相关回归：`pytest -q tests/unit/test_workbench_resume.py tests/unit/test_workbench_api.py tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_trace.py tests/unit/test_workbench_evidence.py tests/unit/test_workbench_memory.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_recovery_report.py tests/unit/test_memory_context_path.py tests/unit/test_memory_api_privacy.py` | `72 passed in 13.25s` |
| 首次非 live 全量：`pytest -q -m "not live"` | `1 failed, 650 passed, 40 skipped, 5 deselected, 10 subtests passed in 56.35s`；失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 上述失败单测复跑 | `1 passed in 0.90s` |
| 最终非 live 全量：`pytest -q -m "not live"` | `651 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 25.69s`；40 个 skip 均因未配置迁移后测试数据库，5 个 deselected 为显式 `live` 标记 |
| `git diff --check` | 通过，无空白错误 |
| 新增文件敏感模式自查（密钥前缀、连字符后长 slug、代码托管令牌、云访问密钥、私钥 PEM 头、UUID、长十六进制） | 0 命中 |

### 关键实测断言（来源：`tests/unit/test_workbench_resume.py`）

- **中断与恢复（用例一）**：
  - 中断前：1 次 `POST /agent/threads`（201）、1 次 `PUT`（500）、1 次规划（`sales_summary` + `inventory_status`）、1 次工具（`sales_summary`）、attempts 1 行（`status=ok`、`evidence` 已写入）、运行 `report=None`、检查点 `next=("execute",)` 且 `evidence={}`、记忆为空。
  - 两次重绘后：提交按钮禁用、出现“继续任务”、选中的会话记录为原运行；`PUT`/`/resume`/规划/工具/attempts/运行数均不变。
  - 点击“继续任务”后：1 次 `POST /resume`（200）、仍为 1 个运行、attempts 3 行（每工具 1 次尝试）；规划共 2 次（`data_agent` 未重跑，仅 `knowledge_agent`），工具共 3 次（销售只执行 1 次）；报告 `status=completed`、`stop_reason=done`、`model_calls=2`、`retries=0`、`reused_results=1`，审计为销售 `reused=True`、库存/制度 `attempt=1`，3 条证据与 3 个章节完整。
  - 界面显示“共 3 次调用 · 成功 3 · 拒绝 0 · 失败 0”“已复用保存结果并纳入报告”“第 1 次尝试 · 状态码 正常 · 已复用保存结果”“重试 0 次 · 恢复时复用结果 1 条”“对应报告章节：第 1 节 · 销售汇总”；恢复后 episodic 恰好 1 条且归属原运行，semantic 0 条；再次重绘无写操作。
  - 请求口径：`GET /agent/session` 8 次、`GET /agent/threads` 8 次、`GET .../runs` 5 次（含重绘）、`POST /agent/threads` 1 次、`PUT` 1 次（500）、`POST .../resume` 1 次（200）；`POST /agent/tasks` 0 次。
- **同 ID 重放与冲突（用例二）**：
  - 首轮完成后：1 个运行、3 条 attempts、规划 2 次、工具 3 次、报告 `model_calls=2`、episodic 1 条（归属该运行）、semantic 2 条（`identity:name=Alice`、`preference:response_style=以后回答风格是简洁`）。
  - 同 ID 同载荷 `PUT` 与重复 `/resume` 各 1 次（均 200）：报告 JSON 与首次完全相同，规划/工具/attempts/model_calls/运行数不变，API 记忆快照与 SQLite episodic/semantic 行完全不变。
  - 同 ID 异载荷 `PUT` 返回 409（`thread_conflict`，`This run ID already belongs to a different task.`）：报告、规划、工具、attempts、记忆与运行数均不变。
  - 新运行 ID `PUT` 返回 200：运行数 1→2、规划 2→4、工具 3→6、attempts 3→6、episodic 1→2，证明同 ID 重放不等于用户新提交。
  - 请求口径：`GET /agent/memories` 4 次、`POST /agent/threads` 1 次、`POST .../resume` 1 次、`PUT` 状态序列为 200（首轮）、200（重放）、409（异载荷）、200（新运行）。
- **未完冲突、跨身份与界面新点击（用例三）**：
  - 中断后：运行未完成、attempts 1 行、规划 1 次、工具 1 次、记忆为空；同线程新运行 ID `PUT` 返回 409（`Resume the active run before starting another task in this thread.`），新运行未入库；同 ID 异载荷 `PUT` 返回 409。
  - 查阅员跨身份 `/resume` 返回 404（`not_found`）：原运行仍 `report=None`、检查点 `next` 与 `evidence` 不变、attempts/规划/工具/运行数/记忆不变、查阅员记忆为空。
  - 分析员经界面点击“继续任务”返回 200：原运行完成、仍为 1 个运行、episodic 1 条。
  - 随后界面点击“生成报告”：新 `PUT` 返回 200 且运行 ID 不同于原运行；运行数 2、规划 4 次、工具 6 次、attempts 6 行、episodic 2 条；界面显示 2026-06-02 华南销售、B200 库存与制度原文。
  - 请求口径：`GET /agent/session` 8 次、`GET /agent/threads` 8 次、`GET .../runs` 5 次、`POST /agent/threads` 1 次、`PUT` 状态序列 500/409/409/200、`POST .../resume` 状态序列 404/200。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化、真实 `SessionService` 与 LangGraph 图；未验证真实浏览器、网络、模型、PostgreSQL、Redis、库存服务或线上环境。
- `InMemorySessionStore` 不实现真实 PostgreSQL advisory lock 的并发阻塞语义；本卡不验证真实并发锁、真实进程崩溃或跨存储“全局恰好一次”。测试中的 409/404 是既有契约检查，不是并发压测结论。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发失败（与 EA-040/043/044 记录一致），单独复跑与第二次全量均通过；本轮未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 候选提交 SHA、父链末端的自动提交与初审/终审结果需由 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_workbench_resume.py` 的 `_arm_interruption` → `_graph_snapshot` → 三个 `test_*`；对照 `agents/sessions.py` 的 `SessionService._run`、`CoordinatedRun.execute/_journaled` 与 `agents/state_store.py` 的 `prepare/lock_run`。
2. 复现：先跑专项与相关回归，再跑 `pytest -q -m "not live"`；确认 40 个 skip 来自未配置测试数据库，5 个 deselected 为 live。
3. 适合用户亲自做的小改动：在用例一把中断目标改为 `inventory_status` 验证“先成功工具复用 + 后成功工具复用”两条路径；在用例二增加“同线程已有完成运行时重复 resume 旧运行”的断言；在具备真实 PostgreSQL 的环境补一条并发 `resume` 争用测试（本卡未验证）。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `tests/unit/test_workbench_resume.py`、本交接文档、专项/相关回归/非 live 全量、敏感模式扫描与 `git diff --check` | 本文件、测试输出与仓库 diff |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改产品、禁止合并/推送等红线；未记录用户亲自编写测试、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境补并发锁、崩溃与浏览器验证；扩展中断目标与历史运行场景 | 待办 |

## 8. 回执信息

- 基准短 SHA：`b4d4c00`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_workbench_resume.py`；新增 `docs/handoff/045-workbench-resume.md`；未修改产品代码
- 未验证边界：真实进程崩溃、真实并发锁、全局恰好一次、真实浏览器/网络/模型/数据库/库存服务、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
