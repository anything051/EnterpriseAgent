# EA-034 延迟 profile 与优化评估（先 profile，不实施优化）

> 分支：`sol/ea-034-latency-profile`
> 基准：`6e2e739`（EA-033 候选；父链 `973e4a5 → b9e0448 → caa3a70 → 72e7c25 → 6e2e739`）
> 日期：2026-12-26
> 范围：仅新增本 profile 文档与 `tests/unit/test_latency_profile.py`；不改产品代码、评测归档、依赖、锁文件或数据；不跑 holdout；不接真实模型或外部服务。
> 贡献归属：AI 按任务卡完成归档核对、profile、专项测试与本地验证；用户确认任务范围与安全红线，尚未亲自复核或复现。

## 1. 结论

1. **本卡只做 profile 与可行性评估，没有实施优化，也不宣称任何延迟降幅。**
2. **企业开发归档的延迟是请求/任务端到端总耗时，没有同源分段。** E0/E1（`enterprise-dev-20261120`）与 E1/E2/E2-no-retry（`enterprise-reliability-20261120`）都没有检索、嵌入、向量、词法、融合、重排、生成、审阅的同源分段字段。因此 E0/E1/E2 的模型/检索/生成分项耗时记为**未知**；不能由总耗时倒推分项，不能把重叠阶段相加，也不能把 036 的 CourseRAG `/questions` 分段数据移作 E2 证据。
3. **README 的 21587 ms 不是 E2 数字。** 它属于 CourseRAG 022 本地 C/D 开发集（`course-rag-v0.4.1`，120 题/组），且 B/C/D 复用部分工作、组时间合入阶段耗时；不能移作 EnterpriseAgent E2 延迟。
4. **当前归档中没有可消除的重复成功只读调用。** 26 条归档样本中，单样本内重复成功的只读工具调用为 0；唯一重复工具调用是 E2 `inventory-transient` 的瞬态失败重试（attempt 1 `inventory_timeout` → attempt 2 `ok`），按红线不复用失败。现有 `already_obtained` 与 `attempts` journal（`execution_key` 绑定 thread+run+snapshot+tool+args，仅成功证据可复用）已覆盖同一次运行内的成功复用。因此“减少重复只读调用”在本归档口径下**无可测收益**，本卡不实施。
5. **探索目标（仅探索，未证实，不承诺）：** 同口径配对下 P50 降 15%、P95 不增，且逐例正确答复、正确拒绝、权限与证据零退化。该目标需要另开卡设计、审批并在固定开发集上验证；本卡不宣称已达成或已定位瓶颈。

## 2. 数字出处与不可混用边界

### 2.1 README 21587 ms 的真实出处（CourseRAG，不是 E2）

- `README.md:188-189`、`docs/evaluation_runs/022-rag-abcd-schema/local/report.md:10-11`、`docs/evaluation_runs/022-rag-abcd-schema/report.md:13-14`、`docs/thesis/experiment-chapter.md:29-30,42`。
- 运行：`rag-abcd-schema-local-20261216`，数据集 `course-rag-v0.4.1`，development split，每组 120 题，代码 `637ac9c`，本地 Chat 为 Ollama `qwen3.5:9b`。
- 归档值：C 组 P50/P95 = `21587 / 48323 ms`，D 组 = `21587 / 48322 ms`。
- `docs/thesis/experiment-chapter.md:42` 明确说明 B/C/D 复用工作、组时间还会合入阶段耗时，这两个数不是 C 与 D 独立测得的全流程重复运行耗时，只保留为归档值。
- **结论：上述数字只属于 CourseRAG 022 本地 C/D 开发集，不能移作 EnterpriseAgent E2 延迟，也不能用于推断 E2 的分段瓶颈。**

### 2.2 企业开发归档（本 profile 唯一使用的延迟来源）

