# EA-031 评测证据与工具审计绑定核查

> 分支：`sol/ea-031-agent-evidence-binding`
> 基准：`9e05b9d6`（EA-030 合并归档后提交，与卡面 base 一致；完整 SHA 见回执）
> 日期：2026-12-26
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/evaluate.py`，新增 `tests/unit/test_agent_evidence_binding.py` 与本文件。未修改历史归档、业务接口、评测分母、依赖、锁文件或 CI。
> 贡献归属：本轮代码、测试与文档由 AI 按任务卡完成；用户确认任务范围与约束，尚未亲自复核或复现。

## 1. 本阶段实际实现

- 在 `evaluate.py` 新增显式映射 `EVIDENCE_TOOLS = {"sql": "sales_summary", "api": "inventory_status", "document": "warehouse_policy"}`，依据 `contracts.py` 中的真实工具契约。
- 修改 `_score` 的支持判定：同一条 `ToolAudit` 必须同时满足 `status == "ok"`、`evidence_id == item.evidence_id` 且 `tool == EVIDENCE_TOOLS[item.source_type]`，才把该来源计入 `supported_sources`。
- 将 `run()` 内对 `.agents.workflow` 常量的导入改为函数内局部导入（仅改变导入时机，不改变运行行为），使纯离线评分路径 `_score`/`summarize` 可在未安装 `langgraph` 的基础依赖环境中直接导入并实测。这是为满足卡面「真实 `_score`」与「不临时安装依赖」要求而做的工程决定，由 AI 提议。
- 未修改内容/数值/引用校验、权限阻断判定、`complete` 条件、评测分母与报告格式；`evaluate_reliability.py` 复用 `_score`，行为随本修复一致收紧。

## 2. 修前误判复现（红）

用真实 `_score` 对字段齐全的合成总览报告（sql/api/document 三来源均有效、工具名正确、基线得分 `passed=True`）逐来源仅替换对应成功审计的 `tool` 为另一合法工具（保留 evidence_id、数据、章节与其他字段）：

| 来源 | 正确工具 | 替换为 | 修前 `supported_sources` | 修前 `passed` |
| --- | --- | --- | --- | --- |
| sql | sales_summary | inventory_status | api, document, sql | true（误判） |
| api | inventory_status | warehouse_policy | api, document, sql | true（误判） |
| document | warehouse_policy | sales_summary | api, document, sql | true（误判） |

同时复现「失败的正确工具 + 成功的错误工具」拼接：`status=failed` 的正确工具审计与 `status=ok` 的错误工具审计指向同一 evidence_id 时，修前仍计为支持。

红跑命令与结果（修复前，已含上述局部导入改动）：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_evidence_binding.py
```

- 退出码：1
- 结果：`7 failed, 15 passed, 1 skipped`
- 失败项：`test_wrong_tool_name_does_not_support_source[sql|api|document]`、`test_failed_correct_tool_and_ok_wrong_tool_do_not_combine[sql|api|document]`、`test_reused_evidence_requires_matching_tool`
- 跳过：`test_reliability_archive_summarize_recomputes_identical_files`（`No module named 'langgraph'`）

