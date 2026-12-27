# EA-046 工作台 PUT 结果不明只读核对交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-046-workbench-reconcile`
基准：`c98fa15`（完整 40 位 SHA 与父链见最终回执；短父链：`c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_workbench_reconcile.py` 与本交接文档；未改后端、依赖、锁文件、迁移、配置、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- `ui.py` 将 `UIError` 扩展为携带 `status` 与 `uncertain`：网络错误与 HTTP 5xx 标记为结果不明；401/403/409/其他 4xx 视为明确拒绝，不进入待核对状态。
- 线程模式提交时不再预先写入 `pending_run`；仅在 PUT 成功后才设置。PUT 结果不明时记录 `enterprise_pending_submit`，字段包含身份摘要、线程、运行 ID、提交载荷、阶段与最近错误，保留身份/线程/运行关联。
- 阶段状态机：`uncertain`（刚丢失响应）→ 每次页面重绘只做只读 `GET /agent/threads/{thread}/runs` 核对 → `not_found` / `mismatch` / `incomplete` / `completed`；`GET runs` 失败时保持 `reconcile_failed`，不丢状态。
- 核对前校验运行载荷与提交载荷一致（子集匹配并去首尾空白）；不一致记 `mismatch`，不关联、不展示旧报告。
- 六类界面行为：
  1. 未落库（`not_found`）：显示仍不确定，禁用新提交；提供“刷新核对”和“放弃本次提交”安全退出；放弃前不开放新提交。
  2. 已落库未完成（`incomplete`）：禁用新提交，只保留用户手动点击“继续任务”；不自动调用 `/resume`。
  3. 已落库已完成（`completed`）：只读定位到原运行并展示其报告，不新建运行；后续新运行仅在用户再次点击“生成报告”时创建。
  4. 核对失败（`reconcile_failed`）：保持不确定，提供“刷新核对”“放弃本次提交”，并提示可通过侧栏“新建会话”另开路径。
  5. 旧报告不当本轮：未决阶段不渲染会话记录/报告区；已完成或未完成阶段强制选中待核对运行，避免把历史报告当成本轮结果。
  6. 切换身份/线程清理：`_clear_identity_state` 与 `_clear_thread_state` 清理待核对状态；线程选择变更清空；首次新建线程的选择切换通过 `keep` 参数保留当前线程的待核对状态，不误清。
