# EA-072 概览提交分项计时交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-072-overview-submit-breakdown`
基线：`2f80e6b5`（EA-071 终审候选，本 worktree 已检出该 SHA；本地 `main` ref 仍停在 `16680d42`，断网无法 fetch 核对远端合并，按卡面指定候选 SHA 开工并在回执如实说明）
父链（短 SHA，最近 8 个）：`2f80e6b5` ← `2f785577` ← `68de456f` ← `be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0`
范围：仅新增离线分项计时脚本、专项测试、独立脱敏实测归档与本交接；未修改产品代码、依赖、锁文件、种子、迁移、权限、演示文档或旧归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成脚本、专项测试、正式实测归档、聚焦回归、非 live 全量复跑、扫描与交接；任务卡方向、范围与红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **嵌套分项计时脚本**：新增 `scripts/overview_submit_breakdown.py`，复用 EA-071 的 `SampleSession` 与 `measure_session`（业务校验原样沿用），在**同一样本**内用同一单调钟测三层嵌套窗口：
  1. 外层：次轮 `生成报告` 点击至 AppTest 重跑返回（`duration_ms` / `click_to_rerun`）；
  2. 中层：该窗口内唯一提交 `PUT` 的进程内往返（`put_roundtrip_ms`）；
  3. 内层：该 `PUT` 内生产重试路径 `sessions.sleep` 的请求值（`retry_sleep_requested_ms`）与实耗（`retry_sleep_actual_ms`）。
- **测试侧包裹**：仅包裹 `httpx.Client.request` 与 `enterprise_rag.apps.enterprise_agent.agents.sessions.sleep`；wrapper 原样调用原实现、异常时 `finally` 恢复原函数、绝不跳过等待；不改产品代码。
- **逐条与分项校验**：每样本核验 PUT 恰好 1 次、正常组重试 sleep 0 次 / 持续失败组恰好 1 次、sleep 请求值等于 `sessions.RETRY_DELAY`（0.15 s）、实耗不小于请求值（容差 5 ms）、区间包含（sleep ⊆ PUT ⊆ 点击窗口）、逐条可加回（`residual_click + put_roundtrip = click_to_rerun`，`residual_put + retry_sleep_actual = put_roundtrip`）；任一分项校验失败计入测量失败并保留在分母。
- **分项独立汇总**：六个分项（click_to_rerun / put_roundtrip / retry_sleep_actual / retry_sleep_requested / residual_click / residual_put）各自用 `statistics.median` 与最近秩 P95 独立汇总，不对分位数做加减；配置与报告均明确 `no_quantile_arithmetic=true`。
- **沿用 EA-071 口径**：业务校验、预热各 3 另列、正式按轮转平衡交错各 30、失败保留分母、业务状态与测量失败分列；新测单列于独立归档，不读取、不拼接 EA-071 旧值（`new_measurement_only=true`、`ea071_values_reused=false`）。
- **正式实测结果（来源：`docs/evaluation_runs/enterprise/ea-072-overview-submit-breakdown-20261229-052741-c34d45a7/metrics.json` / `report.md`）**：
  - `normal`：30/30 有效，0 排除；click→rerun P50/P95 = 83.21/122.13 ms；PUT 往返 4.83/5.28 ms；sleep 实耗 0.00/0.00 ms；sleep 请求 0.00/0.00 ms；点击残差 78.38/117.27 ms；PUT 残差 4.83/5.28 ms；业务状态 `completed:30`；重试 sleep 次数 min/max = 0/0（总计 0）；PUT 次数 1/1（总计 30）。
  - `failure`：30/30 有效，0 排除；click→rerun P50/P95 = 274.79/351.14 ms；PUT 往返 170.80/217.58 ms；sleep 实耗 162.95/208.50 ms；sleep 请求 150.00/150.00 ms；点击残差 91.48/131.15 ms；PUT 残差 7.39/9.79 ms；业务状态 `partial_missing_inventory:30`；重试 sleep 次数 min/max = 1/1（总计 30）；PUT 次数 1/1（总计 30）。
  - 两组分项校验全部 30/30，最大点击/PUT 加回误差均 0.00 ms，测量失败 0、业务契约失败 0；预热各 3/3 有效且不计入统计。
  - 观察：`failure` 组请求 0.15 s 的 `sleep` 在本机实耗中位 162.95 ms（最小 150.65、最大 220.28 ms），说明请求值与实耗确有差异；这是本地固定退避，不是真实网络超时等待。
