# 021 最小权限 DSN 与 v0.4.1 A–D 交接

## 阶段状态

- **已完成**：在 `sol/rag-abcd-dsn` 检查工作区；由用户提供的受保护运行时凭据生成本地 `.env`；下载固定版本 BGE reranker；运行 6 项环境自检；增加仅加载 development 导出的评测入口；运行 pytest。
- **未完成**：120 题 A–D 实跑与强模型 D 对照。
- **阻塞**：A–D 首次导入语料时，`course_rag` 缺少 `rag` schema（`rag.collections` 不存在）。只读 catalog 查询确认 `rag` schema 与其表均不存在。强模型配置文件 `.env.strong` 也不存在。
- **分支 / 基点**：目标分支 `sol/rag-abcd-dsn`，起始提交 `f38e618`（020 交付，基于 `sol/rag-abcd-final`）。本次未提交、未推送、未合并；由 runner 按桥接流程收集提交。

## 本阶段实际实现

- 新增 `load_development_export()`：仅读取 v0.4.1 的 `development.jsonl`、v0.4.0 全开发语料清单与来源，以及固定列出的五个 `syn_development_*` 语料文件；校验这些合成文件的固定 SHA-256。数据根路径固定为本仓库的 v0.4.1 目录。不会打开 v0.4.1 的 `questions.jsonl`、`manifest.json`、`holdout.jsonl` 或 `split_lock.json`；解析后的所有题都必须标记为 development 且恰为 120 题。
- 评测 CLI 增加 `--development-export`、`--groups` 与私有 `--env-file` 选项。env 文件必须位于仓库内且权限不宽于 `0600`；配置值不会写入运行产物。A–D runner 可按组选择执行，便于之后单独执行 D。
- **待验证**：A–D 执行还要求在 `course_rag` 安装 RAG core schema 并赋予 `rag_app` 运行所需的最小 DML 权限；强模型 D 还要求本地 `.env.strong`。

## 入口和数据流

- 私有配置：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/create_local_env.py`。从进程环境读取 DSN，向仓库忽略的 `.env` 写入配置并设为 `0600`；脚本不会打印 DSN 或随机 collection token。
- 环境自检：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/check_rag_env.py`。依次只读检查 PostgreSQL/pgvector、Ollama Chat、Embedding digest、1024 维向量及 BGE 文件哈希与 CPU 推理。
- 安全数据入口：`enterprise_rag.evaluation.__main__.run()` → `load_development_export()` → `runner.run_cases()` → `RAGService.ingest()` / 检索 / A–D 生成和校验 → `scoring.aggregate()`。评测只加载 development 导出；使用隔离 scope `eval-<随机值>`；运行产物写入忽略的 `runs/<run-id>/`。
- 全部迁移与数据库 owner 权限不属于 `rag_app` 的运行职责。本轮没有执行 SQL DDL。

## 技术决策

- 现有默认 `load_dataset()` 会先读取完整题集和全量 manifest；直接用于 v0.4.1 会接触 holdout。AI 因任务红线增加开发集专用 loader，并用测试阻止它打开合并题集、manifest 和 holdout 文件。
- 按卡面指定的本地 Qwen 3.5 9B 与 BGE-M3 运行配置准备环境。固定 Xenova BGE ONNX INT8 修订 `280bcc27a84e0b898c251e06fddb25171bd9b101`，只下载到被忽略的 `.rag-models/bge/`。
- `migrations/core/001_initial.sql` 会创建 `rag` schema 和 core 表；自检发现 pgvector 已安装，但 RAG schema 不存在。此迁移不是幂等的 `CREATE SCHEMA`；应由数据库 owner/ops 对正确的 `course_rag` 实例审查并执行，随后核实 `rag_app` 权限。没有使用运行时账号尝试 DDL。
- 强模型提供方、模型名和凭据均未配置；没有猜测模型或请求外部付费服务。`--env-file .env.strong` 仅在配置到位后使用。

## 运行与测试证据

