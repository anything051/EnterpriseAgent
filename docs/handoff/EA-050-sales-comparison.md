# EA-050 同会话销售报告只读比较交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-050-sales-comparison`
基准：`7832b198`（EA-049F-inventory-threshold）
继承链：`7832b198` → `8bfc5fc`（EA-049）→ `c70b61f`（EA-048）→ `a74a63a`（EA-047F）→ `5d2953e`（EA-047）
范围：仅修改工作台 UI、新增专项单测与本交接；未修改后端、权限、种子、依赖、锁文件、迁移或历史归档。断网合成，未触碰 holdout、外部服务或密钥。
贡献归属：AI 按任务卡完成工作台实现、专项测试、回归、全量复跑、扫描与交接；任务卡方向、范围与红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **同线程显式比较入口**：分析员在当前会话选中一条已加载运行后，可在“销售报告只读比较”区显式选择另一条本线程历史；选择器初始为空，不自动选基准，不读取记忆补值。
- **只使用成功唯一绑定的销售证据**：每条运行必须满足：
  - 报告已完成、`missing_tools` 为空，运行与报告 `task_id` 一致；
  - 任务类型为 `sales` 或 `overview`，且任务显式给出有效日期、地区；
  - 恰有一条成功 `sales_summary` 调用和一条 SQL 证据，且通过 `evidence_links` 的唯一双向绑定；
  - 证据来源为 SQL、固定快照为 `qh-2026-06-v1`、`query_id` 为 `daily_sales_v1`；
  - 查询参数与数据分别通过 `contracts.sales_summary`、`contracts.SalesData` 严格校验，拒绝额外字段、布尔值、字符串、负数等偏离契约的值；
  - 证据参数中的日期、地区与任务一致。
- **差额口径**：仅比较同地区、不同日期的两条记录；固定按后日减前日，金额使用整数分计算，界面按元显示。双方均展示日期、地区、订单笔数、件数、金额，以及对应报告章节和调用序号。界面明确说明“不按 SKU”，不推断趋势、库存变化或因果关系，不发起业务请求。
- **异常不出差额**：异地区、同日、快照不一致、查询版本错误、任务与证据错配、报告任务标识错配、证据缺失/多条/未唯一绑定、无效数值、未完成报告等均返回明确原因，不输出差额。
- **状态隔离**：身份、线程、当前运行或已加载数据变化时清除旧比较选择；比较结果每次按当前内存数据重算，不保存旧结果。原有提交核对、恢复、证据定位链路保持不变；历史运行标签在 8 位前缀冲突时追加尾部标识，避免选项歧义。
- **专项测试**：`tests/unit/test_sales_comparison.py` 共 41 项，复用 EA-048 的 `005_business_snapshot.sql` 种子，覆盖：
  - 华东 `2026-06-01 → 06-02`：`¥1,450.00 → ¥600.00`、`2 → 1` 笔、`12 → 4` 件，差额 `-¥850.00`、`-1` 笔、`-8` 件；
  - 华南 `2026-06-01 → 06-02`：`¥300.00 → ¥480.00`，差额 `+¥180.00`、`0` 笔、`+3` 件；
  - 正反选顺序方向不变；AppTest 显式选择、无自动基准、无重复业务请求；
  - 上述异常分支、身份/线程/运行/数据失效清理、证据定位保留。
- **未完成/待验证**：runner 自动提交/推送、候选提交完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器布局、真实 PostgreSQL/Redis/Ollama/库存/模型服务、live 用例与真实网络。

## 2. 入口和调用链

1. 卡面专项命令（离线）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_sales_comparison.py
   ```

2. 工作台与文档演练回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q \
     tests/unit/test_sales_comparison.py \
     tests/unit/test_inventory_threshold.py \
     tests/unit/test_workbench_api.py \
     tests/unit/test_workbench_evidence.py \
     tests/unit/test_workbench_memory.py \
     tests/unit/test_workbench_reconcile.py \
     tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py \
     tests/unit/test_workbench_trace.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_demo_docs_contract.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

4. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs` → `show_report` 与 `show_sales_comparison` → `_sales_comparison` → `_sales_record_from_run` → `_strict_sales_evidence` / `evidence_links` → 界面只读展示。
5. 关键函数与文件：
   - `_strict_sales_evidence`：固定快照、查询版本与严格销售契约校验。
   - `_sales_record_from_run`：报告状态、任务范围、唯一销售调用与唯一绑定证据核验。
   - `_sales_comparison`：同地区异日判断、后日减前日与整数分差额。
   - `show_sales_comparison`：显式选择、作用域指纹、结果与免责声明展示。
   - `_clear_sales_comparison_state`：在身份/线程/运行/证据状态清理时移除比较选择。
   - `tests/unit/test_sales_comparison.py`：种子、异常、隔离与 AppTest 验收。

