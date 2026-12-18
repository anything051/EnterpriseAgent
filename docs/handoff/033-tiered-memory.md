# 033-tiered-memory 交接记录

## 1. 本阶段实际实现

- 新增本地三级记忆模块：`src/enterprise_rag/apps/enterprise_agent/memory/`。
- 工作记忆来自当前线程最近任务；情景记忆保存会话摘要与时间戳；语义记忆保存事实/偏好、来源会话与置信度。
- 会话结束自动抽取并写入；同一 `(thread_id, run_id)` 幂等。语义冲突采用“新事实覆盖旧事实、旧行留痕”，过期事实保留但不注入。
- 问答注入链路：`AgentWorkflow` 与 `SessionService` 将带 `source` 标注的 `memory_context` 注入模型输入。
- 用户接口：`GET/DELETE /agent/memories`、`GET /agent/memories/context`、`POST /agent/memories/sessions`，按令牌 owner 隔离。
- 评测集与脚本：`data/enterprise_agent/evaluation/v0.7.0/memory_cases.jsonl`、`src/enterprise_rag/apps/enterprise_agent/memory/evaluate.py`。
- 主文档：`docs/enterprise/033-tiered-memory.md`；结果归档：`docs/evaluation_runs/033-tiered-memory/metrics.json`。

## 2. 入口和调用链

- API 创建：`create_enterprise_app(..., memory_store=..., memory_db_path=...)`。
- 会话开始/续跑：`SessionService._run` → `_memory_context` → `MemoryService.context` → `AgentWorkflow`/`CoordinatedRun.plan`。
- 会话结束：`SessionService._record_memory` → `MemoryService.record_session` → `RuleBasedMemoryExtractor.extract` → `SQLiteMemoryStore.save_session/add_fact`。
- 单次任务：`POST /agent/tasks` → 注入 `MemoryService.context` → `AgentWorkflow.run` → 报告完成后记录会话。
- 查询/删除：`GET /agent/memories`、`GET /agent/memories/context`、`DELETE /agent/memories/{memory_id}` → `MemoryService` → `SQLiteMemoryStore`。

## 3. 技术决策

- 使用本地 SQLite 而非外部记忆服务：满足“记忆数据只存本地库，不外发”，无需新增依赖或凭据；局限是单机文件权限和备份责任。
- 使用确定性规则抽取而非调用 LLM：保证离线可复现和评测可审计；局限是通用语义抽取能力有限。用户可通过 API 的 `facts` 显式传入结构化事实。
- 冲突处理采用时间序“最新有效事实覆盖旧事实，旧行保留”：对应 CourseRAG 对同级冲突/过期显式留痕的口径；不同 `fact_key` 不互相覆盖。
- 相关性使用中文二元组 + ASCII 词项词法评分：无外部 Embedding 依赖，便于本地运行；局限是语义改写召回有限。
- 以上工程方案由 AI 在任务卡约束内提出并实现，用户尚未逐项确认；若后续要求真实 LLM 抽取或向量召回，应作为新任务另行评测。

## 4. 运行与测试

实际执行：

```text
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
结果（干净默认依赖环境）：108 passed, 33 skipped, 10 subtests passed in 6.00s
```

```text
UV_CACHE_DIR=/tmp/uv-cache uv run python -m enterprise_rag.apps.enterprise_agent.memory.evaluate \
  --output docs/evaluation_runs/033-tiered-memory/metrics.json
结果：question_count=25, recall_accuracy=1.0, conflict_cases=12, conflict_accuracy=1.0,
      expiry_cases=1, expiry_accuracy=1.0, active_state_cases=2, active_state_accuracy=1.0
```

环境：Python 3.11.15，干净默认项目依赖。另用 `uv run --extra agent pytest -q tests/unit/test_tiered_memory.py` 验证 LangGraph 接入，13 项全部通过。PostgreSQL/真实模型/实时服务相关既有测试因环境未配置而跳过，未声称已验证真实模型效果。

## 5. 问题与风险

- 规则抽取和词法检索是受控基线，不代表开放世界效果；自建 25 题评测为开发回归集，不是独立 holdout。
- 本地 SQLite 未加密，不应存密钥或敏感业务数据。
- 过期清理为惰性执行；没有后台 TTL 任务。
- 未改 README，未触碰外部服务；无新数据库迁移文件，因为记忆库使用独立本地 SQLite 自动建表。

## 6. 后续接手

1. 先读 `docs/enterprise/033-tiered-memory.md`，再看 `memory/extractor.py`、`memory/store.py`、`memory/service.py`。
2. 复现评测：`uv run python -m enterprise_rag.apps.enterprise_agent.memory.evaluate`。
3. 复现测试：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_tiered_memory.py`。
4. 适合后续亲自做的小改动：增加一个自定义 `fact_key` 冲突样例；把一个规则抽取表达改成显式 `facts` 输入并对比；替换为本地 Embedding 召回并在同一 25 题集上复测（需另建实验记录，不能与本次词法结果混比）。

## 7. 个人贡献账本

- **AI 已完成**：三级记忆模型、SQLite 存储、规则抽取、冲突/过期留痕、相关性注入、API、自动会话钩子、25 题脚本与评测、单元/接口测试、文档与指标归档。
- **用户已亲自完成**：本阶段无；任务卡给出了范围约束，用户尚未逐行实现或复现。
- **计划用户以后完成**：按交接顺序理解调用链、独立复现测试与评测、选择并验证是否替换为 LLM/Embedding 记忆方案，并记录真实取舍。
