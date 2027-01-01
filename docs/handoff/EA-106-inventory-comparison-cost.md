# EA-106 库存对照满窗开销交接（离线合成）

- 任务卡：EA-106（依赖 EA-105F2-inventory-exclusion-reason-fixes2）
- 分支：`sol/ea-106-inventory-comparison-cost`
- 基准核对：开工 `git rev-parse HEAD` = `3928a00cd74f4659b376c0280216f88d7a34bf64`，与卡面 `base:` 一致；工作树开工干净。
- 父链（核对时）：`3928a00cd74f4659b376c0280216f88d7a34bf64`（main，EA-105F2 合并后）→ `ffbdd2c5033f67f41bb7d858ef7ad2338139c576`（EA-105F 候选）→ `a9da1e2821302a49366d8b242fe24486e07bb511`（EA-105）→ `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（main，EA-104）。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T170408Z-EA-105F2-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内 EA-105F2/104/099 交接、测试和实现落实。
- 范围：仅新增 `tests/unit/test_inventory_comparison_cost.py` 与新增本交接。未改业务代码、CI、依赖、缓存、后端、请求、控件、权限或文档契约；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送、未本地提交（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成离线合成测试、直接函数实测、静态自查与交接；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

### 1.1 固定窗口与预列分组

测试文件在 `GROUP_SPECS` 中预列每组构成、可信 SKU、可信位置、失败位置与原因、冲突预期、`evidence_links` 预期调用次数、解析/零解析位置与异范围位置；`test_group_specs_predeclare_composition_and_expectations` 核对窗口条数、位置集合划分与解析次数总和。

| 分组 | 窗口 | 构成 | 可信 SKU（位置） | 失败位置与原因 | 冲突预期 | 状态 | `evidence_links` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `window4_ea104_final` | 4 | 第1条 B200 可信（当前）；第2条 C300 可信；第3条 A100 严格双超时部分报告；第4条 A100 可信（恢复后） | A100(4)、B200(1)、C300(2) | 第3条 A100：该次库存连续超时 | 无 | ready | 3 |
| `window4_trusted_duplicate` | 4 | 第1条 B200 可信（当前）；第2条 C300 可信；第3条 A100 可信；第4条 A100 可信重复快照 | A100(3、4)、B200(1)、C300(2) | 无 | 无 | ready | 4 |
| `window25_trusted_duplicate` | 25 | 第1条 B200 可信（当前）；第2条 C300 可信；第3-25条 23 条 A100 可信重复快照 | A100(3-25)、B200(1)、C300(2) | 无 | 无 | ready | 25 |
| `window25_mixed_failures` | 25 | 第1条 B200 可信（当前）；第2条 C300 可信；第3条 A100 严格双超时；第4条 A100 坏摘要；第5条 A100 内层异常（`source_type` 列表）；第6条 A100 内层异常（审计 `tool` 字典）；第7-8条 华东异范围 A100/B200；第9-25条 17 条 A100 可信重复快照 | A100(9-25)、B200(1)、C300(2) | 第3条 A100：该次库存连续超时；第4条 A100：完整报告依据未通过核验；第5、6条 A100：待核对 | 无 | ready | 20 |
| `window25_conflict_priority` | 25 | 第1条 B200 可信（当前）；第2条 C300 可信；第3条 A100 可信（在库 18）；第4条 A100 可信冲突快照（在库 19）；第5条 A100 严格双超时；第6条 华东异范围 C300；第7-25条 19 条 A100 可信重复快照（在库 18） | A100(3、7-25)、B200(1)、C300(2) | 第5条若按范围提示本应为“该次库存连续超时”，但被冲突优先覆盖 | 仅库存冲突：A100 字段“在库”，分组为 `[3、7-25]` 与 `[4]`；销售冲突为空 | conflict | 23 |
| `window25_insufficient_single_trusted` | 25 | 第1条 B200 可信（当前）；第2条 A100 严格双超时；第3条 A100 坏摘要；第4条 A100 内层异常（`source_type` 列表）；第5条 A100 内层异常（审计 `tool` 字典）；第6条 华东异范围 A100；第7-25条 19 条 A100 严格双超时 | B200(1) | 第2条及第7-25条 A100：该次库存连续超时；第3条 A100：完整报告依据未通过核验；第4、5条 A100：待核对 | 无 | insufficient | 2 |

### 1.2 计数与结果核验

- 独立计数：`test_evidence_links_counted_once_per_candidate_and_out_of_scope_zero` 用包装器替换 `workbench_ui.evidence_links`，按证据列表对象身份记录调用位置；断言每组总调用数等于预列值、被解析候选恰各 1 次（至多一次）、异范围候选与提前淘汰的部分报告候选 0 次。
- 结果与范围行：实际调用 `_inventory_comparison`；ready 组调用 `_inventory_scope_lines(summary)`，insufficient 组调用 `_inventory_scope_lines(summary, insufficient=True)`，conflict 组按界面路径不调用且另断言两种调用均返回空列表。逐组核对状态、可信 SKU、位置、失败原因、缺失商品与冲突分组。
- 入参不变：每组调用前后对输入窗口做深拷贝比较，断言 `runs == snapshot`；结果与范围行序列化后不包含运行标识、证据标识、问题文本、错误码、内部工具名或摘要值。
- 刷新即时失效：`test_refresh_replaces_same_id_bad_evidence_immediately` 在同一窗口对象中把第3条 A100 的库存证据替换为同一 `evidence_id` 但错误摘要的报告，下一次调用立即降为可信 2/3、缺失 A100、第3条“完整报告依据未通过核验”；恢复为完整可信报告后立即回到可信 3/3、无缺失无失败，确认无跨刷新缓存。

### 1.3 计时协议与可读汇总

- 分离计数与计时：计数阶段只断言调用次数；计时阶段不包装 `evidence_links`。
- 预建输入与预热：每组先构建一次输入并深拷贝留底，预热 3 次不计入样本，再独立计时 30 次；每次计时块包含 `_inventory_comparison` 及该组适用的 `_inventory_scope_lines`。
- 时钟与单位：`time.perf_counter_ns`（单调高精度纳秒时钟），换算为毫秒（ms），保留 3 位小数。
- 统计定义：中位数 `statistics.median`；P95 为 nearest-rank（`sorted[ceil(0.95*n)-1]`，与 EA-090 定义一致）；同时报告 min/max、样本量 n、预热次数与环境。
- 可读日志：`test_timing_uses_30_independent_samples_and_emits_readable_summary` 通过 `warnings.warn` 输出单行脱敏 JSON 汇总；pytest 默认 `-ra` 在成功时显示 warnings summary，同版 CI 日志可直接读取。
- 不设机器耗时硬门槛：仅断言 n=30、数值非负与 `min <= median <= p95 <= max`，不设绝对耗时阈值，也不据此外推浏览器、网络或生产性能。

### 1.4 未完成 / 待验证

- 工作树无预置 `.venv`，系统 `python3` 为 3.13.13，未安装 `pytest`、`streamlit`、`fastapi`、`bm25s`、`psycopg`、`redis` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。
- 因此本地未执行 pytest 命令；专项与 105F2/104/099 及文档回归、同版非 live 双 job 均未在本地实跑，交同版 CI（skip 不计通过）。
- 本地通过直接加载测试模块并调用同一测试函数完成实测（见第 4 节），仅对导入链上未参与被测函数执行的第三方模块使用空桩。

## 2. 入口和调用链

- 测试入口：`tests/unit/test_inventory_comparison_cost.py`。
- 被测入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_inventory_comparison(runs, current_run_id=...)` 与 `_inventory_scope_lines(summary, insufficient=...)`。
- 调用链：`_inventory_comparison` → 逐候选 `_completed_overview_comparison_record`（绑定、形状、状态与证据结构先行检查）→ `_strict_completed_overview_record` → `_report_evidence_links` → `evidence_links`（每份进入解析的候选一次）→ 销售/库存严格核验；未通过者再经 `_inventory_scope_failure_reason` 分类；结果交 `_inventory_scope_lines` 渲染范围说明。
- 计数边界：当前可信记录、其他可信重复记录与坏摘要完整报告各进入 `evidence_links` 一次；严格双超时与内层异常部分报告在解析前被淘汰；异范围候选在 `_overview_task_scope` 比较阶段提前跳过，均不触发 `evidence_links`。

