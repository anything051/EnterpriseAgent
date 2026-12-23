# EnterpriseRAG 项目熟悉包（考后 30 分钟上手）

> 基线：当前 worktree 合并 `main` 后的代码（HEAD `65ae2e9`，2026-12-18）。本文只整理仓库已有实现、测试与归档证据；未重新运行的历史实验标注为“历史归档”，没有证据的能力标注为“未核实”。
>
> 贡献口径：用户提供需求方向、范围与阶段约束；核心设计、代码、实验和文档由 AI 协作完成。用户独立复现、亲自改代码或人工标注尚无完成证据，不能写成用户个人独立开发成果。

## 1. 一句话定位与简历叙事

**一句话定位**

EnterpriseRAG 是一个面向课程资料问答与企业合成业务分析的**可信 RAG / Agent 应用**：共享核心负责版本化原文、混合检索、证据绑定与拒答，CourseRAG 负责毕设课程场景，EnterpriseAgent 负责受控工具调用、跨来源报告、会话恢复与权限隔离。

**三句话简历叙事**

1. **EnterpriseRAG（AI 协作开发）**：构建共享可信 RAG 核心与两个应用（本人负责需求方向、范围约束与阶段验收），面向课程资料问答和合成企业业务分析，重点解决答案可回查、证据不足拒答和受控工具调用。
2. **CourseRAG**：实现 PDF/Markdown 版本化入库、pgvector 精确向量 + BM25S 混合检索、RRF 融合、可选 BGE 重排、引用回读与支持性/冲突/完整性审阅，并用 120 题开发集完成 A–D 对照归档。
3. **EnterpriseAgent**：使用 LangGraph 组织受控四角色与 Function Calling，接入只读 SQL/白名单 API、分级本地记忆、只读 MCP 工具、PostgreSQL 会话恢复和结构化 Trace，覆盖角色权限、任务预算、故障降级与可复算评测。

**简历口径提醒**

- 可写“AI 协作开发、负责需求方向与范围约束、参与阶段验收”；在真正独立复现和完成代码/实验前，不写“独立设计实现”“个人完成全部实验”。
- 数字只写归档证据支持的版本、样本量和分母。不要写“生产级性能”“线上准确率 100%”“任意 SQL”“四个自主协商 Agent”。
- `150 题`是当前课程数据集总量（120 题开发 + 30 题锁定 holdout）；本文引用的 A–D 结果只来自 120 题 development，不是 holdout 或人工双标结论。

## 2. 架构图与模块地图

### 2.1 系统架构

```mermaid
flowchart LR
    subgraph UI["前端与外部入口"]
        CUI["CourseRAG Streamlit"]
        EUI["EnterpriseAgent Streamlit"]
        MCPC["MCP stdio client"]
    end

    subgraph ENTRY["FastAPI 入口、鉴权与保护"]
        CAPI["CourseRAG API<br/>单操作者令牌 + 课程 scope"]
        EAPI["EnterpriseAgent API<br/>analyst / viewer 令牌"]
        COREAPI["Core API<br/>collection token"]
        MCP["MCP Server<br/>固定 scope + 只读连接"]
        GUARD["资源保护<br/>并发槽位 / 任务预算 / 超时 / 大小上限<br/>Redis 语义缓存 / 固定窗口限流（fail-open）"]
    end

    subgraph AGENT["EnterpriseAgent 编排"]
        LG["LangGraph 四角色<br/>Supervisor / Data / Knowledge / Report"]
        TC["Tool Registry<br/>knowledge_search / business_sql"]
        MEM["三级记忆<br/>working / episodic / semantic"]
        SESS["会话与恢复<br/>PostgreSQL checkpoint + execution journal"]
    end

    subgraph RAG["Trusted RAG Core"]
        ING["解析 / 切块 / 索引指纹"]
        RET["向量 + BM25 + RRF<br/>可选 BGE rerank"]
        GEN["结构化生成"]
        CITE["引用绑定 / 支持校验 / 拒答"]
        TRACE["QueryTrace<br/>阶段耗时 + token + 状态"]
    end

    subgraph INFRA["存储与模型"]
        PG[("PostgreSQL + pgvector<br/>RAG / 课程目录 / 企业状态")]
        SQLITE[("本地 SQLite<br/>记忆")]
        FS[("runs/traces JSON")]
        MODEL["Ollama / OpenAI<br/>Chat + Embedding"]
        RERANK["BGE ONNX Reranker"]
        INV[("库存 HTTP 服务<br/>127.0.0.1")]
    end

    CUI --> CAPI
    EUI --> EAPI
    MCPC --> MCP
    CAPI --> ING
    CAPI --> RET
    COREAPI --> ING
    COREAPI --> RET
    EAPI --> LG
    EAPI --> MEM
    EAPI --> SESS
    LG --> TC
    LG --> SESS
    TC -->|知识工具| RET
    TC -->|只读 SQL| PG
    TC -->|白名单 HTTP| INV
    MCP --> RET
    ING --> PG
    RET --> PG
    RET --> MODEL
    RET --> RERANK
    RET --> GEN
    GEN --> MODEL
    GEN --> CITE
    CITE --> TRACE
    TRACE --> FS
    MEM --> SQLITE
    SESS --> PG
    CAPI -.约束.-> GUARD
    EAPI -.约束.-> GUARD
    COREAPI -.约束.-> GUARD
    MCP -.约束.-> GUARD
```

### 2.2 模块地图

| 模块 | 核心入口 / 文件 | 当前职责 | 证据与边界 |
| --- | --- | --- | --- |
| 共享 Trusted RAG Core | [core/documents.py](../src/enterprise_rag/core/documents.py)、[core/retrieval.py](../src/enterprise_rag/core/retrieval.py)、[core/service.py](../src/enterprise_rag/core/service.py)、[core/validation.py](../src/enterprise_rag/core/validation.py)、[adapters/postgres.py](../src/enterprise_rag/adapters/postgres.py) | 版本化原文、scope、混合检索、重排、结构化生成、引用绑定、证据审阅与拒答、QueryTrace | 022 开发集、036 压测、V1.0 发布验收；无正式 holdout 结论 |
| CourseRAG（毕设应用） | [apps/course_rag/api.py](../src/enterprise_rag/apps/course_rag/api.py)、[apps/course_rag/ui.py](../src/enterprise_rag/apps/course_rag/ui.py)、[apps/course_rag/catalog.py](../src/enterprise_rag/apps/course_rag/catalog.py) | 课程/章节/知识点/材料版本、课程问答、PDF 高亮与 Markdown 行号、评测归档导出 | V0.4 交接；单操作者令牌，不是多用户 RBAC |
| EnterpriseAgent（LangGraph） | [apps/enterprise_agent/api.py](../src/enterprise_rag/apps/enterprise_agent/api.py)、[agents/workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py)、[agents/sessions.py](../src/enterprise_rag/apps/enterprise_agent/agents/sessions.py)、[agents/state_store.py](../src/enterprise_rag/apps/enterprise_agent/agents/state_store.py) | 单 Agent 对照、四角色状态图、受控工具路由、会话/检查点/恢复、角色隔离 | E0/E1、E1/E2、V1.0 历史验收；开发样本小 |
| 工具调用与 Text2SQL | [tool_calling/schema.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/schema.py)、[tool_calling/sql.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/sql.py)、[tool_calling/text2sql.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/text2sql.py)、[tool_calling/registry.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/registry.py) | 模型自主选工具、schema linking、静态 SQL 校验、只读执行、一次自纠、脱敏审计 | 031 的 36 题开发集；静态校验不是完整沙箱 |
| 分级记忆 | [memory/service.py](../src/enterprise_rag/apps/enterprise_agent/memory/service.py)、[memory/store.py](../src/enterprise_rag/apps/enterprise_agent/memory/store.py)、[memory/extractor.py](../src/enterprise_rag/apps/enterprise_agent/memory/extractor.py) | 工作记忆、情景摘要、语义事实/偏好；冲突保留历史、过期惰性失效、来源注入 | 033 的 25 条确定性脚本；不是通用 LLM 记忆 |
| MCP Server | [apps/mcp_server/server.py](../src/enterprise_rag/apps/mcp_server/server.py)、[scripts/smoke_mcp_server.py](../scripts/smoke_mcp_server.py) | 通过 stdio JSON-RPC 暴露 `search_knowledge`、`read_evidence`、`ask_question` 三个只读工具 | 034 单元测试与冒烟脚本；真实数据库/模型冒烟未验证 |
| 可观测性 | [core/observability.py](../src/enterprise_rag/core/observability.py)、[api/main.py](../src/enterprise_rag/api/main.py)、[scripts/load_test_observability.py](../scripts/load_test_observability.py) | 请求 Trace、阶段耗时、token、拒答原因、脱敏日志与 `GET /traces/{trace_id}` | 036 真实/合成压测；单机文件 Trace，非生产集中式监控 |
| 缓存与限流 | [adapters/redis_features.py](../src/enterprise_rag/adapters/redis_features.py)、[core/service.py](../src/enterprise_rag/core/service.py)、[adapters/postgres.py](../src/enterprise_rag/adapters/postgres.py)、[api/main.py](../src/enterprise_rag/api/main.py)、[apps/course_rag/api.py](../src/enterprise_rag/apps/course_rag/api.py)、[apps/enterprise_agent/api.py](../src/enterprise_rag/apps/enterprise_agent/api.py) | 服务层 Redis 语义答案缓存（共享 `RAGService` 注入后，在非 BM25 且取得有效知识版本等条件满足时，覆盖核心 `/questions` 与 CourseRAG 课程/会话普通及流式问答；企业 `/agent/tasks` 不使用；按 scope、知识版本、模型与检索配置隔离；默认阈值 `0.92`、每命名空间 256 条、TTL 3600 秒）与路由级固定窗口限流（仅核心 `/questions`、企业 `/agent/tasks` 及启用时的 `/agent/tool-query`；默认每 bearer 摘要与来源 IP 各 60 次/60 秒，超限返回 `429` + `Retry-After`；不覆盖 CourseRAG 路由）；Redis 故障时 warning 并 fail-open | 042/046 真实 Redis 20 组：精确命中 `20/20`、近义命中 `0/20`（阴性）；`compose.release.yaml` 未随栈提供 Redis，PostgreSQL 版本摘要、HTTP 端到端、跨作用域隔离与语义误命中未系统验证 |
| 前端与 RBAC | [apps/enterprise_agent/ui.py](../src/enterprise_rag/apps/enterprise_agent/ui.py)、[apps/enterprise_agent/api.py](../src/enterprise_rag/apps/enterprise_agent/api.py)、[apps/course_rag/ui.py](../src/enterprise_rag/apps/course_rag/ui.py) | 前端按令牌显示角色和可用任务；服务端重新鉴权与授权；换令牌清空旧页面状态 | 企业端两角色令牌；CourseRAG 仍是单操作者令牌 |
| 评测与发布 | [evaluation/runner.py](../src/enterprise_rag/evaluation/runner.py)、[evaluation/scoring.py](../src/enterprise_rag/evaluation/scoring.py)、[compose.release.yaml](../compose.release.yaml)、[docs/deployment.md](deployment.md) | A–D、E0/E1、E1/E2、工具调用、记忆、压测与双库备份恢复记录 | 归档只支持对应样本和配置；不能外推总体效果或生产 SLA |

