# EA-054 比较界面重跑计时验证交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-054-comparison-timing`
卡面模型：`deepseek-v4.1-flash`（`effort: ultra`；本轮断网合成，未调用模型服务）
基准/父提交：`f31f2ac5`（EA-053-comparison-status；完整 40 位 SHA 见最终回执）
范围：仅新增离线测量脚本、专项测试、脱敏测量归档与本交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成测量设计、脚本、测试、实测、扫描与交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **离线 AppTest 测量脚本**：新增 `scripts/comparison_timing.py`，复用 EA-052/EA-053 的合成运行数据与 `FakeWorkbenchAPI`，在真实 Streamlit AppTest 上测量“显式选择比较目标 → 本次重跑返回”的单调时钟耗时。没有真实浏览器、网络、数据库、模型、外部服务或 holdout 访问。
- **四组固定交互**：`h3-success`、`h3-partial`、`h25-success`、`h25-partial`。每组固定当前报告为 `2026-06-01 华东` 已完成报告；成功目标为同地区 `2026-06-02 华东` 已完成报告，拒算目标为同地区 `2026-06-02 华东` 部分报告（`missing_tools=["inventory_status"]`，但销售证据与摘要有效）。
- **生产结构补齐**：3 条与 25 条历史均使用独立 UUID 运行标识，补齐 `started_at`、任务、报告、审计与章节字段，并通过 `SessionRun` 校验；每条销售证据的 `content_hash` 用严格 `SalesData` 重新核对。历史按 `started_at` 降序排列，固定当前报告为首条。
- **计时与清选择边界**：计时只覆盖 `_comparison_box(app).select(target).run()` 从调用前到返回后的区间；AppTest 启动、令牌登录、历史加载、固定当前报告、结果校验与清选择均在计时外。清选择通过切换当前记录再切回固定记录完成，不修改比较选择状态本身。
- **顺序与预热**：四组按轮转的平衡顺序交错执行；每组 3 次预热单列记录，不计入有效统计；有效测量每组 30 次，共 120 条。
- **失败与汇总**：逐次样本保留 `valid`、`exclusion_reason`、计时请求、历史载荷字节、结果/旧值/历史不变/业务写入核对；失败不静默剔除。P50 为 `statistics.median`，P95 为最近秩 `ceil(0.95 * n) - 1`，均四舍五入到 2 位小数；不设置任何机器相关耗时门槛。
- **脱敏归档**：新增 `docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228/`，包含 `config.json`、`samples.jsonl`、`warmup.jsonl`、`metrics.json`、`report.md`。样本不包含运行标识、令牌、身份摘要、UUID 或长十六进制；仅保留组别、序号、耗时、布尔核验、请求数/请求路径和载荷字节。
- **专项测试**：新增 `tests/unit/test_comparison_timing.py`，覆盖分位边界、计时窗口与异常、平衡顺序、历史结构/摘要/交互、失败分母、旧值拒收、业务写入识别、两组 AppTest 单样本契约，以及归档 120/12 条与 P50/P95 复算。完整 120 次测量不在常规 CI 中执行。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型输出与 live 用例。

## 2. 入口和调用链

1. 环境同步与完整测量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv sync --locked --offline --extra agent
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync python scripts/comparison_timing.py \
     --output docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228 \
     --samples 30 --warmup 3
   ```

2. 确定性专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync pytest -q tests/unit/test_comparison_timing.py
   ```

3. 调用链：`build_history` → `validate_history`（`SessionRun`、`_sales_record_from_run`、`_sales_comparison`、`content_digest`）→ `prepare_group`（`RecordingFakeWorkbenchAPI` + `AppTest` 登录与固定当前报告）→ `balanced_order` → `measure_group_once`（`execute_timed` 包裹 `_select_comparison`）→ `_clear_selection`（计时外切换当前记录再切回）→ `summarize_group` → `write_archive`。
4. 输入输出：输入为 3 条或 25 条合成 `SessionRun` 历史、固定当前运行、固定成功/部分目标与 `FakeWorkbenchAPI`；输出为逐次脱敏 JSONL、汇总 JSON 与报告 Markdown。计时请求固定为 `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/thread-demo/runs` 三次只读请求；无任务提交、恢复、记忆写入或来源读取。
5. 历史载荷字节口径：fake `GET /agent/threads/thread-demo/runs` 响应体的 UTF-8 字节长度，等价于完整历史列表的紧凑 JSON（`ensure_ascii=False, separators=(',', ':')`）；脚本在准备阶段实际比对响应字节与紧凑 JSON 字节数。

