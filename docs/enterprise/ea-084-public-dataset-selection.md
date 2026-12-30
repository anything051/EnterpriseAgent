# EA-084 公开数据集选型核查

- 日期：2026-12-30（Asia/Shanghai）
- 分支：`sol/ea-084-public-dataset-selection`
- 基线：`ff46e9ea`（EA-083F 交付；完整 40 位 SHA 见最终回执）
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**只读选型核查**。本卡未下载任何数据集、未运行任何评测、未改产品代码/依赖/历史档案；联网仅查官方只读来源（数据集官网、论文、许可证原文），核查日均为 2026-12-30。未注册账号、未付费、未上传、未把任何数据喂给外部服务、未接触 holdout。
- 贡献归属：本文由 AI 按任务卡完成核查与撰写；范围与红线来自任务卡与 2026-12-30 技术负责人终审信。用户未亲自编写或复核本文内容。

## 1. 口径与红线

1. **先 EA 自身证据，再谈公开集**：本文先盘点 EnterpriseAgent 仓内已归档证据（第 2 节），再逐套核查候选公开数据集（第 4 节）。README.md 中 022 的 A–D development 每组 120 题是 **CourseRAG** 结果，不计入 EnterpriseAgent，也不得与 EA 结果混用或借作 EA 外部背书。
2. **计划样本数不是实测**：第 4 节给出的 50–100 题子集规模均为**计划**，尚未运行；不得在任何汇报或简历中写成"已评测"。
3. **数字来源与日期**：每个数字注明官方出处与核查日（2026-12-30）。二手摘要只用于定位线索，不作为最终口径；无法确认的一律标「未核实」。
4. **许可证分三层核**：代码、数据（标注/题目）、底层语料（维基、Reddit、RapidAPI 等）分别核对；受限来源不绕过。
5. **本阶段不落地执行**：本卡只产出本文与交接文档；下载、冻结、评测需另开卡并另行审批（涉及外部账号/判分服务/费用时）。

## 2. EnterpriseAgent 现有证据盘点（按模块、版本、数据与评分口径）

所有数字均来自仓内已归档文件，未在本次核查中重跑。EA 现有评测**全部是自建开发集**，没有独立 holdout，也没有公开基准成绩。

| 模块 | 版本/归档 | 数据与规模 | 评分口径 | 已归档结果（原文引用） | 边界 |
| --- | --- | --- | --- | --- | --- |
| E0/E1 单智能体 | `enterprise-dev-20261120`，数据集 `enterprise-dev-v0.5.0`，代码 `314a6d94` | 5 条预登记 case（4 业务 + 1 权限），合成快照 `qh-2026-06-v1`，`qwen3.5:9b` + `nomic-embed-text`，PostgreSQL 17.12 | 任务成功、权限阻断、SQL/API/制度来源覆盖、延迟 P50/P95、Token（仅供应商有记录样本） | E0 任务成功 1/4、E1 4/4；权限 1/1；SQL 3/3；API 2/2；制度 E0 0/3、E1 3/3；P50/P95 E0 10046.74/13084.31 ms、E1 8683.92/12811.57 ms；Token 输入/输出 E0 1685/234（3/4 有记录）、E1 2243/294 | 小型功能开发集，非统计结论；来源：`docs/evaluation_runs/enterprise/enterprise-dev-20261120/` |
| E1/E2 可靠性 | `enterprise-reliability-20261120`，数据集 `enterprise-reliability-dev-v0.6.0`，代码 `b2f2452a` | 7 条 case（4 常规 + 1 瞬时故障 + 1 永久故障 + 1 权限），同模型与快照 | 业务任务、瞬时恢复、永久故障安全保留、权限阻断、延迟、Token | E1 全部业务 4/6、常规 4/4、瞬时恢复 0/1、永久保留 1/1、权限 1/1；E2 5/6、4/4、1/1、1/1、1/1；E2-no-retry 0/2（仅两条故障） | 样本量不足以推断总体改善；来源：`docs/evaluation_runs/enterprise/enterprise-reliability-20261120/` |
| 工具调用（031） | `enterprise-tool-calling-v031`，`development` | 36 题（28 SQL + 14 知识），`strong-model`=deepseek-chat、`local`=qwen3.5:9b | 工具选择准确率、SQL 执行正确（28 题为分母）、知识命中（14 题为分母） | strong：执行 28/28、知识 14/14、工具选择 36/36；local：执行 22/28（0.7857）、知识 14/14、工具选择 36/36 | 单轮开发集；来源：`docs/evaluation_runs/enterprise/031-tool-calling/` |
| 多 Agent（032） | `enterprise-multi-agent-v032`，`development` | 44 题（36 可答 + 8 拒答探针） | 总正确、SQL 执行正确、拒答探针正确、延迟/调用次数 | strong：baseline 38/44、multi_agent 40/44，SQL 执行 28/28 vs 25/28；local：33/44 vs 37/44，SQL 执行 22/28 vs 21/28 | 归档重算；错误分类含 AI 人工判读；来源：`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/032-sql-deviation.md` |
| 分级记忆（033） | `data/enterprise_agent/evaluation/v0.7.0/memory_cases.jsonl` | 自建 25 题多轮/多会话脚本（15 语义回忆、10 情景回忆、12 组同级冲突更新、1 组过期失效、2 组独立偏好并存），本地 SQLite | 语义/情景回忆、冲突与过期、跨 owner 隔离、删除后重放保护 | 规则抽取 + 词法检索，非通用大模型记忆；详见 `docs/enterprise/033-tiered-memory.md` | 开发/回归集，不是独立 holdout，未用真实用户数据 |
| SQL 拒答与证据审查 | EA-007/012/012F/035 | 合成场景与离线对照（如 11 例除法拒答对照） | 误拒/漏拒/正确/复核、证据形态门槛（空行、全 NULL、畸形结构） | 仅离线合成对照，不执行 SQL、不连数据库；详见 `docs/enterprise/sql-refusal-controls.md`、`docs/enterprise/sql-score-provenance.md` | 不代表真实业务分布 |
| 可观测性与压测（036） | `036-observability-loadtest`（2026-12-18） | 并发 1/5/10/20 各 20 请求，真实 `qwen3.5:9b` + `nomic-embed-text`，hybrid 检索，`rerank_status=disabled`，`validation_mode=off` | 吞吐、P50/P95、错误率、拒答率、trace 落盘 | 并发 1/5/10/20 的 P50 分别为 1511.26 / 7796.97 / 15715.44 / 20956.15 ms，错误率 0.0% | 不宣称重排或审阅阶段性能；来源：`docs/enterprise/036-observability-loadtest.md` |
| 前端/RBAC/容器（037）与 V1.0 部署 | `docs/enterprise/037-frontend-rbac-docker.md`、`docs/handoff/V1.0.md` | 合成/断网验证 | 权限、角色可见性、容器冒烟 | 见归档文档 | 真实浏览器布局、真实模型耗时等未核实 |
| 近期工作台/记忆卡（EA-079～083F） | `docs/handoff/EA-08*.md` | 断网合成 AppTest 与契约测试 | 只读 GET 次数、比较状态、记忆定位 | 例如 EA-083F 专项 1 passed、16 文件回归 131 passed、非 live 全量 1127 passed / 40 skipped | 断网合成，不代表真实模型或同版双 job |

