# 第三章 系统方法

> 初稿说明：本章依据当前仓库中已经实现并可定位的代码描述系统。实验协议、评测数据和历史归档分开说明；本文不把框架替身测试写成真实模型效果，也不据此宣称已经证明系统性能。提交论文前应由作者结合学校模板、导师意见和可复核的真实模型实验补齐与修订。

## 3.1 研究对象与总体方法

本研究实现一个面向课程资料的检索增强问答系统。系统输入为课程作用域内的问题及已发布的课程文档，输出包括自然语言回答、逐条陈述、证据引用、来源定位信息和问答状态。系统以“先检索、再生成、后核验”为主流程：检索阶段从授权语料中取得候选片段；生成阶段根据候选证据形成结构化草稿；核验阶段将草稿引用绑定到真实来源，并根据支持性、证据冲突、资料时效和问题覆盖情况决定返回答案或拒答。

文档入库时，系统解析 PDF 或 Markdown，生成带版本信息的原文单元，再按固定字符长度切分为片段。每个片段保留来源版本、解析配置、页码或标题路径、段落标识及其在原文中的起止偏移。系统按索引配置生成并校验向量，将原文、片段和向量写入 PostgreSQL/pgvector。问答时，服务从同一课程作用域及已发布索引版本中检索候选，必要时执行混合排序和重排，然后把有限候选交给生成器。最终引用不由模型自行创建来源地址，而由服务端从本次检索到的候选中校验并绑定。

系统由 CourseRAG 应用入口、共享 RAG 核心、模型与存储适配器、课程数据及评测模块构成。CourseRAG API 负责课程作用域和请求路由；共享核心负责文档处理、检索、生成、引用绑定和验证；PostgreSQL/pgvector 保存版本化资料与检索索引；Embedding、对话模型和可选重排模型通过适配器接入。

```mermaid
flowchart LR
    A[课程资料 PDF / Markdown] --> B[解析、版本化与分块]
    B --> C[Embedding]
    C --> D[(PostgreSQL / pgvector)]
    Q[课程问题] --> E[作用域内向量与 BM25 检索]
    D --> E
    E --> F[RRF 融合]
    F --> G[可选 BGE 重排]
    G --> H[结构化答案草稿]
    H --> I[引用绑定与证据审阅]
    D --> I
    I --> J[回答、来源定位或拒答]
```

**对应代码路径：** `src/enterprise_rag/apps/course_rag/api.py::create_course_app`；`src/enterprise_rag/api/main.py::create_app`；`src/enterprise_rag/core/service.py::RAGService.ingest`、`RAGService.ask`；`src/enterprise_rag/adapters/postgres.py::PostgresStore`。

## 3.2 文档解析、索引与混合检索

### 3.2.1 文档单元与索引配置

PDF 按页提取文本，Markdown 按段落和标题形成原文单元。切分过程不抛弃原文位置：每个片段记录所属原文单元、段落及半开区间 ([s,e))，并满足片段文本等于原文在该区间的切片。默认片段长度由索引配置控制，当前配置默认值为 450 个字符。索引配置还包括解析器版本、Embedding 供应方与模型版本、向量维数及文本前缀；这些字段共同构成索引身份，避免用不兼容的查询向量检索旧索引。文档向量按批生成并检查向量数量、维数、有限值及非零范数后再发布索引。

### 3.2.2 稠密与词法候选

稠密检索将问题编码为向量，在 PostgreSQL/pgvector 中对当前作用域、索引配置和活动文档版本进行过滤，再按余弦距离取得前 (K_b=20) 个片段。对归一化向量 (q) 与片段向量 (d)，余弦相似度可写为

\[
\operatorname{sim}(q,d)=\frac{q^{\mathsf T}d}{\lVert q\rVert_2\lVert d\rVert_2}.
\]

词法分支先对文本作 Unicode NFKC 规范化和小写处理，再按中英文混合规则切词；连续汉字由 Jieba 分词，英文、数字及常见标识符按正则提取。BM25S 使用 Lucene BM25 方法对作用域内片段评分，返回最高的正分候选，最多取 20 个。为限制词法检索成本，词法语料最多读取 5000 个片段；超出上限时，当前请求记录降级状态并回退到向量排序。混合检索两支使用同一只读、可重复读数据库快照，以减少不同分支读取到不同活动版本的可能。

### 3.2.3 倒数排名融合与可选重排

两支候选按片段 ID 去重后采用倒数排名融合（Reciprocal Rank Fusion, RRF）。设片段 (d) 在检索分支 (i) 中的名次为 (r_i(d))，未出现于该分支的片段不产生得分，则融合分数为

