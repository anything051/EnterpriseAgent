# 026 README 指标表与 A–D 面试追问交接

## 阶段状态

- **已完成**：README 的 CourseRAG A–D 主表改为任务 022 的真实模型归档，并明确 `v0.4.1` `development` split、分母、未读取 holdout 和非生产口径。
- **已完成**：003 产物 [career/interview-bank.md](../../career/interview-bank.md) 的 Q30 增加四个 A–D 追问及答题要点：25%→89.6% 的口径、强模型拒答与可答覆盖的取舍、B 混合检索未涨分、合成自标注评测局限。
- **未完成**：本卡没有重跑真实模型，没有修改评测逻辑或数据；工作区变更待 runner 按 agent-bridge 流程提交和推送，当前不合并 main。

## 入口与调用链

- README 入口为 `CourseRAG A–D 对照评测`，运行命令调用 `python -m enterprise_rag.evaluation run`，使用 `load_development_export()` 读取 `data/course_rag/evaluation/v0.4.1` 的 development 导出，再进入 A–D runner、检索/生成/审阅和评分归档。
- 指标表直接引用 `docs/evaluation_runs/022-rag-abcd-schema/report.md`、`local/metrics.json` 和 `strong/metrics.json`。表中答案正确率分母为 72，正确拒答/拒答原因分母为 48，误拒答分母为 72。
- 面试题库仍为 60 道主问题；新增内容挂在 Q30 的追问 3–6 下，没有改变题号或题库结构。

## 技术决策

- 采用 022 归档作为 README 当前主表，因为它是已归档的真实模型 A–D development 运行；旧 `course-dev-20261120` 10 题结果保留为历史链接，并明确不可与 022 直接作前后提升比较。该口径由 AI 按任务卡要求整理。
- 表格保留本地 A–D 和强模型 D 的分子、分母、Recall、引用支持、错误/超时及 P50/P95；强模型 D 单独标出，避免把不同提供方当成同一消融组。
- 追问补在 Q30 而不是扩展题号，保留 003 产物原有 60 题索引。答题要点同时给出数字、机制解释和限制，避免把 development 描述成 holdout 或生产效果。

## 运行与测试

- 任务卡原命令 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q` 已执行，但首次创建环境时因默认断网无法从 PyPI 解析 `hatchling>=1.27,<2`，DNS 失败，未进入测试；该失败属于环境限制。
- 使用已缓存依赖执行 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q`：**96 passed, 31 skipped, 3 warnings, 10 subtests passed，5.37 秒，退出码 0**。跳过项包括缺少可选 LangGraph、隔离测试数据库未配置和未启用实时模型用例。
- `git diff --check`：无输出；文档变更后已执行最终检查。
- 本卡没有执行 README 中的真实模型命令。022 的 A–D 运行、重聚合和 96 passed 测试证据见 [022 handoff](022-rag-abcd-schema.md)；本卡只引用其已归档结果。

## 问题与风险

- 022 结果全部来自 120 题 development split（72 可答、48 应拒答），题目/材料/标签含合成和规则自标注，不能代表独立人工 holdout、泛化能力或生产 SLA。
- 本地与强模型提供方、版本和配置不同；强模型具体服务端版本未核实。货币成本未测量，不能从表中推导费用。
- README 的复现命令依赖本地 PostgreSQL、模型、BGE 文件和环境配置；本卡未验证这些外部依赖。

## 后续接手

1. 审查方对照 022 `report.md` 和两个 `metrics.json` 抽查表内分子、分母和延迟。
2. 考试后从 Q30 四个追问中任选一题，用逐题评分摘要复算数字并记录自己的解释。
3. 若要讨论泛化，先独立人工双标并冻结未参与调试的 holdout，再单独提交评测任务。

## 个人贡献账本

- **AI 已完成**：根据任务卡整理 README 022 development 指标表、补充 Q30 A–D 追问与答题要点、撰写本交接记录、运行指定测试。
- **用户已亲自完成**：提供本卡范围、目标分支和不推送/不合并约束；本卡没有用户亲自改写或复跑评测的证据。
- **计划用户以后完成**：复核一条 022 逐题结果，独立双标或冻结 holdout，并在真实完成后更新个人贡献记录。