## 3. 技术决策（AI 提议）

| 决策 | 采用方案 | 替代方案 | 依据与局限 |
| --- | --- | --- | --- |
| 测量范围 | 计时块包含 `_inventory_comparison` 与适用范围行 | 只测比较函数 | 贴近界面每次刷新实际计算；不含 Streamlit 渲染、网络、浏览器与生产负载 |
| 计数方式 | 包装真实 `evidence_links` 并按证据列表身份归位 | 只比较总数 | 可同时验证“每候选至多一次”和“提前排除者零次”；包装仅存在于计数阶段 |
| 统计口径 | 中位数 + nearest-rank P95，单位 ms | 插值分位数 | 与仓库 EA-090 既有定义一致；n=30 时 P95 取第 29 个排序样本，避免小样本插值歧义 |
| 汇总可见性 | 测试成功路径 `warnings.warn` 单行脱敏 JSON | 写归档文件 / 仅失败时 stdout | 不改 CI 与文档契约，pytest 默认输出即可在同版日志读取；警告会出现在 warnings summary 中 |
| 本地实测方式 | 直接加载测试模块调用同一函数，空桩未使用第三方导入 | 建 venv / 安装依赖 / 裸 `uv run` | 遵守不建不装不同步约束；空桩只覆盖未执行的导入链，被测函数为真实代码；与 CI 3.11 环境不同，数字不可跨环境直接比较 |

