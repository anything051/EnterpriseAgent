# 023 毕设实验与分析章交接

## 阶段状态

- **已完成**：基于 022 已归档的 A–D 本地运行及强模型 D 运行，撰写 [实验与结果分析章](../thesis/experiment-chapter.md)，覆盖数据范围、指标口径、A–D 对照、拒答取舍、强模型描述性比较、局限及后续实验建议。
- **未完成 / 待验证**：本章尚待论文作者结合学校格式和导师意见修订；holdout 未运行，人工标签质量未复核，不能据本章宣称泛化效果。
- **分支与基点**：`sol/thesis-experiment-chapter`，卡面基点为 `main`。当前交付由 runner 自动暂存提交，提交 SHA 待 runner 回执；本轮未推送、未合并。
- **实现范围**：仅新增论文实验章与本 handoff；没有修改运行代码、评测数据或指标。

## 入口和证据链

- 论文入口：[第四章实验与结果分析](../thesis/experiment-chapter.md)。
- 数字来源：[022 总报告](../evaluation_runs/022-rag-abcd-schema/report.md)、[本地 A–D 报告](../evaluation_runs/022-rag-abcd-schema/local/report.md)、[强模型 D 报告](../evaluation_runs/022-rag-abcd-schema/strong/report.md)。
- 评测调用链与逐题复算入口见[022 handoff](022-rag-abcd-schema.md)：`python -m enterprise_rag.evaluation run` → `load_development_export()` → `runner.run_cases()` → `RAGService` → `scoring.aggregate()`；归档指标由逐题记录重聚合，并在 `verification.json` 中记录 `metrics_match: true`。
- 本章仅陈述 development 集数据：每组 120 题，其中可回答 72、不可回答 48。没有读取 holdout 文件，也没有对数据目录做宽泛搜索。

## 技术与写作决策

- 按 `docs/thesis/method-chapter.md` 的 A–D 定义说明组间关系：A 向量基线，B 混合检索及重排，C 审阅 annotate，D 审阅 gate。A/B 同时改变检索与重排，故没有将差值归因于单项技术。
- “25%→89.6%”存在分母差异：25% 是 A 组全体题目的拒答占比（正确拒答与误拒答合计 30/120）；89.6% 是 D 组 48 道不可回答题中的正确拒答率（43/48）。章内明确不能直接相减，同时补充同口径 A→D 与 C→D 比较，以及 D 组全题拒答占比 47/120（39.2%）。
- C/D 延迟按归档值列示，但明确其复用部分上游计算、不是独立测量，不作延迟差异推断。
- 强模型 D 与本地 D 只作描述性并列。`deepseek-chat` 的服务端具体版本未核实；不把表现差异归因于模型单一因素。
- 以上写作与分析由 AI 按任务卡完成；本轮没有证据表明用户亲自完成实验章内容。

## 运行与测试

- 任务卡命令 `uv run pytest -q` 首次因默认缓存目录无写权限、且当时没有项目 `.venv` 而未启动。按环境自检改用 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`，uv 创建 Python 3.11.15 项目环境后实测：**96 passed, 31 skipped, 10 subtests passed，3.79 秒，退出码 0**。31 个跳过项涉及可选 LangGraph、未配置的隔离测试数据库或未启用的实时模型；输出有 jieba 的 3 条 DeprecationWarning。
- 文档静态检查：`git diff --check`；通过，退出码 0。
- 归档实验运行证据来自 022，不在本轮重跑模型。022 handoff 记载本地 A–D 和强模型 D 各 120 题、0 error、0 timeout；汇总指标已重聚合匹配。此处是引用既有归档证据，不是本轮新跑出的实验。

## 风险与未核实项

- development 集为 AI 合成自标注，样本量小且未独立人工双标；规则评分可能不涵盖所有语义错误。
- holdout 未跑；本章不含留出结果。
- 强模型配置记录 `deepseek-chat`，artifact digest 为空，具体服务端版本未核实。
- B/C/D 复用工作，C/D 延迟不是独立重复测量；货币成本未测，embedding token 不可得。
- 本章当前为 Markdown 初稿，没有按学校论文模板排版，也没有导师审阅记录。

## 后续接手

1. 对照 022 报告和本章表 4-1/4-2，人工核验每个分子、分母和百分比，并将学校模板的编号、图表格式套入全文。
2. 优先复核“25%→89.6%”的分母说明，以及 D 相对 C 的正确拒答与误拒答取舍；需要避免把不同分母写成直接增幅。
3. 后续如开展人工标注、holdout 或独立延迟重复实验，应新增专门任务和归档，不覆盖 022 结果。

## 个人贡献账本

- **AI 已完成**：基于仓库 022 报告撰写实验章和本 handoff；核对表格指标、注明数据来源与评测限制。
- **用户已亲自完成**：明确本卡实验章范围与数据口径红线，并提供 agent-bridge 工作分支、不可推送和不可合并约束。没有证据显示用户亲自撰写或复算本章结果。
- **计划用户以后完成**：按学校格式修订章节；结合导师意见决定是否补做人工标签复核、holdout 和独立延迟测量。
