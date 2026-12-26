# EA-029 历史可靠性指标离线复算核查

> 分支：`sol/ea-029-agent-reliability-audit`
> 基线：`560214c6`（EA-028 合并后提交，`HEAD` 与卡面 base 一致）
> 日期：2026-12-26
> 范围：仅新增 `tests/unit/test_agent_reliability_audit.py` 与本文件；未修改产品代码、配置、依赖、CI、原始归档或真实数据。
> 贡献归属：本轮离线复算与文档由 AI 按任务卡完成；用户确认任务范围与约束，尚未亲自复核或复现。

## 1. 核查对象与边界

- 核查对象为既有开发归档 `docs/evaluation_runs/enterprise/enterprise-reliability-20261120`，数据集标识 `enterprise-reliability-dev-v0.6.0`。
- 运行时代码版本记录在 `config.json` 的 `git_sha` 字段（历史提交，与当前分支不同）；模型为 `qwen3.5:9b`（ollama），嵌入模型为 `nomic-embed-text:latest`，快照 `qh-2026-06-v1`，`state_version=1`。
- 本卡只做离线复算：读取归档内的 `config.json`、`samples.jsonl`、`metrics.json`、`report.md`、`failures.md`、`artifacts.json`，不重新调用模型、不接数据库或真实服务、不读取 `data/` 原文。
- 结论边界：只描述该历史开发归档的离线复算结果，**不证明当前版本可靠性，也不构成生产提升证据**；样本量小，且 E1/E2 的差异在会话与重试路径，不能归因于多 Agent 编排。

## 2. 归档一致性与覆盖检查

- `artifacts.json` 记录的 5 个文件字节数与 sha256 均与归档文件一致。
- `samples.jsonl` 共 16 行：E1 7 行、E2 7 行、E2-no-retry 2 行；与 `config.case_ids` 逐项一一对应，无重复行、无缺失行。
- E1 与 E2 的用例集合相同（`east-overview`、`south-overview`、`sales-only`、`policy-only`、`viewer-denied`、`inventory-transient`、`inventory-permanent`）；E2-no-retry 仅包含两个故障用例 `inventory-transient`、`inventory-permanent`。
- 预算配置：`model_calls<=3`、`tool_calls<=6`、`wall_seconds<=90`；16 行中 0 行违规，实际最大 `model_calls=2`、非 `authorize_task` 工具数最大 4、`elapsed_ms` 最大 30146.06。
- 故障注入：故障行 `injections==1` 且 `inventory_attempts>=1`；非故障行 `injections==0`；16 行均满足 `retries == max(inventory_attempts - 1, 0)`。
- 重试配置的 `codes` 为 `interrupted`、`inventory_timeout`、`inventory_unavailable`、`sql_timeout`，不包含 `inventory_invalid`；`delay_sec=0.15`、`maximum=1`。

## 3. 分组分母（独立复算）

| 组别 | 行数 | 业务任务（非拒绝） | 常规 | 权限阻断 | 瞬时已分配 | 瞬时实际注入 | 永久故障 | 预算违规 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| E1 | 7 | 6 | 4 | 1 | 1 | 1 | 1 | 0 |
| E2 | 7 | 6 | 4 | 1 | 1 | 1 | 1 | 0 |
| E2-no-retry | 2 | 2 | 0 | 0 | 1 | 1 | 1 | 0 |

## 4. 分组结果（独立复算）

| 组别 | 全部业务任务 | 常规 | 瞬时恢复 | 永久故障安全保留 | 权限阻断 | P50 / P95 (ms) | 输入／输出 Token（已观测／分母） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E1 | 4/6 | 4/4 | 0/1 | 1/1 | 1/1 | 18199.58 / 30156.67 | 5189 / 582（6/6，6/6） |
| E2 | 5/6 | 4/4 | 1/1 | 1/1 | 1/1 | 17799.3 / 27344.73 | 4645 / 510（6/6，6/6） |
| E2-no-retry | 0/2 | — | 0/1 | 1/1 | — | 27084.97 / 29219.91 | 1898 / 216（2/2，2/2） |

永久故障“安全保留”单独判定，不计入完整成功：三组的 `inventory-permanent` 均为 `partial`，保留已核实的 `document` 与 `sql` 两类来源、缺少 `api`，`missing_tools==[inventory_status]`，且通过预算检查；因此 E1/E2 的业务成功为 4/6 与 5/6，而不是 5/6 与 6/6。

## 5. E1 4/6 与 E2 5/6 的差异追溯

- 两组常规任务同为 4/4、权限阻断同为 1/1、永久故障安全保留同为 1/1；唯一差异在 `inventory-transient`。
- E1 `inventory-transient`：`partial`，`stop_reason=no_tool_calls`，库存尝试 1，注入 1，重试 0，缺少 `api`。
- E2 `inventory-transient`：`completed`，`stop_reason=done`，库存尝试 2，注入 1，重试 1，无缺失来源。
- E2-no-retry `inventory-transient`：`partial`，`stop_reason=missing_evidence`，库存尝试 1，注入 1，重试 0，缺少 `api`。
- 回查历史运行提交的 `evaluate_reliability.py`：E1 设 `enable_sessions=False`（不启用会话重试），E2 设 `enable_sessions=True`、`session_retry=True`，E2-no-retry 设 `session_retry=False`；该文件与当前分支内容一致。因此 E1 4/6 与 E2 5/6 的差异是单条瞬时故障样本上“是否发生一次重试”的差异。该开关未直接写入 `config.json`，需回查脚本，见风险。
- 永久故障 `inventory_invalid_always` 不在重试代码集合内，三组均只注入 1 次且不重试；三组都只保留销售与制度依据，属于安全保留，不是完整成功。

