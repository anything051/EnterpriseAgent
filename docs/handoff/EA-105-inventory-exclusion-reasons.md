# EA-105 已核验范围未通过记录逐条只读原因交接（离线合成）

- 任务卡：EA-105（依赖 EA-104-inventory-coverage-replay）
- 分支：`sol/ea-105-inventory-exclusion-reasons`
- 基准核对：开工 `git rev-parse HEAD` = `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`，与卡面 `base:` 一致；工作树开工干净。
- 父链（核对时）：`f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（EA-104）→ `53e6dd46cc7985922f94253b5aba8fb04a12ca48`（EA-103F）→ `4ba64f4e517537ecb08bce7368b3a7d57df58e0b`（EA-103）→ `b910c178a8ede6469d9f65cbd9f7a63103df1b6e`（EA-102）→ `f43b85142c1b93458a3f3f2a1e1ae0d124817f97`（EA-101F）。
- 协调信说明：任务卡引用的 `coordination/ea/messages/20270101T130515Z-EA-104-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内 EA-104/103F/097F 交接、测试与演示文档落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（核验范围未通过记录原因判定与展示）、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_inventory_coverage_replay.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`，并新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送；沙盒内 `.git` 只读，未在本地提交（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成原因判定、展示、测试、文档契约、交接与静态/轻量逻辑自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

1. **原因判定复用既有同次判定**（`ui.py`）：新增 `_inventory_scope_failure_reason(report, task)`，只读取既有字段、不额外解析证据（不调用 `evidence_links`/`_report_evidence_links`）：
   - 状态 `partial` 且 `_inventory_requery_notice(report, task, role="analyst")` 非空（即 EA-097F 严格条件确认该次库存恰有同组第 1、2 次 `inventory_timeout` 失败、非复用、无库存证据/章节、停止原因与重试计数一致）→ `该次库存连续超时`；
   - 其余 `partial` 报告（如单次超时、缺失工具为其他工具）→ `结果不完整`；
   - 状态 `completed` 且 `missing_tools` 为空但未通过原严格校验（如内容摘要不符）→ `完整报告依据未通过核验`；
   - 状态矛盾（`partial` 却带库存成功证据或库存章节、`completed` 却声明缺失工具）或状态不明/报告结构不合法 → 保守 `待核对`。
2. **逐条只读原因展示**（`ui.py`）：新增四个白名单短语常量 `INVENTORY_SCOPE_REASON_TIMEOUT/INCOMPLETE/UNVERIFIED/REVIEW`；`INVENTORY_SCOPE_RECORD_TEMPLATE` 改为 `{sku}（第 {position} 条：{reason}）`；`_inventory_comparison` 的 `scope["failed"]` 由 `(position, sku)` 扩展为 `(position, sku, reason)`，保留原计数（`total`/`trusted`/`missing`）、来源位置（本轮未筛选“会话记录”列表从 1 起）、冲突优先与禁出表规则。显示只用白名单短语、白名单 SKU 与实际列表序号，不回显问题、标识、原始错误、工具名、原始请求或无效数值。
3. **测试**（`tests/unit/test_inventory_snapshot_comparison.py`）：更新既有 EA-103 核验范围断言到新口径（含原因与位置），新增：
   - `test_inventory_scope_failure_reason_whitelist`：四种白名单短语及空/畸形/矛盾/其他工具缺失等边界；
   - `test_scope_coverage_failure_reasons_positions_and_parse_once`：同 SKU 多条不同原因、来源位置、解析次数（`evidence_links` 仅对 3 个已完成候选各调用 1 次）、不回显内部标识；
   - `test_apptest_scope_coverage_failure_reasons_and_readonly`：合成 AppTest 覆盖坏摘要、单次超时、矛盾证据、同 SKU 多条不同原因、来源位置、只读（全 GET、报告深快照、记忆与请求计数不变）；
   - `test_apptest_scope_coverage_failure_reasons_reorder_eviction_switch_roles`：覆盖重排位置更新、移出后记录与原因消失、单项可信（核验不足不出表）、冲突优先（不显示范围与原因）、切会话按新窗口重算、受限角色不显示。
4. **EA-104 四轮演练同步**（`tests/unit/test_inventory_coverage_replay.py`）：2/3 与 3/3 均断言旧 A100 缺项记录保留历史原因 `该次库存连续超时` 及实际列表位置。
5. **演示文档与契约**：`docs/enterprise_agent_demo.md` 新增“核验范围未通过记录逐条只读原因（EA-105）”章节（并在 EA-103 章节补一句指向），锁定白名单短语、复用 097F 判定、位置/重排/移出/单项可信/冲突/切会话/受限角色、只读、回归与局限；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_scope_failure_reasons` 锁定新口径与局限。
6. **未完成 / 待验证**：本地无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`，pytest 专项与回归交同版 CI 实跑。

## 2. 入口和调用链

- 入口：`show_inventory_comparison`（`ui.py`，仅 `role == "analyst"`）→ `_inventory_comparison(runs, current_run_id=...)` → `_inventory_scope_lines` → `_inventory_scope_details`。
- 原因判定：`_inventory_comparison` 对每个唯一绑定（`_report_matches_run`）但非可信完成记录（`_completed_overview_comparison_record` 为 `None`）的范围内概览调用 `_inventory_scope_failure_reason(row.get("report"), row.get("task"))`；内部复用 `_inventory_requery_notice`、`_has_inventory_evidence`、`_has_inventory_section_conflict`、`_valid_report_shape`，不新增证据解析。
- 输出：`scope["failed"] = [(position, sku, reason), ...]`；`_inventory_scope_details` 渲染为 `未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：A100（第 N 条：原因）…`。
- 专项测试入口：`tests/unit/test_inventory_snapshot_comparison.py::test_apptest_scope_coverage_failure_reasons_and_readonly`、`::test_apptest_scope_coverage_failure_reasons_reorder_eviction_switch_roles`、`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay`、`tests/unit/test_demo_docs_contract.py::test_demo_describes_inventory_scope_failure_reasons`。

## 3. 技术决策

- **复用 097F 判定而非复制条件**：直接调用 `_inventory_requery_notice(..., role="analyst")` 判断“该次库存连续超时”，保证与 EA-097F 口径一致且不新增证据解析；代价是该函数会格式化一个未使用的提示字符串（纯函数、无副作用），由 AI 依据任务卡“复用既有同次判定”决定。
- **状态矛盾保守归类**：`partial` 却带库存成功证据/库存章节、`completed` 却声明缺失工具、结构不合法或状态未知统一标 `待核对`，不猜故障、不建议自动重试、不把历史失败说成当前缺货或服务状态；由 AI 依据任务卡“状态矛盾或不明保守提示待核对”决定。
- **`scope["failed"]` 扩展为三元组**：在既有结构上追加原因，保持排序按位置唯一确定；同步更新 EA-103 断言，未改分母、冲突优先、禁出表或后端；由 AI 依据任务卡“仅在已有核验范围区域补逐条只读原因”决定。
- 以上工程决定由 AI 提议，无新增外部服务、费用或破坏性操作。

## 4. 运行与测试

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` = `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`，与卡面一致；工作树开工干净 |
| Python 语法检查 | 通过 | `python3 -m py_compile`（`PYTHONPYCACHEPREFIX=/tmp/...`）检查 `ui.py`、`test_inventory_snapshot_comparison.py`、`test_inventory_coverage_replay.py`、`test_demo_docs_contract.py`，退出 0 |
| `git diff --check` | 通过 | 退出 0，无空白错误 |
| 新增行敏感形状扫描 | 0 命中 | 对 `git diff` 新增行扫描（`sk-` 后 16+、`gh[pors]_`、`AKIA`、私钥头、`xox` 令牌），只报命中数 |
| 轻量逻辑自检 | 通过 | 以临时脚本 stub `streamlit` 及缺失第三方模块后导入真实 `ui.py`，断言四种原因分类、`_inventory_comparison` 位置/原因、解析次数（3）、单项可信、冲突优先与文本渲染；非 pytest、非正式测试环境 |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| EA-103F/097F/104 与演示契约回归 | 未执行 → 未核实 | 交同版 CI；skip 不计通过 |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态/轻量逻辑检查 |

