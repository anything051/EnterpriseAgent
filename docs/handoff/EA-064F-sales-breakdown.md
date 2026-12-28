# EA-064F 销售拆分业务矛盾校验（终审退修）交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-064f-sales-breakdown`
基准：`e6e3939d`（EA-064 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51`
范围：仅修工作台销售拆分校验、专项测试与本交接；未修改工具、后端、契约、依赖、锁文件、种子、迁移、历史数据或归档。断网合成，未触碰 holdout、外部服务或密钥；036 继续暂缓。
贡献归属：AI 按任务卡完成矛盾校验、专项测试、回归、全量复跑、扫描与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **先复现**：用摘要匹配的合成证据直接调用 `_sales_breakdown`，修改前 `units < order_count`（2 笔 1 件）、单笔多件不能整除（1 笔 4 件 145001 分）均返回 `ready`，矛盾数据仍被拆分；修改后均返回 `unavailable`。
- **补充 daily_sales_v1 两侧矛盾校验**：在 `_sales_breakdown` 中对前日、后日分别校验：
  - 件数不得少于订单笔数（`order_count > 0 and units < order_count` 视为矛盾；依据 `daily_sales_v1` 每笔一行且每笔 `units` 为正整数）。
  - 单笔且正件数时，销售额分必须能被件数整除（`order_count == 1 and units > 0 and revenue_cents % units != 0` 视为矛盾；依据单笔金额 = 件数 × 单价）。
- **保留原规则与合法边界**：
  - 零笔规则不变：任一日零笔且件数与销售额均为零时，仍按“订单笔数为零、不补零”降级，不拆分；零笔但件数或销售额非零仍判矛盾。
  - 合法零价保留：`units > 0` 且 `revenue_cents == 0` 不判矛盾（单笔 0 分也可被件数整除），可正常拆分。
  - 单笔整除只作用于 `order_count == 1`；多笔订单即使销售额分不能被总件数整除，仍正常拆分。
  - 矛盾时 `_sales_comparison` 仍返回 `ready` 与 050 原差额、两侧章节/调用来源；仅 `breakdown` 置为 `unavailable`，界面保留原比较与来源，不展示平均每单金额、笔数项、每单金额项与尾差。
- **专项测试**：在 `tests/unit/test_sales_breakdown.py` 新增 13 项（总数由 17 增至 30），覆盖前后日“件数少于笔数”、前后日“单笔销售额分不能被件数整除”、单笔多件合法与非法、合法零价（单笔/多笔/前日零价后日转正）、多笔不可整除仍拆分，以及矛盾选择与合法记录来回切换后的拆分恢复；原有分数、尾差、半分舍入、零笔与切换断言全部保留。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面测试：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_sales_comparison.py
   ```

2. 本卡专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_sales_breakdown.py
   ```

3. 销售比较与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_sales_breakdown.py tests/unit/test_sales_comparison.py \
     tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_status.py \
     tests/unit/test_comparison_timing.py tests/unit/test_evidence_digest.py \
     tests/unit/test_workbench_api.py tests/unit/test_workbench_evidence.py \
     tests/unit/test_workbench_memory.py tests/unit/test_workbench_reconcile.py \
     tests/unit/test_workbench_resume.py tests/unit/test_workbench_scenarios.py \
     tests/unit/test_workbench_trace.py tests/unit/test_demo_rehearsal.py \
     tests/unit/test_demo_docs_contract.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs` → `show_sales_comparison` → `_sales_comparison`（050 双侧严格校验、早晚日排序、原差额）→ `_sales_breakdown`（前/后日 daily_sales_v1 矛盾校验 → 零笔规则 → 精确分数拆分与尾差）→ 工作台展示：`breakdown.status == "ready"` 才显示均值与分摊，否则保留原比较与来源并提示不拆分。

## 3. 技术决策

- **校验放在拆分层而非 050 比较层**：任务要求矛盾时保留 050 原比较和来源；`_sales_comparison` 仍返回 `ready`，由 `_sales_breakdown` 返回 `unavailable`，界面自然保留原比较、隐藏均值与分摊，不改变 050 行为。
- **两侧统一循环校验**：前日与后日使用同一规则，避免只查后日或只查单侧的遗漏；原因文本明确区分前日/后日与具体矛盾类型，便于审查与排障。
- **只对单笔套整除**：`daily_sales_v1` 多笔汇总金额是各笔 `units × unit_price_cents` 之和，总额不必被总件数整除；因此 `revenue_cents % units == 0` 仅在 `order_count == 1` 时作为矛盾条件。
- **合法零价不判矛盾**：`unit_price_cents >= 0` 允许零价，`revenue_cents == 0` 且 `units > 0` 是合法数据；仅保留“零件但销售额非零”这一不可能组合。
- **零笔规则优先于拆分**：零笔且件数、销售额均为零时不视为矛盾，仍按既有“不补零、不拆分”处理。
- **决策归属**：任务卡方向、范围与红线由用户/团队确认；具体校验位置、原因文案与测试组织由 AI 提议并实现。

## 4. 运行与测试

