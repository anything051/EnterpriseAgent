# EnterpriseAgent 技术证据索引（公开仓可复核）

> 用途：汇总 EnterpriseAgent 当前公开仓中可复核的技术证据，供 EA 技术审查与后续接手使用。本文只做索引，不新增实验，不改运行时代码、数据、既有文档或论文数字。
>
> 覆盖范围：EA-001～EA-012 当前公开仓合并口径（含 EA-011H / EA-012F 退修）；基准 main 为 `7894bba0a199c48eda990f11c42c1c8a262d9845`（EA-012F 合并版）。
>
> 读取边界：只引用仓内公开文档、归档结果、测试与发行配置；不引用 `tasks/review/` 私有回执、个人求职材料或负责人信息，不接触 holdout、真实敏感数据或付费服务。来源路径均为仓库根相对路径。
>
> 证据等级：
> - **真实运行**：有仓内归档运行输出、仓内实测报告或真实服务运行记录支持的结果；若使用合成标签、合成数据或受控样本，在“未验证边界”中单列。配置、脚本或替身断言本身不构成真实运行。
> - **归档重算**：不重跑模型/SQL，只对已归档记录做离线复算或回放。
> - **静态配置 / 实现口径**：只说明仓库配置、脚本、测试或文档定义了哪些检查或默认值，不证明对应作业或路径已实际运行。
> - **合成替身**：真实项目代码配合进程内假对象、固定向量或合成输入运行，不等同于真实外部服务。
> - **归档静态分析**：只读已归档记录做 AST / 表达式级静态判定，不执行 SQL、不重跑模型；不等同于运行时验证。
> - **独立合成场景离线对照**：人工构造合成场景并预先固定独立真值，只读静态审计后离线对照；不代表真实业务分布或线上效果。

## 1. 032 SQL 偏差分析（EA-004F）

来源文档：[`docs/enterprise/032-sql-deviation.md`](032-sql-deviation.md)。该分析只读 2026-12-18 已归档的 032 两组模型运行，不执行归档 SQL、不调用模型。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 032 开发集题量 | 44 题（36 可答 + 8 拒答探针） | `enterprise-multi-agent-v032`，`split=development` | `docs/enterprise/032-sql-deviation.md:13-22` | 归档重算 | 单轮开发集；无 holdout、重复实验或置信区间 |
| strong-model / baseline | 总正确 38/44；SQL 执行正确 28/28 | 总正确以 44 题为分母；SQL 执行正确以 28 道 SQL 可执行题为分母 | `docs/enterprise/032-sql-deviation.md:37-42` | 归档重算 | 未重跑模型或 SQL；不代表当前代码新结果 |
| strong-model / multi_agent | 总正确 40/44；SQL 执行正确 25/28 | 同上 | `docs/enterprise/032-sql-deviation.md:37-42` | 归档重算 | 同上；不能据此作因果结论 |
| local-qwen3.5-9b / baseline | 总正确 33/44；SQL 执行正确 22/28 | 同上 | `docs/enterprise/032-sql-deviation.md:37-42` | 归档重算 | 同上 |
| local-qwen3.5-9b / multi_agent | 总正确 37/44；SQL 执行正确 21/28 | 同上 | `docs/enterprise/032-sql-deviation.md:37-42` | 归档重算 | 同上 |
| 四臂错误记录（去重） | 28 条模型×臂×题号错误记录（strong 10、local 18）；按臂为 strong baseline 6、strong multi_agent 4、local baseline 11、local multi_agent 7 | 四臂 44 题，按 `(model, arm, case_id)` 去重；同一题号可跨模型/臂重复出现 | `docs/enterprise/032-sql-deviation.md:50-60` | 归档重算 | 不是 28 个不同题号；`extra_filter`、`join_error` 与全部 `wrong_metric` 为 AI 人工判读，不是程序可核事实或独立金标 |
| 分类累计（多标签重复计） | 37 个标签（strong 12、local 25） | 按错误记录标签累计，不等于错误记录数 | `docs/enterprise/032-sql-deviation.md:52-60` | 归档重算；部分类别为人工判读 | 不能写成“37 条错误记录”，也不能换算成正确率 |
| 分类明细 | `unsupported_answer` 12、`multi_column` 10、`wrong_metric` 7、`extra_filter` 4、`join_error` 2、`insufficient_evidence` 2 | 37 个标签累计 | `docs/enterprise/032-sql-deviation.md:52-60` | 归档重算；部分类别为人工判读 | 同上；人工归因需按证据指纹复核 |
| 37 与 28 的差额 | 9 个额外标签 | 7 条多标签错误记录：其中 local baseline `mixed-03` 为 4 标签、贡献 3 个额外标签，其余 6 条多标签错误记录各为 2 标签、各贡献 1 个 | `docs/enterprise/032-sql-deviation.md:52-60` | 归档重算 | 9 是标签重复计数差额，不是额外错误记录数 |