## 3. 分模块拆解

### 3.1 毕设 RAG 核心与 CourseRAG

**解决什么问题**

课程资料和企业制度材料需要回答“答案来自哪一版、哪一页/哪一段、哪段原文”，并在证据不足、证据冲突、资料过期或问题覆盖不全时拒答，而不是生成看似合理但没有依据的答案。

**关键设计决策**

- **版本化原文与 scope 隔离**：文件按原始字节 SHA-256 存版本；PDF 按页、Markdown 按可定位段落保存不可变 `source_text`；所有字符范围使用零基 Unicode 码点半开区间 `[start, end)`。检索、引用回读和高亮都先带 `app_id + collection_id` scope。
- **可复现索引指纹**：`IndexProfile.id` 由解析器版本、切块大小、Embedding 供应商/模型/修订/端点/维度/前缀和归一化方式共同哈希。更换 Embedding 模型或切分配置时使用新集合，避免新旧向量混用。
- **混合检索与降级**：向量分支使用精确余弦 Top-20；词法分支使用 `jieba + bm25s(lucene)` Top-20；以 `1 / (60 + rank)` 做 RRF 融合；可选 BGE ONNX CrossEncoder 对融合池重排。重排超时、不可用或分数非法时保留 RRF 结果，并在 `RetrievalTrace.rerank_status` 记录降级原因。
- **生成与引用分离**：模型只返回结构化 `claims[].evidence_ids`，服务端再用本次检索候选检查作用域、候选成员资格、原文跨度 `source_text[start:end] == content`，并生成 `claims/citations/evidence`。无候选、无草稿或无合法引用时返回 `insufficient_evidence`。
- **审阅模式**：`validation_mode` 支持 `off`、`annotate`、`gate`。审阅检查逐陈述支持性、冲突证据、过期证据和问题覆盖；`gate` 下冲突、过期、审阅不可用、未支持或覆盖不完整分别返回明确拒答原因。审阅异常时 fail closed 为 `review_unavailable`。
- **CourseRAG 的工程闭环**：课程目录 → 材料版本 → 共享 `RAGService.ingest/ask` → PDF 高亮/Markdown 行号 → 评测归档 ZIP。课程服务使用单操作者令牌和每课派生的服务端 scope；当前不是多用户 RBAC。
- **A–D 对照定义**：A 为向量 + 基础引用；B 为混合检索 + 重排；C 为 B + 支持性审阅标记；D 为 C + 答案级拒答门槛。A–D 用于发现工程缺陷，不是正式论文结论。

**实测数字（仅仓库归档证据）**

来源：[022 报告](evaluation_runs/022-rag-abcd-schema/report.md)、[本地指标](evaluation_runs/022-rag-abcd-schema/local/metrics.json)、[强模型指标](evaluation_runs/022-rag-abcd-schema/strong/metrics.json)。数据为 `course-rag-v0.4.1` 的 **120 题 development split**：72 题可回答、48 题应拒答；未读取 holdout。Embedding 为 `bge-m3:latest` 1024 维，重排为固定 Xenova BGE INT8；本地 Chat 为 `qwen3.5:9b`，强模型 D 为 OpenAI-compatible `deepseek-chat`。

| 组别 | Chat 模型 | 可回答正确率（/72） | 正确拒答（/48） | 拒答原因正确（/48） | 误拒答（/72） | Recall@5 / @10 | 引用支持 | 错误/超时 | P50 / P95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | `qwen3.5:9b` | 63（87.5%） | 28（58.3%） | 18（37.5%） | 2（2.8%） | 98.6% / 100% | 69/69 | 0 / 0 | 4,506 / 8,391 |
| B | `qwen3.5:9b` | 61（84.7%） | 23（47.9%） | 17（35.4%） | 1（1.4%） | 98.6% / 100% | 68/68 | 0 / 0 | 5,080 / 8,287 |
| C | `qwen3.5:9b` | 61（84.7%） | 23（47.9%） | 17（35.4%） | 1（1.4%） | 98.6% / 100% | 68/68 | 0 / 0 | 21,587 / 48,323 |
| D | `qwen3.5:9b` | 60（83.3%） | 43（89.6%） | 29（60.4%） | 4（5.6%） | 98.6% / 100% | 66/66 | 0 / 0 | 21,587 / 48,322 |
| D | `deepseek-chat` | 57（79.2%） | 47（97.9%） | 45（93.8%） | 2（2.8%） | 98.6% / 100% | 62/62 | 0 / 0 | 1,866 / 3,156 |

口径：引用支持率只统计可由 gold 规则判定的已引用陈述；P50/P95 是每组 120 条记录的端到端阶段延迟。本地 D 相比本地 C 多正确拒答 20/48，但可回答正确少 1/72、误拒答多 3/72；强模型 D 的提供方和模型版本不同。以上只描述本次开发集，不能作因果或泛化结论。

**面试高频追问与答法**

- **为什么同时用向量和 BM25？** 向量擅长语义近似，BM25 对中文术语、编号和精确词更稳；RRF 只使用排名而不要求两路分数同尺度。代价是词法分支受 `LEXICAL_CHUNK_LIMIT=5000` 限制，超过时降级为向量并在 Trace 记录 `corpus_limit`。
- **RRF 为什么选 60？** 这是开发集校准后冻结的工程参数，用来平滑头部排名；本文没有独立参数敏感性实验，不能声称 60 是全局最优。
- **如何防止模型伪造引用？** 模型只拿到候选的临时证据 ID；服务端按当前请求的授权 scope 重新取候选，校验 ID 成员资格、版本和原文切片，校验失败的引用不会进入最终答案。`gate` 模式还会检查支持性、冲突、过期和覆盖。
- **怎样回到原文？** 每个 Chunk 保存 `document_id/version_id/unit_id/paragraph_id/start/end`；`GET /documents/.../units/...` 回读不可变原文，`/highlight` 再按 PDF 坐标返回高亮框；Markdown 返回标题路径和行号。
- **为什么 C/D 可回答正确率没有比 B 高？** 当前结果是审阅门槛用更多误拒换取更高正确拒答；这正说明“更严格”不等于“整体更好”。样本只有 120 题且模型版本不同，不能据此下普遍结论。
- **为什么不做 OCR 和任意 PDF 解析？** 当前范围限定为可提取文本的 PDF 和 UTF-8 Markdown；扫描件、复杂表格/公式、跨页切分和在线重建索引都未实现。

