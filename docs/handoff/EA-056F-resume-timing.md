# EA-056F 恢复计时事件顺序校验交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-056f-resume-timing`
基准：`5b220f68`（EA-056 候选；完整 40 位 SHA 见最终回执）
父链：`5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730` ← `5be961c3` ← `ef898263`
范围：仅修改 `scripts/e2_timing.py`、`tests/unit/test_e2_timing.py`，新增本交接文件；未修改 `src/`、产品逻辑、工作流、历史归档、依赖、锁文件或种子；未合并 `main`、未推送。
贡献归属：AI 按任务卡完成复现、实现、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- 在修复前脚本上复现两类事件倒序：
  - `resume` 静态反例：`run_started=0.0`、调用 `0.157→0.166`、`report_at=0.156`、`total_ms=9.0`、`elapsed_ms=166.0`。旧逻辑得到 `report_window_ms=156.0`、`wall_clock_delta_ms=10.0`、`wall_clock_reconciled=True`、`valid=True`，但报告后开销 `10.0 ms` 大于整个恢复调用 `9.0 ms`。
  - `normal` 倒序：原始运行起点 `run_started=0.0` 早于调用开始 `started=0.010`。旧逻辑得到 `report_window_ms=26.0`、`wall_clock_delta_ms=-10.0`、`wall_clock_reconciled=True`、`valid=True`。
- 在 `reconcile_wall_clock` 中补齐事件顺序约束：
  - `resume`：要求 `run_started ≤ call_started ≤ report_at ≤ call_ended`；新增拒绝 `report_at < call_started`（`report precedes the resume call`），保留拒绝 `call_started < run_started`。
  - 普通三组（`normal` / `transient` / `permanent`）：要求 `call_started ≤ run_started ≤ report_at ≤ call_ended`；新增拒绝 `run_started < call_started`（`original run start precedes the call start`），保留拒绝 `report_at < run_started`。
- 保持原有 100 ms 墙钟容差与 1 ms 内部对账容差不变；未放宽容差、未删除断言、未用重试掩盖、未改历史 042 归档。
- `tests/unit/test_e2_timing.py` 新增：
  - `resume` 与普通三组的合法相等边界（含四端点全相等、相邻端点相等）通过校验。
  - 两类倒序及普通三组原始起点早于调用开始均被拒绝；静态反例在 `10 ms` 差值本应落在 100 ms 容差内时仍因顺序倒置被拒绝。
  - 倒序异常样本 `valid=False`、`wall_clock_reconciled=False`、`wall_clock_delta_ms=None`；`summarize_group` 汇总保留失败分母（`attempted=2`、`n=1`、`excluded=1`、`measurement_failure_rate=0.5`）。

## 2. 入口和调用链

