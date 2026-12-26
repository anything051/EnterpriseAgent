# EA-035 SQL 评分来源一致性核查（断网合成，仅测试与文档）

> 分支：`sol/ea-035-sql-score-provenance`
> 基准：`e8dfa74`（EA-034F 最终候选；父链 `e8dfa74 ← 112d4bd ← 6e2e739 ← 72e7c25 ← caa3a70 ← b9e0448 ← 973e4a5`）
> 日期：2026-12-26
> 范围：仅新增 `tests/unit/test_sql_score_provenance.py` 与本文件，并校正 `docs/enterprise/ea-033-text2sql-mainline.md` 的评分简述；不改产品代码、评分语义、历史归档、依赖或锁文件；断网合成。
> 贡献归属：AI 按任务卡完成代码核查、合成测试、文档与本地验证；用户确认任务范围与安全红线，尚未亲自复核或复现。

## 1. 结论

1. **评分判定与记录来源在函数契约层面存在不一致。** `src/enterprise_rag/apps/enterprise_agent/orchestration/evaluate.py` 的 `_evidence_checks` 对任一成功的 `business_sql` outcome 行匹配即判 `sql_execution_correct=True`；`_score_case` 却固定取 outcomes 中第一条 `business_sql` 记录 `sql` 与 `actual_rows`，且不检查该条 status 是否成功。
2. **“首错后对”“首失败后对”会出现展示来源与评分依据错位。** 此时 `sql_execution_correct` 与 `end_to_end_correct` 为 True，但 `sql` / `actual_rows` 来自第一条错误或失败 outcome。`sql_attempts` 则是所有 `business_sql` outcome 的 `attempts` 之和，与单条展示字段来源不同。
3. **当前 032 多 Agent 臂不可达。** `INTENT_TOOLS` 每个意图内工具名唯一，`ExecutionAgent.execute` 对每个工具只调用一次，因此单题最多产生 1 个 `business_sql` outcome。
4. **032 基线臂（031 `ToolCallingAgent`）可达。** 基线在 `orchestration/evaluate.py` 中以 `max_rounds=1, max_calls=4` 构造；单次 planner 消息若返回多个 `business_sql` tool_calls，会生成多个 outcome，而 `_score_case` 同时服务基线臂与多 Agent 臂。
5. **工具内部 repair 不产生多个 outcome。** `Text2SQLService.query` 在单次调用内最多 repair 一次，最终仍是一个 `Text2SQLResult` / 一个 `ToolOutcome`（`attempts=2`、`repair_count=1`）。
6. **不把合成错例写成历史事故。** 历史 032 归档只记录聚合 `tool_calls` / `sql_attempts`，未记录逐工具 outcome 列表，无法确认历史运行是否出现过同题多 `business_sql`；本卡只报告函数级偏差与可达性，不在本卡修产品。

## 2. 入口与代码路径

| 位置 | 行为 |
| --- | --- |
| `orchestration/evaluate.py::_evidence_checks` | `expected_rows is not None` 时遍历所有 `business_sql` outcome，任一 `status == "ok"` 且 `_rows_match(rows, expected_rows)` 即 `sql_correct=True` |
| `orchestration/evaluate.py::_score_case` | `business = next(item for item in outcomes if item.tool_name == "business_sql")`，取首条记录 `sql` / `actual_rows`，不看 status |
| `orchestration/evaluate.py::_sql_attempts` | 汇总所有 `business_sql` outcome 的 `attempts` |
| `orchestration/orchestrator.py::_execute` → `agents.py::ExecutionAgent.execute` | 按 `INTENT_TOOLS` 元组顺序每工具执行一次 |
| `orchestration/evaluate.py::evaluate` | 基线臂使用 `ToolCallingAgent(max_rounds=1, max_calls=4)`，多 Agent 臂使用 `MultiAgentOrchestrator`；两臂均调用 `_score_case` |
| `tool_calling/text2sql.py::Text2SQLService.query` | 单次 `query` 内“生成 → 静态校验 → 执行失败最多 repair 一次”，返回单个 `Text2SQLResult` |

## 3. 合成场景矩阵

全部用例使用真实 `_score_case` / `_evidence_checks` 与合法 `ToolOutcome`，输入为合成数据；`expected_rows = [{"count": 3}]`，`selected_tools = ["business_sql"]`，`refused=False`。

