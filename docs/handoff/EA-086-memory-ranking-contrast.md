> **退修说明（EA-086F）**：本文件保留 EA-086 原始记录。其对照路线曾对全量记录重打分后二次过滤/截断，候选集与基线不保证一致；其中数字仅作为“不同候选”的反例，不再作为纯重排结论。最新交接见 `docs/handoff/EA-086F-memory-ranking-contrast.md`。

# EA-086 本地合成记忆排序对照交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-086-memory-ranking-contrast`
基线：`b1d3948`（完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`b1d3948` ← `73e1563` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e` ← `d4c1f34` ← `4260d88`
范围：仅新增隔离合成排序对照与交接；未改产品代码、EA-085 固定集、既有评测、公开集、数据、依赖、锁文件、脚本或历史归档。全程离线合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成对照评分实现、原集与冻结反例评估、失败保留、专项/相关/非 live 回归、扫描与交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 隔离排序对照 | 已完成 | 新增 `tests/unit/test_memory_ranking_contrast.py`，对照假设为“记录侧精度”（`contrast_score = |query_terms ∩ record_terms| / |record_terms|`），仅改排序公式，未接入产品 |
| 原集保留 | 已完成 | 通过 `importlib` 直接复用 EA-085 的 `TWO_RELEVANT_CASES`、`ZERO_RELEVANT_CASES`，不改写原集 |
| 评分不看标签/ID/序号/答案 | 已完成 | `contrast_score` 只接收 `query` 与 `record`，内部仅读 `_record_text`/`_terms`；单测验证改 `memory_id`、改 `tier`、反转顺序均不改变分数与选中集合 |
| 预先冻结反例 | 已完成 | 运行前固定 3 道反例：`cx1-short-mention`（短元信息记录）、`cx2-zero-generic`（零相关短泛化记录）、`cx3-meta-mention`（仅提及不回答的元记录） |
| 同口径对照 | 已完成 | 与 085 同口径：k=1/5 逐题命中数、Hit、Recall，两相关题宏平均；零相关单列、Hit/Recall 为 N/A，另报误召回 ID |
| 失败保留 | 已完成 | 原集 `q1` k=1 仍被 `q1-d3` 占据、`zero-beverage` 仍误召回、反例 `cx3-meta-mention` k=1 仍失败、`cx2-zero-generic` 仍误召回，均如实锁定 |
| 验证 | 已完成 | 专项 7 项、含 085 专项 12 项、相关回归 49 项、非 live 全量 1138 项通过；首轮全量有既有 CourseRAG 流式 AppTest 偶发超时，隔离通过 |
| 待验证 | 待 runner | runner 敏感扫描后自动提交推送、候选完整 SHA、同版双 job CI、小黄初审与固定 SHA 技术终审尚未发生 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_memory_ranking_contrast.py`。
- 基线排序：`enterprise_rag.apps.enterprise_agent.memory.select_relevant_memories`（与 085 相同，未改）。
- 对照排序：测试内 `contrast_select()` → `contrast_score()`；复用产品 `_terms`、`_record_text`、`MIN_RELEVANCE`、`_timestamp` 与相同 tier/时间戳 tie-break，仅把打分从“共享词数 / sqrt(查询词数 × 记录词数)”换成“共享词数 / 记录词数”。
- 原集来源：`_load_085_baseline()` 按文件路径加载 `tests/unit/test_memory_retrieval_distractors.py`，读取其中 `TWO_RELEVANT_CASES` 与 `ZERO_RELEVANT_CASES`。
- 指标入口：`build_contrast_report()` → `_evaluate()` → `_summarize_selected()`；输出 `original_baseline`、`original_contrast`、`counterexample_baseline`、`counterexample_contrast` 四组。
- 数据流：离线固定合成记录 → 真实/对照排序函数 → 按固定相关 ID 计算命中 → 逐题与宏平均汇总；无产品调用链改动。

## 3. 技术决策