- **未完成/待验证**：runner 敏感扫描与自动提交后的候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证；本地 `main` ref 未与远端合并态核对（断网）。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_overview_submit_breakdown.py
   ```

2. 正式实测复现（默认自动分配新目录，拒绝覆盖旧归档与非空目录）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/overview_submit_breakdown.py --samples 30 --warmup 3
   ```

3. 演示/工作台聚焦回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_*.py tests/unit/test_workbench_*.py \
     tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_overview_submit_timing.py \
     tests/unit/test_overview_submit_breakdown.py \
     tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_timing.py \
     tests/unit/test_failure_timing.py tests/unit/test_history_report_binding.py \
     tests/unit/test_memory_rehearsal.py tests/unit/test_memory_locate_window.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`run_measurement` → `base.balanced_order` → `measure_breakdown_session`（`base.SampleSession` 建立同等初态、`breakdown_wrappers` 安装 PUT/sleep 包裹、`base.measure_session` 执行并沿用 EA-071 业务校验）→ `analyze_breakdown`（嵌套时长、包含、请求/实耗、加回）→ `merge_breakdown`（并入测量失败与分母）→ `summarize_group`（分项独立汇总）→ `build_config`/`build_metrics`/`build_report_md` → `write_archive`。
6. 关键文件：`scripts/overview_submit_breakdown.py`（新增）、`tests/unit/test_overview_submit_breakdown.py`（新增）、`docs/evaluation_runs/enterprise/ea-072-overview-submit-breakdown-20261229-052741-c34d45a7/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`）。
7. 数据流：每个样本独立创建进程内 FastAPI 应用、会话/记忆存储、AppTest 工作台、分析员登录、演示制度与会话；首轮 `2026-06-01` 华南 `C300` 不计时并校验成功；次轮 `2026-06-02` 华南 `C300` 分 `normal`/`failure` 两组计时；归档只保留耗时、布尔校验、计数与固定原因码，不含原始载荷、线程/运行/证据标识、令牌或敏感值。

## 3. 技术决策

- **复用而非复制 EA-071 校验**：通过 `import overview_submit_timing as base` 直接调用 `SampleSession`、`measure_session`、`summarize_values`、`balanced_order`、`GROUP_SPECS`，确保业务校验与统计口径和 071 完全一致（决策由 AI 提议，依据卡面“沿用 071 业务校验”）。
- **包裹层选在测试侧**：`httpx.Client.request`（已是 harness 的 redirect）与 `sessions.sleep`；原实现原样调用并在 `finally` 恢复，避免跳过等待或污染产品代码（依据卡面“仅测试侧包裹原样调用、异常恢复、不跳过等待”）。
- **三层共用同一时钟**：`BreakdownRecorder` 同时驱动外层 `outer_clock`（仅 2 次读取）与内部 `stamp`，保证包含关系与加回在同钟下可判定。
- **加回定义**：以 `residual_click = total - put`、`residual_put = put - sleep` 记录残差，使逐条样本可精确还原总时长；容差 1e-5 ms 仅吸收 6 位小数舍入（AI 工程决定）。
- **分项独立汇总**：不定义任何跨分项分位数运算，配置/报告显式标注 `no_quantile_arithmetic`；`failure` 组 click 中位 274.79 ≠ 点击残差中位 91.48 + PUT 中位 170.80，直接体现分位数不可加减。
- **独立归档与旧档保护**：新前缀 `ea-072-overview-submit-breakdown`；`LEGACY_OUTPUT_NAMES` 纳入 EA-071 归档目录，脚本拒绝写入旧目录及其子目录、等价路径与非空目标（AI 工程决定）。
- **未采用方案**：直接修改 `scripts/overview_submit_timing.py` 增加字段（会改动 071 交付与测试）；把分项汇总相加（违反“不加减分位数”）；用 mock sleep 跳过真实等待（违反“不跳过等待”）。
- 以上工程决定均由 AI 提议；卡面方向、范围与红线来自技术负责人排期。

## 4. 运行与测试

