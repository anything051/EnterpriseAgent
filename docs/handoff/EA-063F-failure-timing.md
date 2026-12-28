# EA-063F 工作台失败场景切换计时交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-063f-failure-timing`
基准：`1be3936f`（EA-062F 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51` ← `a548946b` ← `661a55d5`
范围：仅新增离线工作台切换计时脚本、专项测试、脱敏归档与本交接；未修改 `src/`、产品语义、依赖、锁文件、种子、历史归档或真实数据；未继承 EA-063 错项归档，未合并 `main`、未推送。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测量设计、脚本、测试、正式实测、扫描与文档；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **工作台历史切换计时脚本**：新增 `scripts/failure_timing.py`，参照 EA-054 的 AppTest 选择操作，固定同一 `overview` 输入，预构造 4 条 `SessionRun` 历史：1 条中性 `incomplete` 记录（`model_budget`，无章节/依据/审计）与 3 条目标报告：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`、`reused_results=0`）、`permanent`（库存永久失败部分报告，`missing_tools=['inventory_status']`）。
- **严格计时边界**：单调钟 `time.perf_counter` 只包裹工作台历史选择 `select(target).run()` 从调用前到该次 AppTest 重跑返回；故障注入、报告预构造、服务执行、登录、环境准备、切回中性记录、逐次校验与归档写入全部在窗口外。没有将服务执行耗时或旧样本重标为界面切换耗时。
- **逐次校验**：每次样本核对目标选中状态、状态标记、审计摘要与顺序、复用数（三组均为 0）、重试后无缺失误报、永久失败保留销售与制度且不派生库存阈值、无前值残留、请求数与只读 GET 契约、历史未变、无业务写入、复位成功；失败原因以安全代码记录，不静默剔除。
- **平衡交错与统计**：三组按轮转平衡顺序交错，每轮三组各一次并轮换起始组；每组 3 次预热单列且不计入统计，正式每组固定 30 次共 90 条。保留失败分母，汇总有效/总数、排除、失败率、中位数与最近秩 P95；不设机器耗时门槛，不宣称线上收益。
- **沿用 057F 防覆盖与脱敏**：拒绝写入旧档案 `ea-042-e2-timing-20261227`、`ea-054-comparison-timing-20261228`、`ea-063-failure-timing-20261228-154150-3dff5541` 及其子目录/等价路径/符号链接；拒绝非空目标、非目录与断链；默认每次分配独立 `run_id` 与目录；显式同路径第二次返回 `2` 且原文件不变；并发写入通过独占锁只允许一个写入者。复现命令不携带 `--output`，外部路径统一记为 `<external>`。
- **脱敏正式归档**：新增 `docs/evaluation_runs/enterprise/ea-063f-failure-timing-20261228-165622-c3fce5e6/`，包含 `config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`。三组各 30 条有效、预热 9 条、排除 0 条；样本不含历史运行标识、令牌、UUID 或长十六进制。
- **专项测试**：新增 `tests/unit/test_failure_timing.py`，覆盖分位边界、计时窗口与异常、计时仅含目标选择而不含复位、平衡顺序、历史结构与摘要/阈值契约、文本校验与旧值拒收、失败分母、三组真实 AppTest 单样本契约、归档 90/9 条复算与失败分母复算、防覆盖/并发/断链/脱敏。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型输出、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 环境同步与正式测量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py \
     --samples 30 --warmup 3
   ```

2. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_failure_timing.py
   ```

3. 调用链：`build_history` → `validate_history`（`SessionRun`、证据摘要、库存阈值、缺失声明）→ `prepare_group`（`RecordingFakeWorkbenchAPI` + `AppTest` 登录与固定中性记录）→ `balanced_order` → `measure_group_once`（`execute_timed` 包裹 `_select_run(app, target_id)`）→ `evaluate_text` 校验 → `_reset_to_neutral`（计时外切回中性记录）→ `summarize_group` → `build_config` / `build_metrics` / `write_archive`。
4. 输入输出：输入为 4 条固定合成 `SessionRun` 与固定中性起点；输出为逐次 `samples.jsonl`、`warmup.jsonl`、汇总 `metrics.json`、配置 `config.json` 与 `report.md`。
5. 计时起止代码位置：`measure_group_once` 中 `execute_timed(lambda: _select_run(env.app, env.target_id), clock)`；`_select_run` 仅执行 `_run_box(app).select(run_id).run()`，计时前后不包含复位与校验。

## 3. 技术决策

- **只计工作台历史选择而非销售比较或服务执行**：任务卡明确原 EA-063 测的是服务执行，304.80ms 不能回答界面切换耗时；本卡将计时窗口收窄到 `select(target).run()`。
- **中性起点用同输入 `incomplete` 报告**：保证每次测量前界面不残留任何目标状态或销售/库存/制度文本；中性记录与三组目标共享同一 `overview` 任务输入。
- **预构造报告而非运行服务**：故障注入与服务执行不属于界面切换；预构造可确保每次目标状态完全一致，并避免把服务耗时混入。
- **逐次校验与失败分母**：任何状态、审计、缺失、阈值、残留、请求或写入异常都进入 `exclusion_reason`，保留在 `total`/`excluded`/`failure_rate`/`failures` 中，不静默剔除。
- **沿用 057F 防覆盖与脱敏**：避免覆盖历史归档与并发写坏；归档只保留组别、序号、耗时、布尔核验、请求路径与载荷字节，不保留运行标识、令牌或 UUID。
- **决策归属**：任务卡与团队红线由用户/团队确认；具体脚本结构、报告字段与测试组织由 AI 提议并实现。

## 4. 运行与测试