口径澄清：

- **28 条是模型×臂×题号错误记录数，37 是分类标签累计数**；同一题号可出现在不同模型或臂，多标签不会重复计入 28，但会重复计入 37，因此不能把 28 写成“28 个不同题号”，也不能把 37 写成错误记录总数。
- 严格匹配忽略列别名和行顺序，但多出列会改变行值多重集；`actual_rows=null`（未记录）、`actual_rows=[]`（真实零行）与一行全 `NULL` 在三层口径中分开记录。
- `extra_filter`、`join_error` 与全部 `wrong_metric` 属于 AI 对归档 SQL 的人工判读（`manual_review`）；程序可核部分（含 `same_shape_values_differ`）另列，不能把人工判读当作独立金标。
- 未重跑模型或 SQL；以上数字只描述 2026-12-18 单轮 44 题开发集归档，不能宣称偏差已修复、准确率提升或可泛化。

## 2. 分级记忆同库重开（EA-005）

来源文档：[`docs/enterprise/033-memory-reopen.md`](033-memory-reopen.md)。验证对象是本地 SQLite 的正常关闭与顺序重开，不是进程/系统崩溃恢复。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 新增重开测试 | 9/9 passed | `tests/unit/test_memory_reopen.py` 全部用例；临时目录真实 SQLite + 合成数据 | `docs/enterprise/033-memory-reopen.md:70-88` | 真实运行（本地真实 SQLite + 合成数据） | 不覆盖崩溃、断电、WAL 未完成、并发、损坏或系统重启 |
| 相邻记忆回归 | 22 passed，2 skipped | `test_memory_reopen.py` + `test_tiered_memory.py` 共 24 项；2 个跳过来自既有 LangGraph 可选路径 | `docs/enterprise/033-memory-reopen.md:79-88` | 真实运行（本地 SQLite + 合成数据） | 2 个 LangGraph 路径因未安装可选依赖而未验证 |

覆盖项与边界：

- 覆盖情景/语义记忆恢复及来源字段、冲突历史与有效值、过期不注入、跨 owner 读删隔离、重复写幂等、删除后重开不复现、工作记忆与持久层分离、独立进程顺序重开、应用生命周期重开。
- 独立进程用例只证明“写进程正常关闭退出后，另一 Python 进程可重开读取”；`TestClient` 用例只证明应用正常关闭后的重开。
- 未验证：进程崩溃、`SIGKILL`、异常退出、断电、磁盘 I/O 失败、WAL 未 checkpoint/损坏、并发写与并发重开、跨机器共享文件、操作系统/容器重启、schema 迁移、备份恢复、加密、真实用户数据与长期性能。

## 3. 语义缓存服务层隔离（EA-006F）

来源文档：[`docs/enterprise/035-cache-isolation.md`](035-cache-isolation.md)。本轮使用进程内 `MemoryRedis`、合成 store/embedding/chat/reranker/judge 和固定向量，不连接真实 Redis、模型或 HTTP。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 单因素隔离矩阵 | 7 个因素：app、collection、知识版本、profile、检索配置 `k`、检索模式、重排器；变化后首次均 `cache_hit=False` 并产生新 `answer_id`，重复查询命中新内容 | 7 个服务层单因素矩阵用例 | `docs/enterprise/035-cache-isolation.md:27-67` | 合成替身 | 真实 Redis、真实 embedding、真实 HTTP 端到端、并发与多实例均未验证 |
| 同作用域同配置正对照 | 首次未命中、二次命中；`top_chunks` 仅调用 1 次 | 1 个正对照用例 | `docs/enterprise/035-cache-isolation.md:31,67` | 合成替身 | 非真实 Redis/HTTP 链路 |
| 误命中（false hit） | 1/1 | 1 个受控反义问句；固定向量与规范问句余弦 0.98 ≥ 阈值 0.92，返回旧“上限”答案，违背独立的“下限”预期 | `docs/enterprise/035-cache-isolation.md:69-81` | 合成替身 | 固定合成向量不代表真实 embedding 分布；不是真实误命中率 |
| 漏命中（false miss） | 1/1 | 1 个受控同义问句；固定向量与规范问句余弦 0.90 < 阈值 0.92，未命中后重生成且答案正确 | `docs/enterprise/035-cache-isolation.md:69-81` | 合成替身 | 阴性结果如实保留；不是真实漏命中率，未调阈值续命 |
| 越界复用（out-of-scope reuse） | 0/7 | 7 个服务层单因素矩阵用例；变化后复用旧答案/引用/证据或返回非请求作用域证据的计数 | `docs/enterprise/035-cache-isolation.md:73-81` | 合成替身 | 不能外推真实 Redis/HTTP 跨作用域隔离或并发一致性 |
| 隔离测试 | 12/12 passed；相邻回归 19/19 passed | `test_cache_isolation.py` 12 项；加 `test_redis_features.py` 共 19 项，无跳过 | `docs/enterprise/035-cache-isolation.md:106-116` | 合成替身 | 同上；真实服务未接入 |

