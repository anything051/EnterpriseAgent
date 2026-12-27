# EA-046G 核对读数据校验退修交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-046g-workbench-reconcile`
基准：`1a8d2bd`（完整 40 位 SHA 与父链见最终回执；父链短 SHA：`1a8d2bd` ← `6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_reconcile.py`；新增本交接文档；未改后端、依赖、锁文件、迁移、配置、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **读数据结构校验**：`_valid_run_rows` 现在要求每行同时存在 `run_id`、`task`、`report` 字段，明确区分缺失 `report` 键与显式 `report: null`；拒绝重复 `run_id`；校验 `task` 为字典、`kind` 属于 `MODES` 合法集，并校验已出现的 `question`、`day`、`region`、`sku` 字段类型/取值。
- **报告结构与归属校验**：新增 `_valid_report_shape`，要求报告包含合法 `task_id`、状态、停止原因及列表/计数结构；核对待提交运行且读取到非空报告时，要求 `report.task_id == run_id`，空字典、结构损坏或他人完整报告均按无效读处理。
- **合法终态按实际状态展示**：`_reconcile_pending_submit` 不再把任意非空报告一律标成 `completed`；合法 `partial`、`denied`、`incomplete` 报告分别进入 `partial`、`denied`、`report_incomplete` 阶段，界面显示实际状态并释放核对挂起，不显示“已完成”。
- **异常安全退出**：无效运行列表继续走既有 `reconcile_failed` 路径，只展示错误、刷新核对和放弃本次提交；不渲染报告区、继续任务或生成报告表单，不自动 PUT/resume。恢复真实读取后只定位原运行一次，后续重绘保持选择且不增加业务/记忆/写请求。
- **测试**：保留 045/046/046F 全部场景，专项文件由 12 项增至 21 项；新增显式 `null`/缺字段直接校验、6 类真实返回逐项变异（缺 report、空 task、未知 kind、空 report、错属 report、重复 run_id）以及 `partial`/`denied` 实际状态展示用例。
- **未完成/待验证**：runner 密钥扫描与自动提交、候选提交 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实浏览器、真实网络超时/网关 5xx、真实 PostgreSQL/Redis/模型/库存服务及 live 用例。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_reconcile.py
   ```

   任务卡面命令 `uv run pytest -q tests/unit/test_workbench_reconcile.py` 由 runner 在已同步依赖的环境中执行；本机沙盒默认缓存不可写，使用 `/tmp/uv-cache-full` 与离线模式完成实测。

2. 核对调用链：
   - 页面 GET `/agent/threads/{thread}/runs` → `main` 在存在挂起提交时取 `expected_run_id` → `_valid_run_rows` 校验列表、唯一 `run_id`、`task` 结构、`report` 结构及待核对运行报告归属。
   - 校验失败 → `st.error("服务端运行记录格式无法确认，提交结果仍不确定。")` → 挂起状态置 `reconcile_failed` → `_show_pending_submit` 提供刷新/放弃并提前返回，不渲染表单或运行区。
   - 校验通过 → `_reconcile_pending_submit` 只读匹配 `run_id`、载荷和报告状态 → 更新 `not_found` / `mismatch` / `incomplete` / `completed` / `partial` / `denied` / `report_incomplete` / `reconcile_failed`。
   - 报告终态 → `_show_pending_submit` 显示实际状态 → `show_thread_runs` 定位原运行、调用 `show_report` 展示报告，并清理已解决挂起；`partial`/`denied` 不误报完成。
   - 用户点击“刷新核对” → 仅重新执行只读 GET；点击“放弃本次提交” → 仅清理本地挂起；点击“继续任务” → 仅既有用户显式操作路径。
3. 关键文件/函数：
   - `src/enterprise_rag/apps/enterprise_agent/ui.py`：`_valid_task_shape`、`_valid_report_shape`、`_valid_run_rows`、`_reconcile_pending_submit`、`_show_pending_submit`、`show_thread_runs`、`main`。
   - `tests/unit/test_workbench_reconcile.py`：`_FaultInjector`、`_real_runs`、`_snapshot`、真实返回变异辅助函数与 21 个专项用例。

## 3. 技术决策

- **读数据失败关闭（AI 实现，任务卡确认范围）**：缺字段、坏结构、重复标识、错属报告均视为“本次读取无法确认”，沿用 `reconcile_failed` 与可刷新/可放弃路径，不尝试修补或猜测服务端状态。
- **报告归属按待核对上下文校验（AI 实现）**：`_valid_run_rows` 接受可选 `expected_run_id`；存在挂起提交时要求非空报告的 `task_id` 与所在 `run_id` 一致，避免把他人完整报告误认本次结果，同时不改变无挂起时的历史报告展示契约。
- **终态状态分流（AI 实现）**：新增 `PENDING_REPORT_PHASES`，将 `partial`/`denied`/`report_incomplete` 作为已解决但非完成态；替代方案是继续统一使用 `completed` 再靠报告文案区分，但会掩盖状态语义，未采用。
- **不扩展服务端契约（AI 实现）**：仅校验 UI 消费的 `SessionRun`/报告字段，不改后端 Pydantic 模型、路由或数据库；若后端未来变更序列化字段，需要同步复核本校验。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 虚拟环境），断网；通过 `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --extra agent` 就绪。未触碰 holdout，未使用真实密钥或外部服务。

| 检查 | 实际命令/口径 | 结果 |
| --- | --- | --- |
| 基线复现 | 新增用例在旧 `ui.py` 上运行 `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_reconcile.py` | `9 failed, 12 passed in 9.73s`；新增 9 项失败，旧 12 项通过 |
| 专项测试（最终代码） | 同上 | `21 passed in 8.85s` |
| 工作台回归（最终代码） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_*.py` | `71 passed in 21.97s` |
| 非 live 全量（首次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q -m 'not live'` | `1 failed, 671 passed, 40 skipped, 5 deselected, 10 subtests passed in 64.72s`；失败为既有 CourseRAG AppTest 超时 |
| 既有失败项单独复跑 | `... test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.84s` |
| 非 live 全量（最终代码） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q -m 'not live'` | `672 passed, 40 skipped, 5 deselected, 10 subtests passed in 36.03s` |
| 格式检查 | `git diff --check` | 退出码 0，无输出 |
| 累计敏感扫描 | 本卡新增/修改行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 全部 0 命中 |

