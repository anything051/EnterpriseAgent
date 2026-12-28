# EA-058F 记忆替代矛盾关系退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-058f-memory-replacement`
基准/父提交：`6160fd5c`（EA-058 候选；完整 40 位 SHA 见最终回执）
父链：`6160fd5c` ← `4b22a309` ← `12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5`
范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`，新增本交接文件；未改 API、存储、提取、权限、依赖、锁文件；未合并 `main`、未推送；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成复现、修复、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- **修复前复现**：同键 A `inactive/superseded/superseded_by=B`，B `active/有效/supersedes=A` 且错误带 `superseded_by=A` 时，A 侧先加入 A→B，B 侧随后记冲突但未撤销已加入边；最终 A 显示被 B 双向替代，B 同时显示替代 A 与冲突隐藏。交换 A/B 顺序、以及 B 自指 `superseded_by=B` 也复现同一残留。
- **输出前双端一致性过滤**：在 `_memory_relations` 形成全部候选边后、循环检测前，收集已产生 `relation_note` 的异常端点，删除任一异常端点参与的候选边；保留两端均一致的正常边。该过滤不依赖列表顺序，异常端点不能由另一侧重新补回。
- **保留合法链**：正常中间项、迟到记录单向指向、截断目标不推断、跨身份隔离与原有 Kahn 循环检测保持不变。
- **新增复合反例**：函数测试覆盖顺序互换、B 自指回指、有效行声明被替代/声明替代、三节点回指循环，以及同 payload 中独立合法链；AppTest 核验复合反例双方均无肯定关系、无标识泄漏、独立合法链正常渲染。

未完成/待验证：runner 敏感扫描与自动提交后的候选完整 SHA、推送后同版双 job、小黄初审与 EA 技术负责人固定 SHA 终审；真实 PostgreSQL/Redis/Ollama/库存服务、真实浏览器、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 显式点击“加载记忆” → `_load_memory` → `GET /agent/memories?include_inactive=true`（有会话时附 `thread_id`），结果写入 `MEMORY_STATE_KEY`。
2. 渲染 → `show_memory` → `memory_sections(payload, current_thread, current_run_ids)`。
3. `memory_sections` → `_memory_row`（白名单行）→ 仅对 `semantic` 调用 `_memory_relations`；后者读取 `memory_id`、`fact_key`、`occurred_at`、`active`、`invalidation_reason`、`supersedes`、`superseded_by`。
4. `_memory_relations` 先逐行校验状态/指针并记录安全提示，再生成候选边；随后按异常端点集合撤销候选边，最后做 Kahn 拓扑排序检测剩余循环。
5. `show_memory` 只对 `semantic` 行渲染 `replaced_by` / `replaces` / `relation_note`；输入为只读 `MemoryList` JSON，输出为白名单展示行，不调用写入接口、不改存储、不进入规划器。

## 3. 技术决策

- **候选边形成后统一过滤**：替代方案是在每次加边前立即判断目标行；该方案仍会在另一侧后处理时留下已加入边，无法解决顺序互换问题，未采用。
- **以异常端点撤销边，不做提示级联**：替代方案是把冲突提示传播到对端并继续移除其其他关系，会因遍历顺序产生级联并误隐藏独立合法关系；本卡只撤销异常端点参与的边，对端不显示该关系即可保证无肯定关系。
- **保留 Kahn 环检测**：环检测仍位于一致性过滤之后，只对两端均一致的候选边判断循环；复合异常先按状态/指针冲突或无法确认降级。
- **固定降级文案**：所有异常只输出既有固定中文提示，不拼接目标 `memory_id`、`fact_key`、内容或原始异常，避免内部标识和未授权内容回显。
- **不改存储契约**：`superseded_by_newer` 的迟到单向语义、`superseded` 的双向完整性校验与 `valid_until` 过期优先规则均沿用 EA-058。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；可写缓存 `/tmp/uv-cache-full2`；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略。未联网、未安装系统级包、未使用密钥、外部服务或 holdout。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 修复前基线 | `UV_CACHE_DIR=/tmp/uv-cache-full2 uv run --offline --extra agent --extra course --group dev pytest -q tests/unit/test_workbench_memory.py` | `15 passed in 5.39s`，0 failed |
| 修复前复现 | 临时脚本构造 A-first / B-first / B-self 三组同键语义记忆 | 三组均出现 A/B 一侧肯定替代、另一侧冲突或无法确认的残留 |
| 卡面专项（最终） | 同上专项命令 | `17 passed in 4.72s`，0 failed |
| 记忆/工作台相关回归（最终） | 同环境 `pytest -q tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py tests/unit/test_workbench_*.py` | `157 passed in 30.77s`，0 failed |
| 非 live 全量（过程） | 同环境 `pytest -q -m 'not live'` | `895 passed, 40 skipped, 1 failed, 5 deselected, 10 subtests passed in 85.10s`；失败为既有无关用例 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15s 超时 |
| 既有失败项隔离复跑 | 同环境 `pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.89s` |
| 非 live 全量（最终） | 同环境 `pytest -q -m 'not live'` | `896 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 60.26s` |
| 空白检查 | `git diff --check` | 通过（无输出） |
| 累计敏感模式扫描 | 对 `origin/main` 至当前工作区累计改动/新增文件及新增行执行 7 类模式扫描 | `files_scanned=4 patterns=7 file_lines_scanned=3943 diff_added_lines_scanned=1014 hits=0` |

说明：40 个 skip 为未配置迁移后的测试数据库；5 个 deselected 为 live 用例；所有 AppTest 均为断网合成，不代表真实浏览器、真实服务或线上模型。

## 5. 问题与风险

- 关系展示仍只基于当前已加载列表；被 API `limit` 截断、跨身份不可见或未随列表返回的目标只会安全降级，不会额外请求补全。
- 异常端点过滤只撤销该端点参与的候选边；其自身仍可能因其他合法边参与正常链，这是按关系粒度保留合法展示的取舍。
- `superseded_by_newer` 的新行不显示对迟到旧行的回指，这是按 `store.py` 语义刻意区分单向关系；若后续产品要求“双向可达”，需先修改存储/API 契约，不在本卡范围。
- 关系展示不改变规划器、上下文注入或模型采纳行为；可见记忆仍不等于被模型使用。
- 过程中非 live 全量出现既有 CourseRAG AppTest 偶发超时，隔离复跑与最终全量均通过；未修改该用例。
- 候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审、真实服务/浏览器/live/holdout 均未验证。

## 6. 后续接手

1. 先读 `ui.py` 中 `_memory_relations` 的候选边生成、`blocked_indices` 过滤与 Kahn 环检测段，再读 `tests/unit/test_workbench_memory.py` 的 `_composite_relation_payload`、函数复合反例和 AppTest 用例。
2. 复现顺序：卡面专项 → 记忆/工作台回归 → 非 live 全量；用临时脚本或新测试构造顺序互换、自指回指、有效却声明被替代与独立合法链，核对双方 `replaces` / `replaced_by` 均为空且合法链仍展示。
3. 适合用户亲自做的小改动：交换复合反例在 payload 中的顺序并观察结果不变；在合法链前后加入一个冲突端点，确认只撤销该端点参与的边；核对 runner 推送后的同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 候选边双端一致性过滤；`test_workbench_memory.py` 复合反例、独立合法链与 AppTest 覆盖；专项、相关回归、非 live 全量、diff 与扫描；本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现顺序互换/自指/冲突端点与合法链，检查推送后的同版双 job | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-058f-memory-replacement`
- 基准/父提交：`6160fd5c`（EA-058 候选；完整 40 位 SHA 见最终回执）
- 父链：`6160fd5c` ← `4b22a309` ← `12ab5c2b` ← `0e02e0a7` ← `5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5`
- 继承链与主线差异：`origin/main` 为 `4b22a309`，HEAD 继承 EA-058 候选 `6160fd5c`；本卡工作区叠加后相对 `origin/main` 累计涉及 `ui.py`、`test_workbench_memory.py`、EA-058 交接与本卡交接共 4 个文件。本地 `main` 引用停在旧提交 `16680d4`，本卡未改动任何 `main` 引用。
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`；新增 `docs/handoff/EA-058F-memory-replacement.md`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