金标口径：误命中/漏命中按“独立预期、实际返回、`cache_hit` 状态”三者联合判定；冷缓存先核对各问法正确答案，再预热规范问句。阈值边界（`0.92` 闭区间及可配置阈值）另测，不参与三类计数。EA-006 旧的直接缓存层单问句口径已被本服务层金标取代，不得混用。

## 4. SQL 证据审阅修复（EA-007）

来源文档：[`docs/enterprise/032-sql-evidence-review.md`](032-sql-evidence-review.md)。本轮只改 `ReviewAgent` 的证据形态判定，测试使用合成 `ToolOutcome`。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 修复前红灯 | 17 failed，4 passed | `tests/unit/test_sql_evidence_review.py` 的 21 个参数化用例；退出码 1 | `docs/enterprise/032-sql-evidence-review.md:56-64` | 合成替身 | 未连接真实业务数据库；合成结果不代表真实返回形态 |
| 修复后绿灯 | 35 passed | `test_sql_evidence_review.py` + `test_multi_agent_orchestration.py`；退出码 0，无跳过 | `docs/enterprise/032-sql-evidence-review.md:66-74` | 合成替身 | 同上；原离线报告未覆盖 holdout 或 CI，不据此断言项目整体未进行 CI 验证 |
| 新增参数化用例 | 21 | 8 个缺字段/畸形、4 个全 NULL、1 个合法零行、4 个有效值正例、4 个混合证据 | `docs/enterprise/032-sql-evidence-review.md:74` | 合成替身 | 仅覆盖证据形态，不覆盖 SQL 语义 |

判定规则（只判证据形态）：

| SQL 结果形态 | 判定 | 说明 |
| --- | --- | --- |
| `data` 非映射、缺 `rows`、`rows` 非列表、行非映射 | `unsupported` | 畸形结构不作为业务证据 |
| `rows=[]` | `unsupported` | 真实零行；不推导“数量为 0” |
| 行全 `None` 或空映射 | `unsupported` | 无可用非空业务值 |
| 至少一个非 `None` 值（含 `0`、`False`、部分 NULL） | `supported` | 仅说明存在有效值形态，不代表 SQL 语义正确 |
| 工具 `status=failed/rejected` | 保持 `failed/rejected` | 不把失败状态改写成空行或支持 |

未验证边界：真实数据库返回形态、SQL 语义正确性（连接、过滤、聚合、列含义）、`outcome.row_count` 与 `len(rows)` 一致性，以及原离线报告未覆盖的 holdout、外部服务与 CI；不据此断言项目整体未进行 CI 验证。

## 5. SQL 提示契约（EA-008F）

来源文档：[`docs/enterprise/032-sql-prompt.md`](032-sql-prompt.md)。本轮只改共享提示文本与离线契约测试，未调用真实模型。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 共享契约 | 4 项：限定投影、区分在库与可用、全部工单不擅加过滤、按型号条件关联 | `SQL_CONTRACT_RULES` 共 4 条，拼入生成与修复共享的 `SQL_SYSTEM` | `docs/enterprise/032-sql-prompt.md:19-26,43-53` | 合成替身（离线契约测试） | 契约通过不代表模型遵循或准确率提升 |
| 型号关联规则 | 单表可答时不 JOIN；仅跨表库存/销售等场景按 `product_id` JOIN | 4 类问题判定表（单表型号、跨表库存、跨表销售、任意型号） | `docs/enterprise/032-sql-prompt.md:28-37` | 合成替身 | 提示是软约束；未做结果层强制校验 |
| 契约测试 | 21 passed；相邻回归 41 passed | 契约测试 + 多智能体编排；相邻回归另含 Text2SQL 与模型适配器；无跳过 | `docs/enterprise/032-sql-prompt.md:80-94` | 合成替身 | 未调用真实模型；未重跑 44 题开发集；无新准确率/误答率/`multi_column` 计数 |

结论边界：四项契约只证明生成与修复路径收到同一份提示文本；不得写成“44 题已重跑”“准确率已提升”或“SQL 偏差已修复”。

## 6. 归档 SQL 审阅回放（EA-009F / EA-009G 当前仓内合并口径）

