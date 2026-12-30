# EA-084 公开数据集选型核查（EA-084F2 退修版）

- 日期：2026-12-30（Asia/Shanghai）
- 内容版本：EA-084F2 `fcfd88ce`（固定内容版本；本卡 EA-084F3 仅勘误版本元数据，不改变内容，最终交付 SHA 见回执；不以本卡或旧卡活动分支名作为运行依据）
- 基线：`ff46e9ea`（EA-083F 交付，与 `origin/main` 一致；完整 40 位 SHA 见回执）
- 退修依据：技术负责人退修信 `20261230T142625Z`（EA-084F）；定点退修信 `20261230T152653Z`（EA-084F2，EA-084F 退修未合并）
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**只读选型核查**。本卡未下载任何数据集、未运行任何评测、未改产品代码/依赖/历史档案；联网仅查官方只读来源（数据集官网、论文、README、许可证原文），核查日均为 2026-12-30。未注册账号、未付费、未上传、未把任何数据喂给外部服务、未接触 holdout。
- 贡献归属：本文由 AI 按任务卡完成核查与撰写；范围与红线来自任务卡与 2026-12-30 技术负责人退修信。用户确认的范围仅为"做公开数据集选型"；退修判断由 Codex 提议、小黄派卡初审、AI 执行，用户未亲自编写或复核本文内容。

## 1. 口径与红线

1. **先 EA 自身证据，再谈公开集**：第 2 节先盘点 EnterpriseAgent 仓内已归档证据；README.md 中 022 的 A–D development 每组 120 题是 **CourseRAG** 结果，不计入 EnterpriseAgent，也不得与 EA 结果混用或借作 EA 外部背书。
2. **三类主体严格分开**：每处推荐都区分 (a) **EA 现有能力**（仓内已有代码/归档，注明文件）；(b) **拟新增适配**（需要新写代码，尚未实现）；(c) **外部分类基线**（公开基准自带协议或外部判分器）。不得把 (b)/(c) 写成 EA 现有能力或现有成绩。
3. **计划样本数不是实测**：第 4、5 节给出的子集规模均为**计划**，尚未运行；不得在任何汇报或简历中写成"已评测"。
4. **未核实即未知**：每个数字尽量给出可定位的官方出处（章节/表/README 小节）与核查日；二手摘要只用于定位线索；无法确认的一律标「未核实」。许可证按**代码 / 数据 / 底层语料 / 再分发**四层分列。
5. **不做无依据的记忆断言**：只记录数据集的公开发布日期；不写"模型训练一定见过/几乎肯定见过"之类未经检测的断言。污染风险统一写为「未做模型记忆检测，污染风险未核实」。
6. **本阶段不落地执行**：本卡只产出本文与交接文档；下载、冻结、评测需另开卡并另行审批（涉及外部账号/判分服务/费用时）。

## 2. EnterpriseAgent 现有证据盘点

所有数字均来自仓内已归档文件，未在本次核查中重跑。EA 现有评测**全部是自建开发集**，没有独立 holdout，也没有公开基准成绩。

| 模块 | 版本/归档 | 数据与规模 | 评分口径 | 已归档结果（原文引用） | 边界 |
| --- | --- | --- | --- | --- | --- |
| E0/E1 单智能体 | `enterprise-dev-20261120`，数据集 `enterprise-dev-v0.5.0`，代码 `314a6d94` | 5 条预登记 case（4 业务 + 1 权限），合成快照 `qh-2026-06-v1`，`qwen3.5:9b` + `nomic-embed-text`，PostgreSQL 17.12 | 任务成功、权限阻断、SQL/API/制度来源覆盖、延迟 P50/P95、Token（仅供应商有记录样本） | E0 任务成功 1/4、E1 4/4；权限 1/1；SQL 3/3；API 2/2；制度 E0 0/3、E1 3/3；P50/P95 E0 10046.74/13084.31 ms、E1 8683.92/12811.57 ms；Token 输入/输出 E0 1685/234（3/4 有记录）、E1 2243/294 | 小型功能开发集，非统计结论；来源：`docs/evaluation_runs/enterprise/enterprise-dev-20261120/` |
| E1/E2 可靠性 | `enterprise-reliability-20261120`，数据集 `enterprise-reliability-dev-v0.6.0`，代码 `b2f2452a` | 7 条 case（4 常规 + 1 瞬时故障 + 1 永久故障 + 1 权限），同模型与快照 | 业务任务、瞬时恢复、永久故障安全保留、权限阻断、延迟、Token | E1 全部业务 4/6、常规 4/4、瞬时恢复 0/1、永久保留 1/1、权限 1/1；E2 5/6、4/4、1/1、1/1、1/1；E2-no-retry 0/2（仅两条故障） | 样本量不足以推断总体改善；来源：`docs/evaluation_runs/enterprise/enterprise-reliability-20261120/` |
| 工具调用（031） | `enterprise-tool-calling-v031`，`development` | 36 题（22 SQL + 8 知识 + 6 混合；SQL 类合计 28、知识类合计 14），`strong-model`=deepseek-chat、`local`=qwen3.5:9b | 工具选择准确率、SQL 执行正确（28 题为分母）、知识命中（14 题为分母） | strong：执行 28/28、知识 14/14、工具选择 36/36；local：执行 22/28（0.7857）、知识 14/14、工具选择 36/36 | 单轮开发集；工具为 `knowledge_search` + `business_sql`（见 §2.1）；来源：`docs/evaluation_runs/enterprise/031-tool-calling/` |
| 多 Agent（032） | `enterprise-multi-agent-v032`，`development` | 44 题（36 可答 + 8 拒答探针） | 总正确、SQL 执行正确、拒答探针正确、延迟/调用次数 | strong：baseline 38/44、multi_agent 40/44，SQL 执行 28/28 vs 25/28；local：33/44 vs 37/44，SQL 执行 22/28 vs 21/28 | 归档重算；错误分类含 AI 人工判读；来源：`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/032-sql-deviation.md` |
| 分级记忆（033） | `data/enterprise_agent/evaluation/v0.7.0/memory_cases.jsonl` | 自建 25 题多轮/多会话脚本（15 语义回忆、10 情景回忆、12 组同级冲突更新、1 组过期失效、2 组独立偏好并存），本地 SQLite | 语义/情景回忆、冲突与过期、跨 owner 隔离、删除后重放保护 | 规则抽取 + 词法检索，非通用大模型记忆；详见 `docs/enterprise/033-tiered-memory.md` | 开发/回归集，不是独立 holdout，未用真实用户数据 |
| SQL 拒答与证据审查 | EA-007/012/012F/035 | 合成场景与离线对照（如 11 例除法拒答对照） | 误拒/漏拒/正确/复核、证据形态门槛（空行、全 NULL、畸形结构） | 仅离线合成对照，不执行 SQL、不连数据库；详见 `docs/enterprise/sql-refusal-controls.md`、`docs/enterprise/sql-score-provenance.md` | 不代表真实业务分布 |
| 可观测性与压测（036） | `036-observability-loadtest`（2026-12-18） | 并发 1/5/10/20 各 20 请求，真实 `qwen3.5:9b` + `nomic-embed-text`，hybrid 检索，`rerank_status=disabled`，`validation_mode=off` | 吞吐、P50/P95、错误率、拒答率、trace 落盘 | 并发 1/5/10/20 的 P50 分别为 1511.26 / 7796.97 / 15715.44 / 20956.15 ms，错误率 0.0% | 不宣称重排或审阅阶段性能；来源：`docs/enterprise/036-observability-loadtest.md` |
| 前端/RBAC/容器（037）与 V1.0 部署 | `docs/enterprise/037-frontend-rbac-docker.md`、`docs/handoff/V1.0.md` | 合成/断网验证 | 权限、角色可见性、容器冒烟 | 见归档文档 | 真实浏览器布局、真实模型耗时等未核实 |
| 近期工作台/记忆卡（EA-079～083F） | `docs/handoff/EA-08*.md` | 断网合成 AppTest 与契约测试 | 只读 GET 次数、比较状态、记忆定位 | 例如 EA-083F 专项 1 passed、16 文件回归 131 passed、非 live 全量 1127 passed / 40 skipped | 断网合成，不代表真实模型或同版双 job |