### 3.2 EnterpriseAgent：受控编排、会话与恢复

**解决什么问题**

企业问题往往同时需要销售 SQL、库存 API 和制度原文。系统需要让模型参与工具选择，但权限、参数范围、调用次数、超时和报告数值不能交给模型自由决定；任务中断后还要能复用已经验证的结果。

**关键设计决策**

- **单 Agent 与四角色并存**：V0.5 单 Agent 通过 `AgentWorkflow` 做对照；V0.6 用 LangGraph 的 `Supervisor → Data Agent / Knowledge Agent → Execute → Report Agent` 状态图。这里的“四角色”是服务端受控节点，不是四个自主协商 Agent。
- **服务端权限和范围优先**：令牌在 API 层解析成 `analyst` 或 `viewer`；模型只能提交工具提议，服务端重新检查工具白名单、角色、任务范围、参数、调用 ID 和是否重复调用。未授权的任务直接 `denied`，不进入模型调用。
- **后端模板生成报告**：SQL/API/制度证据先验证并保存为类型化 `BusinessEvidence`；`ReportSection` 由后端按已验证字段和原文渲染，模型不能改写销售额、库存数量或制度时限。
- **有界执行**：默认每任务最多 3 次模型调用、6 次工具调用、90 秒总预算；单进程共享 4 个工具执行槽位。预算在 `runs` 中持久化，重启后仍有效；永久错误不重试，少数瞬时错误允许一次重试。
- **持久会话与恢复**：`SessionStore` 使用 PostgreSQL 保存线程/运行，LangGraph 使用 `PostgresSaver` 保存检查点；另用 `attempts` 记录按会话、任务、快照、工具和参数计算的稳定执行键。已提交成功的只读结果在恢复时复用；若进程在外部只读查询返回后、记录提交前退出，恢复可能重放这次只读查询。
- **身份与会话绑定**：`owner_id` 由应用、角色和原始令牌哈希派生；线程路由同时检查 owner 和 role。令牌轮换后旧会话不可继承，这是当前安全模型的一部分，也意味着没有账号映射/迁移工具。

**实测数字（历史归档）**

- **V0.5 E0/E1**（[指标](evaluation_runs/enterprise/enterprise-dev-20261120/metrics.json)）：固定 4 个业务任务 + 1 个权限任务。E0 只开 SQL/API，任务成功 1/4；E1 加制度检索，任务成功 4/4；权限阻断均为 1/1。E1 的来源覆盖为 SQL 3/3、API 2/2、制度 3/3；E0 的制度覆盖 0/3。
- **V0.6 E1/E2 可靠性**（[指标](evaluation_runs/enterprise/enterprise-reliability-20261120/metrics.json)）：6 条任务/组。E1 任务成功 4/6，E2 5/6；瞬时库存超时恢复 E1 0/1、E2 1/1；永久故障安全保留均为 1/1；权限阻断均为 1/1。E1 P50 18,199.58 ms、E2 P50 17,799.30 ms；E2 的输入/输出 token 为 4,645/510，E1 为 5,189/582。样本很小，不能据此宣称多 Agent 普遍更省或更快。
- **进程中断恢复记录**（[enterprise-v06-restart.json](evaluation_runs/enterprise/enterprise-v06-restart.json)）：退出码 81 后恢复为 `completed`，复用 1 条已提交工具结果，销售 journal 行数保持 1，`viewer_history_status=404`，终端重放结果一致。
- **V1.0 发布验收**（[report.md](evaluation_runs/release/v1.0.0/report.md)）：历史记录为 90 项常规测试通过、11/11 固定端到端用例通过、6/6 双库恢复检查通过；该记录来自 macOS Docker Desktop，不等于当前环境重跑或生产 SLA。

**面试高频追问与答法**

- **为什么用 LangGraph，而不是直接写函数调用循环？** 需要显式状态、节点边界、检查点和恢复；图结构让预算、角色路由、重试和报告节点可测试。当前只有一条主路径，不夸大为复杂多 Agent 协商。
- **模型能不能越权？** 不能只靠提示词：服务端重新检查角色、工具名、任务 scope、参数和调用 ID；数据库侧还有只读角色和超时。模型是“提议者”，不是权限决策者。
- **恢复为什么不是 exactly-once？** 已提交结果可以复用；若进程在只读工具返回后、`attempts` 提交前退出，恢复会再读一次。当前依赖工具只读，因此重放不会产生业务写副作用，但不是分布式事务保证。
- **为什么报告不让模型写数字？** 业务数值来自可复算的 SQL/API 证据；报告模板按 `evidence_id` 绑定，避免模型改写事实。自由文本建议若要生成，应与观察事实分开并再次验证。
- **单 Agent 与多 Agent 的取舍？** 当前小样本里 E2 改善了瞬时恢复，但没有统计显著性或跨场景稳定性；生产选择应比较成功率、延迟、token、可维护性和故障边界，而不是默认多 Agent 更好。

### 3.3 工具调用层与 Text2SQL

**解决什么问题**

企业问题不一定能靠固定模板回答，但让模型自由生成并执行 SQL 会带来写操作、跨表越权、慢查询和不可审计风险。该模块在“模型自主选工具”和“服务端强约束”之间取平衡。

**关键设计决策**

- **显式工具目录**：`ToolRegistry` 只注册 `knowledge_search` 与 `business_sql`；未知工具、未授权工具和非法参数直接拒绝并写入审计，不执行任何副作用。
- **Schema linking**：`SchemaLinker` 按问题词项、表名/列名和同义词做确定性评分，最多给模型 3 张表的结构，降低无关 schema 和 token 消耗；优点是离线可解释，缺点是同义表达覆盖有限。
- **静态 SQL 校验**：先做原始文本扫描，拒绝注释、多语句、NUL、超长 SQL；再用 `sqlglot` 解析，只允许单条 `SELECT`，表/列必须在 5 张业务表白名单内，禁止 DDL/DML、事务、`COPY`、`SET` 和危险函数。
- **只读执行兜底**：使用 `enterprise_reader` 连接，`SET TRANSACTION READ ONLY`，检查角色属性、schema/表权限，设置 `statement_timeout=2500ms`、`lock_timeout=800ms`，外层包 `LIMIT 101` 强制最多返回 100 行并标记 `truncated`。
- **一次自纠**：生成 SQL 后先校验再执行；校验或执行失败最多让模型修复 1 次，修复后重新走完整校验，不循环重试。角色/数据库不可用等错误直接返回安全错误码。
- **审计脱敏**：`knowledge_search` 只记录 `query=[REDACTED];chars=N`；`business_sql` 只记录表/列摘要和 `values=[REDACTED]`，不记录问题原文、SQL 字面量或返回行。

**实测数字（历史归档）**

来源：[031 说明](enterprise/031-tool-calling.md)、[强模型 summary](evaluation_runs/enterprise/031-tool-calling/strong-model/summary.json)、[本地 summary](evaluation_runs/enterprise/031-tool-calling/local-qwen3.5-9b/summary.json)。数据为 36 题开发集：22 道 SQL、8 道制度检索、6 道混合；业务 seed 行数：`customers=12`、`products=8`、`sales_orders=30`、`inventory_snapshots=16`、`support_tickets=16`。

| 模型 | 工具选择 | SQL 执行准确 | 知识命中（辅助） | 总模型调用 | 自纠 | 耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `deepseek-chat`（强模型） | 36/36 = 100% | 28/28 = 100% | 14/14 = 100% | 64 | 0 | 30.44 s |
| `qwen3.5:9b`（本地） | 36/36 = 100% | 22/28 = 78.57% | 14/14 = 100% | 65 | 1（修复后成功） | 437.53 s |

本地 9b 的 6 个失败样例为：`sql-04`、`sql-05`、`mixed-06` 多返回未要求列；`sql-13` 把“在库总量”算成 `on_hand - reserved`；`sql-15` 对“全部工单”擅自加 `status='resolved'`；`mixed-03` 用 `product_id LIKE '%A100%'` 解析型号而未关联产品名称。失败样例已原样归档，未调参掩盖。