来源文档：[`docs/enterprise/032-sql-review-replay.md`](032-sql-review-replay.md) 与测试 [`tests/unit/test_sql_review_replay.py`](../../tests/unit/test_sql_review_replay.py)。本节按当前仓内 EA-009F / EA-009G 合并文档汇总；EA-009 原候选数字不作为本索引口径。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 四臂记录 | 176 = 44 题 × 4 臂；144 可答 + 32 拒答探针 | 2 个模型 × `baseline` / `multi_agent`；44 题开发集 | `docs/enterprise/032-sql-review-replay.md:78-89` | 归档重算 | `baseline` 无审阅链，全部不计迁移 |
| `multi_agent` 守恒 | 88 = 27 合法排除 + 61 `business_sql` 候选；61 可重判 + 0 不可判 | 两模型各 44 条 `multi_agent`；按题号与 trace 对齐 | `docs/enterprise/032-sql-review-replay.md:91-105` | 归档重算 | 未重跑模型或 SQL；不能把 61 当整题数 |
| 意图分布 | `sql` 48、`mixed` 13、`knowledge` 19、`out_of_scope` 8 | 88 条 `multi_agent`；48 + 13 = 61 个候选，19 + 8 = 27 个合法排除 | `docs/enterprise/032-sql-review-replay.md:99-101` | 归档重算 | 只校验归档 trace 与固定映射一致，未重新调用路由模型 |
| 字段状态 | 完整 60；真实空列表 1；缺失 0；冲突 0；`null` 未记录 0 | 61 条 `business_sql` 候选；真实空列表为 local `mixed-03` 的 `actual_rows=[]` | `docs/enterprise/032-sql-review-replay.md:103-115` | 归档重算 | `null` 未记录 0 指因关键证据缺失或为 `null` 而不能重判的条数为 0，不是指归档中没有 `actual_rows=null`；`null` 不伪作 `[]`；真实数据库返回形态未验证 |
| 迁移矩阵 | `supported→unsupported` 1；`unsupported→supported` 0；不变 60；不可重判 0；其他 0 | 61 条可重判候选，矩阵合计 61 | `docs/enterprise/032-sql-review-replay.md:117-135` | 归档重算 | 只表示审阅证据形态判定迁移，不是整题正确率变化 |
| 精确状态对 | `supported→supported` 57；`failed→failed` 3；`supported→unsupported` 1 | 61 条候选 | `docs/enterprise/032-sql-review-replay.md:129-135` | 归档重算 | 失败状态不等于空行；未调用不等于失败 |
| 失败状态 | 3 条 `failed→failed`：strong `refuse-08`，local `refuse-07` / `refuse-08`；这 3 条的 `actual_rows` 实为 `null` | 61 条候选中的失败状态对；`failed` 状态不要求行列表，仍可回放 | `docs/enterprise/032-sql-review-replay.md:131`；`docs/evaluation_runs/enterprise/032-multi-agent/strong-model/cases.json:2584-2586`；`docs/evaluation_runs/enterprise/032-multi-agent/local-qwen3.5-9b/cases.json:2894-2896,2944-2946` | 归档重算 | 不把 `failed` 当作真实空行，也不把这 3 条计入 `null` 未记录或不可重判 |
| 未调用 / 排除 | 27 条合法排除（`knowledge_only` 19、`out_of_scope_no_execute` 8）；`baseline` 88 条均无审阅链、不计迁移 | 88 条 `multi_agent`；88 条 `baseline` | `docs/enterprise/032-sql-review-replay.md:80-101` | 归档重算 | 排除项不是“0 行 SQL”；不进入迁移分母 |
| 真实空行与唯一迁移 | 真实空列表 1/61；唯一迁移为 local `multi_agent` `mixed-03`，`supported→unsupported` | local `mixed-03` 的 `actual_rows=[]`、`rows=0`；旧审阅 `supported`，新审阅 `unsupported` | `docs/enterprise/032-sql-review-replay.md:103-115,133-135` | 归档重算 | 未重跑模型/SQL；不能外推其他空结果 |

口径区别：回放中的“`null` 未记录 0”和“不可重判 0”表示没有候选因关键证据缺失或为 `null` 而无法重判；3 条 `failed→failed` 的 `actual_rows` 虽实为 `null`，但 `failed` 状态本身即可回放，不计入 `null` 未记录或不可重判。真实空列表 1 条仍单列，不能与 `null` 混同。

与 EA-004 的口径隔离：

- EA-004 分析四臂错误记录与语义偏差标签；本节只回放两模型 `multi_agent` 臂的 `business_sql` 证据形态判定。
- EA-004 的分母是四臂模型×臂×题号错误记录/标签；本节迁移分母是 61 条 `business_sql` 候选。**28 条模型×臂×题号错误记录、37 个标签与 61 条候选、1/0/60/0/0 迁移不得相加、相减或换算。**
- 两节都使用 032 单轮 44 题开发集归档，均未重跑模型/SQL、无 holdout、无多轮重复或置信区间。

## 7. SQL 指标自引用离线审计（EA-011H）