## 3. 修复后验证（绿）

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_evidence_binding.py
```

- 退出码：0
- 结果：`22 passed, 1 skipped`
- 跳过项：`test_reliability_archive_summarize_recomputes_identical_files`（缺 `langgraph.graph`，skip 不计通过）

覆盖项：

- 每种来源错配工具后该来源被剔除、完整成功为假、其余两个有效来源保留。
- 失败的正确工具与成功的错误工具不能拼接通过。
- 合法重试：先失败后正确工具成功、先错误工具成功后正确工具成功均可恢复支持。
- 已有复用证据：`reused=True` 且工具匹配仍支持；工具错配则剔除。
- 权限阻断路径：`denied` 且 `model_calls=0` 等条件仍通过；`model_calls=1` 仍判失败。
- 内容/数值/引用校验保留：SQL 哈希/章节金额/参数、API endpoint/章节可用量/数据、制度原文回查/章节文本/哈希共 9 项篡改均不被支持。

## 4. 归档复算（临时副本，不改原件）

### 4.1 E0/E1 开发归档 `docs/evaluation_runs/enterprise/enterprise-dev-20261120`

- 在 `tmp_path` 复制归档后调用真实 `evaluate.summarize` 复算：`metrics.json`、`report.md`、`failures.md` 与归档逐字节一致；原件字节未变。
- 关键指标：E0 任务成功 1/4、权限阻断 1/1；E1 任务成功 4/4、权限阻断 1/1。

### 4.2 可靠性归档 `docs/evaluation_runs/enterprise/enterprise-reliability-20261120`

- 逐行用真实 `evaluate._score` 复算并核对归档 `metrics.json`：
  - E1：任务成功 4/6、权限阻断 1/1、永久故障安全保留 1/1
  - E2：任务成功 5/6、权限阻断 1/1、永久故障安全保留 1/1
  - E2-no-retry：任务成功 0/2、权限阻断 0/0、永久故障安全保留 1/1
- 16 行归档中每条 ok 审计的工具名与证据来源均匹配，修复未改变任何归档得分。
- 完整 `evaluate_reliability.summarize` 临时副本复算测试因本地缺 `langgraph.graph` 跳过（skip 不计通过），待同版 CI 实跑核验。

## 5. 回归实跑（断网，基础依赖）

环境：Python 3.11.15，`uv 0.11.10`，`UV_CACHE_DIR=/tmp/uv-cache`；未联网安装、未临时安装、未改 `uv.lock`。

| 测试 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| EA-031 专项 | `uv run pytest -q tests/unit/test_agent_evidence_binding.py` | 0 | 22 passed, 1 skipped |
| EA-029 专项 | `uv run pytest -q tests/unit/test_agent_reliability_audit.py` | 0 | 9 passed, 2 skipped |
| EA-030 专项 | `uv run pytest -q tests/unit/test_reliability_group_config.py` | 0 | 4 skipped |
| 通用评测 | `uv run pytest -q tests/unit/test_evaluation.py` | 0 | 12 passed |

跳过项均因本地缺少 `langgraph`（agent extra），未计为通过。

锁定 extra 离线尝试（未联网、未临时安装、未改锁）：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q tests/unit/test_agent_evidence_binding.py
```

- 退出码：1；缓存缺 `streamlit==1.67.0` wheel，依赖解析阶段失败。
- `--extra agent` 单独尝试：退出码 1；缓存缺 `pyarrow==26.0.1` cp311 macOS arm64 wheel。

## 6. 技术决策

- **采用**：在 `evaluate.py` 内维护显式 `source_type -> tool` 映射，并在 `_score` 中要求同一条 ok 审计同时匹配 `evidence_id` 与正确工具名。
- **替代方案**：
  1. 仅按 `evidence_id` 与审计顺序推断工具——不可靠，重试/错配场景会误判。
  2. 从 `workflow.TOOLS` 反向推导来源映射——需要导入 `langgraph` 且耦合运行时注册表；映射关系由 `contracts.py` 的契约固定，显式表更清晰、可离线测试。
- **选择依据**：工具名是 `contracts.py` 中的公开契约；显式映射最小、可审计、无运行时依赖。
- **局限**：映射表需在新增来源类型时同步维护（当前仅 sql/api/document 三类，均由 `_score` 分支穷尽处理）。
- **决策归属**：修复方案与局部导入调整由 AI 提议并实施；任务范围与红线由用户/任务卡确认。

## 7. 风险、局限与未核实项

- 本地缺少 `langgraph`（agent extra 缓存不完整），以下项**未核实**：
  - `evaluate_reliability.summarize` 临时副本逐字节复算；
  - 同版 CI 两项 job（`test` 与 `release-containers`）对专项、029、030、`test_evaluation` 的全实跑结果；
  - 真实模型/服务/数据库重跑（本卡明确禁止）。
- 合成夹具仅覆盖三类来源与三类工具契约，不代表真实模型输出分布。
- 修复只收紧证据绑定，不改变评测分母、任务成功定义、权限阻断定义或报告口径。
- 未发现历史归档数值冲突，无需单报异常偏差。
- 提交前对完整 diff 运行等价敏感模式自查（短横线前缀长标识、代码托管令牌前缀、云访问密钥前缀、私钥标题词、通用唯一标识符与长十六进制字面量），结论 0 命中；扫描命令未写入 diff。

## 8. 复现与后续接手

- 离线复现（基础依赖）：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_agent_evidence_binding.py`。
- 具备 agent extra 的环境（CI 或缓存完整时）运行同命令可执行全部 23 项（含可靠性归档 `summarize` 临时副本复算）。
- 适合用户亲自做的小改动：在合成夹具中把某条成功审计的 `tool` 改为另一合法工具，观察 `supported_sources` 与 `passed` 变化；或复制一份归档到临时目录后手工重算并对照 `metrics.json`。
