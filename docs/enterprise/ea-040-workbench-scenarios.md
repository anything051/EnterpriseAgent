# EA-040 工作台综合场景与三分钟演示交接

> 分支：`sol/ea-040-workbench-scenarios`
> 基线：`8c7a3a7`（EA-039F 合并提交）
> 日期：2026-12-27
> 范围：仅新增 `tests/unit/test_workbench_scenarios.py` 与本文件；未修改产品代码、依赖、配置、CI、真实数据或 holdout。
> 贡献归属：AI 按 EA-040 任务卡完成离线合成场景、服务逻辑核查、测试运行与文档；用户确认卡面范围与安全红线，尚未亲自复核或复现。
> 证据口径：`ScenarioAPI` 是断网内存 HTTP 替身，AppTest 看到的是**模拟响应**；库存恢复与永久失败部分另用进程内 `CoordinatedRun`、合成 planner/tools/store 和受控时钟核查**服务逻辑**，不连接真实模型、数据库、库存服务或网络。

## 1. 实际实现

1. 新增 `tests/unit/test_workbench_scenarios.py`，用 Streamlit `AppTest` 实点锁定四条链路：
   - 同一线程两轮任务：首轮销售，第二轮销售、库存、制度综合追问；切换调用、章节、运行和记忆来源。
   - 权限拒绝：分析员数据切换到制度查阅身份后清除；模拟拒绝报告与 403 均不泄露旧数据、令牌或内部标识。
   - 库存瞬时超时：进程内服务逻辑验证重试与不重复已成功操作，AppTest 点击“继续任务”后展示恢复报告。
   - 库存永久失败：进程内服务逻辑验证不重试、保留销售与制度证据，AppTest 展示 `partial`、缺失项和已取得章节。
2. 记录每场输入、预期、实际、HTTP 请求序列与次数、工具调用次数及恢复边界；区分 AppTest 模拟响应与进程内服务逻辑实测。
3. 附三分钟演示脚本：工具链 → 证据双向定位 → 记忆，可直接按 `tests/unit/test_workbench_scenarios.py` 的合成数据复现。
4. 未修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；未发现需要顺手修复的产品缺陷。

## 2. 逐场记录

请求次数统计口径：`ScenarioAPI.requests` 记录每次 `httpx.Client.request`；Streamlit 每次交互重绘都会重新执行会话、线程和运行列表的 GET，因此 GET 次数包含重绘次数，写操作单独统计。以下计数来自锁定版本 `streamlit==1.67.0` 的 AppTest 实跑。

### 场景 A：同线程两轮与演示主链路

- 用例：`test_apptest_same_thread_two_rounds_evidence_switch_and_demo_flow`。
- 输入：分析员登录 `thread-a`；首轮任务类型 `sales`，问题“首轮：查询 2026-06-01 华东销售汇总。”；第二轮任务类型 `overview`，问题“综合追问：结合首轮销售，核对 A100 库存并引用盘点差异制度。”；随后选择三条调用、点击章节与调用双向定位、切换两轮运行、点击“加载记忆”并点击首条记忆“定位来源运行”。
- 预期：两轮都只向同一线程执行 `PUT`，不调用非线程 `/agent/tasks`；首轮只显示销售章节，第二轮显示销售、库存、制度三章；调用选择分别显示 SQL、API、文档依据及金额/可用量派生值；双向定位不重复提交；记忆仅在显式点击后读取，来源定位回到首轮运行且不触发恢复或写入。
- 实际：专项 4 项用例全部通过。首轮显示 `销售额 ¥2,380.00`；第二轮显示 `共 3 次调用 · 成功 3 · 拒绝 0 · 失败 0`、三章正文、`可用量 17`、`原文第 1–2 行`；调用切换显示 `对应依据：PostgreSQL 销售汇总` / `库存 HTTP API` / `仓库制度原文`；记忆加载后显示工作记忆与情景记忆，定位后回到首轮仅销售报告。
- 请求序列与次数：总计 **57** 次 = 18 轮 × 3 次 GET（`/agent/session`、`/agent/threads`、`/agent/threads/thread-a/runs`，合计 54 次）+ 2 次 `PUT /agent/threads/thread-a/runs/{run}`（按首轮、第二轮顺序各 1 次）+ 1 次 `GET /agent/memories`（显式点击后）；`POST /agent/tasks` 0 次，`/resume` 0 次，记忆写删 0 次。
- 失败与恢复边界：本场不注入失败；验证的是同线程切换、证据选择重置、显式记忆读取和同线程来源定位，不代表真实浏览器滚动、布局或真实服务权限隔离。