**EA 能力边界小结**：EA 现有工具只有 3 个（`sales_summary` SQL 只读、`inventory_status` HTTP、`warehouse_policy` 制度检索）；SQL 走只读 PostgreSQL 角色与参数化白名单；记忆是本地 SQLite + 规则抽取 + 词法检索；RAG 证据审查是短答案 + 证据 ID + 拒答原因，不是长文本逐句引用。**因此任何公开集的"适配"都必须先说明与这 3 个工具/短答案证据形态的差距。**

## 3. 候选数据集总表

核查日均为 2026-12-30；"标签"列指评测集是否有公开金标。

| 数据集 | 任务 | 官方入口（核查日） | 数据许可证 | 规模（官方口径） | 语言 | 标签/判分 |
| --- | --- | --- | --- | --- | --- | --- |
| BIRD | Text2SQL | bird-bench.github.io；arXiv 2305.03111 | **口径冲突**：GitHub 徽章 CC BY-SA 4.0；NeurIPS 数据集声明 CC BY-NC 4.0；mini-dev HF 标 CC BY-SA 4.0 | 12,751 题（9,428/1,534/1,789），95 库，37 域，33.4 GB | 英文 | dev 有 gold；test 隐藏；EX + VES |
| Spider 1.0 | Text2SQL | yale-lily.github.io/spider；arXiv 1809.08887 | CC BY-SA 4.0 | 10,181 题 / 5,693 SQL / 200 库 / 138 域；7,000/1,034/2,147 | 英文 | test 已于 2024-02-05 公开；EX / 精确集合匹配 |
| ALCE | 带引用生成 | github.com/princeton-nlp/ALCE；arXiv 2305.14627 | 仓库 MIT；底层 ASQA/QAMPARI/ELI5 未逐一核实 | ASQA 948、QAMPARI 1,000、ELI5 1,000（论文口径） | 英文 | 无逐句引用金标；NLI（TRUE 11B）自动判分 |
| HotpotQA | 多跳 QA | hotpotqa.github.io；arXiv 1809.01266 | CC BY-SA 4.0（含处理后维基语料） | 113k 题；train 90,447、dev 7,405、test 7,405 隐藏 | 英文 | dev 有答案/支撑句；test 远程评测服务器 |
| HaluEval | 幻觉识别 | github.com/RUCAIBox/HaluEval；arXiv 2305.11747 | 仓库 MIT；底层 HotpotQA/OpenDialKG/CNN-DM/Alpaca 未逐一核实 | 35,000（QA 10k、对话 10k、摘要 10k、通用 5k） | 英文 | 有公开标签；本地二分类准确率 |
| FEVER | 事实核查 | fever.ai/dataset/fever.html；arXiv 1803.05355 | 基于维基：按维基条款或 CC BY-SA 3.0；HF 另列 gpl-3.0（对应关系未核实） | 185,445 claims（145,449/19,998/19,998） | 英文 | dev 有标签；test 盲测（CodaLab，可用性未核实） |
| LongMemEval | 长期记忆 | github.com/xiaowu0162/LongMemEval；arXiv 2410.10813 | MIT（代码与 cleaned 数据） | 500 题；S≈115k tokens、M≈500 会话（约 1.5M tokens）、oracle | 英文 | 有答案；LLM judge（GPT-4o，需外部 API） |
| LoCoMo | 长期对话记忆 | github.com/snap-research/LoCoMo；arXiv 2402.17753 | 数据 **CC BY-NC 4.0**（非商用）；代码 MIT（未逐行核对） | 公开版 10 段对话、约 5,900 轮、1,986 QA（含 446 对抗题） | 英文 | 有答案；LLM judge + token F1 |
| API-Bank | 工具调用 | github.com/AlibabaResearch/DAMO-ConvAI/tree/main/api-bank；arXiv 2304.08244 | 子目录 LICENSE 为 Apache-2.0；仓库根 LICENSE 为 MIT（适用范围未澄清） | 评测 314 对话 / 753 调用 / 73 API / 8 域；训练 1,888 对话 / 2,138 API | 英文 | 有标注；本地可运行 API 评测系统 |
| ToolBench | 工具调用 | github.com/OpenBMB/ToolBench；arXiv 2307.16789 | 仓库 Apache-2.0，但 README 限研究/教育用途；数据源自 RapidAPI，受其条款约束 | 3,451 工具 / 16,464 API / 126,486 实例 / 49 类 | 英文 | ToolEval（ChatGPT 判分）+ 真实 RapidAPI 调用 |