### 2.1 工具集区分：031/032 工具调用层 vs 工作台固定工作流

必须区分两套不同的工具与评测，不能混用：

| 层 | 工具 | 代码位置 | 评测/用途 | 边界 |
| --- | --- | --- | --- | --- |
| 031 工具调用层 / 032 多 Agent | **2 个**：`knowledge_search`（知识库检索）、`business_sql`（只读业务 SQL，PostgreSQL 只读角色 + 参数化白名单 + schema linking） | `src/enterprise_rag/apps/enterprise_agent/tool_calling/registry.py`（`TOOL_NAMES`）、`tool_calling/agent.py`（`ROLE_TOOLS`：analyst=两工具，viewer=仅 `knowledge_search`） | 031 自建 36 题、032 自建 44 题 | 模型自主选工具；`business_sql` 是 PostgreSQL 参数化路径，不是 SQLite 任意 SQL |
| 工作台固定工作流（037+，`/agent/tasks` 与演示） | **3 个固定工具**：`sales_summary`（SQL 只读）、`inventory_status`（HTTP 库存快照）、`warehouse_policy`（制度检索） | `src/enterprise_rag/apps/enterprise_agent/contracts.py`、`agents/workflow.py`（`TOOLS`/`ROLE_TOOLS`：analyst=三工具，viewer=仅 `warehouse_policy`）、`ui.py` | 工作台演示与断网合成 AppTest | 固定工作流/按钮触发，不是 031/032 的自主选工具评测 |

结论：原文"EA 现有工具只有 3 个"只适用于工作台固定工作流，不适用于 031/032；031/032 是另一套 2 工具注册表。两套的工具名、代码路径与评测数字都不能互相借用。

### 2.2 ReviewAgent 现有接口与能力边界（撤回"用它判幻觉"）

- **现有接口**：`ReviewAgent.review(question, intent, tools, outcomes, *, route_error=None)`（`src/enterprise_rag/apps/enterprise_agent/orchestration/agents.py`，类 `ReviewAgent`）。它只接收**工具结果** `outcomes`，**不接收候选答案文本**。
- **现有判定**：确定性证据门槛——`business_sql` 看返回行是否非空且非全 NULL；`knowledge_search` 看问题字符二元组在任一命中段落中的覆盖率（`coverage >= 0.35` 且匹配二元组 `>= 2`）。它不调用模型，也不比较两段候选答案。
- **关键限制**：同一问题换一个候选答案时，只要 `outcomes` 不变，`ReviewAgent` 输出完全相同；因此它**看不到候选答案之间的差异**，不能判断"给定回答是否幻觉"。
- **结论**：撤回原文"EA 的 `ReviewAgent` 可作为 HaluEval 被测对象或对照基线"的推荐。`ReviewAgent` 属于 **EA 现有能力**（工具结果级证据门槛），不是候选答案级幻觉分类器。若要做 HaluEval，只有两条路：
  - **拟新增适配**：新写候选答案级判定模块（输入 `(knowledge, question, candidate_answer)` → 二分类），这是新代码，不是现有 EA 能力；
  - **外部分类基线**：直接使用外部 LLM 提示分类或 HaluEval 论文协议，与 EA 现有能力无关，需单独审批外部调用。

### 2.3 EA 能力边界小结

- **031/032**：2 工具注册表（`knowledge_search`、`business_sql`），PostgreSQL 只读 + 参数化白名单，自建 36/44 题开发集。
- **工作台固定工作流（037+）**：3 个固定工具（`sales_summary`、`inventory_status`、`warehouse_policy`），按钮/固定工作流触发。
- **记忆（033）**：本地 SQLite + 规则抽取 + 词法检索。
- **证据审查（032 ReviewAgent）**：工具结果级确定性门槛，不是候选答案级幻觉分类器。
- **因此任何公开集的"适配"都必须先说明与上述现有能力的差距，并明确标注哪些是拟新增适配。**

## 3. 候选数据集总表

核查日均为 2026-12-30；详细官方定位见第 4 节。

