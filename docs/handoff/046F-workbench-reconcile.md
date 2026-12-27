# EA-046F 工作台核对退修交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-046f-workbench-reconcile`
基准：`6514662`（完整 40 位 SHA 与父链见最终回执；短父链：`6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_reconcile.py`；新增本交接文档；未改后端、依赖、锁文件、迁移、配置、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **退修 1（旧提交事件误重提）**：`main` 在表单渲染前记录 `pending_existed`（`_pending_submit_for`）；表单回调在消费提交事件前显式判断 `pending_existed`，有挂起时直接忽略旧事件并提示，不依赖按钮 `disabled` 属性。服务端状态核实前不消费旧事件；核对完成并释放挂起后，下一次明确点击才创建新任务。原有错误提示、刷新核对与放弃入口保留。
- **退修 2（completed pending 强选覆盖记忆来源）**：`show_thread_runs` 对 `completed` 挂起只定位一次并调用 `_clear_pending_submit()` 释放挂起；记忆来源跳转（`MEMORY_PENDING_RUN_KEY`）优先，不被持续存在的 pending 覆盖；`incomplete` 不释放挂起，继续由 `PENDING_BLOCKING_PHASES` 保留安全阻断。
- **退修 3（2xx 空体/坏 JSON、无效结构、退出文案）**：
  - `request` 对 2xx 空体、坏 JSON、JSON `null` 统一抛 `UIError(..., uncertain=True)`，不异常退出；线程 PUT 进入待核对，读取运行列表失败进入 `reconcile_failed`。
  - 新增 `_valid_run_rows` 校验 `GET /agent/threads/{thread}/runs` 返回：必须为 list，每行是 dict，含非空字符串 `run_id`、dict `task`，`report` 为 `None` 或 dict。无效结构按结果不明处理，保持 `reconcile_failed` 与可刷新，不崩溃、不误认完成。
  - “放弃本次提交”文案明确：仅停止本地核对，不能取消服务端可能已开始的执行；若服务端实际已创建运行，之后重新提交可能产生重复任务。
- **测试**：在 `tests/unit/test_workbench_reconcile.py` 保留原 6 项 045/046 场景，新增 5 个测试函数（参数化后 6 个用例），覆盖错误页直接再点、completed 后显式重提、记忆来源 A 不被 B 覆盖、真实路由完成后 PUT 响应损坏、GET runs 损坏/无效结构及恢复。专项文件共 12 项。
- **未完成/待验证**：runner 密钥扫描与自动提交、推送后的同版双 job CI、候选提交 SHA、初审/终审流程；真实浏览器、真实网络超时与网关 5xx、真实 PostgreSQL/Redis/模型/工具、live 用例。

## 2. 入口和调用链

1. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_reconcile.py
   ```

   任务卡面命令 `uv run pytest -q tests/unit/test_workbench_reconcile.py` 在 runner 已同步依赖的环境中执行；本机因沙盒缓存不可写，使用 `UV_CACHE_DIR=/tmp/uv-cache-full` 与 `--offline`。

2. 提交与核对调用链：
   - 表单点击“生成报告” → `main` 在表单前计算 `pending_existed` 与 `busy` → 表单回调若发现 `pending_existed` 非空则忽略旧提交事件；否则按既有流程 `POST /agent/threads`（如需）→ `PUT /agent/threads/{thread}/runs/{run}`。
   - PUT 抛 `UIError(uncertain=True)`（网络错误、5xx、2xx 空体/坏 JSON/null）→ `_start_pending_submit` 写入待核对状态 → 外层 `st.error` 保留原错误文本。
   - 页面重绘 → `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/{thread}/runs` → `_valid_run_rows` 校验 → `_reconcile_pending_submit` 只读比对 run ID 与载荷 → 更新 `not_found` / `mismatch` / `incomplete` / `completed` / `reconcile_failed`。
   - `show_thread_runs(..., pending=...)`：completed 只定位一次并释放挂起；incomplete 保持阻断；记忆来源跳转优先于 pending 定位。
   - 用户点击“刷新核对” → `st.rerun()` 重新只读 GET；点击“放弃本次提交” → 仅清理本地待核对状态后重绘；点击“继续任务” → 既有 `POST .../resume`（仅用户点击触发）。
3. 关键文件/函数：
   - `src/enterprise_rag/apps/enterprise_agent/ui.py`：`request`、`_valid_run_rows`、`_reconcile_pending_submit`、`_show_pending_submit`、`show_thread_runs`、`main`。
   - `tests/unit/test_workbench_reconcile.py`：`_FaultInjector`、`_snapshot` 与 12 个专项用例。

## 3. 技术决策

- **显式逻辑门 + 按钮属性双保险**（AI 实现，依据任务卡退修要求）：按钮属性只影响当前渲染帧；异常帧的按钮仍可能被点击，因此表单回调必须在消费事件前检查 `pending_existed`。选择不改后端、不自动重试，避免重复执行。
- **completed 释放挂起、incomplete 保留阻断**（AI 实现，依据任务卡退修要求）：completed 的定位是一次性结果，不应长期覆盖用户后续选择；incomplete 仍存在未完成任务，继续阻断新提交并保留“继续任务”入口。
- **2xx 异常响应统一按结果不明**（AI 实现，依据任务卡退修要求）：空体、坏 JSON、`null` 及无效 runs 结构无法证明服务端未执行，不能当作成功或“未找到”；统一进入 `uncertain` / `reconcile_failed`，让用户刷新或安全退出。
- **替代方案与取舍**：未采用“收到异常自动重试 PUT”或“自动 resume”，因为可能造成服务端重复执行；未修改后端契约；`_valid_run_rows` 采用当前 `SessionRun` 契约的严格校验，若未来后端扩展字段需同步复核。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 虚拟环境），断网；依赖通过 `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --extra agent` 就绪。未触碰 holdout，未使用真实密钥或外部服务。

| 检查 | 实际命令/口径 | 结果 |
| --- | --- | --- |
| 基线复现 | 临时还原基线 `ui.py` 后运行新增用例 | 新增 6 个用例全部失败，原 6 项通过（先复现后修复） |
| 专项测试 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_reconcile.py` | `12 passed in 5.38s`（最终代码） |
| 工作台回归 | 7 个 `tests/unit/test_workbench_*.py` 文件 | `62 passed in 18.17s`（最终代码） |
| 非 live 全量（首次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q -m 'not live'` | 既有 CourseRAG AppTest 偶发失败 1 项；单跑该用例通过；其余 `662 passed, 40 skipped, 5 deselected` |
| 非 live 全量（最终代码复跑） | 同上 | `663 passed, 40 skipped, 5 deselected, 10 subtests passed in 31.50s` |
| 格式检查 | `git diff --check` | 退出码 0，无输出 |
| 累计敏感扫描 | 本卡新增/修改行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 全部 0 命中 |

专项用例实测口径（请求、规划、工具、attempts、记忆计数由 `_FaultInjector`、`_snapshot`、`harness.store` 记录）：
- 错误页直接再点（未落库）：PUT 仍 1 次、运行 0、resume 0；旧提交事件被显式忽略，按钮禁用；放弃后用户再点“生成报告”才产生第 2 次 PUT 与 1 个运行。
- 错误页直接再点（已落库完成）：PUT 仍 1 次、运行 1、resume 0；核对定位原运行并释放挂起；再次明确点击“生成报告”后 PUT 2、运行 2、episodic 2。
- completed pending 与记忆来源：历史 A + 丢响应 B 后定位 B；加载记忆并点击来源 A 后选中 A，重绘仍为 A；报告 JSON 仅含 A 的 `2026-06-01`/`A100`，不含 B 的 `2026-06-02`/`B200`；PUT 2、运行 2、规划 4、工具 6、attempts 6、resume 0。
- 真实路由完成后损坏 PUT 响应（空体/坏 JSON）：PUT 1、运行 1、规划 2、工具 3、attempts 3、episodic 1；错误帧不展示报告；重绘核对定位同一运行，PUT/resume 不增加。
- 核对读空体/对象/损坏 report：PUT 1、运行 1、resume 0；保持 `reconcile_failed` 且可刷新；恢复真实读取后定位 completed 运行，计数不变。
- 原 045/046 场景（未落库、未完成、已完成、核对失败、旧报告不当本轮、身份/线程切换）全部保留并通过。

## 5. 问题与风险

- 仅验证断网合成替身 + 真实 FastAPI 路由/鉴权/序列化、真实 `SessionService` 与 LangGraph 图；未验证真实浏览器、真实网络超时、网关 5xx、真实 PostgreSQL/Redis/模型/库存服务或线上环境。
- 2xx 异常响应一律视为结果不明，无法区分服务端已提交与未提交；用户需通过刷新核对确认，放弃仅停止本地核对，后续重提存在重复任务风险（已在界面文案提示）。
- `_valid_run_rows` 对 `SessionRun` 结构采取严格校验；若后端未来改变 `task`/`report` 序列化形态，界面会按“结果不明”处理而非误认完成，需要同步调整。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发失败（与 EA-040/043/044/045/046 记录一致），单跑与第二次全量均通过；本轮未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 候选提交 SHA、父链末端的自动提交与初审/终审结果需由 runner 与小黄/技术负责人完成，当前**未核实**。

## 6. 后续接手

1. 阅读顺序：`ui.py` 的 `request` → `_valid_run_rows` → `_reconcile_pending_submit` → `_show_pending_submit` → `show_thread_runs` → `main` 的表单与右栏分支；对照 `tests/unit/test_workbench_reconcile.py` 的 12 个用例。
2. 复现：先跑专项，再跑 7 个 workbench 相关文件，最后跑 `pytest -q -m 'not live'`；确认 40 个 skip 来自未配置测试数据库、5 个 deselected 为 live。
3. 适合用户亲自做的小改动：为“多次刷新后才出现已完成运行”补延迟落库用例；为 `mismatch` 阶段补界面断言；在具备真实 PostgreSQL/网络超时的环境补一条真实 PUT 超时后只读核对测试（本卡未验证）。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 三处退修实现、`tests/unit/test_workbench_reconcile.py` 新增用例、本交接文档、基线复现与修复后专项/工作台/非 live 全量实测、敏感扫描与 `git diff --check` | 本文件、仓库 diff 与测试输出 |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁改后端、禁止自动重提、禁止合并/推送等红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；在真实环境验证网络超时、延迟落库与并发；扩展 mismatch/延迟场景测试 | 待办 |

## 8. 回执信息

- 基准短 SHA：`6514662`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；修改 `tests/unit/test_workbench_reconcile.py`；新增 `docs/handoff/046F-workbench-reconcile.md`
- 未验证边界：真实浏览器、真实网络超时与网关 5xx、真实 PostgreSQL/Redis/模型/库存服务、延迟落库与并发、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