专项实测口径：
- 缺 `report` 键与显式 `null` 被区分：显式 `null` 合法进入 `incomplete`，缺键进入 `reconcile_failed`；空 `task`、未知 `kind`、空报告、错属报告、重复 `run_id` 均在读取阶段拒绝。
- 无效读连续两次（重绘 + 刷新）均保持挂起、无异常、无“继续任务”/“生成报告”、无报告泄露；恢复后定位原运行一次，再次重绘仍选中该运行。
- 无效读与恢复全程：PUT 1、resume 0、运行 1、规划 2、工具 3、attempts 3、episodic 1；线程 POST 与记忆 GET 次数不增加。
- `partial`/`denied` 报告显示实际状态文案，不显示“已完成”，无刷新/继续入口；恢复后不增加业务、记忆或写请求。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化、真实 `SessionService` 与 LangGraph 图；未验证真实浏览器、真实网络超时、网关 5xx、真实 PostgreSQL/Redis/模型/库存服务或线上环境。
- 客户端严格校验意味着未来后端新增/变更报告或任务序列化字段时，页面会按“结果不明”失败关闭；这是安全取舍，但需要后端契约变更时同步维护。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发超时（与 EA-040/043/044/045/046/046F 记录一致），单跑与最终全量均通过；本轮未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 候选提交 SHA、父链末端自动提交与初审/终审结果需由 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`ui.py` 的 `_valid_task_shape` → `_valid_report_shape` → `_valid_run_rows` → `_reconcile_pending_submit` → `_show_pending_submit` → `show_thread_runs` → `main`；对照 `tests/unit/test_workbench_reconcile.py` 的 21 个专项用例。
2. 复现：先跑专项，再跑 7 个 workbench 相关文件，最后跑 `pytest -q -m 'not live'`；确认 40 个 skip 来自未配置测试数据库、5 个 deselected 为 live。
3. 适合用户亲自做的小改动：为延迟落库/多次刷新后才出现报告补用例；为 `mismatch` 与 `report_incomplete` 补界面断言；在具备真实 PostgreSQL 与网络超时的环境补一条真实 PUT 超时后只读核对测试（本卡未验证）。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 读数据/报告校验与状态分流、`tests/unit/test_workbench_reconcile.py` 新增 9 项、本交接文档、基线复现、专项/工作台/非 live 全量实测、敏感扫描与 `git diff --check` | 本文件、仓库 diff 与测试输出 |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改后端、禁止自动重提、禁止合并/推送等红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境验证网络超时、延迟落库与并发；扩展 mismatch/report_incomplete 场景测试 | 待办 |

## 8. 回执信息

- 基准短 SHA：`1a8d2bd`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`1a8d2bd` ← `6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；修改 `tests/unit/test_workbench_reconcile.py`；新增 `docs/handoff/046G-workbench-reconcile.md`
- 未验证边界：真实浏览器、真实网络超时与网关 5xx、真实 PostgreSQL/Redis/模型/库存服务、延迟落库与并发、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