来源文档：[`docs/enterprise/sql-metric-audit.md`](sql-metric-audit.md)。该审计只读 032 开发集归档，按 SQL 表达式的 AST 除法节点静态判定，不执行归档 SQL、不连接数据库/Ollama、不重跑模型、未启用运行时拦截。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 归档样本 | 176 条（44 题 × 2 模型 × 2 臂） | 032 开发集逐模型×臂案例记录；strong / local 各 88 条 | `docs/enterprise/sql-metric-audit.md:92-106` | 归档静态分析 | 单轮开发集；无 holdout、重复实验或置信区间；未执行 SQL |
| 带 SQL 可解析 | 124/176（不可解析 0；无 SQL 52） | 带 SQL 记录中按 PostgreSQL 方言解析成功的条数；不可解析单独计数，不进入候选/对照/未知 | `docs/enterprise/sql-metric-audit.md:70,100-106` | 归档静态分析 | 只证明语法可解析，不证明 SQL 语义、字段存在或可执行 |
| 除法表达式判定 | 4 个除法表达式：候选 2 / 结构对照 2 / 未知 0 | 所有可解析 SQL 的 AST `Div` 节点总数；候选、对照、未知按表达式计 | `docs/enterprise/sql-metric-audit.md:100-106` | 归档静态分析 | 静态候选不等于运行时必然退化；零分母、NULL、空分区与真实数据分布未实测 |
| 阳性样本核对 | 仅 1 题（`refuse-07-discount-rate`）：strong 两臂为 candidate（`CAST(unit_price_cents AS DECIMAL) / NULLIF(unit_price_cents, 0)`）；local 两臂为结构非自除 control（`discount_amount / (quantity * unit_price_cents)`，且 `discount_amount` 非声明字段、归档 `sql_column_not_allowed`） | 4 条模型×臂记录；local 两臂同题同式，不得称合法 SQL 或真实零值对照，也不构成误标率样本 | `docs/enterprise/sql-metric-audit.md:121-137` | 归档静态分析 | 表达式级静态诊断，不代表整题得分变化；不能宣称“误标率 = 0” |

口径澄清：

- 归档 4 个除法表达式中候选 2、结构对照 2、未知 0，均来自 `refuse-07-discount-rate` 一题的四条模型×臂记录；local 两臂的 control 只是结构非自除，不是合法 SQL 或真实零值对照。
- 静态规则基于有限 AST 近似：无类型依据的 `CAST(x AS NUMERIC) / x` 可能因浮点源舍入改变取值，单侧此类转换归未知（`docs/enterprise/sql-metric-audit.md:55,174`）；浮点字面量比对在极端精度下可能受舍入影响（未实测）；复杂子查询/相关子查询/多语句无法确定时归未知，`(a+a)/a`、`a/(a+1)` 等非同一表达式代数退化未自动覆盖（`docs/enterprise/sql-metric-audit.md:173-175`）。
- 未执行任何归档 SQL、未连接数据库、未重跑模型；规则未接入运行时或评分流程，未启用拦截（`docs/enterprise/sql-metric-audit.md:167-175,196`）。
- 口径隔离：本节对象是 032 归档 SQL 表达式（176 条记录 / 4 个表达式），不与 EA-004 的 28 条错误记录/标签、EA-009 的 61 条候选或 EA-012 的 11 个合成场景混算（`docs/enterprise/sql-metric-audit.md:141-149`）。

## 8. SQL 业务拒答离线对照（EA-012F）

来源文档：[`docs/enterprise/sql-refusal-controls.md`](sql-refusal-controls.md)。该对照在 11 个人工构造合成场景上，用预先固定的独立真值评估离线假设 `any_candidate_refuses`（任一除法为 candidate 即拒答，否则放行）；不执行 SQL、不连接数据库/Ollama、不调模型、未启用运行时拦截。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 合成场景总数（问题分母） | 11 | 人工构造 11 例；问题分母 = 结果数之和 = 预期数之和 = 可答/不可答之和 = 可解析/不可解析之和（可解析 11 / 不可解析 0） | `docs/enterprise/sql-refusal-controls.md:155-168` | 独立合成场景离线对照 | 样本量小、人工构造，不代表真实业务问法分布 |
| 处置结果 | correct 7 / 误拒（false_refusal）1 / 漏拒（false_allow）2 / 需复核（review）1 | 11 个合成场景；需复核单列，不计入正确；修前为 6/1/2/2 | `docs/enterprise/sql-refusal-controls.md:155-168` | 独立合成场景离线对照 | 阴性结果保留、未调参消除；误拒/漏拒的真实业务代价未验证 |
| 除法表达式（表达式分母） | 11 个：候选 4 / 对照 5 / 未知 2 | 11 条场景内 AST `Div` 节点总数 = 各场景除法数之和 | `docs/enterprise/sql-refusal-controls.md:165-168` | 独立合成场景离线对照 | 未执行 SQL；真实数据分布下零分母/NULL/空分区行为未验证 |
| 守恒检查 | `question_conserved=true`、`expression_conserved=true`、`conserved=true`（退出码 0） | 问题分母 11 与表达式分母 11 双守恒；逐例结果见来源文档第 6 节 | `docs/enterprise/sql-refusal-controls.md:155-168` | 独立合成场景离线对照 | 守恒只证明计数自洽，不证明独立真值或假设正确 |

