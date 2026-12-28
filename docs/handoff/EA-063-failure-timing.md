# EA-063 失败场景性能验证交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-063-failure-timing`
基准：`1be3936f`（EA-062F 候选；完整 40 位 SHA 见最终回执）
父链：`1be3936f` ← `4b63e37` ← `ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946`
范围：仅新增离线测量脚本、专项测试、脱敏测量归档与本交接；未修改 `src/`、产品语义、依赖、锁文件、种子、历史归档或真实数据；未合并 `main`、未推送。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测量设计、脚本、测试、实测、扫描与文档；方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **三组固定失败场景**：新增 `scripts/failure_timing.py`，复用 EA-042 的 EA-040 合成 `overview` 任务、确定性 planner/tool 替身与真实 `SessionService` → `CoordinatedRun` LangGraph 路径，只测三组：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`）、`permanent`（库存永久失败部分报告，`status=partial`、`missing_tools=["inventory_status"]`）。不包含 `resume` 组。
- **平衡交错与预热**：每组 3 次预热单列记录、不计入统计；正式每组固定尝试 30 次，共 90 条样本。三组按轮转平衡顺序交错执行，每轮三组各一次并轮换起始组，使每组在 1/2/3 位置各出现 10 次。
- **统计口径**：总墙钟与分段耗时均给出中位数（`statistics.median`）与最近秩 P95（`sorted[ceil(0.95 * n) - 1]`），均四舍五入到 2 位小数；不设机器相关耗时阈值，不宣称优化收益。失败与排除保留在逐次样本和汇总分母中，不静默剔除。
- **复用 057F 防覆盖与脱敏**：拒绝写入旧档案 `ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228` 及其子目录/等价路径/符号链接；拒绝非空目标、非目录与断链；默认每次分配独立 `run_id` 与目录；显式同路径第二次返回 `2` 且原文件不变；并发写入通过独占锁只允许一个写入者。复现命令不携带 `--output`，外部路径统一记为 `<external>`，归档不含本机绝对路径、运行标识、令牌、UUID 或长十六进制。
- **脱敏新归档**：新增 `docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228-154150-3dff5541/`，包含 `config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`。三组各 30 条有效、预热 9 条，失败 0 条；样本均为真实单调时钟实测，未用配置值替代。
- **CI 小样本契约**：专项测试包含真实路径 1 样本 × 三组（含 1 次预热）的小样本契约，以及临时目录 CLI 小样本运行；完整 90 次测量不在常规 CI 中执行。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实模型、数据库、库存服务、网络、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 测量入口：`scripts/failure_timing.py` 的 `main()` → `parse_args()` → 默认 `allocate_default_output()` 或显式 `validate_output_dir()` → `run_measurement()`。
2. 顺序与测量：`run_measurement()` → `balanced_order(GROUPS, warmup)` / `balanced_order(GROUPS, samples)` → `measure_once()` → `e2_timing.run_observation(group)` → `e2_timing.evaluate_observation(index, observation)`。真实路径为 `SessionService.start` → `CoordinatedRun` LangGraph 节点 → `InMemorySaver` 检查点；`e2_timing.timed_runtime` 仅在测试侧包裹节点与重试 sleep。
3. 汇总与归档：`build_config()` → `build_metrics()`（逐组调用 `e2_timing.summarize_group`）→ `write_archive()` → `_exclusive_output_dir()` → 写 5 个归档文件。
4. 防覆盖判定：`_reject_broken_symlinks()` 先于 `Path.resolve(strict=False)`；旧档案包含/被包含、`casefold` 前缀、`os.path.samefile`、非目录、非空目录与并发锁均抛 `ArchiveConflictError`。
5. 复现命令：`build_reproduce_command()` 只输出 `--samples` 与 `--warmup`；直接运行会分配新的默认目录，不会写回已用归档。
6. 专项测试入口：`tests/unit/test_failure_timing.py`，加载脚本模块后验证三组、平衡顺序、预热排除、失败分母、分位边界、防覆盖、脱敏、CI 小样本契约与归档复算。

## 3. 技术决策

- **新增独立脚本而非改 `e2_timing.py`**：EA-042 归档与 EA-057F 测试固定了四组（含 `resume`）及顺序分组口径；直接修改会破坏历史归档复算与既有回归。新增脚本只测三组失败场景并采用平衡交错，保留旧档案只读。AI 提议，任务卡要求。
- **复用 EA-042 的真实执行路径与校验**：`failure_timing.py` 直接调用 `e2_timing.run_observation` / `evaluate_observation` / `summarize_group`，避免重复实现执行、区间归因、证据一致性与墙钟对账；产品代码与依赖均未改。AI 提议。
- **固定尝试次数而非补跑到 30 条有效**：与 EA-054 的比较计时口径一致，失败保留在分母与 `failures` 列表中，避免静默重试掩盖失败。AI 提议，任务卡要求「失败如实保留」。
- **预热按组 3 次、正式按组 30 次**：与 EA-042/EA-054 的「30 次/组」口径一致，三组共 90 条有效样本、9 条预热；预热不计入 n。AI 提议。
- **平衡轮转**：每轮三组各一次并轮换起始组，避免固定组序与位置偏差；每组在三个位置各 10 次。AI 提议，任务卡要求「交错平衡」。
- **不设机器阈值、不做优化结论**：只记录实测 P50/P95 与质量/重试/状态；报告明确与 EA-042（顺序四组）和 EA-034（真实 HTTP、n=6）口径不同、不可直接比较。AI 提议，任务卡要求。
- **057F 保护原样沿用**：复制并保持旧档案只读、断链先检、独占锁、默认新目录、受控复现命令、外部路径脱敏；未放宽任何保护。AI 提议，任务卡要求。

## 4. 运行与测试

环境：macOS，CPython 3.11.15，`uv 0.11.10`，LangGraph 1.2.23，pytest 9.2.0；断网离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`，未安装依赖、未调用模型/数据库/库存服务/密钥，未触碰 holdout。

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 1 样本冒烟 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py --output <临时目录> --samples 1 --warmup 0` | 退出 0；三组均 `n=1 attempted=1 quality=1/1`；输出在临时目录、未入库，合成数字不作性能结论 |
| 正式测量 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py` | 退出 0；normal/transient/permanent 均 `n=30 attempted=30 quality=30/30`；生成脱敏归档 |
| 专项（不含交接扫描） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_failure_timing.py -k 'not sensitive'` | `20 passed, 1 deselected in 0.76s`，0 failed |
| 专项（含归档与交接扫描） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_failure_timing.py` | `21 passed in 0.77s`，0 failed |
| 卡面测试 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_comparison_timing.py` | `22 passed in 0.90s`，0 failed |
| 相关回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_comparison_timing.py tests/unit/test_e2_timing.py tests/unit/test_comparison_status.py tests/unit/test_comparison_rehearsal.py tests/unit/test_sales_comparison.py tests/unit/test_workbench_scenarios.py tests/unit/test_workbench_resume.py tests/unit/test_canonical_mainline.py tests/unit/test_agent_graph_resume.py tests/integration/test_agent_resume.py` | `168 passed, 7 skipped in 19.26s`，0 failed；7 skip 均为未配置迁移测试数据库 |
| 非 live 全量（首轮） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 935 passed, 40 skipped, 5 deselected, 10 subtests passed in 125.79s`；失败为既有无关用例 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15 秒超时 |
| 失败用例隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.89s` |
| 非 live 全量（复跑） | 同首轮命令 | `936 passed, 40 skipped, 5 deselected, 10 subtests passed in 75.20s`，0 failed；pass/skip/fail = 936 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新脚本、专项测试、5 个归档文件、本交接文档，按任务卡 7 类模式扫描 | `files_scanned=7 patterns=7 hits=0` |

