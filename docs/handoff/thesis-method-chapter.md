# 毕设方法章任务交接记录

## 交付内容

- 新增 [方法章初稿](../thesis/method-chapter.md)，覆盖系统架构、文档解析与混合检索、证据锚定、拒答策略、审阅层、150 题评测设计和现有归档数字。
- 各节列出相应的实现代码路径；公式使用 LaTeX 语法。
- 明确区分已实现代码、实验协议、离线替身归档和待验证的真实模型结果。没有把离线替身数字描述为真实模型效果。
- holdout 的题目内容未被读取，也未用于参数或模型选择。文中只使用了数据集公开的类别计数、split 锁定记录和已有 review 记录。

## 实现入口与数据流

论文方法描述从 `src/enterprise_rag/apps/course_rag/api.py` 的课程问题路由进入 `RAGService.ask`，经过 `Retriever.retrieve`、生成器、引用绑定和可选验证后返回结构化答案。文档导入从课程材料修订路由进入 `RAGService.ingest`，完成解析、分块、Embedding 和索引发布。

## 决策与贡献

- 依任务卡撰写中文方法章，按当前代码事实表述，不增加未实现功能或未经验证的论文结论。此为 AI 完成的文档工作。
- 对照组按 `evaluation/runner.py` 的 A 向量、B 混合加重排、C annotate、D gate 描述；说明 A/B 同时变化混合召回与重排，避免把两者差异归因于单一因素。
- 将 30 题离线消融归档中的数字仅列为“框架验证，非真实效果”，并记录替身后端细节及真实模型 TODO。
- 用户已提供任务范围及真实性、分支、提交红线；用户未亲自编写或复现实验。本交接不将 AI 撰写成果归为用户个人贡献。

## 验证与环境

- 工作分支：`sol/thesis-method-chapter`；开始时工作区干净。
- 核对代码与文件：`core/retrieval.py`、`ranking.py`、`service.py`、`citations.py`、`validation.py`、`adapters/models.py`、`adapters/postgres.py`、`evaluation/runner.py`、`scoring.py`。
- 评测口径及归档来源：`data/course_rag/evaluation/v0.4.1/README.md`、`tasks/review/rag-eval-150.md`、`docs/ablation.md`、`docs/ablation_summary.json`。
- 本任务未运行真实模型、官方 150 题 loader 或完整测试；方法章给出的 240 条、30 题及指标均直接来自已有离线归档，未重新运行。
- 新增两份 Markdown 均通过自写脚本检查：无行尾空格、相对 Markdown 链接目标存在、引用的 `src/*.py` 文件存在。
- `git diff --check` 对当前已跟踪文件通过；新增文件的空白、相对链接和源码路径由自写检查脚本逐项核验通过。
- `python -m pytest -q` 未运行：本次只新增文档，任务卡未指定测试命令，且没有代码行为变更需要 pytest 验证。
- `git add docs/thesis/method-chapter.md docs/handoff/thesis-method-chapter.md` 实际失败：Git 无法创建 worktree 管理目录下的 `index.lock`，返回 `Operation not permitted`。当前沙箱只允许写入仓库 worktree，Git 元数据路径在该白名单之外；没有尝试绕过权限。
- Commit：未完成，需 runner 在其 Git 元数据权限下收集并提交；未推送、未合并。

## 风险与后续接手

- 150 题标签及新增资料为 AI 合成，未独立人工双标；holdout 不应被表述为人工验证的盲测基准。
- 当前官方 150 题加载器、真实模型运行和生产效果未核实；运行前应锁定代码、依赖、数据、模型与提示词，并保持 holdout 不参与选择。
- 适合用户之后亲自完成的工作：抽样复核 gold 事实和跨度；在锁定开发集上复现一组消融并核对分母；完成真实模型结果后改写本章实验结论。

## 个人贡献记录

| 执行者 | 状态 | 事项 | 证据 |
| --- | --- | --- | --- |
| 用户 | 已提供 | 论文方向、交付范围及不编造结果的要求 | 当前任务卡 |
| AI | 本次完成 | 方法章初稿、代码路径核对和归档口径整理 | [method-chapter.md](../thesis/method-chapter.md) |
| 用户 | 计划以后完成 | 人工复核数据标签、真实模型复现和论文结果修订 | 本交接记录中的风险与后续接手 |
