# EA-047 演示入口文档收拢交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-047-workbench-demo`
基准：`dea2f62`（完整 40 位 SHA 与父链见最终回执；短父链：`dea2f62` ← `1a8d2bd` ← `6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0`）
范围：修改 `README.md`、`docs/enterprise_agent_demo.md`；新增 `tests/unit/test_demo_docs_contract.py` 与本交接文档；未改产品代码、部署、依赖、锁文件、迁移、配置、历史归档、课程内容或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成文档收拢、契约测试、回归实测、扫描与交接；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **README 企业入口**：顶部 E2 入口新增“三分钟演示”和“断网合成验证”锚点；新增 EnterpriseAgent 三分钟演示小节，明确本地真实服务前置、离线合成验证命令与证据边界。
- **三分钟演示真实按钮前置**：在 `docs/enterprise_agent_demo.md` 按当前 Streamlit 工作台真实按钮整理 0:00–3:00 流程，覆盖“访问令牌”→“载入演示制度”→“新建会话”/首次自动建会话→“生成报告”→“会话记录”→“查看单次调用依据”→“定位对应调用”/“定位对应章节”→“读取完整原文单元”→“加载记忆”→“定位来源运行”→“继续任务”。
- **纠正重复提交口径**：删除“相同任务重复提交时返回同一报告”的旧表述；明确幂等键为“同一线程 + 同一 `run_id` + 同一载荷”，不是相同任务文本。补充同 `run_id` 同载荷复用、同 `run_id` 异载荷 409、未完成运行阻断新 `run_id`、完成后新 `run_id` 才创建新运行。
- **只读核对与手动继续**：与 EA-046/046F/046G 行为对齐，写明 PUT 结果不明时只做 `GET .../runs` 只读核对，不自动重新提交或恢复；`incomplete` 需用户手动点击“继续任务”；`not_found`/`mismatch`/`reconcile_failed` 仅提供“刷新核对”或“放弃本次提交”；“放弃本次提交”不取消服务端执行，之后重提可能产生重复任务。
- **证据口径**：新增“证据口径与未验证边界”表，固定合成快照数字带分母、来源、等级与未验证边界；明确区分固定合成样例、代码/文档契约、断网合成替身，不混用 CourseRAG A–D development 指标。
- **文档契约测试**：新增 `tests/unit/test_demo_docs_contract.py` 6 项，锁定 README 锚点、相对链接、真实按钮标签、幂等/核对/手动继续文案、数字来源口径和离线验证命令。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例及真实三分钟演示重跑。

## 2. 入口和调用链

1. 文档入口：
   - `README.md` 顶部 E2 条目 → `docs/enterprise_agent_demo.md#三分钟演示` / `#断网合成验证`。
   - `README.md` “EnterpriseAgent 三分钟演示” → 同页真实按钮前置与离线合成命令。