| 数据集 | 任务 | 官方入口（核查日） | 数据许可证 | 规模（官方口径） | 语言 | 标签/判分 |
| --- | --- | --- | --- | --- | --- | --- |
| BIRD | Text2SQL | bird-bench.github.io；arXiv 2305.03111 | **口径冲突未澄清**：GitHub README "License Notation" 改 CC BY-SA 4.0；NeurIPS 2023 D&B Datasheet 写 CC BY-NC 4.0；mini-dev HF 标 CC BY-SA 4.0 | 12,751 题（9,428/1,534/1,789），95 库（69/11/15），37 域，33.4 GB | 英文 | dev 有 gold；test 隐藏；EX + VES |
| Spider 1.0 | Text2SQL | yale-lily.github.io/spider；arXiv 1809.08887 | 数据 CC BY-SA 4.0；代码仓库 Apache-2.0（GitHub） | 10,181 题 / 5,693 SQL / 200 库 / 138 域；论文 Example split 8,659/1,034/2,147（HF train 7,000 不含 1,659 旧集） | 英文 | test 已公开；EX / 精确集合匹配 |
| ALCE | 带引用生成 | github.com/princeton-nlp/ALCE；arXiv 2305.14627 | 仓库 MIT；底层 ASQA/QAMPARI/ELI5 未逐一核实 | 论文 §3 每集抽 1,000；ASQA 常报 948（下游口径，未核实） | 英文 | 无逐句引用金标；NLI（TRUE 11B）自动判分 |
| HotpotQA | 多跳 QA | hotpotqa.github.io；arXiv 1809.01266 | 数据 CC BY-SA 4.0；代码 Apache-2.0（GitHub License 小节） | 论文 Table 1：112,779（train 90,564 / dev 7,405 / test-distractor 7,405 / test-fullwiki 7,405）；HF：train 90,447 / val 7,405 | 英文 | dev 有答案/支撑句；test 远程评测服务器 |
| HaluEval | 幻觉识别 | github.com/RUCAIBox/HaluEval；arXiv 2305.11747 | 仓库 MIT；底层 HotpotQA CC BY-SA 4.0、OpenDialKG CC BY-NC 4.0、CNN/DM Apache-2.0（卡片）、Alpaca CC BY-NC 4.0 | 35,000（QA 10k、对话 10k、摘要 10k、通用 5k） | 英文 | 有公开标签；无类型字段；本地二分类 |
| FEVER | 事实核查 | fever.ai/dataset/fever.html；arXiv 1803.05355 | 标注按维基条款或 CC BY-SA 3.0；代码 Apache-2.0；HF 另列 gpl-3.0（对应关系未核实） | 185,445 claims（论文 145,449/19,998/19,998）；HF v1.0 行数见 §4.6 | 英文 | dev 有标签；test 盲测（CodaLab，可用性未核实） |
| LongMemEval | 长期记忆 | github.com/xiaowu0162/LongMemEval；arXiv 2410.10813 | MIT（代码与 cleaned 数据） | 500 题；6 类 + 30 abstention（`_abs`）；oracle 仅证据会话、S≈115k tokens/≈40 会话、M≈500 会话 | 英文 | 有答案；LLM judge（GPT-4o，需外部 API） |
| LoCoMo | 长期对话记忆 | github.com/snap-research/LoCoMo；arXiv 2402.17753 | 仓库 `LICENSE.txt` = **CC BY-NC 4.0**（非商用；未发现独立 MIT 代码许可） | 公开版 10 段、272 会话、5,882 轮、1,986 QA（含 446 对抗题） | 英文 | 有答案；LLM judge + token F1 |
| API-Bank | 工具调用 | github.com/AlibabaResearch/DAMO-ConvAI/tree/main/api-bank；arXiv 2304.08244 | 子目录 Apache-2.0；仓库根 MIT（适用范围未澄清） | 评测 314 对话 / 753 调用 / 73 API / 8 域 / 914 轮；训练 1,888 对话 / 2,138 API / 1,000 域 / 5,221 轮 | 英文 | 有标注；本地可运行 API 评测系统 |
| ToolBench | 工具调用 | github.com/OpenBMB/ToolBench；arXiv 2307.16789 | 仓库 Apache-2.0，README 限研究/教育用途；数据源自 RapidAPI，受其条款约束 | 3,451 工具 / 16,464 API / 126,486 实例 / 469,585 真实调用 / 49 类 | 英文 | ToolEval（ChatGPT 判分）+ 真实 RapidAPI 调用 |

## 4. 逐套核查

每套固定回答：官方来源与版本（可定位）、许可证（代码/数据/底层/再分发分列）、规模与划分、与 EA 适配（现有能力/拟新增/外部分类基线分开）、冻结去重分母判分、适配工作量、污染与中文外推、限制。

### 4.1 BIRD（Text2SQL）

- **官方来源与版本**：官网 `https://bird-bench.github.io/`；仓库 `AlibabaResearch/DAMO-ConvAI/tree/main/bird`（README "Overview"/"License Notation"）；论文 arXiv 2305.03111（NeurIPS 2023 D&B）。核查对象为 BIRD-SQL 1.0；另有 BIRD mini-dev（500 题，HF `birdsql/bird_mini_dev`）；官网预告的 BIRD 2.0 / LiveSQLBench 2.0 / DII v1.0 细节未核实。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：`DAMO-ConvAI` 仓库根 `LICENSE` 为 MIT（该仓库代码许可）；bird 子目录未另立代码许可（未逐文件核对）。
  - 数据：**两处官方声明不一致，未澄清**。GitHub README "License Notation" 写 "Due to large volume of requests, now we change the license to `CC BY-SA 4.0`"；NeurIPS 2023 D&B 论文 Datasheet 仍写 "we claim that this dataset should be distributed under CC BY-NC 4.0"；mini-dev HF 卡片标 `cc-by-sa-4.0`。两来源各自的适用版本与生效时间未核实，不引用二手生效日。
  - 底层数据库：论文 Datasheet 称各库分别属 Public Domain / CC-BY / CC-BY-SA，需逐库核对。
  - 再分发：CC BY-NC 与 CC BY-SA 义务不同（NC 限制商用、SA 要求相同方式共享），**不能互相替代**，也不自行择一"按更严格处理"；许可未核清前，不下载、不分发、不商用，不据此授予任何权利。原始数据不入库、不随仓分发。
- **规模与划分**：论文摘要/§1：12,751 题、95 库（69/11/15）、37 领域、33.4 GB；题目划分 9,428 train / 1,534 dev / 1,789 test（test 隐藏；dev 1,534 题见官方 dev 发布与 HF 行数，1,789 test 未从文件核实）。英文。
- **与 EA 适配**：
  - 现有 EA 能力：031/032 的 `business_sql` 是固定 schema、PostgreSQL 只读、参数化白名单；工作台 `sales_summary` 是固定业务表 SQL。两者都不能直接跑 BIRD。
  - **拟新增适配（BIRD 跨库 SQL 生成，单列）**：只读 SQLite 沙盒 + 跨库 schema linking（BIRD 每库 schema 不同，需读 database_description）+ 结果归一化 + 超时/行数上限。这是新代码，不是现有 EA 能力。
  - **EX 不归作现有 EA 成绩**：BIRD 的 EX 是 BIRD 官方执行准确率；即使跑出数字，也只能写"BIRD dev 子集 EX"，不能写成 031/032 或 EA 现有 SQL 成绩。