**面试高频追问与答法**

- **为什么不直接让模型写任意 SQL？** 业务写操作、跨 schema、慢查询和注入风险不可接受。当前采用“模型生成 + 静态白名单 + 只读账号/事务 + 超时 + 行数上限”的多层防线，但静态校验不是完整数据库沙箱。
- **Schema linking 的价值和局限？** 它把 5 张表缩到最多 3 张，减少 prompt 和误选表；规则可解释、离线可复现，但同义词/隐含关系可能漏召回，应该用评测集监控。
- **自纠一次够吗？** 这是成本和成功率的工程折中；本地 9b 的 1 次修复确实救回了 `sql-12`，但仍剩 6 个语义错误。更多重试需要单独评测成本与收益。
- **如何防止慢查询？** `statement_timeout=2500ms`、`lock_timeout=800ms`、`LIMIT 101` 和外层读取上限共同兜底；允许的普通函数仍可能产生高开销表达式，所以不能宣称绝对安全。
- **评测中的知识检索是生产 RAG 吗？** 不是。031 离线评测用 `LocalKnowledgeSearch`（落仓 Markdown 的 BM25）隔离 SQL 变量；生产接线应使用 `RAGKnowledgeBackend`，两者不能混写。

### 3.4 分级记忆

**解决什么问题**

企业任务需要跨会话记住用户偏好、已确认事实和最近任务，但又不能把所有历史原文直接塞进上下文，也不能把旧事实静默覆盖。该模块在本地实现可审计的三层记忆。

**关键设计决策**

- **三层职责**：工作记忆是当前线程最近 3 条已完成任务的 `kind/question/status`，从 `runs` 动态读取；情景记忆是会话摘要、时间戳和轮次数，持久化到 SQLite；语义记忆是事实/偏好、稳定 `fact_key`、置信度和来源消息。
- **确定性抽取**：`RuleBasedMemoryExtractor` 只用中文规则抽取摘要、显式“请记住/事实/偏好”、自然偏好和身份陈述；不调用外部模型，便于离线复现和审计。
- **冲突不静默删除**：同一 `owner_id + fact_key` 只有一个 `active=1`，由 SQLite 部分唯一索引约束；新事实覆盖旧事实时旧行保留并标记 `superseded`，乱序到达的旧事件不覆盖当前事实；带 `valid_until` 的过期事实惰性失效并保留历史。
- **词法相关性**：`MemoryService.context` 用 ASCII 词项 + 中文二元组、停用词、fact_key 别名和阈值 `MIN_RELEVANCE=0.12` 选择记忆；Agent 默认注入最多 8 条，每条带 tier、source、session、时间和置信度。
- **来源与权限边界**：注入文本明确标为历史辅助上下文，不能修改权限、任务 scope 或工具参数；读取只按 `owner_id` 隔离。

**实测数字（历史归档）**

来源：[033 说明](enterprise/033-tiered-memory.md)、[metrics.json](evaluation_runs/033-tiered-memory/metrics.json)。数据为 25 条自建确定性脚本，数据集 SHA-256 `72797842bcd713d4d05dc34db9ebecf2d1498c7d0070e6e004398dad5a2d3df7`。

| 指标 | 结果 |
| --- | ---: |
| 回忆正确 | 25/25（100%） |
| 同级冲突处理 | 12/12（100%） |
| 过期处理 | 1/1（100%） |
| 独立偏好并存 | 2/2（100%） |
| 分层覆盖 | 语义 15/15，情景 10/10 |
| 失败项 | 0 |

这是自建规则脚本的回归结果，数据集与抽取器同一阶段设计，存在明显自建偏差；不能外推为开放世界或真实用户记忆效果。

**面试高频追问与答法**

- **为什么不用向量数据库？** 当前目标是离线、确定、可审计的小规模记忆；SQLite + 词法评分更容易解释和测试。代价是同义改写可能漏召回，后续可以单独评测向量召回。
- **冲突和过期怎么处理？** 不删除历史：旧行置 `active=0` 并记录 `superseded/expired`，`include_inactive=true` 可查；写入时处理乱序，读取时惰性过期。显式 `DELETE` 才是用户主动删除。
- **为什么只从用户消息抽取事实？** 避免把模型回答或工具文本中的错误内容写成长期事实；来源消息索引和摘录保留，便于追责。
- **记忆会不会改变权限？** 不会。记忆只进入模型提示词的辅助上下文，权限和 scope 由服务端再次校验。
- **已知风险？** SQLite 文件未加密，依赖本机文件权限；规则抽取覆盖有限；过期清理是惰性的，不是后台任务。

### 3.5 MCP Server

**解决什么问题**

外部 Agent/客户端希望复用同一知识库的检索、原文回读和带拒答状态的问答，但不应获得入库、发布、删除或切换 collection 的能力。MCP Server 把共享 RAG 包装成只读 stdio 工具。

**关键设计决策**

- **最小 stdio JSON-RPC 2.0 实现**：覆盖 `initialize`、`tools/list`、`tools/call`、`ping` 和通知消息；没有新增第三方 `mcp` 依赖，便于离线测试。
- **三个只读工具**：`search_knowledge`（检索并返回证据片段、locator 和检索 trace）、`read_evidence`（按 document/version/unit 回读并校验可选 `[start, end)` span）、`ask_question`（返回答案、`answer_status` 和 `refusal_reason`）。
- **固定作用域**：启动时由 `RAG_APP_ID` 和 `RAG_MCP_COLLECTION_ID` 组成 `Scope`；工具参数不接收 `collection_id`，不存在 ingest/publish/delete 工具。
- **数据库层只读**：`ReadOnlyPostgresStore` 为每个连接设置 `default_transaction_read_only=on`；检索快照使用 `REPEATABLE READ READ ONLY`，候选再做 scope 与原文 span 校验。
- **脱敏日志**：调用日志写 stderr，记录 request_id、工具名、状态、耗时和结果数量/策略/拒答原因，不记录问题原文、证据正文或凭据。

**实测数字与验证状态**

来源：[034 说明](enterprise/034-mcp-server.md)、[handoff 034](handoff/034-mcp-server.md)。

- 协议与三工具契约的单元测试：历史记录 `6 passed`；当前全量默认测试也包含该测试文件。
- 真实数据库 + 真实模型三工具冒烟：**未验证**。历史执行 `scripts/smoke_mcp_server.py` 因缺少 `RAG_DATABASE_URL`、`RAG_COLLECTION_TOKENS`、模型配置和 `RAG_MCP_COLLECTION_ID` 以退出码 2 停止，并输出缺件清单。
- 与官方 MCP Python SDK 或第三方客户端互通性：**未核实**；当前实现未覆盖 `prompts/resources` 等非本任务能力。

**面试高频追问与答法**

- **为什么不直接用官方 MCP SDK？** 当前环境和锁文件没有该依赖，任务要求离线可测试；最小实现覆盖所需工具流程。代价是协议特性覆盖和第三方客户端兼容性未核实。
- **只读是怎么保证的？** 三层：工具目录只有读工具；工具输入没有 collection 参数；PostgreSQL 会话和检索事务都强制只读，并再次校验 scope 与原文 span。
- **为什么单独做 MCP 而不是只留 REST？** 让外部 Agent 通过标准工具协议复用同一知识库；当前实现是 stdio 传输，不是远程 HTTP MCP 服务。
- **如何验收？** 先准备完整 `.env` 和目标 collection 的已发布文档，运行 `scripts/smoke_mcp_server.py`；没有配置时脚本应明确失败，不能用 mock 结果替代。

### 3.6 可观测性

**解决什么问题**

RAG 延迟、拒答、检索降级和 token 消耗需要可定位，但日志不能泄露问题原文、证据正文、令牌或异常文本。该模块为每次问答生成结构化 Trace，并支持按授权 scope 回查。

**关键设计决策**

- **QueryTrace 字段**：记录 `trace_id`、`request_id`、`app_id`、`collection_id`、`k`、问题 SHA-256 与字符数、检索策略和候选 ID、生成/审阅状态、拒答原因、各阶段耗时、provider token 与启发式估算 token。
- **文件 Trace Store**：默认写 `runs/traces/<trace_id>.json`，使用临时文件 + `fsync` + 原子重命名，权限 `0600`；目录不可写时只记录脱敏告警，不影响问答返回。
- **授权回查**：响应带 `trace_id` 和 `X-Trace-ID`；`GET /traces/{trace_id}` 复用同一应用令牌，只返回相同 `app_id`/collection 的 Trace，跨 scope 统一 404。
- **日志脱敏**：日志只记录 trace/request ID、状态、拒答原因、命中数和耗时；不记录问题、答案、证据正文、令牌或异常文本。发行配置还返回 `cache-control: private, no-store`。
- **token 估算口径**：`cjk_char_plus_ceil_non_cjk_chars_div_4_v1`：CJK 字符按 1 token，非 CJK 字符按 4 字符 1 token 向上取整；不含系统提示词和 JSON Schema，不能用于精确计费或上下文窗口保证。