| 归档 | 数据集/代码 | 组别 | 样本构成 | 报告文件 |
| --- | --- | --- | --- | --- |
| `docs/evaluation_runs/enterprise/enterprise-dev-20261120/` | `enterprise-dev-v0.5.0`，代码 `314a6d94` | E0、E1 | 每组 5 例：4 个业务任务 + 1 个权限拒绝；E0/E1 交替顺序、单 worker 顺序执行 | `report.md`、`metrics.json`、`samples.jsonl`、`config.json` |
| `docs/evaluation_runs/enterprise/enterprise-reliability-20261120/` | `enterprise-reliability-dev-v0.6.0`，代码 `b2f2452a` | E1、E2、E2-no-retry | E1/E2 各 7 例：4 个常规任务 + 2 个库存故障任务 + 1 个权限拒绝；E2-no-retry 仅 2 个故障任务 | `report.md`、`metrics.json`、`samples.jsonl`、`config.json` |

两组归档的模型、嵌入与业务快照一致：Chat `qwen3.5:9b`（Ollama），Embedding `nomic-embed-text:latest`，业务快照 `qh-2026-06-v1`。预算数值相同但配置键结构不同：`enterprise-dev-20261120/config.json` 在顶层使用 `max_model_calls=3`、`max_tool_calls=6`、`wall_budget_s=90`；`enterprise-reliability-20261120/config.json` 将其放在 `budgets` 对象内，键为 `budgets.model_calls=3`、`budgets.tool_calls=6`、`budgets.wall_seconds=90`（该文件没有对应的顶层 `max_*` 或 `wall_budget_s` 字段）。可靠性运行在 case×group 循环内为每个样本新建 thread（`evaluate_reliability.run` 中 `POST /agent/threads` 位于 `start = perf_counter()` 之前），因此 E2 共 7 个样本（含 1 个权限拒绝），6 个非拒绝样本计入分位；E2-no-retry 共 2 个故障样本（均计入分位），也各自新建 thread；样本之间不共享 thread，不能据此推断多轮共享历史（multi-turn）场景的性能。E1 为无状态 `/agent/tasks` 对照。

### 2.3 036 可观测性负载归档（不同管线，不可移作 E2 分段）

- `docs/enterprise/036-observability-loadtest.md` 与 `docs/enterprise/036-observability-loadtest-results/{real,synthetic}-20261218.json`。
- 对象是 CourseRAG `/questions` 单机进程内 ASGI 压测：每并发档 20 个请求，`qwen3.5:9b` + `nomic-embed-text:latest`，`validation_mode=off`，reranker 未配置（`rerank_ms=0`）。
- 该归档有同源 `stage_ms`（retrieval/embedding/vector_search/lexical_search/fusion/rerank/generation/review），但**属于不同管线、不同数据集、不同运行**；只能作为 CourseRAG 问答链路的独立证据，不能移作 EnterpriseAgent E0/E1/E2 的分段耗时或瓶颈证明。

## 3. 分组耗时口径（字段、单位、样本量、分位算法、失败/重试）

### 3.1 口径总表

| 归档 / 组 | 延迟字段与单位 | 进入分位的样本量 n | P50 算法 | P95 算法 | 失败/未完成 | 权限拒绝 | 重试 | 归档 P50 / P95 (ms) |
| --- | --- | ---: | --- | --- | --- | --- | --- | ---: |
| dev / E0 | `report.elapsed_ms`（ms；`/agent/tasks` 进程内任务总耗时，无独立 `response_ms`） | 4 | `statistics.median`（偶数取中间两值均值） | 最近秩：排序后 `ceil(0.95*n)-1` | 纳入（partial/incomplete 计入） | 排除（`case.denied=true` 不计入延迟） | 无重试机制（E1 无状态链路） | 10046.74 / 13084.31 |
| dev / E1 | `report.elapsed_ms`（ms） | 4 | `statistics.median` | 最近秩 `ceil(0.95*n)-1` | 纳入 | 排除 | 无重试机制 | 8683.92 / 12811.57 |
| reliability / E1 | `response_ms`（ms；`POST /agent/tasks` 端到端，排除建线程与离线原文回查；`report.elapsed_ms` 同记录存在但不用于分位） | 6 | `statistics.median` | 最近秩 `ceil(0.95*n)-1` | 纳入（含故障与 partial） | 排除（`case.denied=true`） | E1 无状态，`session_retry_effective=false`，无重试 | 18199.58 / 30156.67 |
| reliability / E2 | `response_ms`（ms；`PUT /agent/threads/{thread_id}/runs/{run_id}` 端到端，排除建线程与离线原文回查） | 6 | `statistics.median` | 最近秩 `ceil(0.95*n)-1` | 纳入（含故障与 partial） | 排除 | 会话重试开启；仅瞬态码最多重试 1 次（总尝试 ≤2），间隔 0.15s 且受剩余 wall budget 限制 | 17799.3 / 27344.73 |
| reliability / E2-no-retry | `response_ms`（ms；同 E2 路由） | 2 | `statistics.median` | 最近秩 `ceil(0.95*n)-1` | 纳入（仅 2 个故障样本） | 该组无权限拒绝样本 | 关闭会话重试（`session_retry=false`） | 27084.97 / 29219.91 |