- **冻结、去重、分母与判分**：dev 抽 60 题，按 hardness + `db_id` 分层；冻结 question_id 白名单与文件 SHA-256；按 `(db_id, 规范化 SQL)` 与规范化 question 去重；分母 = 去重后题数（计划 60）；主指标 EX（结果集集合相等，忽略行序并去重），VES 可选。
- **适配工作量**：中–高（新增只读 SQLite 沙盒与跨库适配；修正原文"1–2 人日"为 2–4 人日）。
- **污染**：2018/2023 公开；未做模型记忆检测，污染风险未核实。
- **中文外推边界**：英文；不能外推中文业务问句/中文列值。
- **限制**：test 隐藏需 leaderboard 提交；33.4 GB 全量不现实，只取子集所需库。

### 4.2 Spider（Text2SQL）

- **官方来源与版本**：官网 `https://yale-lily.github.io/spider`；仓库 `taoyds/spider`（created 2018-09-24）；论文 arXiv 1809.08887 / ACL D18-1425（EMNLP 2018）。Spider 1.0 test 已公开（原文口径 2024-02-05，本次未打开公告原文，标未核实）；后继 Spider 2.0（2024-11，632 题，需 Snowflake/BigQuery 账号）细节未核实。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：`taoyds/spider` GitHub Repository 标注 Apache-2.0（未逐文件核对）。
  - 数据：官网 / HF `xlangai/spider` 标 CC BY-SA 4.0。
  - 底层：数据库来自课程/教程/数据库答案等（论文 §3），逐库原始许可未核实。
  - 再分发：数据 CC BY-SA 4.0（署名 + 相同方式共享）；原始数据不入库。
- **规模与划分**：论文 Table 1：10,181 题 / 5,693 唯一 SQL / 200 库 / 138 域；论文 Example split：8,659 train / 1,034 dev / 2,147 test（8,659 含 1,659 道来自 6 个旧数据集）；HF `xlangai/spider` 的 train 为 7,000（不含那 1,659 题）/ validation 1,034。英文。
- **与 EA 适配**：同 BIRD 需新增只读 SQLite 适配（拟新增，不是现有能力）；EX 口径；schema 干净、库小、难度低于 BIRD。
- **冻结、去重、分母与判分**：dev 抽 80 题，按 hardness + `db_id` 分层；冻结 question_id 与文件 SHA-256；按 `(db_id, 规范化 SQL)` 与 question 去重；分母 = 去重后题数（计划 80）；EX 集合相等。
- **适配工作量**：低–中（1–2 人日，可与 BIRD 共用 SQLite 执行器）。
- **污染**：2018 公开；未做模型记忆检测，风险未核实；test 已公开不能当无污染 holdout。
- **中文外推边界**：英文。
- **限制**：区分度低（强模型接近饱和），更适合冒烟与基线。

### 4.3 ALCE（RAG 引用）

- **官方来源与版本**：仓库 `princeton-nlp/ALCE`（created 2023-05-23）；论文 arXiv 2305.14627（EMNLP 2023，v2 2023-10-31）；README "Data" 小节说明 top-100 DPR/GTR（ASQA/QAMPARI）与 top-100 BM25（ELI5），以及 reranked oracle（top-5 可达原 top-100 召回）。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：仓库 MIT（GitHub Repository）。
  - 数据：ALCE 自身处理后的数据未单列许可。
  - 底层：ASQA 源自 AmbigQA / 2018-12-20 维基（维基 CC BY-SA）；QAMPARI 源自维基；ELI5 源自 Reddit / Sphere（Common Crawl，论文称检索语料已排除 Reddit 页面）。底层再分发条款未逐一核实（未核实）。
  - 再分发：原始数据不入库；仅登记冻结清单。
- **规模与语言**：论文 §3 写"从各数据集 dev 随机选 1,000 题"；ASQA 实际评估常用 948（下游/第三方表口径，官方文件未逐条核实）；QAMPARI 1,000、ELI5 1,000。英文长文本。
- **与 EA 适配**：
  - 现有 EA 能力：RAG 证据是短答案 + 证据 ID + 拒答原因，不是长文本逐句引用。
  - 拟新增适配：长文本生成、句子切分与 TRUE NLI 判分（3–5 人日）。
  - 外部分类基线：TRUE NLI 11B 自动判分（需重模型推理）。
- **冻结、去重、分母与判分**：ASQA 60 题（oracle 检索，控制成本）+ ELI5 20 题；冻结 question_id 与 passage 哈希；按规范化 question 去重；分母 = 去重后题数；citation recall/precision 用 TRUE NLI；ASQA EM-R、QAMPARI EM P/R@5、ELI5 claim recall。
- **污染**：2023 公开；未做模型记忆检测，风险未核实。
- **中文外推边界**：全英文；TRUE NLI 为英文模型。
- **限制**：无逐句引用金标，依赖 NLI 模型自动判分（判分模型偏差）；需重模型推理。

### 4.4 HotpotQA（RAG 多跳）

- **官方来源与版本**：官网 `https://hotpotqa.github.io`；仓库 `hotpotqa/hotpot`（created 2018-09-25；数据文件 `hotpot_train_v1.1.json`、`hotpot_dev_distractor_v1.json`、`hotpot_dev_fullwiki_v1.json`、`hotpot_test_fullwiki_v1.json`）；论文 arXiv 1809.01266 / ACL D18-1259（EMNLP 2018）。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：Apache-2.0（GitHub "License" 小节）。
  - 数据：CC BY-SA 4.0（GitHub "License" 小节：dataset CC BY-SA 4.0）。
  - 底层：处理后维基语料，源自维基（CC BY-SA）；具体快照未核实。
  - 再分发：CC BY-SA 4.0（署名 + 相同方式共享）。
- **规模与划分（重点核实）**：
  - 论文 Table 1：总 112,779 条有效样本 = train-easy 18,089 + train-medium 56,814 + train-hard 15,661（train 合计 90,564）+ dev 7,405 + test-distractor 7,405 + test-fullwiki 7,405；论文摘要 "113k" 为约数。
  - HF `hotpotqa/hotpot_qa` README splits 表：distractor train 90,447 / validation 7,405；fullwiki train 90,447 / validation 7,405 / test 7,405。HF 的 90,447 比论文 90,564 少 117（差异原因未核实）。
  - 设置：distractor = 2 gold + 8 干扰（tf-idf 检索）= 10 段并打乱（论文 §3）；fullwiki 需检索约 5M 篇维基。英文；句级 supporting facts。
