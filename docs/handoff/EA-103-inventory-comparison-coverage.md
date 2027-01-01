# EA-103 库存对照核验范围说明交接（离线合成）

- 任务卡：EA-103（依赖 EA-102-inventory-conflict-sources）
- 分支：`sol/ea-103-inventory-comparison-coverage`
- 基准核对：开工 `git rev-parse HEAD` = `b910c178a8ede6469d9f65cbd9f7a63103df1b6e`，与卡面 `base:` 一致；工作树干净。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T080321Z-EA-102-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文与仓库内 EA-101/101F/102 交接记录落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（库存对照核验范围说明）、扩展 `tests/unit/test_inventory_snapshot_comparison.py`、扩展 `tests/unit/test_demo_docs_contract.py`、更新 `docs/enterprise_agent_demo.md`、新增本交接。未改后端、权限、排序、选择、请求、销售比较、EA-101F 对照口径、EA-102 冲突溯源或既有提示；未加控件或状态写入；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成实现、测试、文档同步与静态检查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **核验范围说明（仅分析员库存对照区域）**：`_inventory_comparison` 在完成原冲突检查（冲突优先，不返回 scope）后，基于同一次遍历与单次解析结果统计当前已加载窗口内的核验范围：分母为与当前同日同区、任务范围白名单完整且唯一绑定（`report` 为字典且 `report.task_id == run_id`）的已生成业务概览，按 SKU 去重；分子为其中至少有一条通过原严格校验记录的商品数（`trusted`）。同 SKU 有好坏两份仍只计一个商品，有可信记录即计入；未通过记录按“商品 + 本轮未筛选列表位置”单列，缺失商品为范围内无任何可信记录的商品。`scope` 仅在范围内商品数 >= 2 时给出；冲突分支不返回 `scope`。
- **只读渲染**：`show_inventory_comparison` 在就绪状态原有表格与边界说明之后追加 `INVENTORY_SCOPE_COVERAGE_TEMPLATE` 与 `INVENTORY_SCOPE_BOUNDARY_CAPTION` 两条 `st.caption`；仅一项可信（且范围内 >= 2）时不出表、不加标题，只以 `INVENTORY_SCOPE_INSUFFICIENT_TEMPLATE` 说明核验不足并同样列出缺项与未通过记录位置。冲突路径保持原警告 + 冲突溯源，不追加范围说明。仅输出业务商品名、来源序号与计数，不输出问题文本、运行/证据标识、原始参数或无效证据数值。
- **严格边界不变**：未查商品（非 overview 任务、未生成报告）、错绑记录（`task_id` 不一致）、窗口外、跨范围（不同日期/区域）、非白名单商品均不计入分母；当前不合格或窗口来源映射不可信（缺/重复 `run_id`）仍按原逻辑不展示。沿用单份报告一次解析（当前记录复用首次解析结果，其余同范围候选每份一次），不重复解析、不缓存、不新增请求、写入、控件或权限。
- **专项测试（扩展 `tests/unit/test_inventory_snapshot_comparison.py`）**：纯函数覆盖 A100 部分报告缺项时 2/3、后续 A100 成功变 3/3 且旧缺项记录未被改写、坏摘要、同 SKU 好坏两份（3/3 且仍列未通过记录、不判整种缺失）、单项可信核验不足、仅一种范围内商品不追加说明、错绑/跨范围/非概览/未生成不计入分母、冲突优先无 `scope`、每同范围候选一次解析。AppTest 覆盖 2/3 -> 3/3 窗口变化、旧记录不变、核验不足不出表、重复、冲突、移出、切会话、受限身份、只读（仅 GET）与可见文本不泄露标识/问题/参数。
- **文档契约**：`docs/enterprise_agent_demo.md` 新增“同快照跨商品库存核验范围说明（EA-103）”一节；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_scope_coverage`。EA-101/101F/102 原契约与断言未改。

## 2. 入口和调用链

- 入口：`show_thread_runs` 中 `show_inventory_comparison(chosen, runs, role=role)`（仅 `role == "analyst"` 且已登录时调用）。
- 调用链：`show_inventory_comparison` → `_inventory_comparison` → `_completed_overview_comparison_record`（单份严格解析，当前记录复用）→ 冲突分支（EA-102）或 `_inventory_scope_lines`（EA-103）→ `st.caption`；就绪时沿用原 `st.table`。
- 专项测试：`tests/unit/test_inventory_snapshot_comparison.py`；契约测试：`tests/unit/test_demo_docs_contract.py`。
- 输入为合成会话运行列表与报告字典，输出为 `status`/`reason`/`scope` 或只读渲染文本；不访问真实数据或外部服务。

## 3. 技术决策

- 分母只统计“报告字典存在且 `task_id == run_id`”的同范围概览，未生成报告与错绑记录直接排除；有绑定但未通过严格校验的记录计入分母并列为未通过记录。选择由 AI 按任务卡“已生成概览、唯一绑定、错绑记录不算入”作出。
- 同 SKU 商品级缺失只在无任何可信记录时成立，未通过记录按记录逐条列出商品与位置；选择由 AI 按任务卡“同 SKU 有好坏两份仍只计一个商品，不能说整种商品缺失”作出。
- 冲突优先：`scope` 在冲突判断之后计算，冲突时不追加范围说明；选择由 AI 按任务卡“102 冲突优先、不改既有禁出表规则”作出。
- 说明文案只用业务商品名、来源序号与计数；不展示状态原因、缺失工具名、证据值或标识；选择由 AI 按任务卡“不披露问题、标识、原始参数或无效证据数值”作出。

## 4. 运行与测试

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` 与卡面一致 |
| 语法编译 | 通过 | `python3 -m py_compile` 三个改动 Python 文件 |
| 累计 `git diff --check` | 退出 0 | 对基准累计 diff 检查 |
| 新增行敏感形状扫描 | 命中数 0 | 仅扫描本卡新增行，只报命中数 |
| 纯函数逻辑冒烟 | 通过 | 从 `ui.py` 提取新增纯函数与模板，用合成记录验证 2/3、3/3、缺项与未通过记录文案及冲突优先 |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| EA-101F/102 与历史、销售回归 | 未执行 → 未核实 | 交同版 CI |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 分母口径按“同范围且报告绑定到运行的已生成概览”实现；若审查方对“错绑记录”范围另有更宽定义（例如证据内部错绑也不计入分母），需在 CI 结果与初审中确认后调整。
- 未做真实浏览器、真实模型或外部服务验证。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_snapshot_comparison.py` 末尾新增的 `test_scope_coverage_*` 与 `test_apptest_scope_coverage_*` 用例。
2. 在已备环境运行专项、同版非 live 双 job 及 EA-101F/102、098F 至 100、096F2 与销售比较回归，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把 A100 的部分报告改回 completed 并补齐库存证据，观察范围说明从 2/3 变为 3/3；把 A100 的坏摘要改回合法摘要，观察“未通过核验的记录”一行消失。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 核验范围统计与只读渲染、专项/契约测试、演示文档与交接、语法/空白/敏感扫描与纯函数冒烟 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **分母限定与按 SKU 去重**：分母仅计同窗口、同当前日/区、任务范围白名单完整且唯一绑定的已生成概览，按 SKU 去重；未查商品、错绑、窗口外、跨范围不计入。证据：`test_scope_coverage_excludes_wrong_binding_cross_scope_and_unqueried`。
2. **可信数与总数、缺项与未通过记录位置、未纳入不等于零库存**：区分可信商品数与范围内商品总数，列缺少可信报告的商品与未通过记录的商品+未筛选列表位置，并明确未纳入不等于零库存；同 SKU 好坏两份只计一个商品、不判整种缺失。证据：`test_scope_coverage_two_of_three_then_later_success_keeps_old_failure`、`test_scope_coverage_bad_digest_duplicates_and_single_trusted`、`test_apptest_scope_coverage_*`。
3. **单项可信不出表、冲突优先**：仅一项可信不出表并只说明核验不足；冲突时不输出表格也不追加范围说明，不把冲突计作已确认结果，不改既有禁出表规则。证据：`test_scope_coverage_bad_digest_duplicates_and_single_trusted`、`test_scope_coverage_conflict_takes_priority_over_scope_notice`、`test_apptest_scope_coverage_insufficient_duplicates_conflict_eviction_viewer`。
4. **不泄露、不放宽、不重复解析、不缓存/加请求/写入/控件/权限**：仅输出业务商品名、位置与计数；严格校验沿用原函数且每候选一次解析；无新增请求、写入、控件或权限。证据：`test_scope_coverage_parses_each_candidate_once`、`test_apptest_scope_coverage_*` 的只读 GET 与隐藏文本断言。
5. **AppTest 场景**：2/3 -> 3/3 且旧缺项未被改写、坏摘要、单项可信、重复、错绑/跨范围、冲突、移出、切会话、受限身份，核对选项、只读与解析次数。证据：`test_apptest_scope_coverage_two_of_three_then_later_success`、`test_apptest_scope_coverage_insufficient_duplicates_conflict_eviction_viewer`。
6. **保留与同步**：未改 EA-101/101F/102 原对照、冲突溯源与断言；新增 EA-103 演示契约与交接；保留 101F 与历史、销售回归。证据：`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`。
7. **硬约束与验收**：base 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感扫描命中数 0；专项、同版非 live 双 job、101F/102/历史/销售回归本地未实跑（未核实，skip 不计通过），CI 可见性待 runner 推送后确认；本地 pytest、真实浏览器、模型及服务未验证；未合并 main、未推送。