## 4. 运行与测试

### 4.1 本地实际执行

环境：macOS（Darwin，arm64），系统 CPython 3.13.13；无 `.venv`；`pytest` 缺失，`streamlit`/`fastapi`/`bm25s`/`psycopg`/`redis` 缺失；`pydantic`/`dotenv`/`httpx` 已装。按卡面约束未安装任何包。

实际命令与结果：

1. 直接加载测试模块并依次调用四个测试函数（导入链仅对 `streamlit`、`bm25s`、`psycopg`、`redis`、`fastapi` 置空桩）：`all_direct_tests=passed warnings= 1`（退出 0）。
2. 逐组计数与结果核验：`window4_ea104_final` 3 次、`window4_trusted_duplicate` 4 次、`window25_trusted_duplicate` 25 次、`window25_mixed_failures` 20 次、`window25_conflict_priority` 23 次、`window25_insufficient_single_trusted` 2 次；所有被解析候选均恰 1 次，异范围与提前淘汰候选 0 次。
3. 刷新替换同 ID 坏证据：`refresh_invalidation=ok`。
4. `python3 -m py_compile tests/unit/test_inventory_comparison_cost.py`：退出 0。
5. `git diff --check`：退出 0；新文件尾随空白扫描 0 命中。
6. 新增行常见敏感形状扫描（私钥头、云密钥前缀、`password=`/`secret=`/`token=`/`Bearer ` 等赋值或凭据形状）：命中数 0（只报命中数；提交父链 SHA 为任务要求的提交标识，不计入凭据形状）。
7. 本地 `pytest`、105F2/104/099 及文档回归、同版非 live 双 job：**未执行（未核实）**，交同版 CI，skip 不计通过。

### 4.2 本地实测耗时汇总（仅离线合成微基准）

来源：上述直接调用 `_measure_all_groups()` 的实际运行结果；协议 `ea-106-inventory-comparison-cost-v1`；时钟 `time.perf_counter_ns`；单位 ms；预热 3 次；每组 n=30；中位数 `statistics.median`；P95 为 nearest-rank `sorted[ceil(0.95*30)-1]`（第 29 个排序样本）。