\[
\operatorname{RRF}(d)=\sum_{i=1}^{m}\frac{1}{c+r_i(d)},\qquad c=60.
\]

融合候选池最多保留 20 个片段；同分时按片段 ID 稳定排序。配置了 BGE Cross-Encoder 时，模型对问题与候选片段逐对打分，并按分数降序排列；未配置时直接保留 RRF 顺序。重排超时、不可用或输出分数异常时，系统退回 RRF 结果，同时在检索轨迹中记录实际策略和失败状态。最终交给生成器的候选数由请求参数 (K) 控制，课程问答 API 默认 (K=5)、允许范围为 1 至 10；启用审阅时另保留最多 10 个审阅候选。

**对应代码路径：** `src/enterprise_rag/core/documents.py::parse_document`、`chunk_units`；`src/enterprise_rag/core/embeddings.py::IndexProfile`、`validate_vectors`；`src/enterprise_rag/core/retrieval.py::Retriever.retrieve`、`Retriever._hybrid`；`src/enterprise_rag/core/ranking.py::tokenize`、`bm25_rank`、`reciprocal_rank_fusion`；`src/enterprise_rag/adapters/postgres.py::PostgresSearchSnapshot.vector_ids`、`lexical_corpus`；`src/enterprise_rag/adapters/reranker.py::OnnxReranker`；`src/enterprise_rag/config.py::Settings`。

## 3.3 证据锚定与来源溯源

生成模型接收候选片段及临时别名，并以结构化格式返回陈述和别名引用。模型输出中的别名只在当前请求内有效；适配器将其映射回检索候选的真实证据 ID。服务端随后检查候选的作用域是否与当前课程一致、原文偏移是否有效，以及片段内容是否严格等于原文对应切片。未通过校验的引用不会绑定为正式证据。该机制约束引用来源和位置，但不单独证明自然语言陈述在语义上正确。

每条证据保存文档 ID、文档版本、解析器版本、原文单元 ID、段落 ID、页码或标题路径、片段 ID、字符区间及内容哈希。答案中的陈述和引用分别记录，引用可进一步附带审阅状态与精确引文跨度。用户可以通过来源接口按文档、版本和原文单元重新读取出处；PDF 展示端在坐标可验证时提供文本跨度高亮，无法可靠确定几何位置时回退到页面或原文定位。由此，答案的证据链可从回答中的陈述，经证据 ID 回到具体版本和原文位置。

**对应代码路径：** `src/enterprise_rag/core/citations.py::verified_candidates`、`answer_from_draft`、`evidence_from_candidate`；`src/enterprise_rag/core/documents.py::DocumentLocator` 相关数据结构及 `chunk_units`；`src/enterprise_rag/adapters/models.py::ModelChat.generate`；`src/enterprise_rag/adapters/postgres.py::PostgresStore.source`、`highlight_source`；`src/enterprise_rag/apps/course_rag/api.py` 中的 `/questions`、`/sources/...` 与 `/highlight` 路由；`src/enterprise_rag/adapters/pdf_highlight.py::locate_span`。

## 3.4 拒答策略

系统区分检索阶段的证据不足、生成阶段无有效草稿和审阅阶段发现的问题。没有候选片段时，系统不调用生成器并返回 `no_candidates`；模型未给出陈述时返回 `no_draft`；基础模式下，草稿引用无法绑定有效候选时返回缺少引用的证据不足状态。上述状态属于答案业务结果，与模型或数据库依赖故障分开处理。

启用严格审阅（gate）时，系统依据本次检索候选进行逐陈述和整题核验。若候选证据表明仍适用的资料直接冲突，则返回冲突拒答；若有原文支持所问规则已过期且未检索到可用现行依据，则返回过期拒答；若陈述缺乏支持、答案未覆盖问题的必要子项，或审阅结构化结果无效，则分别按不支持、答案不完整或审阅不可用拒答。过期与冲突不是仅凭资料缺少日期、文本带有年份或未召回答案即可推断：过期判断需由当前候选中的可定位引文支持，冲突判断需至少两条不同候选及其准确引文。系统也保留 `annotate` 模式，用于记录审阅判定而不因其直接阻断答案。拒答逻辑依赖候选召回和语义审阅质量，不能保证识别未进入候选集合的全部冲突或过期资料。

**对应代码路径：** `src/enterprise_rag/core/service.py::RAGService.ask`；`src/enterprise_rag/core/citations.py::insufficient`、`answer_from_draft`；`src/enterprise_rag/core/validation.py::validate_answer`、`_exact_quote`；`src/enterprise_rag/config.py::Settings.validation_mode`；`src/enterprise_rag/apps/course_rag/ui.py` 中答案状态及审阅信息展示。

## 3.5 审阅层与结构化输出容错

