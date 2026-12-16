# 拒答准确率评测：v0.4.1 development 120 题

## 状态

**本轮真实模型评测未运行，准确率和逐例错误均未核实。** 当前不能据此声称拒答准确率提高或下降。此记录保留了评测分母、旧口径和运行阻塞，不能替代任务卡要求的实测报告。

## 数据和计分口径

只从 `data/course_rag/evaluation/v0.4.1/development.jsonl` 统计开发集标签：120 题，其中 72 题可答（包括 8 道跨文档题），48 题应拒答。应拒答标签为过期 16、冲突 12、无依据 18、部分可答 2。为了满足四类表格，将 `partial` 并入“无证据”；底层标签仍保留为 `partial`。标签来自 AI 合成问题和规则自标注，没有独立人工双标。

开发导出的 SHA-256 为 `decebbf80f492fbf690b83640552bbd91d32014fedaa59d382803e90ef220d74`。120 题含原有 30 题和新增 90 道合成自标注题。上述分母已用独立只读 Python 断言检查；这些是标签统计，不是模型效果。

计划采用 D 组（gate）输出，按以下四类比较预期类别和模型类别。拒答原因映射遵循 `src/enterprise_rag/evaluation/scoring.py`；系统错误单列，不算正确拒答。当前无预测结果：

原因准确率仍按原标签精确计分：`partial` 与 `no_answer` 不互相算对；合并展示类不能抬高该指标。`review_unavailable` 不算正确拒答；四类外的拒答原因应另列，不强行归入无证据。

| 预期类别 | 题数 | 预测为过期拒答 | 预测为冲突拒答 | 预测为无证据拒答 | 预测为已回答 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 过期 | 16 | 未测 | 未测 | 未测 | 未测 |
| 冲突 | 12 | 未测 | 未测 | 未测 | 未测 |
| 无证据（含 partial） | 20 | 未测 | 未测 | 未测 | 未测 |
| 可答（含跨文档） | 72 | 未测 | 未测 | 未测 | 未测 |

| 指标 | 计划分母 | 实测结果 |
| --- | ---: | --- |
| 正确拒答准确率 | 48 道应拒答题 | 未测 |
| 拒答原因准确率 | 48 道应拒答题 | 未测 |
| 可答误拒率 | 72 道可答题 | 未测 |
| 应拒答漏拒数 | 48 道应拒答题 | 未测 |
| 系统/审阅错误 | 全部 120 题 | 未测 |

旧 10 题记录中 D 组正确拒答为 1/4 = 25%（`docs/evaluation_runs/course-dev-20261120/metrics.json`）。新开发集有 120 题，拒答类型和分母也不同，不能把两者当作可直接比较的前后测。

## 误拒、漏拒和根因

本轮没有 120 题的模型输出、检索轨迹或逐题评分，因此**无法诚实列出 5 个实测误拒、5 个实测漏拒或给它们定根因**。如果现在列案例会把预期标签误写成模型错误。后续真实运行后，应分别从可答题中抽取 5 个实际拒答、从应拒答题中抽取 5 个实际作答，再以逐题证据区分提示词、元数据和检索原因；当前三类根因均未核实。

## 运行证据与阻塞

- 检查的开发输入：`data/course_rag/evaluation/v0.4.1/development.jsonl`，解析得到 120 题、72 可答、48 应拒答；应拒答底层标签数为 `no_answer=18`、`partial=2`、`expired=16`、`conflict=12`。
- 任务卡原命令 `uv run pytest -q`：退出码 2，uv 无法初始化默认缓存（`Operation not permitted`），pytest 未启动。没有读取该目录来查找其他环境。
- 以工作区缓存重试 `UV_CACHE_DIR=.bridge-uv-cache UV_OFFLINE=1 uv run pytest -q`：失败，退出码 1。uv 找不到锁定的 `pillow==13.0.0` wheel，断网模式不能下载，pytest 未启动。没有启用网络或补装其他版本。
- 工作区是 Python 3.13.13；uv 选用锁文件要求的 CPython 3.11.15 并创建了 `.venv`。`pytest`、`psycopg`、BM25S、Jieba、ONNX Runtime 在系统 Python 环境缺失。
- 未发现工作区 `.env` 或 `RAG_*` 环境配置；`.rag-models/bge` 不存在。真实入口还要求 Postgres/pgvector、模型端点和凭据、重排器目录。
- 标准 `python -m enterprise_rag.evaluation run --dataset ... --split development` 不适合直接用于本任务：`load_dataset()` 先读合并的 `questions.jsonl` 和 manifest 中所有语料，再过滤 split，会接触 holdout。未调用该入口，也未运行真实模型。
- 访问边界记录：本轮早期一次宽泛 `rg` 搜索错误地把 `holdout.jsonl` 纳入检索路径，工具输出曾返回几行内容。该输出未进入统计、评测或修改；之后只从 development 导出核实分母。此误触违反任务卡的 holdout 红线。
- 未提交、未推送、未合并。`git add` 被文件系统权限拒绝，无法在 worktree 的 `.git` 元数据中创建 `index.lock`；未尝试绕过。合成标注未经独立复核；真实模型行为、提示词/元数据/检索根因和提升幅度均未核实。

第二次测试的关键输出（2026-12-16）：

```text
Using CPython 3.11.15
Creating virtual environment at: .venv
  × Failed to download `pillow==13.0.0`
  ╰─▶ Network connectivity is disabled, but the
      requested data wasn't found in the cache
```

测试失败生成的 `.venv` 和 `.bridge-uv-cache` 已清理；无构建产物或模型数据入库。静态检查见 [review 记录](../tasks/review/refusal-150-eval.md)。

## 复测入口与贡献记录

解除阻塞后，先准备锁定 Python 依赖和经授权的本地评测服务，再实现/使用只读取 development 导出与 development 语料的隔离入口，运行 gate 组并归档逐题预测、原因、证据候选和错误码。不可用会加载完整 v0.4.1 清单的现有 CLI 绕过 holdout 约束。

| 执行者 | 状态 | 事项 | 证据 |
| --- | --- | --- | --- |
| 用户 | 已提供范围和红线 | 任务卡 | 本任务说明 |
| AI | 已完成（静态盘点） | 核实 development 分母、旧 25% 口径和执行阻塞 | 本文及旧 metrics |
| AI | 未完成 | 150 题真实评测、混淆数字、误拒/漏拒各 5 例与根因 | 缺少依赖和运行服务 |
| 用户 | 计划以后完成 | 若需要，独立复核合成标签并复现实验 | [开发接手流程](development_workflow.md) |
