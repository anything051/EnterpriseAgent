# EA-109F 交接：场景测试请求计数与两次定位窗口修正

- 任务卡：EA-109F-evidence-navigation-fixes（依赖 EA-109-evidence-navigation-reruns）
- 分支：`sol/ea-109f-evidence-navigation-fixes`
- 基准（卡面 `base:`）：`7101c3a4b78d4d2b73b1fa8ab89f107c4c2aef8a`
- 累计对 main：`8e93860537bf4a395a18cf14952cf255b35c78cc`
- 状态：仅修正受影响的场景测试 `tests/unit/test_workbench_scenarios.py` 与本交接；本地无预置依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未改产品代码、文档契约、CI、依赖、后端、权限或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **两次定位窗口逐步断言（`tests/unit/test_workbench_scenarios.py`）**：
   - 新增 `_expected_read_window()`（顺序为 `GET /agent/session` → `GET /agent/threads` → `GET /agent/threads/thread-a/runs`）与 `_assert_single_read_window(fake, before)`，对窗口做完整列表相等断言并逐路径计数各 1，等价于“三类各一次且无其他请求”。
   - 在“定位对应调用”前后、在“定位对应章节”前后分别记录 `len(fake.requests)` 并调用 `_assert_single_read_window`；两次定位后均补 `assert fake.memory_requests == []`，确认未触发记忆 GET。
   - 保留既有选中项（`查看单次调用依据 == 1`）、对应章节文案、定位章节焦点（`▶ 当前定位章节`）、库存 expander 展开、销售 payload 与记忆断言。
2. **全流程请求构成逐项核算（同文件）**：
   - 引入 `collections.Counter`，以 `Counter(fake.requests) == expected_requests` 精确核对全部请求的方法、路径与次数，并保留总数 48、三类 GET 各 15、记忆 GET 1、PUT 2 的显式断言。
   - 预期构成：15 遍渲染 × 3 GET（session/threads/thread-a/runs，各 15）= 45 条 GET；`GET /agent/memories` 1 条；原两次提交 `PUT /agent/threads/thread-a/runs/<run_id>` 各 1 条（合计 2）→ 45 + 1 + 2 = 48。`Counter` 相等同时排除了任何其他路径/方法。
   - 未放宽为上限、未补回多余请求，也未只改总数。
3. **与 EA-108F 四步口径的区别**：
   - EA-108F/EA-109 的库存演练四步是 4 遍渲染 × 3 = 12 条 GET（选 B200、定位对应调用、定位对应章节、记忆卡定位 A100 超时，逐步 3/3/3/3），属于另一条专门流程。
   - 本用例是“同线程两轮 + 两次定位 + 会话切换 + 记忆加载/定位”的长流程，共 15 遍渲染 × 3 = 45 条 GET，另含 1 条记忆 GET 与 2 条 PUT。两者分母与操作序列不同，不可互相替代，也不据请求条数外推延迟或性能。
4. 未改其他测试、`docs/enterprise_agent_demo.md`、`test_demo_docs_contract.py`、产品代码、CI 或依赖；未下载运行公开集、未触 holdout；EA-036 未动。

## 2. 入口和调用链

- 测试入口：`tests/unit/test_workbench_scenarios.py::test_apptest_same_thread_two_rounds_evidence_switch_and_demo_flow`。
- 场景：`_open_app`（空令牌 0 请求）→ 输入令牌 → 选 sales 提交 → 选 overview 提交 → 两次 `查看单次调用依据` 选择 → “定位对应调用”（`on_click=_queue_evidence_navigation`）→ “定位对应章节”（同回调）→ 切会话记录两次 → “加载记忆” → “定位来源运行”。
- 请求来源：`ui.py::_render_workbench` 每遍渲染先 `GET /agent/session`，`select_thread` 再 `GET /agent/threads`，随后 `GET /agent/threads/<thread>/runs`；每次提交额外 `PUT .../runs/<run_id>` 后 `st.rerun()`；加载记忆额外 `GET /agent/memories`。
- EA-109 后两个定位按钮改为一次性回调意图，不再各自 `st.rerun()`，故每次定位由 2 遍渲染降为 1 遍（各减少 3 条 GET）。

## 3. 技术决策