环境：Python 3.11.15（CPython），macOS-27.2.1-arm64-arm-64bit，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0；断网，无浏览器/数据库/模型/外部服务。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 环境同步 | `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent` | 成功，92 个包安装到项目 `.venv` |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_failure_timing.py` | `27 passed in 1.35s`，0 failed |
| 正式实测（最终计时边界版本，一次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync python scripts/failure_timing.py --samples 30 --warmup 3` | 退出 0；三组各 30/30 有效，排除 0，预热 9 条单列 |
| 工作台回归（含新专项） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_failure_timing.py tests/unit/test_workbench*.py tests/unit/test_sales_comparison.py tests/unit/test_inventory_threshold.py tests/unit/test_comparison_timing.py` | `230 passed in 47.51s`，0 failed |
| 非 live 全量（首轮） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `941 passed, 1 failed, 40 skipped, 5 deselected, 10 subtests passed in 110.83s`；失败为既有无关用例 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 15s 超时 |
| 失败用例隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.87s` |
| 非 live 全量（复跑） | 同首轮命令 | `942 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 75.16s` |
| 敏感模式扫描 | 对脚本、专项测试、5 个归档文件与本交接共 8 个文件执行 8 类模式扫描 | `files_scanned=8 patterns=8 hits=0` |
| diff 空白检查 | `git diff --check` 与新增文件 `git diff --no-index --check /dev/null <file>` | 无输出 |

### 正式测量结果

来源：`docs/evaluation_runs/enterprise/ea-063f-failure-timing-20261228-165622-c3fce5e6/metrics.json` 与 `samples.jsonl`（三组各 30 条有效，共 90 条；预热 9 条单列；排除 0 条）。

| 组别 | 有效/总数 | 排除 | P50 ms | P95 ms | 计时请求/组 | 目标状态 | 审计顺序 | 复用数 | 无缺失误报 | 库存阈值 | 无残留 | 无写入 | 复位 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | 30/30 | 0 | 50.47 | 63.72 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| transient | 30/30 | 0 | 50.51 | 63.59 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |
| permanent | 30/30 | 0 | 50.38 | 63.71 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 | 30/30 |

说明：本结果是断网 AppTest 合成路径的单调时钟测量，受 AppTest 固定开销与合成假接口影响；三组数字接近不能据此断言生产瓶颈、提速或线上收益。历史载荷 8604 字节；预热 3 次/组、共 9 条单列，不计入正式统计。非 live 全量首轮失败与本次新增文件无交集，隔离复跑和完整复跑均通过；40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。

口径说明：开发过程中曾按较宽边界生成一版未入库样本；将计时边界收紧到只包 `select(target).run()` 后，已将该开发样本移出仓库，并以最终代码重新正式实测一次；归档只保留最终版本，未重标旧样本。

## 5. 问题与风险

- 测量只覆盖 Streamlit AppTest 的进程内合成路径；未验证真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务或生产延迟，不能将本归档用于线上瓶颈判断。
- 报告为预构造合成 `SessionRun`；故障注入与服务执行不在计时窗口内，不能外推为服务性能或线上切换收益。
- 非 live 首轮出现的 CourseRAG 流式 AppTest 15 秒超时是既有偶发问题，隔离复跑和完整复跑均通过；本轮未修改该无关用例。
- 归档和历史构造均未使用真实密钥、真实数据或 holdout；生产结构校验限于当前 `SessionRun`/`AgentReport`/`SalesData`/`InventoryData` 契约。
- 本机 `uv run` 需显式设置可写离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；runner 环境需确保已同步 `agent` extra。
- 默认运行会在 `docs/evaluation_runs/enterprise` 下产生新的未跟踪目录；本卡只保留本次正式归档，未执行额外默认测量。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `scripts/failure_timing.py` 的 `build_history`、`validate_history`、`prepare_group`、`measure_group_once`、`_reset_to_neutral`、`summarize_group` 与防覆盖函数，再对照 `tests/unit/test_failure_timing.py` 与归档 `report.md`。
2. 复现顺序：先跑卡面专项，再跑工作台回归，最后跑非 live 全量；完整 90 次测量单独执行，避免拖慢常规 CI；核对 90/9 条样本与 40 个 skip 的来源。
3. 适合用户亲自做的小改动：在 `GROUP_SPECS` 中调整某组旧值标记并确认专项能捕获；把某条归档样本 `valid` 改为 `False`，确认汇总分母与 `failures` 同步保留；在临时目录连续两次显式同路径运行，确认第二次返回 `2` 且首份文件不变；runner 推送后核对同版双 job。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 设计并实现工作台历史切换计时脚本、中性起点与三组预构造报告、严格计时窗口、逐次校验、平衡交错与汇总、057F 防覆盖与脱敏、专项测试、一次正式实测与脱敏归档、工作台回归、非 live 全量复跑、扫描与空白检查、本交接 | 本文件、仓库 diff、`docs/evaluation_runs/enterprise/ea-063f-failure-timing-20261228-165622-c3fce5e6/`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现小样本契约、失败分母与防覆盖行为，核对 runner 推送后的同版双 job 与双审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-063f-failure-timing`
- 基准/父提交短 SHA：`1be3936f`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51` ← `a548946b` ← `661a55d5`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `scripts/failure_timing.py`、`tests/unit/test_failure_timing.py`、`docs/evaluation_runs/enterprise/ea-063f-failure-timing-20261228-165622-c3fce5e6/{config.json,metrics.json,report.md,samples.jsonl,warmup.jsonl}`、`docs/handoff/EA-063F-failure-timing.md`
- 敏感模式扫描：`files_scanned=8 patterns=8 hits=0`（禁 API 密钥前缀、连字符后 16 位以上 slug、令牌前缀、云访问密钥前缀、私钥标记、UUID、32 位以上长十六进制）
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