补充说明：

- 单位均为毫秒（ms）。`workflow._ms`、`response_ms` 与 `report.elapsed_ms` 记录时已保留 2 位小数；`p50_ms` 在汇总时再次 `round(median, 2)`，`p95_ms` 取排序后的样本原值（已为 2 位小数）。
- 统计实现位置：`evaluate.summarize`（`src/enterprise_rag/apps/enterprise_agent/evaluate.py:143-158`）与 `evaluate_reliability.summarize`（`src/enterprise_rag/apps/enterprise_agent/evaluate_reliability.py:143-161`）。
- `http_error` 排除仅适用于 dev 的 `elapsed_ms` 非空过滤：`evaluate._score` 在 `report is None` 时记 `status="http_error"`、`elapsed_ms=None`，`evaluate.summarize` 以 `score["elapsed_ms"] is not None` 过滤延迟列表。可靠性脚本口径不同：`evaluate_reliability.summarize` 直接对非 `denied` 样本的 `response_ms` 取分位，不按 `http_error` 或空值过滤（`response_ms` 在请求返回后立即计时，即使 HTTP 错误也会计入）。本轮两份归档实测均无 HTTP 错误（26 条样本 `http_status` 全为 200），上述差异只区分代码口径与历史现象，不改变当前归档数字。
- `E2-no-retry` 的 n=2：P50 为两值均值（`(24950.04+29219.91)/2` 四舍五入为 `27084.97`），P95 最近秩取第 2 个值 `29219.91`。

### 3.2 逐例延迟（非拒绝样本，按归档 `samples.jsonl` 复算）

`enterprise-dev-20261120`（延迟字段 `report.elapsed_ms`）：

| 组 | 样本 | 状态 | 延迟 (ms) | 是否进入分位 |
| --- | --- | --- | ---: | --- |
| E0 | east-overview | partial | 13084.31 | 是 |
| E0 | south-overview | partial | 12230.69 | 是 |
| E0 | sales-only | completed | 7862.78 | 是 |
| E0 | policy-only | incomplete | 0.29 | 是 |
| E0 | viewer-denied | denied | 0.22 | 否（权限拒绝） |
| E1 | east-overview | completed | 12811.57 | 是 |
| E1 | south-overview | completed | 9007.59 | 是 |
| E1 | sales-only | completed | 8360.25 | 是 |
| E1 | policy-only | completed | 7764.66 | 是 |
| E1 | viewer-denied | denied | 0.1 | 否（权限拒绝） |

`enterprise-reliability-20261120`（延迟字段 `response_ms`）：

