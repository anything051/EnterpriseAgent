# 025 FastAPI 接口与一键演示交接

日期：2026-12-17。任务分支：`sol/fastapi-demo`。当前改动尚未提交，由 runner 后续接手。没有推送或合并。

## 实际实现

- CourseRAG 已有的 FastAPI 入口保留在 [`api.py`](../../src/enterprise_rag/apps/course_rag/api.py)：`create_course_app` 注册课程问答、来源读取和 PDF 高亮路由，问答响应沿用 `Answer` 契约，包含 `answer_status`、`refusal_reason`、`citations`、`evidence`、`retrieval` 与可选 `verification`。
- 新增 [`demo_course_rag.py`](../../scripts/demo_course_rag.py)：从 `~/agent-work/.rag-dsn` 保密读取连接串，预检 PostgreSQL 角色/数据库/版本/pgvector/schema、Ollama Chat 和 Embedding，再启动本地 Uvicorn、上传示例 PDF、发送有依据问题和无依据问题、按 evidence locator 回读来源。预检失败时不会启动 API，也不使用 mock 代替外部依赖。
- README 增加一键演示命令、预检范围和本地令牌说明；新增 `tests/unit/test_course_demo_api.py` 覆盖 CourseRAG 问答字段、授权、引用证据、来源回读和显式拒答字段。
- 未完成：当前真实数据库缺少 `course_rag.courses` 与 `course_rag.materials`，因此未启动真实 FastAPI 演示；没有执行数据库迁移。

## 入口与调用链

- 一键演示：`COURSE_RAG_TOKEN=<本地随机令牌> UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py`
- 只预检：`COURSE_RAG_TOKEN=<本地随机令牌> UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py --preflight-only`
- 入口执行清单 `_read_dsn` → `run_preflight` → PostgreSQL/Ollama 只读探针 → `run_demo` → Uvicorn `create_course_app` → 新建课程/章节/材料 → PDF 修订上传 → `POST /courses/{course_id}/questions` → `GET /courses/{course_id}/sources/{document_id}/{version_id}/{unit_id}`。服务结束时脚本终止其子进程。
- 示例回答输出实际 `answer_status` 和 `refusal_reason`；有答案时使用响应里的 `source_id`、`locator` 读取原文，并打印对应字符切片。无依据问题必须返回 `insufficient_evidence` 与非空拒答原因才算通过。

## 技术决策

- FastAPI 路由与答案契约已存在且已有课程业务逻辑；本任务补充一键演示和接口契约验证，没有另建重复 API。此决定由 AI 根据仓内现状作出。
- 预检严格要求 Ollama `qwen3.5:9b` 和 `bge-m3:latest`，验证生成响应与 1024 维有限值向量。演示显式使用向量检索，避免把可选 BGE reranker 文件列为本任务强制依赖；策略由 AI 选择。
- PostgreSQL 缺少课程目录表时停止，不自动应用迁移，因为任务验收要求预检后再运行服务，运行身份为 `rag_app`。此限制是 AI 的安全工程判断；没有请求用户确认。
- DSN 只从卡面指定的 `~/agent-work/.rag-dsn` 读取到进程内存，不写仓库、不输出、不放入命令参数。脚本将 Uvicorn 访问日志关闭；启动失败时只显示经 DSN/token 脱敏的末尾诊断行，预检错误只打印异常类型。

## 运行与测试证据

- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_course_demo_api.py`：`1 passed, 3 warnings`。
- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：最终实跑 `97 passed, 31 skipped, 10 subtests passed in 0.67s`。跳过项主要需要 `RAG_TEST_DATABASE_URL`、live 模型开关或可选 LangGraph 依赖；本次没有把跳过项算作通过。
- `COURSE_RAG_TOKEN=course-demo-fixture-token-0123456789 UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py --preflight-only` 实跑结果：DSN 文件、`rag_app`、数据库 `course_rag`、PostgreSQL 17、pgvector、`rag.collections`、`qwen3.5:9b` 生成探针、`bge-m3:latest` digest 与 1024 维 Embedding 均 PASS；课程目录表检查 FAIL（`courses` / `materials` missing）。完整清单 `NOT READY`，未启动 FastAPI。Chat 探针第二次预检在 30 秒上限内通过。
- 运行环境为 macOS arm64，uv 使用 CPython 3.11.15；uv 缓存通过 `UV_CACHE_DIR=/tmp/uv-cache` 放置在临时目录。
- `git diff --check`：通过。未执行真实课程问答、真实拒答或端到端来源回读；这些结果均未核实。

## 问题与风险

- 需要数据库维护方在正确的 `course_rag` 上应用/授权 `migrations/course_rag/004_catalog.sql` 后，重新运行完整预检和一键演示。本任务未触及数据库写操作。
- 一键演示需要 `COURSE_RAG_TOKEN` 环境变量；当前演示每次会在已有数据库中创建新课程、材料并发布样例 PDF。大量重复演示会留下多条演示数据。
- 大模型回答和拒答仍有真实模型波动；脚本会在预期回答/拒答状态不满足时以非零退出，当前真实模型端到端结果未核实。
- 新增运行脚本没有向外部服务发送云端请求；只调用卡面要求的本地 Ollama 和 PostgreSQL。

## 后续接手与个人贡献账本

1. 应用或确认目录迁移后，运行 `--preflight-only`；若全绿，再运行一键演示并保存实际控制台输出。
2. 用户之后可亲自改一个演示问题并核对 `evidence[].locator` 的来源切片；可再调整演示监听端口；也可新增一个无依据问题并观察拒答原因。

- **AI 已完成**：新增本地预检与一键演示脚本、FastAPI 问答/来源/拒答接口契约测试、README 使用说明和本 handoff。证据见上方关联文件与实际 pytest/预检输出。
- **用户已亲自完成**：本轮没有记录。
- **计划用户以后完成**：目录迁移完成后的真实一键演示复核，以及上述 1–3 个小改动。