## 4. 逐套核查

每套固定回答：官方来源与版本、许可证（代码/数据/底层语料分开）、规模与语言、与 EA 模块的适配（输入输出映射与评分口径）、建议子集与冻结/去重/评分/防污染、适配工作量、污染风险、中文外推边界、限制（无公开标签/真实工具/远程判分）。

### 4.1 BIRD（Text2SQL）

- **官方来源与版本**：官网 `https://bird-bench.github.io/`；仓库 `AlibabaResearch/DAMO-ConvAI/tree/main/bird`；论文 arXiv 2305.03111（NeurIPS 2023 D&B）。核查对象为 BIRD-SQL 1.0；另有 BIRD mini-dev（500 题，SQLite/MySQL/PostgreSQL 对齐，HF `birdsql/bird_mini_dev`，页面 2026-10 更新）；官网还预告 BIRD 2.0 / LiveSQLBench 2.0 / DII v1.0，细节未核实。核查日 2026-12-30。
- **许可证**：代码与数据同一仓库。**口径冲突**：GitHub README 徽章为 CC BY-SA 4.0；NeurIPS 论文的数据集声明写 "we claim that this dataset should be distributed under CC BY-NC 4.0"；mini-dev HF 卡片标 `cc-by-sa-4.0`。底层数据库来自 Kaggle、Relation.vit 等，论文称各库分别属 Public Domain / CC-BY / CC-BY-SA，需逐库核对。**结论**：再分发或商用前必须向作者澄清；在澄清前按更严格的 CC BY-NC 处理，原始数据不入库、不随仓分发。
- **规模与语言**：12,751 题（train 9,428 / dev 1,534 / test 1,789），95 库（69/11/15），37 专业领域，33.4 GB；全英文。
- **与 EA 适配**：EA 侧对应 `sales_summary` 只读 SQL 与 031/032 的 SQL 生成/执行/拒答协议。
  - 输入映射：`(question, db_id, evidence, schema)` → 模型生成 SQL → 只读 SQLite 执行。
  - 输出映射：预测结果集 vs gold 结果集；评分用官方 EX（集合相等，忽略行序并去重）。VES 需多次计时，论文自述受硬件/系统波动影响，建议只作可选指标、不作为主分。
  - EA 差距：EA 用 PostgreSQL 参数化白名单，BIRD 是 SQLite 任意 SQL；需新增只读 SQLite 沙盒、超时/行数上限、结果归一化，不能把 BIRD 的写操作能力带进 EA。
- **建议子集（计划，未运行）**：dev 抽 60 题（50–100 量级），按 `db_id` 分层，难度约 simple 3 : moderate 3 : challenging 2；冻结 `question_id` 白名单与文件 SHA-256 到脚本，原始数据不入库。去重：按 `(db_id, 规范化 question)` 去重，并人工排除与 EA 031/032 题语义重复项。防污染：只用 dev；gold SQL 与 evidence 不进入任何训练/微调；不按 test 调参。
- **适配工作量**：中高（AI 辅助约 2–4 人日）：SQLite 执行器、只读与超时约束、结果归一化、分层抽样/冻结脚本、文档契约与测试。
- **污染/泄漏风险**：BIRD 2023 年公开，主流模型训练语料很可能已包含 dev 题与 evidence，dev 只能视为"可能已见"；test 隐藏但不适合本地复现。
- **中文外推边界**：全英文 schema/列名/值。结果只能说明"英文跨库 SQL 生成与执行"，不能外推 EA 的中文业务问句、中文列值、参数化只读工具链；若翻译成中文只能称派生集。
- **限制**：test 无公开标签且需 leaderboard 提交；dev 可本地执行、无远程判分；33.4 GB 全量不现实，需只取子集所需库。