| 场景 | outcomes（按顺序） | `sql_execution_correct` | `sql` / `actual_rows` 记录来源 | 测试 |
| --- | --- | --- | --- | --- |
| 首错后对 | ok 行 `count=2`（`SELECT wrong`）→ ok 行 `count=3`（`SELECT right`） | True | 第一条错误 outcome | `test_first_wrong_then_right_scores_correct_but_records_first_outcome` |
| 首失败后对 | failed（`sql_failed`，`SELECT broken`）→ ok 行 `count=3` | True | 第一条失败 outcome | `test_first_failed_then_right_scores_correct_and_records_failed_outcome` |
| 首对后错 | ok 行 `count=3` → ok 行 `count=2` | True | 第一条正确 outcome（一致） | `test_first_right_then_wrong_keeps_correct_judgement_and_first_provenance` |
| 均错 | ok 行 `count=1` → ok 行 `count=2` | False | 第一条错误 outcome | `test_all_wrong_scores_false_and_records_first_outcome` |
| 单条 | ok 行 `count=3` | True | 唯一 outcome（一致） | `test_single_outcome_judgement_and_provenance_agree` |
| 无 SQL | 仅 `knowledge_search`，`expected_rows=None` | None | `sql=None`、`actual_rows=None` | `test_no_sql_outcome_is_none_without_expected_rows_and_false_with_expected_rows` |
| 无 SQL 但期望行 | 仅 `knowledge_search`，`expected_rows` 非空 | False | `sql=None`、`actual_rows=None` | 同上 |

补充断言：

- 首错后对场景中两条 outcome 的 `attempts` 为 1 与 2，`sql_attempts` 为 3，证明该字段按全部 outcome 聚合。
- 首失败后对场景中 `error_codes` 为 `["sql_failed"]`，但 `sql` 仍取失败 outcome 的 `SELECT broken`。

## 4. 内部 repair 与多 outcome 的可达性

1. **内部 repair（单 outcome）**：`test_internal_repair_stays_in_one_outcome` 用真实 `ToolRegistry` + 返回 `attempts=2, repair_count=1` 的合成 `Text2SQLService` 替身，确认一次 `registry.execute` 只产生一个 `ToolOutcome`，`sql_execution_correct`、`sql`、`actual_rows` 来源一致。
2. **多 Agent 臂（当前不可达）**：`test_multi_agent_execution_path_emits_at_most_one_business_sql_outcome` 断言 `INTENT_TOOLS` 每个意图内无重复工具名、`business_sql` 最多出现一次，并用 `ExecutionAgent` + 计数替身确认 `("business_sql", "knowledge_search")` 只执行一次 `business_sql`。
3. **基线臂（可达）**：`test_baseline_agent_can_produce_multiple_business_sql_outcomes` 用真实 `ToolCallingAgent(max_rounds=1, max_calls=4)` 与返回两个 `business_sql` tool_calls 的合成 planner，实际产生 2 个 `business_sql` outcome；随后 `_score_case` 判定 `sql_execution_correct=True` 但记录第一条 `SELECT wrong` 与 `count=2`。
4. **历史归档口径**：`docs/evaluation_runs/enterprise/032-multi-agent/{strong-model,local-qwen3.5-9b}/cases.json` 只保存聚合 `tool_calls`、`sql_attempts` 与 `sql` / `actual_rows`，不含逐工具 outcome 列表；多 Agent 臂混合题 `tool_calls=2` 对应 `business_sql` + `knowledge_search`，基线臂未记录逐工具名称，无法区分是两工具各一次还是重复 `business_sql`。因此“历史是否实际发生同题多 `business_sql`”**未核实**，本卡不据此声称历史事故。

## 5. 偏差单报（本卡不修）

- **偏差**：`_evidence_checks` 采用“任一成功 outcome 匹配”，`_score_case` 采用“首条 outcome 记录来源”。两者在首条非匹配/失败、后续匹配时不一致。
- **影响面**：`sql` 与 `actual_rows` 展示字段可能不对应真正满足评分的那条 outcome；`sql_execution_correct` 与 `end_to_end_correct` 布尔判定仍按“任一匹配”执行，未发现判定方向被反转。`sql_attempts` 为全量聚合，口径与单条来源不同。
- **当前可达性**：032 多 Agent 臂不可达；032 基线臂在 planner 单轮返回多个 `business_sql` 时可达。
- **处置**：按任务卡只单报，不修改 `orchestration/evaluate.py` 或评分语义；后续如需修复，应另开卡明确“记录命中 outcome”或“记录全部 outcomes”的产品口径并补回归。