1. 测量入口：`run_observation(group)` 构造 `MemoryStore(InMemorySaver())`、合成 planner/tool 与真实 `SessionService`。
2. 计时入口：`Recorder.begin/finish` 记录当前 `start/resume` 调用窗口；`timed_runtime` 包装 `CoordinatedRun.report_agent`，在返回后调用 `Recorder.mark_report()` 记录 `report_at`。
3. 原始运行起点：`MemoryStore.prepare` 在首次创建运行行时记录 `run_started_monotonic`；恢复调用复用该原始起点。
4. 对账入口：`evaluate_observation` 先做区间归因，再调用 `reconcile_wall_clock`；任何 `TimingAnomaly` 记入 `wall_clock_anomaly:<原因>`，样本判为无效，不进入有效计时统计，但保留在 `attempted` 与 `excluded` 中。
5. 汇总入口：`summarize_group` 以 `attempted = len(records)`、`n = 有效样本数` 计算失败率与质量分母。
6. 复现命令：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py`。

## 3. 技术决策

- **按组显式校验事件顺序**：不把顺序问题交给 100 ms 容差吸收。恢复组报告窗口起点是原始运行起点，报告结束边界是 `report_at`，恢复调用窗口是 `call_started→call_ended`；两者不是同一区间，必须分别约束端点顺序。
- **普通组要求 `call_started ≤ run_started`**：普通 `start` 的原始运行行应在调用开始后创建；`run_started` 早于 `call_started` 说明记录来源或时钟边界不一致，直接拒绝。
- **异常样本保留失败分母**：沿用 `evaluate_observation` 捕获 `TimingAnomaly` 并生成无效记录的既有路径，使 `summarize_group` 的 `attempted` / `excluded` / `measurement_failure_rate` 不因异常样本消失而虚高。
- **不改产品代码与历史归档**：顺序校验仍限定在离线计时脚本；042 历史样本、配置、指标与报告保持原样，旧新口径不可直接混合比较。
- **决策归属**：修复范围与验收口径来自任务卡；具体异常文案与测试组织由 AI 提议并实现，待初审/终审确认。

## 4. 运行与测试

环境：CPython 3.11.15（`.python-version` 指定 3.11），`uv 0.11.10`，断网锁定依赖（含 `agent` extra），缓存 `/tmp/uv-cache-full`。未联网、未改锁文件。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 修复前复现（探针） | `... python - <<'PY'` 构造两类倒序 `Observation` 并调用 `evaluate_observation` | `resume` 反例 `valid=True`、`report_window_ms=156.0`、`wall_clock_delta_ms=10.0`、`post_report_ms=10.0`；`normal` 倒序 `valid=True`、`report_window_ms=26.0`、`wall_clock_delta_ms=-10.0` |
| 新测试对旧脚本（阴性对照） | 临时恢复 `HEAD:scripts/e2_timing.py` 后运行 `... pytest -q tests/unit/test_e2_timing.py -k 'reverse_event_order or legal_event_order or static_reverse'` | `6 failed, 11 passed, 25 deselected`；失败项正是两类倒序与汇总断言，合法相等边界均通过 |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py` | `42 passed in 0.75s`，0 failed |
| 相关回归 | `... pytest -q tests/unit/test_e2_timing.py tests/unit/test_agent_graph_resume.py tests/integration/test_agent_resume.py tests/unit/test_workbench_resume.py tests/unit/test_canonical_mainline.py tests/unit/test_comparison_timing.py` | `72 passed, 7 skipped in 4.07s`，0 failed |
| 四组脚本冒烟 | `... python scripts/e2_timing.py --output /tmp/ea-056f-smoke.U9y2mS --samples 1 --warmup 0` | 4 组均 `n=1 attempted=1 quality=1/1`；输出在临时目录、未入库，合成数字不作为性能结论 |
| 非 live 全量首轮 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `869 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed`；失败为既有无关用例 `test_streamlit_login_streaming_citations_and_refusal` 15 s AppTest 超时 |
| 失败用例隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.88s` |
| 非 live 全量复跑 | 同首轮命令 | `870 passed, 0 failed, 40 skipped, 5 deselected, 10 subtests passed in 54.72s` |
| 语法检查 | `... python -m py_compile scripts/e2_timing.py tests/unit/test_e2_timing.py` | 通过 |
| diff 空白检查 | `git diff --check` | 通过（无输出） |
| 累计敏感模式扫描 | 对 `origin/main`（`b58e783c`）到当前工作区的累计新增行（含继承的 EA-056 与本卡改动）及新增交接文件执行任务卡模式扫描 | 0 命中（详见第 8 节） |

关键确定性断言（来源：`tests/unit/test_e2_timing.py`，虚拟时钟仅验证算法）：

- `resume` 静态反例：原始 `delta` 为 `10.0 ms`（小于等于 100 ms 容差），仍抛出 `report precedes the resume call`。
- 合法相等边界：`resume` 与 `normal` / `transient` / `permanent` 在四端点全相等及相邻端点相等时 `reconciled=True`。
- 汇总分母：有效样本 + 倒序异常样本时，`attempted=2`、`n=1`、`excluded=1`、`measurement_failure_rate=0.5`、`quality.total=1`。
- 真实单调四组冒烟仍通过 `test_real_monotonic_path_covers_groups_and_reconciles`，未改动 042 归档重算断言。

## 5. 问题与风险

- 非 live 全量首轮出现既有无关 Streamlit AppTest 15 s 超时；隔离复跑与第二轮全量均通过，未修改该无关用例。
- 计时链仍是断网合成替身路径；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟，也未把合成数字外推为在线性能结论。
- 042 历史归档保持原样；其旧 `wall_clock_delta_ms` 与本次同边界指标口径不同，不得混合统计或直接比较。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、同版双 job CI、初审与固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `scripts/e2_timing.py` 的 `reconcile_wall_clock`，对照 `tests/unit/test_e2_timing.py` 中新增的顺序与相等边界测试。
2. 复现顺序：修复前阴性对照 → 卡面专项 → 相关回归 → 非 live 全量；不要把 042 归档样本重新生成或与本次新口径混合比较。
3. 适合用户亲自做的小改动：在真实 CI 失败日志中确认恢复窗口端点顺序；用真实慢速 resume 间隔重复一次同边界对账；runner 推送后核对同版双 job、候选 SHA 与双审记录。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现两类倒序；补齐 `reconcile_wall_clock` 事件顺序校验；新增相等边界、倒序拒绝与失败分母测试；执行专项、相关回归、非 live 全量与扫描 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现事件顺序校验，核对真实 CI 与双审流程 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-056f-resume-timing`
- 基准：`5b220f68`（EA-056 候选；完整 40 位 SHA 见最终回执）
- 父链：`5b220f68` ← `b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730` ← `5be961c3` ← `ef898263`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `scripts/e2_timing.py`、`tests/unit/test_e2_timing.py`；新增 `docs/handoff/EA-056F-resume-timing.md`
- 累计差异：本地 `main` 停在旧提交 `16680d4`，主线以 `origin/main`（`b58e783c`）为准；`origin/main` 到当前工作区累计 4 个文件（继承 EA-056 的 3 个文件，本卡修改其中 2 个并新增交接文件），经任务卡敏感模式扫描 0 命中；`git diff --check` 通过
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
