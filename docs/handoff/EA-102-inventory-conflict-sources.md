# EA-102 库存/销售冲突只读溯源交接（离线合成）

- 任务卡：EA-102（依赖 EA-101F-inventory-comparison-ci-fixes）
- 分支：`sol/ea-102-inventory-conflict-sources`
- 基准核对：开工 `git rev-parse HEAD` = `f43b85142c1b93458a3f3f2a1e1ae0d124817f97`，与卡面 `base:` 一致；工作树干净；基准即 EA-101F 终审 PASS 快进合并后的 `main`。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T060334Z-EA-101F-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文与仓库内 EA-101/EA-101F 交接记录落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（冲突收集与只读溯源渲染）、扩展 `tests/unit/test_inventory_snapshot_comparison.py`、扩展 `tests/unit/test_demo_docs_contract.py`、更新 `docs/enterprise_agent_demo.md`、新增本交接。未改后端、权限、排序、选择、请求、销售比较、EA-101F 对照口径或既有提示；未加控件或状态写入；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成实现、测试、文档同步与静态检查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **同一次核验收集全部冲突**：`_inventory_comparison` 不再遇到首个冲突即返回；新增 `_conflict_field_groups` 对同一批已核实记录一次性收集销售与各白名单 SKU 的库存冲突。销售只比较 `order_count`（订单数）、`units`（件数）、`revenue_cents`（销售额）；库存逐 `INVENTORY_SKUS` 顺序比较 `on_hand`（在库）、`reserved`（预留）、`safety_stock`（安全库存），并保留 `snapshot`（固定快照）一致性检查，不能只比较可用量；在库与预留同增而可用量相等仍判为冲突。返回冲突时保留 `reason`（兼容既有断言）并新增 `sales`、`inventory` 分组信息，不返回 `rows`。
- **按字段同值归组列序号**：`_conflict_field_groups` 按字段把同值记录归为一组，组内、组间均按最小来源序号升序排列，不指定哪组正确；`_inventory_conflict_groups_text` 只输出“第 N 条”来源序号，不输出冲突数值、原文、内部标识或参数。
- **只读溯源渲染**：`show_inventory_comparison` 在冲突时保留原 `INVENTORY_COMPARISON_CONFLICT_WARNING` 与禁出表规则，随后以 `st.caption` 追加 `INVENTORY_CONFLICT_TRACE_TITLE` 与 `_inventory_conflict_lines(summary)`；不新增按钮、选择框、请求、`session_state` 写入或跨刷新缓存，不新增权限或后端变更。
- **严格边界不变**：仅通过原 `_completed_overview_comparison_record`（严格记录校验、唯一绑定、摘要、白名单 SKU）且同销售日期/区域的记录参与；跨范围、坏摘要、错绑、缺项、非白名单商品与当前不合格或窗口映射不可信（缺/重复 `run_id`）均不参与、不显示；沿用单份报告一次解析。
- **专项测试（扩展 `tests/unit/test_inventory_snapshot_comparison.py`）**：纯函数覆盖销售单独、库存单独（在库与预留同增而可用量相等）、两类并发、同值重复加第三份异值、跨范围与坏摘要/非白名单干扰、当前不合格或映射不可信不显示、冲突路径每同范围候选一次解析；AppTest 覆盖销售单独、库存单独、两类并发、同值重复分组、实际选项重排、切会话、窗口移出、受限角色、冲突解除恢复表格，并核只读（仅 GET）与不泄露运行/证据标识、问题文本。
- **文档契约**：`docs/enterprise_agent_demo.md` 新增“同快照跨商品库存冲突只读溯源（EA-102）”一节；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_conflict_sources`。EA-101 原契约与断言未改。

## 2. 入口和调用链

- 入口：`show_thread_runs` 中 `show_inventory_comparison(chosen, runs, role=role)`（仅 `role == "analyst"` 且已登录时调用）。
- 调用链：`show_inventory_comparison` → `_inventory_comparison` → `_completed_overview_comparison_record`（单份严格解析）→ `_conflict_field_groups` → 冲突时 `_inventory_conflict_lines` 逐行 `st.caption`；就绪时沿用原 `st.table` 渲染。
- 专项测试：`tests/unit/test_inventory_snapshot_comparison.py`；契约测试：`tests/unit/test_demo_docs_contract.py`。
- 输入为合成会话运行列表与报告字典，输出为 `status`/`reason`/`sales`/`inventory` 或只读渲染文本；不访问真实数据或外部服务。

## 3. 技术决策

- 冲突分组结构用 `{"field": 中文业务字段, "groups": [[来源序号...], ...]}`，仅含业务字段名与来源序号，避免把冲突值或内部标识带入渲染层；选择由 AI 按任务卡“不展示冲突数值、原文、标识或参数”作出。
- 保留 `snapshot` 作为库存一致性字段（标注“固定快照”）：严格校验已固定 `SNAPSHOT`，该字段实际不会分歧，但保留可防口径回归；选择由 AI 按“同快照”前提作出。
- 保留既有 `reason` 文案子串，避免破坏 EA-101/101F 回归断言；选择由 AI 按“保留 101F 与历史、销售回归”作出。

## 4. 运行与测试

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` 与卡面一致 |
| 语法编译 | 通过 | `python3 -m py_compile` 三个改动 Python 文件 |
| 累计 `git diff --check` | 退出 0 | 对基准累计 diff 检查 |
| 新增行敏感形状扫描 | 命中数 0 | 仅扫描本卡新增行，只报命中数 |
| 纯函数逻辑冒烟 | 通过 | 从 `ui.py` 提取新增纯函数，用合成记录验证分组与行文案 |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| 101F 与历史、销售回归 | 未执行 → 未核实 | 交同版 CI |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 未做真实浏览器、真实模型或外部服务验证。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_snapshot_comparison.py` 中新增的 `test_conflict_trace_*` 与 `test_apptest_conflict_trace_*` 用例。
2. 在已备环境运行专项、同版非 live 双 job 及销售比较/098F 至 101F/096F2 回归，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把库存单独用例的 `reserved` 改回与默认相同，观察只报“在库”而不报“预留”；把第三份异值改成同值，确认冲突解除并恢复对照表。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 冲突收集与只读溯源实现、专项/契约测试、演示文档与交接、语法/空白/敏感扫描与纯函数冒烟 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **同一次核验收集所有冲突**：`_inventory_comparison` 一次收集销售与各白名单 SKU 库存冲突并全部返回；销售比较订单数/件数/销售额，库存逐 SKU 比较在库/预留/安全库存（并保留固定快照一致性）。证据：`test_conflict_trace_*` 纯函数用例。
2. **按字段同值归组、不指定谁正确、不泄露**：同值归组按来源序号升序输出，只展示业务字段名与来源序号，不展示冲突值/原文/标识/参数，不推荐采购。证据：`_conflict_field_groups`、`_inventory_conflict_lines` 与对应断言。
3. **严格边界**：仅严格校验通过且同范围白名单记录参与；跨范围、坏摘要、非白名单、当前不合格或映射不可信不参与/不显示；单份解析复用。证据：`test_conflict_trace_excludes_*`、`test_conflict_trace_hidden_*`、`test_conflict_path_parses_each_same_scope_candidate_once`。
4. **AppTest 场景**：销售单独、库存单独（在库与预留同增而可用量相等）、两类并发、同值重复加第三份异值、跨范围与坏摘要干扰、实际选项重排、切会话、窗口移出、受限角色、冲突解除恢复表格，并核只读与解析次数。证据：`test_apptest_conflict_trace_*`。
5. **保留与同步**：未改 EA-101/101F 原对照与断言；新增 EA-102 演示契约与交接；保留 101F 与历史、销售回归。证据：`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`。
6. **硬约束与验收**：base 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感扫描命中数 0；专项、同版非 live 双 job、101F/历史/销售回归本地未实跑（未核实，skip 不计通过），CI 可见性待 runner 推送后确认；本地 pytest、真实浏览器、模型及服务未验证；未合并 main、未推送。