### 场景 B：权限拒绝不泄露数据

- 用例：`test_apptest_permission_denied_does_not_leak_prior_data`。
- 输入：分析员先看到含销售、库存、制度数据的 `thread-a` 报告；切换到制度查阅身份（`thread-viewer`，无历史运行），提交制度任务并收到模拟 `denied` 报告；再切换到 403 令牌。
- 预期：切换身份后旧报告立即消失；制度查阅只显示 `policy` 任务；拒绝报告显示权限校验失败与缺失工具，但不出现旧业务数据、令牌、执行键、调用标识、证据标识、查询串或未知字段；403 后不保留报告。
- 实际：分析员阶段可见三章正文；制度查阅阶段任务选项仅为 `["仓库制度"]`，旧正文均不可见；拒绝阶段显示“当前角色无权执行。该任务超出当前角色的权限。”、“缺少依据：销售汇总、库存快照、仓库制度”和“**1. 权限校验** · 已拒绝 · 0.00 ms”；403 阶段显示“当前角色无权执行此操作。”且无权限校验调用链。
- 请求序列与次数：总计 **14** 次 = 5 次 `GET /agent/session` + 4 次 `GET /agent/threads` + 1 次 `GET /agent/threads/thread-a/runs` + 3 次 `GET /agent/threads/thread-viewer/runs` + 1 次 `PUT /agent/threads/thread-viewer/runs/{run}`；`POST /agent/tasks` 0 次，`/resume` 0 次，记忆请求 0 次。
- 失败与恢复边界：拒绝响应、403 与身份切换均由 `ScenarioAPI` 模拟；证明当前 UI 在模拟权限边界下不展示旧数据和内部字段，不证明真实认证服务、数据库行级隔离或浏览器端缓存行为。

### 场景 C：库存瞬时超时恢复且不重复已成功操作

- 用例：`test_apptest_inventory_timeout_recovery_contract_and_resume`。
- 输入：进程内 `CoordinatedRun` 执行 `overview`，规划先提出销售、库存和重复销售调用，再提出制度调用；库存工具第 1 次抛 `inventory_timeout`、第 2 次成功；AppTest 初始运行 `report=None`，点击“继续任务”。
- 预期：库存只重试 1 次；销售已成功后重复提议被拒绝为 `already_obtained` 且不再次执行工具；制度正常取得；报告为 `completed`、`missing_tools=[]`，保留三份证据和章节；AppTest 只调用一次恢复接口并展示 5 条调用链。
- 实际：服务逻辑得到 `planner.calls=2`、`model_calls=2`、工具实际执行 4 次（`sales_summary` 1 次、`inventory_status` 2 次、`warehouse_policy` 1 次）、`audit` 5 条（销售成功、库存超时失败、库存重试成功、重复销售拒绝、制度成功）、`retries=1`、`reused_results=0`。AppTest 显示“共 5 次调用 · 成功 3 · 拒绝 1 · 失败 1”，调用 1/3 均显示“未匹配到报告依据：该次调用未成功，不参与报告采纳”，调用 0/2/4 分别显示 SQL/API/文档依据。
- 请求序列与次数：总计 **25** 次 = 24 次 GET（8 轮 × 3 次：初始登录、恢复前重绘、恢复后重绘及 5 次调用选择）+ 1 次 `POST /agent/threads/thread-a/runs/run-recovery/resume`；`PUT` 0 次，`POST /agent/tasks` 0 次。
- 失败与恢复边界：这是进程内 `CoordinatedRun.plan → execute → report_agent` 的合成服务逻辑，不是完整 LangGraph 检查点、真实进程中断或 PostgreSQL 事务测试；`resume` 响应由 `ScenarioAPI` 预置为上述报告，不宣称跨故障域恰好一次。

