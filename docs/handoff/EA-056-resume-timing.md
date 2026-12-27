# EA-056 E2 恢复计时对账修复交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-056-resume-timing`
基准：`b58e783c`（完整 40 位 SHA 见最终回执；父链短 SHA：`b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730` ← `5be961c3` ← `ef898263`）
范围：仅修改 `scripts/e2_timing.py`、`tests/unit/test_e2_timing.py`，新增本交接文件；未修改 `src/`、工作流、历史归档、依赖、锁文件或种子；未合并 `main`、未推送。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户确认方向与红线，任务卡约束属团队；未记录用户亲自实现或逐卡复核。

## 1. 本阶段实际实现

- 在可控虚拟时钟下复现原缺陷：`resume` 报告 `elapsed_ms=150.0 ms` 包含恢复前间隔，而 `Recorder.begin` 只计恢复调用 `total_ms=0.0 ms`，旧逻辑得到 `wall_clock_delta_ms=150.0 ms` 并误判 `wall_clock_delta_exceeded`。
- 在测试侧独立记录四个边界：`MemoryStore.prepare` 创建原始运行行时的单调起点 `run_started`、当前调用起止 `started/ended`、`report_agent` 返回后的报告边界 `report_at`。不修改 `sessions.py` 的报告语义。
- 新增 `reconcile_wall_clock` 与 `WallClockReconciliation`：以 `report_window_ms = report_at - run_started` 与 `report.elapsed_ms` 做同边界对账；恢复组同时输出 `full_run_ms = pre_resume_ms + resume_call_ms`，并用 `full_run_ms - post_report_ms` 校验报告窗。
- 保持 100 ms 墙钟容差与 1 ms 内部对账容差不变；不删除原断言、不重试掩盖、不放宽容差。新增缺失、非有限、倒序边界、`total_ms` 与 recorder 边界不一致等异常拒绝。
- 记录字段新增 `full_run_ms`、`resume_call_ms`、`pre_resume_ms`、`post_report_ms`、`report_window_ms`、`wall_clock_reconciled`；原有 `total_ms` 继续表示当前调用窗口，原有 `wall_clock_delta_ms` 改为同边界报告窗差值。
- `tests/unit/test_e2_timing.py` 新增恢复前 >100 ms、同边界 100 ms 边界与超容差拒绝、缺失/异常计时、真实单调四组边界断言；保留原有虚拟时钟算法验证、四组真实单调冒烟与 042 归档重算测试。
- 未改动 `docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227/` 下任何历史样本、配置、指标或报告。

## 2. 入口和调用链

1. 测量入口：`run_observation(group)` 构造 `MemoryStore(InMemorySaver())`、合成 planner/tool 与真实 `SessionService`。
2. `resume` 组先执行一次真实 `SessionService.start`，在首个工具证据持久化后、图检查点落盘前抛出 `SyntheticCrash`；随后在同一 `MemoryStore` 上调用 `SessionService.resume`。
3. `MemoryStore.prepare` 在原始运行行创建时同时记录墙钟 `started_at` 与单调 `run_started_monotonic`；恢复调用复用该原始起点，不重置。
4. `timed_runtime` 包装真实 `CoordinatedRun.report_agent`，在返回后调用 `Recorder.mark_report()` 捕获 `report_at`；`Recorder.begin/finish` 仍只表示当前 `start/resume` 调用窗口。
5. `evaluate_observation` 先做区间归因，再调用 `reconcile_wall_clock` 做报告窗对账；`summarize_group` 对新字段按存在性输出分位，旧 042 记录不产生新字段，保持归档重算兼容。
6. 复现入口：`UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py`。

## 3. 技术决策

- **不改产品 `sessions.py`**：`report.elapsed_ms` 的产品定义是从原始运行起点到报告生成，恢复场景本来就会包含恢复前间隔；修复应放在离线计时/对账层，避免改变产品报告字段。
- **同边界对账而非扩大容差**：报告 `elapsed_ms` 的结束边界早于 `SessionService.resume` 返回，且起点早于恢复调用；因此使用原始行起点到 `report_at` 的独立单调窗，并单列 `post_report_ms`。100 ms 容差只用于墙钟与单调窗比较。
- **显式拆解恢复窗口**：`full_run_ms = pre_resume_ms + resume_call_ms`，其中 `pre_resume_ms` 包含首次中断尝试与恢复前间隔；`report_window_ms = full_run_ms - post_report_ms`。这样可直接核对 `report.elapsed_ms`，也保留 `total_ms` 作为恢复调用耗时。
- **旧新指标可比性**：EA-042 归档中的 `wall_clock_delta_ms` 是旧口径 `report.elapsed_ms - total_ms`；对 `resume` 而言，它把恢复前间隔算入差值，不能与本次同边界 `wall_clock_delta_ms` 直接比较。旧归档保持不变，新的 `full_run_ms` / `resume_call_ms` / `pre_resume_ms` / `post_report_ms` / `report_window_ms` 只能与同版本新样本比较。
- **虚拟时钟只验算法**：可控时钟测试验证边界、容差与异常分支；真实性能仍以四组真实 `time.perf_counter()` 冒烟为准，二者不混用。