## 3. 技术决策

- **复用 052/053 合成链而非新建服务**：直接复用 `test_sales_comparison` 的 `_sales_run` 数据构造与 `test_workbench_evidence` 的 `FakeWorkbenchAPI`，通过真实 `ui.py` 的 AppTest 路径运行；替代方案是调用内部比较函数或真实服务，前者不能覆盖界面重跑，后者违反断网与不改产品约束。
- **只测显式选择到重跑返回**：任务要求把准备和清选择置于计时外，因此测量 `selectbox.select(target).run()` 的完整返回区间；结果校验、当前记录切换清理与 AppTest 启动均不进入计时。清选择采用生产 UI 已有 `on_change` 路径，而不是直接改 session state。
- **部分报告仍保留有效销售证据**：拒算组使用 `partial` 状态和 `missing_tools=["inventory_status"]`，同时保留有效销售 SQL 证据与 `content_hash`；这样验证的是状态拒算，而不是缺失证据或坏摘要导致的失败。
- **平衡轮转顺序**：每个测量轮次按 `round % 4` 轮转组起始位置，使四组在首尾位置尽量均衡，避免固定先后顺序带来的环境偏差；不使用随机数，复现确定。
- **失败保留与无门槛**：异常样本仍进入 JSONL，并在 `attempts/n/excluded/exclusion_reasons` 中保留；仅排除无效样本于分位数分母，不用耗时阈值筛样本。这样既能保留阴性结果，也避免把机器速度误判为正确性。
- **载荷字节用实际响应核对**：不只记录构造长度，而是在 `prepare_group` 中比较 fake 响应 `response.content` 与紧凑 JSON 长度，避免口径漂移。
- **决策归属**：上述工程实现由 AI 根据任务卡作出；范围、断网、无产品改动、无密钥、无 holdout 等红线由任务卡与团队确认。

## 4. 运行与测试

环境：CPython 3.11.15，uv 0.11.10，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，macOS arm64。所有测试均使用 `UV_CACHE_DIR=/tmp/uv-cache2` 与断网锁定依赖；未调用模型、数据库、网络或外部服务。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 离线环境同步 | `UV_CACHE_DIR=/tmp/uv-cache2 uv sync --locked --offline --extra agent` | 成功；`/tmp/uv-cache` 缺少缓存的 `pdfminer-six`，切换既有 `/tmp/uv-cache2` 后离线完成，未联网安装 |
| 新专项 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync pytest -q tests/unit/test_comparison_timing.py` | 12 passed，0 failed，0.76s |
| 卡面专项 + 050/053/054 | `... pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py tests/unit/test_comparison_timing.py` | 71 passed，0 failed，9.36s |
| 049F→054 比较链回归 | `... pytest -q tests/unit/test_inventory_threshold.py tests/unit/test_evidence_digest.py tests/unit/test_sales_comparison.py tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_status.py tests/unit/test_comparison_timing.py` | 152 passed，0 failed，11.42s |
| 工作台与演示回归 | `... pytest -q tests/unit/test_workbench_*.py tests/unit/test_demo_rehearsal.py` | 74 passed，0 failed，27.27s |
| 非 live 全量首次 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'` | 837 passed，40 skipped，1 failed，5 deselected，10 subtests passed，77.42s；失败为未改动的 CourseRAG 流式 AppTest 15s 超时 |
| 失败用例隔离复跑 | `... pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0 failed，0.88s |
| 非 live 全量复跑 | 同首次命令 | 838 passed，40 skipped，0 failed，5 deselected，10 subtests passed，53.20s |
| 语法检查 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync python -m py_compile scripts/comparison_timing.py` | 通过 |
| 空白检查 | `git diff --check`；新增文件逐文件 `git diff --no-index --check /dev/null <file>` | 均无输出 |
| 敏感模式扫描 | 扫描新增 8 个文件、1988 行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 0 命中 |

