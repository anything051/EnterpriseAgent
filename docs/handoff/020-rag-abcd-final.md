# 020 RAG 环境自检与 A–D 实跑交接

## 阶段状态

- **完成**：核对任务分支和工作区；运行项目 pytest；只读确认本机数据库可连、`course_rag` 存在 pgvector；运行配置生成器和环境自检入口并记录阻塞。
- **未完成**：环境 6/6 自检、development 全量重嵌、A–D 四组与强模型 D 对照、拒答四类混淆表。
- **停止原因**：本机 `course_rag` 唯一可登录角色为超级用户 `anything`，没有已配置的最小权限应用连接。`scripts/create_local_env.py` 明确要求最小权限 DSN；未用超级用户凭据生成 `.env`，也未向数据库写入数据。故未满足 6/6 前置条件，依任务卡停止。
- **分支 / 基点**：`sol/rag-abcd-final`，初始 HEAD `bc3e746`（019 配置交付），该提交是 `sol/rag-env-config` 的祖先。未合并、未推送。

## 入口和调用链

- `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/create_local_env.py` 从本机 Ollama 模型元数据和 `RAG_DATABASE_URL` 生成忽略的 `.env`。本次在 DSN 检查处退出，没有创建文件。
- `UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/check_rag_env.py` 读取 `Settings`，再依次检查 PostgreSQL/pgvector、Ollama chat、embedding digest、1024 维向量探针及 BGE ONNX 重排。本次配置验证失败，未进入六项检查。
- 原 A–D runner 会先向专用 scope 导入资料，再检索、生成和审阅。此轮未调用 runner，也未打开 development JSONL；只检查该精确文件路径是否存在。未触碰 holdout。

## 决策与边界

- 任务卡要求 6/6 全绿后才重嵌和运行。缺少最小权限 DSN 已足以阻止生成有效配置，因此停止于准备阶段，没有下载模型大文件或访问题目内容。
- 数据库连通与 pgvector 结果只证明本机当前 `course_rag` 可访问、扩展存在，不代表可用的运行时权限。只读角色清单显示唯一 LOGIN 角色具有超级用户属性。
- 强模型环境文件只核对了变量名（`STRONG_MODEL_API_KEY`、`STRONG_MODEL_BASE_URL`、`STRONG_MODEL_NAME`），未读取变量值或加载到进程；没有产生强模型请求或日志。

## 运行与测试证据

- `uv --version`：`uv 0.11.10`。首次查找解释器因默认缓存路径权限被拒绝；设置 `UV_CACHE_DIR=/tmp/uv-cache` 后 uv 使用 CPython 3.11.15。
- `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/create_local_env.py`：退出码 2，输出 `RAG_DATABASE_URL is unset; export it or run this script interactively.`；随后确认 `.env` 仍不存在。
- `pg_isready -h 127.0.0.1 -p 5432`：`127.0.0.1:5432 - accepting connections`。只读 SQL 查询结果：`course_rag|anything|t`（数据库、当前角色、pgvector 是否安装）；`pg_roles` 查询确认唯一 LOGIN 角色 `anything` 为 superuser。未修改数据库。
- `UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/check_rag_env.py`：退出码 1，输出 `[FAIL] configuration: ValidationError; .env/settings are invalid or incomplete`。因此没有 6/6 结果，服务探针未运行。
- `.rag-models/bge/` 在运行前不存在；development 文件精确路径存在，但未读取。未执行重嵌、A–D、强模型 D、拒答分类或混淆表。
- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：**95 passed, 31 skipped, 3 warnings, 10 subtests passed in 4.23s**。跳过项包括 LangGraph 可选依赖、未配置测试数据库的集成/E2E 和未启用的实时模型测试；不构成模型评测证据。3 条 warning 来自已安装 jieba 的无效转义弃用警告。

## 后续接手与贡献账本

1. 由环境负责人提供或配置 `course_rag` 的最小权限运行时 LOGIN 凭据；不要复用超级用户。
2. 在本 worktree 运行配置生成器与 `uv run --extra rerank python scripts/check_rag_env.py`，只有六项全绿才准备 BGE 文件并继续。
3. 仅使用 development 输入运行重嵌及 A–D；逐题输出、强模型对照和四类混淆统计均归档后再报告实测数字。

- **AI 已完成**：本卡的环境/权限预检、pytest 与此交接记录。
- **用户已亲自完成**：提供本卡范围、分支和 holdout 约束；没有记录用户亲自实现代码或运行实验。
- **计划用户以后完成**：复核最小权限配置及实测报告；若继续接手，可亲自抽查一类拒答混淆计数并从真实轨迹复核一个失败案例。