- 新增 `tests/unit/test_workbench_reconcile.py`（6 个用例），复用 EA-043 的 `WorkbenchHarness`（真实 FastAPI 路由、Bearer 鉴权、线程所有权、Pydantic 序列化、真实 `SessionService` 与 LangGraph 图）和 EA-045 的中断注入；仅在 `httpx.Client.request` 客户端边界注入“未发送即丢”“服务端已提交但响应丢失”“读取运行列表失败”，不预置整段 HTTP 响应、不绕过鉴权。
- 未完成/待验证：真实浏览器、真实网络超时与网关 5xx、真实 PostgreSQL/Redis/模型/工具、live 用例、runner 推送后的同版双 job CI、候选提交 SHA 与双审流程。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_reconcile.py
   ```

   任务卡面命令 `uv run pytest -q tests/unit/test_workbench_reconcile.py` 在已同步依赖的本地环境同样实测通过。

2. 提交与核对调用链：
   - 表单点击“生成报告” → 如有需要先 `POST /agent/threads` → `PUT /agent/threads/{thread}/runs/{run}`。
   - PUT 抛 `UIError` 且 `uncertain=True` → `_start_pending_submit(...)` 写入待核对状态 → 外层错误提示保留原错误文本（兼容 EA-045 的 HTTP 500 断言）。
   - 页面重绘 → `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/{thread}/runs` → `_reconcile_pending_submit(...)` 只读比对运行 ID 与载荷 → 更新阶段。
   - `GET runs` 抛错 → 捕获后把待核对阶段置为 `reconcile_failed`，渲染“刷新核对/放弃本次提交”，不发起任何写请求。
   - 用户点击“刷新核对” → `st.rerun()` 重新执行只读 GET；点击“放弃本次提交” → 清理待核对状态后重绘；点击“继续任务” → 既有 `POST .../resume` 路由（仅用户点击触发）。
   - `show_thread_runs(..., pending=...)` 在 `incomplete`/`completed` 时把“会话记录”选择框定位到待核对运行；选择框 `on_change` 调用 `_clear_run_selection` 清理证据状态与待核对状态。
3. 关键文件/函数：
   - `src/enterprise_rag/apps/enterprise_agent/ui.py`：`UIError`、`request`、`_clear_pending_submit`、`_pending_submit_for`、`_task_matches_payload`、`_start_pending_submit`、`_reconcile_pending_submit`、`_show_pending_submit`、`_clear_thread_state`、`select_thread`、`show_thread_runs`、`main`。
   - `tests/unit/test_workbench_reconcile.py`：`_FaultInjector`、`_snapshot`、6 个 `test_*`；只读复用 `tests/unit/test_workbench_api.py` 与 `tests/unit/test_workbench_resume.py` 的夹具与断言辅助。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 依据与局限 | 提议/确认 |
| --- | --- | --- | --- | --- |
| 结果不明的判定 | 网络错误与 HTTP 5xx 记 `uncertain`；401/403/409/其他 4xx 记明确拒绝 | 所有 PUT 失败都进待核对 | 4xx 是服务端明确拒绝；5xx/断连无法确认是否已落库。局限：未区分具体 5xx 是否可能由前置网关产生 | AI 提议，任务卡约束属团队 |
| 核对方式 | 只用既有 `GET /agent/threads/{thread}/runs` 做只读核对；页面重绘与“刷新核对”触发 | 自动轮询 / 自动重试同 ID PUT / 自动 resume | 任务卡要求仅只读核对、手动刷新、禁止自动重提与自动恢复；自动轮询会引入不可控请求次数 | AI 提议，任务卡红线 |
| 关联校验 | 待核对状态绑定身份摘要、线程、运行 ID、载荷；核对时比对运行载荷 | 仅按运行 ID 关联 | 防止运行 ID 冲突或跨身份/线程误关联；载荷只做提交键子集匹配，兼容服务端补全默认字段 | AI 提议 |
| 未决阶段的历史展示 | 未决阶段不渲染会话记录与报告区；放弃后恢复正常历史视图 | 仍展示历史报告并加提示 | 避免旧报告被误当本轮；代价是未决期间用户看不到历史列表 | AI 提议 |
| 已完成后的状态保留 | 保持待核对绑定并强制选中该运行，直到用户切换记录或再次提交 | 核对成功立即清除状态 | 保留“本轮”可追溯；用户主动切换即清理，不干扰后续浏览 | AI 提议 |
| 核对失败的安全退出 | 保留待核对状态，提供“刷新核对”“放弃本次提交”和侧栏“新建会话”另开路径 | 直接清空待核对状态 | 清空会丢失不确定结果；另开路径通过线程切换清理状态，避免泄露 | AI 提议，任务卡约束属团队 |

## 4. 运行与测试

环境：macOS，Python 3.11.15，`uv` 本地离线缓存（沙盒内使用 `UV_CACHE_DIR=/tmp/uv-cache-full` 与 `--offline`）；断网合成，无真实模型/数据库/Redis/库存服务。

| 命令 | 结果 | 备注 |
| --- | --- | --- |
| 基准 `c98fa15` 的 `ui.py` + 新增专项用例（临时恢复基线复现） | 6 failed in 2.23s | 证明六类场景在修复前均未满足；随后恢复修复 |
| `uv run pytest -q tests/unit/test_workbench_reconcile.py`（已同步依赖） | 6 passed in 3.03s | 任务卡面命令 |
| `uv run --offline pytest -q tests/unit/test_workbench_reconcile.py` ×3 | 6 passed（2.91s / 2.94s / 2.94s） | 稳定性复跑 |
| `uv run --offline pytest -q tests/unit/test_workbench_resume.py` | 3 passed in 1.07s | EA-045 回归 |
| 7 个 workbench 相关测试文件（api/scenarios/evidence/memory/trace/resume/reconcile） | 56 passed in 15.12s | 相关回归 |
| `uv run --offline pytest -q -m 'not live'`（首次） | 1 failed, 656 passed, 40 skipped, 5 deselected, 10 subtests passed in 63.96s | 失败项为既有 CourseRAG AppTest `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`，与 EA-040/043/044/045 记录的偶发失败一致 |
| 单跑上述 CourseRAG 用例 | 1 passed in 0.78s | 复现为偶发失败，与本卡改动无交集 |
| `uv run --offline pytest -q -m 'not live'`（第二次） | 657 passed, 40 skipped, 5 deselected, 10 subtests passed in 28.43s | 非 live 全量通过；40 skip 来自未配置测试数据库，5 deselected 为 live |
| `git diff --check` + 新文件尾随空白检查 | 退出码 0，无命中 | 格式检查 |
| 敏感模式扫描（密钥前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制） | 全部 0 命中 | 仅扫描本卡新增/修改行 |

专项用例实测口径（请求次数均由 `_FaultInjector` 与 `_snapshot` 记录）：
- 未落库：PUT 尝试 1 次、`POST /agent/threads` 1 次、运行 0、规划/工具/attempts/记忆均 0；两次“刷新核对”只增加 GET，PUT 仍 1、resume 0；放弃后用户显式再点“生成报告”才产生第 2 次 PUT 与 1 个运行。
- 已落库未完成：PUT 尝试 1 次、运行 1、attempts 1、规划 1、工具 1、记忆 0；两次重绘后上述计数不变、resume 0；用户点击“继续任务”后 resume 1、PUT 仍 1、运行 1、attempts 3、规划 2、工具 3、episodic 1。
- 已落库已完成：先有 1 个历史运行，再丢失响应后运行 2；重绘后定位新运行报告（2026-06-02 华南、B200），旧报告文本（2026-06-01 华东、A100）不出现；PUT 仍 2、运行 2、规划 4、工具 6、attempts 6、episodic 2；再次重绘计数不变；用户显式新提交后 PUT 3、运行 3、episodic 3。
- 核对失败：`GET runs` 失败期间 PUT 仍 1、resume 0、运行 0；恢复读取后仍为未找到、不自动提交；“新建会话”后待核对状态清除、运行 0、线程 2。
- 旧报告不当本轮：未决阶段隐藏“会话记录”与旧报告文本，PUT 仍 2、运行 1；放弃后恢复历史视图且不自动提交。
- 身份/线程切换：切换线程或身份后待核对面板与运行短标识不出现；切回后不恢复待核对状态、不自动 PUT/resume，PUT 仍 3、运行 1。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化、真实 `SessionService` 与 LangGraph 图；未验证真实浏览器、真实网络超时、网关 5xx、真实 PostgreSQL/Redis/模型/库存服务或线上环境。
- `InMemorySessionStore` 不模拟读副本延迟或真实并发；若服务端在多次手动刷新后才出现该运行，本实现按设计可在后续刷新定位，但未单独落成延迟落库用例。
- 5xx 一律视为结果不明可能让“确定未落库”的服务端错误也进入待核对；用户可通过“放弃本次提交”安全退出。是否需要更细的错误码分级需在真实后端契约确认后决定（本卡禁止改后端）。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发失败（与 EA-040/043/044/045 记录一致），单独复跑与第二次全量均通过；本轮未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 候选提交 SHA、父链末端的自动提交与初审/终审结果需由 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`ui.py` 的 `UIError`/`request` → `_start_pending_submit`/`_reconcile_pending_submit`/`_show_pending_submit` → `main` 的表单与右栏分支 → `show_thread_runs`；对照 `tests/unit/test_workbench_reconcile.py` 的 6 个用例。
2. 复现：先跑专项与 045 回归，再跑 7 个 workbench 相关文件，最后跑 `pytest -q -m 'not live'`；确认 40 个 skip 来自未配置测试数据库、5 个 deselected 为 live。
3. 适合用户亲自做的小改动：为“多次刷新后才出现已完成运行”补一条延迟落库用例；为 `mismatch` 阶段补一条界面断言；在具备真实 PostgreSQL/网络超时的环境补一条真实 PUT 超时后只读核对测试（本卡未验证）。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 只读核对实现、`tests/unit/test_workbench_reconcile.py`、本交接文档、专项/相关/非 live 全量实测、敏感扫描与 `git diff --check` | 本文件、仓库 diff 与测试输出 |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改后端、禁止自动重提、禁止合并/推送等红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境验证网络超时、延迟落库与并发；扩展 mismatch/延迟场景测试 | 待办 |

## 8. 回执信息

- 基准短 SHA：`c98fa15`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_workbench_reconcile.py`；新增 `docs/handoff/046-workbench-reconcile.md`
- 未验证边界：真实浏览器、真实网络超时与网关 5xx、真实 PostgreSQL/Redis/模型/库存服务、延迟落库与并发、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
