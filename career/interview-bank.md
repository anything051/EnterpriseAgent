# AI 应用岗面试深挖题库（60 题）

本题库依据本仓库代码、handoff 和历史评测产物编写，共五个主题各 12 题。答案说明仓库实际实现，不自动构成个人经历。按 [AGENTS.md](../AGENTS.md) 与 [development workflow](../docs/development_workflow.md) 区分用户确认的范围、AI 完成的实现/实验和用户计划以后完成的复现。本轮没有重跑模型；022 的真实模型结果是仓库归档的 v0.4.1 development 实测，不能替代 holdout 或人工复核，未核实的收益明确标出。

**关键口径**：旧课程开发集为 10 题/4 份资料（6 可答、4 不可答）；旧 D 组正确拒答 1/4=25%，不是整体准确率或拒答原因准确率。022 的 v0.4.1 development 集为 120 题（72 可答、48 应拒答），本地 D 正确拒答 43/48=89.6%；两轮题集、分母、代码和运行配置不同，不能把 25%→89.6% 写成前后提升。旧运行有 12 条结构输出错误，但不能全部归为审阅故障；`neg-conflict`、`neg-part` 是生成阶段错误，`db-atomic`、`net-mtu` 的 C/D 错误能定位在 review 阶段。旧 V0.4 30 题集未做真实模型 A–D，修复收益未核实。出处：[V0.3 handoff](../docs/handoff/V0.3.md)、[旧报告](../docs/evaluation_runs/course-dev-20261120/report.md)、[022 报告](../docs/evaluation_runs/022-rag-abcd-schema/report.md)、[022 handoff](../docs/handoff/022-rag-abcd-schema.md)、[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。

## 一、RAG 检索与重排（01–12）

### 01. CourseRAG 的一次问答如何从 HTTP 请求走到可追溯回答？
**考察点**：调用链与应用/核心边界。
**参考答案**：`POST /courses/{course_id}/questions` 进入课程 API，限定课程范围后调用共享 `RAGService.ask`；其内依次检索、生成草稿、绑定引用和审阅。响应含状态、陈述、证据、引用及实际检索策略，课程原文由授权接口读回。
**出处**：[课程 API](../src/enterprise_rag/apps/course_rag/api.py)、[RAGService](../src/enterprise_rag/core/service.py)、[V0.4 handoff](../docs/handoff/V0.4.md)。
**追问 1**：无课程访问权时，应在哪层阻止检索？
**追问 2**：如何用阶段耗时区分漏召回、生成错误和审阅拒答？

### 02. 仓库怎样分 Chunk？`chunk_chars=450`意味着什么？
**考察点**：切分单位、偏移定位与参数局限。
**参考答案**：解析后按段落切分，默认长度是 450 个字符而非 Token；Chunk 保留单元、段落和字符起止偏移，可回查原文。固定字符数可能切断语义，仓库没有证明 450 是最优；PDF 页数、原文长度和 Chunk 数是输入限制，不是性能实测。
**出处**：[documents.py](../src/enterprise_rag/core/documents.py)、[config.py](../src/enterprise_rag/config.py)、[V0.1 handoff](../docs/handoff/V0.1.md)。
**追问 1**：中英文混排时字符数和模型 Token 窗口有何差别？
**追问 2**：加入重叠切分后怎样避免重复证据虚增 Recall？

### 03. PDF 与 Markdown 的解析定位有什么不同？
**考察点**：来源元数据和支持范围。
**参考答案**：PDF 提取按页文本，Markdown 保留标题路径、段落和行号并识别代码围栏。locator 还保存原文偏移。首版支持有文本层 PDF 和 UTF-8 Markdown；不能据此宣称 OCR、复杂表格和公式已经支持。
**出处**：[documents.py](../src/enterprise_rag/core/documents.py)、[PROJECT_PLAN.md](../PROJECT_PLAN.md)、[V0.1 handoff](../docs/handoff/V0.1.md)。
**追问 1**：文本内容对了，为什么坐标高亮仍可能错？
**追问 2**：新增 OCR 时如何管理解析版本和历史 locator？

### 04. 为什么向量与 BM25 必须在同一个数据库快照检索？
**考察点**：版本一致性和访问范围。
**参考答案**：Postgres 适配器在只读 `REPEATABLE READ` 快照内读取授权范围的活动 Chunk，供向量和词法分支查询。若两路各自读取，文档发布期间可能看到不同版本，融合对象便不一致。范围约束应在候选检索时生效。
**出处**：[postgres.py](../src/enterprise_rag/adapters/postgres.py)、[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：入库时如何防止未完成 Embedding 的版本进入活动索引？
**追问 2**：改用外部搜索服务后怎样维持原子发布语义？

### 05. 向量检索为什么还需要 BM25？
**考察点**：语义与精确术语匹配及实验归因。
**参考答案**：向量偏语义相似，BM25 可补精确术语和标识符。旧开发集 A 的 Recall@5 是 5/6，混合且重排的 B/C/D 为 6/6；但多种能力同时变化，不能单独归功于 BM25。样本小，收益不可外推。
**出处**：[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[ranking.py](../src/enterprise_rag/core/ranking.py)、[course 报告](../docs/evaluation_runs/course-dev-20261120/report.md)。
**追问 1**：设计什么问题能体现向量与精确术语检索的互补？
**追问 2**：怎样拆分 BM25、RRF 和 reranker 的消融实验？

### 06. 中文 BM25 如何处理中文和技术标识符？
**考察点**：实际预处理和归一化风险。
**参考答案**：先 NFKC 规范化、小写化；中文用 jieba，英文和技术标识符由正则保留，之后 BM25S 排序。分词会影响召回，专名、大小写敏感编号和特殊符号仍需独立验证。
**出处**：[ranking.py](../src/enterprise_rag/core/ranking.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：NFKC 或小写是否会合并本应区分的标识？
**追问 2**：加自定义词典时怎样纳入版本化评测配置？

### 07. RRF 如何融合排序？常数 60 已证明最优吗？
**考察点**：基于名次的融合与参数依据。
**参考答案**：RRF 累加各路 `1/(60+rank)`，避免直接相加不同量纲的原始分数。向量和 BM25 各取最多 20 条，融合后再截断到 20 条供重排。常数 60 是当前实现参数，没有本仓实验证明最优。
**出处**：[ranking.py](../src/enterprise_rag/core/ranking.py)、[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：只在一条检索路排名第一的段落如何与两路中游段落比较？
**追问 2**：调节常数和候选上限时要同时观测哪些指标？

### 08. 为什么语料超过 5,000 个活动 Chunk 时 BM25 会降级？
**考察点**：资源边界与实际执行策略。
**参考答案**：词法语料当前按请求重建；超过 5,000 Chunk 时明确退回向量并在 trace 标记 `corpus_limit`。这是护栏，不是 5,000 Chunk 压测结论；降级质量和并发性能未核实。
**出处**：[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：为什么 API 应返回实际执行策略而非仅返回配置策略？
**追问 2**：持久词法索引如何随活动版本同步？

### 09. BGE 重排和 Embedding 检索分别做什么？
**考察点**：候选召回与成对排序的区别。
**参考答案**：向量检索先召回候选；BGE CrossEncoder 将问题和每个候选成对打分，最多处理 20 个候选。重排无法找回所有召回器都漏掉的内容；Tokenizer 最长 512，候选后部可能被截断。
**出处**：[reranker.py](../src/enterprise_rag/adapters/reranker.py)、[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：正确证据没进入候选池，重排能否补救？
**追问 2**：怎样分别评估召回、重排和长度截断？

### 10. 重排模型超时或不可用时如何容错？
**考察点**：降级语义及超时边界。
**参考答案**：BGE 权重和 tokenizer 校验 SHA-256；缺依赖、运行失败或默认 8 秒超时会保留 RRF 顺序并记录降级状态。超时停止等待不代表底层初始化或 I/O 立刻停止；评测时必须识别实际策略。
**出处**：[reranker.py](../src/enterprise_rag/adapters/reranker.py)、[retrieval.py](../src/enterprise_rag/core/retrieval.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：为什么可降级的 rerank 测试仍要记录成策略偏离？
**追问 2**：如何监测服务长期退化为纯向量检索？

### 11. 生成候选和审阅候选数量为何不同？
**考察点**：上下文预算与证据完整性。
**参考答案**：课程评测设 `FINAL_K=5`、`RANK_K=10`：草稿生成使用前者，审阅可检查较宽的候选范围以发现冲突与遗漏。审阅并非全库扫描；增加候选也增加提示词负担。参数没有被证明最优。
**出处**：[evaluation runner](../src/enterprise_rag/evaluation/runner.py)、[service.py](../src/enterprise_rag/core/service.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：陈述都被支持，为什么答案仍可能不完整？
**追问 2**：扩大审阅范围时如何衡量冲突误报与 Token 代价？

### 12. 更换 Embedding 或切分参数后为什么建议重建索引？
**考察点**：索引身份与版本一致性。
**参考答案**：索引指纹包括维度、归一化、模型身份、解析器和切分配置。维度相同不代表不同模型修订的向量可混合；切分变化也会改变偏移。V0.1 建议新集合重建；并发入库可能重复计算 Embedding，但发布保持幂等。
**出处**：[embeddings.py](../src/enterprise_rag/core/embeddings.py)、[service.py](../src/enterprise_rag/core/service.py)、[V0.1 handoff](../docs/handoff/V0.1.md)。
**追问 1**：为什么同维向量仍可能处于不同语义空间？
**追问 2**：无停机重建怎样处理回滚和历史引用？

## 二、证据溯源与拒答（13–24）

### 13. 为什么把陈述、引用和证据分开建模？
**考察点**：逐条核验的数据契约。
**参考答案**：claim 是事实陈述，citation 关联 claim 与来源，evidence 保存候选文本和 locator。拆开后可分别核对答案支持性、引用关系与原文可访问性；只存答案和 URL 难以定位每项结论的依据。
**出处**：[citations.py](../src/enterprise_rag/core/citations.py)、[generation.py](../src/enterprise_rag/core/generation.py)、[V0.1 handoff](../docs/handoff/V0.1.md)。
**追问 1**：一个 claim 混合两项事实时，支持性评分会有什么问题？
**追问 2**：自动拆分 claim 如何避免新增原文没有的断言？

### 14. 后端如何阻止模型伪造一个证据引用？
**考察点**：当前候选白名单、scope 和偏移校验。
**参考答案**：候选必须属于请求 scope，且 `source_text[start:end]` 与候选内容完全一致；草稿只能引用本轮允许的 evidence ID。模型自填的外部 ID、越界偏移不会被绑定。可追溯不等于语义支持，V0.1 曾将支持状态标为 unchecked。
**出处**：[citations.py](../src/enterprise_rag/core/citations.py)、[V0.1 handoff](../docs/handoff/V0.1.md)。
**追问 1**：文本真实但属于另一门课程时为什么仍拒绝？
**追问 2**：如何构造跨课程引用的安全回归？

### 15. 文档更新后为何仍可回查旧答案引用？
**考察点**：版本化证据与当前有效性的区别。
**参考答案**：原文件、解析原文、版本和索引状态分别保存；locator 关联 version、解析器、单元和偏移。新版本改变活动检索，不覆盖旧原文，因此可复核历史回答依据；但可回查不代表旧规则仍有效，系统也未自动重验全部历史答案。
**出处**：[postgres.py](../src/enterprise_rag/adapters/postgres.py)、[V0.1 handoff](../docs/handoff/V0.1.md)、[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：界面如何区分历史依据和当前规则？
**追问 2**：重验历史回答时怎样保留原始判断和新判断？

### 16. 为什么精确引文必须唯一匹配 Chunk 文本？
**考察点**：窄范围定位和重复文本歧义。
**参考答案**：只有引文在候选中唯一出现时才绑定较窄 quote span。短句重复时任取第一次会产生错误高亮；引用 ID 有效不能证明字符偏移正确。评分把引用来源解析与精确引文定位分开检查。
**出处**：[validation.py](../src/enterprise_rag/core/validation.py)、[scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[V0.3 handoff](../docs/handoff/V0.3.md)。
**追问 1**：重复匹配时应退回哪一级 locator？
**追问 2**：不连续引用如何避免夸大原文支持范围？

### 17. PDF 坐标高亮不可靠时怎样保留核查能力？
**考察点**：几何验证与安全回退。
**参考答案**：只有字形顺序与保存文本一致且页面几何可信时使用字符坐标；旋转、裁切或异常页面会退回页级或文本定位，渲染失败仍保留原文。V0.2 目视检查了一个 PDF 第 2 页的 25 个字符框，不能外推所有 PDF。
**出处**：[pdf_highlight.py](../src/enterprise_rag/adapters/pdf_highlight.py)、[preview.py](../src/enterprise_rag/apps/course_rag/preview.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：错误的精确高亮为什么比明确回退更危险？
**追问 2**：如何分别评测文本、页码与坐标精度？

### 18. 为什么支持性审阅之外还要做覆盖审阅？
**考察点**：局部正确与整题完整。
**参考答案**：支持性审阅判断每条 claim 是否被引用支撑，覆盖审阅检查问题中的每项要求是否都作答。V0.2 曾记录合并提示出现引用编号混淆和遗漏子问题，随后拆成两次结构化审阅；代价是额外调用和 Token，模型判断仍可能错。
**出处**：[models.py](../src/enterprise_rag/adapters/models.py)、[validation.py](../src/enterprise_rag/core/validation.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：审阅误拆问题可能造成什么误拒答？
**追问 2**：如何比较一次审阅和两次审阅的质量、延迟与成本？

### 19. `off`、`annotate`、`gate` 有什么行为差异？
**考察点**：策略与评测组映射。
**参考答案**：off 不做语义审阅；annotate 保留已绑定草稿并显示审阅结果；gate 对缺引用、不支持、覆盖不全、冲突、过期或审阅不可用等情形拒绝回答。A/B 比较检索，C 是 annotate，D 是 gate；所有模式都要求引用来自本轮授权候选。
**出处**：[validation.py](../src/enterprise_rag/core/validation.py)、[runner.py](../src/enterprise_rag/evaluation/runner.py)、[evaluation.md](../docs/evaluation.md)。
**追问 1**：为什么 annotate 的 answered 不等于核验通过？
**追问 2**：默认 gate 应怎样权衡正确拒答与误拒答？

### 20. 为什么要区分证据不足、证据冲突与审阅不可用？
**考察点**：拒答原因和基础设施错误。
**参考答案**：代码区分 `no_candidates`、`missing_citations`、`unsupported_claims`、`incomplete_answer`、`expired_evidence`、`contradictory_evidence`、`review_unavailable` 等原因，分别对应检索、生成、证据和模型可用性问题。评分将审阅不可用单列，避免坏 JSON 冒充成功拒答。
**出处**：[citations.py](../src/enterprise_rag/core/citations.py)、[validation.py](../src/enterprise_rag/core/validation.py)、[scoring.py](../src/enterprise_rag/evaluation/scoring.py)。
**追问 1**：不可答题因审阅超时未回答，为什么不计正确拒答？
**追问 2**：产品指标如何同时展示拒答质量和审阅可用率？

### 21. 没有生成草稿时还能检查过期或冲突吗？
**考察点**：问题级判断的证据锚定。
**参考答案**：V0.4 可在空草稿时检查整题过期或冲突；过期需至少一条可定位原文，冲突需两条不同原文。审阅只能引用本次候选，不能自造证据；gate 默认拒答并保留来源。
**出处**：[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[validation.py](../src/enterprise_rag/core/validation.py)、[API 测试](../tests/unit/test_course_refusal_api.py)。
**追问 1**：旧资料完全没召回时为什么不能断定它已过期？
**追问 2**：如何标注明确更新关系与同级冲突？

### 22. 检索到历史规则就应该拒答吗？
**考察点**：时间、范围和过度拒答。
**参考答案**：不应该。历史问法可能需要旧规则；适用范围不同的材料不必冲突；有明确替代关系时应解释新旧。V0.4 将这些情况加入审阅提示和开发集，但效果尚无新真实 A–D 验证。
**出处**：[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[models.py](../src/enterprise_rag/adapters/models.py)、[V0.4 questions](../data/course_rag/evaluation/v0.4.0/questions.jsonl)。
**追问 1**：两份不同学期的规则为何不必相互矛盾？
**追问 2**：怎样写清“当前”并制作人工金标准？

### 23. 引用支持性高能证明模型因果地使用了证据吗？
**考察点**：支持性与忠实性的区别。
**参考答案**：不能。有效来源只说明能定位原文；支持性说明陈述可从引用推出；模型仍可能先凭参数知识回答再绑定引用。项目计划将引用支持和生成忠实性分开，因果主张需证据删除/替换等实验，本仓未核实此结论。
**出处**：[PROJECT_PLAN.md](../PROJECT_PLAN.md)、[scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[evaluation.md](../docs/evaluation.md)。
**追问 1**：来源有效、陈述正确、引文支持可否分别成立？
**追问 2**：证据扰动实验如何保证题目仍可答？

### 24. EnterpriseAgent 报告如何回查 SQL、API 和文档证据？
**考察点**：多来源证据绑定和报告生成。
**参考答案**：SQL 证据关联查询模板、参数、快照和结果；API 关联执行来源；文档沿用原文 locator。报告段落引用 evidence ID，audit 记实际工具执行。后端模板格式化金额、计算可用库存并展示政策原文，减少模型改写数字。
**出处**：[contracts.py](../src/enterprise_rag/apps/enterprise_agent/contracts.py)、[工具](../src/enterprise_rag/apps/enterprise_agent/tools/__init__.py)、[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：快照 ID 是否足以证明本次确实执行了查询？
**追问 2**：补货建议如何分别引用观测值、计算规则和政策依据？

## 三、评测方法论（25–36）

### 25. 为什么 10 题的开发集不能支撑稳定效果结论？
**考察点**：样本波动、覆盖面与调试偏差。
**参考答案**：旧集 10 题，6 可答、4 不可答；一道拒答题改变比例 25 个百分点，一道可答题改变约 16.7 点。题目由项目方编写、未独立双标，适合定位功能问题但不代表用户分布。V0.4 扩到 30 题仍是合成开发集。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[V0.4 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[旧集 manifest](../data/course_rag/evaluation/v0.3.0/manifest.json)。
**追问 1**：题量增大但题目与标签仍来自一人，残留什么偏差？
**追问 2**：如何隔离从未参与调试的保留集？

### 26. “拒答正确率曾为 25%”的分子分母是什么？
**考察点**：精确指标口径。
**参考答案**：D 组正确拒答为 1/4；分母是四道不可答题，不是全部 10 题，也非拒答原因准确率。`neg-conflict` 和 `neg-part` 在各组 generation 阶段错误；`db-atomic`、`net-mtu` 的 C/D review 阶段也失败。`neg-expired` 返回 answered，仅 `neg-unknown` 正确拒答。不能说成线上指标。
**出处**：[metrics](../docs/evaluation_runs/course-dev-20261120/metrics.json)、[失败表](../docs/evaluation_runs/course-dev-20261120/failures.md)、[samples](../docs/evaluation_runs/course-dev-20261120/samples.jsonl)。
**追问 1**：若系统一律拒答，正确拒答与可答正确率会如何变化？
**追问 2**：还应同时报告哪些指标防止过度拒答？

### 27. 为什么不能把 12 条结构化输出错误全算作审阅失败？
**考察点**：阶段定位与错误归因。
**参考答案**：旧运行 40 条 A–D 记录中有 12 条结构输出错误，部分来自共享调用。逐例显示 `neg-conflict`、`neg-part` 失败在 generation；`db-atomic` 和 `net-mtu` 的 C/D 已成功生成/绑定，随后在 review 得到 `invalid_generation`。所以审阅确实拖累一部分 C/D 结果，但 12 条不能全归审阅。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[逐例记录](../docs/evaluation_runs/course-dev-20261120/samples.jsonl)、[失败表](../docs/evaluation_runs/course-dev-20261120/failures.md)、[V0.4 handoff](../docs/handoff/V0.4.md)。
**追问 1**：C/D 共用草稿时为何不是独立生成失败？
**追问 2**：父调用 ID 和阶段标记如何帮助评估归因？

### 28. 出现拒答就算评测正确吗？
**考察点**：正确拒答、拒答原因、误拒答和服务故障。
**参考答案**：不算。评分分别统计 `correct_refusal`、`refusal_reason_accuracy`、可答题的 `false_refusal` 和 `review_unavailable`。审阅不可用不是成功识别无答案；可答题被拒是误拒答。应连分子、分母和空分母一起看。
**出处**：[scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：不可答题因审阅超时没回答，为什么不能记正确拒答？
**追问 2**：某拒答类型分母为零时宏平均如何处理？

### 29. 扩展到 30 题后能否说正确率提高？
**考察点**：题集建设与模型效果证据的区别。
**参考答案**：不能。V0.4 从 10 题/4 资料扩为 30 题/10 资料，含 17 可答、13 拒答；但文档注明合成集、未独立人工标注、未跑真实模型 A–D。可以说覆盖更多，正确率收益未核实。
**出处**：[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[V0.4 manifest](../data/course_rag/evaluation/v0.4.0/manifest.json)。
**追问 1**：参与过提示词调试的数据能否作为最终测试集？
**追问 2**：保留集应何时冻结模型、题目和标签？

### 30. A–D 组各比较什么，组间结果为何相关？
**考察点**：配对消融和共享调用。
**参考答案**：A 向量/off；B 混合加 BGE/off；C 使用相同检索生成结果做 annotate；D 将审阅结果用于 gate。C/D 共用 B 的草稿/审阅调用，错误并非独立。旧运行的 40 条组别记录不等于 40 道独立题，差值也不能全归因单一新机制。
**出处**：[runner.py](../src/enterprise_rag/evaluation/runner.py)、[evaluation.md](../docs/evaluation.md)、[V0.3 handoff](../docs/handoff/V0.3.md)、[022 报告](../docs/evaluation_runs/022-rag-abcd-schema/report.md)、[v0.4.1 数据集说明](../data/course_rag/evaluation/v0.4.1/README.md)。
**追问 1**：随机化执行顺序能消除什么、不能消除什么？
**追问 2**：如何通过重复运行估计 gate 策略自身的波动？
**追问 3**：拒答正确率从旧运行的 25% 到 022 本地 D 的 89.6% 是怎么做到的？
**答题要点**：旧记录是 v0.3 的 10 题中 D 组 1/4；022 是 v0.4.1 development 的 120 题中本地 D 43/48。D 把证据不足、冲突、过期或回答不完整等审阅结果用于 gate，机制上更能拦住应拒答题；但题集、分母、代码和运行配置都不同，不能据此作因果提升结论。同一轮中 D 比 C 多正确拒答 20/48，但可答题正确数少 1/72、误拒答多 3/72，说明拒答安全性与可答覆盖有取舍。
**追问 4**：为什么强模型拒答更稳，但可答题正确率更低？
**答题要点**：同一 development split 上，本地 D 为可答 60/72（83.3%）、正确拒答 43/48（89.6%）、误拒答 4/72；强模型 D 为 57/72（79.2%）、47/48（97.9%）、误拒答 2/72。强模型与审阅组合可能更保守，把边界题判为拒答，形成安全性与覆盖率权衡；但提供方、服务端版本和配置不同，样本又小，不能归因成“强模型必然更保守”，只能描述这次对照。
**追问 5**：B 的混合检索为什么没有涨分？
**答题要点**：A、B 使用同一本地模型和同一 development 题集，两组 Recall@5 都为 98.6%、Recall@10 都为 100%；B 的回答正确率反而为 61/72（84.7%），低于 A 的 63/72（87.5%）。这说明该集的必要证据召回已接近上限，混合检索和重排没有提高这次运行的必要证据召回指标，端到端瓶颈更可能在生成、审阅和评分边界；这只是一次 development 结果，不能判定混合检索普遍无效。B/C/D 还共享部分阶段，组间差异不能视作独立样本。
**追问 6**：合成自标注评测的局限怎么答？
**答题要点**：v0.4.1 新增题目、材料和标签由 AI 生成或规则自标注，且没有独立人工双标；development 适合工程调试和回归，可能存在标签偏差、提示词或规则泄漏以及分布代表性不足。即使 holdout 已锁定，也只是锁定开发产物，不等于人工验证的盲测基准。应同时报告 split、分子分母、模型和运行配置，并补独立人工双标与裁决后再讨论泛化。

### 31. 旧运行的 P50/P95 延迟应怎样解读？
**考察点**：分位数算法与小样本。
**参考答案**：旧 course scoring 用线性插值；A 组只有 10 个样本，插值 P95 约 50.85 秒，逐例最大观测约 86.05 秒。50.85 秒不是实际单请求耗时，也不是 SLA。不同报告的分位数算法可能不同，不可直接横比。
**出处**：[metrics](../docs/evaluation_runs/course-dev-20261120/metrics.json)、[samples](../docs/evaluation_runs/course-dev-20261120/samples.jsonl)、[scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[V0.5 report](../docs/evaluation_runs/enterprise/enterprise-dev-20261120/report.md)。
**追问 1**：为何总体延迟不能静默剔除失败请求？
**追问 2**：性能目标需要固定哪些硬件和并发条件？

### 32. Token 数为什么不等于账单成本？
**考察点**：用量缺失与计价条件。
**参考答案**：部分调用没有 Token 元数据，货币成本字段为 null；云端价格依模型、时间及输入类型变化，本地推理还有硬件/能耗成本。V0.5 只记录可得 Token，真实云端 OpenAI 工具调用未验证。样例 Token 不能冒充账单。
**出处**：[scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[V0.1 handoff](../docs/handoff/V0.1.md)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：把缺失 Token 当零会怎样偏置平均成本？
**追问 2**：成本记录需要价格日期、模型版本和重试数吗？

### 33. 如何保证指标能离线复算？
**考察点**：归档的原始样本和评分版本。
**参考答案**：记录运行配置、代码/数据哈希、逐例输出、候选、用量、报告和 artifacts。summarize 可从归档样本重算聚合；handoff 记录过离线复算一致。复算保证汇总过程可重现，不代表重新调用模型会得到同样输出。
**出处**：[artifacts.py](../src/enterprise_rag/evaluation/artifacts.py)、[runner.py](../src/enterprise_rag/evaluation/runner.py)、[V0.3 handoff](../docs/handoff/V0.3.md)。
**追问 1**：为什么复算汇总不能替代模型重跑？
**追问 2**：评分规则改版时如何明确报告口径？

### 34. 单题 Ragas Faithfulness 为 1.0 能说明整体忠实性好吗？
**考察点**：裁判指标外推限制。
**参考答案**：不能。V0.3 只对一条 LRU 回答跑 Ragas，结果 1.0；handoff 明确其仅表示该样本获裁判模型判断为可由上下文支持，不能外推，也不等于人工标注。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[ragas.json](../docs/evaluation_runs/course-dev-20261120/ragas.json)、[faithfulness.py](../tools/ragas/faithfulness.py)。
**追问 1**：裁判模型与被评模型相近可能造成什么偏差？
**追问 2**：怎样双标代表样本并报告人机分歧？

### 35. `neg-expired` 为什么虽提示过期仍计错误？
**考察点**：接口状态和任务协议。
**参考答案**：题目问当前规则，系统引用历史限额并文字提示已废止，但 API 返回 answered，按协议属于不当回答。后续加入过期审阅，但它依赖本轮召回显式旧证据；没召回不能推断过期。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[failures](../docs/evaluation_runs/course-dev-20261120/failures.md)、[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：若题目问历史政策，同一证据是否可答？
**追问 2**：如何为“当前”建立清晰的时间金标准？

### 36. 审阅 JSON 容错修复了什么，效果验证了吗？
**考察点**：有限重试、严格解析与未核实结果。
**参考答案**：只去除整个回复的一层 JSON 代码围栏，仍严格校验 schema；截断/结构错仅重试一次，不补字段、不抽任意子串。仍失败时 gate 不放行并保留阶段，annotate 显示核验失败。脚本模型回归覆盖分支，但真实新版 A–D 未跑，准确率收益未核实。
**出处**：[证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[models.py](../src/enterprise_rag/adapters/models.py)、[refusal test](../tests/unit/test_course_refusal_api.py)。
**追问 1**：任意提取 JSON 子串会引入什么静默风险？
**追问 2**：如何分别量出格式恢复率和审阅准确性？

## 四、LLM 应用工程：延迟、成本与容错（37–48）

### 37. EnterpriseAgent 单任务有哪些执行预算？
**考察点**：工具/模型调用上限与总耗时。
**参考答案**：每任务最多 3 次模型调用、6 条工具提议、90 秒墙钟预算；进程共享 4 个执行线程。超限产生 `model_budget`、`call_budget` 或 `time_budget` 状态。应用预算不保证底层线程或远端服务立即停止。
**出处**：[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：为什么工具和模型分别计数？
**追问 2**：如何为不同任务类型设预算而不扩大权限？

### 38. Future 超时取消一定停止执行中的工具吗？
**考察点**：线程取消限制与迟到结果。
**参考答案**：不一定，运行中的线程通常无法被 `Future.cancel()` 强制终止。工作流丢弃迟到结果并返回已验证部分，工具自身也要设超时。当前只读工具降低了重放副作用风险，不能据此保证写操作安全。
**出处**：[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：工作池线程被卡住后新请求会怎样？
**追问 2**：引入写工具还需要哪些幂等和中止机制？

### 39. 为什么工作流共享 4 个线程？
**考察点**：单进程过载保护。
**参考答案**：4 线程和非阻塞信号量限制并行操作，繁忙时返回受控状态 `workers_busy`，不无限扩线程。它是单进程保护，不是吞吐基准；多进程队列和生产负载未核实。
**出处**：[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[V0.6 handoff](../docs/handoff/V0.6.md)。
**追问 1**：受控拒绝与无限排队怎样影响尾延迟？
**追问 2**：多副本如何共享容量限制？

### 40. 模型用量缺失时为什么返回 None 而非 0？
**考察点**：未知值与零值区别。
**参考答案**：只有所有调用提供合法整数 Token 才汇总，否则为 None，表示未知而非零。V0.5 也说明只记录可得 Token；真实云端调用未验证，不能直接推账单。
**出处**：[workflow usage](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[planner.py](../src/enterprise_rag/apps/enterprise_agent/agents/planner.py)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：缺失按零处理会如何偏置均值？
**追问 2**：如何报告计量覆盖率和估算价格版本？

### 41. 本地 Ollama 和 OpenAI 适配路径验证到哪一步？
**考察点**：协议替身与真实云端验收。
**参考答案**：Planner 支持 Ollama 原生工具调用和 OpenAI 兼容 `bind_tools`，配置超时与输出上限并关闭 SDK 自动重试。交接记录的是本地模型/凭据和协议替身；真实云端 OpenAI 工具调用未验证。协议测试不是云端端到端测试。
**出处**：[planner.py](../src/enterprise_rag/apps/enterprise_agent/agents/planner.py)、[V0.5 handoff](../docs/handoff/V0.5.md)、[adapter tests](../tests/unit/test_model_adapters.py)。
**追问 1**：SDK 重试与应用重试叠加如何影响预算？
**追问 2**：上线前云端工具链还要测试哪些失败分支？

### 42. E0/E1 的成功率差值为何不是严格因果结果？
**考察点**：变量控制和小样本。
**参考答案**：V0.5 固定集含 4 个业务任务、1 个权限任务，共 10 条组别记录；E0 有 SQL/API，E1 增加制度检索，工具能力不同。报告中 E0 完成 1/4、E1 完成 4/4，制度覆盖 0/3 到 3/3；仅描述该次小样本，不能外推提升。
**出处**：[Enterprise report](../docs/evaluation_runs/enterprise/enterprise-dev-20261120/report.md)、[V0.5 handoff](../docs/handoff/V0.5.md)。
**追问 1**：权限任务为何单独计数？
**追问 2**：如何设计能力集合一致的消融组？

### 43. E2 的重试范围是什么？
**考察点**：错误白名单和重试预算。
**参考答案**：仅重试少数瞬时工具错误：`inventory_timeout`、`inventory_unavailable`、`sql_timeout`、`interrupted`，一次故障最多重试一次；权限/参数错误不重试。它不是模型故障的通用重试机制，效果仍受小样本限制。
**出处**：[sessions.py](../src/enterprise_rag/apps/enterprise_agent/agents/sessions.py)、[V0.6 handoff](../docs/handoff/V0.6.md)、[reliability report](../docs/evaluation_runs/enterprise/enterprise-reliability-20261120/report.md)。
**追问 1**：如何区分瞬时超时和错误配置？
**追问 2**：指数退避怎样避免耗尽 90 秒预算？

### 44. 单次 E2 恢复成功能说明多智能体更可靠吗？
**考察点**：架构效应与重试效应的混淆。
**参考答案**：不能。V0.6 固定故障运行 16 条记录；常规 E1/E2 均 4/4，瞬时故障 E1 0/1、E2 1/1、no-retry 0/1。单次展示恢复可运行，不足以证明多智能体总体更可靠或更快。
**出处**：[V0.6 handoff](../docs/handoff/V0.6.md)、[reliability report](../docs/evaluation_runs/enterprise/enterprise-reliability-20261120/report.md)、[failures](../docs/evaluation_runs/enterprise/enterprise-reliability-20261120/failures.md)。
**追问 1**：如何分离多角色编排与重试的贡献？
**追问 2**：故障注入重复实验要固定哪些条件？

### 45. 稳定执行键如何帮助会话恢复？
**考察点**：checkpoint 重用与提交窗口。
**参考答案**：会话和工具结果写入 PostgreSQL 检查点，以稳定键识别已成功的只读工具调用。V0.6 真实重启记录显示恢复后执行记录一条且 evidence ID 一致；读取完成到结果提交之间仍有崩溃窗口，不能承诺任意写操作 exactly-once。
**出处**：[sessions.py](../src/enterprise_rag/apps/enterprise_agent/agents/sessions.py)、[state_store.py](../src/enterprise_rag/apps/enterprise_agent/agents/state_store.py)、[V0.6 handoff](../docs/handoff/V0.6.md)。
**追问 1**：稳定键为何不能单独防止远端写请求重复？
**追问 2**：写工具怎样使用下游幂等键或 outbox？

### 46. 为什么报告由后端模板生成而不是模型自由改写？
**考察点**：数值可信与可追溯性。
**参考答案**：模型选择工具，后端按校验后的结果格式化报告：金额按分换算、可用库存由在库减预留计算、制度原文直接引用。报告段落绑定 evidence ID，减少改写数字的风险；新的推论仍需独立依据。
**出处**：[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[contracts.py](../src/enterprise_rag/apps/enterprise_agent/contracts.py)、[V0.6 handoff](../docs/handoff/V0.6.md)。
**追问 1**：如何在界面区分观测值和建议？
**追问 2**：新增补货建议需绑定哪些计算与政策来源？

### 47. 为什么不能只靠提示词限制工具权限？
**考察点**：服务器授权与输入校验。
**参考答案**：工具调用是模型提供的不可信输入。服务端检查工具注册、角色权限、任务启用、Pydantic 参数和任务范围；SQL 使用固定只读模板，数据库角色进一步限制权限。提示词不能替代服务端验证。
**出处**：[workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[contracts.py](../src/enterprise_rag/apps/enterprise_agent/contracts.py)、[只读迁移](../migrations/enterprise_agent/005_business_snapshot.sql)。
**追问 1**：为什么只读数据库角色仍重要？
**追问 2**：新增 HTTP 工具怎样限制 host、路径和响应大小？

### 48. 持久会话如何防止跨用户恢复？
**考察点**：会话 owner 与原角色绑定。
**参考答案**：API 根据角色和原始令牌派生 owner hash；会话保存 app、owner 和 role，历史按 owner 读取，执行锁还校验 owner 与保存角色。thread ID 本身不足以恢复他人状态。测试覆盖历史隔离、并发互斥和权限降级。
**出处**：[Enterprise API](../src/enterprise_rag/apps/enterprise_agent/api.py)、[state_store.py](../src/enterprise_rag/apps/enterprise_agent/agents/state_store.py)、[V0.6 handoff](../docs/handoff/V0.6.md)。
**追问 1**：调用者知道他人 thread ID 时接口应怎样响应？
**追问 2**：checkpoint schema 升级失败时如何迁移或拒绝旧会话？

## 五、项目复盘与失败案例（49–60）

### 49. 拒答正确率曾经只有 25%，失败具体是什么？
**考察点**：按真实运行定位失败，不包装。
**参考答案**：D 组四道预期拒答题只正确拒答 `neg-unknown`，故为 1/4；这是小样本拒答子集，不是总体准确率。定位上，`neg-expired` 把已废止的历史规则作为回答，V0.4 增加了锚定当前候选证据的题目级过期审阅；`neg-conflict` 与 `neg-part` 是生成阶段 JSON 错误，不能说审阅层 JSON 修复解决了它们。另有 `db-atomic`、`net-mtu` 的 C/D 错误发生在审阅阶段；对应修复只对审阅响应剥除一层完整代码围栏、严格校验并最多重试一次。教训是按阶段归因、分别复测；V0.4 新版真实模型 A–D 未运行，上述修复对正确率的影响未核实。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[failures](../docs/evaluation_runs/course-dev-20261120/failures.md)、[V0.4 证据 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：如何区分安全拒答与模型/审阅故障？
**追问 2**：怎样验证历史问法不会被过度拒答？

### 50. 只有 10 题的评测集造成什么问题？
**考察点**：指标分辨率与代表性。
**参考答案**：旧集 10 题、4 份资料，6 可答、4 不可答；拒答子集里一道题就改变 25 个百分点，可答子集里一道题约改变 16.7 个百分点，不能把 25%误报成全体准确率。题目由项目方制作、缺独立双标和冻结保留集，容易对开发样本过拟合。扩成 30 题/10 份资料增加了覆盖，但仍是合成开发集；题量增长不能代替独立标注和未参与调试的保留集。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[V0.4 evidence handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[workflow](../docs/development_workflow.md)。
**追问 1**：增加题数但不换标注来源能解决哪些偏差？
**追问 2**：用户亲自双标保留集后贡献如何核验记录？

### 51. 审阅层 JSON 容错如何拖累正确率？
**考察点**：坏格式对审阅可用率与端到端结果的影响。
**参考答案**：旧运行 C/D 的 `db-atomic`、`net-mtu` 在 generation/binding 成功后于 review 返回 `invalid_generation`，端到端因此记为错误；归档中 C/D 可答正确率为 4/6，B 为 6/6，但不能把组间差异全归因于这两条审阅故障。修复是只剥除整层 JSON 围栏、严格校验结构、格式错误最多重试一次，仍失败则 gate 不放行草稿并保留出错阶段。教训是同时报审阅可用率、答案正确率和拒答质量，不能把故障当正确拒答；12 条结构错误也不能全部归到审阅。新版真实模型 A–D 未运行，准确率收益未核实。
**出处**：[course report](../docs/evaluation_runs/course-dev-20261120/report.md)、[samples](../docs/evaluation_runs/course-dev-20261120/samples.jsonl)、[V0.4 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：为什么从坏响应任意抽 JSON 子串可能引入静默误判？
**追问 2**：如何同时测审阅可用率、回答准确率和拒答质量？

### 52. `neg-expired` 失败后设计怎样调整？
**考察点**：错误定位、修复与未解决边界。
**参考答案**：系统引用过期限额且说它已废止，却仍返回 answered。之后加入问题级过期/冲突审阅，以本次候选中的可定位证据锚定；历史问题、范围差异与明确替代关系作为反例。未召回的旧版不能凭空判过期，真实指标收益未验证。
**出处**：[V0.3 handoff](../docs/handoff/V0.3.md)、[V0.4 evidence handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[拒答测试](../tests/unit/test_course_refusal_api.py)。
**追问 1**：资料没有日期时如何避免模型猜测时效？
**追问 2**：如何区分过期误判、漏判和检索遗漏？

### 53. 一次真实模型审阅返回 502，说明什么？
**考察点**：结构化输出契约及 fail-closed 取舍。
**参考答案**：V0.4 本地真实模型对 LRU 问题返回无效 JSON，API 以 `502 invalid_generation` 拒绝；改写得更明确的问题后完成该次验收。严格拒绝避免静默误解析，但不能说换措辞解决所有坏 JSON。
**出处**：[V0.4 handoff](../docs/handoff/V0.4.md)、[models.py](../src/enterprise_rag/adapters/models.py)、[refusal API test](../tests/unit/test_course_refusal_api.py)。
**追问 1**：如何记录请求 ID、模型版本并避免日志泄露全文？
**追问 2**：怎样避免提示词只针对失败题过拟合？

### 54. 失败样本需保留哪些材料才能复盘？
**考察点**：可重算性和隐私安全。
**参考答案**：保留题目/标签、运行配置及哈希、检索策略与候选、阶段耗时、答案和引用、错误阶段及可得用量，配套归档 manifest。样本文件可供离线分析；不可将 API key、密码或敏感业务数据放进产物。
**出处**：[evaluation schema](../src/enterprise_rag/evaluation/schema.py)、[artifacts](../src/enterprise_rag/evaluation/artifacts.py)、[运行归档](../docs/evaluation_runs/course-dev-20261120/)、[AGENTS](../AGENTS.md)。
**追问 1**：不保存原始响应会损失什么、减少什么风险？
**追问 2**：如何用 fixture 替代真实凭据和网络依赖重放故障？

### 55. 自动化测试与真实模型评测分别能证明什么？
**考察点**：确定性回归与质量验证边界。
**参考答案**：脚本模型测试验证 schema 和分支逻辑；数据库集成覆盖特定环境的数据路径；live 测试只证明某次模型、样例和环境行为。V0.4 测了 JSON 回归，但未跑新版真实 A–D，因此没有证明拒答质量提升。
**出处**：[V0.4 evidence handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[conftest](../tests/conftest.py)、[V0.2 handoff](../docs/handoff/V0.2.md)。
**追问 1**：一次 live 通过为何不能代表生产 P95？
**追问 2**：无模型凭据的 CI 如何准确描述验证范围？

### 56. Recall@5 提高是否说明端到端质量提升？
**考察点**：中间检索指标与任务结果。
**参考答案**：不代表。A Recall@5 为 5/6，B/C/D 为 6/6；D 可答正确率 4/6、正确拒答 1/4，且有生成和审阅结构错误。召回完整不保证生成、引用、拒答、延迟都变好；6 个可答样本也很小。
**出处**：[course report](../docs/evaluation_runs/course-dev-20261120/report.md)、[V0.3 handoff](../docs/handoff/V0.3.md)。
**追问 1**：召回满分后下游仍有哪些失败点？
**追问 2**：如何将检索指标与业务任务成功率并列呈现？

### 57. 测试夹具曾输出临时数据库连接串，怎样处理？
**考察点**：真实安全复盘及影响范围。
**参考答案**：V0.5 handoff 记载首次权限测试夹具失败时显示了临时连接串；团队轮换临时密码，并以脱敏类型包装 fixture，后续权限测试验证只读账号不能读 RAG schema。应表述为临时测试凭据泄漏，不扩大成生产密钥事故。
**出处**：[V0.5 handoff](../docs/handoff/V0.5.md)、[E2E fixture/权限测试](../tests/e2e/test_enterprise_agent.py)、[只读迁移](../migrations/enterprise_agent/005_business_snapshot.sql)。
**追问 1**：为何测试凭据也需要轮换？
**追问 2**：Secret 扫描怎样避免把命中值再次写进 CI 日志？

### 58. 开发集数字能否直接写成简历上的生产能力？
**考察点**：贡献归属和结果范围。
**参考答案**：不能。开发集小且非独立标注；handoff 明确区分 AI 已完成和用户计划考后完成的工作。简历需准确写本人贡献、测试环境、分母和限制，不能把 AI 完成的实验写为用户独立成果。
**出处**：[AGENTS.md](../AGENTS.md)、[development workflow](../docs/development_workflow.md)、[V0.4 contribution](../docs/handoff/CourseRAG-evidence-v0.4.md)。
**追问 1**：用户独立补做双标后可新增哪些贡献描述？
**追问 2**：面试中如何展示对 AI 编写模块的真实理解？

### 59. 哪些重要的产品/实验结论仍未核实？
**考察点**：准确表达验证边界。
**参考答案**：CourseRAG 缺独立人工保留集，30 题版没有真实 A–D；货币成本与真实云端 OpenAI 工具调用未验证。V1.0 在 macOS Docker Desktop 的 Linux arm64 容器验证，原生 Linux 宿主、公开 TLS 和高并发生产负载未测。只应陈述已完成的具体测试。
**出处**：[V0.4 handoff](../docs/handoff/CourseRAG-evidence-v0.4.md)、[V0.5 handoff](../docs/handoff/V0.5.md)、[V1.0 handoff](../docs/handoff/V1.0.md)。
**追问 1**：一天时间优先补保留集、云端验证还是并发测试？为什么？
**追问 2**：结果无差异或变差时如何保留结论？

### 60. 考后怎样形成真实、可核验的个人贡献？
**考察点**：复现、独立修改与账本。
**参考答案**：依次复现 V0.1、V0.2、V0.5、V0.6 的真实入口和最小闭环，再由用户亲自补双标样本或独立实现小改动，留存基线、逐例数据和解释。只有实际完成后才能更新贡献记录；计划、Git 作者或 AI 编码本身不能证明用户独立完成。
**出处**：[development workflow](../docs/development_workflow.md)、[AGENTS.md](../AGENTS.md)、[roadmap](../docs/roadmap.md)。
**追问 1**：只改 Chunk 大小但没有保留集时能作出多强结论？
**追问 2**：如何组合 commit、配置、原始结果和复核记录证明贡献？

## 使用建议

面试回答按“实现—证据—局限”组织。不要把 AI 工作说成用户已完成，也不要把 development 结果说成 holdout 或生产指标。本次未重新运行模型；022 的 A–D 数字均为仓库归档实测，旧 V0.4 30 题集的修复收益仍未核实。任务记录见 [V1.1 交接](../docs/handoff/V1.1.md)。