- **对照假设（记录侧精度）**：基线用余弦式归一化，记录越长、提及查询词越多越占优，导致“仅提及不回答”的 `d3` 记录排第一。对照改为记录侧精度，惩罚附带大量无关词的记录，且不引入新超参（沿用 `MIN_RELEVANCE=0.12` 与 tie-break）。
- **为何不读标签/ID/序号/答案**：`contrast_score(query, record)` 签名不含 `relevant_ids`/`case_id`/序号；内部只用查询与记录文本（`fact_key`/`content`/`summary`）。单测用改名、换 tier、反转顺序验证不变性。
- **预先冻结反例**：在查看对照结果前写入 `COUNTEREXAMPLE_CASES`，专门探测精度打分的已知弱点（短记录高精度、零相关短泛化记录、元信息记录），不因结果修改定义。
- **允许无改善**：任务允许阴性结果；本对照在原集 k=1 有提升，但在反例上仍保留失败，故不宣称整体优于基线，也不接入产品。
- **未改 085 固定集**：直接复用 085 模块常量而非复制，避免两处漂移，并加测试锁定原集结构。
- **依据与局限**：合成样本量小（原集 4 两相关 + 2 零相关，反例 2 两相关 + 1 零相关）、中文词面场景；对照是词面启发式，不代表语义理解或线上效果。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 项目环境），离线缓存 `UV_CACHE_DIR=/private/tmp/uv-cache-full`，先执行 `uv sync --offline --locked --extra agent`。

| 检查 | 命令 | 实测结果 |
| --- | --- | --- |
| 卡面专项 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_ranking_contrast.py` | `7 passed in 0.04s`（pass 7 / fail 0） |
| 含 085 专项 | 专项 + `tests/unit/test_memory_retrieval_distractors.py` | `12 passed in 0.05s`（pass 12 / fail 0） |
| 相关回归（7 文件） | 上述两文件 + `test_tiered_memory.py`、`test_memory_context_path.py`、`test_memory_source_labels.py`、`test_memory_report_status.py`、`test_memory_sku_scope.py` | `49 passed in 11.96s`（pass 49 / fail 0） |
| 非 live 全量 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m "not live" tests` | `1 failed, 1138 passed, 40 skipped, 5 deselected, 10 subtests passed in 171.49s`；唯一失败为既有 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 超时，隔离复跑 `1 passed in 0.84s` |
| 敏感扫描 | `/tmp/scan_086.py` 7 类模式扫描新增测试文件与交接 | `scanned_files=2 patterns=7 hits=0` |
| 空白检查 | `git diff --check`（含新增文件） | 通过，无输出 |

### 原集对照（同口径，`build_contrast_report()` 实测输出）

k=1：

| 题目 | 085 基线选中 ID | 基线 Hit/Recall | 对照选中 ID | 对照 Hit/Recall |
| --- | --- | --- | --- | --- |
| `q1` | `q1-d3` | 0 / 0.0 | `q1-d3` | 0 / 0.0 |
| `q2` | `q2-r2` | 1 / 0.5 | `q2-r2` | 1 / 0.5 |
| `q3` | `q3-d3` | 0 / 0.0 | `q3-r2` | 1 / 0.5 |
| `q4` | `q4-d3` | 0 / 0.0 | `q4-r2` | 1 / 0.5 |

k=5（两排序均 4 题全部命中 2/2，宏平均 Hit `1.0`、Recall `1.0`、总命中 `8`）：

| 题目 | 085 基线选中 ID | 对照选中 ID |
| --- | --- | --- |
| `q1` | `q1-d3`, `q1-r1`, `q1-r2`, `q1-d1`, `q1-d4` | `q1-d3`, `q1-r1`, `q1-r2`, `q1-d4`, `q1-d1` |
| `q2` | `q2-r2`, `q2-r1`, `q2-d1` | `q2-r2`, `q2-r1`, `q2-d1`, `q2-d4`, `q2-d2` |
| `q3` | `q3-d3`, `q3-r2`, `q3-r1`, `q3-d1`, `q3-d4` | `q3-r2`, `q3-d3`, `q3-r1`, `q3-d4`, `q3-d1` |
| `q4` | `q4-d3`, `q4-r1`, `q4-r2`, `q4-d1`, `q4-d2` | `q4-r2`, `q4-r1`, `q4-d3`, `q4-d2`, `q4-d4` |

- k=1 宏平均：085 基线 Hit `0.25`、Recall `0.125`、总命中 `1`；对照 Hit `0.75`、Recall `0.375`、总命中 `3`。
- k=5 宏平均：两者均 Hit `1.0`、Recall `1.0`、总命中 `8`。

### 零相关对照（单列，不计入宏平均分母）

| 题目 | 基线 k=1/5 选中 ID | 对照 k=1/5 选中 ID | 误召回数 | Hit / Recall |
| --- | --- | --- | --- | --- |
| `zero-weather` | 无 | 无 | 0 | N/A |
| `zero-beverage` | `zero-beverage-d2` | `zero-beverage-d2` | 1 | N/A |

