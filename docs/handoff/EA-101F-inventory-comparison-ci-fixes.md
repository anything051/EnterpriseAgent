# EA-101F 同快照跨商品库存对照 CI 退修交接（离线合成）

- 任务卡：EA-101F（依赖 EA-101-inventory-snapshot-comparison；退修 EA-101 候选 `cd949a8cc1f143e84a3237af90543ab6090cedfe`）
- 分支：`sol/ea-101f-inventory-comparison-ci-fixes`
- 基准核对：开工 `git rev-parse HEAD` = `cd949a8cc1f143e84a3237af90543ab6090cedfe`，与卡面 `base:` 一致；累计 diff 对 `main` `009af16330bf1aa75c1418cca035ee40dcb2f30b` 核对；工作树干净。
- 退修信：任务卡引用的 `coordination/ea/messages/20270101T050207Z-EA-101-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文逐项落实。
- 范围：仅修改 `tests/unit/test_inventory_snapshot_comparison.py`、新增本交接、在原 EA-101 交接顶部加一行指向本退修记录；未改后端、权限、请求、控件、依赖、数据、holdout 或公开集，EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡修正专项测试与交接并做静态自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **退修 1（合法 A100 被漏掉）**：`test_comparison_includes_same_scope_a100_and_excludes_invalid_runs` 保留第 5 条 `run-cross-sku` 输入（2026-06-02 华南、A100、完整概览），按 `INVENTORY_DATA` 合成值纳入预期：可用 13、安全库存 10、差额 `+3`、高于安全库存、来源序号第 5 条；保留 B200 第 2 条、C300 第 1 条，以及跨日期、跨区域、partial、报告错绑、摘要异常等原有排除条件。另补任务与证据 SKU 不符反例：任务声明 B200、报告库存证据为 A100，确认该记录被排除，不限制产品只比 B/C。
- **退修 2（fake 身份不一致）**：明确别名 `test_workbench_api.ANALYST_TOKEN as API_ANALYST_TOKEN` 与 `test_workbench_memory.ANALYST_TOKEN as MEMORY_ANALYST_TOKEN`、`test_workbench_memory.VIEWER_TOKEN as MEMORY_VIEWER_TOKEN`。所有 `FakeWorkbenchAPI` 调用改用 memory 模块身份，进程内 `ComparisonHarness` 仍用 API 身份；未改鉴权。`_open_fake_app` 保留登录后无异常无错误断言，各用例实际进入表格、重排、窗口移出、销售/库存冲突与受限角色路径，保留仅 GET、`fake.runs` 与工作快照不变的只读断言。
- **未完成 / 待验证**：本地无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项与回归测试交同版 CI。

## 2. 入口和调用链

- 专项测试：`tests/unit/test_inventory_snapshot_comparison.py`；被测函数 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_inventory_comparison`、`show_inventory_comparison`。
- 纯函数用例直接调用 `_inventory_comparison(runs, current_run_id=...)`；fake AppTest 经 `test_workbench_memory._open_app` 注入 `FakeWorkbenchAPI`，由 memory 模块身份登录后走 Streamlit UI 渲染路径；进程内用例经 `ComparisonHarness` 走真实 FastAPI 路由与 API 身份。
- 输入为合成会话运行列表与报告字典，输出为 `status`/`rows` 或渲染表格/冲突提示；不访问真实数据或外部服务。

## 3. 技术决策

- 保留原测试函数体输入与排除夹具，仅更新 A100 预期并新增 SKU 不符反例，避免放松原有排除条件。
- 用显式别名区分 API 与 memory 两套合成身份，不改 `FakeWorkbenchAPI._role` 或生产鉴权；该选择由 AI 按任务卡作出。

## 4. 运行与测试

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` 与卡面一致 |
| 语法编译 | 通过 | `python3 -m py_compile tests/unit/test_inventory_snapshot_comparison.py` |
| 累计 `git diff --check` | 退出 0 | 对 `main` 累计 diff 检查；新交接文件单独检查无空白错误 |
| 新增行敏感形状扫描 | 命中数 0 | 仅扫描本卡新增行，只报命中数 |
| 专项 pytest | 未执行 → 未核实 | 无预置环境；交同版 CI |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| 销售比较/098F 至 100/096F2 回归 | 未执行 → 未核实 | 交同版 CI |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试修改 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 退修信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 未做真实浏览器、真实模型或外部服务验证。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_snapshot_comparison.py` 中 `test_comparison_includes_same_scope_a100_and_excludes_invalid_runs`、`test_apptest_table_positions_switching_window_eviction_and_read_only`、`test_apptest_duplicates_conflicts_exclusions_and_restricted_role`。
2. 在已备环境运行专项与销售比较/098F 至 100/096F2 回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把 A100 预期安全库存改为 11 观察差额变化；把 SKU 不符反例改成任务与证据一致，确认其被纳入对照。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 专项测试两处退修、交接记录、语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执（逐项对退修两条）

1. **退修 1**：保留第 5 条同日华南 A100 完整概览输入，预期纳入 `A100 13/10/+3 高于安全库存 第 5 条`，保留 B200 第 2 条、C300 第 1 条与原有排除条件；新增任务 B200/证据 A100 的 SKU 不符反例并确认排除。证据：`test_comparison_includes_same_scope_a100_and_excludes_invalid_runs`。
2. **退修 2**：`test_workbench_api` 与 `test_workbench_memory` 身份显式别名，所有 fake 调用使用 memory 身份，`ComparisonHarness` 保留 API 身份；未改鉴权，保留无异常无错误与只读无副作用断言，覆盖表格、重排、移出、冲突与受限路径。证据：`tests/unit/test_inventory_snapshot_comparison.py` 导入与相关 AppTest 用例。
3. **硬约束与验收**：base 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感扫描命中数 0；专项、同版非 live 双 job、销售比较/098F 至 100/096F2 回归本地未实跑（未核实，skip 不计通过），CI 可见性待 runner 推送后确认；本地 pytest、真实浏览器、模型及服务未验证；未合并 main、未推送。
