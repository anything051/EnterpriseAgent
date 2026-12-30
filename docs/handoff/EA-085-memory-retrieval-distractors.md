# EA-085 本地合成记忆检索干扰对照交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-085-memory-retrieval-distractors`
基线：`73e1563d`（完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`73e1563d` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e` ← `d4c1f346` ← `4260d88a` ← `cf57803b`
范围：仅新增隔离合成检索回归与本交接；未改产品代码、既有评测、公开集、数据、依赖、锁文件、脚本或历史归档。全程断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成合成集、指标与失败保留、专项/相关/非 live 全量回归、扫描与交接；任务方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 隔离合成回归 | 已完成 | 新增 `tests/unit/test_memory_retrieval_distractors.py`，直接调用真实 `select_relevant_memories`，不 mock、不改排序 |
| 业务近似干扰与两条相关记忆 | 已完成 | 4 道两相关题（库存/值班、回答风格/输出格式、盘点时限/值班、库存/补货），每题固定 2 条相关 ID、4 条业务近似干扰 |
| 零相关对照 | 已完成 | 2 道零相关题单列：`zero-weather` 无命中；`zero-beverage` 暴露 1 条误召回 |
| 指标 | 已完成 | 逐题统计 k=1/5 命中数、Hit、Recall，并对 4 道两相关题计算宏平均；零相关不计入分母、Hit/Recall 记为 N/A |
| 人工可核反例 | 已完成 | `q2` 在 k=1 只命中 1/2 条相关记忆：`hits=1`、`Hit=1`、`Recall=0.5`；另有独立 helper 反例测试 |
| 失败保留 | 已完成 | 保留并锁定 k=1 硬干扰排在相关记忆前的 3 题失败，以及 `zero-beverage` 的误召回，不为得分调整排序 |
| 验证 | 已完成 | 专项 5 项、相关回归 42 项、非 live 全量复跑 1132 项通过；首轮全量有既有 CourseRAG 流式 AppTest 偶发超时，隔离与复跑通过 |
| 待验证 | 待 runner | runner 敏感扫描后自动提交推送、候选完整 SHA、同版双 job CI、小黄初审与固定 SHA 技术终审尚未发生 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_memory_retrieval_distractors.py`。
- 被测函数：`src/enterprise_rag/apps/enterprise_agent/memory/service.py` 的 `select_relevant_memories(records, query, limit=...)`；每题使用固定 `MemoryItem` 记录池，返回按当前实现排序后的真实结果。
- 指标入口：`build_retrieval_report()` → `_case_metrics()` → `_summarize_selected()`；分别产出 `two_relevant`、`zero_relevant`、`macro_hit`、`macro_recall`。
- 固定相关 ID：`q1-r1/q1-r2`、`q2-r1/q2-r2`、`q3-r1/q3-r2`、`q4-r1/q4-r2`；其余均为干扰或零相关对照记录。
- 数据流：离线固定合成记录 → 真实 `select_relevant_memories` → 按固定相关 ID 计算命中 → 逐题与宏平均汇总；无产品调用链改动。

## 3. 技术决策

- **逐题隔离记录池**：每道题使用自己的 6 条合成记忆，避免跨题同文重复导致相关 ID 归属不清；同时保留同一业务域内的跨区域、跨 SKU、同实体无答案硬干扰。
- **固定 ID 与时间戳**：相关 ID 在运行前写死，记录时间固定，保证排序与指标可复现；不依赖随机数、外部数据或 holdout。
- **指标口径**：两相关题 `Hit@k = 1`（至少命中 1 条相关），`Recall@k = 命中相关数 / 2`；宏平均只对两相关题求平均。零相关题单列，Hit/Recall 为 N/A，另报误召回 ID。
- **保留失败**：`q1/q3/q4` 的“同实体但无答案”硬干扰在 k=1 排第一，导致 Hit=0；`zero-beverage` 因词面重叠误召回 `zero-beverage-d2`。测试锁定这些当前行为，作为后续改进前基线，不改排序参数。
- **未改产品与既有评测**：本卡只新增测试与交接，避免把合成对照混入公开集或历史评测结果。
- **依据与局限**：词面相关性对“提到实体但无答案”的记忆缺少语义区分，这是本轮暴露的真实局限；合成数据不能替代真实用户记忆分布或线上效果。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 项目环境），断网缓存 `UV_CACHE_DIR=/private/tmp/uv-cache-full`，先执行 `uv sync --offline --locked --extra agent`。