### 4.2 Spider（Text2SQL）

- **官方来源与版本**：官网 `https://yale-lily.github.io/spider`；仓库 `taoyds/spider`；论文 arXiv 1809.08887（EMNLP 2018）。Spider 1.0 已于 2024-02-05 关闭 leaderboard 并公开 test 集；后继 Spider 2.0（2024-11，ICLR 2025 Oral，632 题）需 Snowflake/BigQuery 账号，仅部分 gold，代码 MIT。核查日 2026-12-30。
- **许可证**：数据 CC BY-SA 4.0（官网与 HF 卡片一致）；代码仓库许可证未逐文件核对（未核实）；Spider 2.0 代码 MIT。
- **规模与语言**：10,181 题 / 5,693 唯一 SQL / 200 库 / 138 域；train 7,000 / dev 1,034 / test 2,147；英文；SQLite。
- **与 EA 适配**：与 BIRD 共用只读 SQLite 执行器与 EX 口径；schema 干净、库小、难度低于 BIRD。EA 差距同 BIRD（PostgreSQL 参数化 → SQLite 任意 SQL）。
- **建议子集（计划）**：dev 抽 80 题，按 hardness + `db_id` 分层；冻结 id 与文件哈希；按 `(db_id, 规范化 query)` 与 question 去重。
- **适配工作量**：低–中（1–2 人日），可与 BIRD 共用执行器。
- **污染/泄漏风险**：2018 年公开，几乎肯定已进训练语料；test 已公开，不能当无污染 holdout。
- **中文外推边界**：同 BIRD，英文；schema 简洁，不代表真实脏数据与大库。
- **限制**：本地可执行判分，无远程判分；区分度低（强模型已接近饱和），更适合当冒烟与基线。

### 4.3 ALCE（RAG 引用）

- **官方来源与版本**：仓库 `princeton-nlp/ALCE`；论文 arXiv 2305.14627（EMNLP 2023）。三个子集 ASQA、QAMPARI、ELI5；仓库提供 top-100 检索结果与 oracle 检索（top-5 可达原 top-100 召回）。核查日 2026-12-30。
- **许可证**：仓库 MIT（GitHub 页面标注）。底层语料未逐一核对：ASQA 源自 AmbigQA/维基（2018-12-20 快照，维基 CC BY-SA），QAMPARI 源自维基，ELI5 源自 Reddit/Common Crawl 的 Sphere 语料（论文称检索语料已排除 Reddit 页面）。三者的具体再分发条款未核实。
- **规模与语言**：ASQA 948、QAMPARI 1,000、ELI5 1,000（论文与第三方引用的口径，未打开原文件逐条核对）；英文长文本。
- **与 EA 适配**：对应 EA 的 RAG 证据支持与引用审查，但 EA 当前是短答案 + 证据 ID + 拒答原因，不是长文本逐句引用。
  - 输入映射：`(question, top-k passages)` → 带 `[n]` 引用的长答案。
  - 输出映射：答案按句切分，用 TRUE NLI 模型判"被引用段落是否蕴含该句"，得 citation recall / precision；正确性按 ASQA EM recall、QAMPARI EM precision/recall@5、ELI5 claim recall。
  - EA 差距：需新增长文本生成与引用格式、句子切分与 NLI 判分链路。
- **建议子集（计划）**：ASQA 60 题（oracle 检索，控制成本）+ ELI5 20 题；冻结 question_id 与 passage 哈希。
- **适配工作量**：高（3–5 人日）：需下载约 11B 的 TRUE NLI 模型与 GPU/CPU 推理。
- **污染/泄漏风险**：三个子集均公开多年，模型可能见过答案与段落；维基快照停在 2018，与模型新知识冲突时反而考验"以证据为准"，但需在报告中说明。
- **中文外推边界**：全英文；TRUE NLI 为英文模型，中文需换判分模型并标注口径不可比。
- **限制**：无逐句引用金标，依赖 NLI 模型自动判分（判分模型偏差）；需重模型推理，无远程判分服务。

### 4.4 HotpotQA（RAG 多跳）

- **官方来源与版本**：官网 `https://hotpotqa.github.io`；仓库 `hotpotqa/hotpot`；论文 arXiv 1809.01266（EMNLP 2018）。核查日 2026-12-30。
- **许可证**：数据与处理后的维基语料均为 CC BY-SA 4.0。
- **规模与语言**：113k 题；HF 行数 train 90,447 / dev 7,405 / test 7,405（论文口径 train 90,564）；distractor 设 10 段（2 gold + 8 干扰），fullwiki 需检索约 5M 篇维基；英文；带句级 supporting facts。
- **与 EA 适配**：对应 EA 的多跳检索与证据溯源；EA 有 hybrid 检索与证据 ID，但无多跳推理与句级支撑标注。
  - 输入映射：`(question, 10 paragraphs)` → 答案 + 支撑句。
  - 输出映射：Ans EM/F1、Sup EM/F1、Joint EM/F1。
  - 建议只用 distractor（fullwiki 需自建全维基检索，成本高）。