**实测数字（历史压测）**

来源：[036 说明](enterprise/036-observability-loadtest.md)、[真实结果](enterprise/036-observability-loadtest-results/real-20261218.json)、[合成结果](enterprise/036-observability-loadtest-results/synthetic-20261218.json)。单机进程内 ASGI + 本地 PostgreSQL 17.12 + Ollama；每档 20 个独立 `/questions` 请求，先预热 1 次；检索 `hybrid`（向量 + BM25 + RRF）；**证据审阅关闭、BGE 重排未启用**。

真实模型路径（Chat `qwen3.5:9b`，Embedding `nomic-embed-text:latest` 768 维）：

| 并发 | 吞吐 (req/s) | P50 (ms) | P95 (ms) | 错误率 | Trace 落盘/查询 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.583 | 1,511.26 | 3,124.40 | 0.0% | 20/20，查询 200 |
| 5 | 0.634 | 7,796.97 | 7,994.06 | 0.0% | 20/20，查询 200 |
| 10 | 0.625 | 15,715.44 | 16,057.18 | 0.0% | 20/20，查询 200 |
| 20 | 0.515 | 20,956.15 | 36,477.50 | 0.0% | 20/20，查询 200 |

合成非推理路径（仅替换 Embedding/Chat 为确定性测试替身，仍用真实 PostgreSQL/混合检索/FastAPI/Trace）：

| 并发 | 吞吐 (req/s) | P50 (ms) | P95 (ms) | 错误率 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 78.471 | 12.05 | 16.31 | 0.0% |
| 5 | 275.625 | 17.44 | 20.14 | 0.0% |
| 10 | 215.269 | 45.91 | 53.12 | 0.0% |
| 20 | 190.296 | 100.44 | 103.01 | 0.0% |

瓶颈定位：真实路径中生成 P50 占链路总耗时约 96%–99.5%，并发 20 时生成 P50 为 20,618.51 ms，而检索总 P50 为 316.23 ms；单机 Ollama 在并发 5 左右吞吐见顶，继续加并发主要增加排队。合成路径在并发 5 左右达到约 276 req/s，之后回落，指向单进程 Python/数据库/ASGI 调度开销。扩展顺序应是先扩模型推理 worker 和 Embedding/Chat 隔离，再扩无状态 API；这是基于压测的工程建议，扩展后吞吐未实测。

**面试高频追问与答法**

- **Trace 为什么存文件而不是数据库？** 当前是本地单实例演示，文件实现简单、原子写入、权限可控；多实例生产需要集中式 Trace 存储、保留策略和访问审计，当前未实现。
- **怎样避免 Trace 泄露内容？** Trace 只存问题哈希和长度，不存问题/答案/证据正文；日志不记录令牌和异常文本；回查需要同 scope 令牌。
- **压测的主要瓶颈是什么？** 真实路径是生成推理，不是向量查询或 RRF；Embedding 与 Chat 共用 Ollama 时并发升高还会互相争用。合成路径用于隔离非推理开销，不能当作模型能力结果。
- **为什么 token 数不能直接当账单？** 估算公式不含系统提示词和 JSON Schema，且部分 Provider 不返回 token；货币成本没有测量。面试时应说“可观测的近似用量”，不要说“精确成本”。
- **为什么压测没有重排和审阅数据？** 036 的配置明确关闭了审阅、未配置 BGE；022 的 A–D 使用了重排，但那是效果评测，不是 036 的并发性能数据，二者不能拼接。

### 3.7 缓存与限流（Redis 语义缓存与固定窗口限流已实现）

**解决什么问题**

缓存可以降低重复检索与聊天生成成本，但命中通常仍需计算查询向量（embedding）；限流用于防止单令牌、单租户或突发流量拖垮模型和数据库。在 RAG 中，答案缓存命名空间需要绑定作用域、知识版本、模型/检索/审阅配置，否则会产生跨租户或旧版本泄漏；限流计数与答案缓存是两套独立机制。当前实现已按这些边界设计，但真实链路下的误命中、跨作用域隔离与发行栈端到端效果仍未系统验证。

**当前实际实现**

- **Redis 语义答案缓存（服务层，按条件生效）**：`create_app()` 创建 `SemanticAnswerCache`，并在新建或复用 `RAGService` 时注入 `service.semantic_cache`（`src/enterprise_rag/api/main.py::create_app`）。`RAGService.ask()` 仅在缓存已注入、检索模式不是 `bm25`、且 `store.cache_version(scope, profile.id)` 返回非空知识版本时查询缓存（`src/enterprise_rag/core/service.py::RAGService.ask`）。`expose_core=False` 只控制核心路由是否挂载，不关闭缓存注入（`src/enterprise_rag/api/main.py::create_app`）；因此经该工厂装配且满足上述条件时，缓存覆盖核心 `POST /questions`（`expose_core=True` 时），以及 CourseRAG 的课程问答 `/courses/{course_id}/questions`、`/courses/{course_id}/questions/stream` 和会话问答 `/sessions/{session_id}/questions`、`/sessions/{session_id}/questions/stream`（课程与会话流式入口均经 `stream_answer()` 调用 `rag.ask`，`src/enterprise_rag/apps/course_rag/api.py::register`）。企业 `POST /agent/tasks` 本身不调用 `RAGService.ask`，因此不使用该答案缓存。以 `src/enterprise_rag/apps/enterprise_agent/` 为根，默认 `POST /agent/tasks` 经 `api.py:125–130、181–196` 的 `register.task` 进入 `AgentWorkflow`，`agents/workflow.py:123–125、200` 调用 `self.tools.execute`；制度查询由 `tools/__init__.py:86–96` 的 `BusinessTools.execute` 直接调用 `self.rag.retriever.search`，未经过 `RAGService.ask`。`api.py:210–217` 另行注册可选 `POST /agent/tool-query`。
- **命中行为与成本**：查询缓存前先取得查询向量；正常入口未显式传入 `query_vector` 时会调用 `embedding.embed_query(question)`，命中仍需承担这次查询 embedding，不省 embedding 成本（`src/enterprise_rag/core/service.py::RAGService.ask`）。随后在 Redis 当前命名空间内做余弦相似度比较；每个命名空间默认最多 256 条，可由 `Settings.semantic_cache_max_entries` 配置，默认阈值 `0.92`、TTL 3600 秒（`src/enterprise_rag/config.py::Settings`、`src/enterprise_rag/adapters/redis_features.py::SemanticAnswerCache.lookup/store`）。命中时返回首次生成的 `Answer`，保留原 `answer_id`、citations 和 evidence，设置 `cache_hit: true` 并替换为当前 `trace_id`，跳过检索与聊天模型生成；未命中则继续原检索、生成和证据校验流程，完成后写入缓存（同文件 `SemanticAnswerCache.store`）。
- **缓存作用域与失效**：命名空间包含 `scope.id`（`app_id:collection_id`）、`profile.id`、聊天模型/支持版本 `chat.version`、校验模式、检索模式、`k`、重排器名称，以及 `PostgresStore.cache_version` 返回的活跃 ready 文档版本摘要（`src/enterprise_rag/core/service.py::RAGService.ask`）。`PostgresStore.cache_version` 对当前 scope 的 `document_id/version_id` 计算摘要；无 ready 文档时返回 `None`，profile 不一致时抛出冲突（`src/enterprise_rag/adapters/postgres.py::PostgresStore.cache_version`）。成功发布新文档后摘要变化，旧答案不再命中；旧 Redis 条目最多保留默认 TTL 一小时。
- **固定窗口限流（路由级，与答案缓存分开）**：只有核心 `POST /questions` 直接调用 `enforce_request_limit`（`src/enterprise_rag/api/main.py::create_app.question`）；企业 `POST /agent/tasks` 与仅在传入 `tool_calling` 时注册的 `POST /agent/tool-query` 均经 `check_agent_rate_limit` 调用 `enforce_request_limit`（`src/enterprise_rag/apps/enterprise_agent/api.py::register.check_agent_rate_limit`、`register.task`、`register.tool_query`）。默认每个 bearer 身份摘要和来源 IP 各 60 次/60 秒，两个维度都必须未超限；超限返回 HTTP `429` 和统一错误体 `rate_limit_exceeded`，并提供 `Retry-After`（`src/enterprise_rag/adapters/redis_features.py::FixedWindowRateLimiter.check`、`enforce_request_limit`）。CourseRAG 的课程与会话问答路由没有挂载这套路由级限流，不能把限流覆盖扩写为所有课程路由；服务层答案缓存与路由级限流是两套独立机制。
- **故障降级**：Redis 查询、写入或限流计数不可用时记录 warning 并 fail-open，问答继续原流程；不会用本地缓存或模拟 Redis 结果伪装命中（`src/enterprise_rag/core/service.py::RAGService.ask`、`src/enterprise_rag/api/main.py::create_app.question`、`src/enterprise_rag/apps/enterprise_agent/api.py::register.check_agent_rate_limit`）。
- **配置、发行栈与实测边界**：`Settings.redis_url` 默认是 `redis://127.0.0.1:6379/0`，`create_app()` 会据此构造缓存与限流器（`src/enterprise_rag/config.py::Settings`、`src/enterprise_rag/api/main.py::create_app`）。`compose.yaml` 单独定义 `redis` 服务，`api` 通过 `depends_on` 依赖它并配置 `RAG_REDIS_URL`（`compose.yaml::services.redis`、`services.api.depends_on/environment`），但 `compose.release.yaml` 未随双应用发行栈提供 Redis，也未设置 `RAG_REDIS_URL`；默认双应用发行栈因此不是已实测启用并命中的缓存环境，缺少可达 Redis 时按 fail-open 继续。042/046 的命中数字来自真实 Redis 的直接 lookup/测试脚本，不是默认双应用发行栈的 HTTP 端到端命中。
- **其他资源保护仍然存在**：
  - 企业工具执行：`WORKERS=4` 的 `ThreadPoolExecutor` + `BoundedSemaphore(4)`，忙时返回 `workers_busy`。
  - 任务预算：每任务 3 次模型调用、6 次工具调用、90 秒总预算；预算持久化到 `runs`。
  - 重排：单 worker + `BoundedSemaphore(1)`，默认超时 8 秒；超时/不可用降级为 RRF。
  - 输入/执行上限：上传默认 5 MB、PDF 最多 100 页、原文最多 300,000 字符、最多 1,200 Chunk、词法语料 5,000 Chunk、请求 JSON 16 KB、SQL 最多 100 行/2,500 ms、库存 HTTP 响应 8 KB。
  - 响应头 `cache-control: private, no-store` 是 HTTP 客户端缓存控制，不表示服务端没有 Redis 语义缓存，也不等于缓存命中。

