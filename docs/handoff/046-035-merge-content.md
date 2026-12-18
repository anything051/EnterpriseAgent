# 046：035/042 与 main 内容级整合

日期：2026-12-19（Asia/Shanghai）
分支：`sol/redis-cache-ratelimit`
整合前 HEAD：`1425c1c30573910257d37c7c4c3475ec3157817e`
任务基线：`5fde401`
本地 `origin/main`：`02f04e0052742444257b585b062c3f0ff02585b2`

## 本阶段实际实现

- 未执行 fetch、merge、rebase、提交、推送或合并进 main。工作区留给 runner 自动暂存、提交和推送任务分支。
- 从本地 `origin/main` 相对任务基线的变更中，导出 171 条非重叠路径；逐路径核对均与 `origin/main` 内容一致。基线差异中 9 条重叠路径按下文合并。
- 导出的 171 个文件均小于 1 MB。保留 main 的 037 认证/RBAC、会话/SSE、tool-calling、multi-agent、tiered-memory、MCP、observability、配置和评测记录等内容。
- 本地 `origin/main` 已含 `src/enterprise_rag/apps/course_rag/auth.py`、RBAC 测试和 045 交接，因此基线满足任务卡前置条件。

## 重叠路径与处理

1. `compose.yaml`：保留 035 的 Redis 服务、API Redis 连接配置，同时加入 main 的 `007_user_sessions.sql` 初始化迁移。
2. `pyproject.toml`、`uv.lock`：保留 Redis 6.4.0，并合入 main 的 SQLGlot 30.41.0；用 `uv lock --offline` 生成含两项依赖的锁文件。
3. `src/enterprise_rag/config.py`：保留 Redis URL、语义缓存和限流配置，加入 main 的 `trace_dir` 配置。语义相似度默认值保持 0.92。
4. `src/enterprise_rag/core/citations.py`：Answer 同时携带 main 的 `trace_id` 和 035 的 `cache_hit` 字段。
5. `src/enterprise_rag/core/retrieval.py`：保留 main 的检索阶段耗时记录，并支持传入已计算 query vector，供缓存查询后复用。
6. `src/enterprise_rag/core/service.py`：保留 main 的查询 trace、阶段耗时与 token 记录；合入按租户/集合、活跃知识库版本、索引配置、聊天版本、检索模式、k 和 reranker 隔离的语义缓存。缓存命中保留原 citations、置 `cache_hit`，并使用当前请求 trace ID；Redis lookup/store 报错时继续直接检索。新增回归覆盖缓存命中时 trace ID 与 citations。
7. `src/enterprise_rag/api/main.py`：保留 Redis 客户端、限流和故障 fail-open；合入 trace store、trace 查询端点、请求/响应 trace ID、403 错误码及 shutdown hooks。轻量测试服务仍使用原有位置参数调用。
8. `src/enterprise_rag/apps/enterprise_agent/api.py`：保留 main 的 memory/tool-calling/API 路由，并在 `/agent/tasks` 和 `/agent/tool-query` 加入 035 的 Redis 限流与 fail-open。

## 入口和调用链

- API 创建入口为 `enterprise_rag.api.main:create_app`：创建 Redis cache/rate limiter 和 `FileTraceStore`，注册限流与 trace 路由；问答经 `RAGService.ask` 完成缓存检查、检索、生成和 trace 记录。
- EnterpriseAgent 入口为 `enterprise_rag.apps.enterprise_agent.api:create_enterprise_app`：`/agent/tasks` 与启用的 `/agent/tool-query` 共用 Redis 限流；原有 memory、session 和工具调用路由保留。
- 开发环境由 `compose.yaml` 提供 Redis；评测脚本为 `scripts/benchmark_redis_semantic_cache.py`。

## 技术决策

- 按任务卡使用内容级导出和重叠文件逐处叠加，未操作 Git 历史以生成 merge commit。此实现由 AI 按任务卡执行。
- 查询缓存命中沿用已缓存答案及引用，但 trace ID 使用当前请求值，避免返回旧请求的 trace 标识。缓存故障继续 fail-open。
- 阈值不变；042 已记录的近义命中阴性结果不做调参。

## 运行与测试

- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：**162 passed, 35 skipped, 10 subtests passed**。跳过项来自未安装的可选 `langgraph`/`streamlit`、未配置测试数据库和未启用 live model；未出现失败。
- 首次全量测试有 2 项失败：轻量限流测试服务不接受 `trace_id` 关键字参数。调整为仅对真实 `RAGService` 传入 trace ID 后重跑，全量通过。
- `UV_CACHE_DIR=/tmp/uv-cache uv lock --check --offline`：通过，解析 103 个包。
- `python3 -m compileall -q src tests`、`git diff --check`：通过。
- `RAG_REDIS_PORT=16379 RAG_DB_APP_PASSWORD=compose-unused RAG_DB_OWNER_PASSWORD=compose-unused docker compose config -q`：通过。
- 真实 Redis 复跑使用 Docker Redis 7.4.2 与本机 Ollama `bge-m3:latest`（1024 维），结果归档于 [`metrics.json`](../evaluation_runs/046-035-merge-content/metrics.json)：20 组中精确命中 20/20，近义命中 0/20；精确命中 lookup P50/P95 为 6.201/13.537 ms，空命名空间 miss 为 0.285/0.769 ms，语义 lookup 尝试为 5.135/10.281 ms。限流为 3 次允许、1 次拒绝，等待 3.2 秒后恢复允许。计时只包含 Redis lookup，不代表端到端问答延迟。
- 评测结束已停止并移除本任务启动的 Redis 容器及其网络。未使用数据库、假 Redis 或模拟 embedding；评测使用临时本地配置，未将凭据写入仓库。

## 问题与风险

- 35 个跳过项意味着可选 Agent/Streamlit 依赖、测试数据库路径和模型驱动的 live/E2E 路径仍未验证。
- 真实 Redis/embedding 评测重现 0/20 近义命中；这仍是已归档的阴性结果。缓存 lookup 指标不覆盖 embedding、检索、生成或 API 端到端时延。
- 本阶段未创建本地提交；origin/main 整合内容及本分支变更仍待 review。

## 后续接手

1. Review 当前 diff 与本 handoff，runner 生成提交后核对单亲提交内容。
2. 在配置测试数据库和可选依赖后复跑跳过的 DB/E2E 项目；如要研究近义命中，应单独设计实验并归档结果，不在本卡内调阈值。
3. 由用户审阅交付后决定是否另行批准合并 main；本任务没有合并授权。

## 个人贡献账本

- **AI 已完成**：内容级应用本地 `origin/main`、9 处重叠整合、缓存命中 trace 回归测试、全量 pytest、锁文件/编译/Compose 检查及真实 Redis 复评；证据见本文件、`metrics.json` 和工作区 diff。
- **用户已亲自完成**：本阶段未记录用户亲自编写代码或执行测试。
- **计划用户以后完成**：review diff 和 handoff；在用户显式批准后再考虑合并 main；配置测试数据库后复核被跳过的场景。
