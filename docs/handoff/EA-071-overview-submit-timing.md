# EA-071 概览提交计时交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-071-overview-submit-timing`
基线：`2f785577`（EA-070F 终审候选，与 `main` 核对一致后开工；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`2f785577` ← `68de456f` ← `be5bc1b3` ← `65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe`
范围：仅新增离线计时脚本、专项测试、独立脱敏实测归档与本交接；未修改产品代码、种子、迁移、依赖、锁文件、权限、演示文档或旧归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成脚本、专项测试、正式实测归档、聚焦回归、非 live 全量复跑、扫描与交接；任务卡方向、范围与红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **离线计时脚本**：新增 `scripts/overview_submit_timing.py`。每样本独立创建全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话，保证同等初态；首轮 `2026-06-01` 华南 `C300` 概览不计时并校验成功；次轮 `2026-06-02` 华南 `C300` 分 `normal`（库存正常）与 `failure`（库存持续失败）两组，单调钟只包围次轮“生成报告”按钮点击至 AppTest 重跑返回。
- **逐样本核验**：核对次轮计时窗口内新增恰好一次 `PUT` 提交、同线程新运行、任务参数为 `2026-06-02` 华南 `C300`；核对 480 元销售证据（参数、汇总数据、内容摘要、唯一审计与章节绑定）与制度证据；核对库存正常完成，或故障组两次库存失败、部分报告契约、无旧库存正文与无库存/销售证据复用；核对 planner 调用增量 2、工具与尝试增量 3（正常）/4（失败）、运行增量 1，且无复用、无任务/恢复/记忆写入请求。
- **业务状态与测量失败分列**：故障组符合契约的部分报告（`partial_missing_inventory`）计为有效业务样本；动作/应用异常、无效时长、提交或运行不符、禁用请求、调用增量不符、复用等作为测量失败单独记录；报告契约、证据、库存结果或界面文本不符作为业务契约失败单独记录；两者均保留在逐样本记录、汇总分母与失败清单中。
- **统计与归档**：两组按轮转平衡顺序交错执行；各预热 3 次单列且不计入统计；正式各 30 次。P50 用 `statistics.median`，P95 用最近秩 `ceil(0.95 * n) - 1`，仅按有效样本计算；逐条记录可复算；无机器耗时门槛；不外推线上性能或真实超时等待。归档写入 `docs/evaluation_runs/enterprise/ea-071-overview-submit-timing-20261229-035312-7d148db1/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`），不含原始载荷、线程/运行/证据标识、令牌或敏感值。
- **正式实测结果（来源：上述归档 `metrics.json` / `report.md`）**：`normal` 30/30 有效，P50 79.62 ms，P95 111.98 ms，业务状态 `completed:30`；`failure` 30/30 有效，P50 324.79 ms，P95 436.51 ms，业务状态 `partial_missing_inventory:30`；两组测量失败 0、业务契约失败 0、预热各 3/3 有效。故障组窗口包含生产重试路径固定的 0.15 秒 `sessions.RETRY_DELAY`，不是真实网络超时等待。
- **未完成/待验证**：runner 敏感扫描与自动提交后的候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_overview_submit_timing.py
   ```

2. 正式实测复现（默认自动分配新目录，拒绝覆盖旧归档与非空目录）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/overview_submit_timing.py --samples 30 --warmup 3
   ```

3. 演示/工作台聚焦回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_*.py tests/unit/test_workbench_*.py \
     tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_overview_submit_timing.py \
     tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_timing.py \
     tests/unit/test_failure_timing.py tests/unit/test_history_report_binding.py \
     tests/unit/test_memory_rehearsal.py tests/unit/test_memory_locate_window.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：脚本 `run_measurement` → 平衡轮转 `balanced_order` → 每样本 `SampleSession`（`OverviewFailureHarness` → 进程内 `TestClient` → `httpx` 重定向 → `AppTest` 工作台 → `_submit` 首轮）→ 次轮字段预置与故障开关 → `click_submit_button` 仅计时 `button.click().run()` → `measure_session` 校验请求/运行/报告/证据/审计/界面/调用增量 → `build_metrics` → `write_archive`。`AppTest` 提交经 `ui.py` 表单 `PUT /agent/threads/{thread}/runs/{run}` 进入 `SessionService._run` 与 LangGraph（`supervisor` → `data_agent` → `execute` → `knowledge_agent` → `execute` → `report_agent`），故障组库存工具两次抛出 `ToolFailure("inventory_unavailable")` 后生成部分报告。

## 3. 技术决策

- **每样本新建独立环境而非复用线程**：任务卡要求“每样本独立同等初态”，因此每个样本重建应用、存储、登录、制度与会话，避免历史与记忆串扰；代价是 66 次环境构建，但实测总时长约 1 分钟，可接受。AI 提议。
- **计时窗口只包点击到重绘返回**：复用 070F 的次轮字段准备，但不把 `_submit`（含下拉选择与问题输入）、首轮执行、故障开关或报告切换计入；用 `execute_timed` 仅包围 `button.click().run()`。AI 提议。
- **复用 070F 契约断言**：直接复用 `_assert_first_report`、`_assert_second_report` 与 `_assert_sales_binding`，正常组另写 `_assert_normal_second_report`，保证证据/审计/章节绑定口径与 070F 一致。替代方案是复制断言，但容易漂移。AI 提议。
- **业务状态与测量失败分离**：故障组部分报告是预期业务结果，不应被当作测量失败；因此 `valid = measurement_ok and business_contract_ok`，并在 `metrics.json` 分列 `business_status`、`measurement_failures`、`business_contract_failures`。AI 提议。
- **无耗时门槛、无线上外推**：只记录耗时与统计，不按耗时判定通过；故障组窗口包含生产固定 0.15 秒重试间隔，在配置与报告中显式说明其不是真实网络超时等待。AI 提议。
- **归档防覆盖**：沿用 EA-054/EA-063F 的独立目录、锁文件、旧归档保护与外部路径脱敏；实测归档固定落仓，复现命令默认分配新目录。AI 提议。