| 检查 | 命令 | 实测结果 |
| --- | --- | --- |
| 卡面专项 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_retrieval_distractors.py` | `5 passed, 3 warnings in 0.02s`（pass 5 / fail 0） |
| 相关回归（6 文件） | 专项 + `test_tiered_memory.py`、`test_memory_context_path.py`、`test_memory_source_labels.py`、`test_memory_report_status.py`、`test_memory_sku_scope.py` | `42 passed in 11.81s`（pass 42 / fail 0） |
| 非 live 全量首轮 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1131 passed, 40 skipped, 5 deselected, 10 subtests passed in 176.28s`；失败为既有 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15 秒超时 |
| 失败隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.90s` |
| 非 live 全量复跑 | 同全量命令 | `1132 passed, 40 skipped, 5 deselected, 10 subtests passed in 148.82s`（pass 1132 / fail 0） |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描 | 对本次新增文件扫描 7 类模式 | 自查 `hits=0`（详见第 8 节） |

### 逐题指标（来源：`build_retrieval_report()` 实测输出）

| k | 题目 | 选中 ID（按实际返回顺序） | 命中相关数 | Hit | Recall |
| --- | --- | --- | --- | --- | --- |
| 1 | `q1` | `q1-d3` | 0 | 0 | 0.0 |
| 1 | `q2` | `q2-r2` | 1 | 1 | 0.5 |
| 1 | `q3` | `q3-d3` | 0 | 0 | 0.0 |
| 1 | `q4` | `q4-d3` | 0 | 0 | 0.0 |
| 5 | `q1` | `q1-d3`, `q1-r1`, `q1-r2`, `q1-d1`, `q1-d4` | 2 | 1 | 1.0 |
| 5 | `q2` | `q2-r2`, `q2-r1`, `q2-d1` | 2 | 1 | 1.0 |
| 5 | `q3` | `q3-d3`, `q3-r2`, `q3-r1`, `q3-d1`, `q3-d4` | 2 | 1 | 1.0 |
| 5 | `q4` | `q4-d3`, `q4-r1`, `q4-r2`, `q4-d1`, `q4-d2` | 2 | 1 | 1.0 |

- k=1 宏平均：Hit `0.25`、Recall `0.125`、总命中 `1`。
- k=5 宏平均：Hit `1.0`、Recall `1.0`、总命中 `8`。
- 人工可核反例：`q2` k=1 的相关 ID 为 `q2-r1/q2-r2`，实际只选中 `q2-r2`，因此 `hits=1`、`Hit=1`、`Recall=0.5`。

### 零相关对照（单列，不计入宏平均分母）

| 题目 | k | 选中 ID | 误召回数 | Hit / Recall |
| --- | --- | --- | --- | --- |
| `zero-weather` | 1 | 无 | 0 | N/A |
| `zero-weather` | 5 | 无 | 0 | N/A |
| `zero-beverage` | 1 | `zero-beverage-d2` | 1 | N/A |
| `zero-beverage` | 5 | `zero-beverage-d2` | 1 | N/A |

## 5. 问题与风险

- **真实排序局限**：`q1-d3`、`q3-d3`、`q4-d3` 只是“提到同实体/同主题但未给答案”的记忆，却在 k=1 排第一；说明当前词面打分不能区分“提及”与“可回答”，k=1 Hit 因此为 0.25。
- **零相关误召回**：`zero-beverage` 在 k=1/5 均返回 `zero-beverage-d2`（用户偏好销售周报），说明共享“用户/偏好”等词即可越过阈值；零相关场景需单独监控误召回。
- **k=5 仍有干扰**：4 道两相关题虽都命中 2/2 相关记忆，但 top-5 同时含 1–3 条干扰；`q2` 只返回 3 条，其余干扰低于阈值。不能据此宣称精排或上下文纯净度已达标。
- **既有偶发超时**：非 live 全量首轮出现 CourseRAG 流式 AppTest 15 秒超时，隔离与复跑通过；本轮未修改无关测试。
- **合成数据边界**：样本量小（4 道两相关 + 2 道零相关）、中文词面场景、无真实用户记忆分布；结果仅作为离线回归基线，不代表线上效果、真实模型采纳或 holdout。
- **未验证边界**：runner 推送后的同版双 job CI、候选完整 SHA、小黄初审、EA 技术负责人固定 SHA 终审、真实 PostgreSQL/Redis/Ollama/外部服务、live 用例与 holdout 均未验证。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_retrieval_distractors.py` 的 `TWO_RELEVANT_CASES`、`ZERO_RELEVANT_CASES`、`_summarize_selected` 与 `build_retrieval_report`；再对照 `memory/service.py` 的 `_terms`、`relevance_score`、`select_relevant_memories`。
2. 复现顺序：先跑卡面专项，再跑 6 文件相关回归，最后跑非 live 全量；如遇 CourseRAG 流式 AppTest 超时，先隔离复跑再完整复跑，并分列 pass/skip/fail。
3. 适合用户亲自做的小改动：把 `q1-d3` 改成不含“安全库存/值班负责人”的普通盘点记录，观察 k=1 Hit 是否变化；在 `zero-beverage` 增加一条真正的饮品偏好，确认它从零相关组移出后指标分母如何变化；为 `q2` 增加一条明确提到“格式”但不含答案的干扰，核对 Recall@1 与误召回记录是否按预期更新。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 合成记忆集与固定相关 ID、业务近似硬干扰、零相关对照、Hit/Recall 与宏平均、人工反例、失败保留、专项/相关/非 live 回归、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-085-memory-retrieval-distractors`
- 基线提交：`73e1563d`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`73e1563d` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e` ← `d4c1f346` ← `4260d88a` ← `cf57803b`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_memory_retrieval_distractors.py`、`docs/handoff/EA-085-memory-retrieval-distractors.md`；无其他文件改动
- 敏感模式扫描：7 类模式（`sk`+`-` 后 16 位以上 slug、连字符后 16 位以上 slug、`ghp_` 后 20 位以上、`AKIA` 后 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实模型/数据库/服务、live 用例与 holdout