- **建议子集（计划）**：dev 抽 60 题（bridge 与 comparison 各半，偏 hard）；冻结 id 与段落哈希；按规范化 question 去重。
- **适配工作量**：中（2–3 人日，distractor）。
- **污染/泄漏风险**：2018 年公开，几乎肯定在训练语料；dev 只能作"已见风险"对照。
- **中文外推边界**：英文维基；中文多跳需自建，不能直接外推。
- **限制**：test 无公开标签，需官方远程评测服务器（当前可用性未核实）；fullwiki 需自建检索。

### 4.5 HaluEval（拒答/幻觉）

- **官方来源与版本**：仓库 `RUCAIBox/HaluEval`；论文 arXiv 2305.11747（EMNLP 2023）。核查日 2026-12-30。
- **许可证**：仓库 MIT。底层语料未逐一核对：QA 子集基于 HotpotQA（CC BY-SA 4.0），对话子集基于 OpenDialKG，摘要子集基于 CNN/Daily Mail，通用 5k 基于 Alpaca（Stanford；其数据条款未在本次核查中打开原文，未核实）。数据再分发需逐子集核对，尤其 CNN/DM 与 Alpaca 的限制。
- **规模与语言**：35,000 条（QA 10k、知识对话 10k、摘要 10k、通用人工标注 5k）；英文；有正常/幻觉成对样本与幻觉类型（Type-I～IV）。
- **与 EA 适配**：对应 EA 的拒答与证据支持审查（`unsupported_claims`、`incomplete_answer`、`sql-refusal-controls`）。
  - 输入映射：`(knowledge, question, candidate_answer)` → 二分类"是否被知识支持"。
  - 输出映射：准确率 + 误拒/漏拒混淆矩阵；EA 的 `ReviewAgent` 可作为被测对象或对照基线。
- **建议子集（计划）**：QA 子集 60 题（30 正确 + 30 幻觉，按幻觉类型分层）+ 对话子集 20 题；冻结 id 与配对关系。
- **适配工作量**：低–中（1–2 人日）：纯文本二分类，无需数据库/工具/远程判分。
- **污染/泄漏风险**：2023 年公开，模型可能见过；但"判断给定回答是否幻觉"较难直接记忆答案，仍按已见风险标注。
- **中文外推边界**：全英文；EA 是中文业务，只能说明英文幻觉识别能力，中文需自建对照。
- **限制**：无远程判分；数据再分发受底层语料限制。

### 4.6 FEVER（拒答/事实核查）

- **官方来源与版本**：官网 `https://fever.ai/dataset/fever.html`；论文 arXiv 1803.05355（NAACL 2018）。官方 GitHub 仓库链接未在本次核查中确认（未核实）。核查日 2026-12-30。
- **许可证**：标注基于维基，按维基条款或 CC BY-SA 3.0；HF 卡片另列 `gpl-3.0`（对应代码还是数据未核实）；使用 2017-06 维基 dump。
- **规模与语言**：185,445 claims（train 145,449 / dev 19,998 / test 19,998，论文口径；HF 行数因证据行展开而不同：paper_dev 18,999、paper_test 18,567）；三分类 SUPPORTS / REFUTES / NOT ENOUGH INFO + 证据句；英文。
- **与 EA 适配**：对应 EA 的"证据不足即拒答"（NOT ENOUGH INFO）。
  - 输入映射：`(claim, retrieved wiki sentences)` → 标签 + 证据句。
  - 输出映射：label accuracy、FEVER score（标签 + 证据正确）、evidence F1。
  - EA 无 claim 验证模块，需新增"检索→分类→证据对齐"链路。
- **建议子集（计划）**：labelled dev 抽 80 题，三类分层（约 40/30/10 或按原分布）；冻结 id 与维基句 id。
- **适配工作量**：中（2–3 人日）。
- **污染/泄漏风险**：2018 年公开，训练语料大概率包含；2017 维基时效性差。
- **中文外推边界**：英文维基；中文事实核查需自建。
- **限制**：test 盲测需远程提交（CodaLab 当前可用性未核实）；dev 可本地判分。

### 4.7 LongMemEval（长期记忆）