**实测数字**

来源：`docs/evaluation_runs/042-035-redis-real/report.md` 与同目录 `metrics.json`（042 回执）；046 合并后在 main 内容上复跑的结果见 `docs/evaluation_runs/046-035-merge-content/metrics.json`。

- 环境与口径：真实 Docker Redis `7.4.2`，本机 Ollama `bge-m3:latest`（1024 维）；20 组固定中文问题与近义问法；阈值 `0.92`、上限 256 条、TTL 3600 秒。缓存中的答案载荷为合成标签，仅用于确认命中了哪道题，不评估答案质量；未使用 fakeredis、模拟向量或合成性能结果。
- 命中：原问题精确 lookup `20/20`；近义问法语义命中 `0/20`（命中率 `0.0`），是如实记录的阴性结果。046 复跑同样得到精确 `20/20`、近义 `0/20`。
- 延迟（仅 Redis cache lookup，不含 embedding、检索、生成或端到端问答）：042 中精确命中 P50/P95 为 `6.332/12.581 ms`，空命名空间未命中为 `0.310/0.723 ms`，近义 lookup 尝试为 `5.527/10.096 ms`。
- 限流：真实 Redis Lua 固定窗口，配置每个 identity 3 次/2 秒；连续 4 次请求为 `3` 次允许、`1` 次拒绝，拒绝返回 TTL 3 秒；等待 `3.2` 秒后恢复允许，剩余次数 `2`。
- 未验证边界：042 未验证 PostgreSQL 版本摘要、真实 HTTP API 端到端路径、生产并发负载和端到端问答收益；语义缓存误命中与跨作用域隔离尚未系统验证（单元测试覆盖缓存相似度、citation 保留、知识库/租户隔离、容量淘汰、固定窗口、429 与 fail-open，但不替代真实 Redis/Postgres 集成验证）。036 的吞吐表不能当作限流效果。

**面试高频追问与答法**

- **项目有缓存吗？** 有服务层 Redis 语义答案缓存（035）：共享 `RAGService` 注入缓存、检索模式不是 `bm25` 且能取得有效知识版本等条件满足时，可用于核心 `/questions` 和 CourseRAG 课程/会话的普通与流式问答；按 scope、知识版本、模型和检索配置隔离，默认阈值 `0.92`、每命名空间 256 条、TTL 3600 秒。Redis 不可用时 fail-open。企业 `/agent/tasks` 不使用该答案缓存；`compose.release.yaml` 未随栈提供 Redis，不能声称默认双应用发行栈已实测命中。不要把它说成所有问答或 Agent 任务的通用缓存。
- **缓存实测效果如何？** 042 真实 Redis 20 组中精确命中 `20/20`、近义命中 `0/20`；延迟只测 Redis lookup，不代表端到端问答延迟或答案质量。不能写成“高命中率”或“已生产验证”。
- **为什么近义命中是 0/20？** 这是 `0.92` 阈值和该 20 组样本下的阴性结果，未调参续命；阈值调整应另行锁定样本并记录误命中/漏命中，当前不能据此推断整体问答质量。
- **限流怎么做的？** 路由级 Redis Lua 固定窗口，仅挂载在核心 `/questions`、企业 `/agent/tasks` 及启用时的 `/agent/tool-query`，不是所有课程路由；同时检查 bearer 身份摘要和来源 IP，默认各 60 次/60 秒，超限返回 `429` 和 `Retry-After`。Redis 不可用时 fail-open；固定窗口边界可能出现相邻窗口突发，不是令牌桶或滑动窗口。
- **现有并发槽位算限流吗？** 不算：它限制单进程同时在途的工具/重排任务，防止资源耗尽；与按时间窗的 Redis 限流是两套机制。

### 3.8 前端与 RBAC

**解决什么问题**

课程工作台和企业业务工作台都需要让操作者看到当前身份、可用任务和来源，但前端隐藏按钮不能替代服务端授权。当前实现是“令牌 → 角色/操作者 → 服务端 scope”的轻量 RBAC，而不是完整账号系统。

**关键设计决策**

- **EnterpriseAgent 两角色**：`analyst` 可使用 `overview/sales/inventory/policy` 和全部受控工具；`viewer` 只能使用 `policy` 任务和 `warehouse_policy`（Tool Calling 路由中只允许 `knowledge_search`）。UI 只显示当前角色可用任务，服务端仍独立检查，越权任务返回 `denied` 或拒绝审计。
- **前端换令牌清理状态**：Streamlit 用令牌哈希识别操作者；切换令牌后清除先前报告、线程和待处理状态，避免旧会话内容残留在页面。
- **CourseRAG 的边界**：课程 UI 输入一个 `COURSE_RAG_TOKEN`，API 用 `compare_digest` 校验；令牌覆盖该应用所有课程，每门课再按服务端派生的 `Scope(app_id, course_id)` 隔离检索和原文读取。**这不是多用户 RBAC**。
- **会话所有权**：企业会话的 `owner_id` 由应用、角色和令牌派生；线程列表、历史和恢复都检查 owner/role，换角色或换令牌不能读取旧会话。

**实测数字与验证状态**

- V1.0 历史发布验收（[report.md](evaluation_runs/release/v1.0.0/report.md)）：固定端到端用例 11/11、双库恢复 6/6；记录包含 Streamlit AppTest 连接实际发行 API、切换角色后清除旧报告、企业只读角色无业务写权限、发行日志未出现测试令牌和请求标记。
- 当前默认测试（本次运行）：`137 passed, 33 skipped, 10 subtests passed`；其中 `langgraph` 未安装导致企业 E2E/恢复相关用例跳过，数据库/live 测试也因未配置环境跳过。跳过不等于通过。
- `tests/unit/test_release_security.py` 覆盖发行入口不泄露异常/请求标记、返回 `private, no-store` 和可信 Host 校验；当前默认测试集通过。

**面试高频追问与答法**