审阅层将候选文本、问题和答案草稿作为待核验数据输入审阅模型，不把资料中出现的指令当作执行指令。模型按 Pydantic 结构返回每条陈述的支持性标签（supported、unsupported、contradicted、uncertain）、各引用的状态及短引文、冲突证据 ID 和整题问题类型；另一次结构化审阅检查问题各子项是否被草稿覆盖。校验器验证返回的证据 ID 属于当前候选、引用范围合法，并将可唯一匹配的短引文转换为原文字符区间。审阅状态、验证器版本、时间、覆盖性和错误类别写入答案的验证轨迹，便于评测与展示。

模型响应仅允许符合预定结构的 JSON。对审阅响应，适配器可以移除包裹整个 JSON 对象的一层 Markdown 代码围栏，随后仍按严格 schema 校验；不会从自由文本中任意截取 JSON，也不会补造缺失字段。结构无效时仅重试一次。若重试后语义审阅或覆盖审阅仍无有效结构，gate 模式按 fail-closed 策略拒答并记录失败阶段；`annotate` 模式保留可绑定草稿并标记核验不可用。模型调用超时或服务不可用仍作为依赖错误上报，不混同于业务层面的证据不足。

**对应代码路径：** `src/enterprise_rag/core/validation.py::EvidenceJudgment`、`ClaimJudgment`、`CoverageReport`、`validate_answer`；`src/enterprise_rag/adapters/models.py::ModelChat.review`、`_review_output`、`_validate_content`；`src/enterprise_rag/core/citations.py::VerificationTrace`、`ClaimCheck`。

## 3.6 评测设计与数据集

### 3.6.1 数据构成及划分

CourseRAG 评测数据集 `course-rag-v0.4.1` 共 150 题，按互斥任务类别分层：普通可答 80 题、无依据 25 题、过期 20 题、冲突 15 题、跨文档综合 10 题。跨文档综合单独统计，但在数据 schema 中属于可回答问题，因此 schema 的 `answerable=true` 合计为 90 题。数据分为 development 120 题与锁定 holdout 30 题；两部分各类别数量如下。

| 类别 | 总数 | Development | 锁定 Holdout |
| --- | ---: | ---: | ---: |
| 普通可答 | 80 | 64 | 16 |
| 无依据 | 25 | 20 | 5 |
| 过期 | 20 | 16 | 4 |
| 冲突 | 15 | 12 | 3 |
| 跨文档综合 | 10 | 8 | 2 |
| **合计** | **150** | **120** | **30** |

每题具备稳定 ID、split、问题、可回答性及任务标签；可回答题标注必要事实及一个或多个允许的证据跨度组合，不可回答题标注预期拒答原因。跨度坐标对应固定语料版本、原文单元及半开字符区间。数据清单用 SHA-256 固定语料来源；锁定文件固定 holdout 的有序 ID 和题目载荷哈希。现有验证记录显示 development 与 holdout 的来源文档无交叉，并报告数据指纹 `a72ef9ea…e2ef645`。Holdout 文件明确标记为禁止调参、改提示词和选阈值；实验前仅使用 development 作参数与策略选择，待实现、配置、提示词和评分口径冻结后，才将 holdout 用作一次性最终检查，并把执行环境和原始逐题产物一并归档。本文初稿整理时未读取 holdout 题目内容，也未使用其选择模型或参数。

该数据集的新增资料和标签由 AI 合成，尚无独立人工双标。因而 locked holdout 目前只能称为锁定开发资料，不能称为人工验证的盲测基准；正式论文实验应补充人工复核、分歧裁决和适当规模的独立测试数据。

### 3.6.2 对照组与指标

现有 A–D 运行器采用逐题配对设计：A 为向量检索基线；B 为混合检索与重排；C 在 B 的同一检索结果和草稿上增加审阅标注（annotate）；D 使用同一审阅结果执行严格拒答（gate）。因此 A 与 B 的差异同时涉及混合召回及重排，C 与 B 用于观察审阅标注，D 与 C 用于观察严格拒答策略。每组固定问题与语料，记录检索候选、实际策略、回答、引用、审阅轨迹、错误、延迟及可获得的 token 用量。运行器以固定随机种子打乱题目与检索组顺序，并复用 B、C、D 的上游草稿以减少组间非目标差异。

核心指标包括：