## 4. 运行与测试

环境：CPython 3.11.15，`uv 0.11.10`，断网锁定依赖。初始 `/tmp/uv-cache` 缺少 `pdfminer-six`，改用本机已有离线缓存 `/tmp/uv-cache-full` 完成 `uv sync --locked --offline --extra agent`；未联网、未改锁文件。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 可控时钟复现（修复前） | 临时 Python 探针，虚拟时钟在 `resume` 前推进 150 ms | `total_ms=0.0`、`report_elapsed_ms=150.0`、`wall_clock_delta_ms=150.0`、`valid=False`、`wall_clock_delta_exceeded` |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py` | `25 passed`，0 failed |
| 相关回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py tests/unit/test_agent_graph_resume.py tests/integration/test_agent_resume.py tests/unit/test_workbench_resume.py tests/unit/test_canonical_mainline.py tests/unit/test_comparison_timing.py` | `55 passed, 7 skipped`，0 failed |
| 临时报告生成冒烟 | `... python scripts/e2_timing.py --output <临时目录> --samples 1 --warmup 0` | 4 组均 `n=1`、质量 `1/1`；临时目录未入库，不引用其性能数字 |
| 非 live 全量首轮 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `852 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed`；失败为既有 `test_streamlit_login_streaming_citations_and_refusal` 15 s AppTest 超时 |
| 失败用例隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.88s` |
| 非 live 全量复跑 | 同首轮命令 | `853 passed, 0 failed, 40 skipped, 5 deselected, 10 subtests passed in 54.83s` |
| 语法检查 | `... python -m py_compile scripts/e2_timing.py tests/unit/test_e2_timing.py` | 通过 |

关键确定性测试数字（来源：`tests/unit/test_e2_timing.py` 断言，虚拟时钟仅验算法）：

- 恢复前间隔 >100 ms：`pre_resume_ms=157.0`、`resume_call_ms=9.0`、`full_run_ms=166.0`、`post_report_ms=0.0`、`report_window_ms=166.0`、`report_elapsed_ms=166.0`、`wall_clock_delta_ms=0.0`，`valid=True`。
- 同边界容差：`wall_clock_delta_ms=100.0` 通过；`100.1` 被拒绝并标记 `wall_clock_delta_exceeded`。
- 真实单调四组冒烟仍验证 `normal`、`transient`、`permanent`、`resume` 的有效性、区间对账、证据一致性与恢复拆解闭合。

## 5. 问题与风险

- 非 live 全量首轮出现既有 CourseRAG Streamlit 流式 AppTest 15 s 超时；隔离复跑与第二轮全量均通过，未修改该无关用例。
- 计时链仍是断网合成替身路径；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟，也未把合成数字外推为在线性能结论。
- 042 历史归档按任务要求保持原样；其旧 `wall_clock_delta_ms` 与本次同边界指标口径不同，不得混合统计或直接比较。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、同版双 job CI、初审与固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `scripts/e2_timing.py` 的 `MemoryStore.prepare`、`Recorder.mark_report`、`reconcile_wall_clock`、`evaluate_observation`，再读 `tests/unit/test_e2_timing.py` 的新增恢复与异常测试。
2. 复现顺序：卡面专项 → 相关回归 → 非 live 全量；不要把 042 归档样本重新生成或与本次新口径混合比较。
3. 适合用户亲自做的小改动：在真实 CI 失败日志中确认 #232 的 `resume` 报告窗差值；用真实慢速 resume 间隔重复一次同边界对账；runner 推送后核对同版双 job、候选 SHA 与双审记录。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现误判；实现同边界单调对账与恢复窗口拆解；补充可控时钟、超容差、缺失/异常计时测试；执行专项、相关回归、非 live 全量与扫描 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现计时链，核对真实 CI 与双审流程 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-056-resume-timing`
- 基准：`b58e783c`（父链短 SHA：`b58e783c` ← `38b7c75e` ← `f31f2ac5` ← `5f62a730` ← `5be961c3` ← `ef898263`）
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `scripts/e2_timing.py`、`tests/unit/test_e2_timing.py`；新增 `docs/handoff/EA-056-resume-timing.md`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
