# EA-058 记忆直接替代关系展示交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-058-memory-replacement`
基准：`4b22a309`（`origin/main`；EA-057F 候选；完整 40 位 SHA 见最终回执）
父链：`4b22a309` ← `12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5`
范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`，新增本交接文件；未改 API、存储、提取、权限、依赖、锁文件；未合并 `main`、未推送。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- **语义记忆直接替代关系**：`memory_sections` 仅对 `semantic` 列表追加白名单字段 `replaces`、`replaced_by`、`relation_note`；`working` / `episodic` 不解析、不展示替代关系。
- **双向与单向区分**：`invalidation_reason="superseded"` 且双向指针一致时显示双向关系（旧行 `replaced_by`，新行 `replaces`）；`superseded_by_newer` 只显示迟到旧行到新行的单向 `replaced_by`，新行不回指迟到行。
- **直接后继**：只沿当前行自身的 `supersedes` / `superseded_by` 直接指针解析，不按列表顺序推断，不做传递闭包；A→B→C 中 A 只指向 B。
- **依据 store.py 校验**：要求同一 `fact_key`、唯一 `memory_id`、方向与时间一致（正常替代 `occurred_at` 非递减，迟到例严格递增）、状态与 `invalidation_reason` 一致；`active` / 原因矛盾、回指缺失、跨键、自指、重复标识、循环、目标截断或过期均安全降级为固定文案。
- **过期语义**：`valid_until` 到期或 `invalidation_reason="expired"` 时状态优先为“已过期”，不展示替代关系，避免把过期误当成被替代。
- **界面展示**：语义记忆行标题增加可见序号（如“语义记忆 1”）；关系仅展示“第 N 条 + 该条安全状态 + 双向/单向”，不回显 `memory_id`、`fact_key`、来源或正文；语义区增加“可见记忆不代表已进入规划器或被模型采纳”的固定说明。
- **显式加载与隔离**：关系在每次渲染时由已加载 payload 重新推导，不新增 session 状态、不自动请求、不写入；身份/线程切换与刷新沿用既有 `_clear_memory_state` / `_load_memory`，旧关联随旧 payload 一并消失。
- **测试覆盖**：新增直接链、迟到例、乱序指针、缺项/截断/重复/自指/循环/跨键/矛盾/过期降级、非 semantic 隔离、真实临时 SQLite 经 `MemoryService` 生成正常替代与迟到例、AppTest 展示/刷新/身份切换/异常隔离。

未完成/待验证：runner 敏感扫描与自动提交后的候选完整 SHA、推送后的同版双 job、小黄初审与 EA 技术负责人固定 SHA 终审；真实 PostgreSQL/Redis/Ollama/库存服务、真实浏览器、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 显式点击“加载记忆” → `_load_memory` → `GET /agent/memories?include_inactive=true`（有会话时附 `thread_id`），结果写入 `MEMORY_STATE_KEY`。
2. 渲染 → `show_memory` → `memory_sections(payload, current_thread, current_run_ids)`。
3. `memory_sections` → `_memory_row`（白名单行）→ 仅对 `semantic` 调用 `_memory_relations`；后者通过 `_memory_relation_info` 读取 `memory_id`、`fact_key`、`occurred_at`、`active`、`invalidation_reason`、`supersedes`、`superseded_by`，用 Kahn 拓扑排序检测循环。
4. `show_memory` 只对 `semantic` 行渲染 `replaced_by` / `replaces` / `relation_note`；既有“定位来源运行”仍由 `_memory_run_id` 要求同线程且 run 在当前已加载列表内。
5. 输入为只读 `MemoryList` JSON；输出为白名单展示行，不调用写入接口、不改存储、不进入规划器。

## 3. 技术决策

- **只认直接指针，不猜列表顺序**：替代关系以 store 写入的 `supersedes` / `superseded_by` 为唯一依据；列表顺序只用于生成可见序号。替代方案是按 `occurred_at` 或相邻行推断，会误伤乱序、截断和多次替代，未采用。
- **状态优先于指针**：先按 `_memory_state` 计算安全状态；`已过期`、`状态未知`、`有效` 与替代指针冲突时降级。替代方案是直接相信原始指针，会把过期/矛盾数据展示成替代关系，未采用。
- **双向完整性校验**：`superseded` 必须新旧两侧互指且同键、时间方向正确；`superseded_by_newer` 必须只由旧行单向指向且新行不回指。替代方案是单向显示所有指针，无法区分迟到例与正常替代，未采用。
- **固定降级文案**：所有异常只输出固定中文提示，不拼接目标 `memory_id`、`fact_key`、内容或原始异常，避免内部标识和未授权内容回显。
- **不新增交互与状态**：关系是纯展示，不增加跳转按钮或 session 键；身份切换、线程切换、刷新与错误重试沿用既有清空逻辑，天然避免旧关联残留。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；可写缓存 `/tmp/uv-cache-full2`；工作树内 `.venv` 被 `.gitignore` 忽略。项目将 `streamlit` 放在 `agent` / `course` extras，`pytest` 在 `dev` 组；本沙盒默认环境未预装这些可选依赖，故使用下列离线同步命令执行。未联网、未安装系统级包。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `UV_CACHE_DIR=/tmp/uv-cache-full2 uv run --offline --extra agent --extra course --group dev pytest -q tests/unit/test_workbench_memory.py` | `15 passed in 4.45s`，0 failed |
| 记忆/工作台回归 | 同环境 `pytest -q tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py tests/unit/test_workbench_*.py` | `155 passed in 34.98s`，0 failed |
| 非 live 全量（首轮） | 同环境 `pytest -q -m 'not live'` | `893 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed in 82.59s`；失败为既有无关用例 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15s 超时 |
| 失败用例隔离复跑 | 同环境 `pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.90s` |
| 非 live 全量（复跑） | 同环境 `pytest -q -m 'not live'` | `894 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 59.31s` |
| 空白检查 | `git diff --check` | 通过（无输出） |
| 敏感模式扫描 | 对 3 个改动/新增文件全文及 `git diff` 新增行执行 7 类模式扫描 | `files_scanned=3 patterns=7 file_lines_scanned=3691 diff_added_lines_scanned=678 hits=0` |

说明：40 个 skip 为未配置迁移后的测试数据库；5 个 deselected 为 live 用例；所有 AppTest 均为断网合成，不代表真实浏览器、真实服务或线上模型。

## 5. 问题与风险

- 关系展示仅基于当前已加载列表；被 API `limit` 截断、跨身份不可见或未随列表返回的目标只会安全降级，不会额外请求补全。
- `superseded_by_newer` 的新行不显示对迟到旧行的回指，这是按 store.py 语义刻意区分单向关系；若后续产品要求“双向可达”，需先修改存储/API 契约，不在本卡范围。
- 关系展示不改变规划器、上下文注入或模型采纳行为；可见记忆仍不等于被模型使用。
- 首轮非 live 全量存在与本卡无关的 CourseRAG AppTest 偶发超时，隔离复跑与全量复跑均通过；未修改该用例。
- 候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审、真实服务/浏览器/live/holdout 均未验证。

## 6. 后续接手

1. 先读 `ui.py` 中 `MEMORY_STATUS_*` / `MEMORY_RELATION_*`、`_memory_relation_info`、`_memory_relations`、`memory_sections` 与 `show_memory` 的 semantic 渲染段，再读 `tests/unit/test_workbench_memory.py` 新增的链式、降级矩阵与临时 SQLite/AppTest 用例。
2. 复现顺序：卡面专项 → 记忆/工作台回归 → 非 live 全量；在临时 SQLite 中按时间先后写入同一 `fact_key` 的正常替代与迟到例，观察 AppTest 中“第 N 条 / 双向关系 / 单向指向 / 已安全隐藏”。
3. 适合用户亲自做的小改动：把临时 SQLite 的时间顺序改成“先新后旧”，核对迟到行只单向指向且新行不回指；在 AppTest 中切换身份或点击刷新，确认旧关联不残留；核对 runner 推送后的同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 关系推导/校验/降级与 semantic 展示；`test_workbench_memory.py` 关系与临时 SQLite/AppTest 测试；专项、回归、非 live 全量、diff 与扫描；本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现直接链/迟到例、核对降级与身份切换隔离，检查推送后的同版双 job | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-058-memory-replacement`
- 基准：`4b22a309`（`origin/main`，与任务卡固定基准一致；本地 `main` 引用停在旧提交 `16680d4`，本卡未改动任何 `main` 引用）
- 父链：`4b22a309` ← `12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；当前工作区未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`；新增 `docs/handoff/EA-058-memory-replacement.md`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
