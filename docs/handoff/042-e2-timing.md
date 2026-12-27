# EA-042 E2 同源分段计时验证交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-042-e2-timing`
基准：`e5e5de3`（完整 40 位 SHA 与父链见最终回执；父链短 SHA：`e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`）
范围：仅新增离线评测脚本 `scripts/e2_timing.py`、专项测试 `tests/unit/test_e2_timing.py`、合成归档 `docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/` 与本文件；未修改 `src/`、在线服务、权限、持久化、依赖、锁文件、历史归档或真实数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、实测、测试、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- 新增 `scripts/e2_timing.py`：在测试侧包裹真实 `SessionService.start/resume` → `CoordinatedRun` LangGraph 路径。`TimedCoordinatedRun` 覆盖 `plan`/`execute`/`report_agent` 节点，`TimedPlanner`/`TimedTools`/`timed_runtime` 记录嵌套 `planner`/`tool`/`retry_wait` 区间；`Recorder` 用 `time.perf_counter()` 记录单调时钟区间。
- `attribute` 用区间并集计算互斥顶层切分（`plan` + `execute` + `report` + `remainder` = 总墙钟）与嵌套明细，处理重叠、嵌套、缺失、越界、负区间和非有限值；`remainder` 明确吸收未覆盖环节。
- 复用 EA-040 合成 `overview` 任务与替身：固定输入 `day=2026-06-01`、`region=华东`、`sku=A100`；销售 `4/11/238000`、库存 `24/7/10`、制度文本“盘点差异须在 24 小时内登记。”；planner 两次调用；故障为 `inventory_timeout` 一次与 `inventory_invalid` 持续。
- 四组条件：`normal`（正常）、`transient`（库存瞬态重试成功）、`permanent`（库存永久失败部分报告）、`resume`（真正恢复）。`transient` 与 `resume` 严格区分：前者是同运行 `_journaled` 重试（`retries=1`、`reused_results=0`），后者先让已成功工具证据持久化但阻止图检查点落盘，再调用 `SessionService.resume`，验证复用已成功证据（`reused_results=1`）、不重复执行工具、`retries=0`。
- 新增 `tests/unit/test_e2_timing.py`：覆盖分位边界（n=0/1/2/20/21/100/101、奇偶中位数）、区间重叠/嵌套/零时长、异常（负区间、非有限、未知阶段、已知超总、嵌套越界、运行边界外）、缺失计时不编造、重复成功与伪造缺失证据检测、虚拟时钟端到端算法验证（明确不作性能样本）、真实单调路径四组冒烟、归档 30 次/组与 metrics 重算一致性、报告口径检查、敏感模式 0 命中。
- 新增归档 `docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/`：`config.json`、`samples.jsonl`（4×30=120 条有效）、`warmup.jsonl`（4×3=12 条，单列不计入 n）、`metrics.json`、`report.md`。
- 未修改 `src/`、在线服务、权限、持久化、依赖、锁文件或历史归档；未合并 `main`、未推送。

## 2. 入口和调用链

1. 复现归档：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync python scripts/e2_timing.py \
     --output docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227 --samples 30 --warmup 3
   ```

2. `run_observation(group)` 构造 `MemoryStore(InMemorySaver())`、`SyntheticPlanner`、`SyntheticTools`、`SessionService`；`resume` 组先用 `crash_after_finish=True` 让 `finish_attempt` 持久化首条工具证据后抛 `SyntheticCrash`，阻止 LangGraph 检查点落盘，再测 `SessionService.resume`。
3. `timed_runtime` 在测试侧临时替换 `sessions.CoordinatedRun` 与 `sessions.sleep`：记录 `plan`/`execute`/`report_agent` 节点区间与 `retry_wait` 区间；`TimedPlanner`/`TimedTools` 记录嵌套 `planner`/`tool` 区间。
4. `Recorder.begin/finish` 标记计时起止：起点为调用 `SessionService.start`/`resume` 之前，终点为调用返回之后。`attribute` 校验区间并计算顶层互斥切分与嵌套明细。
5. `evaluate_observation` 核对报告质量、证据一致性与时间对账；`measure_group` 收集 30 次有效测量与 3 次预热；`summarize_group`/`build_metrics`/`build_report_md` 写出归档。
6. 测试入口：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py`。

