# 035 Redis 语义缓存与限流交接

## 阶段状态

- 已实现：`POST /questions` 语义答案缓存与 `cache_hit` 响应字段；缓存按租户、索引/生成配置及活跃知识库版本隔离；新版本发布后旧 namespace 失效；`/questions` 与 `/agent/tasks` 固定窗口限流；Redis 断开时日志告警并 fail-open。
- 已实现：新增 Redis compose service、Redis 配置、20 组近义问题评测脚本与本文档。
- 待验证：真实 Redis + 实际 embedding 的 20 题命中率和 lookup 延迟；真实 Postgres 下的版本摘要查询；真实端到端模型调用收益。
- Commit：待 runner 对任务分支自动提交；本地未提交，未推送。

## 入口与数据流

1. compose 启动 Redis：`docker compose up -d redis`；生产 API 容器通过 `RAG_REDIS_URL=redis://redis:6379/0` 连接。
2. `src/enterprise_rag/api/main.py:create_app` 初始化 Redis client、`SemanticAnswerCache` 和 `FixedWindowRateLimiter`。
3. 问答请求先认证 collection，再调用 `enforce_request_limit`，计数维度为 bearer 身份摘要和来源 IP；超限返回统一 429 错误。
4. `RAGService.ask` 通过 `PostgresStore.cache_version` 读取该 collection 活跃 ready 文档版本摘要，再用 embedding 向量查询 Redis。命中返回原 `Answer` 并置 `cache_hit=true`；未命中复用已生成向量进入 `Retriever.retrieve`，回答完成后写缓存。
5. EnterpriseAgent 的 `/agent/tasks` 在 workflow 前复用同一个 limiter。Redis 操作失败时返回路径继续执行，并记录 warning。

## 技术选择

- 缓存用 Redis sorted set 保存有限条目索引，答案条目有 TTL；向量相似度在应用侧对最多 256 个向量做点积比较。选择理由：沿用现有 embedding 服务，不要求 Redis Stack 向量模块。代价是每次命中需先生成 embedding，索引查找随配置上限线性增长。AI 提议，待用户在实测后复核阈值与容量。
- 缓存 namespace 通过活跃 ready 文档 version ID 摘要派生，不在 ingest 时做跨系统删除；新版本切 namespace，旧条目等 TTL 回收。避免 Redis 失效操作与 PostgreSQL 发布事务耦合。AI 提议。
- 限流用 Redis Lua 原子递增固定窗口计数；同时按认证 bearer 摘要和连接来源 IP 计数。AI 提议。
- Redis 故障采用 fail-open，避免缓存/限流服务故障带停问答。服务过载期间限流保护会降级；该取舍由任务卡的 Redis 不可用直通要求驱动。

## 运行与测试证据

- 项目 Python：`uv` 自动选用 CPython 3.11.15；系统默认 Python 3.13.13 不符合项目 `<3.12` 约束。
- `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_redis_features.py`：`7 passed`。
- 任务卡命令 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：`104 passed, 31 skipped, 10 subtests passed`。跳过原因包括缺少 `RAG_TEST_DATABASE_URL`、未启用 live 模型以及未安装可选 LangGraph 依赖。
- `uv lock`：成功，锁文件新增 `redis==6.4.0` 和其依赖。
- `docker info`：失败，Docker API socket `/Users/anything/.docker/run/docker.sock` 不存在。
- `docker desktop start`：失败，沙盒拒绝写入 Docker Desktop 外部日志目录。没有真实 Redis benchmark 输出；命中率与延迟均未核实。
- Benchmark 命令见 [docs/enterprise/035-redis-cache.md](../enterprise/035-redis-cache.md)。脚本实测需要 `.env` 中有效模型配置和可用 Redis；输出归档到 `docs/evaluation_runs/035-redis-cache/metrics.json`。

## 风险与待办

- Postgres 版本摘要每次读取 collection 当前活跃 ready 的文档版本，文档很多时成本上升；无真实数据库集成验证。
- Redis 失效时限流 fail-open；固定窗口边界可产生相邻窗口突发。
- Redis 重启会重置计数器并清空缓存。本配置是易失缓存，不启用 Redis 持久化。
- 真实 Redis 性能和端到端模型收益未验证；不得将评测脚本中的样例答案当作问答质量结果。

## 后续接手与贡献账本

- 考后按顺序查看 `api/main.py` → `core/service.py` / `core/retrieval.py` → `adapters/redis_features.py` / `adapters/postgres.py` → benchmark 输出与本文档。
- 可亲自完成的小改动：用 real Redis 收集 20 组结果并解释命中率；测量较大 collection 下 `cache_version` 查询开销；调整 similarity threshold 并比较错误命中与缓存率。
- AI 已完成：实现、测试、评测脚本和文档；证据为本分支 diff 与本节测试日志。
- 用户已亲自完成：本卡未记录用户独立代码或实验贡献。
- 计划用户以后完成：运行真实 Redis benchmark、评审阈值与容量并更新结果。