- **与 EA 适配**：EA 有 hybrid 检索与证据 ID，但无多跳推理与句级支撑标注；需新增（拟新增适配，2–3 人日）。只用 distractor。
- **冻结、去重、分母与判分**：dev 抽 60 题（bridge 与 comparison 各半）；冻结 question_id 与段落哈希；按规范化 question 去重；分母 = 去重后题数（计划 60）；Ans EM/F1、Sup EM/F1、Joint EM/F1。
- **污染**：2018 公开；未做模型记忆检测，风险未核实。
- **中文外推边界**：英文维基；中文多跳需自建。
- **限制**：test 无公开标签，需官方远程评测服务器（当前可用性未核实）；fullwiki 需自建检索。

### 4.5 HaluEval（拒答/幻觉）

- **官方来源与版本**：仓库 `RUCAIBox/HaluEval`（created 2023-05-18）；论文 arXiv 2305.11747（EMNLP 2023）；README "Data Release" 小节列出四个 JSON 的字段。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：仓库 MIT（GitHub Repository）。
  - 数据：仓库数据文件随仓库 MIT，但底层语料分别受限：
    - QA 底层 HotpotQA：CC BY-SA 4.0；
    - 对话底层 OpenDialKG：CC BY-NC 4.0（facebookresearch/opendialkg README "License"）；
    - 摘要底层 CNN/Daily Mail：HF `abisee/cnn_dailymail` 卡片标 Apache-2.0（原文版权属 CNN/Daily Mail）；
    - 通用底层 Alpaca：CC BY-NC 4.0（tatsu-lab/stanford_alpaca "Usage and License Notices"）。
  - 再分发：QA 子集受 HotpotQA CC BY-SA 4.0；对话/通用子集受 CC BY-NC 4.0，不可商用再分发；原始数据不入库。
- **规模与字段**（README "Data Release"）：35,000 条 = QA 10,000 + 对话 10,000 + 摘要 10,000 + 通用 5,000。
  - 任务子集（QA/对话/摘要）每条含 `right_*` 与 `hallucinated_*`（同一 knowledge/question 的一对正确/幻觉样本）；README 字段列表**没有幻觉类型字段**，因此**不承诺按幻觉类型分层**（撤回原文"按幻觉类型分层"）。
  - 通用子集只有 `hallucination_label`（Yes/No），也没有类型字段。
  - 论文 §2.2：通用 5,000 条中 977 条标为含幻觉（19.5%）。
- **与 EA 适配（三类分开）**：
  - **EA 现有能力**：`ReviewAgent` 是工具结果级证据门槛（见 §2.2），不能比较候选答案，**不能**直接用作 HaluEval 判定或对照。
  - **拟新增适配**：新写候选答案级判定模块（输入 `(knowledge, question, candidate_answer)` → 是否被支持/是否幻觉），这是新代码。
  - **外部分类基线**：使用外部 LLM 提示分类（HaluEval 论文协议：随机给正确或幻觉输出，模型回答 Yes/No）；与 EA 现有能力无关，需单独审批外部调用。
- **冻结、配对去重、盲化、分母（QA60 与对话20 统一条款）**：
  - 单元 = 配对（同一 `knowledge` + `question`；对话为 `knowledge` + `dialogue_history`）。
  - 去重：QA 按 `(规范化 knowledge, 规范化 question)` 去重；对话按 `(规范化 knowledge, 规范化 dialogue_history)` 去重；同一对只保留一条。
  - 抽样与分母：QA 60 对（计划）→ 每对取 `right_answer` 与 `hallucinated_answer` 两条，共 **120 条二分类样本**（60 支持 + 60 幻觉），分母 = 120；对话 20 对（可选，计划）→ 每对取 `right_response` 与 `hallucinated_response` 两条，共 **40 条**，分母 = 40。若只取 60 条（30 对）须另标，不与 120 混比。
  - 盲化：以固定随机种子打乱全部条目；丢弃配对 id 与"正确/幻觉"侧标记；判定输入只含 `(knowledge, question/dialogue_history, candidate_answer)`；标签只在评分时读。
  - 冻结键（只写方案，未执行）：HaluEval 版本（仓库 commit/发布日期）、选中配对的 `(knowledge, question)` / `(knowledge, dialogue_history)` 规范化哈希（SHA-256）、抽样与打乱种子、盲评与评分映射分离（判定输入不含配对 id 与正/幻觉侧标记，评分映射表单独保存）。
  - 判分：二分类 accuracy + 误拒/漏拒混淆矩阵（以"幻觉"为正类：误拒 = 把支持判成幻觉，漏拒 = 把幻觉判成支持）。
- **适配工作量**：拟新增适配 1–2 人日（纯文本二分类）。
- **污染**：2023 公开；未做模型记忆检测，风险未核实。
- **中文外推边界**：全英文；EA 是中文业务，只能说明英文幻觉识别能力。
- **限制**：底层语料再分发受限；无类型字段，不承诺类型分层。

### 4.6 FEVER（拒答/事实核查）

- **官方来源与版本**：官网 `https://fever.ai/dataset/fever.html`（含 June 2017 维基 dump 与 license 链接）；论文 arXiv 1803.05355（NAACL 2018）；代码仓库 `awslabs/fever`（created 2018-03-09）与 `sheffieldnlp/fever-baselines`。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：`awslabs/fever`、`sheffieldnlp/fever-baselines` 均 Apache-2.0（GitHub Repository）。
  - 数据：fever.ai `license.html`：标注含维基材料，按各维基条目许可，或在维基许可不可用时按 CC BY-SA 3.0。
  - 底层：2017-06 维基 dump。
  - 再分发：HF `fever/fever` 卡片列 `cc-by-sa-3.0` + `gpl-3.0`；`gpl-3.0` 对应关系未核实（疑为共享任务代码，未确认）。
- **规模与划分**：官网：185,445 claims；论文口径 train 145,449 / dev 19,998 / test 19,998（三分类 SUPPORTS / REFUTES / NOT ENOUGH INFO + 证据句）；HF `fever/fever` v1.0 行数（证据展开）：train 311,431、labelled_dev 37,566、paper_dev 18,999、unlabelled_dev 19,998、paper_test 18,567、unlabelled_test 19,998。英文。
- **与 EA 适配**：EA 现有"证据不足即拒答"是工具结果级，不是 claim 验证；需新增"检索→分类→证据对齐"链路（拟新增适配，2–3 人日）。
- **冻结、去重、分母与判分**：labelled_dev / paper_dev 抽 80 题，三类分层（约 40/30/10 或按原分布）；冻结 claim id 与维基句 id；按规范化 claim 去重；分母 = 去重后题数；label accuracy、FEVER score、evidence F1。
- **污染**：2018 公开；未做模型记忆检测，风险未核实；2017 维基时效性差。
- **中文外推边界**：英文维基。
- **限制**：test 盲测需远程提交（CodaLab 当前可用性未核实）；dev 可本地判分。