- **官方来源与版本**：仓库 `xiaowu0162/LongMemEval`（ICLR 2025）；论文 arXiv 2410.10813；数据 `xiaowu0162/longmemeval-cleaned`（2025-09 清洗版；原 HF 数据集已标记 deprecated，两版结果不可直接比）。核查日 2026-12-30。
- **许可证**：代码与 cleaned 数据 MIT（GitHub/HF 标注）；是否需 HF 登录/接受条款未核实。
- **规模与语言**：500 题；6 类问题 + 30 道 abstention（`_abs`）；三种设置：S（约 115k tokens、40–60 个会话）、M（约 500 会话、约 1.5M tokens）、oracle（仅证据会话）；英文对话历史。
- **与 EA 适配**：对应 EA 的三级记忆（工作/情景/语义）+ 词法检索。
  - 输入映射：多会话对话历史 → 写入记忆 → `(question, 当前时间)` → 答案。
  - 输出映射：QA 准确率（LLM judge，官方用 GPT-4o）；检索指标 Recall@k / NDCG@k（跳过 30 道 abstention）；turn/session 级 recall 用 `has_answer` 与 `answer_session_ids`。
  - 建议先用 oracle 或只报检索 recall（不依赖外部判分），再视审批情况决定是否用 LLM judge。
- **建议子集（计划）**：按 7 类分层抽 70 题（含 10 道 abstention）；固定 `question_id` 与 haystack 哈希。
- **适配工作量**：中–高（3–4 人日）。
- **污染/泄漏风险**：2024-10 公开，cleaned 版 2025-09 公开；模型可能见过题目与答案；abstention 需单独报告。
- **中文外推边界**：英文对话；EA 中文业务记忆需自建中文对照。
- **限制**：LLM 判分需外部 API（本卡红线禁止喂数据给外部服务，评测阶段需另行审批或改本地判分并标注口径不同）；M 设置约 1.5M tokens 成本高。

### 4.8 LoCoMo（长期对话记忆）

- **官方来源与版本**：仓库 `snap-research/LoCoMo`；项目页 `snap-research.github.io/locomo`；论文 arXiv 2402.17753（ACL 2024）。公开版为 10 段对话（arXiv v1 为 50 段，README 说明公开版是保留长对话的子集）。核查日 2026-12-30。
- **许可证**：**数据 CC BY-NC 4.0（非商用）**；代码 MIT（仓库 LICENSE 未逐行核对）。
- **规模与语言**：公开版 10 段对话、约 272 个会话、约 5,900 轮；1,986 QA（其中 446 道对抗题）；英文；类别为 single-hop、multi-hop、temporal、open-domain、adversarial；含图像与事件摘要（多模态部分不适用）。
- **与 EA 适配**：对应 EA 记忆模块的多会话回忆与冲突更新。
  - 输入映射：10 段长对话 → 写入记忆 → 各类问题 → 答案。
  - 输出映射：LLM judge 正确率 + token F1；对抗题单列。
- **建议子集（计划）**：选 3–4 段对话（覆盖不同长度），抽 70 题，其中对抗题至少 20 题单列；固定 conversation id 与 qa 索引。
- **适配工作量**：中（2–3 人日）。
- **污染/泄漏风险**：2024-02 公开且规模小（10 段），被训练语料记住的风险高，按已见风险处理。
- **中文外推边界**：英文；CC BY-NC 限制商用表述，不能把基于 LoCoMo 的结果写成商业产品验证。
- **限制**：LLM judge 需外部 API；非商用许可；样本量小。

### 4.9 API-Bank（工具调用）

- **官方来源与版本**：`AlibabaResearch/DAMO-ConvAI/tree/main/api-bank`；论文 arXiv 2304.08244（EMNLP 2023）。核查日 2026-12-30。
- **许可证**：子目录 `api-bank/LICENSE` 为 Apache-2.0；仓库根 `LICENSE` 为 MIT（两者并存，适用范围未澄清，建议按子目录 Apache-2.0 处理）。73 个 API 为作者自实现；外部信息类 API 的结果被硬编码快照以保证可复现。
- **规模与语言**：评测 314 段对话 / 753 次 API 调用 / 73 API / 8 域 / 914 轮；训练 1,888 段 / 2,138 API / 1,000 域；英文。
- **与 EA 适配**：对应 EA 的 3 个工具（`sales_summary`、`inventory_status`、`warehouse_policy`）与 031/032 工具选择协议。
  - 输入映射：多轮对话 + API 描述 → 选择 API → 填参调用 → 回复。
  - 输出映射：API 调用准确率（预测调用与人工标注是否执行相同查询/修改并返回相同结果）+ 回复 ROUGE-L。
  - 评测需本地运行其 73 API 评测系统，每例前重置 API 数据库状态；EA 侧需写适配层。
- **建议子集（计划）**：level-1（given desc）50 题 + level-2 30 题；固定 dialogue id 与初始 DB 状态哈希。
- **适配工作量**：中–高（3–4 人日）。
- **污染/泄漏风险**：2023 年公开，训练集与评测集同源格式；模型可能见过对话。
- **中文外推边界**：英文 API 文档与对话；EA 中文工具调用需自建中文对照。
- **限制**：真实工具执行在本地完成（非远程判分），但需跑通其评测框架；回复质量用 ROUGE-L 偏弱。

### 4.10 ToolBench（工具调用）

