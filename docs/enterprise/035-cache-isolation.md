# 035 语义缓存服务层隔离验证（EA-006 / EA-006F）

> 分支：`sol/ea-006f-cache-isolation-fixes`
> 基准：`6fa0dbacd64233c1ce71863aea3ff51d9b2c7d84`（EA-006 候选，终审退修）
> 日期：2026-12-24
> 范围：仅改 `tests/unit/test_cache_isolation.py` 与本文件；未修改运行时代码、阈值、评分、数据、依赖或部署配置。
> 贡献归属：本轮测试与文档由 AI 按任务卡完成；用户仅确认任务范围与约束，尚未亲自执行或复核。

## 1. 验证目标与方法

本任务验证 EnterpriseAgent 语义缓存在**服务层与缓存联动**时的命名空间隔离：同一作用域、同一配置命中正对照成立；任一作用域/配置因素单独变化后，不复用旧答案、引用与证据，且新答案正文来自变化后的作用域与本次检索证据；同时用反义/同义金标刻画相似度阈值导致的误命中与漏命中，并验证相似度阈值两侧与恰在边界的行为。

方法全部使用进程内合成替身，不连接真实 Redis、模型或 HTTP：

- `MemoryRedis`：内存字典实现的 Redis 子集（`set/delete/zadd/zrange/mget/zrem/zremrangebyrank/zcard/expire`），替代真实 Redis。
- `SemanticAnswerCache`：使用仓库真实实现，阈值默认 `0.92`，直接验证相似度比较与命名空间前缀。
- `RAGService`：使用仓库真实实现，配合合成 `SyntheticStore`、`SyntheticEmbedding`、`SyntheticChat`、`SyntheticReranker`、`SyntheticJudge`，走完 `ask → 缓存 lookup → 检索 → 生成 → 缓存 store` 的完整服务层路径。
- `SyntheticStore` 按 `scope.id | profile_id | knowledge_version` 生成可区分候选证据，证据内容携带对应作用域/配置/版本键；`SyntheticChat` 输出引用并复述候选证据，从而可直接断言“新答案正文来自对应作用域与本次证据”。
- 隔离矩阵中所有查询向量使用同一合成单位向量 `[1.0, 0.0]`，确保唯一变化的是命名空间因素，而非查询向量差异。
- **反义/同义金标**（`GOLD_CASES`、`GoldStandardStore`、`GoldStandardChat`、`QuestionVectorEmbedding`）：在同一合成事实集（`A 的配额上限是 100 元。` / `A 的配额下限是 10 元。`）下，按问句绑定固定向量与**独立预期答案**（预期预先写死，不取自被测返回）：
  - `canonical` 问句“A 的配额上限是多少？”→ 向量 `[1.0, 0.0]`，预期为上限事实（用于预热）；
  - `antonym` 问句“A 的配额下限是多少？”→ 固定向量与 canonical 余弦 `0.98`，互斥预期为下限事实；
  - `synonym` 问句“A 最多能有多少配额？”→ 固定向量与 canonical 余弦 `0.90`，一致预期为上限事实。
  - 全部走真实 `RAGService.ask + SemanticAnswerCache`，替身仅限合成存储/embedding/chat；冷缓存先核两问法各自正确答案，再预热 canonical 并验证反义命中旧答案（误命中）、同义未命中后重生成且答案正确（漏命中）。
- 不接触 holdout、真实敏感数据、付费服务或外部网络。

## 2. 覆盖矩阵