### 4.7 LongMemEval（长期记忆）

- **官方来源与版本**：仓库 `xiaowu0162/LongMemEval`（created 2024-10-10；News：2024/10 发布、2025/02 ICLR 2025、2025/09 清洗版、2026/05 V2）；论文 arXiv 2410.10813（v1 2024-10-14，v2 2025-03-04）；HF `xiaowu0162/longmemeval-cleaned`。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码与 cleaned 数据：MIT（GitHub Repository；HF 标注）。
  - 底层：生成对话（合成/LLM 生成），具体生成模型条款未核实。
  - 再分发：MIT（署名）；是否需 HF 登录/接受条款未核实。
- **规模与字段**（README "Dataset Format"）：500 题；6 个 `question_type`（`single-session-user`、`single-session-assistant`、`single-session-preference`、`temporal-reasoning`、`knowledge-update`、`multi-session`）；`question_id` 以 `_abs` 结尾为 abstention（共 30 道）；**检索评测始终跳过 30 道 abstention**（README 明写）。
  - 三种设置（README）：`oracle` = 只含证据会话（**不含干扰**）；`S` = 约 115k tokens、约 40 个会话（`max_n_haystack_filler=80`、`enforce_json_length=115000`）；`M` = 约 500 个会话（无长度上限）。
  - 检索标注字段：`answer_session_ids`（会话级相关集合）、`has_answer: true`（轮次级相关集合）、`haystack_session_ids`。
- **与 EA 适配**：
  - **oracle 不能当带干扰的检索结果**：oracle 只含证据会话、不含干扰会话；当方法返回全部证据会话时，会话级 Recall 恒为 1，无法衡量排除干扰会话的能力。因此 oracle **只作"已给证据"对照**（给定证据时回答能力），不用于检索指标。
  - 带干扰检索改用 **S**（或 M）；EA 现有记忆是本地 SQLite + 规则抽取 + 词法检索，需新增会话/轮级写入与检索适配（拟新增适配，3–4 人日）。
  - QA 准确率需 LLM judge（官方用 GPT-4o）；本卡红线禁止把数据喂给外部服务，评测阶段需另行审批或改本地判分并标注口径不同。
- **冻结、k、粒度、相关集合、去重、分母**：
  - 子集：按 6 类分层抽 70 题，其中 10 道 abstention；**检索分母 = 60**（非拒答），**abstention 10 道单独列报**（不进入检索分母）。
  - 配置：S（带干扰）；若用 M 需另标。
  - k：报告 Recall@5 与 Recall@10（session 级与 turn 级各一组）。
  - 粒度：会话级 = 检索返回的会话 id 与 `answer_session_ids` 比较；轮次级 = 命中轮次是否含 `has_answer: true`。
  - 去重：按 `question_id` 去重（同一 question_id 只保留一条）；同一 haystack 内重复会话 id 先去重。
  - 指标定义：多相关项 **Recall@k = 命中相关项数 / 全部相关项数**，再逐题平均；"任一相关项命中"另称 **Hit@k**，不叫 Recall。
  - 冻结键（只写方案，未执行）：数据集版本（如 `longmemeval-cleaned` 的 commit/发布日期）、选中 `question_id` 及每题 `haystack_session_ids` 与 `answer_session_ids`/`has_answer` 上下文哈希（SHA-256）、抽样与打乱种子、盲评与评分映射分离（评分映射表与盲评输入分开保存）。
  - 判分：检索指标只用 60 题非拒答；abstention 单独报"拒答正确率"（若做 QA）。oracle 仅作"已给证据"对照，不与 S 检索混比。
- **适配工作量**：中–高（3–4 人日）。
- **污染**：2024-10 公开、cleaned 2025-09；未做模型记忆检测，风险未核实。
- **中文外推边界**：英文对话。
- **限制**：LLM judge 需外部 API；M 约 1.5M tokens 成本高。

### 4.8 LoCoMo（长期对话记忆）

- **官方来源与版本**：仓库 `snap-research/LoCoMo`（created 2024-02-23）；项目页 `snap-research.github.io/locomo`；论文 arXiv 2402.17753 / ACL 2024（aclanthology 2024.acl-long.747）。公开版为论文 50 段对话中的 10 段（README 说明；论文 v1 为 50 段、7,512 题）。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：仓库根只有 `LICENSE.txt` = CC BY-NC 4.0；**未发现独立 MIT 代码许可**（更正原文"代码 MIT"）。
  - 数据：CC BY-NC 4.0（非商用，署名）。
  - 底层：合成/LLM 生成对话 + 图像，未核实。
  - 再分发：CC BY-NC 4.0，不可商用；原始数据不入库。
- **规模与语言**（论文 ACL 版 Table 1 + 公开文件）：公开版 10 段对话、272 会话、5,882 轮、1,986 QA；分类：single-hop 841、multi-hop 282、temporal 321、open-domain 96、adversarial 446（合计 1,986）。英文；含图像与事件摘要（多模态不适用）。
- **与 EA 适配**：对应记忆模块多会话回忆与冲突更新；需新增（拟新增适配，2–3 人日）。
- **冻结、去重、分母与判分**：选 3–4 段对话，抽 70 题（对抗题至少 20 单列）；冻结 conversation id 与 qa 索引；按规范化 question 去重；分母 = 去重后题数；LLM judge 正确率 + token F1，对抗题单列。
- **污染**：2024-02 公开且仅 10 段；未做模型记忆检测，风险未核实。
- **中文外推边界**：英文。
- **限制**：CC BY-NC 非商用；LLM judge 需外部 API；样本小。

### 4.9 API-Bank（工具调用）

- **官方来源与版本**：`AlibabaResearch/DAMO-ConvAI/tree/main/api-bank`；论文 arXiv 2304.08244 / EMNLP 2023（aclanthology 2023.emnlp-main.187）。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码：`api-bank/LICENSE` 为 Apache-2.0；仓库根 `LICENSE` 为 MIT（Alibaba Research）。两者并存，适用范围未澄清；按子目录 Apache-2.0 处理。
  - 数据：随子目录 Apache-2.0（未单列数据许可）。
  - 底层：73 个 API 为作者自实现；外部信息类 API 结果硬编码快照。
  - 再分发：Apache-2.0（署名）；原始数据不入库。