### 完整测量结果

来源：`docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228/metrics.json` 与 `samples.jsonl`（四组各 30 条有效，共 120 条；预热 12 条单列）。

| 组别 | 历史条数 | 载荷字节 | 交互 | 尝试 | n（有效） | 排除 | P50 ms | P95 ms | 计时请求/组 | 结果正确 | 无旧值 | 历史未变 | 无业务写入 |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| h3-success | 3 | 3040 | 成功差额 | 30 | 30 | 0 | 40.35 | 53.69 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 |
| h3-partial | 3 | 3040 | 部分报告拒算 | 30 | 30 | 0 | 40.25 | 52.92 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 |
| h25-success | 25 | 25106 | 成功差额 | 30 | 30 | 0 | 39.92 | 53.40 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 |
| h25-partial | 25 | 25106 | 部分报告拒算 | 30 | 30 | 0 | 40.03 | 52.93 | 90（每次 3 GET） | 30/30 | 30/30 | 30/30 | 30/30 |

说明：本结果是断网 AppTest 合成路径的单调时钟测量，受 AppTest 固定开销与合成假接口影响；四组数字接近不能据此断言生产瓶颈、提速或性能目标。非 live 全量首轮失败与本次新增文件无交集，隔离复跑和完整复跑均通过；40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。

## 5. 问题与风险

- 测量只覆盖 Streamlit AppTest 的进程内合成路径；未验证真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务或生产延迟，不能将本归档用于线上瓶颈判断。
- 3 条与 25 条历史的 AppTest 耗时接近，可能由 AppTest 固定开销主导；本卡只记录事实，不据此外推比较功能性能。
- 非 live 首轮出现的 CourseRAG 流式 AppTest 15s 超时是既有偶发问题，隔离复跑和完整复跑均通过；本轮未修改该无关用例。
- 归档和历史构造均未使用真实密钥、真实数据或 holdout；生产结构校验限于当前 `SessionRun`/`AgentReport`/`SalesData` 契约。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `scripts/comparison_timing.py` 的 `build_history`、`validate_history`、`prepare_group`、`measure_group_once`、`summarize_group`，再对照 `tests/unit/test_comparison_timing.py` 与归档 `report.md`。
2. 复现顺序：先跑新专项，再跑 049F→054 比较链和工作台回归，最后按第 4 节命令跑非 live 全量；完整 120 次测量单独执行，避免拖慢常规 CI。
3. 适合用户亲自做的小改动：在真实浏览器中分别选择同地区完整报告和部分报告，核对差额/拒算与旧值清除；在真实服务环境重复 3 条与 25 条历史场景；runner 推送后核对同版双 job、候选 SHA 与双审记录。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 设计并实现离线 AppTest 计时脚本、生产结构合成历史、四组平衡测量、脱敏归档、确定性专项测试、专项/比较/工作台/非 live 实测、扫描与空白检查、本交接 | 本文件、仓库 diff、归档 `metrics.json`/`samples.jsonl`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现 AppTest 测量与真实环境交互，核对推送后同版双 job 与双审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-054-comparison-timing`
- 基准/父提交：`f31f2ac5`（EA-053-comparison-status；完整 40 位 SHA 见最终回执）
- 父链（短 SHA）：`f31f2ac5`（EA-053）← `5f62a730`（EA-052）← `5be961c3`（EA-051）← `ef898263`（EA-050）← `7832b198`（EA-049F）← `8bfc5fce`（EA-049）← `c70b61ff`（EA-048）← `a74a63aa`（EA-047F）
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `scripts/comparison_timing.py`、`tests/unit/test_comparison_timing.py`、`docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228/{config.json,metrics.json,report.md,samples.jsonl,warmup.jsonl}`、`docs/handoff/EA-054-comparison-timing.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型输出、live 用例、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