## 3. 技术决策

- **复用现有契约，不新增后端字段**：直接使用 `sales_summary`、`SalesData`、`SNAPSHOT` 和 `evidence_links`，避免展示层与工具/报告契约漂移；代价是契约扩展时必须同步更新工作台校验和测试。
- **要求“恰一条成功调用 + 恰一条 SQL 证据”**：避免把多条销售证据中任意一条当作基准；失败或被拒绝的重复提议不参与，但多条成功调用或多条 SQL 证据按歧义拒绝。
- **不保存比较结果**：每次按当前已加载运行重算；作用域指纹包含身份、线程、当前运行与运行数据，数据变化即清除旧选择，避免显示陈旧差额。
- **显式空选择**：比较选择器不设默认基准，确保用户必须主动选历史记录，不自动替换当前运行或借用记忆。
- **历史标签冲突保护**：原 UI 仅显示运行 ID 前 8 位；当同线程前缀冲突时追加尾部标识，避免 AppTest/浏览器把选项映射到错误运行。
- 以上方案由 AI 提议并实现；方向、范围和红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略；使用可写缓存 `/tmp/uv-cache2`，未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked pytest -q tests/unit/test_sales_comparison.py` | 41 passed，0 failed，3.24s |
| 工作台/库存/演练/文档契约回归 | 见第 2 节命令 | 169 passed，0 failed，33.76s |
| 非 live 全量首次 | 见第 2 节命令 | 769 passed，40 skipped，1 failed，5 deselected，10 subtests passed，68.83s；失败为未改动的 CourseRAG 前端流式 AppTest 超时 |
| 失败用例隔离复跑 | `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0.89s |
| 非 live 全量复跑 | 同首次命令 | 770 passed，40 skipped，0 failed，5 deselected，10 subtests passed，44.39s |
| 语法编译 | `python3 -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_sales_comparison.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式累计扫描 | 本卡新增/修改行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 0 命中 |

说明：非 live 全量首轮失败用例与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。比较功能只做合成 AppTest，不代表真实模型、数据库或浏览器验收。

## 5. 问题与风险

- 比较仅基于固定种子/合成报告；真实 PostgreSQL 聚合、真实模型生成文本、真实浏览器渲染和 live 服务均未验证。
- 严格契约会拒绝额外字段或非严格整数；若未来扩展销售字段或查询版本，需先更新 `contracts.py` 与本卡校验、测试。
- 差额只表示同地区日销售汇总的后日减前日，不按 SKU，不能解释为趋势、库存变化或因果关系。
- 历史标签冲突保护只改善显示，不改变运行选择/恢复协议；真实生产 ID 仍以服务端为准。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后双 job、初审和固定 SHA 终审以 runner 与审查回执为准。

## 6. 后续接手

1. 先读 `_sales_record_from_run`、`_strict_sales_evidence`、`_sales_comparison`、`show_sales_comparison` 和 `tests/unit/test_sales_comparison.py`，复跑卡面专项。
2. 用 EA-048 种子独立核对华东 `¥1,450.00 → ¥600.00` 与华南 `¥300.00 → ¥480.00`，再构造异地区、同日、快照错误、缺证据和未完成反例。
3. 在真实浏览器中复核选择器初始空值、正反选方向、身份/线程/运行切换清理、定位保留与无重复提交；不要把合成 AppTest 结果写成真实服务验收。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 工作台销售只读比较、严格契约与异常原因、状态清理、冲突标签保护、41 项专项测试、169 项相关回归、非 live 全量复跑、扫描、`git diff --check` 与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现种子与异常、选择并验证真实浏览器/服务行为，再决定是否扩展销售契约或真实环境验收 | 本文件第 6 节 |