- 采用“窗口列表相等 + 逐路径计数 + 全流程 Counter”三重断言，而不是仅改总数：既锁定两次定位各只读一遍且顺序/方法精确，也锁定整条流程没有隐藏额外请求。选择依据是任务卡明确要求核准确路径与方法、禁止放宽为上限；决策由 AI 提出（属工程实现细节）。
- 保留原 `puts == [...]`、无任务写、无记忆写、无 resume 等既有断言，不删除任何原有覆盖。

## 4. 运行与测试

| 检查 | 结果 | 说明 |
|---|---|---|
| `python3 -c "import ast; ..."` | `AST_OK` | 仅语法解析，非运行测试 |
| `git diff --check` | 退出 0 | 无空白/冲突标记问题 |
| 新增行敏感形状扫描 | 0 命中 | 正则覆盖 `sk-`、`xox*`、`Bearer` 后 12+、password/secret/api_key/access_token 赋值 |
| 本地 pytest / AppTest（本用例及专项、回归） | **本地未验证（未核实）** | 无预置 `.venv`；系统 Python 无 `streamlit`/`pytest` 等依赖；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 同版非 live 双 job（`test` 与 `release-containers`） | **未本地触发（待 runner 推送后 CI）** | 本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 库存服务 | **未验证** | 本卡仅离线合成场景测试 |

- 预期数字（未实测，待 CI 核实）：本用例 `len(fake.requests) == 48`；`GET /agent/session` 15、`GET /agent/threads` 15、`GET /agent/threads/thread-a/runs` 15、`GET /agent/memories` 1、`PUT` 2；两次定位窗口各恰为 3 条 GET。
- 说明：EA-109 同版 CI #382 记录（由任务卡转述）为 1555 过、1 失败、5 未选、4 警告，唯一失败即本用例 48 对 54；本卡未在本地复现该 CI。

## 5. 问题与风险

- 本地无依赖环境，未实跑修改后的断言；若实际请求顺序或构成与静态推导不同，以 runner 推送后同版 CI 输出为准，并在回执中如实更正，不调参续命。
- 断言依赖当前每遍渲染固定发 3 条 GET 与 `st.rerun()` 计数行为；若后续再改定位/提交渲染次数，需同步核算并说明口径。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件与 `tests/unit/test_workbench_scenarios.py` 的 `_expected_read_window` / `_assert_single_read_window` 及本用例尾部计数块。
2. 在已备环境运行：`test_workbench_scenarios.py::test_apptest_same_thread_two_rounds_evidence_switch_and_demo_flow` → `test_evidence_navigation_reruns.py` → `test_inventory_coverage_replay.py` → 同版非 live 全量，核对 48 与两次定位窗口各 3。
3. 适合用户亲自做的小改动：把两次定位窗口断言改为故意多一次 `st.rerun()` 观察失败；对比 EA-108 四步 12 条与本用例 45 条 GET 的分母来源；在 CI 日志中定位本用例并逐行核对 48 的构成。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 将两次定位改为逐窗口精确断言、补记忆 GET 未触发断言、全流程改用 Counter 精确核对 48 构成、保留原有选中/焦点/记忆断言、写本交接并完成语法/diff/敏感形状自查 | 本文件、`tests/unit/test_workbench_scenarios.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境复现本用例与相关回归，核对同版 CI 双 job 的 48 构成并独立完成至少一项小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：仅改 `tests/unit/test_workbench_scenarios.py`：新增 `_expected_read_window`/`_assert_single_read_window`，在“定位对应调用”“定位对应章节”前后逐步断言窗口恰为 session/threads/thread-a/runs 各 1 条且无其他请求、记忆 GET 未触发；全流程改用 `Counter` 精确核对 15×3 GET + 1 记忆 GET + 2 PUT = 48；保留选中、焦点与记忆断言。新增本交接。未改产品代码、文档契约、CI 或依赖。
- **证据（测试输出与关键数字）**：base `7101c3a4b78d4d2b73b1fa8ab89f107c4c2aef8a`；`AST_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中。静态推导：15 遍渲染 × 3 = 45 条 GET + 1 条 `GET /agent/memories` + 2 条 `PUT` = 48；每次定位窗口 = 3 条 GET（EA-109 前为 2 遍渲染/6 条）。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/库存服务均**未本地验证（未核实）**，以 runner 推送后同版 CI 为准。
- **风险与未核实项**：本地无预置依赖环境未实跑，48 与逐窗口断言待同版 CI 实跑确认；若实际构成不同将如实报原因；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
