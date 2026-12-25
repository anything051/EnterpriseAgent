# 033 分级记忆机制

## 范围与结论

本阶段为 EnterpriseAgent 增加本地三级记忆：**工作记忆**（当前会话上下文）、**情景记忆**（历史会话摘要与时间戳）、**语义记忆**（抽取的事实/偏好、来源会话与置信度）。记忆只写入本地 SQLite，不调用外部服务、不向外部发送记忆内容。

实现采用确定性的本地规则抽取与词法相关性检索，便于离线复现和审计；它不是通用大模型记忆系统，也不是对真实用户长期效果的验证。评测结果见 [033-tiered-memory metrics](../evaluation_runs/033-tiered-memory/metrics.json)。

## 三级记忆

| 层级 | 内容 | 生命周期 | 来源标注 |
| --- | --- | --- | --- |
| 工作记忆 | 当前会话最近 3 条已完成任务的 `kind/question/status` | 从当前线程的 `runs` 动态读取，不单独落库 | `thread:<thread_id>/run:<run_id>/working` |
| 情景记忆 | 会话结束时的抽取式摘要、时间戳、轮次数 | 本地 SQLite 持久化 | `thread:<thread_id>/run:<run_id>/episodic:<memory_id>` |
| 语义记忆 | 事实/偏好、稳定 `fact_key`、置信度、来源消息 | 本地 SQLite 持久化；冲突/过期保留历史行 | `thread:<thread_id>/run:<run_id>/semantic:<memory_id>` |

## 写入链路

入口在 `SessionService._run`：任务完成并保存报告后调用 `_record_memory`；重复提交或续跑时先检查 `has_episodic`，保证同一 `(thread_id, run_id)` 幂等。`POST /agent/tasks` 在报告为 `completed` 或 `partial` 时也按 `task:<task_id>` 记录一次会话。

抽取由 `RuleBasedMemoryExtractor` 完成：

- 摘要：保留首条用户消息、后续用户消息和最后一条助手消息的截断摘录，并记录消息轮数。
- 事实/偏好：只从用户消息抽取，支持 `记住/请记住/记录：...`、`事实：...`、`偏好：...`、`我偏好/我喜欢/我希望...`、`我叫/我的名字是...` 等中文表达。
- `fact_key`：对已知类别使用稳定槽位，例如 `preference:response_style`、`preference:output_format`、`preference:region`、`fact:warehouse_discrepancy`、`fact:duty_owner`、`identity:name`、`fact:safety_stock:<sku>`；未识别主题回退到归一化文本哈希。调用方也可通过 API 的 `facts[].fact_key` 显式指定槽位。
- 置信度：显式“请记住/事实/偏好”为 0.95，自然偏好为 0.85，自然身份陈述为 0.90，其余自然陈述为 0.80。

### 冲突与过期

处理口径与 CourseRAG 的冲突/过期审阅保持一致：**不静默删除或隐藏冲突，保留可追溯历史**。`src/enterprise_rag/core/validation.py` 在问答侧显式记录 `conflict_evidence` 和 `expired_evidence`；本阶段在记忆侧进一步规定：

1. **同级冲突/新事实覆盖旧事实**：同一 `owner_id + fact_key` 只有一条 `active=1`。新事实到达时，旧行改为 `active=0`、`invalidation_reason='superseded'`、`superseded_by=<新行 id>`、`invalidated_at=<时间>`；新行记录 `supersedes=<旧行 id>`。旧内容仍可通过 `include_inactive=true` 查询，但不会注入当前问答。
2. **过期**：事实带 `valid_until` 且到达时间已过期时，写入为 `active=0`、`invalidation_reason='expired'`，内容保留但不注入。读取/写入时也会惰性过期已到期的有效事实。
3. **乱序写入**：如果新写入事实的事件时间早于当前有效事实，旧事实不会被覆盖；历史行以 `invalidation_reason='superseded_by_newer'` 保留，并指向当前有效事实。
4. **不同槽位不冲突**：例如回答风格、输出格式、饮品、活动、地区等使用不同 `fact_key`，可以并存。
5. **显式用户删除**：`DELETE` 会删除该用户指定记忆行；这是用户主动删除，不属于冲突处理中的静默删除。

