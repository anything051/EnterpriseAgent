# EA-064 销售变化笔数/每单金额算术拆分交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-064-sales-breakdown`
基准：`76a79df6`（EA-063F 合并后；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51` ← `a548946b`
范围：仅修改工作台销售比较展示与计算、新增专项测试与本交接；未修改工具、后端、权限、依赖、锁文件、种子、迁移、历史数据或归档。断网合成，未触碰 holdout、外部服务或密钥。
贡献归属：AI 按任务卡完成算术拆分实现、专项测试、回归、全量复跑、扫描与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **沿用 050 严格校验**：拆分只在 `_sales_comparison` 返回 `ready` 后计算，直接复用已通过双侧严格校验的 `earlier`/`later` 记录；订单笔数、销售额、件数、章节、调用序号与审计来源全部保留，不新增请求、写入或后端字段。
- **固定拆分口径**：按早晚日排序（沿用 050），固定“先变笔数、再变每单金额”：
  - 笔数项 = `(后日笔数 − 前日笔数) × 前日平均每单金额`
  - 每单金额项 = `后日笔数 × (后日平均每单金额 − 前日平均每单金额)`
  - 两项之和恒等于原金额差额 `后日销售额 − 前日销售额`。
- **精确算术与舍入**：使用 `fractions.Fraction`（等价整数有理数运算），禁止先舍入平均每单金额再计算。笔数项按“半分远离零”四舍五入到分；每单金额项 = 总差额 − 已展示笔数项；尾差（`每单金额项 − 精确每单金额项`）明确归入每单金额项，分项相加精确等于原差额。
- **零笔与数据矛盾**：任一日订单笔数为零时不拆分、不补零；零笔但件数或销售额非零、或零件但销售额非零视为数据矛盾，同样不拆分；两种情况均保留合法的原比较（`difference` 与两侧证据照常展示），仅拆分不可用并说明原因。
- **展示内容**：在销售比较区展示两日平均每单金额及算式、两日证据章节/调用来源、笔数项与每单金额项、分项核对、尾差归属（无尾差时明确写“无尾差”）；明确“按订单（不按客户或 SKU）”、“先变笔数、再变每单金额的顺序会影响分摊结果”、“仅为算术拆分，不推断因果关系、趋势或库存变化”。循环小数时展示值带“约”并给出精确分数，计算仍用精确分数。
- **异常与切换沿用原规则**：证据不足、摘要冲突、权限、同日/异区拒绝、身份/线程/当前运行/数据变化清理比较选择的原逻辑未改；不可比较时不输出差额，也不输出拆分。
- **专项测试**：新增 `tests/unit/test_sales_breakdown.py` 共 17 项，覆盖种子华东/华南原始证据对照、反向选择、增减抵消、零笔（前后日各一）、数据矛盾、循环小数（正负尾差）、正负半分远离零舍入、同日/异区拒绝、历史切换与摘要冲突降级，以及 AppTest 无业务写入与请求数约束。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_sales_breakdown.py
   ```