环境：Python 3.11.15（CPython），macOS arm64，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0；断网，使用已备 `/tmp/uv-cache-full` 离线同步，无浏览器/数据库/模型/外部服务。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 修改前复现 | 摘要匹配合成证据直接调用 `_sales_breakdown` | `units<orders`、单笔不可整除均返回 `ready`（矛盾仍拆分） |
| 环境同步 | `UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --extra agent --group dev` | 成功，离线缓存安装到项目 `.venv` |
| 卡面测试 | `pytest -q tests/unit/test_sales_comparison.py` | 41 passed，0 failed，4.54s |
| 本卡专项 | `pytest -q tests/unit/test_sales_breakdown.py` | 30 passed，0 failed，5.93s |
| 销售比较 + 工作台回归 | 见第 2 节命令 | 265 passed，0 failed，69.84s |
| 非 live 全量首轮 | `pytest -q -m 'not live'` | 971 passed，1 failed，40 skipped，5 deselected，10 subtests passed，107.71s；失败为未改动的 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.93s |
| 非 live 全量复跑 | 同首轮命令 | 972 passed，40 skipped，0 failed，5 deselected，10 subtests passed，82.17s |
| 语法编译 | `python -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_sales_breakdown.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 7 类模式，覆盖本卡改动/新增文件、相对基准与相对主线的累计新增行、父链最近 20 个提交 | 全部 0 命中，见第 8 节 |

说明：非 live 首轮失败与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。拆分测试为断网合成 AppTest，不代表真实模型、数据库或浏览器验收。

### 关键断言

- 矛盾前后日（2 笔 1 件 / 1 笔 4 件 145001 分）：`_sales_comparison` 仍为 `ready` 且保留原差额；`_sales_breakdown` 为 `unavailable`；AppTest 显示原比较与来源、不显示均值与分摊。
- 单笔多件合法（1 笔 4 件 60000 分、1 笔 6 件 96000 分）：拆分 `ready`，分项和等于原差额。
- 单笔多件非法（后日 1 笔 6 件 96001 分）：`unavailable`，提示“后日单笔销售额分不能被件数整除”。
- 合法零价（1 笔 4 件 0 分、2 笔 5 件 0 分、前日零价后日 2 笔 6 件 12000 分）：均 `ready`，无矛盾提示。
- 多笔不可整除（前日 2 笔 3 件 302 分、后日 2 笔 5 件 501 分 / 3 笔 5 件 502 分）：均 `ready`，分数展示与分项和断言通过。
- 矛盾记录与合法记录来回切换：拆分隐藏与恢复正确，原差额始终保留。

## 5. 问题与风险

- 仅验证 Streamlit AppTest 合成路径与固定种子；真实 PostgreSQL 聚合、真实模型输出、真实浏览器渲染与 live 服务未验证。
- 校验仅覆盖 `daily_sales_v1` 可由聚合字段反推的明显矛盾（件数少于笔数、单笔不能整除、零笔/零件异常）；多笔汇总下更细的订单级不一致（例如个别行单价或件数异常但汇总仍看似合理）无法仅凭聚合字段识别。
- 合法零价与多笔不可整除按任务卡要求放行；若业务后续要求更严格口径，需另行定义并同步 050 校验与展示。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审和固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `_sales_breakdown` 的循环校验与 `_sales_comparison` 调用点，再对照 `tests/unit/test_sales_breakdown.py` 新增的四组测试。
2. 复现顺序：先跑卡面专项，再跑拆分专项与工作台回归，最后跑非 live 全量；手工核对 2 笔 1 件与 1 笔 4 件 145001 分应只保留原比较、不显示均值与分摊。
3. 适合用户亲自做的小改动：把某个多笔用例的 `order_count` 改为 1 观察单笔整除规则是否生效；构造 `units > 0, revenue_cents = 0` 的零价日确认仍可拆分；在真实浏览器中复核矛盾提示与原比较来源展示。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现矛盾数据被拆分；在 `_sales_breakdown` 增加前后日件数/单笔整除校验；保留零笔、合法零价与多笔不可整除规则；新增 13 项专项测试；卡面测试、265 项回归、非 live 全量首轮与复跑、编译、空白检查、敏感扫描与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现矛盾与合法边界、核对真实浏览器展示，并决定是否扩展订单级一致性校验或真实环境验收 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-064f-sales-breakdown`
- 基准提交：`e6e3939d`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`e6e3939d` ← `76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_sales_breakdown.py`；新增 `docs/handoff/EA-064F-sales-breakdown.md`
- 敏感模式扫描：`sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制共 7 类模式；本卡 3 个改动/新增文件全文 `lines_scanned=3649 hits=0`，本卡 diff 新增行 `lines_scanned=287 hits=0`，相对 `origin/main` 累计新增行 `lines_scanned=1029 hits=0`，相对 `origin/main` 累计改动/新增文件全文 `files_scanned=4 lines_scanned=3760 hits=0`，父链提交新增行 `lines_scanned=6644 hits=0`，最近 20 个父链提交新增行 `lines_scanned=14310 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