- 运行时 `.env` 权限：`0600`；Git 忽略检查确认 `.env` 与 `.rag-models/` 均被忽略。强模型配置文件不存在。
- BGE 实际下载及 SHA-256 核验：`tokenizer.json` 17,098,079 bytes，哈希 `48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c`；`model_int8.onnx` 278,825,308 bytes，哈希 `2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3`。两者均位于忽略目录，不入库。
- `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/check_rag_env.py`：**6/6 PASS**；`course_rag` 连通、pgvector 已安装、`qwen3.5:9b` 本地生成探针成功、`bge-m3:latest` digest 匹配、向量维度 `1024`、BGE 固定哈希与 ONNX CPU 推理通过。自检只进行了有限的本地模型探针，不是评测结果。
- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：最终运行 **96 passed, 31 skipped, 10 subtests passed**；用时 0.77s。跳过项包含未配置测试数据库的集成/E2E、未启用实时模型测试及可选 LangGraph 依赖。首次完整运行另报告 3 条已安装 jieba 的弃用 warning；最终回归输出未重复 warning 摘要。
- v0.4.1 安全 loader 测试实测通过：120 题均为 development；测试拦截对 v0.4.1 `questions.jsonl`、`manifest.json`、`holdout.jsonl` 和 `split_lock.json` 的任何读取。
- A–D 命令已启动：`UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development --groups A B C D --run-id rag-abcd-dsn-local-20261216`。在首份来源的 `rag.collections` 插入处退出，错误为 `psycopg.errors.UndefinedTable: relation "rag.collections" does not exist`。只读 catalog 复核为 `rag_schema_present=False`、`rag_tables=[]`；没有成功写入文档，没有开始题目回答，因此 A–D 指标、延迟、token 用量和费用均**未核实**。
- 由于 A–D 在 schema 检查前失败，没有生成运行目录；强模型 D 没有执行，也没有向外部服务发送请求。未触碰 holdout 文件。
- `git diff --check` 通过。执行时曾因 shell 中 `status` 是 zsh 只读变量出现一条提示；配置脚本此前已成功完成，随后核实 `.env` 存在且权限为 `0600`。

## 解锁后的接手步骤

1. 由 ops 在已确认的 `course_rag` 实例审查并应用 `migrations/core/001_initial.sql` 的 RAG core schema；确认既有 `rag_app` 仅获得运行所需的 `rag` schema/table DML 权限。不要将 `migrations/core/002_runtime_role.sql` 原样用于 `course_rag`，其数据库名写死为 `enterprise_rag` 且会创建角色。
2. 若需要强模型对照，将提供方、模型名、endpoint 和密钥放在仓库 `.env.strong`（权限 `0600`），不要放聊天或提交；文件应同时含可用的 DSN 和本地 BGE-M3 embedding 配置。
3. 重跑 6 项环境自检，然后运行：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development --groups A B C D --run-id rag-abcd-dsn-local-20261216
   UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development --groups D --env-file .env.strong --run-id rag-abcd-dsn-strong-20261216
   ```

4. 报告指标只引用两次成功运行目录中的 `report.md`、`metrics.json`、`samples.jsonl` 与 `artifacts.json`；holdout 继续锁定。

适合用户以后亲自做的小改动：抽查安全 loader 的文件访问保护；复核一条 A–D 真实失败案例；按四类拒答标签独立复算 D 组混淆表。

## 个人贡献账本

- **AI 已完成**：安全开发集 loader、可选组与私有 env-file 支持、回归测试、运行环境生成、BGE 下载和自检、pytest、本交接记录。
- **用户已亲自完成**：提供 021 的目标分支、范围、数据隔离与不推送/不合并约束；任务卡说明 ops 已准备 `rag_app` 运行时凭据。本轮没有证据表明用户亲自编写代码或运行评测。
- **计划用户/ops 以后完成**：在 `course_rag` 安装 RAG core schema 并核实最小权限；提供强模型运行配置；在解除阻塞后执行真实 A–D 与强模型 D。