说明：40 个 skip 均为未配置迁移测试数据库或业务测试库（`RAG_TEST_DATABASE_URL` / `ENTERPRISE_TEST_READER_URL`）的用例；5 个 deselected 为 live 用例。首轮全量中的 CourseRAG 流式 AppTest 超时与本次改动无交集，隔离复跑和第二次全量均通过，已如实记录，未修改该无关用例。

### 正式测量结果

来源：`docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228-154150-3dff5541/metrics.json` 与 `samples.jsonl`（三组各 30 条有效，共 90 条；预热 9 条单列；失败 0 条）。

| 组别 | 尝试 | n（有效） | 排除 | P50 ms | P95 ms | 质量通过 | 重试率 | 状态分布 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| normal | 30 | 30 | 0 | 7.98 | 12.14 | 30/30 | 0.00 | completed:30 |
| transient | 30 | 30 | 0 | 304.80 | 310.29 | 30/30 | 1.00 | completed:30 |
| permanent | 30 | 30 | 0 | 9.38 | 11.26 | 30/30 | 0.00 | partial:30 |

分段耗时 P50/P95（ms）：normal 的 plan `0.24/0.39`、tool `0.09/0.12`、retry_wait `0.00/0.00`、report `0.10/0.15`、remainder `6.80/10.30`；transient 的 plan `0.44/0.55`、tool `0.25/0.30`、retry_wait `293.95/300.04`、report `0.26/0.35`、remainder `8.30/9.90`；permanent 的 plan `0.29/0.41`、tool `0.08/0.10`、retry_wait `0.00/0.00`、report `0.11/0.14`、remainder `8.55/10.21`。

