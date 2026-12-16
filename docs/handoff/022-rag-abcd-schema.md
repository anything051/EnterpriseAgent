# 022 安装 RAG schema 后 A–D 实跑交接

## 阶段状态

- **已完成**：在 `sol/rag-abcd-schema` 分支检查工作区；确认本机 `course_rag` 中原先没有 `rag` schema；以本机超级用户应用 `migrations/core/001_initial.sql`；给既有 `rag_app` 授予最小运行权限；复核环境 6/6；执行本地 A–D 开发集 120 题/组；执行强模型 D 120 题；重新聚合并归档报告、指标、失败清单、配置、不含文本的逐题评分摘要与原始运行文件 SHA-256 清单。
- **代码范围**：本任务没有更改应用代码或迁移文件；新增只读现有运行产物的 [摘要与复算脚本](../../scripts/summarize_abcd_records.py)。仓库交付还包括本 handoff 与 `docs/evaluation_runs/022-rag-abcd-schema/` 结果记录。评测运行代码提交为 `637ac9c0b0d143ae834715443687598716b06406`；由 runner 依 agent-bridge 流程提交和推送任务分支。本轮没有提交、推送或合并。
- **分支 / 基点**：当前分支 `sol/rag-abcd-schema`，跟踪基点 `origin/sol/rag-abcd-dsn`。`main` 未合并。

## 数据库 schema 与权限

使用 `/opt/homebrew/opt/postgresql@17/bin/psql` 连接本机 `course_rag`。只读前置查询确认 server 为 PostgreSQL 17.12、`vector` 扩展已存在、`rag` schema 不存在、`rag_app` 角色已存在；默认本机角色 `anything` 是超级用户。`postgres` 角色在此实例不存在，未用该角色。

以本机超级用户执行：

```sh
/opt/homebrew/opt/postgresql@17/bin/psql -X -d course_rag -v ON_ERROR_STOP=1 -f migrations/core/001_initial.sql
```

迁移完整提交，`vector` 扩展因已存在而跳过；现有 `rag` schema 从无到有并包含 7 张 core 表。随后仅授权：

```sql
GRANT USAGE ON SCHEMA rag TO rag_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA rag TO rag_app;
```

实测七张表均有 `SELECT/INSERT/UPDATE`，均没有 `DELETE`；`rag_app` 没有 schema `CREATE`、超级用户、`CREATEDB` 或 `CREATEROLE` 权限。没有更改角色定义或默认权限。注意 `migrations/core/001_initial.sql` 含非幂等的 `CREATE SCHEMA rag`，再次运行前必须检查目标数据库已有对象；本次执行前确认 schema 缺失。

## 入口、调用链与数据流

- 私有数据库配置从任务指定的 `/Users/anything/agent-work/.rag-dsn` 读取，只用于进程环境和被忽略的仓内 `.env`，文件权限为 `0600`；值没有输出或归档。实际执行时用 shell `read` 导入环境变量，没有把连接串放进命令参数或输出。
- `IFS= read -r RAG_DATABASE_URL < /Users/anything/agent-work/.rag-dsn; export RAG_DATABASE_URL UV_CACHE_DIR=/tmp/uv-cache; uv run python scripts/create_local_env.py` 从本机 Ollama 读取模型与 embedding digest，生成本机忽略配置。固定 Xenova BGE INT8 资产下载至忽略目录 `.rag-models/bge/` 并核验哈希：`tokenizer.json` SHA-256 `48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c`，`model_int8.onnx` SHA-256 `2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3`。模型文件未入库。
- 环境自检：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/check_rag_env.py`。调用 `Settings`、PostgreSQL/pgvector 只读探针、Ollama Chat/Embedding 探针、1024 维检查和 BGE CPU 推理。
- 评测入口：`python -m enterprise_rag.evaluation run` → `load_development_export()` → `runner.run_cases()` → `RAGService` 入库/检索、生成、支持校验与拒答策略 → `scoring.aggregate()`。loader 使用 v0.4.1 development 导出专用路径；运行配置为本地 A–D 各 120 题、强模型 D 120 题。复算脚本逐条验证源记录 split 均为 `development`，并检查与配置的 120 个题目 ID 完整匹配。未打开 holdout 文件。
- 本地调用：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development --groups A B C D --run-id rag-abcd-schema-local-20261216`。
- 强模型调用：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development --groups D --env-file .env.strong --run-id rag-abcd-schema-strong-20261217`。任务指定的外部强模型配置按评测程序字段映射到仓内临时 `.env.strong`，权限为 `0600` 且被忽略；强模型运行后删除。原始密钥没有进入日志、Git 或报告。
- 两个完整运行目录位于本机忽略的 `runs/`，未纳入 Git。交付归档到 [本任务结果目录](../evaluation_runs/022-rag-abcd-schema/report.md)：包含指标、配置、报告、失败清单、逐题评分摘要、完整原始样本的 SHA-256/字节数，以及摘要文件哈希。评分摘要不含问题、答案或来源正文，单文件小于 1 MB。
- 复算示例：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/summarize_abcd_records.py runs/rag-abcd-schema-local-20261216 runs/rag-abcd-schema-local-recheck`。强模型 D 可替换源目录和输出目录。脚本不搜索数据目录，只读取指定运行产物；仅接受 120 道 development 题和 A–D 或 D 组，然后重新评分、聚合并检查指标字节完全一致。

