# 018 真实模型 A–D 实跑交接

日期：2026-12-16  
分支：`sol/real-model-abcd-rerun`  
基线提交：`ad0d322`  
交付提交：待 runner 自动暂存提交  
状态：预检发现阻断项，未启动 A–D 评测

## 本阶段实际完成

- 完成 Ollama、PostgreSQL、embedding 维度、重排文件路径、Python 环境和 pytest 预检。
- Ollama 中存在 `qwen3.5:9b` 与 `bge-m3:latest`。一次真实 `/api/embed` 探针返回 1 个 1024 维向量，BGE-M3 digest 为 `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`。旧 `nomic-embed-text:latest` 也仍在本机 Ollama 列表中。
- PostgreSQL 16.16 可连接；当前 `postgres` 数据库没有 `vector` 扩展，服务端也没有可用的 `vector` 扩展条目。
- 当前仓库没有 `.env`。`Settings` 缺少 `database_url`、`collection_tokens`、`chat_model`、`embedding_model`、`embedding_revision` 和 `embedding_dimension`，因此项目运行配置不完整。
- 当前工作树未找到 `.rag-models/bge`，`RAG_RERANKER_DIR` 未设置。按任务卡预检门槛停止，没有启动完整重嵌或 A–D 实跑。
- 未实现 BGE 默认配置变更，也未产生单独的 embedding 切换提交；旧 nomic 配置保持原样。

## 入口与调用链

现有 CLI 为 `uv run python -m enterprise_rag.evaluation run`，入口在 `src/enterprise_rag/evaluation/__main__.py`。它调用 `schema.load_dataset()`，先读 `manifest.json` 与 `questions.jsonl`，再读取 manifest 中的来源文件，之后才按 split 过滤。该入口不能直接用于 v0.4.1 的 development-only 实跑。

现有 `src/enterprise_rag/evaluation/runner.py::run_cases` 可执行 A/B/C/D 运行逻辑并复用 B/C/D 的检索和审阅工作；但未为 v0.4.1 的 120 题提供 development-only 加载器。此次未改代码，因此没有绕开全量 loader。

本次只打开卡面对应的 `data/course_rag/evaluation/v0.4.1/development.jsonl`。列出了该数据集目录和 `corpus` 的文件名，并读取了数据集 README 的格式说明；没有打开 `holdout.jsonl`、`questions.jsonl`、`manifest.json`、`annotations.jsonl`、split lock 或 corpus 文件内容。

## 技术决策

- 按任务卡“预检缺件即报告停止”的要求，在发现数据库扩展、项目配置和重排模型缺失后停止模型评测；不以替身或旧归档补作真实结果。
- BGE-M3 的本机模型探针支持 1024 维配置，但未确认对应索引配置、数据库迁移和完整重嵌流程，因此没有改项目默认配置。
- `.env.strong` 和主 clone 位于当前工作目录之外；遵守本任务工作目录边界，未读取该文件或检查主 clone。强模型 D 对照组未运行。

## 运行与测试证据

- `UV_CACHE_DIR=/tmp/uv-cache uv sync --extra rerank`：成功，uv 置备 CPython 3.11.15 并安装依赖。
- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：`95 passed, 31 skipped, 10 subtests passed, 3 warnings in 4.01s`。跳过项包括未安装 `langgraph` 的可选测试，以及需要 `RAG_TEST_DATABASE_URL` 或 live 配置的测试。
- `ollama list`：包含 `qwen3.5:9b`、`bge-m3:latest` 和 `nomic-embed-text:latest`。
- BGE-M3 embedding 探针：真实 Ollama 调用成功，向量维度为 1024。
- `pg_isready`：成功；通过本机 `postgres` 数据库查询到 PostgreSQL 16.16，但 `pg_available_extensions` 未返回 `vector`。
- 完整 120 题 × A–D 的样本、指标、四类拒答混淆表、重嵌以及强模型 D 组均未运行，结果全部未核实。

## 问题与后续阻断项

1. 为本工作树提供可用的 PostgreSQL 16 + pgvector 数据库，并注入隔离评测所需的 `RAG_DATABASE_URL`。
2. 通过工作树内路径配置可用的 BGE 重排文件，并设置 `RAG_RERANKER_DIR`；模型权重不要提交进 Git。
3. 由 runner 将 Ollama Chat/Embedding 配置作为环境变量注入，至少包括 qwen3.5:9b、bge-m3 digest 和 1024 维。强模型凭据由 runner 在进程环境中注入；本地执行方不读取工作目录外的密钥文件。
4. 实现并验证 v0.4.1 development-only loader，只打开 `development.jsonl` 与其开发集来源材料，然后单独提交 BGE-M3 配置切换，再执行 120 题 A–D 与 D 组强模型对照。

## 考试后接手顺序

1. 阅读 `schema.py::load_dataset`，沿调用链确认全量读取发生在 split 筛选之前。
2. 阅读 `runner.py::run_cases` 与 `scoring.py::aggregate`，理解组间复用和拒答分类口径。
3. 有完整环境后复跑 development-only loader，并从逐题样本复算汇总表。

适合用户之后独立完成的小改动：给汇总报告补充组内拒答类别计数；为 BGE embedding profile 增加配置校验；从归档样本独立复算一组指标并核对拒答混淆表。

## 个人贡献账本

- **AI 已完成**：环境预检、真实 BGE embedding 维度探针、`uv sync`、全量 pytest、阻断项记录。本交接由 AI 编写，基线为 `ad0d322`。
- **用户已亲自完成**：提供任务范围、分支和数据访问约束；本次未将 AI 的代码或实验记为用户亲自完成。
- **计划用户以后完成**：可在考试后选择上述小改动之一，实际完成并复核后再更新此账本。