2. 文档契约测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_demo_docs_contract.py
   ```

   测试读取 `README.md`、`docs/enterprise_agent_demo.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`，解析 Markdown 标题与相对链接，检查按钮标签、幂等/只读核对/手动继续文案、固定合成数字来源与离线命令。
3. 真实工作台调用链：
   - 侧栏输入“访问令牌” → `GET /agent/session` 取得角色与 `threads_enabled` → `select_thread` 调用 `GET /agent/threads`，可点击“新建会话”调用 `POST /agent/threads`。
   - 分析员点击“载入演示制度” → `POST /agent/demo/policy`。
   - 点击“生成报告” → `PUT /agent/threads/{thread_id}/runs/{run_id}`；首次无会话时先 `POST /agent/threads`。
   - PUT 结果不明 → 进入“本次提交核对” → `GET /agent/threads/{thread_id}/runs` 只读核对 → 由阶段决定定位原报告、阻断新提交、刷新/放弃，或由用户手动点击“继续任务”调用 `POST /agent/threads/{thread_id}/runs/{run_id}/resume`。
   - 报告区通过 `GET /agent/sources/...` 读取制度完整原文；记忆区仅在点击“加载记忆”后读取 `GET /agent/memories`。
4. 关键文件：
   - `README.md`：企业入口与离线验证命令。
   - `docs/enterprise_agent_demo.md`：证据口径、启动、三分钟演示、重复提交/只读核对/手动继续、断网合成验证。
   - `tests/unit/test_demo_docs_contract.py`：6 项文档契约测试。
   - `src/enterprise_rag/apps/enterprise_agent/ui.py`：按钮文案与核对/恢复行为的代码来源（本卡未修改）。

## 3. 技术决策

- **以真实 UI 源码作为按钮契约来源（AI 实现，任务卡确认范围）**：测试从 `ui.py` 提取按钮标签，再要求演示文档引用同一标签；替代方案是只做人工文档校对，成本低但会随 UI 漂移。局限是正则只锁定标签存在，不验证浏览器布局。
- **锚点与相对链接由测试解析（AI 实现）**：契约测试按 Markdown 标题生成锚点并核对 README/demo 相对链接；替代方案是手工点击检查，易漏。局限是使用简化的 GitHub 锚点规则，不覆盖所有 Markdown 扩展语法。
- **幂等键按运行标识而非任务文本（AI 实现，依据 046 链代码与测试）**：`SessionStore.prepare` 按 `run_id` 查找并比较载荷，`SessionService` 对已有报告直接返回；同任务文本的新 `run_id` 仍是新运行。该口径与 `test_workbench_resume.py` 的 same-ID replay / new-ID 场景一致。
- **只读核对与手动继续独立表述（AI 实现，依据 046F/046G）**：工作台不自动 PUT/resume，只通过 GET 核对；恢复必须由用户显式点击“继续任务”。这降低结果不明时重复执行风险，但用户需手动确认。
- **数字按口径分栏（AI 实现，任务卡要求）**：固定合成快照、按钮契约、断网替身分列，比例型数字附分母，不引用 CourseRAG A–D 指标；替代方案是只写操作步骤，不便于审查证据等级。局限是文档表只覆盖演示所需关键数字。

## 4. 运行与测试

环境：本地 `.venv`，Python 3.11.15，`uv 0.11.10`，`UV_CACHE_DIR=/tmp/uv-cache`；使用现有缓存离线同步 `--extra course --extra agent`，未联网、未改依赖或锁文件、未启动外部服务。

| 命令 | 退出码 | 实测结果 | 说明 |
| --- | ---: | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_demo_docs_contract.py` | 0 | `6 passed in 0.03s` | 卡面专项；首轮测试正则漏匹配 `refresh_col.button`/`exit_col.button`，修正测试后通过 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_demo_docs_contract.py tests/unit/test_workbench_reconcile.py tests/unit/test_workbench_resume.py tests/unit/test_workbench_scenarios.py` | 0 | `34 passed in 14.54s` | 文档契约 + 核对/恢复/综合场景合成回归 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_workbench_*.py` | 0 | `71 passed in 22.03s` | 7 个工作台相关测试文件 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'`（首次） | 1 | `1 failed, 677 passed, 40 skipped, 5 deselected, 10 subtests passed in 64.40s` | 既有 `test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时，与本卡改动无关 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 0 | `1 passed in 0.88s` | 单独复跑既有超时用例通过 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'`（最终） | 0 | `678 passed, 40 skipped, 5 deselected, 10 subtests passed in 35.63s` | 40 个 skip 均因未配置迁移后测试数据库；5 个 deselected 为 live；skip 不计通过 |
| `git diff --check` | 0 | 无输出 | 补丁格式检查通过 |
| 本卡新增/修改行敏感形态扫描 | 0 | 0 命中 | 覆盖 API key 前缀、连字符后长 slug、GitHub/云凭据、PEM 私钥头、UUID、长十六进制 |

未验证项：

- 真实浏览器桌面/窄屏、滚动定位与三分钟演示实跑：**未核实**。
- 真实 PostgreSQL、Redis、Ollama、库存 HTTP 服务与 live 用例：**未验证**。
- 同版双 job（`test` 与 `release-containers`）：需 runner 推送后在同一候选 SHA 核实，当前**未核实**。
- 候选提交 SHA、runner 自动提交、初审与固定 SHA 终审：当前**未核实**。

## 5. 问题与风险

- 本卡只改文档与契约测试，没有修改产品代码；文档中描述的真实按钮行为依赖现有 `ui.py`，后续 UI 文案变更需同步更新文档和契约测试。
- 离线回归使用合成 HTTP/服务替身，不模拟真实网络超时、读副本延迟、并发锁竞争或真实模型输出；不得据此声称真实服务已验证。
- 首次非 live 全量出现既有 CourseRAG AppTest 超时，单独复跑及最终全量均通过；本轮未修改该无关用例。
- 文档固定数字来自合成快照与演示样例，不是统计评测；不得与 CourseRAG A–D development 或 holdout 结果混算。
- 同版双 job、真实浏览器与真实服务结果仍缺，发布前需按未验证边界补证。

## 6. 后续接手

1. 阅读顺序：先看 `README.md` 的 EnterpriseAgent 入口与 `docs/enterprise_agent_demo.md` 的“三分钟演示”“重复提交、只读核对与手动继续”，再对照 `ui.py` 的 `main`、`_show_pending_submit`、`_reconcile_pending_submit`、`show_thread_runs`。
2. 复现：先运行卡面专项，再运行“断网合成验证”的 4 文件命令，最后运行非 live 全量并分列 pass/skip/fail；确认 40 个 skip 来自未配置测试数据库、5 个 deselected 为 live。
3. 适合用户亲自做的小改动：在真实浏览器按三分钟脚本逐项核对按钮与折叠区滚动；补一条“真实服务 PUT 超时后只读核对并手动继续”的验证记录；在 runner 推送后核对同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | README 企业入口、演示文档收拢、6 项文档契约测试、断网专项/工作台/非 live 全量实测、敏感扫描、`git diff --check` 与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、仅文档与必要测试、禁止合并/推送等红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节阅读与复现；真实浏览器走查三分钟脚本；在真实环境补网络超时与手动恢复验证；核对推送后同版双 job | 待办 |

## 8. 回执信息

- 基准短 SHA：`dea2f62`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`dea2f62` ← `1a8d2bd` ← `6514662` ← `c98fa15` ← `b4d4c00` ← `00c06dc` ← `9267c65` ← `e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0`
- 候选提交：待 runner 敏感扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `README.md`；修改 `docs/enterprise_agent_demo.md`；新增 `tests/unit/test_demo_docs_contract.py`；新增 `docs/handoff/047-workbench-demo.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实三分钟演示重跑、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
