# 035 Redis 语义缓存与限流

## 行为

`POST /questions` 使用配置的 embedding 生成查询向量，再在 Redis 中对当前知识库命名空间内最多 256 个缓存条目做余弦相似度比较。默认命中阈值为 `0.92`。命中时返回首次生成的 `Answer`，保留原 `answer_id`、citations 和 evidence，并在响应中设置 `cache_hit: true`；未命中继续执行原检索、生成和证据校验流程。缓存按问题向量匹配，因此命中仍会调用 embedding，但会跳过检索和聊天模型调用。

命名空间包含认证作用域、索引 profile、聊天模型版本、校验模式、检索模式、重排器、`k` 和 PostgreSQL 返回的活跃文档版本摘要。成功发布新文档后摘要变化，旧答案立即不可见；旧 Redis 条目最多保留默认 TTL 一小时。命中只考虑当前 collection 中活跃且 ready 的文档版本。缓存容量默认每个命名空间 256 条，采用最近写入优先清理。

问答与 EnterpriseAgent 的 `POST /agent/tasks` 都使用固定窗口限流，默认每个 bearer 身份和来源 IP 各 60 次/60 秒，两个维度都必须未超限。超限返回 HTTP 429 和统一错误体 `{"error":{"code":"rate_limit_exceeded",...},"request_id":"..."}`，并提供 `Retry-After`。IP 以 ASGI 直接连接地址为准；部署在反向代理后应由可信网络层限制来源，当前应用不会信任任意转发头。

Redis 查询或写入不可用时记录 warning 并放行。问答继续原 RAG 流程，限流暂时 fail-open；不会用本地缓存或模拟 Redis 结果伪装命中。Redis 中存完整答案 JSON（可能含业务答案、引用和证据）、查询向量、哈希后的问题键和哈希后的限流身份，不存 bearer 明文。生产环境需将 Redis 限制在可信网络，并按业务数据等级配置认证/TLS 与访问控制。

## 配置

| 环境变量 | 默认值 | 含义 |
| --- | --- | --- |
| `RAG_REDIS_URL` | `redis://127.0.0.1:6379/0` | Redis 连接地址 |
| `RAG_SEMANTIC_CACHE_SIMILARITY` | `0.92` | 余弦命中阈值，范围 0–1 |
| `RAG_SEMANTIC_CACHE_TTL_SECONDS` | `3600` | 缓存 TTL，范围 1–604800 秒 |
| `RAG_SEMANTIC_CACHE_MAX_ENTRIES` | `256` | 每个知识库命名空间最多缓存数 |
| `RAG_RATE_LIMIT_REQUESTS` | `60` | 单个固定窗口的请求数 |
| `RAG_RATE_LIMIT_WINDOW_SECONDS` | `60` | 限流窗口秒数 |

仓库 `compose.yaml` 提供无持久化 Redis 服务；本地启动 Redis 可用 `docker compose up -d redis`，API 容器地址由 compose 设置为 `redis://redis:6379/0`。Redis 重启会丢失缓存与窗口计数，缓存会重新填充，计数窗口从零开始。

## 评测

`scripts/benchmark_redis_semantic_cache.py` 包含 20 组原问题与近义问法，读取当前 `RAG_*` embedding 配置，以真实 embedding 和 Redis 统计近义命中率，以及 Redis cache lookup 命中/空 namespace 未命中的 p50、p95。它报告的是 Redis lookup 延迟，**不代表端到端问答延迟或 RAG 质量**，因为 benchmark 不执行 PostgreSQL 检索和聊天模型生成；缓存中的合成标签只用于确认命中了哪一道题，不评估答案质量。运行命令：

```sh
docker compose up -d redis
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/benchmark_redis_semantic_cache.py \
  --output docs/evaluation_runs/035-redis-cache/metrics.json
```

本次执行环境的 Docker daemon socket 不存在；`docker info` 无法连接，`docker desktop start` 又因沙盒不能写入 Docker Desktop 日志目录而失败。因此未启动真实 Redis，脚本没有实测输出，命中率和延迟数字均为**未核实**。没有使用 fakeredis 或合成向量生成性能结果。运行脚本仍需要可用的模型 provider 配置和 Redis；使用 Ollama 时，还需要本地 embedding 模型与配置 digest 一致。

## 验证与限制

- 单元测试覆盖缓存相似度、citation 原样保留、知识库/租户隔离、固定窗口、429 错误体和 Redis 断开时 fail-open。
- PostgreSQL 知识库版本摘要每次缓存型问答都会扫描当前活跃 ready 文档版本，工作量随 collection 文档数增加。若后续成为瓶颈，可在发布事务里维护 collection epoch，但需要迁移和并发验证。
- 固定窗口边界处可能出现相邻窗口突发；Redis 整体不可用时限流放行。这是本阶段的可用性取舍，生产部署应通过 Redis 可用性和网络隔离控制风险。
- 测试没有对真实 Redis 或 Postgres 活跃版本查询做集成验证；相应运行指标未核实。
