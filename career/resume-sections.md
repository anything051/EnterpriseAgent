# 简历段落说明

本页对应 [resume-sections.tex](resume-sections.tex)。LaTeX 文件只包含可粘贴片段，没有文档类、导言区或模板依赖。CourseRAG 有 1 行、3 行和半页三种互斥长度；EnterpriseAgent 和技能段可独立选用。仓库没有用户自己的简历模板，因此没有生成完整简历。1 行版按一句、3 行版按三条组织，半页版为展开档；实际换行与占高取决于 A4 模板的字号、页边距和列表间距，尚未做版面承诺。只复制所需块，整文件输入会依次显示所有档位。

## 贡献与数字口径

- 每个项目都明确写成 AI 协作开发：用户提供需求方向与范围，核心设计、实现和实验由 AI 完成。用户独立复现、代码改造或人工标注尚无完成证据，不能改写成个人独立开发成果。
- CourseRAG 的评测数据集当前为 150 题（120 题开发、30 题锁定测试）；它是在旧版 30 题/10 份资料基础上扩展的 AI 合成、规则标注数据，尚无独立人工双标。数据集规模不是模型成绩。真实模型 A–D、拒答准确率和拒答效果提升均未核实，LaTeX 中只以注释留下 TODO，没有进入可见正文。[150 题数据集交接](../docs/handoff/V0.4.1.md) · [旧版模型评测交接](../docs/handoff/CourseRAG-evidence-v0.4.md)
- 仓库已有离线消融框架验证，但使用测试替身，结果明确为框架验证、非真实效果；真实后端尚未运行，因此简历只写“离线消融框架”，不写离线分数。[消融记录](../docs/ablation.md)
- 未将旧版每组 10 题的 A–D 指标放入简历：它们来自小型历史开发集，且 C/D 可答题正确率低于 B；若面试讨论，应说明样本与版本边界。[旧版 CourseRAG 报告](../docs/evaluation_runs/course-dev-20261120/report.md)
- EnterpriseAgent 段的 90 项常规测试、11/11 端到端和 6/6 双库恢复来自 V1.0 双应用历史验收。它们不是本任务重跑，也不代表最新补丁完成全量回归。[V1.0 发布报告](../docs/evaluation_runs/release/v1.0.0/report.md)
- “四角色”指服务端受控的 Supervisor、Data、Knowledge、Report 流程，不表示四个自主协商 Agent；企业业务数据为合成快照。[V0.6 交接](../docs/handoff/V0.6.md)

## 段落对应的 JD 能力与面试追问

### CourseRAG：1 行版

对应 RAG 应用、混合检索、证据溯源和拒答。短版只保留混合检索与证据问答概括；引用和拒答在展开档说明，没有声称新模型质量提升。

可追问：向量检索与 BM25S 各解决什么问题？RRF 如何合并排序？引用怎样绑定到本次检索结果，证据不足时由哪一层决定拒答？

证据入口：[检索与排序实现](../src/enterprise_rag/core/retrieval.py)、[引用实现](../src/enterprise_rag/core/citations.py)、[JD 能力矩阵](jd-matrix.md)。

### CourseRAG：3 行版

增加文档定位、重排、证据审阅和评测能力，适合希望展开系统链路但版面有限的简历。

可追问：PDF/Markdown 的来源坐标如何保存？CrossEncoder 何时启用、失败时如何降级？支持性、冲突和覆盖检查分别判断什么？扩展评测集有哪些拒答类型，为什么目前不能报拒答准确率？

证据入口：[解析与来源定位](../src/enterprise_rag/core/documents.py)、[排序实现](../src/enterprise_rag/core/ranking.py)、[证据校验](../src/enterprise_rag/core/validation.py)、[扩展集与未核实项](../docs/handoff/CourseRAG-evidence-v0.4.md)。

### CourseRAG：半页版

按资料、检索、证据、评测与分工呈现完整闭环，映射到 Python 服务、RAG、证据校验、评测分析和真实贡献归属。

可追问：如何回查一个引用到具体原文跨度？审阅器检查哪些候选、如何 fail closed？150 题数据集如何按开发/锁定测试划分，人工双标缺失意味着什么？离线替身与真实后端的消融结果有什么边界？

证据入口：[评测协议](../docs/evaluation.md)、[150 题数据集交接](../docs/handoff/V0.4.1.md)、[离线消融记录](../docs/ablation.md)、[CourseRAG 演示与复现说明](../docs/course_rag_demo.md)、[源码证据](../src/enterprise_rag/core/)。

### EnterpriseAgent

对应 LangGraph 工作流、工具授权、数据与知识整合、会话持久化和故障恢复。表述限定为受控四角色、固定只读 SQL/白名单 API 与合成业务数据。

可追问：Supervisor 由什么规则路由？SQL 为什么使用固定模板与只读账号？报告如何绑定 SQL、API 和制度证据？进程退出后用什么键恢复并复用已提交结果，提交前中断有什么限制？

证据入口：[会话编排](../src/enterprise_rag/apps/enterprise_agent/agents/sessions.py)、[库存工具](../src/enterprise_rag/apps/enterprise_agent/tools/inventory.py)、[中断恢复记录](../docs/evaluation_runs/enterprise/enterprise-v06-restart.json)、[企业演示](../docs/enterprise_agent_demo.md)。

### 技能段

按项目真实使用的工具和方法列举技术，标题注明“项目涉及技术”与“独立实操待验证”，不写“精通”或独立掌握程度。对应 Python/FastAPI 后端、检索与重排、Agent 工具边界、自动化评测及容器化演示。

可追问：项目中哪些代码由框架提供、哪些是仓库实现？重排器不可用时如何降级？如何验证只读 SQL 和 API 白名单？历史测试数字来自什么环境，最新补丁有哪些未运行项？

证据入口：[JD 能力矩阵](jd-matrix.md)、[V1.0 阶段记录](../docs/handoff/V1.0.md)、[最新补丁验证记录](../docs/handoff/CourseRAG-evidence-v0.4.md)。