| 分组 | 状态 | 可信/总数 | 失败数 | `evidence_links` | n | 中位数 ms | P95 ms | min ms | max ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `window4_ea104_final` | ready | 3/3 | 1 | 3 | 30 | 0.069 | 0.074 | 0.067 | 0.077 |
| `window4_trusted_duplicate` | ready | 3/3 | 0 | 4 | 30 | 0.071 | 0.074 | 0.069 | 0.074 |
| `window25_trusted_duplicate` | ready | 3/3 | 0 | 25 | 30 | 0.419 | 0.441 | 0.414 | 0.442 |
| `window25_mixed_failures` | ready | 3/3 | 4 | 20 | 30 | 0.369 | 0.419 | 0.359 | 0.422 |
| `window25_conflict_priority` | conflict | 3/3 | 0 | 23 | 30 | 0.401 | 0.426 | 0.394 | 0.435 |
| `window25_insufficient_single_trusted` | insufficient | 1/2 | 23 | 2 | 30 | 0.209 | 0.246 | 0.204 | 0.258 |

同版可读日志示例（测试成功时由 `warnings.warn` 输出，键排序后为单行 JSON）：

```text
EA-106 inventory comparison cost summary: {"clock": "time.perf_counter_ns", "environment": {"implementation": "CPython", "machine": "arm64", "platform": "Darwin", "python": "3.13.13"}, "groups": [{"evidence_links": 3, "failed_count": 1, "group": "window4_ea104_final", "max_ms": 0.077, "median_ms": 0.069, "min_ms": 0.067, "n": 30, "p95_ms": 0.074, "status": "ready", "total": 3, "trusted": 3, "window": 4}, {"evidence_links": 4, "failed_count": 0, "group": "window4_trusted_duplicate", "max_ms": 0.074, "median_ms": 0.071, "min_ms": 0.069, "n": 30, "p95_ms": 0.074, "status": "ready", "total": 3, "trusted": 3, "window": 4}, {"evidence_links": 25, "failed_count": 0, "group": "window25_trusted_duplicate", "max_ms": 0.442, "median_ms": 0.419, "min_ms": 0.414, "n": 30, "p95_ms": 0.441, "status": "ready", "total": 3, "trusted": 3, "window": 25}, {"evidence_links": 20, "failed_count": 4, "group": "window25_mixed_failures", "max_ms": 0.422, "median_ms": 0.369, "min_ms": 0.359, "n": 30, "p95_ms": 0.419, "status": "ready", "total": 3, "trusted": 3, "window": 25}, {"evidence_links": 23, "failed_count": 0, "group": "window25_conflict_priority", "max_ms": 0.435, "median_ms": 0.401, "min_ms": 0.394, "n": 30, "p95_ms": 0.426, "status": "conflict", "total": 3, "trusted": 3, "window": 25}, {"evidence_links": 2, "failed_count": 23, "group": "window25_insufficient_single_trusted", "max_ms": 0.258, "median_ms": 0.209, "min_ms": 0.204, "n": 30, "p95_ms": 0.246, "status": "insufficient", "total": 2, "trusted": 1, "window": 25}], "p50_definition": "statistics.median over independent samples", "p95_definition": "nearest-rank sorted[ceil(0.95*n)-1] over independent samples", "protocol": "ea-106-inventory-comparison-cost-v1", "samples_per_group": 30, "unit": "ms", "warmup": 3}
```

上述数字为本机合成输入微基准，环境为 Python 3.13.13/macOS arm64 且导入链有空桩；同版 CI（Python 3.11/Linux）会重新测量并输出自己的汇总，二者不可直接比较，也不代表真实浏览器、网络、库存服务或生产性能。

## 5. 问题与风险