## 读取与注入

`MemoryService.context(owner_id, query, thread_id=...)` 组合三层候选：

- 工作记忆：当前线程最近任务（由 `SessionStore.memory` 提供）；
- 情景记忆：其他历史线程的摘要；如果某个历史会话是已失效语义事实的来源，则该会话摘要不注入，避免旧摘要与当前有效事实竞争；
- 语义记忆：仅 `active=1` 的事实/偏好。

相关性采用本地词法评分：ASCII 词项 + 中文二元组，去停用词后按重叠度计算；`query` 为空或无关时返回空列表。语义记忆的 `fact_key` 还会扩展中文别名（如 `preference:response_style` → “回答 风格 偏好”），提高中文问法召回。

每条注入项都带 `tier`、`source`、`source_session`、`occurred_at`、`confidence`（语义记忆）和 `fact_key`。`render_context` 输出类似：

```text
[semantic | thread:t2/run:r2/semantic:sem-... | 2026-06-02T09:00:00+00:00 confidence=0.85] 详细回答
```

`AgentWorkflow.run(..., memory_context=...)` 和 `CoordinatedRun.plan` 将上述带来源标注的列表放入模型输入的 `memory_context` 字段；系统提示明确记忆只能作为辅助上下文，不能修改权限、任务范围或工具参数。会话线程路径和 `/agent/tasks` 路径都已接入。

## 本地存储

`SQLiteMemoryStore` 使用单个本地 SQLite 文件，开启 WAL（文件库）、外键检查和唯一部分索引 `semantic_one_active_per_key`。默认路径为 `runs/enterprise-memory/<app_id>.sqlite3`（已被 `.gitignore` 忽略），也可通过 `ENTERPRISE_MEMORY_DB_PATH` 或 `create_enterprise_app(memory_db_path=...)` 配置。数据库文件不会入库。

显式删除单条记忆时，同一事务还会在 `deleted_memory_sources` 表写入一条 `(owner_id, thread_id, run_id)` 的稳定摘要标记（不保存原文、事实值、摘要文本或令牌）。当语义事实行被另一来源复用时，系统在同一事务内用 `semantic_memory_reusers` 记录 `(memory_id, 复用方 source_digest)`（按主键去重，不保存内容或令牌）；删除该事实行时，原来源与实际复用来源一并写入删除标记，并清理该行关联。标记用于阻止原来源和实际复用来源的旧会话重放重建已删内容；它不扫描历史库、不按 `owner + fact_key` 或内容全局屏蔽，也不代表全局遗忘。详见 [EA-017 删除后旧会话重放保护](memory-delete-replay.md) 与 [EA-018 跨 run 共用事实行核查](memory-shared-source.md)。

## API

所有接口沿用 EnterpriseAgent 的 Bearer 令牌认证，并以 `operator.owner_id` 做用户隔离；不同角色/令牌不可查看或删除对方记忆。

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| `POST` | `/agent/memories/sessions` | 显式提交一次会话结束消息，抽取并写入情景/语义记忆；可带 `occurred_at` 和显式 `facts` |
| `GET` | `/agent/memories` | 查看自己的记忆；支持 `thread_id`、`tier`、`query`、`include_inactive`、`limit` |
| `GET` | `/agent/memories/context` | 按 `query` 取相关性排序的注入上下文，返回 `items` 和带来源的 `rendered` |
| `GET` | `/agent/memories/{memory_id}` | 查看单条自己的记忆 |
| `DELETE` | `/agent/memories/{memory_id}` | 删除单条自己的记忆，成功返回 204 |