| 验收点 | 测试用例 | 断言 |
| --- | --- | --- |
| 同作用域同配置正对照 | `test_same_scope_same_config_hits_cache_and_preserves_answer` | 首次 `cache_hit=False`，二次 `cache_hit=True`；`answer_id`、答案文本、citations、evidence 原样保留；`top_chunks` 仅调用 1 次（命中跳过检索） |
| 单因素隔离：app | `test_single_factor_isolation_matrix[app]` | 变化后 `cache_hit=False`；新 `answer_id` 与新正文；新正文由本次证据生成、引用非空且指向本次证据；evidence 与基准不相交且 `scope_id` 为新 app；重复查询命中保留新正文/引用/证据 |
| 单因素隔离：collection | `test_single_factor_isolation_matrix[collection]` | 同上，`scope_id` 与内容键为变化后的 collection，evidence 与基准不相交 |
| 单因素隔离：知识版本 | `test_single_factor_isolation_matrix[knowledge_version]` | `kb-v1 → kb-v2` 后不复用旧答案/引用/证据；evidence 与基准不相交且内容携带 `kb-v2`；正文与引用一致 |
| 单因素隔离：profile | `test_single_factor_isolation_matrix[profile]` | `IndexProfile.embedding_revision` 由 `rev-1` 改为 `rev-2`（`profile.id` 改变）后不复用旧答案/引用/证据；evidence 与基准不相交且携带新 profile 键；正文与引用一致 |
| 单因素隔离：检索配置（k） | `test_single_factor_isolation_matrix[retrieval_k]` | `k=2 → k=3` 后 `cache_hit=False`、新 `answer_id`；基准证据是变化后证据的真子集（合法片段重叠，不判整份复用）；正文含 3 条证据、3 条引用；重复命中保留新正文 |
| 单因素隔离：检索配置（模式） | `test_single_factor_isolation_matrix[retrieval_mode]` | `vector → hybrid` 后不复用旧答案/引用/证据；证据集合确有变化（同库允许与基准共享 chunk_id，不误判整份复用）；新正文由本次证据生成；重复命中保留新正文 |
| 单因素隔离：检索配置（重排器） | `test_single_factor_isolation_matrix[retrieval_reranker]` | `hybrid(无重排) → hybrid(synthetic-rerank)` 后不复用旧答案/引用/证据；证据集合确有变化（允许合法共享 chunk_id）；新正文由本次证据生成；重复命中保留新正文 |
| 阈值两侧与恰在边界 | `test_similarity_threshold_boundary_uses_inclusive_comparison`、`test_similarity_threshold_is_configurable` | 阈值 `0.92`：`0.92` 命中（含边界）、`0.9201` 命中、`0.9199` 未命中、`0.5` 未命中；阈值 `0.8`：`0.8` 命中、`0.7999` 未命中 |
| 反义/同义金标（服务层） | `test_controlled_false_hit_false_miss_and_out_of_scope_reuse_counts` | 冷缓存两问法各自正确；预热后反义问法命中旧答案、违背互斥预期（误命中）；同义问法未命中、重生成且答案正确（漏命中）；按预期/返回/命中三者联合计数 |
| 三类计数 | `test_controlled_false_hit_false_miss_and_out_of_scope_reuse_counts` | `误命中=1`、`漏命中=1`、`越界复用=0`（见第 4 节） |
| 其余命名空间组件 | `test_cache_namespace_separates_chat_version_and_validation_mode` | 聊天模型版本 `chat-v1 → chat-v2`、校验模式 `off → annotate` 均不复用旧答案；annotate 结果带 `verification` 与 `supported` 引用状态 |

说明：`RAGService.ask` 构造的缓存命名空间键为 `scope.id + profile.id + chat.version + validation_mode + retrieval_mode + k + reranker.name`，知识版本来自 `store.cache_version(scope, profile.id)`。本卡验收要求的“检索配置”按 `k`、检索模式、重排器三项逐因子覆盖；`chat.version` 与 `validation_mode` 作为同一键的其余组件额外覆盖。

## 3. 逐因素隔离矩阵结果与正文断言

每个用例使用独立的 `MemoryRedis` 与 `SemanticAnswerCache`，先以基准配置写入并生成旧答案，再只改变一个因素发起同向量查询，最后重复一次变化后查询。