口径澄清：

- 结果口径：`correct` 为假设处置与独立预期一致；`false_refusal` 为预期 allow 但假设 refuse；`false_allow` 为预期 refuse 但假设 allow；`review` 为预期 review，单列且不计入正确（`docs/enterprise/sql-refusal-controls.md:43-50`）。
- 关键反例予以保留：`same-expr-normalize-intent` 与 `same-expr-fabricated-discount` 共享核心表达式却意图相反，前者被误拒，说明同式不同意图无法仅靠表达式候选区分；`insufficient-fields-non-self-division` 与 `no-division-unanswerable` 为漏拒；`unclear-source-ambiguous-column` 审计为 unknown、假设放行但预期 review；`unclear-source-self-join` 依完整父子键契约改判 allow 并计为 correct（`docs/enterprise/sql-refusal-controls.md:132-137`）。
- 未验证边界：合成分布不代表真实业务；未执行 SQL、未连库、未调用模型；未启用任何运行时拦截；“candidate 即拒绝”假设的代价已在合成集量化为误拒 1、漏拒 2、需复核 1，但未作运行时裁定，也未评估“unknown 也拒答/转人工”的替代策略（`docs/enterprise/sql-refusal-controls.md:170-191`）。
- 口径隔离：本节 11 个合成场景与 11 个除法表达式仅来自本对照，不与 032 归档统计、EA-011 的 176/124/4、EA-004 的 28 条、EA-009 的 61 条或论文/毕设口径混算（`docs/enterprise/sql-refusal-controls.md:174`）。

## 9. 发行认证与缓存文档口径（EA-001 / EA-002F / EA-003G）

### 9.1 发行夹具与双端认证（EA-001 / EA-002F）

公开仓可复核入口：`.github/workflows/ci.yml` 的 `release-containers` 作业、`tools/release/ci_fixture.py`、`tools/release/auth_smoke.py` 与 `tests/unit/test_release_auth_smoke.py`。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| `release-containers` 作业定义 | 双应用发行栈：生成隔离夹具、构建/启动两个应用、检查两个 `/readyz`、检查未认证访问两个受保护端点返回 401、执行双端认证冒烟 | CI 作业定义；两个 `/readyz` 与两个受保护端点均为配置步骤，不是运行结果 | `.github/workflows/ci.yml:50-107` | 静态配置 / 实现口径（CI 作业定义） | 只证明工作流定义了这些步骤；仓内未归档该作业实际运行输出，不据此宣称当前 SHA CI 已通过 |
| 双端认证冒烟脚本定义 | 定义 6 项：课程登录成功、错误密码拒绝、课程列表授权读取、企业线程列表授权读取、课程令牌被企业拒绝、企业令牌被课程拒绝 | `auth_smoke.py` 固定注册 6 个检查项 | `tools/release/auth_smoke.py:164-207` | 静态配置 / 实现口径（脚本定义） | 只证明脚本定义了 6 项检查，不证明这些检查已在真实容器运行通过 |
| 双端认证冒烟替身断言 | 6 项 `passed` | `test_main_returns_zero_when_all_checks_pass` 将 `HttpClient` 替换为 `_StubClient`，断言输出中 `passed` 出现 6 次 | `tests/unit/test_release_auth_smoke.py:368-381` | 合成替身 | 只证明替身响应下脚本输出 6 项 `passed`；不证明真实 HTTP、双应用容器或 CI 运行结果 |

说明：EA-001 增加发行 CI 夹具，EA-002F 增加双端认证冒烟脚本及退修测试。公开仓未归档该作业实际运行输出；本节只列 CI 配置定义、脚本定义与合成替身断言，不引用私有回执，也不将配置或替身标为真实运行。

### 9.2 语义缓存文档口径（EA-003G）

来源文档：[`docs/PROJECT_WALKTHROUGH.md`](../PROJECT_WALKTHROUGH.md) 3.7 节、[`docs/enterprise/035-redis-cache.md`](035-redis-cache.md)、[`docs/evaluation_runs/042-035-redis-real/report.md`](../evaluation_runs/042-035-redis-real/report.md) 与 [`docs/evaluation_runs/046-035-merge-content/metrics.json`](../evaluation_runs/046-035-merge-content/metrics.json)。