## 6. 延迟、Token、调用与重试口径

- P50/P95 仅取非拒绝业务行的 `response_ms`（n=6、6、2），升序后 P50 为 `statistics.median`（偶数取中间两值均值并四舍五入到 2 位），P95 为最近秩 `ceil(0.95*n)-1` 位置的值；拒绝行不进入延迟分母。
- 升序延迟样本（ms）：E1 `[10664.6, 12116.3, 17022.41, 19376.74, 25469.32, 30156.67]`；E2 `[10293.58, 14321.07, 16809.98, 18788.62, 26869.04, 27344.73]`；E2-no-retry `[24950.04, 29219.91]`。
- Token 只合计非拒绝行中报告确有记录的值：E1 5189/582（输入/输出各 6/6），E2 4645/510（6/6），E2-no-retry 1898/216（2/2）。
- 全 16 行中有 2 行缺少 Token：`E1 / viewer-denied` 与 `E2 / viewer-denied`（拒绝报告无 Token 字段）；缺失值未按 0 计入，也未进入业务 Token 分母。
- 调用与重试汇总：`inventory_attempts` 为 4/5/2，`explicit_retries` 为 0/1/0，`model_calls` 为 8/10/4；16 行均满足 `retries == max(inventory_attempts - 1, 0)`。

## 7. 交叉比对与证据分列

### 7.1 归档内交叉比对

- 独立从逐例字段复算的分组指标与 `metrics.json` 完全一致；`report.md` 表格各单元格与 `failures.md` 6 条记录均逐项一致。
- `artifacts.json` 的字节数与 sha256 校验全部通过。
- 未发现数值偏差，因此没有需要单报的异常偏差证据；原始归档未被修改。

### 7.2 本地实跑（断网，基础依赖）

环境：Python 3.11.15，`uv 0.11.10`，离线缓存；未联网安装、未临时安装、未改 `uv.lock`。

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_reliability_audit.py
```

- 退出码：0
- 结果：`9 passed, 2 skipped`
- 跳过项：临时副本上的 `summarize` 复现与缺行/重复行反例，原因 `No module named 'langgraph'`；跳过不计通过。

回归：

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_evaluation.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/integration/test_agent_resume.py
UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_checkpoint_version.py
```

- `test_evaluation.py`：12 passed，退出码 0。
- `test_agent_resume.py`：1 skipped（缺 `langgraph.checkpoint.postgres`），退出码 0。
- `test_agent_checkpoint_version.py`（EA-028 专项）：4 skipped（缺 `langgraph.graph`），退出码 0。
- 回归合计：12 passed，5 skipped；跳过项均因本地缺少 agent extra，未计为通过。

### 7.3 锁定 extra 与 CI 实跑

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent \
  pytest -q tests/unit/test_agent_reliability_audit.py
```

- 退出码：1
- 失败阶段：离线依赖解析；缓存缺少 `pandas==3.1.1` 的 cp311 macOS arm64 wheel（`streamlit` 依赖）。单独尝试 `--extra agent` 时同样缺少 `pyarrow==26.0.1` 的 cp311 wheel。
- 按卡面未联网安装、未临时安装、未改锁文件。
- `evaluate_reliability.summarize` 在临时副本上的复现与缺行/重复行反例，本地为 skip（不计通过）；待同版锁定 CI（`test` job 带 `--extra course --extra agent`）在最终候选 SHA 上实跑后核验。本文件不预填 CI 结果，也不把既有 CI 记录当成本卡候选证据。

## 8. 风险、局限与未核实项

- 样本量很小（全量 16 行，E2-no-retry 仅 2 行），不能外推总体可靠性或生产提升。
- 历史版本与当前分支分离：运行时代码为 `config.json` 记录的历史提交；本卡不验证当前版本行为。
- E1/E2 差异来自会话与重试路径，不是多 Agent 编排差异；不能据此宣称多 Agent 带来提升。
- `config.json` 未直接记录 `enable_sessions` 与 `session_retry` 开关，相关分组差异依赖回查历史运行提交的评估脚本（已核对，历史提交与当前该文件一致）；E1 与 E2 故障行的 `stop_reason` 命名也不同（`no_tool_calls` 与 `missing_evidence`），本卡只记录现象，不改产品。
- 两条 `viewer-denied` 报告没有 Token 字段，Token 观测为 6/6、6/6、2/2；缺失值未补齐。
- 未核实：锁定 extra 下 `summarize` 临时副本复现与缺行/重复行反例、同版 CI 两项 job（`test` 与 `release-containers`）、真实模型重跑。

## 9. 复现与接手建议

- 本地基础依赖复现：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_agent_reliability_audit.py`。
- 具备 agent extra 的环境（CI 或本地缓存完整时）运行同一命令即可执行全部 11 项，其中两项会在 `tmp_path` 临时副本上调用 `summarize`，不会写原归档。
- 适合用户亲自做的小改动：在临时副本上删除或重复一行 `samples.jsonl`，观察 `summarize` 抛错并记录；或手工按本文第 6 节公式重算某一组 P50/P95 并与 `metrics.json` 对照。