| 因素 | 基准 | 单因素变化 | 变化后首次查询 | 旧答案/引用/证据复用 | 变化后二次查询 |
| --- | --- | --- | --- | --- | --- |
| app | `app-a:collection-a` | `app-b:collection-a` | `cache_hit=False`，新 `answer_id` | 无（evidence 集合不相交、citation_id 不相交） | `cache_hit=True`，保留新正文/引用/证据 |
| collection | `app-a:collection-a` | `app-a:collection-b` | `cache_hit=False`，新 `answer_id` | 无（evidence 集合不相交） | `cache_hit=True`，保留新正文 |
| 知识版本 | `kb-v1` | `kb-v2` | `cache_hit=False`，新 `answer_id` | 无（evidence 集合不相交） | `cache_hit=True`，保留新正文 |
| profile | `embedding_revision=rev-1` | `embedding_revision=rev-2` | `cache_hit=False`，新 `answer_id` | 无（evidence 集合不相交） | `cache_hit=True`，保留新正文 |
| 检索配置 `k` | `k=2`（vector） | `k=3`（vector） | `cache_hit=False`，新 `answer_id` | 无整份复用；基准 2 条证据是变化后 3 条的真子集（合法重叠） | `cache_hit=True`，保留 3 条证据的新正文 |
| 检索配置模式 | `vector`（k=2） | `hybrid`（k=2） | `cache_hit=False`，新 `answer_id` | 无整份复用；证据集合改变（同库允许共享 chunk_id） | `cache_hit=True`，保留新正文 |
| 检索配置重排器 | `hybrid` 无重排（k=2） | `hybrid` + `synthetic-rerank` | `cache_hit=False`，新 `answer_id` | 无整份复用；证据集合改变（同库允许共享 chunk_id） | `cache_hit=True`，保留新正文 |

自 EA-006F 起，每个矩阵用例除原有隔离断言外，还断言新答案正文与本次检索证据一致：

- 新正文非空且不等于基准正文；每条 `evidence.content` 都出现在正文中，正文携带变化后的命名空间键。
- `citations` 非空，`{citation.evidence_id}` 恰等于本次 `evidence` 集合，且每条 citation 的 `answer_id`/`claim_id` 均归属本次答案。
- 重复查询命中后，`answer_id`、正文、`citations`、`evidence` 与变化后首次查询完全一致，证明命中保留的是新内容而非基准内容。
- **合法片段重叠 vs 整份复用**：同库不同 `k/mode/reranker` 会从同一索引取到相同 chunk_id（`k=2 → 3` 为真子集，模式/重排器可共享部分片段），属合法重叠，不判为整份复用；整份复用会以 `cache_hit=True`、旧 `answer_id` 与旧正文回放，已被上述断言排除。其余命名空间因素（app/collection/版本/profile）则断言证据集合完全不相交。

矩阵中每个用例的 `top_chunks_calls + snapshot_calls == 2`：基准与变化各触发一次真实检索，变化后的重复查询命中缓存、不再检索。

## 4. 阈值边界与三类计数

阈值比较在 `SemanticAnswerCache.lookup` 中为 `score >= self.similarity`，因此恰在边界（`0.92`）算命中，属于当前实现的**闭区间**语义。

| 类别 | 定义（合成金标口径） | 实测计数 | 说明 |
| --- | --- | --- | --- |
| 误命中（false hit） | 命中旧答案且返回值违背该问句独立预期 | `1` | 反义问法（下限）固定向量与已缓存规范问法余弦 `0.98 ≥ 0.92`，返回规范问法旧答案（上限），违背其互斥预期（下限）；属向量相似度缓存的已知局限，保留为受控反例，未调阈值 |
| 漏命中（false miss） | 未命中缓存但重生成结果符合该问句独立预期 | `1` | 同义问法（“最多”）固定向量与规范问法余弦 `0.90 < 0.92`，未命中后重生成且答案正确；阴性结果如实保留，未调阈值续命 |
| 越界复用（out-of-scope reuse） | 变化后复用旧答案/引用/证据，或返回非请求作用域证据 | `0` | 直接缓存层 5 个命名空间维度（app、collection、版本、profile、config 键）均未命中；服务层 7 个单因素矩阵用例均未复用旧答案/正文或越界证据 |

上述三类计数由 `test_controlled_false_hit_false_miss_and_out_of_scope_reuse_counts` 实际断言：`false_hits == 1`、`false_misses == 1`、`out_of_scope_reuses == 0`。误命中/漏命中按“预期、返回、命中状态”三者联合判定：仅当 `cache_hit=True` 且返回违背独立预期时计误命中，仅当 `cache_hit=False` 且返回符合独立预期时计漏命中。