## 3. 技术决策

- **测试侧包裹 vs 改产品代码**：任务卡要求“优先测试侧包裹”，选择在脚本/测试中用 `sessions.CoordinatedRun` 子类与 `sessions.sleep` 包装，避免改在线服务、权限与持久化。
- **计时口径**：用 `time.perf_counter()` 单调时钟；顶层 `plan`/`execute`/`report` 互斥，`planner` 嵌套 `plan`、`tool`/`retry_wait` 嵌套 `execute`，用区间并集避免重复计数；`remainder` 吸收未覆盖的 `supervisor`、LangGraph 调度/检查点、节点外存储操作与 OS/GC 调度；内部对账容差 1.0 ms，单调总墙钟与报告墙钟差容差 100 ms。
- **虚拟时钟边界**：虚拟时钟只用于验证包裹与归因算法（FakeClock 精确断言 16 ms/168 ms 等），不作性能样本；归档样本全部由单调时钟实测。
- **`resume` 语义**：用“证据已持久化但图检查点未落盘”的故障注入触发真实 `SessionService.resume` 路径，使 `_journaled` 走 `reused=True`，从而与同运行重试区分。
- **分位算法**：沿用 EA-034 E2 归档的 `evaluate_reliability.summarize` 口径（P50=`statistics.median`，偶数 n 取中间两值均值；P95 最近秩 `sorted[ceil(0.95*n)-1]`；四舍五入 2 位；n=0 为 null）。该口径与 `orchestration/evaluate.py::_percentile`（P50 也用最近秩）和 `scripts/load_test_observability.py`（线性插值）不同，已在归档报告注明。
- **决策归属**：范围、红线、四组条件、测试命令来自任务卡；具体包裹方式、并集归因、resume 注入方式、分位口径选择由 AI 提议并实现。

## 4. 运行与测试