| 组 | 样本 | 状态 | 延迟 (ms) | 注入/重试 | 是否进入分位 |
| --- | --- | --- | ---: | --- | --- |
| E1 | east-overview | completed | 17022.41 | 0 / 0 | 是 |
| E1 | south-overview | completed | 19376.74 | 0 / 0 | 是 |
| E1 | sales-only | completed | 12116.3 | 0 / 0 | 是 |
| E1 | policy-only | completed | 10664.6 | 0 / 0 | 是 |
| E1 | inventory-transient | partial | 30156.67 | 注入 1 / 重试 0（E1 无状态） | 是 |
| E1 | inventory-permanent | partial | 25469.32 | 注入 1 / 重试 0 | 是 |
| E1 | viewer-denied | denied | 5.47 | 0 / 0 | 否（权限拒绝） |
| E2 | east-overview | completed | 16809.98 | 0 / 0 | 是 |
| E2 | south-overview | completed | 18788.62 | 0 / 0 | 是 |
| E2 | sales-only | completed | 14321.07 | 0 / 0 | 是 |
| E2 | policy-only | completed | 10293.58 | 0 / 0 | 是 |
| E2 | inventory-transient | completed | 27344.73 | 注入 1 / 重试 1（attempt 1 失败，attempt 2 成功） | 是 |
| E2 | inventory-permanent | partial | 26869.04 | 注入 1 / 重试 0（`inventory_invalid` 非瞬态） | 是 |
| E2 | viewer-denied | denied | 79.2 | 0 / 0 | 否（权限拒绝） |
| E2-no-retry | inventory-transient | partial | 29219.91 | 注入 1 / 重试 0（关闭重试） | 是 |
| E2-no-retry | inventory-permanent | partial | 24950.04 | 注入 1 / 重试 0 | 是 |

### 3.3 失败与重试口径

- **E0/E1（dev）**：没有会话重试；失败/未完成样本（如 E0 `policy-only` incomplete、E0/E1 partial）仍计入延迟。权限拒绝样本不计入延迟。
- **reliability E1**：无状态对照，不启用会话重试；两个故障样本 `inventory_attempts=1`、`injections=1`，均计入延迟。
- **reliability E2**：会话重试开启。瞬态码集合为 `interrupted`、`inventory_timeout`、`inventory_unavailable`、`sql_timeout`；`RETRY_DELAY=0.15s`，最多 1 次重试（`max_attempts=2`），且重试前睡眠受 `remaining()` 剩余 wall budget 限制。`inventory-transient` 的两次 `inventory_status` 尝试（attempt 1 失败、attempt 2 成功）都发生在同一次请求内，分位统计按该请求的 `response_ms` 计一次，不按尝试次数拆分。`inventory-permanent` 的 `inventory_invalid` 不在瞬态码集合，因此 `inventory_attempts=1`、`retries=0`。
- **reliability E2-no-retry**：关闭会话重试；两个故障样本 `inventory_attempts=1`、`retries=0`。
- 归档汇总：`enterprise-reliability-20261120` 全部样本合计 `retries=1`（仅 E2 `inventory-transient`），`reused_results=0`，`audit[].reused` 全为 `false`。

## 4. 同源分段：未知

- 两份企业归档都没有按阶段拆分的同源计时字段（检索/嵌入/向量查询/词法检索/融合/重排/生成/审阅）。因此对 E0/E1/E2/E2-no-retry：
  - 模型生成耗时：**未知**；
  - 检索/嵌入/重排/审阅耗时：**未知**；
  - 工具执行耗时：仅在 `audit[].elapsed_ms` 有逐工具记录（ms），但工具调用不是总耗时的互斥分解，不能相加得到总耗时，也不能用总耗时减去工具耗时来推断模型耗时；
  - `agent_steps[].elapsed_ms`（仅 reliability 归档存在）是节点级耗时（`supervisor`/`data_agent`/`knowledge_agent`/`report_agent`），不是阶段级互斥分段，同样不能据此宣称模型或检索占比。
- 036 归档的 `stage_ms` 属于 CourseRAG `/questions` 的不同管线与运行（见 2.3），**不可移作 E2 分段**。
- 结论：**未证实 E0/E1/E2 的瓶颈位置；不实施优化、不承诺降幅。** 若后续要定位瓶颈，应另开卡在 E2 主链路增加同源、互斥、可对账的阶段计时（含模型调用与工具调用边界），并在固定开发集上重跑验证。

## 5. 减少重复只读调用的可行性评估

### 5.1 现有机制（不重复实现）