## 6. EA-033 评分简述校正

原 `docs/enterprise/ea-033-text2sql-mainline.md` 第 5 点写作“031/032 以 `expected_tools`、`expected_rows` 严格行匹配与 `gold_sql` 评 Text2SQL”。核对代码后校正为：

- 031 `tool_calling/evaluate.py` 用 `gold_sql is not None` 判定哪些题计入 SQL 样本；执行正确性为 `business_data.status == "ok"` 且 `_rows_match(actual_rows, expected_rows)`。
- 032 `orchestration/evaluate.py` 用 `expected_rows is not None` 判定哪些题计入 SQL 样本；`_evidence_checks` 以任一成功 `business_sql` 行匹配 `expected_rows` 判定。
- 两者均不比较 SQL 文本，`gold_sql` 在 031 只用于样本口径判断。

## 7. 运行与测试

环境：macOS 本地，Python 3.11（uv 管理 `.venv`），uv 0.11.10，断网离线缓存 `/tmp/uv-cache`。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv lock --check --offline` | 退出码 0，`Resolved 103 packages` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_score_provenance.py` | `9 passed in 0.06s` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_score_provenance.py` | `9 passed in 0.08s` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_score_provenance.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_text2sql_mainline.py` | `51 passed in 0.41s` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit` | `494 passed, 52 skipped in 17.82s`；52 项均因基础环境未装 `langgraph.graph` 跳过，未计入通过 |
| `UV_CACHE_DIR=/tmp/uv-cache uv build --wheel --offline --out-dir /tmp/ea035-dist-20261226` | 成功构建 `enterprise_rag-1.0.0-py3-none-any.whl` |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_sql_score_provenance.py` | 未进入 pytest：离线缓存缺 `pyarrow==26.0.1`（`streamlit` 依赖） |

锁定双 job CI（`test` 带 `--extra course --extra agent`、`release-containers`）未在本地完整实跑；候选 SHA 上的 CI 结果由 runner 推送后核实，当前标**未核实**。

## 8. 风险与未核实项

- **未核实**：历史 032 运行是否实际出现同题多个 `business_sql` outcome；归档字段不足以判断。
- **未核实**：锁定 extra 组合与双 job CI；本地断网缺 `pyarrow==26.0.1`，未在本地执行 `release-containers`。
- **风险**：基线臂在 planner 返回重复 `business_sql` 时可能触发展示来源错位；当前多 Agent 臂结构上不会触发。该风险只影响归档字段的展示来源，不影响 `sql_execution_correct` 的任一匹配判定。
- **未改动**：产品代码、评分语义、历史归档、依赖与锁文件均未修改。

## 9. 后续接手

1. 阅读顺序：`orchestration/evaluate.py::_evidence_checks` → `_score_case` → `_sql_attempts` → `agents.py::ExecutionAgent.execute` → `tool_calling/agent.py::ToolCallingAgent.run` → `tool_calling/text2sql.py::Text2SQLService.query`。
2. 复现：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_score_provenance.py`。
3. 适合用户亲自做的小改动（另开卡）：
   - 将 `_score_case` 的 `sql` / `actual_rows` 改为记录满足 `_rows_match` 的那条 `business_sql` outcome，并补“首错后对”回归；
   - 为 `sql_attempts` 与展示字段补充来源说明字段，区分“评分命中 outcome”与“全部 attempts 聚合”。

## 10. 个人贡献账本

- **AI 已完成**：代码路径核查、可达性分析、`tests/unit/test_sql_score_provenance.py`（9 项合成测试）、本文件、EA-033 评分简述校正、本地离线验证。
- **用户已亲自完成**：仅确认任务方向与安全红线；未亲自复核代码或复现测试。
- **计划用户以后完成**：按第 9 节复现测试并决定是否另开卡修复展示来源偏差。

## 11. 回执信息

- 基准短 SHA：`e8dfa74`（完整 40 位 SHA 见执行回执消息；正文按扫描规则只写短 SHA）
- 父链：`e8dfa74` ← `112d4bd` ← `6e2e739` ← `72e7c25` ← `caa3a70` ← `b9e0448` ← `973e4a5`
- 候选完整 SHA：待 runner 密钥扫描并自动提交后生成（执行方不提交、不推送）
- diff 清单：新增 `tests/unit/test_sql_score_provenance.py`；新增 `docs/enterprise/sql-score-provenance.md`；修改 `docs/enterprise/ea-033-text2sql-mainline.md`（仅第 5 点评分简述）