- **前端隐藏按钮为什么不够？** 用户可绕过 UI 直接调 API；所以角色检查在 `create_enterprise_app` 和 `AgentWorkflow`/`ToolCallingAgent` 内再次执行，数据库/工具还有只读边界。
- **为什么只有 analyst/viewer 两个角色？** 当前演示范围只需要“可分析全部”和“只看制度”两种；这是最小可用权限模型，不是完整组织 RBAC/SSO。
- **课程端为什么只有一个令牌？** 毕设演示聚焦课程问答、材料版本和证据回查，没有多用户账号体系；跨课程隔离靠服务端 scope，不靠 UI。
- **令牌轮换后旧会话怎么办？** 当前会话绑定原始令牌哈希，轮换后旧会话不可访问；如果需要保留历史，应增加账号映射和显式迁移，当前未实现。

### 3.9 评测与发布

**解决什么问题**

需要把检索、生成、审阅、工具调用、权限、恢复和性能分开测量，保留配置、逐例记录、指标和失败说明，避免用单个演示截图或模型自述代替实测。

**关键设计决策**

- 评测运行器保存 `config.json`、逐例 `samples.jsonl`、`metrics.json`、`report.md`、`failures.md` 和文件哈希；支持离线复算，不把 API Key、DSN 或原始大文件写入仓库。
- 课程 A–D 使用 development split；EnterpriseAgent 使用固定合成快照和故障注入；031/033/036 各自有独立开发集和口径，不能直接横向比较。
- V1.0 使用两个独立数据库、独立网络、非 root 只读容器和双库备份恢复脚本；备份/恢复脚本拒绝原项目和已有目标库。

**当前实测状态**

- 本次在当前 worktree 执行任务卡命令 `uv run pytest -q`：第一次因默认 `~/.cache/uv` 不可写而失败（`Operation not permitted`）；按项目环境惯例设置 `UV_CACHE_DIR=/tmp/uv-cache` 后得到 **137 passed, 33 skipped, 10 subtests passed in 6.74s**。跳过项包括未配置 `RAG_TEST_DATABASE_URL`、`ENTERPRISE_TEST_READER_URL`、`RAG_RUN_LIVE=1` 和未安装 `langgraph` 可选依赖。
- 离线回放 `python scripts/demo_rag.py`：本次执行成功，校验 6 个归档文件哈希并回放 D 组 LRU 问答与拒答；它是历史归档回放，不调用当前 RAG/模型/数据库。
- V1.0 的 90 项测试、11/11 端到端、6/6 恢复、E0/E1、E1/E2、022/031/033/036 均为**历史归档证据**，不是本次全量重跑；本文已逐项标明来源和样本边界。

**面试高频追问与答法**

- **为什么不能直接报一个总准确率？** 检索召回、可回答正确率、拒答、拒答原因、引用支持、工具执行和权限是不同分母；混在一起会掩盖错误。应报清样本量、分母、模型和 split。
- **为什么强调 development 与 holdout？** 开发集可以看失败和改工程，但不能用它证明泛化；锁定 holdout 不能用于调参。当前 150 题数据集的 30 题 holdout 未在本文结果中使用。
- **离线复算有什么价值？** 配置、样本和评分逻辑哈希可校验，能发现手工改表或统计错误；它不能替代真实模型重新运行。
- **V1.0 能直接说“可部署”吗？** 只能说是本机 Docker Compose 演示级交付，且在 macOS Docker Desktop 验证；公开 TLS、反向代理、高并发、跨机模型和长期运维未验证。

## 4. 30 分钟上手路径

### 4.1 时间安排

| 时间 | 目标 | 读什么 / 跑什么 | 产出 |
| --- | --- | --- | --- |
| 0–5 分钟 | 确认环境和基线 | `git status`、`uv run python --version`、离线 demo、默认测试 | 知道当前分支、测试通过与跳过边界 |
| 5–12 分钟 | 建立 RAG 主链路 | `documents.py → embeddings.py → ranking.py → retrieval.py → service.py → citations.py → validation.py` | 能口述入库、检索、生成、绑定、拒答 |
| 12–18 分钟 | 看应用与 Agent | `course_rag/api.py`、`enterprise_agent/api.py`、`agents/workflow.py`、`agents/sessions.py` | 能区分课程问答、单 Agent、四角色和恢复 |
| 18–24 分钟 | 看差异化模块 | `tool_calling/`、`memory/`、`mcp_server/`、`core/observability.py`、两个 `ui.py` | 能回答 Text2SQL、记忆、MCP、Trace、RBAC |
| 24–30 分钟 | 跑最小演示 | 有本地服务则跑 CourseRAG/EnterpriseAgent；无服务则跑离线 demo + 读归档 | 留下一组真实命令输出和未验证项 |

### 4.2 先跑不依赖数据库和模型的检查

```bash
cd /Users/anything/agent-work/wt-040-project-walkthrough
UV_CACHE_DIR=/tmp/uv-cache uv run python --version
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
python scripts/demo_rag.py
```

说明：`scripts/demo_rag.py` 只用标准库，校验 `course-dev-20261120` 归档哈希并回放历史 D 组 LRU 与拒答；它不执行当前检索、生成或拒答逻辑。受限环境若默认 uv 缓存不可写，必须使用 `/tmp/uv-cache`。

### 4.3 按文件顺序读

1. [README.md](../README.md)、[docs/architecture.md](architecture.md)、[docs/data_design.md](data_design.md)：先建立 scope、版本、证据和拒答概念。
2. [core/documents.py](../src/enterprise_rag/core/documents.py) → [core/embeddings.py](../src/enterprise_rag/core/embeddings.py) → [core/ranking.py](../src/enterprise_rag/core/ranking.py) → [core/retrieval.py](../src/enterprise_rag/core/retrieval.py)：看原文坐标、索引指纹、BM25/RRF/重排和降级。
3. [core/service.py](../src/enterprise_rag/core/service.py) → [core/citations.py](../src/enterprise_rag/core/citations.py) → [core/validation.py](../src/enterprise_rag/core/validation.py) → [core/observability.py](../src/enterprise_rag/core/observability.py)：看问答编排、引用绑定、拒答和 Trace。
4. [adapters/postgres.py](../src/enterprise_rag/adapters/postgres.py) → [migrations/core/001_initial.sql](../migrations/core/001_initial.sql)：看版本发布、scope SQL、只读快照和 pgvector。
5. [apps/course_rag/api.py](../src/enterprise_rag/apps/course_rag/api.py) → [apps/course_rag/ui.py](../src/enterprise_rag/apps/course_rag/ui.py)：看课程目录、材料修订、问答、高亮和归档导出。
6. [apps/enterprise_agent/api.py](../src/enterprise_rag/apps/enterprise_agent/api.py) → [agents/workflow.py](../src/enterprise_rag/apps/enterprise_agent/agents/workflow.py) → [agents/sessions.py](../src/enterprise_rag/apps/enterprise_agent/agents/sessions.py) → [agents/state_store.py](../src/enterprise_rag/apps/enterprise_agent/agents/state_store.py)：看角色、预算、检查点和恢复。
7. [tool_calling/schema.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/schema.py) → [tool_calling/sql.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/sql.py) → [tool_calling/text2sql.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/text2sql.py) → [tool_calling/registry.py](../src/enterprise_rag/apps/enterprise_agent/tool_calling/registry.py)：看 schema linking、SQL 校验/执行和审计。
8. [memory/service.py](../src/enterprise_rag/apps/enterprise_agent/memory/service.py) → [memory/store.py](../src/enterprise_rag/apps/enterprise_agent/memory/store.py)、[mcp_server/server.py](../src/enterprise_rag/apps/mcp_server/server.py)、[apps/enterprise_agent/ui.py](../src/enterprise_rag/apps/enterprise_agent/ui.py)：看三级记忆、MCP 和前端 RBAC。

### 4.4 有本地服务时的最小实时演示