环境：macOS arm64，CPython 3.11.15（uv 0.11.10），`UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent` 还原 `.venv`（含 langgraph 1.2.23、pytest 9.2.0）；断网，未连接真实模型、数据库、库存服务或网络。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync python scripts/e2_timing.py --output docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227 --samples 30 --warmup 3` | 退出码 0；normal `n=30` 总墙钟 P50/P95 `2.19/2.59 ms`；transient `30` 为 `303.72/312.10 ms`；permanent `30` 为 `2.52/7.21 ms`；resume `30` 为 `1.68/2.35 ms`；0 失败、12 次预热单列 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py` | `17 passed in 0.77s` |
| 相关回归（e2_timing + workbench scenarios/trace/evidence/memory + latency profile + graph resume/report recovery/interrupted attempt + evaluation record） | `100 passed in 11.48s` |
| 首次非 live 全量（`pytest -q -m "not live" -k "not new_deliverables"`，handoff 尚未创建） | `1 failed, 640 passed, 40 skipped, 6 deselected, 10 subtests passed in 49.44s`；失败为既有 CourseRAG Streamlit AppTest 15 秒超时 |
| 单测复跑 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.89s` |
| 最终非 live 全量（`pytest -q -m "not live"`，全部文件就绪后） | `642 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 22.83s`；40 个 skip 均因未配置迁移后测试数据库，5 个 deselected 为显式 `live` 标记 |
| `git diff --check` | 通过，无空白错误 |
| 新增文件敏感模式自查 | 0 命中 |

### 关键实测数字（来源：`docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/metrics.json`）

- `normal`：n=30，总墙钟 P50/P95 `2.19/2.59 ms`；plan `0.10/0.14`、planner（嵌套）`0.02/0.03`、tool（嵌套）`0.04/0.05`、retry_wait `0.00/0.00`、report `0.03/0.04`、remainder `1.89/2.14`；重试 0、复用 0、质量 30/30、重复成功 0。
- `transient`：n=30，总墙钟 P50/P95 `303.72/312.10 ms`；plan `0.44/0.87`、tool `0.26/0.32`、retry_wait `292.37/299.61`、report `0.20/0.60`、remainder `8.61/10.43`；重试率 1.0（共 30 次）、复用 0、质量 30/30。请求 `sleep(0.15)` 即 150 ms，但本机单调时钟实测 `retry_wait` 约 292–300 ms；报告使用实测值，未用配置值替代。
- `permanent`：n=30，总墙钟 P50/P95 `2.52/7.21 ms`；状态均为 `partial`，`missing_tools=["inventory_status"]`，保留销售与制度两章、不生成库存章节；重试 0、质量 30/30。
- `resume`：n=30，总墙钟 P50/P95 `1.68/2.35 ms`；`reused_results=1`（30/30 样本），本次调用工具执行 2 次（库存+制度），跨中断与恢复合计 3 次（销售只执行 1 次），`retries=0`、质量 30/30。
- 所有有效样本：区间对账最大绝对误差 0.0 ms（30/30 在 1.0 ms 容差内）；单调总墙钟与报告 `elapsed_ms` 最大绝对差 ≤1.744 ms（30/30 在 100 ms 容差内）；证据一致 30/30；重复成功调用 0。
- 预热：每组 3 次、共 12 次，单列于 `warmup.jsonl`，未计入 n。
- 与 EA-034 历史分列：034 的 E2 归档为真实 Ollama/PostgreSQL、n=6、P50/P95 `17799.3/27344.73 ms`；本卡为进程内合成替身、n=30，不可直接比较，不据此推断在线瓶颈或提速。

## 5. 问题与风险

- 仅验证断网合成替身与真实 `CoordinatedRun` 控制流；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟。
- 合成数字不能代表真实 E2 性能；`remainder` 在 `normal`/`permanent`/`resume` 中占主导，是替身调用极快导致的结构特征，不是在线瓶颈判断。
- 本机 `time.sleep(0.15)` 实测约 292–300 ms，`transient` 的 `retry_wait` 反映的是当前环境调度超调；换环境数值会变，不应把 150 ms 配置值当实测值。
- 首次全量出现一次既有 CourseRAG AppTest 超时，单独复跑通过；属于上游测试稳定性风险，本卡未修改无关用例。
- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前**未核实**。
- 归档数据与 `metrics.json` 由脚本生成；若后续修改脚本，应重跑脚本更新归档，避免样本与汇总不一致。

## 6. 后续接手

1. 阅读顺序：`scripts/e2_timing.py`（`Recorder` → `attribute` → `timed_runtime` → `run_observation` → `evaluate_observation` → `summarize_group`）→ `tests/unit/test_e2_timing.py` → `docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/report.md`。
2. 复现：先按第 4 节命令重跑脚本，再跑 `pytest -q tests/unit/test_e2_timing.py`；确认 `samples.jsonl`、`metrics.json`、`report.md` 一致。
3. 适合用户亲自做的小改动：把 `SyntheticTools` 的固定延迟改为可配置并比较 `remainder` 与 `tool` 占比；增加 `E2-no-retry`（`retry=False`）对照组；在真实环境可用时把同一包裹方式接到真实 `SessionService`/PostgreSQL 路径并重新锁定样本。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `scripts/e2_timing.py`、`tests/unit/test_e2_timing.py`、合成归档（config/samples/warmup/metrics/report）、专项/相关回归/非 live 全量、扫描与本文 | 本文件与归档目录 |
| 用户已亲自完成 | 仅确认任务卡范围、断网合成、禁止合并/推送等红线；未记录用户亲自编写代码、运行测试或复核实验 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 考试后按第 6 节复现并理解计时口径；在具备真实服务环境时扩展验证；选择是否增加对照组或真实路径接入 | 待办 |

## 8. 回执信息

- 基准短 SHA：`e5e5de3`（完整 40 位 SHA 见最终回执消息）
- 父链（短 SHA）：`e5e5de3` ← `07d1bb1` ← `8c7a3a7` ← `ff2fd68` ← `900fce0` ← `b94def1` ← `c412345`
- 候选提交：待 runner 密钥扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：新增 `scripts/e2_timing.py`；新增 `tests/unit/test_e2_timing.py`；新增 `docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/config.json`、`samples.jsonl`、`warmup.jsonl`、`metrics.json`、`report.md`；新增 `docs/handoff/042-e2-timing.md`
- 未验证边界：真实模型/数据库/库存/网络、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