- **规模与划分**（论文 Table 2）：评测 314 对话 / 753 次 API 调用 / 73 API / 8 域 / 914 轮；训练 1,888 对话 / 2,138 API / 1,000 域 / 5,221 轮。英文。
- **与 EA 适配**：EA 现有 031/032 是 2 工具（`knowledge_search`、`business_sql`），工作台是 3 固定工具；都不是 API-Bank 的 73 API。需新增 API 选择/填参/本地评测框架适配（拟新增适配，3–4 人日）。
- **冻结、去重、分母与判分**：level-1（given desc）50 题 + level-2 30 题；冻结 dialogue id 与初始 DB 状态哈希；按规范化 dialogue 去重；分母 = 去重后题数；API 调用准确率 + 回复 ROUGE-L。
- **污染**：2023 公开；未做模型记忆检测，风险未核实。
- **中文外推边界**：英文 API 文档与对话。
- **限制**：需跑通其本地评测框架；ROUGE-L 偏弱。

### 4.10 ToolBench（工具调用，本阶段仅纸面子集）

- **官方来源与版本**：仓库 `OpenBMB/ToolBench`（created 2023-05-28）；项目页 `openbmb.github.io/ToolBench`；论文 arXiv 2307.16789（ICLR 2024 spotlight）。核查日 2026-12-30。
- **许可证（四层）**：
  - 代码/数据：仓库 Apache-2.0；README 写 "intended solely for research and educational purposes"（限制性声明）。
  - 底层：API 文档与数据源自 RapidAPI Hub，受 RapidAPI 条款约束（条款原文未打开，未核实）。
  - 再分发：Apache-2.0 + 研究/教育限制 + RapidAPI 条款；商用/再分发受限。
- **规模与语言**（论文 Table 1）：3,451 tools / 16,464 APIs / 126,486 instances / 469,585 real API calls / 49 categories；英文。
- **与 EA 适配**：EA 现有 031/032 是 2 工具、工作台是 3 固定工具；ToolBench 是 16,464 API，差异大；需新增（拟新增适配，5+ 人日）且需外部账号与费用。
- **冻结、去重、分母与判分（仅纸面子集，不可执行）**：
  - 本阶段明确**不建可执行子集**，只登记纸面统计。
  - 不可执行条件（缺一即不可执行）：(1) RapidAPI 账号/Key（付费/配额）；(2) 官方后端或 StableToolBench mock server；(3) ChatGPT 判分（ToolEval pass rate / win rate，论文报与人一致率 pass 87.1%、win 80.3%）；(4) RapidAPI 接口时效变化导致不可复现。
  - 若将来审批后执行：按 `(tool, api, instance id)` 冻结；按规范化 instruction 去重；分母 = 去重后实例数；指标 pass rate / win rate。
- **适配工作量**：高（5+ 人日）且需外部账号/费用。
- **污染**：2023 公开；未做模型记忆检测，风险未核实。
- **中文外推边界**：英文。
- **限制**：真实工具 + 远程判分 + 外部账号/费用，三项都碰红线。本阶段明确不推荐，仅可借鉴 pass rate / win rate 评测设计。

## 5. 排序推荐

| 顺位 | 数据集/子集 | 理由 | 前置条件 |
| --- | --- | --- | --- |
| 1 | **BIRD dev 60 题** | EA 的 SQL 工具链最成熟（031/032 已有 28 题 SQL 协议），EX 可本地 SQLite 执行、无需外部判分；但 BIRD 是跨库新适配，不是现有固定工具 | 先澄清 CC BY-SA 与 CC BY-NC 口径冲突；新增只读 SQLite + 跨库 schema linking 适配；原始数据不入库，只入库冻结清单与复现脚本；EX 只写 BIRD 口径，不归作 EA 现有 SQL 成绩 |
| 2 | **HaluEval QA 60 对（120 条）+ 可选对话 20 对（40 条）** | 纯文本、本地判分、成本最低；但**不能直接用现有 ReviewAgent**，需拟新增候选答案级判定模块或外部 LLM 分类基线 | 逐子集核对底层语料许可（OpenDialKG/Alpaca CC BY-NC，CNN/DM 卡片 Apache-2.0 但原文版权）后再决定；按配对去重、盲化、分母 120/40 |
| 备选 | Spider dev 80 题 | 可与 BIRD 共用 SQLite 执行器，作为冒烟与难度对照 | 区分度低，不宜作为主结果 |
| 后续 | LongMemEval S 70 题（检索 60 + abstention 10 单列） | 对应 EA 记忆模块，S 设置带干扰可测检索；oracle 仅作已给证据对照 | 检索分母 60、abstention 单列；QA 准确率需 LLM judge，须另行审批 |
| 后续 | API-Bank level-1/2 80 题 | 对应工具调用，本地可运行评测系统 | 需跑通 73 API 框架，工作量中高 |
| 暂缓 | ALCE、HotpotQA distractor、FEVER dev | 有价值但适配成本高（11B NLI / 多跳检索 / claim 验证链路），且 EA 目前无对应长文本引用或 claim 模块 | 等 EA 有长文本引用或 claim 验证模块后再评估 |
| 不推荐（本阶段） | ToolBench、LongMemEval-M、LoCoMo、HotpotQA fullwiki、Spider 2.0 | 分别涉及 RapidAPI 账号/付费/远程判分、1.5M tokens + OpenAI judge、CC BY-NC 非商用 + LLM judge + 样本小、自建全维基检索、Snowflake/BigQuery 账号与费用 | 需用户另行批准外部账号/费用/非商用范围 |

**一句话**：先跑 BIRD（SQL）与 HaluEval（幻觉识别）两套，二者都能本地判分、且不需要外部账号或费用；但 BIRD 需新增 SQLite/跨库适配、HaluEval 需新增候选答案级判定（现有 ReviewAgent 不能直接判幻觉）；ToolBench 与 LoCoMo 本阶段明确不跑。

## 6. 跑完后在简历/面试中能讲与不能讲