前提：按 [README 本地启动](../README.md#本地启动) 配置 `.env`、PostgreSQL、Ollama/OpenAI 和依赖；不要提交 `.env`。

```bash
docker compose up -d --wait
```

**CourseRAG**

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra course \
  uvicorn enterprise_rag.apps.course_rag.api:create_course_app --factory --host 127.0.0.1 --port 8001

UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra course \
  streamlit run src/enterprise_rag/apps/course_rag/ui.py --server.address 127.0.0.1 --server.port 8501
```

打开 `http://127.0.0.1:8501`，输入课程令牌；新建课程，上传 `data/samples/course_memory.pdf`，提问“在 LRU 页面置换算法中，优先淘汰哪个页面？”。预期：答案指向最长时间未访问的页面，引用回读 PDF 第 2 页；空课程同一问题应返回 `insufficient_evidence`。不要把这套实时演示与 `scripts/demo_rag.py` 的历史回放混为一谈。

**EnterpriseAgent**

```bash
# 终端 1：本地库存 HTTP 服务
UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra agent \
  uvicorn enterprise_rag.apps.enterprise_agent.tools.inventory:create_inventory_app \
  --factory --host 127.0.0.1 --port 8003

# 终端 2：企业 API
UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra agent \
  uvicorn enterprise_rag.apps.enterprise_agent.api:create_enterprise_app \
  --factory --host 127.0.0.1 --port 8002

# 终端 3：企业 Streamlit
UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra agent \
  streamlit run src/enterprise_rag/apps/enterprise_agent/ui.py \
  --server.address 127.0.0.1 --server.port 8502
```

打开 `http://127.0.0.1:8502`，用分析员令牌载入演示制度，提交“业务概览”（默认 `2026-06-01 / 华东 / A100`）。预期固定业务证据为：2 笔订单、12 件、¥1,450.00；A100 在库 18 件、预留 5 件、可用 13 件；制度原文包含“24 小时内登记差异”。换用制度查阅令牌后，只应看到制度任务，不能读取分析员历史报告。

### 4.5 可选专项复现

```bash
# 只读 MCP 冒烟：缺配置时应明确退出码 2，不要用 mock 冒充
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/smoke_mcp_server.py

# 分级记忆确定性评测（不需要数据库/模型）
UV_CACHE_DIR=/tmp/uv-cache uv run python \
  -m enterprise_rag.apps.enterprise_agent.memory.evaluate \
  --output /tmp/033-memory-metrics.json

# 031 工具调用评测需要真实只读库、模型和 seed；先读 docs/enterprise/031-tool-calling.md
```

## 5. 已知短板与诚实口径

### 5.1 未实现或未核实清单

| 项目 | 当前状态 | 面试/简历口径 | 建议补法 |
| --- | --- | --- | --- |
| 正式 holdout 与人工双标 | 150 题数据集中 30 题锁定 holdout 未用于本文结果；无独立人工双标 | A–D 只报 development，不外推总体效果 | 固定配置后单独跑 holdout，双人标注关键证据并保留分歧 |
| 最新 main 的真实模型/数据库回归 | 本次只跑默认测试，33 项跳过；未在当前环境重跑真实模型全链路 | 当前只报 `137 passed, 33 skipped`，历史 V1.0/022/031/033/036 单独标注 | 准备测试库、Ollama/获准端点和 BGE 后按 README 运行 non-live + live |
| MCP 真实三工具冒烟 | 缺本地 `RAG_*` 配置，历史冒烟退出码 2；官方 SDK 兼容性未核实 | 只报协议/单元测试通过，真实链路未验证 | 准备完整 `.env` 和已发布 collection 后运行 `smoke_mcp_server.py` |
| 缓存与限流 | 服务层 Redis 语义缓存与路由级固定窗口限流已实现；真实 Redis 仅验证 20 组精确/近义 lookup 与 3 次/2 秒限流脚本；`compose.release.yaml` 未提供 Redis，默认双应用发行栈未验证；跨作用域隔离、语义误命中、PostgreSQL 版本摘要、HTTP 端到端和生产并发未系统验证 | 说“已实现服务层 Redis 语义缓存与路由级固定窗口限流，真实 Redis 20 组精确 20/20、近义 0/20（阴性）”；不说“高命中率/生产验证/默认发行栈已命中” | 在真实 Postgres+HTTP 链路补端到端、跨作用域与误命中验证；固定阈值和样本后再评估语义命中 |
| 036 压测中的重排与审阅 | 真实/合成压测均 `validation_mode=off`，重排未启用 | 只报无重排、无审阅的检索+生成路径；不拼 022 的效果数字 | 在受控环境分别测重排/审阅延迟和降级率 |
| 多实例与生产部署 | 单机进程内 ASGI + 本地 Ollama；V1.0 只验证 macOS Docker Desktop 本机回环 | 说“本机演示级部署”，不说生产 SLA/高可用 | 验证 TLS/反向代理、连接池、集中 Trace、备份保留和跨机负载 |
| RBAC 完整性 | 企业端只有 analyst/viewer 两令牌；CourseRAG 单操作者令牌；无账号/SSO/组织模型 | 说“轻量令牌角色隔离”，不说完整 RBAC 平台 | 需要时增加账号映射、令牌轮换迁移、审计和权限管理 |
| RAG 解析范围 | 只支持可提取文本 PDF 和 UTF-8 Markdown；无 OCR、复杂表格/公式、跨页切分 | 不把扫描 PDF、复杂版面说成已支持 | 按业务需求单独立项并补真实样例 |
| Text2SQL 安全边界 | 静态校验 + 只读角色 + 超时/行数，不是完整数据库沙箱；模型仍可能语义写错 | 说“多层只读防护”，不说“绝对安全/任意 SQL” | 增加查询计划/代价限制、更多失败样本和隔离数据库评估 |
| 分级记忆 | 规则抽取、SQLite 本地、词法相关性、惰性过期；文件未加密 | 说“确定性本地三级记忆原型”，不说“通用长期记忆” | 增加同义改写集、敏感数据策略和后台过期任务 |
| 成本与模型稳定性 | Embedding token 和货币成本未计量；强模型版本/跨日期稳定性未核实 | 只报延迟/调用数/可得 token，不报虚构成本 | 固定模型版本和价格表，重复运行并记录波动 |

### 5.2 面试中不要混淆的数字

- `022` 的 120 题是 development；`150` 是数据集总量（120 development + 30 holdout），不是模型成绩。
- `022` 的 A–D 延迟是端到端阶段延迟；`036` 的吞吐/P50/P95 是不同压测配置（关闭审阅、未启用重排），不能拼接比较。
- `031` 的 36 题是工具调用开发集，其中 28 道 SQL、14 道知识相关（含混合题），不是 36 道 SQL。
- `033` 的 25/25 是自建确定性脚本，不是真实用户长期记忆效果。
- `V1.0` 的 11/11、6/6、90 项测试是历史发布验收；当前本次默认测试是 `137 passed, 33 skipped`，两者环境、代码和跳过项不同。
- `036` 的 `rerank_ms=0` 表示未启用重排，不是“重排零延迟”。

## 6. 关键证据索引

| 主题 | 证据文件 |
| --- | --- |
| 总体架构与数据契约 | [architecture.md](architecture.md)、[data_design.md](data_design.md)、[evaluation.md](evaluation.md) |
| 课程 A–D 开发集 | [022 report](evaluation_runs/022-rag-abcd-schema/report.md)、[local metrics](evaluation_runs/022-rag-abcd-schema/local/metrics.json)、[strong metrics](evaluation_runs/022-rag-abcd-schema/strong/metrics.json) |
| 企业单 Agent 与可靠性 | [E0/E1 metrics](evaluation_runs/enterprise/enterprise-dev-20261120/metrics.json)、[E1/E2 metrics](evaluation_runs/enterprise/enterprise-reliability-20261120/metrics.json)、[restart record](evaluation_runs/enterprise/enterprise-v06-restart.json) |
| 工具调用与 Text2SQL | [031 说明](enterprise/031-tool-calling.md)、[强模型 summary](evaluation_runs/enterprise/031-tool-calling/strong-model/summary.json)、[本地 summary](evaluation_runs/enterprise/031-tool-calling/local-qwen3.5-9b/summary.json) |
| 分级记忆 | [033 说明](enterprise/033-tiered-memory.md)、[metrics](evaluation_runs/033-tiered-memory/metrics.json) |
| MCP | [034 说明](enterprise/034-mcp-server.md)、[handoff](handoff/034-mcp-server.md)、[server.py](../src/enterprise_rag/apps/mcp_server/server.py) |
| 可观测性与压测 | [036 说明](enterprise/036-observability-loadtest.md)、[真实结果](enterprise/036-observability-loadtest-results/real-20261218.json)、[合成结果](enterprise/036-observability-loadtest-results/synthetic-20261218.json) |
| 发布与恢复 | [V1.0 report](evaluation_runs/release/v1.0.0/report.md)、[deployment.md](deployment.md)、[handoff V1.0](handoff/V1.0.md) |
| 代码测试入口 | [tests/unit/test_tool_calling_text2sql.py](../tests/unit/test_tool_calling_text2sql.py)、[tests/unit/test_tiered_memory.py](../tests/unit/test_tiered_memory.py)、[tests/unit/test_mcp_server.py](../tests/unit/test_mcp_server.py)、[tests/unit/test_observability.py](../tests/unit/test_observability.py)、[tests/e2e/test_enterprise_agent.py](../tests/e2e/test_enterprise_agent.py) |