## 4. 运行与测试

环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.2.1-arm64-arm-64bit`；离线缓存 `/tmp/uv-cache-full`，命令均带 `--offline`，未联网、未改依赖。

| 场景 | 命令 | 实际结果 |
| --- | --- | --- |
| 卡面专项 | `pytest -q tests/unit/test_overview_submit_timing.py` | `21 passed in 2.17s`（pass 21 / skip 0 / fail 0） |
| 正式实测 | `python scripts/overview_submit_timing.py --samples 30 --warmup 3` | 退出码 0；`normal` 30/30 有效，P50 79.62 ms，P95 111.98 ms；`failure` 30/30 有效，P50 324.79 ms，P95 436.51 ms；预热各 3/3 有效；测量失败 0、业务契约失败 0 |
| 演示/工作台聚焦回归 | 第 2 节第 3 条命令 | `207 passed in 65.91s`（pass 207 / skip 0 / fail 0） |
| 非 live 全量首轮 | `pytest -q -m 'not live'` | `1 failed, 1022 passed, 40 skipped, 5 deselected, 10 subtests passed in 136.13s`；唯一失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 超时（与 EA-040/043/044/045/046/046F/047F/064/065/066/070F 记录一致） |
| 失败用例隔离复跑 | `pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.88s` |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | `1023 passed, 40 skipped, 5 deselected, 10 subtests passed in 108.17s`（pass 1023 / skip 40 / fail 0） |
| `git diff --check` | `git diff --check` | 无输出（退出码 0） |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。本轮未修改无关用例。

## 5. 问题与风险

- 本卡只新增计时脚本、测试、归档与交接，未改产品代码或种子；未发现需单报的产品缺陷。
- 故障组次轮窗口包含生产重试路径固定的 0.15 秒 `RETRY_DELAY`，因此其 P50/P95 高于正常组；该差异是本地固定退避，不是真实网络超时等待，也不能外推为线上超时性能。
- 实测为断网合成 AppTest/进程内路由路径；合成 planner、业务工具与内存存储不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器渲染。
- 非 live 全量首轮出现既有 CourseRAG 流式 AppTest 偶发超时，隔离复跑与完整复跑均通过；不作为本卡回归失败，也未修改无关测试。
- 归档的 `samples.jsonl` 只保留耗时、布尔校验、计数与固定原因码，不含原始 HTTP 载荷、线程/运行/证据标识、令牌或业务敏感值；复现命令默认写入新目录。
- 本机默认 `uv` 缓存在沙盒中不可写，需使用已准备的可写离线缓存（如 `/tmp/uv-cache-full`）。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳、holdout、runner 推送后的同版双 job、候选完整 SHA、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 阅读顺序：`scripts/overview_submit_timing.py` 的 `SampleSession._setup`、`click_submit_button`、`measure_session`、`summarize_group`、`build_metrics`；再对照 `tests/unit/test_overview_failure_rehearsal.py` 的 `_assert_first_report`、`_assert_second_report` 与 `src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` 的重试路径；最后看归档 `report.md` 与 `metrics.json`。
2. 复现顺序：先跑卡面专项，再跑第 2 节聚焦回归，最后跑非 live 全量并分列通过、跳过、失败；若全量首轮出现 CourseRAG AppTest 超时，先隔离复跑该用例，再完整复跑。
3. 适合用户亲自做的小改动：把故障组次轮改为 `2026-06-02` 华东并确认销售证据与无旧库存断言仍成立；在 `measure_session` 中临时把计时窗口扩到包含字段选择，确认测试能识别边界变化并恢复；新增一组“首轮失败、次轮成功”对照并核对统计分母与业务状态分列。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增离线概览提交计时脚本、专项测试、正式脱敏实测归档、交接；执行卡面专项、演示/工作台聚焦回归、非 live 全量首轮/隔离复跑/复跑、空白检查与敏感扫描 | 本文件、仓库 diff、归档 `report.md`/`metrics.json`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-071-overview-submit-timing`
- 基线提交：`2f785577`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：见文首；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`；候选完整 SHA 待 runner 回执确认
- diff 清单：新增 `scripts/overview_submit_timing.py`、`tests/unit/test_overview_submit_timing.py`、`docs/evaluation_runs/enterprise/ea-071-overview-submit-timing-20261229-035312-7d148db1/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`）、`docs/handoff/EA-071-overview-submit-timing.md`；未修改既有文件
- 敏感模式扫描：新增/修改文件与归档全文 7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）0 命中；另核对令牌、Bearer、证据前缀均不在归档中
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审
