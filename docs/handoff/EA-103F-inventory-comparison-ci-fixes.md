# EA-103F 库存对照核验范围 CI 退修交接（离线合成）

- 任务卡：EA-103F（依赖 EA-103-inventory-comparison-coverage）
- 分支：`sol/ea-103f-inventory-comparison-ci-fixes`
- 基准核对：开工 `git rev-parse HEAD` = `4ba64f4e517537ecb08bce7368b3a7d57df58e0b`，与卡面 `base:` 一致；工作树干净。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T100204Z-EA-103-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文与仓库内 EA-103 交接、测试与演示文档落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（未通过记录文案）、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`，新增本交接。未改后端、分母逻辑、请求/写入/控件/权限、验收口径或冲突优先；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成实现、测试与文档同步、静态检查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现（逐项对退修三条）

1. **AppTest 隔离与请求断言**：将冲突优先场景从 `test_apptest_scope_coverage_insufficient_duplicates_conflict_eviction_viewer` 拆为独立测试 `test_apptest_scope_coverage_conflict_takes_priority`，避免 `_open_fake_app` 二次全局替换 `httpx.Client.request` 覆盖原 app 的 fake；原 app 在切换 `thread-b` 与移出期间只使用原 fake。切换后核对当前会话下拉值 `thread-b`、`会话记录` 实际选项与选中值 `run-c300-b`，并显式断言对应 fake 的请求切片含 `GET /agent/threads/thread-b/runs` 且无写入；各场景补充非空请求与 runs GET 断言，避免空请求列表使 `all` 空过。保留冲突优先、移出和受限角色完整断言。
2. **一致缺项报告与反例**：新增 `_inventory_missing_overview`，主例（2/3 → 3/3、单项可信、冲突、重复等）统一使用销售保留、库存持续超时、无库存成功证据或章节、`stop_reason`/`missing_tools`/重试计数与审计一致的缺项报告；断言旧报告内容与对象原样保留（后续成功只新增记录，不改写旧报告）。原带库存成功证据/章节的矛盾样例保留为 `_contradictory_partial_overview` 与独立反例测试 `test_scope_coverage_contradictory_partial_report_is_untrusted`，验证仍不计入可信结果。
3. **未通过记录位置文案**：分母逻辑保持不变（仍按已生成且与运行唯一绑定的同范围任务 SKU 计）。`INVENTORY_SCOPE_FAILED_TEMPLATE` 明确「本轮未筛选会话记录列表，从 1 起」，避免在仅一项可信提前返回、无正常表格时被误作表内行号；同步纯函数/AppTest 断言、演示文档与文档契约断言。

## 2. 入口和调用链

- 入口：`show_thread_runs` 中 `show_inventory_comparison(chosen, runs, role=role)`（仅 `role == "analyst"` 且已登录时调用）。
- 调用链：`show_inventory_comparison` → `_inventory_comparison` → `_completed_overview_comparison_record` → 冲突分支或 `_inventory_scope_lines` → `st.caption`；就绪时沿用原 `st.table`。
- 专项测试：`tests/unit/test_inventory_snapshot_comparison.py`；契约测试：`tests/unit/test_demo_docs_contract.py`。
- 输入为合成会话运行列表与报告字典，输出为 `status`/`reason`/`scope` 或只读渲染文本；不访问真实数据或外部服务。

## 3. 技术决策

- 采用拆测试而非手工保存/恢复 `httpx.Client.request`：作用域清晰，消除二次 `_open_fake_app` 覆盖原 fake 的根因，符合“拆成独立测试或隔离补丁作用域”。
- 缺项主例改为完整一致报告，矛盾样例保留为反例：主例证明正常缺项路径，反例锁定严格校验仍拒绝“自称缺项却带库存成功证据”的矛盾报告。
- 未通过记录文案采用共享模板更新：就绪与核验不足路径统一说明位置来自本轮未筛选会话记录列表（从 1 起），避免无表场景误读。
- 以上工程决定由 AI 依据任务卡作出，无新增外部服务、费用或破坏性操作。

## 4. 运行与测试

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` = `4ba64f4e517537ecb08bce7368b3a7d57df58e0b` |
| Python 语法检查 | 通过 | `python3 -m py_compile` 检查 `ui.py`、专项测试与契约测试，退出 0 |
| 累计 `git diff --check` | 通过 | 对 `b910c178a8ede6469d9f65cbd9f7a63103df1b6e` 与工作树均退出 0 |
| 新增行敏感形状扫描 | 0 命中 | 累计 diff 新增行扫描，命中数 0（回执只报命中数） |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| EA-101F/102、历史与销售回归 | 未执行 → 未核实 | 交同版 CI |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 未做真实浏览器、真实模型或外部服务验证。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_snapshot_comparison.py` 中 `test_apptest_scope_coverage_conflict_takes_priority`、`test_scope_coverage_contradictory_partial_report_is_untrusted` 与 2/3 → 3/3 用例。
2. 在已备环境运行专项、同版非 live 双 job 及 EA-101F/102、历史、销售回归，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把 A100 的缺项报告改为 completed 并补齐库存证据，观察范围说明从 2/3 变为 3/3；把矛盾缺项报告删去库存章节与证据后再看是否仍判为未通过核验。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 三条退修实现、测试拆分与反例、文档与交接同步、语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执（逐项对退修三条）

1. **冲突场景隔离与真实请求断言**：冲突用例拆为独立测试，不再覆盖原 app 的 fake；切换 `thread-b` 后核对当前会话、真实下拉选项与选中记录，断言原 fake 确有 `GET /agent/threads/thread-b/runs` 且无写入，避免空列表空过；保留冲突优先、移出与受限角色完整断言。证据：`test_apptest_scope_coverage_insufficient_duplicates_conflict_eviction_viewer`、`test_apptest_scope_coverage_conflict_takes_priority`。
2. **一致缺项报告与旧报告保留**：主例改用销售保留、库存持续超时、无库存成功证据/章节、停止原因与计数匹配的缺项报告，并断言旧报告原样保留；矛盾样例保留为独立反例并仍判未通过核验。证据：`_inventory_missing_overview`、`test_scope_coverage_two_of_three_then_later_success_keeps_old_failure`、`test_apptest_scope_coverage_two_of_three_then_later_success`、`test_scope_coverage_contradictory_partial_report_is_untrusted`。
3. **未通过记录位置说明与同步**：分母逻辑未改；未通过记录文案明确「本轮未筛选会话记录列表，从 1 起」，同步纯函数/AppTest 断言、演示文档与文档契约断言。证据：`INVENTORY_SCOPE_FAILED_TEMPLATE`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`。
4. **硬约束与验收**：base 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感扫描命中数 0；本地 pytest、真实浏览器、模型及服务未验证；同版 CI 可见性待 runner 推送后确认；未合并 main、未推送。