2. 工作台与比较回归：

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

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs` → `show_sales_comparison` → `_sales_comparison`（双侧严格校验、早晚日排序、原差额）→ `_sales_breakdown`（精确分数、笔数项舍入、尾差归入每单金额项）→ 工作台分项展示；`_round_half_away_from_zero` 用整数 `divmod` 实现半分远离零；`_format_average_cents`/`_format_fraction_cents` 仅用于阅读展示。

## 3. 技术决策

- **精确有理数而非浮点/先舍入**：用 `Fraction` 直接表示“分”的精确值，避免浮点误差与“先舍入均值”误差；代价是 `_sales_comparison` 返回值中出现 `Fraction`，仅供内部与测试使用，界面只展示字符串。
- **笔数项舍入 + 每单金额项兜底**：满足“分项相加精确等于原差额”的硬约束；尾差至多 0.5 分，明确归属每单金额项并在界面标注。
- **零笔/矛盾保留原比较**：不把拆分失败扩大为比较失败，避免丢失 050 已有的合法差额与证据；仅禁用拆分并说明原因，不补零、不伪造平均值。
- **矛盾判定保守**：仅拒绝明显自相矛盾的数据（零笔却有件数/销售额、零件却有销售额），不额外发明 `units >= order_count` 等未在契约中约定的规则。
- **不改 050 校验与作用域逻辑**：拆分只读复用 `earlier`/`later`，不重复校验、不新增 API 请求或写入，保持原有权限与切换语义。
- 以上方案由 AI 提议并实现；方向、范围和红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略；使用可写缓存 `/tmp/uv-cache-full`，未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面专项（首次） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_sales_breakdown.py` | 17 passed，0 failed，2.91s |
| 销售比较 + 拆分 | 同环境 `tests/unit/test_sales_comparison.py tests/unit/test_sales_breakdown.py` | 58 passed，0 failed，6.79s |
| 工作台/比较/演练/文档回归 | 见第 2 节命令 | 252 passed，0 failed，66.59s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，958 passed，40 skipped，5 deselected，10 subtests passed，104.70s；失败为未改动的 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.89s |
| 非 live 全量复跑 | 同首次命令 | 959 passed，40 skipped，0 failed，5 deselected，10 subtests passed，80.16s |
| 语法编译 | `python -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_sales_breakdown.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式累计扫描 | 本卡改动/新增文件与相对基准的累计新增行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 见第 8 节 |

说明：非 live 首轮失败与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。拆分测试为断网合成 AppTest，不代表真实模型、数据库或浏览器验收。

## 5. 问题与风险

- 仅验证 Streamlit AppTest 合成路径与固定种子；真实 PostgreSQL 聚合、真实模型输出、真实浏览器渲染与 live 服务未验证。
- 严格契约拒绝额外字段或非严格整数；若未来扩展销售字段或查询版本，需同步更新 `contracts.py`、050 校验与本卡拆分测试。
- “数据矛盾”仅覆盖明显不可能的零笔/零件组合；真实业务中若出现其他口径冲突（如订单与件数/金额的复杂不一致），需另行定义规则。
- 拆分顺序固定为先笔数、后每单金额；不同顺序会得到不同分摊，界面已注明，不可把该拆分当作因果或趋势结论。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审和固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `_sales_breakdown`、`_round_half_away_from_zero`、`_format_average_cents`、`_sales_comparison` 与 `show_sales_comparison` 中拆分展示段，再对照 `tests/unit/test_sales_breakdown.py`。
2. 复现顺序：先跑卡面专项，再跑销售比较/工作台回归，最后跑非 live 全量；手工核对种子华东 `-¥725.00 + (-¥125.00) = -¥850.00`、华南 `¥0.00 + ¥180.00 = ¥180.00`。
3. 适合用户亲自做的小改动：把 `tests/unit/test_sales_breakdown.py` 中某个半分数值改为 `later_orders=4` 观察舍入与尾差变化；构造一个零笔日并确认原差额仍在但拆分被禁用；在真实浏览器中复核展示顺序、负数括号与免责声明。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 工作台销售变化精确算术拆分、零笔/矛盾降级、展示与尾差归属、17 项专项测试、252 项相关回归、非 live 全量首轮与复跑、编译、空白检查、敏感扫描与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现种子与边界、核对真实浏览器展示，并决定是否扩展拆分口径或真实环境验收 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-064-sales-breakdown`
- 基准提交：`76a79df6`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`76a79df6` ← `1be3936f` ← `4b63e37f` ← `ed22d037` ← `e32beb41` ← `0e5353ce` ← `6405bc51` ← `a548946b`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_sales_breakdown.py`、`docs/handoff/EA-064-sales-breakdown.md`
- 敏感模式扫描：`files_scanned=3 patterns=7 file_lines_scanned=3354 diff_added_lines_scanned=226 hits=0`（覆盖 `sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制；含相对基准的累计新增行与新增文件）
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
