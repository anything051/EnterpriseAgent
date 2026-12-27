# EA-041 评分记录来源错位修复交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-041-evaluation-record`
基准：`07d1bb1`（父链：`07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：仅修改 `orchestration/evaluate.py` 与对应单测，并新增本交接文档；断网合成，不修改历史评测归档、依赖或锁文件。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户确认方向优先级与连续推进，任务卡约束及拆分属团队，未记录用户逐卡确认或亲自实现。

## 1. 本阶段实际实现

- 在 `src/enterprise_rag/apps/enterprise_agent/orchestration/evaluate.py` 新增 `_matched_sql_outcome`，按 `_rows_match` 选择首个 `status == "ok"`、`data` 为字典且行匹配的 `business_sql` outcome。
- `_evidence_checks` 与 `_score_case` 共用该匹配函数：评分继续表示“任一 ok business_sql 命中”，记录字段 `sql` 与 `actual_rows` 改为同时取首个命中项。
- 未命中或 `expected_rows is None` 时沿用首条 `business_sql` 诊断；没有 `business_sql` 时继续返回空值。命中项缺少 `sql` 或 `rows` 时不从其他 outcome 拼接。
- 评分布尔值、`sql_attempts` 全量求和、`error_codes` 全量收集、`_summarize_system` 聚合逻辑和历史归档均未改变。
- 新增 `tests/unit/test_evaluation_record.py` 覆盖 035 矩阵及多次命中、空预期、非字典、无匹配、无对照、混合工具和聚合回归；同步更新 `tests/unit/test_sql_score_provenance.py` 中 3 处旧来源断言与测试名。

## 2. 入口与调用链

1. 评测入口 `orchestration/evaluate.py::evaluate` 分别运行 031 `ToolCallingAgent` 基线与 032 `MultiAgentOrchestrator`。
2. 两臂结果都进入 `_score_case`；`_score_case` 调用 `_evidence_checks` 计算 `sql_execution_correct`、`evidence_correct` 与 `end_to_end_correct`。
3. `_evidence_checks` 和 `_score_case` 都调用 `_matched_sql_outcome`，确保“判定命中的 outcome”和“记录的 outcome”同源。
4. `_score_case` 输出 `sql`、`actual_rows`、`sql_attempts`、`error_codes` 等字段；`_summarize_system` 只消费布尔评分与调用计数，不读取来源字段。

## 3. 技术决策

- **采用方案**：抽取共享的 `_matched_sql_outcome`，评分与记录都调用它；无命中时回退到首条 `business_sql`。
- **替代方案**：在 `_score_case` 内复制遍历匹配逻辑。该方案容易再次出现判定与记录不一致，因此未采用。
- **边界选择**：只有 `status == "ok"` 且 `data` 为字典的 `business_sql` 可参与匹配；非字典 data 不抛错、不命中，并在无匹配回退时按空字典处理。
- **缺字段选择**：命中项缺少 `sql` 或 `rows` 时保留 `None`，不从其他 outcome 拼接，保持“同一来源”契约。
- **决策归属**：修复口径来自任务卡；具体共享函数抽取由 AI 提议并实现。

## 4. 新旧样例核对

使用合成 `ToolOutcome` 对修复前后的来源字段做逐项核对，评分、尝试计数和错误码保持不变：

| 场景 | 修复前 `sql` / `actual_rows` | 修复后 `sql` / `actual_rows` | 判定与诊断 |
| --- | --- | --- | --- |
| 首错后对 | `SELECT wrong` / `count=2` | `SELECT right` / `count=3` | `True`；`sql_attempts=3`；错误码不变 |
| 首失败后对 | `SELECT broken` / `None` | `SELECT right` / `count=3` | `True`；`error_codes=["sql_failed"]` 不变 |
| 非字典后命中 | `None` / `None` | `SELECT right` / `count=3` | `True`；不再因首条 data 非字典丢失命中来源 |
| 首对后错、单条、多次命中 | 首条匹配项 | 首条匹配项 | 保持不变 |
| 均错、无匹配、无对照 | 首条 `business_sql` | 首条 `business_sql` | 保持不变 |
| 空预期、缺字段 | 首条 `business_sql` | 首条 `business_sql` | 保持不拼接字段 |
| 无业务项 | `None` / `None` | `None` / `None` | 保持不变 |

历史 032 归档未改动；`tests/unit/test_032_sql_analysis.py` 继续通过，归档汇总对账结果保持不变。

## 5. 运行与测试

环境：macOS，CPython 3.11.15，uv 0.11.10；先按 040 的既有口径执行 `UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent` 还原 `.venv`，未连接数据库、模型、外部服务或网络。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run pytest -q tests/unit/test_evaluation_record.py tests/unit/test_sql_score_provenance.py` | `24 passed, 3 warnings in 0.22s` |
| `UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run pytest -q tests/unit/test_evaluation_record.py tests/unit/test_sql_score_provenance.py tests/unit/test_multi_agent_orchestration.py tests/unit/test_032_sql_analysis.py tests/unit/test_tool_calling_text2sql.py tests/unit/test_text2sql_mainline.py tests/unit/test_evaluation.py` | `102 passed in 3.10s` |
| 首次 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 624 passed, 40 skipped, 5 deselected, 10 subtests passed in 47.75s`；失败为既有 CourseRAG Streamlit AppTest 15 秒超时 |
| 单测复跑 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.97s` |
| 再次 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q -m 'not live'` | `625 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 23.29s` |
| `git diff --check` | 通过，无空白错误 |
| 变更文件密钥模式自查 | 0 命中 |

全量中 40 个 skip 均因未配置迁移后测试数据库；5 个 deselected 为显式 `live` 标记。首次 AppTest 超时与 040 已记录现象一致，单独复跑和全量复跑均通过，未修改无关用例。

## 6. 问题与风险

- 未验证真实数据库、真实模型或 live 评测；本卡为断网合成，不能据此声称线上准确率变化。
- 同版双 job（CI `test` 与 `release-containers`）未在本地实跑；需由 runner 推送后核实，当前标**未核实**。
- 首次全量出现一次既有 CourseRAG AppTest 超时，复跑通过；仍属于上游测试稳定性风险，本卡未处理。
- `sql_attempts` 仍汇总全部 `business_sql` outcome，而 `sql` / `actual_rows` 记录首个命中项；两者口径不同但符合本卡要求，未新增来源说明字段。

## 7. 后续接手

1. 阅读顺序：`orchestration/evaluate.py::_matched_sql_outcome` → `_evidence_checks` → `_score_case` → `tests/unit/test_evaluation_record.py`。
2. 复现：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_evaluation_record.py`。
3. 适合用户亲自做的小改动：为 `sql` / `actual_rows` 增加命中索引或 outcome call_id 来源字段；在真实数据库可用时复跑 032 评测并比较新旧归档。

## 8. 个人贡献账本

- **AI 已完成**：评分来源修复、共享匹配函数、15 项新专项测试、3 处旧回归断言更新、专项/相关回归/非 live 全量运行、历史归档对账验证、变更扫描与本文件。
- **用户已亲自完成**：本卡未记录用户亲自编写代码、运行测试或复核实验。
- **计划用户以后完成**：复核本文件与 diff，在考试后按第 7 节复现并选择是否扩展来源字段。

## 9. 回执信息

- 基准短 SHA：`07d1bb1`
- 父链：`07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/orchestration/evaluate.py`；修改 `tests/unit/test_sql_score_provenance.py`；新增 `tests/unit/test_evaluation_record.py`；新增 `docs/handoff/041-evaluation-record.md`
- 未验证边界：真实数据库/模型、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