## 5. 问题与风险

- 本地无预置环境，pytest 专项与回归均未本地实跑，不声明本地通过；CI 可见性待 runner 推送后确认，若 CI 暴露真实链路缺陷将保留失败输出与状态证据反馈、不放宽断言。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 轻量逻辑自检使用 stub 模块，仅验证纯判定/渲染逻辑，不等价于 AppTest 或真实依赖集成；AppTest 与文档契约须由 CI 实跑确认。
- 原因是对历史记录的只读分类，不推断故障、不建议自动重试，也不代表当前缺货或服务状态。
- 未做真实浏览器、真实模型、真实库存服务或外部服务验证；未运行公开集或 holdout。
- 沙盒禁止写入 `.git`，本卡未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节与 `ui.py` 中 `_inventory_scope_failure_reason`、`_inventory_comparison` 的 `failed_records` 段，再对照 `tests/unit/test_inventory_snapshot_comparison.py` 新增的纯函数与两个 AppTest 用例及 `tests/unit/test_inventory_coverage_replay.py` 的 2/3、3/3 断言。
2. 在已备环境运行专项、EA-103F/097F/104 与演示契约回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把 A100 缺项报告的两次 `inventory_timeout` 改为一次，观察原因从“该次库存连续超时”变为“结果不完整”；把已完成报告的内容摘要改坏，观察原因变为“完整报告依据未通过核验”；在缺项报告补入库存章节，观察原因变为“待核对”。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡新增逐条只读原因判定与展示、更新与新增测试、同步 EA-104 演练断言、演示文档与契约、交接记录，并完成语法、空白、敏感形状扫描与轻量逻辑自检 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_inventory_coverage_replay.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：`ui.py` 新增 `_inventory_scope_failure_reason` 与四个白名单原因常量，`_inventory_comparison` 的 `scope["failed"]` 扩展为 `(position, sku, reason)`，记录模板改为 `{sku}（第 {position} 条：{reason}）`；更新 `tests/unit/test_inventory_snapshot_comparison.py` 既有 EA-103 断言并新增原因白名单、位置/解析次数、只读、重排移出/单项可信/冲突/切会话/受限角色测试；`tests/unit/test_inventory_coverage_replay.py` 在 2/3 与 3/3 断言旧 A100 历史原因；`docs/enterprise_agent_demo.md` 新增 EA-105 章节；`tests/unit/test_demo_docs_contract.py` 新增文档契约；新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档。
- **证据（测试输出与关键数字）**：基准 `f8ec6c42681caf96bb17e95f4f857056ea9cec1d` 一致；`py_compile` 退出 0；`git diff --check` 退出 0；新增行敏感形状扫描命中数 0；轻量逻辑自检 `LOGIC_CHECK_OK` / `LOGIC_CHECK_EXTENDED_OK`（四种原因、位置、解析次数 3、单项可信、冲突优先、文本渲染）；本地 pytest、同版非 live 双 job、真实浏览器/模型/服务未验证（未核实，交同版 CI，skip 不计通过）。
- **候选完整 SHA / 父链 / diff 清单**：候选完整 SHA 由 runner 自动暂存提交产生（未核实）；父提交 `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（EA-104），其父链见文首；diff 清单：`docs/enterprise_agent_demo.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`、`tests/unit/test_inventory_coverage_replay.py`、`tests/unit/test_inventory_snapshot_comparison.py`，加新增交接 `docs/handoff/EA-105-inventory-exclusion-reasons.md`。
- **风险与未核实项**：本地 pytest 未执行（无预置环境，未建/未装/未同步、未裸 `uv run`）；CI 可见性待 runner 推送后确认；协调信不在工作树内；轻量逻辑自检使用 stub，不等价于 AppTest/真实依赖；未做真实浏览器、模型或外部服务验证；沙盒禁止写 `.git`，未本地提交，候选完整 SHA 未核实。
