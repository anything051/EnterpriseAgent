# 042 / 035 真实 Redis 评测交接

## 阶段状态

- 已完成：在 `sol/redis-cache-ratelimit` 上使用 Docker 真实 `redis:7.4.2-alpine`，扩展 Redis 语义缓存评测脚本，加入精确命中、空命名空间未命中延迟和固定窗口限流触发、TTL、窗口恢复记录。
- 已完成：归档 [`docs/evaluation_runs/042-035-redis-real/metrics.json`](../evaluation_runs/042-035-redis-real/metrics.json) 与 [`report.md`](../evaluation_runs/042-035-redis-real/report.md)。
- 关联提交：待 runner 按 agent-bridge 规则自动提交；本地不能推送。
- 合并状态：按本轮用户红线未执行 `git merge main`，也未推送。任务卡中的合并要求与用户本轮“禁止合并 main”冲突，以用户红线为准；本卡只保留当前任务分支的 Redis 评测变更。

## 入口与调用链

1. `docker compose up -d redis` 启动 Redis，compose 将 `127.0.0.1:6379` 映射到容器。
2. [`scripts/benchmark_redis_semantic_cache.py`](../../scripts/benchmark_redis_semantic_cache.py) 从 `Settings` 读取 embedding/Redis 配置。
3. `create_models` 调用本机 Ollama `bge-m3:latest` 生成 20 组原问题和近义问法向量。
4. `SemanticAnswerCache.store/lookup` 在真实 Redis sorted set 和 TTL key 上执行；精确原问题 lookup 用于命中延迟，空 knowledge namespace 用于未命中延迟，近义向量用于命中率。
5. `FixedWindowRateLimiter.check` 通过 Redis Lua `INCR + EXPIRE + TTL` 记录连续 4 次请求，再等待 TTL 验证窗口恢复。

## 实测证据

- Redis：`redis_version=7.4.2`，容器 healthcheck `healthy`，`PING=PONG`。
- 样本量：20 组；精确命中 `20/20`；近义命中 `0/20`，命中率 `0.0`。
- 精确命中 Redis lookup：P50/P95 `6.332/12.581 ms`。
- 空命名空间未命中 Redis lookup：P50/P95 `0.310/0.723 ms`。
- 近义 lookup 尝试：P50/P95 `5.527/10.096 ms`。
- 限流：配置 `3 requests / 2 seconds`；`3 allowed + 1 blocked`，blocked TTL `3s`；等待 `3.2s` 后恢复允许，remaining `2`。
- 全量测试：`UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run pytest -q` → `104 passed, 31 skipped, 10 subtests passed in 5.42s`。跳过项是缺少 LangGraph、测试数据库或显式 live-model 开关。

## 技术决策

- 延迟分为精确命中和空命名空间未命中，避免近义问法全部未命中时把尝试延迟误写成命中延迟。该调整由 AI 提议并在脚本中实现。
- 限流评测使用短窗口 `2s` 以便一次运行内验证恢复；Redis 脚本实际 TTL 为窗口加一秒，因此记录实测 `3s`。该配置只用于可重复评测，不改变生产默认配置。
- 使用唯一 run id 作为 Redis scope/identity，没有执行 `FLUSHDB`，避免干扰共享 Redis。Redis 服务为无持久化 compose 配置。

## 风险与未核实项

- 当前 0/20 近义命中是阴性实测结果，未调参续命；相似度阈值、样本覆盖和端到端收益仍未验证。
- 本次只验证真实 Redis 和本地 Ollama embedding；PostgreSQL 版本摘要、HTTP API 端到端、并发压测和故障 fail-open 未在本卡重新验证。
- 本轮按用户红线未合并 `main`；因此 main 上其他任务的后续代码未纳入本卡验证。

## 后续接手与贡献账本

- 考后阅读顺序：`scripts/benchmark_redis_semantic_cache.py` → `src/enterprise_rag/adapters/redis_features.py` → `docs/evaluation_runs/042-035-redis-real/metrics.json` → `docs/enterprise/035-redis-cache.md`。
- 适合用户亲自完成的小改动：改变相似度阈值并重复锁定样本；把限流配置改为生产默认并比较 TTL；增加一组真实 API 端到端缓存命中验证。
- AI 已完成：脚本修改、真实 Redis/Ollama 运行、结果归档和测试，证据见本文件与 `metrics.json`。
- 用户已亲自完成：本卡没有记录用户独立代码或实验贡献。
- 计划用户以后完成：复核 0/20 语义命中原因、选择阈值和样本集并实际验证。