### 预先冻结反例（对照结果，失败保留）

| 题目 | k | 对照选中 ID | 命中相关数 | Hit | Recall |
| --- | --- | --- | --- | --- | --- |
| `cx1-short-mention` | 1 | `cx1-r2` | 1 | 1 | 0.5 |
| `cx1-short-mention` | 5 | `cx1-r2`, `cx1-d1`, `cx1-r1`, `cx1-d2` | 2 | 1 | 1.0 |
| `cx3-meta-mention` | 1 | `cx3-d1` | 0 | 0 | 0.0 |
| `cx3-meta-mention` | 5 | `cx3-d1`, `cx3-r1`, `cx3-d2` | 1 | 1 | 1.0 |
| `cx2-zero-generic` | 1/5 | `cx2-d1` | 0 | N/A | N/A（误召回 `cx2-d1`） |

- 反例 k=1 宏平均（仅两相关题）：Hit `0.5`、Recall `0.25`、总命中 `1`；k=5：Hit `1.0`、Recall `1.0`、总命中 `3`。
- 对照在 `cx1-short-mention` 命中 1/2，但在 `cx3-meta-mention` k=1 仍被元记录 `cx3-d1` 排第一，`cx2-zero-generic` 仍误召回短泛化记录 `cx2-d1`。

## 5. 问题与风险

- **原集 `q1` 仍失败**：对照打分下 `q1-d3` 记录侧精度仍最高，k=1 Hit=0；说明精度打分不能解决“同实体高覆盖元记录”问题。
- **零相关误召回未消除**：`zero-beverage` 与 `cx2-zero-generic` 均因共享“偏好”类泛化词被误召回，且 `cx2-d1` 这类极短记录在精度打分下会被放大。
- **反例暴露泛化风险**：记录侧精度偏向短记录，`cx3-meta-mention` 的元记录仍排第一，`cx2-zero-generic` 误召回说明不能仅靠精度替代语义相关性。
- **既有偶发超时**：非 live 全量首轮出现 CourseRAG 流式 AppTest 超时，隔离复跑通过；本轮未修改无关测试。
- **合成数据边界**：样本量小、中文词面场景、无真实用户记忆分布；结果仅作离线对照基线，不代表线上效果、真实模型采纳或 holdout。
- **未验证边界**：runner 推送后的同版双 job CI、候选完整 SHA、小黄初审、EA 技术负责人固定 SHA 终审、真实 PostgreSQL/Redis/Ollama/外部服务、live 用例与 holdout 均未验证；本对照未接入产品。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_ranking_contrast.py` 的 `contrast_score`、`contrast_select`、`COUNTEREXAMPLE_CASES`、`build_contrast_report`；再对照 `memory/service.py` 的 `_terms`、`relevance_score`、`select_relevant_memories` 与 `tests/unit/test_memory_retrieval_distractors.py`。
2. 复现顺序：先跑卡面专项，再跑含 085 专项与 7 文件相关回归，最后跑非 live 全量；如遇 CourseRAG 流式 AppTest 超时，先隔离复跑再完整复跑，并分列 pass/skip/fail。
3. 适合用户亲自做的小改动：给 `q1` 增加一条既含答案又较短的记录，观察精度打分与基线排序差异；把 `cx3-d1` 改为不含“时限”的普通归档记录，核对元记录失败是否变化；为 `contrast_score` 增加记录长度下限或对泛化词降权，比较是否能压掉 `cx2-zero-generic` 误召回，并如实记录是否有副作用。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 记录侧精度对照评分、原集复用、3 道冻结反例、同口径 k=1/5 对照与零相关单列、失败保留、专项/相关/非 live 回归、空白与敏感扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-086-memory-ranking-contrast`
- 基线提交：`b1d3948`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`b1d3948` ← `73e1563` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e` ← `d4c1f34` ← `4260d88`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_memory_ranking_contrast.py`、`docs/handoff/EA-086-memory-ranking-contrast.md`；无其他文件改动
- 敏感模式扫描：7 类模式（`sk`+`-` 后 16 位以上 slug、连字符后 16 位以上 slug、`ghp_` 后 20 位以上、`AKIA` 后 16 位、私钥标记、UUID、32 位以上长十六进制）自查 `hits=0`
- 未验证边界：runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实模型/数据库/服务、live 用例与 holdout