- 本地无预置环境，pytest 专项、105F2/104/099 及文档回归、同版非 live 双 job 均未本地实跑；CI 可见性待 runner 推送后确认，不声明本地通过。
- 本地实测使用空桩处理未参与被测函数的第三方导入，虽执行的是真实 `_inventory_comparison`/`_inventory_scope_lines` 代码，但不等价于完整依赖环境下的 pytest 运行。
- 计时只覆盖离线合成窗口上的纯函数计算，不含 Streamlit 渲染、HTTP/数据库/库存服务、模型调用或浏览器开销；不设机器耗时硬门槛，不外推性能目标。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 沙盒未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节表格与 `tests/unit/test_inventory_comparison_cost.py` 的 `GROUP_SPECS`、`_count_group`、`_time_group`，再对照 `ui.py` 的 `_inventory_comparison` 与 `_inventory_scope_lines`。
2. 在已备环境运行本专项、EA-105F2/104/099 与文档契约回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过；查看 pytest warnings summary 中的同版 JSON 汇总。
3. 适合用户亲自做的小改动：把 `window25_mixed_failures` 第4条改回可信快照，观察 `evidence_links` 从 20 变 21、失败原因减少；把第7条异范围改回华南，观察 `evidence_links` 与可信位置变化；在冲突组把第4条在库改回 18，观察状态从 conflict 回到 ready 且范围行重新出现。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡新增离线合成成本测试（6 组预列、计数、入参不变、刷新失效、30 次独立计时与成功可见汇总）、本地直接函数实测、语法/空白/敏感形状自查、本交接 | 本文件、`tests/unit/test_inventory_comparison_cost.py`、本地命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 双 job 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：新增 `tests/unit/test_inventory_comparison_cost.py`，预列 4 条（EA-104 终态）与 25 条窗口共 6 组（EA-104 终态、可信重复快照、混合失败、满窗冲突优先、单可信不足），覆盖严格双超时、坏摘要、内层异常、异范围；实际调用 `_inventory_comparison` 与适用 `_inventory_scope_lines`，独立计数 `evidence_links` 并断言每候选至多一次、提前排除者零次，核对入参不变与同 ID 坏证据刷新即时失效；计时分离、预建输入、预热 3 次、每组 30 次独立样本、`time.perf_counter_ns` 毫秒、中位数与 nearest-rank P95，经 `warnings.warn` 输出脱敏单行 JSON 汇总。新增本交接。未改业务、CI、依赖、缓存或文档契约。
- **证据（测试输出与关键数字）**：基准 `3928a00cd74f4659b376c0280216f88d7a34bf64` 一致；本地直接调用测试函数 `all_direct_tests=passed warnings= 1`；各组 `evidence_links` 实测 3/4/25/20/23/2，与预列一致且每候选恰一次、异范围零次；刷新替换同 ID 坏证据即时失效通过；`py_compile` 退出 0；`git diff --check` 退出 0；新文件尾随空白 0；新增行敏感形状扫描命中数 0；本地实测耗时见第 4.2 节（如 `window25_trusted_duplicate` 中位数 0.419 ms、P95 0.441 ms，`window25_mixed_failures` 中位数 0.369 ms、P95 0.419 ms；环境 macOS arm64 / CPython 3.13.13，n=30）。本地 pytest、105F2/104/099 及文档回归、同版非 live 双 job、真实浏览器、模型与服务均未验证（未核实，交同版 CI，skip 不计通过）。
- **候选完整 SHA / 父链 / 累计 diff 清单**：候选完整 SHA 由 runner 自动暂存提交产生（未核实）；父提交 `3928a00cd74f4659b376c0280216f88d7a34bf64`（main，EA-105F2 合并后），父链见文首；对 main `3928a00cd74f4659b376c0280216f88d7a34bf64` 累计 diff 清单：`docs/handoff/EA-106-inventory-comparison-cost.md`、`tests/unit/test_inventory_comparison_cost.py`。
- **风险与未核实项**：本地无预置环境，未执行 pytest 与任何回归/双 job，不声明本地通过；本地实测经空桩处理未使用导入，仅代表合成窗口上的真实函数计算，不外推浏览器、网络或生产性能；协调信不在工作树内；沙盒未本地提交，候选完整 SHA 未核实。