说明：transient 的 `sleep(0.15)` 配置值在本次环境实测约 `293.95–300.04 ms`，与 EA-042 记录的本机调度超调一致；报告使用实测值，不以配置值替代。以上均为断网合成替身测量，不用于推断线上瓶颈、提速或优化收益。

## 5. 问题与风险

- 计时链仍是断网合成替身路径；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟，合成数字不能外推为在线性能结论。
- 非 live 全量首轮出现 1 次既有无关的 CourseRAG 流式 AppTest 15 秒超时，隔离复跑与第二次全量通过；仍提示全量并发下 Streamlit AppTest 存在时序波动风险。
- 三组口径与 EA-042（顺序四组、含 resume）及 EA-034（真实 HTTP、n=6）不同，不可直接比较或混合统计。
- transient 的实测重试等待受本机 `time.sleep` 调度超调影响，换环境数值会变化；报告只记录实测，不设阈值。
- 默认运行会在 `docs/evaluation_runs/enterprise` 下产生新的未跟踪目录；本卡只保留本次正式归档，未执行额外默认测量。
- 本机 `uv run` 需显式设置可写离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；runner 环境需确保已同步 `agent` extra。
- 候选完整 SHA、推送后同版双 job、初审与固定 SHA 终审尚待后续流程核实。

## 6. 后续接手

1. 先读 `scripts/failure_timing.py` 的 `balanced_order`、`measure_once`、`run_measurement`、`build_config`、`build_metrics`、`validate_output_dir` 与 `_exclusive_output_dir`，再对照 `tests/unit/test_failure_timing.py` 与归档 `report.md`。
2. 复现顺序：先跑专项小样本契约，再跑相关回归，最后跑非 live 全量；完整 90 次测量单独执行，避免拖慢常规 CI；核对 90/9 条样本与 7 个 skip 的来源。
3. 适合用户亲自做的小改动：把 `GROUPS` 中某组顺序调整，确认 `balanced_order` 仍保持位置平衡；把某条样本 `valid` 改为 `False`，确认汇总分母与 `failures` 同步保留；在临时目录连续两次运行脚本，确认第二次显式同路径返回 `2` 且首份文件不变；runner 推送后核对同版双 job。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增离线失败场景计时脚本、三组平衡交错与预热/汇总逻辑、057F 防覆盖与脱敏、专项测试、正式 90 次测量与脱敏归档、相关回归、扫描与空白检查、本交接 | 本文件、仓库 diff、`docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228-154150-3dff5541/`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现小样本契约、失败分母与防覆盖行为，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-063-failure-timing`
- 基准/父提交短 SHA：`1be3936f`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 7 个）：`1be3936f` ← `4b63e37` ← `ed22d03` ← `e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `scripts/failure_timing.py`、`tests/unit/test_failure_timing.py`、`docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228-154150-3dff5541/{config.json,metrics.json,report.md,samples.jsonl,warmup.jsonl}`、`docs/handoff/EA-063-failure-timing.md`
- 敏感模式扫描：`files_scanned=7 patterns=7 hits=0`（新脚本、专项测试、5 个归档文件与本交接；禁 `sk-`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、`PRIVATE KEY`、UUID/长十六进制）
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