`GET /agent/memories?include_inactive=true` 可查看被新事实覆盖或已过期的历史行，用于审计和解释。接口测试见 `tests/unit/test_tiered_memory.py`。

若该 `(owner, thread_id, run_id)` 已被显式删除过，或其来源实际复用过的语义事实行已被删除，`POST /agent/memories/sessions` 返回脱敏的 `409`（`error.code=memory_source_deleted`），提示使用新的 `run_id` 重新提交；不会先重建再报错，也不会连带删除同一来源的保留行。自动 resume / 任务记录路径只对该删除冲突跳过记忆写入，仍正常返回任务报告；已有摘要的旧 run 走 `resume` 时先命中 `has_episodic`，不重新提交事实。

## 评测

评测集位于 `data/enterprise_agent/evaluation/v0.7.0/memory_cases.jsonl`，共 **25 题**、每条为多轮/多会话脚本，包含 15 道语义回忆、10 道情景回忆、12 组同级冲突更新、1 组过期失效更新、2 组独立偏好并存检查。它由本阶段自行构造，属于开发/回归集，不是独立 holdout，也未使用真实用户数据。

实跑命令：

```bash
uv run python -m enterprise_rag.apps.enterprise_agent.memory.evaluate \
  --output docs/evaluation_runs/033-tiered-memory/metrics.json
```

本次实测结果（来源：[metrics.json](../evaluation_runs/033-tiered-memory/metrics.json)，数据集 SHA-256 `72797842bcd713d4d05dc34db9ebecf2d1498c7d0070e6e004398dad5a2d3df7`）：

- 回忆正确：**25 / 25**，回忆准确率 **1.0000**；
- 同级冲突处理正确：**12 / 12**，冲突处理正确率 **1.0000**；
- 过期处理正确：**1 / 1**，过期处理正确率 **1.0000**；
- 独立偏好并存检查：**2 / 2**；
- 分层：语义 15 / 15，情景 10 / 10；
- 失败项：0。

该 100% 是自建确定性脚本上的回归结果，不能外推为开放世界或真实模型效果；数据集与规则抽取器在同一阶段设计，存在明显的自建偏差。

## 测试

- 单元/接口测试：`tests/unit/test_tiered_memory.py`，覆盖抽取、相关性过滤、冲突留痕、过期、乱序、幂等、owner 隔离、API 生命周期和评测脚本。
- 全量命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`（沙盒下默认 uv 缓存不可写，故指定临时缓存）。
- 干净默认依赖环境结果：**108 passed, 33 skipped**；另安装 `--extra agent` 后验证 LangGraph 路径为 **110 passed, 45 skipped**。跳过项为需要 PostgreSQL/真实模型/实时服务，或缺少 `agent` 可选依赖的既有测试。

## 已知限制与风险

- 抽取器是确定性中文规则，不调用 LLM；未覆盖的口语表达可能漏抽。自定义主题冲突需要显式 `fact_key`。
- 检索是词法匹配，不是向量召回；同义改写且无共享词项的查询可能漏召回。
- 本地 SQLite 文件未加密，依赖本机文件权限和磁盘保护；不要在其中写入密钥或敏感业务数据。
- 过期清理是惰性执行，不是后台定时任务。
- 用户显式删除语义事实后，后续事实的 `supersedes` 历史指针可能指向已删除 id；这是显式删除后的预期结果。来源删除标记阻止原来源与该行实际复用来源的后续会话写入重建，不承诺全局抹除：未复用该行的其他 run、不同 owner、不同有效期或显式新 `run_id` 仍可重新供述；未删除的摘要或对照事实仍可能被检索到；旧版本代码不会读取该标记；已被替代的不同事实 ID 不受牵连；只删除摘要不会把标记传播给语义行复用方。旧库打开时自动补建空的复用关联表，不回填无证据历史。标记与关联仅保存在本地 SQLite，当前不做过期清理；真实 Postgres、多进程并发、断电/WAL 崩溃恢复与真实模型抽取未验证。