### 场景 D：永久失败保留有据部分并明确缺项

- 用例：`test_apptest_permanent_inventory_failure_keeps_partial_and_missing`。
- 输入：进程内 `CoordinatedRun` 执行 `overview`，销售成功；库存第 1 次抛非瞬时的 `inventory_invalid`；制度成功；AppTest 展示该报告。
- 预期：`inventory_invalid` 不重试；报告保留销售与制度证据和章节，`status=partial`、`stop_reason=missing_evidence`、`missing_tools=["inventory_status"]`；界面明确提示部分结果和缺少库存依据，且不出现库存正文。
- 实际：服务逻辑得到工具执行 3 次（销售、库存、制度各 1 次）、`planner.calls=2`、`audit` 3 条、`retries=0`；证据顺序为销售、制度，章节为“销售汇总”“仓库制度原文”。AppTest 显示“已取得部分结果。部分工具未能提供可核查的证据。”、“缺少依据：库存快照”，调用细节显示“第 1 次尝试 · 状态码 库存结果无效”，销售与制度章节仍可读，库存正文不可见。
- 请求序列与次数：总计 **12** 次 = 4 轮 × 3 次 GET（初始加载与 3 次调用选择）；写操作、恢复、任务提交与记忆请求均为 0 次。
- 失败与恢复边界：永久失败由合成工具替身注入，不是真实库存 HTTP 故障；`inventory_invalid` 的调用摘要使用既有通用失败兜底，调用细节保留“库存结果无效”状态码，本轮未改产品文案。

## 3. 三分钟演示脚本

以下步骤与场景 A 的合成数据一致；在真实环境演示时替换为实际服务、账号与线程，当前卡未连接真实外部服务。

1. **0:00–0:30 准备两轮同线程任务**：以分析员登录，选择 `thread-a`。第一轮选“销售汇总”，输入销售问题并生成报告，确认只有销售章节与一次成功调用；第二轮选“业务概览”，输入综合追问（销售、A100 库存、盘点差异制度），生成报告，确认同线程出现两条历史记录且第二轮自动选中。
2. **0:30–1:05 工具链**：在第二轮报告下方查看“工具调用链”，核对 3 次调用均为成功、耗时与调用细节；确认销售、库存、制度分别对应三份证据，未出现内部执行键、调用标识或未知字段。
3. **1:05–1:55 证据双向定位**：在“库存快照”章节点击“定位对应调用”，确认“查看单次调用依据”跳到第 2 条并显示“对应依据：库存 HTTP API”；再点击“定位对应章节”，确认“▶ 当前定位章节”出现且库存依据折叠区展开。切换第 1/2/3 条调用，观察 SQL 销售额 `¥2,380.00`、API 可用量 `17`、文档原文定位“第 1–2 行”随选择切换；切回首轮再切回第二轮，确认调用选择重置且没有新增提交。
4. **1:55–2:35 记忆**：点击“加载记忆”，确认只有点击后才出现工作记忆和情景记忆；核对记忆来源为当前会话。点击首条记忆的“定位来源运行”，确认页面回到首轮销售运行，且没有触发恢复、任务提交或记忆写入。
5. **2:35–3:00 收尾说明**：说明本演示使用离线合成 HTTP 响应，真实服务需另行启动；强调瞬时超时只重试一次、已成功结果不重复执行，永久失败会保留有据章节并明确缺失工具。

## 4. 本地实测