**口径变更说明**：EA-006 旧口径为“直接 `SemanticAnswerCache.store/lookup` + 单问句 + 合成 `0.98/0.90` 向量”的 1/1 计数，仅能证明阈值行为；该口径已被本卡的服务层反义/同义金标取代，不再作为三类计数来源。阈值边界用例仍保留，仅验证 `score >= similarity` 的闭区间语义，不参与三类计数。固定向量为合成构造，仅用于刻画阈值行为，**不代表真实 embedding 模型的语义分布**。

## 5. 证据边界与未验证项

### 已实测边界

- 仓库真实 `SemanticAnswerCache` 与 `RAGService.ask` 逻辑，配合进程内 `MemoryRedis` 与合成 store/embedding/chat/reranker/judge。
- 单因素命名空间隔离（含新答案正文、引用、重复命中保留新内容）、同命名空间正对照、阈值边界（`0.92` 与 `0.8`）、服务层反义误命中金标、同义漏命中金标。
- 仅使用临时进程内合成数据；未接触 holdout、真实用户数据或敏感数据。

### 未验证边界

以下内容**未验证**，不得由本报告外推为已支持：

- 真实 Redis 的网络协议、Lua/事务、TTL 过期、容量淘汰、序列化与连接故障行为（本卡使用内存替身，不连接 Redis）。
- 真实 embedding 模型的相似度分布、真实问答链路上的误命中率/漏命中率；反义与同义用例为固定合成向量，不能代表线上效果。
- 发行栈 HTTP 端到端缓存命中（`POST /questions` 经认证、限流、Postgres 版本摘要、真实 Redis 的完整链路）。
- 真实链路中的跨作用域隔离、并发请求下的缓存一致性与竞态。
- 多实例 Redis、持久化/重启、网络分区、限流与缓存叠加行为。
- 本卡 `network: false`，未联网检查 GitHub Actions；候选 CI 需由小黄与技术负责人推送后核对。

## 6. 测试执行记录

环境：工作区 `.venv` 由 `uv` 管理，Python `3.11.15`，pytest `9.2.0`；默认断网，`UV_CACHE_DIR=/tmp/uv-cache`，使用本地缓存离线复用 `.venv`。

实际执行命令与结果：

1. `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -v tests/unit/test_cache_isolation.py`
   退出码 `0`：`12 passed in 0.22s`，无跳过项。
2. 卡面测试命令（补充 uv 临时缓存环境变量）：
   `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_cache_isolation.py tests/unit/test_redis_features.py`
   退出码 `0`：`19 passed in 0.26s`，无跳过项。
3. 明细复核：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -v tests/unit/test_cache_isolation.py tests/unit/test_redis_features.py`
   退出码 `0`：`19 passed in 0.27s`，12 个隔离用例 + 7 个 redis 特性用例全部 `PASSED`，无跳过/失败。

本轮 `test_cache_isolation.py` 无跳过项；既有 `test_redis_features.py` 在本轮也无跳过项。没有使用 `pytest.skip`、`xfail` 或放宽断言。相比 EA-006 候选，删除了旧的直接缓存层单问句反义用例（已被服务层金标取代），故隔离用例数由 13 变为 12。

## 7. 缺陷与风险

- 本轮未发现需要修改业务代码的隔离缺陷，未修改运行时实现、阈值、依赖或数据。
- 受控反义误命中（`0.98`）与同义漏命中（`0.90`）是向量相似度缓存的固有取舍，已如实记录且未调阈值；生产环境需结合真实 embedding 分布评估阈值。
- 观察项（未在本卡改动，测试亦未触及）：`RAGService.ask` 命中缓存时以 `cached.model_copy(update={"trace_id": ..., "cache_hit": True})` 返回，缓存答案内仍保留首次生成时的 `retrieval` 轨迹；这不影响本卡隔离验收，但若观测口径要求命中时无检索轨迹，需要另行评估。
- 合成替身与固定向量不能替代真实 Redis/模型/HTTP 集成验证；真实误命中率、并发与发行栈端到端仍未核实。

## 8. 复现入口

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q \
  tests/unit/test_cache_isolation.py \
  tests/unit/test_redis_features.py
```

相关实现与背景见 [035-redis-cache.md](035-redis-cache.md)；本轮仅改测试与文档，不改变既有缓存行为。