| 数据集 | 可以讲（前提：子集与判分已冻结、实际跑过） | 不能讲 |
| --- | --- | --- |
| BIRD | "在 BIRD dev 60 题子集上，用新增只读 SQLite 适配跑 EX（BIRD 官方口径）。" | 不能讲"达到 SOTA / 超过榜单 / 中文 Text2SQL 能力强 / 商用验证"；不能把 BIRD EX 写成 EA 现有 SQL 成绩或 031/032 成绩；不能把 dev 结果写成 holdout；不能把 EX 与 VES 混为一谈 |
| Spider | "在 Spider 1.0 dev 80 题上做冒烟与难度对照，复用同一只读执行器。" | 不能讲"Spider 1.0 test 无污染"（test 已公开）；不能讲"代表真实企业 schema" |
| ALCE | "在 ASQA oracle 60 题上用 TRUE NLI 复现了 citation recall/precision 的自动判分链路。" | 不能讲"引用完全正确"（NLI 判分有偏差）；不能讲"中文引用能力" |
| HotpotQA | "在 distractor 设置 60 题上评了答案与支撑句的 Joint EM/F1。" | 不能讲"开放域多跳能力"（fullwiki 未跑）；不能讲"中文多跳" |
| HaluEval | "在 HaluEval QA 60 对（120 条二分类）上评了幻觉识别 accuracy 与误拒/漏拒混淆矩阵。" | 不能讲"中文幻觉识别"；不能讲"覆盖所有幻觉类型"（无类型字段）；不能讲"与现有 ReviewAgent 对照"（ReviewAgent 不接收候选答案） |
| FEVER | "在 labelled dev 80 题上评了三分类与证据 F1。" | 不能讲"盲测成绩"（test 需远程提交）；不能讲"实时事实核查"（2017 维基） |
| LongMemEval | "在 LongMemEval S 设置 70 题（检索分母 60，abstention 10 单列）上报告了检索 Recall@5/10（session 级与 turn 级）；oracle 仅作已给证据对照。" | 不能讲"在 oracle 上做带干扰检索"；不能把 oracle 与 S 混比；不能讲"长期记忆 QA 准确率"（除非另行批准 LLM judge）；不能讲"中文长期记忆" |
| LoCoMo | "在 LoCoMo 公开版 3–4 段对话 70 题上做了非商用研究性复现，对抗题单列。" | 不能讲"商用效果"（CC BY-NC）；不能讲"通用长期记忆"（仅 10 段） |
| API-Bank | "在 API-Bank level-1/2 80 题上跑了本地 API 评测系统，报告调用准确率。" | 不能讲"真实线上 API 调用能力"（API 为自实现/硬编码快照）；不能讲"中文工具调用" |
| ToolBench | （本阶段不跑，仅纸面子集） | 不能讲"16,464 个真实 API 的工具调用能力"（需 RapidAPI 账号与费用，未验证） |

## 7. 未知与未核实清单

1. **BIRD 许可证冲突**：GitHub README "License Notation" 改 CC BY-SA 4.0 vs NeurIPS 2023 D&B Datasheet 写 CC BY-NC 4.0，未取得作者澄清、适用版本/生效时间未核实；NC 与 SA 义务不同不能互替，核清前不下载、不分发、不商用；BIRD 2.0 / LiveSQLBench 2.0 细节未核实；题目划分 1,789 test 未从文件核实。
2. **Spider**：代码许可 Apache-2.0 未逐文件核对；test 公开日期 2024-02-05 未打开公告原文；Spider 2.0 的账号与费用要求未实测。
3. **ALCE**：底层 ASQA/QAMPARI/ELI5 再分发条款未逐一核实；ASQA 948 为下游口径，未从官方文件逐条核实。
4. **HaluEval**：数据文件是否含幻觉类型字段未打开 JSON 核实（README 字段列表无类型字段）；CNN/Daily Mail 原文版权；OpenDialKG 与 Alpaca 为 CC BY-NC 4.0。
5. **FEVER**：HF `gpl-3.0` 对应关系未核实；CodaLab 盲测当前可用性未核实；HF 行数与论文口径差异已注明但未逐条解释。
6. **LongMemEval**：cleaned 版是否需 HF 登录/接受条款未核实；官方 judge 为 GPT-4o（需 OpenAI API）；底层生成模型条款未核实。
7. **LoCoMo**：仓库仅见 CC BY-NC 4.0 `LICENSE.txt`，未发现独立 MIT 代码许可；公开版 10 段与论文 50 段的差异以 README 说明为准。
8. **API-Bank 许可证适用范围**：仓库根 MIT 与 `api-bank/LICENSE` Apache-2.0 并存，未澄清。
9. **ToolBench**：RapidAPI 条款原文未打开，仅依据 README 声明；官方后端服务申请流程未核实。
10. **污染风险**：均为未做模型记忆检测，统一标「未核实」；**中文外推**均为定性判断，未做中文实验。
11. **EA 侧**：E0/E1、031/032、033 均为自建开发集，无独立 holdout；本次未重跑任何 EA 评测，第 2 节数字均来自仓内归档。

## 8. 参考来源（核查日 2026-12-30）

- BIRD：<https://bird-bench.github.io/>；<https://github.com/AlibabaResearch/DAMO-ConvAI/tree/main/bird>；<https://arxiv.org/abs/2305.03111>；<https://huggingface.co/datasets/birdsql/bird_mini_dev>
- Spider：<https://yale-lily.github.io/spider>；<https://github.com/taoyds/spider>；<https://arxiv.org/abs/1809.08887>；<https://spider2-sql.github.io/>
- ALCE：<https://github.com/princeton-nlp/ALCE>；<https://arxiv.org/abs/2305.14627>
- HotpotQA：<https://hotpotqa.github.io>；<https://github.com/hotpotqa/hotpot>；<https://arxiv.org/abs/1809.01266>；<https://huggingface.co/datasets/hotpotqa/hotpot_qa>
- HaluEval：<https://github.com/RUCAIBox/HaluEval>；<https://arxiv.org/abs/2305.11747>
- FEVER：<https://fever.ai/dataset/fever.html>；<https://fever.ai/download/fever/license.html>；<https://arxiv.org/abs/1803.05355>；<https://github.com/awslabs/fever>；<https://huggingface.co/datasets/fever/fever>
- LongMemEval：<https://github.com/xiaowu0162/LongMemEval>；<https://arxiv.org/abs/2410.10813>；<https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned>
- LoCoMo：<https://github.com/snap-research/LoCoMo>；<https://snap-research.github.io/locomo>；<https://arxiv.org/abs/2402.17753>
- API-Bank：<https://github.com/AlibabaResearch/DAMO-ConvAI/tree/main/api-bank>；<https://arxiv.org/abs/2304.08244>
- ToolBench：<https://github.com/OpenBMB/ToolBench>；<https://openbmb.github.io/ToolBench/>；<https://arxiv.org/abs/2307.16789>
- EA 仓内证据：`docs/evaluation_runs/enterprise/`、`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/033-tiered-memory.md`、`docs/enterprise/036-observability-loadtest.md`、`docs/enterprise_agent_demo.md`