环境：CPython 3.11.15；使用既有 `uv.lock` 在断网缓存下执行 `UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent` 还原 `.venv`；未连接真实数据库、模型、库存服务或网络。

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_workbench_scenarios.py` | `4 passed in 1.69s` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_workbench_trace.py tests/unit/test_workbench_evidence.py tests/unit/test_workbench_memory.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_report_recovery.py` | `58 passed in 9.00s` | 0 |
| 首次 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -m 'not live' -q` | `1 failed, 609 passed, 40 skipped, 5 deselected, 10 subtests passed in 50.45s`；失败为既有 CourseRAG AppTest 15 秒超时，未修改该用例 | 1 |
| 单独复跑 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.91s` | 0 |
| 再次 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -m 'not live' -q` | `610 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 21.55s`；40 个 skip 均因未配置迁移后测试数据库，skip 不计通过 | 0 |
| `git diff --check` | 退出码 0，无行尾空白或补丁格式错误 | 0 |
| 累计敏感形态自查（仅扫描本卡 diff 涉及文件） | 0 命中 | 0 |

### 未验证项（缺环境）

- **同版双 job 实跑：未完成**。本机 Docker CLI 存在，但 `docker info` 连接本地 daemon 报权限拒绝，无法执行 CI 的 `test` 与 `release-containers` job；候选 SHA 上的 CI 结果待 runner 推送后核实。
- **真实浏览器双宽：未核实**。本机未安装或启用浏览器自动化组件，沙盒也不以真实浏览器渲染；本卡只验证 Streamlit AppTest 组件树与交互，不证明窄屏换行、折叠动画、滚动定位或截图。
- **真实服务实测：未进行**。本卡没有调用真实 EnterpriseAgent API、PostgreSQL、Ollama、库存 HTTP 服务或真实记忆库；AppTest 的 HTTP 响应由 `ScenarioAPI` 合成，恢复服务逻辑也只使用进程内替身。

## 5. 问题与风险

- AppTest 的 GET 请求数包含 Streamlit 重绘；文档已按实际请求记录，不把它当作业务工具调用次数。业务恢复次数单独用 `planner.calls`、工具替身调用、`audit`、`retries`、`reused_results` 口径统计。
- `CoordinatedRun` 服务逻辑测试直接调用 `plan`、`execute`、`report_agent`，未覆盖完整 LangGraph 检查点续跑、真实进程崩溃、数据库锁竞争或跨存储恰好一次语义；这些仍由既有恢复测试和后续环境验证负责。
- 既有 CourseRAG `test_streamlit_login_streaming_citations_and_refusal` 首次全量出现一次 AppTest 超时，单独复跑及全量复跑均通过；本轮未修改该无关用例。
- 真实浏览器桌面/窄屏布局、Docker 双 job CI 与真实服务响应未核实；不得把本卡合成结果表述为真实服务实测或已部署。

## 6. 后续接手

1. 先读 `tests/unit/test_workbench_scenarios.py` 的 `ScenarioAPI`、四个测试函数和 `_service_report`，再运行卡面专项命令复现请求计数与界面断言。
2. 对照 `tests/unit/test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_memory.py` 及既有恢复测试，理解 037/038/039F 与 EA-024/025/026/027 的契约来源。
3. 在具备 Docker daemon、真实数据库与浏览器的环境补跑双 job、迁移后测试和双宽截图；记录真实结果后再决定是否扩大演示范围。
4. 适合用户亲自做的小改动：新增“制度永久失败但销售与库存保留”的合成场景；调整演示问题并核对证据切换文案；在真实浏览器中复核窄屏折行与来源定位后的滚动体验。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增四条 AppTest/服务逻辑综合场景、请求与工具调用计数断言、三分钟演示脚本、离线专项/回归/全量运行记录、静态自查与本文档 | `tests/unit/test_workbench_scenarios.py`、本文件 |
| 用户已亲自完成 | 仅确认 EA-040 范围、断网合成、仅测试与文档、禁止合并/推送等任务卡约束；未将 AI 实现或测试记为负责人亲自完成 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 亲自复现四条场景与演示脚本；在具备环境时补真实浏览器双宽、Docker 双 job 与真实服务验证；按需扩展合成场景 | 待办 |