环境：CPython 3.11.15（uv 管理的项目 venv），Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`；断网；离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`（由本机只读缓存克隆为可写副本后 `uv sync --locked --offline --extra agent` 完成）。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `pytest -q tests/unit/test_overview_submit_breakdown.py` | `17 passed in 1.93s` |
| 正式实测 | `python scripts/overview_submit_breakdown.py --samples 30 --warmup 3` | 退出码 0；两组各 30/30 有效、预热各 3/3、0 失败；归档 `ea-072-overview-submit-breakdown-20261229-052741-c34d45a7` |
| 演示/工作台聚焦回归 | 见第 2 节命令 3 | `224 passed in 66.64s` |
| 非 live 全量首轮 | `pytest -q -m 'not live'` | `1 failed, 1039 passed, 40 skipped, 5 deselected, 10 subtests passed in 135.74s`；失败为既有 `test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 偶发超时（与 EA-040/…/071 记录一致） |
| 失败用例隔离复跑 | `pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.88s` |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | `1040 passed, 40 skipped, 5 deselected, 10 subtests passed in 106.49s`（pass 1040 / skip 40 / fail 0） |
| `git diff --check` | `git diff --check` | 无输出（退出码 0） |
| 敏感模式扫描 | 见第 8 节 | 新增脚本/测试/归档/交接全文 7 类模式 0 命中 |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。本轮未修改无关用例。

## 5. 问题与风险

- 本卡只新增脚本、测试、归档与交接，未改产品代码或种子；未发现需单报的产品缺陷。
- 本地 `main` ref 停在 `16680d42`，未包含候选基线 `2f80e6b5`；断网无法 fetch 核对远端合并态。本 worktree 已精确检出卡面候选 SHA 后开工，未在旧基线上开发；远端合并态待 runner/审查方核实。
- `failure` 组计时窗口包含生产重试路径固定的 0.15 s `sessions.RETRY_DELAY`；本机实测 sleep 实耗中位 162.95 ms、最大 220.28 ms（请求 150 ms），属本地调度/计时粒度，不是真实网络超时等待，也不能外推线上超时性能。
- 实测为断网合成 AppTest/进程内路由路径；合成 planner、业务工具与内存存储不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器渲染。
- 分项汇总仅描述本次合成样本；分位数各自独立，不可跨分项相加或相减。
- 归档的 `samples.jsonl` 只保留耗时、布尔校验、计数与固定原因码，不含原始 HTTP 载荷、线程/运行/证据标识、令牌或业务敏感值；复现命令默认写入新目录。
- 本机默认 `uv` 缓存（`~/.cache/uv`）在沙盒中不可写，需使用已准备的可写离线缓存（本次为 `/tmp/uv-cache-full`）。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳、holdout、runner 推送后的同版双 job、候选完整 SHA、小黄初审与固定 SHA 终审。

## 6. 后续接手

1. 阅读顺序：`scripts/overview_submit_breakdown.py` 的 `BreakdownRecorder`、`breakdown_wrappers`、`analyze_breakdown`、`merge_breakdown`、`measure_breakdown_session`、`summarize_group`、`build_report_md`；再对照 `scripts/overview_submit_timing.py` 的 `SampleSession._setup`、`measure_session` 与 `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` 第 186–196 行的重试 `sleep`；最后看归档 `report.md` 与 `metrics.json`。
2. 复现顺序：先跑卡面专项，再跑第 2 节聚焦回归，最后跑非 live 全量并分列通过、跳过、失败；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑该用例，再完整复跑。
3. 适合用户亲自做的小改动：把 `analyze_breakdown` 的 `RETRY_SLEEP_ACTUAL_TOLERANCE_S` 临时调小到 0.001 观察是否仍稳定通过；在 `wrap_httpx` 中临时把 `GET` 也计时，确认只有 PUT 被计入中层窗口且测试能识别边界变化并恢复；把故障组次轮改为 `2026-06-02` 华东并核对销售证据与无旧库存断言仍成立。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增离线分项计时脚本、专项测试、正式脱敏实测归档、交接；执行卡面专项、演示/工作台聚焦回归、非 live 全量首轮/隔离复跑/复跑、空白检查与敏感扫描 | 本文件、仓库 diff、归档 `report.md`/`metrics.json`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-072-overview-submit-breakdown`
- 基线提交：`2f80e6b5`（EA-071 终审候选；本地 `main` ref 为 `16680d42`，断网未能核对远端合并态；完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：见文首；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`；候选完整 SHA 待 runner 回执确认
- diff 清单：新增 `scripts/overview_submit_breakdown.py`、`tests/unit/test_overview_submit_breakdown.py`、`docs/evaluation_runs/enterprise/ea-072-overview-submit-breakdown-20261229-052741-c34d45a7/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`）、`docs/handoff/EA-072-overview-submit-breakdown.md`；未修改既有文件
- 敏感模式扫描：新增/修改文件与归档全文 7 类模式（`sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）0 命中；另核对令牌、`Bearer`、证据前缀均不在归档中
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、远端 `main` 合并态、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审
