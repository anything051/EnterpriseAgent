# 042 / 035 真实 Redis 评测

## 环境与范围

- Redis：Docker `redis:7.4.2-alpine`，容器 healthcheck 通过，`redis_version=7.4.2`，`PING` 返回 `PONG`。
- Python：`3.11.15`，由 `uv` 选择；embedding 使用本机 Ollama `bge-m3:latest`，维度 1024，模型 digest 记录在 `metrics.json`。
- 样本：20 组固定中文问题与近义问法；语义缓存阈值 `0.92`，缓存上限 256 条，TTL 3600 秒。
- 延迟范围：只测 Redis cache lookup，不包含 embedding、检索、生成或端到端问答。
- 原始结果：[`metrics.json`](metrics.json)。

## 结果

语义近义命中为 `0/20`，命中率 `0.0`。20 次原问题精确 lookup 均命中，用于实际命中延迟测量：P50/P95 为 `6.332/12.581 ms`。空命名空间未命中延迟 P50/P95 为 `0.310/0.723 ms`。近义问法 lookup 尝试本身的 P50/P95 为 `5.527/10.096 ms`；本次阈值下它们没有形成语义命中，阴性结果按实记录。

限流使用真实 Redis Lua 固定窗口，配置为每个 identity `3` 次、窗口 `2` 秒。连续 4 次请求得到 `3` 次允许、`1` 次拒绝；拒绝返回的 Redis TTL 为 `3` 秒（实现设置为窗口加 1），等待 `3.2` 秒后下一次请求恢复允许，剩余次数为 `2`。

## 复现

本次 Redis 由 compose 启动。若需重新启动，compose 的数据库变量仅使用本地未使用占位值：

```sh
RAG_DB_APP_PASSWORD=compose-unused RAG_DB_OWNER_PASSWORD=compose-unused \
  docker compose up -d redis
```

评测命令需提供本机 Ollama 和 Redis 配置；本次使用的环境变量值未写入仓库：

```sh
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run python \
  scripts/benchmark_redis_semantic_cache.py \
  --output docs/evaluation_runs/042-035-redis-real/metrics.json
```

没有使用 fakeredis、模拟向量或合成性能结果。

## 限制

本评测只验证真实 Redis 服务、缓存数据结构和限流 Lua 脚本在该环境下可运行。20 组近义问法在 `0.92` 阈值下命中率为零，不能推断整体问答质量；阈值调整应另行锁定样本并记录误命中/漏命中。PostgreSQL 版本摘要、真实 HTTP API 端到端路径和生产并发负载未在本次评测中验证。