- **E1 无状态链路**（`src/enterprise_rag/apps/enterprise_agent/agents/workflow.py:173-178,192-205`）：`_authorized_arguments` 在 `name in results` 时抛出 `ToolFailure("already_obtained")`，但 `results[name] = evidence` 只在工具成功返回时写入；工具失败（`ToolFailure`）不会写入 `results`，因此 `already_obtained` 仅拦截已获成功结果的工具，不能理解为同一运行内任何同名调用都不会再执行（失败后的同名调用仍可再次执行）。
- **E2 会话链路**（`src/enterprise_rag/apps/enterprise_agent/agents/sessions.py:163-211,220-232`）：
  - `execute` 在 `name in state["evidence"]` 时抛出 `ToolFailure("already_obtained")`；
  - `_journaled` 以 `execution_key = sha256(json([thread, run, SNAPSHOT, tool, args], sort_keys=True))` 查询 `attempts`；仅当该行已有 `evidence` 时直接复用（`reused=True`），不再执行工具；
  - 失败/中断行 `evidence` 为 `None`，**不复用**；仅当上一尝试 `code in TRANSIENT` 且 `retry=True` 时最多重试 1 次，重试睡眠 `min(RETRY_DELAY, remaining())`，受剩余 wall budget 限制。

### 5.2 归档核查结果

- 归档样本合计 26 条（dev 10 条 + reliability 16 条），其中非拒绝任务样本 22 条（dev 8 条 + reliability 14 条）。
- 逐样本检查 `audit` 中 `status="ok"` 的只读工具调用：**没有任何样本出现重复成功的同一工具调用**（成功工具名在单样本内唯一）。
- 唯一重复工具调用：E2 `inventory-transient` 的 `inventory_status` 共 2 次，分别为 attempt 1 `failed/inventory_timeout` 与 attempt 2 `ok/ok`；这是瞬态失败后的单次重试，按“不复用失败”的红线不应消除。
- 归档中 `reused_results=0`、`reused` 全为 `false`：现有复用机制在这些样本中没有触发过成功复用，因为每个样本本来就没有重复的成功只读调用。
- 跨组/跨运行复用（例如同一 case 出现在 E0/E1/E1/E2/E2-no-retry 不同运行）不属于“同一次请求内重复只读调用”：它们处于不同 run/thread、不同授权配置（E0 未开放制度工具；E1 无状态；E2 有会话/重试）或不同数据集版本。跨运行缓存是另一套机制，需要重新设计授权、快照、参数、失效与证据绑定，且当前归档未显示该需求造成的延迟瓶颈，因此**本卡不实施**。

### 5.3 结论

**在当前公开企业开发归档的口径下，减少重复只读调用无可测收益。** 现有机制已覆盖同授权、同参数、同快照、同运行的成功证据复用，并明确不复用失败。记录为阴性结论，不修改产品。

## 6. 探索目标（仅探索，未证实，不承诺）

若后续另开卡实施延迟优化，先按同口径配对评估：

- **主目标（探索性）**：与基线相比，同口径配对 P50 降低 15%，且 P95 不增加。
- **零退化约束**：逐例正确答复、正确拒绝、权限阻断、证据绑定与审计字段均零退化；失败/重试语义不变（仍不复用失败）。
- **同口径要求**：相同数据集与 case 集合、相同模型/provider/版本、相同业务快照、相同预算（模型调用/工具调用/wall budget）、相同评分器与分位算法；不得混用 036 或其他管线的数字。
- **样本量限制**：dev E0/E1 n=4、reliability E1/E2 n=6、E2-no-retry n=2；样本量不足以做总体推断或 SLA 承诺。P50 降 15% 在 n=4 上极易被单个样本左右，任何结果都必须标为探索性并保留原始样本记录。
- **排期**：优化实现、瓶颈定位（如同源阶段计时）与上述配对验证均需另开卡审批；本卡不宣称已优化、不宣称降幅、不宣称已定位瓶颈。

## 7. 验证与测试

新增 `tests/unit/test_latency_profile.py`，不调用真实模型、不访问数据库、不联网：