- **官方来源与版本**：仓库 `OpenBMB/ToolBench`；项目页 `openbmb.github.io/ToolBench`；论文 arXiv 2307.16789（ICLR 2024 spotlight）。核查日 2026-12-30。
- **许可证**：仓库 Apache-2.0，但 README 声明 "intended solely for research and educational purposes"；API 文档与数据源自 RapidAPI Hub，受 RapidAPI 条款约束（条款原文未打开）；真实 API 调用需 RapidAPI key 或官方后端服务（需申请表单）。商用/再分发受限。
- **规模与语言**：3,451 工具 / 16,464 API / 126,486 实例 / 49 类；英文。
- **与 EA 适配**：概念上对应 EA 的工具调用，但差异大。
  - 输入映射：指令 + API 文档 → 多步调用 → 最终答案。
  - 输出映射：ToolEval 的 Pass Rate（200 步内成功）与 Win Rate（ChatGPT 偏好）。
- **适配工作量**：高（5+ 人日）且需外部账号与费用。
- **污染/泄漏风险**：2023 年公开；RapidAPI 接口时效变化导致不可复现。
- **中文外推边界**：英文。
- **限制**：真实工具（RapidAPI）+ 远程判分（ChatGPT）+ 外部账号/费用，三项都碰红线。**本阶段明确不推荐**，仅可借鉴其 pass rate / win rate 的评测设计。

## 5. 排序推荐

| 顺位 | 数据集/子集 | 理由 | 前置条件 |
| --- | --- | --- | --- |
| 1 | **BIRD dev 60 题** | EA 的 SQL 工具链最成熟（031/032 已有 28/36 题协议），EX 可本地 SQLite 执行、无需外部判分，能直接补齐"公开集 vs 自建集"的证据缺口；与 EA 现有 SQL 拒答/证据审查可衔接 | 先澄清 CC BY-SA 与 CC BY-NC 的口径冲突；原始数据不入库，只入库冻结清单与复现脚本 |
| 2 | **HaluEval QA 60 题 + 对话 20 题** | 纯文本、本地判分、成本最低，直接对应 EA 的拒答/证据支持审查；可作为 `ReviewAgent` 的对照基线 | 逐子集核对底层语料许可证（CNN/DM、Alpaca）后再决定是否只取 QA 子集 |
| 备选 | Spider dev 80 题 | 可与 BIRD 共用 SQLite 执行器，作为冒烟与难度对照 | 区分度低，不宜作为主结果 |
| 后续 | LongMemEval oracle 70 题（只报检索 recall） | 对应 EA 记忆模块，oracle 设置成本低；但 QA 准确率需 LLM judge，须另行审批 | 先做检索指标，不调用外部判分 |
| 后续 | API-Bank level-1/2 80 题 | 对应工具调用，本地可运行评测系统 | 需跑通 73 API 框架，工作量中高 |
| 暂缓 | ALCE、HotpotQA distractor、FEVER dev | 有价值但适配成本高（11B NLI / 多跳检索 / claim 验证链路），且 EA 目前无对应长文本引用或 claim 模块 | 等 EA 有长文本引用或 claim 验证模块后再评估 |
| 不推荐（本阶段） | ToolBench、LongMemEval-M、LoCoMo、HotpotQA fullwiki、Spider 2.0 | 分别涉及 RapidAPI 账号/付费/远程判分、1.5M tokens + OpenAI judge、CC BY-NC 非商用 + LLM judge + 样本小易污染、自建全维基检索、Snowflake/BigQuery 账号与费用 | 需用户另行批准外部账号/费用/非商用范围 |

**一句话**：先跑 BIRD（SQL）与 HaluEval（幻觉识别）两套，二者都能本地判分、与 EA 现有模块最贴近、且不需要外部账号或费用；ToolBench 与 LoCoMo 本阶段明确不跑。

## 6. 跑完后在简历/面试中能讲与不能讲

> 当前**尚未运行**任何一套；下表是"若按本报告口径跑完"的表述边界。未跑之前，任何"已评测"的说法都不成立。

| 数据集 | 能讲 | 不能讲 |
| --- | --- | --- |
| BIRD | "在 BIRD dev 固定 60 题上，用只读 SQLite 执行 EX 评测，对比了 X 与 Y 的执行正确率与超时率；原始数据不入库，只保留冻结清单与脚本。" | 不能讲"达到 SOTA / 超过榜单 / 中文 Text2SQL 能力强 / 商用验证"；不能把 dev 结果写成 holdout；不能把 EX 与 VES 混为一谈 |
| Spider | "在 Spider 1.0 dev 80 题上做冒烟与难度对照，复用同一只读执行器。" | 不能讲"Spider 1.0 test 无污染"（test 已公开）；不能讲"代表真实企业 schema" |
| ALCE | "在 ASQA oracle 60 题上用 TRUE NLI 复现了 citation recall/precision 的自动判分链路。" | 不能讲"引用完全正确"（NLI 判分有偏差）；不能讲"中文引用能力" |
| HotpotQA | "在 distractor 设置 60 题上评了答案与支撑句的 Joint EM/F1。" | 不能讲"开放域多跳能力"（fullwiki 未跑）；不能讲"中文多跳" |
| HaluEval | "在 HaluEval QA 60 题上评了幻觉识别准确率与误拒/漏拒，并与 ReviewAgent 对照。" | 不能讲"中文幻觉识别"；不能讲"覆盖所有幻觉类型" |
| FEVER | "在 labelled dev 80 题上评了三分类与证据 F1。" | 不能讲"盲测成绩"（test 需远程提交）；不能讲"实时事实核查"（2017 维基） |
| LongMemEval | "在 LongMemEval oracle 70 题上报告了检索 Recall@k / NDCG@k（跳过 abstention 并单列）。" | 不能讲"长期记忆 QA 准确率"（除非另行批准 LLM judge）；不能讲"中文长期记忆" |
| LoCoMo | "在 LoCoMo 公开版 3–4 段对话 70 题上做了非商用研究性复现，对抗题单列。" | 不能讲"商用效果"（CC BY-NC）；不能讲"通用长期记忆"（仅 10 段、易污染） |
| API-Bank | "在 API-Bank level-1/2 80 题上跑了本地 API 评测系统，报告调用准确率。" | 不能讲"真实线上 API 调用能力"（API 为自实现/硬编码快照）；不能讲"中文工具调用" |
| ToolBench | （本阶段不跑） | 不能讲"16,464 个真实 API 的工具调用能力"（需 RapidAPI 账号与费用，未验证） |

