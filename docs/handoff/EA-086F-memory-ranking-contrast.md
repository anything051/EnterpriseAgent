# EA-086F 记忆排序对照退修交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-086f-memory-ranking-contrast`
基线：`7a24914`（EA-086 交付；相对 `main` 的复核基线为 `b1d39484`；完整 40 位 SHA 见最终回执）
范围：仅退修原实验与交接；未改产品代码、EA-085 固定集、既有评测、公开集、数据、依赖、锁文件、脚本或历史归档。全程离线合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按退修卡重做纯稳定重排对照、补三类冻结反例、补齐指标与断言、执行验证与扫描并更新交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 单一候选来源 | 已完成 | 每题仅调用真实 `select_relevant_memories(records, query, limit=5)` 一次；基线保序，对照只对同一候选列表做稳定重排；专项测试用 monkeypatch 计数验证 12 题 = 12 次调用、`limit` 全为 5 |
| 无二次过滤/补位/截断重选 | 已完成 | `contrast_rerank` 仅 `sorted(candidates, key=contrast_score, reverse=True)`，不增删候选；专项测试构造“低于基线阈值但记录侧覆盖率高”的记录与第 6 条记录，确认不会被补入 |
| 记录侧覆盖率与边界 | 已完成 | `contrast_score = |query_terms ∩ record_terms| / |record_terms|`；仅读查询与记录文本（`fact_key`/`content`/`summary`），不读标签、ID、序号或硬编码答案；文档与测试明确其不能判定答案是否存在 |
| 不变量逐题断言 | 已完成 | 逐题断言候选多重集一致、候选对象为同一批、输入记录内容/顺序不变（含可变 list 输入）、同分保留基线次序（时间反序同分样例）、空与不足 5 条 |
| 反例冻结 | 已完成 | 保留 `cx1`-`cx3`；新增 `cx4-new-entity-rewrite`（新实体改写）、`cx5-number-no-answer`（含数字无答案）、`cx6-sync-status-answer`（同步状态本身是答案），均在运行对照前固定 |
| 指标口径 | 已完成 | 原集与反例分开；逐题给双路前后顺序、Hit/Recall@1/2/5、宏平均、返回项相关比例与分母（按实际相关数）；单列偏好与零相关误召回；明确纯重排不改变候选相关比例 |
| 退化保留 | 已完成 | `cx6` Recall@2 由基线 `1.0` 退化为对照 `0.0`；`q1`/`cx3` 的 k=1 失败、`zero-beverage`/`cx2` 零相关误召回均保留；不调题刷分 |
| 旧数字处理 | 已完成 | EA-086 旧数字来自“重打分后重新过滤并截断”的不同候选机制，仅作为不同候选的反例记录，不与本轮纯重排直接比较 |
| 待验证 | 待 runner | 候选完整 SHA、推送后同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审尚未发生 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_memory_ranking_contrast.py`。
- 候选入口（唯一）：`enterprise_rag.apps.enterprise_agent.memory.select_relevant_memories(records, query, limit=5)`，产品代码未改。
- 基线路线：直接保留 `select_relevant_memories` 返回顺序（`baseline_order`）。
- 对照路线：`contrast_rerank(baseline_candidates, query)` → `contrast_score(query, record)` → 复用产品 `_terms`、`_record_text`，仅按记录侧覆盖率降序稳定排序。
- 数据流：`ContrastCase.records` → 一次真实选择（≤5 条候选）→ 基线保序 / 对照稳定重排 → `_case_report` 逐题顺序与 k=1/2/5 指标 → `_macro` 宏平均 → `build_contrast_report` 输出原集、反例、偏好与零相关误召回。
- 原集来源：通过 `importlib` 按文件路径加载 `tests/unit/test_memory_retrieval_distractors.py`，复用 `TWO_RELEVANT_CASES` 与 `ZERO_RELEVANT_CASES`，未改写 085 固定集。

## 3. 技术决策

- **纯重排而非重选**：上一版对照对全量记录重新打分、按 `MIN_RELEVANCE` 二次过滤再取 top-k，导致候选集与基线不同，Hit@1 提升不能归因于固定候选内重排。本轮固定候选为真实基线 top-5，对照只做稳定排序，使差异只可能来自顺序。
- **稳定排序保留同分基线次序**：使用 Python 稳定排序（等价键按原候选顺序），不再用 tier/时间戳二次 tie-break；构造“对照同分但基线分数不同、时间戳与基线顺序相反”的样例锁定该行为。
- **记录侧覆盖率**：沿用 `|共享词| / |记录词|`，不加超参、不引入新阈值；其只衡量词面覆盖，不能判断答案是否存在，故新增“含数字无答案”等反例显式暴露局限。
- **反例先冻结**：新增三类反例在查看对照结果前写入；结果中 `cx6` 出现退化也照实保留，不调整题目或阈值。
- **指标口径**：Recall 一律按实际相关数（1 或 2）计算；零相关题 Hit/Recall 为 N/A 并单列误召回；返回项相关比例 = 候选内相关数 / 候选数，纯重排下两路必然相同。
- **选择依据与局限**：方案直接回应技术负责人退修要求，成本低、可复核；局限是合成样本小、中文词面场景、无真实用户记忆分布，不代表线上效果或 holdout。
- **归属**：以上为 AI 按任务卡作出的工程决定；关键范围与红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15（`uv` 项目环境），离线缓存 `UV_CACHE_DIR=/tmp/uv-cache`，执行 `uv sync --offline`（缓存内 wheel，无网络）。未使用外部服务、数据库、模型或真实凭据。

实际执行命令与结果：

1. `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_ranking_contrast.py`
   - 结果：`16 passed in 0.05s`
2. `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_ranking_contrast.py tests/unit/test_memory_retrieval_distractors.py`
   - 结果：`21 passed in 0.06s`
3. `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_memory_ranking_contrast.py tests/unit/test_memory_retrieval_distractors.py tests/unit/test_tiered_memory.py tests/unit/test_memory_context_path.py`
   - 结果：`34 passed, 6 skipped in 0.34s`（6 项跳过均因离线环境缺 `langgraph`，与本改动无关）
4. 更宽记忆测试集收集失败：离线环境未安装可选依赖 `streamlit` / `langgraph`，`test_workbench_memory.py` 等 9 个文件在收集阶段 `ModuleNotFoundError`；未修改无关测试，未联网安装。该项标为“未验证”。

### 4.1 原集逐题结果（k=1/2/5，Hit / Recall）

| 题 | 相关数 | 基线顺序 | 对照顺序 | 返回相关比例（分母） | k=1 基线→对照 | k=2 基线→对照 | k=5 基线→对照 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `q1` | 2 | `q1-d3, q1-r1, q1-r2, q1-d1, q1-d4` | `q1-d3, q1-r1, q1-r2, q1-d4, q1-d1` | 2/5 = 0.4 | 0/0.0 → 0/0.0 | 1/0.5 → 1/0.5 | 1/1.0 → 1/1.0 |
| `q2` | 2 | `q2-r2, q2-r1, q2-d1` | `q2-r2, q2-r1, q2-d1` | 2/3 = 0.6667 | 1/0.5 → 1/0.5 | 1/1.0 → 1/1.0 | 1/1.0 → 1/1.0 |
| `q3` | 2 | `q3-d3, q3-r2, q3-r1, q3-d1, q3-d4` | `q3-r2, q3-d3, q3-r1, q3-d4, q3-d1` | 2/5 = 0.4 | 0/0.0 → 1/0.5 | 1/0.5 → 1/0.5 | 1/1.0 → 1/1.0 |
| `q4` | 2 | `q4-d3, q4-r1, q4-r2, q4-d1, q4-d2` | `q4-r2, q4-r1, q4-d3, q4-d2, q4-d1` | 2/5 = 0.4 | 0/0.0 → 1/0.5 | 1/0.5 → 1/1.0 | 1/1.0 → 1/1.0 |
| `zero-weather` | 0 | 空 | 空 | 0/0 = N/A | N/A | N/A | N/A |
| `zero-beverage` | 0 | `zero-beverage-d2` | `zero-beverage-d2` | 0/1 = 0.0 | N/A | N/A | N/A |

原集正例宏平均（4 题，含 2 相关题）：

| k | 基线 Hit / Recall（总命中） | 对照 Hit / Recall（总命中） |
| --- | --- | --- |
| 1 | 0.25 / 0.125（1） | 0.75 / 0.375（3） |
| 2 | 1.0 / 0.625（5） | 1.0 / 0.75（6） |
| 5 | 1.0 / 1.0（8） | 1.0 / 1.0（8） |

### 4.2 冻结反例逐题结果

| 题 | 相关数 | 基线顺序 | 对照顺序 | 返回相关比例（分母） | k=1 基线→对照 | k=2 基线→对照 | k=5 基线→对照 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `cx1-short-mention` | 2 | `cx1-d1, cx1-r2, cx1-r1, cx1-d2` | `cx1-r2, cx1-d1, cx1-r1, cx1-d2` | 2/4 = 0.5 | 0/0.0 → 1/0.5 | 1/0.5 → 1/0.5 | 1/1.0 → 1/1.0 |
| `cx2-zero-generic` | 0 | `cx2-d1` | `cx2-d1` | 0/1 = 0.0 | N/A | N/A | N/A |
| `cx3-meta-mention` | 1 | `cx3-d1, cx3-r1, cx3-d2` | `cx3-d1, cx3-r1, cx3-d2` | 1/3 = 0.3333 | 0/0.0 → 0/0.0 | 1/1.0 → 1/1.0 | 1/1.0 → 1/1.0 |
| `cx4-new-entity-rewrite` | 1 | `cx4-r1, cx4-d1, cx4-d3, cx4-d2` | `cx4-r1, cx4-d3, cx4-d2, cx4-d1` | 1/4 = 0.25 | 1/1.0 → 1/1.0 | 1/1.0 → 1/1.0 | 1/1.0 → 1/1.0 |
| `cx5-number-no-answer` | 2 | `cx5-d1, cx5-r2, cx5-r1, cx5-d2` | `cx5-r2, cx5-r1, cx5-d1, cx5-d2` | 2/4 = 0.5 | 0/0.0 → 1/0.5 | 1/0.5 → 1/1.0 | 1/1.0 → 1/1.0 |
| `cx6-sync-status-answer` | 1 | `cx6-d1, cx6-r1, cx6-d4, cx6-d2, cx6-d3` | `cx6-d1, cx6-d3, cx6-r1, cx6-d2, cx6-d4` | 1/5 = 0.2 | 0/0.0 → 0/0.0 | 1/1.0 → 0/0.0 | 1/1.0 → 1/1.0 |

反例正例宏平均（5 题）：

| k | 基线 Hit / Recall（总命中） | 对照 Hit / Recall（总命中） |
| --- | --- | --- |
| 1 | 0.2 / 0.2（1） | 0.6 / 0.4（3） |
| 2 | 1.0 / 0.8（5） | 0.8 / 0.7（5） |
| 5 | 1.0 / 1.0（7） | 1.0 / 1.0（7） |

### 4.3 误召回与不变量

- 偏好误召回（k=5，双路相同）：`q2` → `q2-d1`；`zero-beverage` → `zero-beverage-d2`。
- 零相关误召回（k=5，双路相同）：`zero-weather` → 无；`zero-beverage` → `zero-beverage-d2`；反例 `cx2-zero-generic` → `cx2-d1`。
- **纯重排不能改变全候选相关比例**：所有题双路候选多重集一致，返回项相关比例与分母逐题相同（`q1` 2/5、`q2` 2/3、`q3` 2/5、`q4` 2/5、`zero-weather` 0/0、`zero-beverage` 0/1；`cx1` 2/4、`cx2` 0/1、`cx3` 1/3、`cx4` 1/4、`cx5` 2/4、`cx6` 1/5）。
- **保留退化**：`cx6-sync-status-answer` Recall@2 由 1.0 降为 0.0；`q1`、`cx3` k=1 仍为 0；零相关误召回未消除。未因此调题或改阈值。

### 4.4 旧数字定位

EA-086 旧对照数字（原集 k=1 Hit 0.75 / Recall 0.375、k=5 Hit 1.0 / Recall 1.0）来自“全量记录重打分后按 `MIN_RELEVANCE` 二次过滤再取 top-k”的路线，候选集与基线不保证一致；本轮只作为“不同候选”的反例保留，不作为纯重排结论或回归基线。

## 5. 问题与风险

- **记录侧覆盖率的本质局限**：无法判断记录是否真的包含答案；`cx5-number-no-answer`（数字是更新次数/编号）与 `cx6-sync-status-answer`（状态本身就是答案）分别暴露“有数字无答案”和“元状态可能是答案”两类误判。
- **重排可能退化**：`cx6` 在 k=2 出现 Recall 退化，说明词面覆盖重排会压掉真实答案记录；结果已保留，不宣称整体优于基线。
- **既有失败未解决**：`q1`、`cx3` k=1 仍被元记录占据；`zero-beverage`、`cx2` 零相关误召回仍在。
- **样本与场景边界**：原集 4 正例 + 2 零相关，反例 5 正例 + 1 零相关；均为合成中文词面场景，不代表真实用户记忆分布、线上效果或 holdout。
- **环境依赖**：离线环境缺可选依赖 `streamlit` / `langgraph`，更宽记忆测试集未能完整收集；已执行的专项与相关测试均通过。
- **未验证边界**：runner 推送后的候选完整 SHA、同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审、真实 PostgreSQL/Redis/Ollama/外部服务、live 用例与 holdout 均未验证；本对照未接入产品。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_ranking_contrast.py` 的 `contrast_score`、`contrast_rerank`、`baseline_candidates`、`COUNTEREXAMPLE_CASES`、`build_contrast_report` 与逐题期望表；再对照 `memory/service.py` 的 `select_relevant_memories`、`relevance_score`、`_terms`、`_record_text` 及 085 固定集。
2. 复现顺序：按第 4 节先跑卡面专项，再跑含 085 专项与 4 文件相关回归；如需更宽回归，先补装可选依赖再运行，并分列 pass/skip/fail。
3. 适合用户亲自做的小改动：把 `cx5-d1` 中的“编号 120”改为不含查询词的普通编号，观察记录侧覆盖是否仍误排；在 `cx6` 中把状态答案改短或补充“状态”同义词，核对 Recall@2 退化是否变化；为 `contrast_score` 增加记录长度下限或对泛化词降权，记录是否能压掉 `zero-beverage` 误召回及副作用。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 纯稳定重排对照、单一真实候选调用、三类新增冻结反例、逐题顺序与 k=1/2/5 指标/宏平均/返回相关比例、偏好与零相关误召回单列、退化保留、专项与相关测试、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-086f-memory-ranking-contrast`
- 基线提交：`7a24914`（相对 `main` 复核基线 `b1d39484`；完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`7a24914` ← `b1d39484` ← `73e1563` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e` ← `d4c1f34`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `tests/unit/test_memory_ranking_contrast.py`；新增 `docs/handoff/EA-086F-memory-ranking-contrast.md`；在 `docs/handoff/EA-086-memory-ranking-contrast.md` 顶部加退修说明；无其他文件改动
- 敏感模式扫描：待最终自查（见最终回执）
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实模型/数据库/服务、live 用例与 holdout