- 用合成样本验证 `evaluate.summarize` 的 P50 为 `statistics.median`（偶数样本取中间两值均值）、P95 为最近秩、权限拒绝样本不计入延迟、partial/incomplete 计入延迟；
- 用合成样本验证 `evaluate_reliability.summarize` 使用 `response_ms`、排除权限拒绝、纳入故障样本；
- 复制两份归档的 `config.json`/`samples.jsonl` 到临时目录后重算，断言与归档 `metrics.json` 完全一致（验证本文所有归档 P50/P95 数字）；
- 断言归档 26 条样本中没有重复成功只读调用，唯一重复调用是 E2 `inventory-transient` 的失败重试；
- 用合成时钟（`FakeClock`）验证 `CoordinatedRun.remaining()`、`bounded()` 的 wall budget 耗尽语义，以及 `_journaled` 的“成功证据复用、失败不复用、重试睡眠受剩余预算限制”和 `execution_key` 对 thread/run/snapshot/tool/args 的绑定。

本地执行环境：`.venv` Python 3.11.15，`uv 0.11.10`，断网（`--offline`），`UV_CACHE_DIR=/tmp/uv-cache`。

实际执行命令与结果：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_latency_profile.py
3 passed, 8 skipped
```

说明：本卡环境离线且默认 `uv run` 未安装可选 `agent` extra（`langgraph`），依赖 `langgraph` 的 8 个用例按仓库惯例 `pytest.importorskip("langgraph.graph")` 跳过；不依赖 `langgraph` 的 3 个统计/归档用例实跑通过。为本地实跑剩余耗时与重试用例，另用离线缓存中的 `langgraph 1.3.4`（非锁定的 `1.2.23`）通过 `PYTHONPATH` 执行：

```text
$ PYTHONPATH="<离线缓存中的 langgraph 及依赖目录>" .venv/bin/python -m pytest -q tests/unit/test_latency_profile.py
11 passed
```

该次本地实跑证明用例逻辑与剩余耗时/重试口径通过；**锁定版本 `langgraph==1.2.23` 下的完整执行仍待 CI（`uv run --locked --extra agent pytest -m 'not live'`）核实**。

本地另已执行：

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv lock --check --offline
Resolved 103 packages in 1ms
$ UV_CACHE_DIR=/tmp/uv-cache uv build --wheel --offline --out-dir /tmp/ea034-dist
Successfully built /tmp/ea034-dist/enterprise_rag-1.0.0-py3-none-any.whl
```

本机 Docker 不可用（`docker info` 失败），因此 `release-containers` job（双应用构建、启动与认证冒烟）未在本地执行；`test` job 与 `release-containers` job 均需由 runner/CI 在同一候选 SHA 上全量实跑核实。

## 8. 扫描与红线自查

- 未扫描 `data/`、未触碰 holdout；只打开了本卡明确的开发归档路径（`docs/evaluation_runs/enterprise/...`、`docs/evaluation_runs/022-rag-abcd-schema/...`）、相关源码与文档。
- 未读写 `~/.codex` 或任何密钥文件；diff 中无 API Key、密码、令牌或敏感业务数据。
- 未联网、未调用真实模型/Ollama/数据库；测试使用合成数据与合成时钟。
- 文件范围仅新增 `docs/enterprise/ea-034-latency-profile.md` 与 `tests/unit/test_latency_profile.py`；未改产品代码、评测归档、依赖、锁文件或历史数据。
- 未合并 main、未推送；候选提交由 runner 在 `sol/ea-034-latency-profile` 分支自动提交/推送。

## 9. 风险与未核实项

- **未实施优化**：本卡不产生延迟收益，也不宣称已优化或已定位瓶颈。
- **分段未知**：E0/E1/E2 没有同源阶段计时，模型/检索/重排/审阅分项耗时均未知；036 分段属于不同管线，不可替代。
- **样本量小**：n=4/4/6/6/2，不能外推总体或生产 SLA；P50 降 15% 仅为探索目标。
- **锁定版本与双 job CI 待核实**：本地离线缓存缺少锁定的 `langgraph==1.2.23`，剩余耗时/重试用例是在缓存 `1.3.4` 下实跑通过；本机 Docker 不可用，`release-containers` job 未本地执行。锁定双 job CI（`test` 与 `release-containers`）需由 runner/CI 在同一候选 SHA 上全量执行并核实。
- **跨运行缓存未评估为瓶颈**：当前归档没有跨运行重复调用的延迟证据；如后续考虑跨运行缓存，需单独评估授权隔离、快照失效、失败不复用与证据绑定，不在本卡范围。