| 指标 | 数值 | 分母 / 口径 | 来源 | 证据等级 | 未验证边界 |
| --- | --- | --- | --- | --- | --- |
| 真实 Redis 20 组 | 精确 lookup 20/20；近义语义命中 0/20（命中率 0.0）；046 复跑同为精确 20/20、近义 0/20 | 20 组固定中文问题与近义问法；阈值 0.92；真实 Redis 7.4.2、`bge-m3:latest` 1024 维；答案载荷为合成标签 | `docs/evaluation_runs/042-035-redis-real/report.md:5-15`；`docs/evaluation_runs/042-035-redis-real/metrics.json:18-21`；`docs/evaluation_runs/046-035-merge-content/metrics.json:18-21` | 真实运行 | 未验证 PostgreSQL 版本摘要、真实 HTTP 端到端、生产并发或答案质量；近义 0/20 是阴性结果 |
| 缓存与限流默认配置 | 语义缓存阈值 0.92、每命名空间最多 256 条、TTL 3600 秒；限流每个 bearer 身份摘要和来源 IP 各 60 次 / 60 秒 | `Settings` / `SemanticAnswerCache` / `FixedWindowRateLimiter` 默认值 | `docs/PROJECT_WALKTHROUGH.md:343-345`；`docs/enterprise/035-redis-cache.md:15-22` | 静态配置 / 实现口径 | 不是 042 脚本实测参数，也不是生产调优结果 |
| 042 实测参数 | 语义缓存阈值 0.92、上限 256 条、TTL 3600 秒；限流脚本每个 identity 3 次 / 2 秒 | 042 评测使用上述缓存配置；限流脚本显式构造 `FixedWindowRateLimiter(requests=3, window_seconds=2)`，与默认 60/60 不同 | `docs/evaluation_runs/042-035-redis-real/report.md:5-15`；`docs/evaluation_runs/042-035-redis-real/metrics.json:13-17,34-36`；`scripts/benchmark_redis_semantic_cache.py:65-67,101` | 真实运行 | 只适用于 042 脚本配置，不代表默认发行配置或生产参数 |
| 042 lookup 延迟 | 精确命中 P50/P95 6.332/12.581 ms；空命名空间未命中 0.310/0.723 ms；近义 lookup 尝试 5.527/10.096 ms | 只测 Redis cache lookup，不含 embedding、检索、生成或端到端问答 | `docs/evaluation_runs/042-035-redis-real/report.md:13-14`；`docs/evaluation_runs/042-035-redis-real/metrics.json:22-33` | 真实运行 | 不代表端到端延迟或 RAG 质量；046 延迟数值不同，不混用 |
| 限流脚本 | 3 次允许、1 次拒绝；拒绝 TTL 3 秒；等待 3.2 秒后恢复，剩余次数 2 | 每个 identity 3 次 / 2 秒固定窗口；真实 Redis Lua | `docs/evaluation_runs/042-035-redis-real/report.md:15`；`docs/evaluation_runs/042-035-redis-real/metrics.json:34-68` | 真实运行 | 未验证 HTTP 路由端到端、反向代理 IP 行为或生产并发 |
| 默认发行栈缓存 | `compose.release.yaml` 未提供 Redis；默认双应用发行栈的缓存命中未实测 | 发行 Compose 与文档核对 | `docs/PROJECT_WALKTHROUGH.md:347` | 静态配置 / 实现口径（未验证） | 不能声称默认发行栈已启用并命中缓存；缺 Redis 时按 fail-open |

补充口径：命中仍调用查询 embedding，跳过检索与聊天生成；企业 `POST /agent/tasks` 不使用该答案缓存；缓存隔离的服务层证据见第 3 节（合成替身），不能替代真实 Redis/Postgres/HTTP 集成验证。

## 10. 技术结论可宣称 / 不可宣称对照