## 7. 未知与未核实清单

1. **BIRD 许可证冲突**：GitHub CC BY-SA 4.0 vs NeurIPS 声明 CC BY-NC 4.0，未取得作者澄清；BIRD 2.0 / LiveSQLBench 2.0 细节未核实。
2. **Spider 代码仓库许可证**未逐文件核对；Spider 2.0 的账号与费用要求未实测。
3. **ALCE 底层 ASQA/QAMPARI/ELI5 许可证**未逐一核对；948/1,000/1,000 的样本数为论文与第三方口径，未打开原文件逐条核对。
4. **HaluEval 底层 CNN/Daily Mail、OpenDialKG、Alpaca 许可证**未逐一核对（Alpaca 数据条款未打开原文）。
5. **FEVER 官方 GitHub 仓库链接**未确认；CodaLab 盲测当前可用性未核实；HF 行数与论文口径差异已标注但未逐条解释。
6. **LongMemEval cleaned 版**是否需 HF 登录/接受条款未核实；官方 judge 为 GPT-4o（需 OpenAI API）。
7. **LoCoMo 代码 LICENSE** 未逐行核对；公开版 10 段与论文 50 段的差异以 README 说明为准。
8. **API-Bank 许可证适用范围**：仓库根 MIT 与 `api-bank/LICENSE` Apache-2.0 并存，未澄清。
9. **ToolBench RapidAPI 条款原文**未打开，仅依据 README 声明；官方后端服务申请流程未核实。
10. **污染风险**均为基于公开时间的推断，未做任何模型记忆检测；**中文外推**均为定性判断，未做中文实验。
11. **EA 侧**：E0/E1、031/032、033 均为自建开发集，无独立 holdout；本次未重跑任何 EA 评测，第 2 节数字均来自仓内归档。

## 8. 参考来源（核查日 2026-12-30）

- BIRD：<https://bird-bench.github.io/>；<https://github.com/AlibabaResearch/DAMO-ConvAI/tree/main/bird>；<https://arxiv.org/abs/2305.03111>；<https://huggingface.co/datasets/birdsql/bird_mini_dev>
- Spider：<https://yale-lily.github.io/spider>；<https://github.com/taoyds/spider>；<https://arxiv.org/abs/1809.08887>；<https://spider2-sql.github.io/>
- ALCE：<https://github.com/princeton-nlp/ALCE>；<https://arxiv.org/abs/2305.14627>
- HotpotQA：<https://hotpotqa.github.io>；<https://github.com/hotpotqa/hotpot>；<https://arxiv.org/abs/1809.01266>；<https://huggingface.co/datasets/hotpotqa/hotpot_qa>
- HaluEval：<https://github.com/RUCAIBox/HaluEval>；<https://arxiv.org/abs/2305.11747>
- FEVER：<https://fever.ai/dataset/fever.html>；<https://arxiv.org/abs/1803.05355>
- LongMemEval：<https://github.com/xiaowu0162/LongMemEval>；<https://arxiv.org/abs/2410.10813>；<https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned>
- LoCoMo：<https://github.com/snap-research/LoCoMo>；<https://snap-research.github.io/locomo>；<https://arxiv.org/abs/2402.17753>
- API-Bank：<https://github.com/AlibabaResearch/DAMO-ConvAI/tree/main/api-bank>；<https://arxiv.org/abs/2304.08244>
- ToolBench：<https://github.com/OpenBMB/ToolBench>；<https://openbmb.github.io/ToolBench/>；<https://arxiv.org/abs/2307.16789>
- EA 仓内证据：`docs/evaluation_runs/enterprise/`、`docs/enterprise/EVIDENCE_PACK.md`、`docs/enterprise/033-tiered-memory.md`、`docs/enterprise/036-observability-loadtest.md`、`docs/enterprise_agent_demo.md`