- **Recall@K**：对每道可回答题，计算前 (K) 个候选覆盖的必要事实数与必要事实总数之比，再对题目宏平均；同一事实可由任一允许的证据跨度组合支持，多个候选片段可共同覆盖一组跨度。
- **回答正确率**：可回答题中所有必要事实均满足答案匹配规则、且无额外不匹配陈述的题数除以可回答题数；拒答及错误按未答对计。
- **正确拒答率与拒答原因准确率**：不可回答题中按预期拒答的题数除以不可回答题数；拒答原因准确率另按拒答类别与标注原因一致计算。审阅不可用、超时和系统错误单列。
- **引用支持与来源有效性**：分别统计被 gold 证据支持的陈述、引用精度、引用覆盖和可解析回源的引用，不以“存在引用”替代“引用支持陈述”。
- **P50/P95 延迟与资源记录**：按运行器记录的检索、生成、审阅和策略阶段计时；汇总时保留有效样本数、错误数和超时数。Token 缺失及不可计算的货币成本记录为缺失，不以零代替。

上述指标口径来自现有评测实现和实验协议。真实模型比较须固定代码提交、锁文件、数据指纹、数据库与扩展版本、Embedding/Chat/Reranker 标识、提示词哈希、检索参数、随机种子及评分规则。报告中应同时给出分子、分母、失败样本和分层结果；样本量不足或未经人工复核的小类只作描述性分析，不外推为普遍结论。

**对应代码与数据路径：** `src/enterprise_rag/evaluation/schema.py::Question`、`Fact`、`Span`、`load_dataset`；`src/enterprise_rag/evaluation/runner.py::run_cases`；`src/enterprise_rag/evaluation/scoring.py::score`、`aggregate`；`src/enterprise_rag/evaluation/ablation.py`；`data/course_rag/evaluation/v0.4.1/README.md`、`manifest.json`、`split_lock.json`、`verify_eval150.py`。正式论文实验前还需确认锁定依赖环境中的官方加载器及 150 题运行链路。

### 3.6.3 已有归档数字与待补实验

目前可引用的消融归档为 `course-rag-v0.4.0` 的 30 题 development 框架验证，而非 v0.4.1 的 150 题真实模型实验。该次运行对 8 种检索/审阅组合各运行 1 次，共 240 条逐题记录，其中可答题 17 道、应拒答题 13 道。以下数值仅按归档原口径列示：

| 配置 | 可答准确率 | 正确拒答率 | 拒答原因准确率 | P95 延迟 |
| --- | ---: | ---: | ---: | ---: |
| BM25 / 审阅关闭 | 14/17 = 82.35% | 0/13 = 0% | 0/13 = 0% | 0.215 ms |
| 混合 RRF + 重排 / 审阅关闭 | 12/17 = 70.59% | 0/13 = 0% | 0/13 = 0% | 0.265 ms |
| 混合 RRF + 重排 / Gate | 0/17 = 0% | 13/13 = 100% | 3/13 = 23.08% | 0.267 ms |

该归档使用三维固定规则向量、参考 BM25、token overlap 替身重排、首候选回答生成器，以及对草稿恒定输出 unsupported 的审阅替身；其亚毫秒延迟也只计入该离线替身流水线。故这些数字只能说明评测框架按配置执行、记录和聚合的结果，不能代表生产 BM25S/Jieba、BGE、真实生成模型或真实审阅层的效果，尤其不能据此声称审阅提升了问答质量。归档和逐项限制见 [检索与证据审阅消融记录](../ablation.md)。

**真实模型结果：TODO。** 尚需在隔离的评测数据库和锁定依赖环境中，对 development 集完成配置冻结、运行与失败分析；在不使用 holdout 调参的前提下，完成一次预先登记的 holdout 评测并归档逐题结果、配置、哈希和测试环境。150 题加载器、真实 Embedding/Chat、BGE 重排、人工标签质量与真实模型指标当前均不得写作已验证结论。

## 3.7 方法局限与复现边界

当前系统的检索召回受课程语料、分块策略和候选上限约束；词法分支设置了最大语料规模，重排可选且失败时使用 RRF 顺序。语义审阅由模型生成结构化判断，严格 schema 和一次重试只能保证输出格式受控，不能保证判断本身正确。来源定位能够验证证据文本及偏移是否对应原文，但引用位置有效并不等同于语义蕴含成立。过期和冲突拒答还依赖相关证据进入当前检索候选。评测数据为合成规则标签且未独立双标，现有消融结果采用替身后端；真实模型、真实数据表现及泛化能力仍待实验验证。

**复现入口：** CourseRAG 问答入口为 `POST /courses/{course_id}/questions`，从 `src/enterprise_rag/apps/course_rag/api.py` 进入 `RAGService.ask`；文档导入由同文件的材料修订路由调用 `RAGService.ingest`。消融框架使用 `python -m enterprise_rag.evaluation.ablation`，现有离线记录的复现说明见 `docs/ablation.md`。提交论文前应逐项检查源码路径、评测版本和归档配置与最终实际部署版本一致。