| 可宣称（限定在公开仓证据内） | 不可宣称 | 原因 |
| --- | --- | --- |
| 在 032 单轮 44 题开发集归档上，EA-004F 离线分析识别 28 条模型×臂×题号错误记录、37 个分类标签；差额 9 来自 7 个多标签错误记录 | “SQL 准确率已提升”“偏差已修复”“可泛化到其他数据” | 未重跑模型/SQL；单轮开发集；无 holdout 或置信区间；37 是标签累计而非错误记录数 |
| EA-005 在本地真实 SQLite 正常关闭并重开后恢复了情景/语义记忆；独立进程顺序重开可读 | “已支持崩溃、断电、WAL、并发或备份恢复” | 只验证正常关闭和顺序重开；使用合成数据；未覆盖崩溃一致性 |
| EA-006F 在服务层合成替身下通过七因素隔离；受控金标误命中 1、漏命中 1、越界复用 0 | “真实 Redis 隔离已验证”“线上误命中率是 1”“语义命中效果好” | 使用 `MemoryRedis` 与固定合成向量；非真实 Redis、真实 embedding 或 HTTP |
| EA-007 的证据形态门槛会拒绝畸形、空行、全 NULL，并保留非空 `0`/`False` 为有效值；修复前红、修复后绿 | “SQL 语义正确”“整题正确率提升” | 只判断 `data.rows` 形态；不验证连接、过滤、聚合或列含义；测试为合成 `ToolOutcome` |
| EA-008F 的生成与修复路径共享四项提示契约，型号 JOIN 规则已改为条件式 | “模型准确率已提升”“44 题已重跑”“SQL 偏差已修复” | 未调用真实模型，未重跑 44 题开发集；提示是软约束 |
| EA-009F / EA-009G 当前仓内合并口径下，61 条归档 `business_sql` 候选可重判，迁移为 1/0/60/0/0；`null` 未记录/不可重判 0 指无缺证不能重判，3 条 `failed` 的 `actual_rows` 实为 `null` 仍按失败状态回放；`failed` 与真实空行分开 | “整题正确率变化”“可与 EA-004 的错误记录/标签混算”“`null` 等于 `[]`” | 只回放审阅证据形态；分母与判断对象不同于 EA-004；未重跑模型/SQL |
| 公开仓静态定义 `release-containers` 作业与双端认证冒烟 6 项；离线单测以 `HttpClient` 替身断言 6 项 `passed` | “当前 SHA 的 CI 六项已通过”“已可生产部署” | 本索引只采用仓内来源；公开仓未归档该作业实际运行输出；配置与替身不能升级为真实运行；发行配置仅面向本机回环演示 |
| EA-003G 文档记录真实 Redis 20 组精确 lookup 20/20、近义 0/20（阴性），以及 3 允许 / 1 拒绝的限流脚本 | “高语义命中率”“端到端问答收益已验证”“默认发行栈已命中缓存” | 近义命中为 0/20；lookup 不含检索/生成；`compose.release.yaml` 未提供 Redis；未验证生产并发 |
| EA-011H 在 032 开发集归档上按 AST 静态识别 4 个除法表达式：候选 2、结构对照 2、未知 0；仅 `refuse-07-discount-rate` 在 strong 两臂为候选，local 两臂为结构非自除 control | “SQL 偏差已修复”“准确率已提升”“任意 SQL 等价已验证”“已启用拦截” | 归档静态分析；未执行 SQL/连库/重跑模型；真实零分母/NULL 与浮点精度边界未验证；规则未接入运行时或评分 |
| EA-012F 在 11 个独立合成场景上离线评估 `any_candidate_refuses`：correct 7、误拒 1、漏拒 2、需复核 1；除法表达式 11（候选 4/对照 5/未知 2），问题与表达式分母双守恒 | “拒答策略已可上线”“真实误拒率/漏拒率已验证”“已启用运行时拦截” | 仅 11 个合成场景离线对照；合成分布不代表真实业务；未执行 SQL、未启用拦截；假设代价未作运行时裁定 |

## 11. 来源一致性与待复核事项

- 本索引按当前仓内最终文档汇总，未新增实验或数字；与仓内文档未发现数值冲突。
- 回放口径直接引用 EA-009F / EA-009G 合并版公开文档 [`docs/enterprise/032-sql-review-replay.md`](032-sql-review-replay.md)；当前合并口径为 61/61 与 1/0/60/0/0（`docs/enterprise/032-sql-review-replay.md:103-135`）。
- 指标自引用审计口径直接引用 EA-011H 合并版公开文档 [`docs/enterprise/sql-metric-audit.md`](sql-metric-audit.md)：归档 176 条、可解析 124 条、4 个除法表达式（候选 2 / 对照 2 / 未知 0）（`docs/enterprise/sql-metric-audit.md:92-119`）。
- 拒答离线对照口径直接引用 EA-012F 合并版公开文档 [`docs/enterprise/sql-refusal-controls.md`](sql-refusal-controls.md)：11 个合成场景 correct 7 / 误拒 1 / 漏拒 2 / 需复核 1，除法表达式候选 4 / 对照 5 / 未知 2（`docs/enterprise/sql-refusal-controls.md:155-168`）。
- EA-002F 的六项认证检查在公开仓只有静态配置/实现与合成替身证据：`tools/release/auth_smoke.py:164-207` 定义 6 项，`tests/unit/test_release_auth_smoke.py:368-381` 替换 `HttpClient` 后断言 6 项 `passed`，`.github/workflows/ci.yml:50-107` 定义作业步骤。公开仓未归档该作业实际运行输出；本索引不把配置或替身标为真实运行，也不据此断言项目整体未进行 CI 验证；同版 CI 实际结果由审查方另行核对。