## 技术决策

- **schema 迁移**：采用仓内 core 迁移而非手写 DDL，保持数据库结构与项目代码一致。应用运行角色只获 schema 使用权及 core 表 `SELECT/INSERT/UPDATE`；代码调用链没有删除操作，所以撤销了最初宽于所需范围的 `DELETE` 授权。此执行由 AI 按任务卡授权完成。
- **评测数据**：采用 development 专用 loader，避免默认 loader 读取合并题集和 holdout。任务卡明确要求真实模型运行；本地 Qwen 使用固定环境，强模型 D 用任务指定配置。强模型运行的具体服务端版本没有可得 artifact digest。
- **结果归档**：完整开发集运行产物留在本机忽略目录；Git 只归档不含问题、答案或来源正文的逐题评分摘要和原始样本哈希，以避免提交含完整运行文本的超 1 MB 文件。数据库 DSN 和 API key 不进入归档。

## 运行与测试证据

- 环境自检命令 `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/check_rag_env.py`：**6/6 PASS**。PostgreSQL `course_rag`、pgvector、`qwen3.5:9b` Chat 探针、`bge-m3:latest` digest、1024 维 embedding、BGE 哈希及 CPU 推理全部通过。
- 任务卡测试命令 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：**96 passed, 31 skipped, 10 subtests passed，4.93 秒，退出码 0**。跳过项含缺少可选 LangGraph、隔离测试数据库未配置和未启用的实时模型用例；pytest 输出 3 条已安装 jieba 的弃用 warning。
- 新增归档脚本后，运行现有针对评估流程的 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_evaluation.py`：**12 passed，0.02 秒，退出码 0**；没有新增测试文件。
- 本地 A–D：运行器退出码 0；A/B/C/D 各 120 题，合计 480；0 error、0 timeout。重点实测：A/B/C/D 正确率分别 63/72、61/72、61/72、60/72；D 正确拒答 43/48，误拒答 4/72；各组宏平均 Recall@10 均为 100%。完整分子、分母、延迟、token 在归档 `metrics.json`。
- 强模型 D：运行器退出码 0；120 题，0 error、0 timeout；答案正确 57/72，正确拒答 47/48，拒答原因正确 45/48，误拒答 2/72，宏平均 Recall@10 为 100%。Chat 配置记录为 OpenAI-compatible `deepseek-chat`；服务端版本未核实。
- 两次运行后分别实跑 `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation summarize runs/<run-id>`，均退出码 0。随后 `scripts/summarize_abcd_records.py` 验证各自 development 记录的完整性并再次重聚合；分别得到 480 和 120 条记录，输出 `metrics match`，评分摘要大小 473,763 和 128,621 bytes。完整问答与来源文本仅留本机忽略 `runs/`；Git 归档只有评分摘要、指标和哈希。
- PostgreSQL 权限复核确认 `rag_app` 无超级用户、建库、建角色、schema 创建或表删除权限；运行器成功写入隔离评测 scope。
- `git diff --check` 在归档写入前通过；文档落盘后需最终再执行一次。

## 问题、风险与未核实项

- 120 题是小型 development 集，评分主要使用已登记规则，不代表独立 holdout 或人工评审结论。强模型与本地模型不同，差异只作描述，不能解释成因果效果。
- 货币费用未测量，查询 embedding token 不可得。强模型 `artifact_digest` 为空，精确服务端模型版本未核实。
- 运行中可见 ONNX telemetry 持久化提示和 macOS `NetworkStorageDB` 用户缓存 SQLite 不可访问警告；全部预期记录仍写出、无样本错误/超时、命令退出 0。警告来源和对延迟的影响未核实。
- `migrations/core/001_initial.sql` 的 `CREATE SCHEMA` 非幂等，今后在其他数据库执行前须只读核实目标 schema 与既有表，避免重复迁移失败。
- BGE 导出来源和许可限制已记录在 [open source references](../open_source_references.md)；模型文件只在忽略目录。

## 后续接手

1. 先读 [本次评测报告](../evaluation_runs/022-rag-abcd-schema/report.md)，再对照 `local/metrics.json`、`strong/metrics.json` 的分子分母与运行配置。
2. 从 `src/enterprise_rag/evaluation/schema.py` 的 `load_development_export()` 跟到 `runner.py` 和 `scoring.py`，抽查一个回答与一个拒答如何计分。
3. 可亲自手算一条 D 组拒答原因，或比较本地 D 与强模型 D 的同题评分和拒答状态；不要把开发集结果替代 holdout 结论。

## 个人贡献账本

- **AI 已完成**：按用户任务卡授权安装本机 `course_rag` 的 core schema、设置最小运行授权、准备忽略态评测依赖和模型资产、自检、执行两轮真实模型评测、重新聚合及归档结果、撰写交接记录。
- **用户已亲自完成**：提供本任务范围、目标 `sol/` 分支、数据库安装要求、development/holdout 边界、强模型配置读取路径，以及不推送、不合并的桥接红线。本轮没有证据表明用户亲自改代码或执行评测。
- **计划用户以后完成**：核对一条 D 组错误/误拒案例；从逐题评分摘要复算一个正确率或拒答率；学习阶段开始后再由用户选择是否对 holdout 做专门任务。
