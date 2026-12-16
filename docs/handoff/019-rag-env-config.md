# 019 RAG 运行配置交接

## 本阶段实现

- 增加 `.env.example`，记录 `Settings` 必填项、Ollama Chat/Embedding 选择、1024 维配置及重排路径。
- 增加 `scripts/create_local_env.py`：从本机 Ollama 读取已安装模型与 Embedding digest，生成本地 `.env` 和随机集合令牌；拒绝覆盖既有文件，权限设为 `0600`。该文件被 `.gitignore` 的 `.env` 规则忽略。
- 增加 `scripts/check_rag_env.py`：只读检查 `course_rag` 数据库连通与 vector 扩展、Ollama 两模型和 digest、1024 维 Embedding 探针、BGE 文件哈希及一次 CPU 重排。
- 模型目录为当前 worktree 的 `/Users/anything/agent-work/wt-019-rag-env-config-fix/.rag-models/bge/`，符合运行时路径并由 `.gitignore` 忽略。重排文件来自 `Xenova/bge-reranker-base` 固定修订 `280bcc27a84e0b898c251e06fddb25171bd9b101`，不是可直接读取的 BAAI 原始模型权重。
- 关联 commit：待 runner 提交。

## 配置与入口

`src/enterprise_rag/config.py` 的 `Settings` 读取 `.env` 与 `RAG_` 环境变量。数据库 URL、集合令牌、Chat/Embedding 型号与 Embedding 修订/维度为必填；通用 Ollama 地址默认 `http://127.0.0.1:11434`，provider 默认 OpenAI，检索默认 hybrid，校验默认 gate，重排目录默认未设置。Ollama Embedding 修订必须匹配 `/api/tags` 的实际 digest。

生成私有配置：

```bash
RAG_DATABASE_URL='postgresql://<least-privilege-user>@127.0.0.1:5432/course_rag' uv run python scripts/create_local_env.py
```

命令从 `RAG_DATABASE_URL` 读取连接串，不会打印数据库 URL 或生成的集合令牌；不设置该变量时，交互运行会以不回显方式询问。脚本默认配置 `qwen3.5:9b` 与 `bge-m3:latest`，后者满足任务要求的 1024 维探针。

运行完整自检：

```bash
uv sync --extra rerank
uv run --extra rerank python scripts/check_rag_env.py
```

调用链：`Settings` → psycopg 只读查询当前库与 `pg_extension` → Ollama `/api/tags`、`/api/show`、`/api/generate`、`/api/embed` → `OnnxReranker.score()` 校验固定哈希并进行一次 CPU 推理。只有 6 项检查全绿才打印“可重排 A-D 实跑”。该提示仅代表环境就绪，不代表 A-D 已经执行。

## 技术决策

- 任务卡要求 1024 维 Embedding；README 既有 `nomic-embed-text` 示例为 768 维，故模板采用代码已有 Ollama 服务器上实际存在的 `bge-m3:latest` 作为 1024 维配置，运行时以真实探针验证。此型号选择由 AI 根据任务约束提出，尚不代表用户确认模型效果。
- 运行时实现要求 tokenizer JSON 与 Xenova ONNX INT8 文件，并校验固定 SHA-256。下载此兼容导出而非 BAAI 原始 PyTorch 文件，依据为 `src/enterprise_rag/adapters/reranker.py` 和 README 的实际加载路径。
- `.env` 仅能由生成脚本在本仓库内创建，`.rag-models/bge/` 也留在本仓库的忽略目录中；两者均不入库。

## 运行与测试证据

- 当前工作分支：`sol/rag-env-config`；初始工作区干净。
- `scripts/create_local_env.py` 已成功生成当前 worktree 下被忽略的 `.env`，文件权限实测为 `0600`；collection token 由本机随机生成且未打印。`git check-ignore` 确认 `.env` 与 `.rag-models/` 均忽略。
- Ollama `127.0.0.1:11434/api/tags` 实测 HTTP 200，返回 `bge-m3:latest`、`qwen3.5:9b` 等模型名；自检中两模型可用且 embedding digest 匹配。
- Chat 冒烟调用实测返回 HTTP 200 与 `OK`。首次不关闭 Qwen thinking 的 8-token 探针返回空 `response`（8 个输出 token 用于 thinking）；检查脚本现将 Ollama `think` 设为 false 后验证实际生成。
- 自检实测 embedding 探针返回 1024 维；BGE 文件哈希匹配，`OnnxReranker.score()` 在 CPU 返回有效分数。
- `pg_isready -h 127.0.0.1 -p 5432` 实测接受连接。只读查询 `course_rag` 得到 vector 扩展不存在；任务卡提到 ops 已在 `postgres/course_rag` 建扩展，但此连接目标上的结果为阴性，未尝试创建扩展。目标主机/实例是否相同待核实。
- `docker ps` 无法连接本机 Docker daemon，因此不能以 Compose 启动服务替代验证。
- HuggingFace 固定修订下载成功：`tokenizer.json` 为 16.3 MiB，SHA-256 `48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c`；`model_int8.onnx` 为 265 MiB，SHA-256 `2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3`。均位于 `.rag-models/bge/` 并被 git 忽略。
- 系统 Python 为 3.13.13；uv 自动选择 CPython 3.11.15。`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q` 结果：95 passed、31 skipped、10 subtests passed，3.86 秒。跳过项包括缺失的 LangGraph 可选依赖、未设置隔离测试数据库的集成/E2E 项，以及未启用的实时模型测试。
- `UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python scripts/check_rag_env.py` 实测 5/6 项通过，失败项只有 pgvector 扩展：`vector extension is absent`。脚本因此输出 `NOT READY: 5/6 readiness checks passed`，没有报告“可重排 A-D 实跑”。
- uv 首次尝试使用默认缓存目录时被沙盒拒绝访问 `~/.cache/uv`；设置 `UV_CACHE_DIR=/tmp/uv-cache` 后，环境创建、依赖安装及上述验证成功。
- 未访问 `data/` 或锁定评测集，未运行 A-D。

## 风险与待验证

- DB 当前连接可用，但 `course_rag` 查询显示未安装 `vector` 扩展，当前未达到就绪条件。执行环境连接到的实例是否为任务卡所指的 `postgres` 实例仍未核实。
- BGE 文件下载到仓库忽略目录，不会随 git 提交；实际哈希和 ONNX CPU 推理均已核实。
- BGE 导出仓库的模型卡未单列许可；项目已有 `docs/open_source_references.md` 记录上游来源与该限制。使用者仍应遵守对应模型与导出文件许可。
- 全部检查成功前，不得报告可重排 A-D 实跑。

## 后续接手与贡献账本

接手顺序：查看 `.env.example` 与 `config.py` → 运行本地生成脚本 → 按自检输出修复数据库/模型缺件 → 只在自检全绿后按既定数据隔离流程启动 A-D。

- AI 已完成：配置审计、模板与两份脚本实现，以及本交接记录；以本卡分支 diff 为证。
- 用户已亲自完成：本阶段未记录用户亲自实现的代码或实验。
- 计划用户以后完成：复核 Chat/Embedding 型号选择；修复并确认目标 `course_rag` 上的 vector 扩展；在自检全绿后独立复跑 A-D 并核验报告。
