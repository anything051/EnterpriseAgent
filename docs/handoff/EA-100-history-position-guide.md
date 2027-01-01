# EA-100 同范围历史提示只读位置指引交接（离线合成）

- 任务卡：EA-100（依赖 EA-099-history-evidence-cost）
- 分支：`sol/ea-100-history-position-guide`
- 基准核对：开工 `git rev-parse HEAD` = `24703066b864dba4f4b9889a8e14d55530616524`，与卡面 `base:` 一致；工作树干净；基准提交即 EA-099 终审 PASS 快进合并后的 `main`。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T015726Z-EA-099-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文与仓库内 EA-099/EA-098F 交接记录落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（同范围提示末尾追加只读位置指引，计数与位置同一次筛选产出）、扩展 `tests/unit/test_same_scope_history.py`、扩展 `tests/unit/test_demo_docs_contract.py`、更新 `docs/enterprise_agent_demo.md`、新增本交接。未改原计数与边界、未改选择/标签/排序/权限/后端、未加控件/跳转/请求/状态写入、未缓存位置；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成实现、测试、文档同步、静态检查与纯函数逻辑冒烟；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **位置指引模板**：新增 `SAME_SCOPE_HISTORY_POSITION_TEMPLATE`，文案说明序号按本轮“会话记录”下拉列表自上而下从 1 起、以当前未筛选列表的实际选项顺序为准、包含当前记录与不合格选项占位、不按时间重排；明确仅对应当前已加载且未筛选的列表，刷新、重排或窗口变动后可能改变，需打开对应记录核对；不代表问题相同或服务已恢复。原 `SAME_SCOPE_HISTORY_NOTICE_TEMPLATE` 与计数文案未改。
- **同一次筛选产出计数与位置**：新增内部辅助 `_same_scope_history_matches(runs, *, current_run_id, task, role="") -> tuple[int, list[int] | None]`。保留原角色/任务/当前记录唯一性/严格晚于校验；在唯一一次候选循环中调用既有 `_same_scope_completed_run`（复用 EA-098F 严格判定与 EA-099 每候选一次解析），同循环收集合格候选在 `runs` 顺序（即 `show_thread_runs` 的 `list(by_id)` 下拉顺序）中的 1 起序号；不二次遍历核验、不缓存位置。
- **无法核实映射则隐藏位置**：窗口行畸形（非字典或缺失/空白 `run_id`）或 `run_id` 重复导致选项映射无法核实时，`_same_scope_history_matches` 返回 `(count, None)`；`_same_scope_history_notice` 仍保留原计数提示，只省略位置指引。零条仍返回 `None`。
- **兼容原接口**：`_same_scope_history_count` 改为调用 `_same_scope_history_matches` 返回计数，签名与语义不变；`_same_scope_history_notice` 改为基于 `_same_scope_history_matches` 一次筛选结果格式化计数与位置。调用链 `show_report` 未改，仍仅在 EA-097 提示可见时渲染，仍为纯 `st.caption`。
- **专项测试（新增/加强）**：
  - `test_hint_position_guidance_lists_non_contiguous_positions_without_ids`：多个非连续匹配（第 2、7、9 条），同刻/更早/跨范围/错绑/证据冲突/部分报告干扰；固定解析次数 4（3 合格 + 1 摘要冲突，其余解析前淘汰）；断言文案限定语与不回显标识/问题/参数。
  - `test_hint_positions_hidden_when_option_mapping_unverifiable`：畸形行与重复 `run_id` 时保留计数、隐藏位置指引。
  - `test_hint_full_window_positions_and_single_parse_per_candidate`：满窗 25 条（1 当前 + 6 干扰 + 18 合格），序号 8..25、计数 18、解析 18 次。
  - `test_apptest_position_guidance_matches_dropdown_and_stays_read_only`：合成 AppTest 对照 `box.options` 真实顺序，验证非连续位置、刷新重排后序号更新、移出一条合格记录后计数与序号更新、全部移出后提示与位置指引隐藏；全程仅 GET、选中项与 `fake.runs` 不变。
  - `test_apptest_position_guidance_scoped_to_thread_role_and_zero`：切会话后序号按各自列表顺序变化、零条线程隐藏、受限角色（viewer）隐藏；全程仅 GET。
  - 既有 `test_apptest_three_round_replay_shows_one_then_none` 加强：回看第二轮时对照 `box.options` 实际顺序断言第三轮位于第 1 条，预期提示改为 `_notice(1, (1,))`；既有测试预期同步加入对应位置序号，未删除/跳过/放宽任何用例。
  - `test_demo_docs_contract.py` 新增 `test_demo_describes_same_scope_position_guidance` 锁定演示文档与模板常量。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`/`httpx`/`langgraph`/`psycopg` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项 pytest、099/098F/097F/096F2 回归、同版非 live 双 job 本地均未实跑，交同版 CI。

## 2. 入口和调用链

- 入口：`tests/unit/test_same_scope_history.py`；核心函数位于 `src/enterprise_rag/apps/enterprise_agent/ui.py`。
- 调用链：`show_report` → `_inventory_requery_notice`（门控，不解析候选）→ `_same_scope_history_notice` → `_same_scope_history_matches` → 当前记录唯一性与严格时区解析 → 单次候选循环 `_same_scope_completed_run`（任务/时间/绑定/形状/状态先行淘汰）→ `_strict_completed_overview_evidence` → `_report_evidence_links`（每份合格候选 1 次 `evidence_links`）→ 同循环收集序号 → 计数 + 位置指引渲染为同一 `st.caption`。`_same_scope_history_count` 复用同一 `_same_scope_history_matches`。
- 下拉顺序来源：`show_thread_runs` 的 `by_id = {run["run_id"]: run for run in runs}`，选项顺序 `list(by_id)` 与已加载窗口 `runs` 顺序一致（API 侧 `ORDER BY started_at DESC, run_id DESC`，本卡未改排序）；位置指引不重排，只映射合格候选在该实际列表中的 1 起序号。

## 3. 技术决策

- 采用方案：新增 `_same_scope_history_matches` 在既有候选循环内同时累计计数与序号，位置按 `runs` 中 `run_id` 首次出现顺序编号；`_same_scope_history_count` 与 `_same_scope_history_notice` 共用该结果。替代方案：在 `_same_scope_history_notice` 中再遍历一次窗口求序号——会二次触发证据解析并违背“同一次筛选/不二次遍历核验”，未采用；替代方案：单独遍历 `list(by_id)` 映射——同样引入额外遍历，未采用。
- 无法核实映射的判定：窗口行非字典、`run_id` 非非空字符串或重复出现时，下拉选项映射不可靠，返回 `(count, None)` 只隐藏位置、保留原计数。选择依据：与 `show_thread_runs` 的实际选项构造假设一致，保守降级不改变原提示边界。
- 决策归属：方案来自任务卡要求；AI 负责具体实现与测试组织。

## 4. 运行与测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 分支/基准核对 | `git rev-parse HEAD`、`git status --short`、`git branch --show-current` | HEAD=`24703066b864dba4f4b9889a8e14d55530616524`，分支 `sol/ea-100-history-position-guide`，工作树干净 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_same_scope_history.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 纯函数逻辑冒烟（非正式测试） | AST 提取实际 `_same_scope_history_matches`/`_same_scope_history_count`/`_same_scope_history_notice` 与模板，桩替换严格校验/时间解析，断言非连续序号 (2,4)、畸形行与重复 `run_id` 隐藏位置、零条/受限角色返回、满窗 25 条序号 2..25 | 全部断言通过；**不替代** pytest |
| 演示契约（可独立执行部分） | 以 `importlib` 直接调用 `tests/unit/test_demo_docs_contract.py` 中 23 个无 fixture 测试函数 | 23/23 通过（含新增 EA-100 契约）；无 pytest 依赖 |
| 累计空白检查 | `git diff --check 24703066b864dba4f4b9889a8e14d55530616524...` | 退出码 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行扫描密钥形状 | 命中数：0（只报命中数） |
| 专项 `pytest` | `pytest -q tests/unit/test_same_scope_history.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 099 回归 | `pytest -q tests/unit/test_same_scope_history.py`（EA-099 用例同文件） | 未执行 → **未核实**；交同版 CI |
| 098F 回归 | `pytest -q tests/unit/test_same_scope_history.py` | 未执行 → **未核实**；交同版 CI |
| 097F 回归 | `pytest -q tests/unit/test_inventory_requery_guidance.py` | 未执行 → **未核实**；交同版 CI |
| 096F2 回归 | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行 → **未核实**；交同版 CI |
| 演示契约（pytest 入口） | `pytest -q tests/unit/test_demo_docs_contract.py` | 未执行 pytest；无 fixture 函数已直接调用 23/23 通过，pytest 入口本身 **未核实** |
| 同版非 live 双 job | runner 推送后同版 CI | 未执行 → **未核实**；skip 不计通过 |
| 真实浏览器 / 模型 / 服务 | — | 未验证 |

## 5. 问题与风险

- 本地无预置环境，所有 pytest 与同版 CI 双 job 未实跑；CI 可见性待 runner 推送后确认，不声明本地通过。
- 位置指引依赖 `show_thread_runs` 的选项顺序等于已加载 `runs` 顺序；本卡未改该顺序。若未来改为按时间重排、筛选或隐藏选项，必须同步调整位置映射，否则序号会失准（当前遇畸形/重复 `run_id` 已保守隐藏）。
- 序号仅是本轮下拉列表中的展示位置，刷新/重排/窗口移出即变，文案已明确需打开对应记录核对且不代表问题相同或恢复；不做跨刷新缓存。
- 未做真实浏览器验证；未验证真实模型、库存服务、公开集或 holdout。

## 6. 后续接手

1. 先读本文件，再读 `ui.py` 的 `SAME_SCOPE_HISTORY_POSITION_TEMPLATE`、`_same_scope_history_matches`、`_same_scope_history_count`、`_same_scope_history_notice` 与 `show_thread_runs` 的选项构造，最后读 `tests/unit/test_same_scope_history.py` 新增位置用例。
2. 在已备环境运行专项、099/098F/097F/096F2 回归、演示契约与同版非 live 双 job，分列 pass / skip / fail，skip 不计通过；核对满窗 18 条序号 8..25 与解析 18 次。
3. 适合用户亲自做的小改动：在 `test_hint_full_window_positions_and_single_parse_per_candidate` 中把 `current` 移到窗口末尾，确认序号整体左移 1 且计数/解析次数不变；把一条合格候选的 `run_id` 复制到另一条干扰记录，确认保留计数但位置指引隐藏。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 位置指引模板、同一次筛选计数+序号辅助、映射不可核实降级、专项与 AppTest 用例、演示文档与契约测试、语法/空白/敏感扫描、纯函数与演示契约冒烟、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **仅在同范围提示可见时追加只读位置指引，列出 1 起序号、按实际选项顺序含当前与不合格占位、不按时间重排**：`SAME_SCOPE_HISTORY_POSITION_TEMPLATE` 追加在 `_same_scope_history_notice` 的原提示之后；序号由 `_same_scope_history_matches` 按 `runs` 顺序（即 `list(by_id)` 选项顺序）编号。证据：`ui.py` 模板与 `_same_scope_history_matches`；`test_hint_position_guidance_lists_non_contiguous_positions_without_ids`、`test_apptest_position_guidance_matches_dropdown_and_stays_read_only`（对照 `box.options` 真实顺序）。
2. **明确仅限当前未筛选列表、刷新可能变动、需打开核对、不代表问题相同或恢复**：模板含“当前未筛选列表的实际选项顺序”“刷新、重排或窗口变动后可能改变”“请打开对应记录核对”“不代表问题相同或服务已恢复”。证据：`SAME_SCOPE_HISTORY_POSITION_TEMPLATE` 与对应断言。
3. **计数与位置来自同一次筛选，复用 098F 严格判定与 099 每候选一次解析，不二次遍历核验、不缓存位置**：`_same_scope_history_matches` 在唯一候选循环中累计计数与序号；未新增遍历或缓存。证据：满窗解析 18 次/计数 18、非连续窗口解析 4 次；`test_hint_full_window_positions_and_single_parse_per_candidate`、`test_hint_position_guidance_lists_non_contiguous_positions_without_ids`。
4. **无法核实映射则隐藏位置**：畸形行或重复 `run_id` 时返回 `(count, None)`，保留原计数提示。证据：`test_hint_positions_hidden_when_option_mapping_unverifiable`。
5. **不改选择、标签、排序、权限、后端，不加控件、跳转、请求或状态写入，不显示问题/标识/原始参数**：仅改提示字符串拼接与纯函数；渲染仍为同一 `st.caption`；AppTest 全程仅 GET、选中项与 `fake.runs` 不变；文案不回显标识/问题/参数。证据：`ui.py` diff、`test_apptest_position_guidance_matches_dropdown_and_stays_read_only`、`test_hint_position_guidance_lists_non_contiguous_positions_without_ids` 隐藏断言。
6. **合成 AppTest 覆盖三轮回看、非连续匹配、同刻/更早/跨范围/错绑/证据冲突干扰、刷新重排或窗口移出、切会话、受限角色、零条隐藏及无副作用；满窗校验序号与计数、解析次数**：对应新增与加强用例见第 1 节；`test_apptest_three_round_replay_shows_one_then_none` 已对照实际 `box.options` 断言回看位置第 1 条。
7. **同步交接文档与演示**：新增本交接；`docs/enterprise_agent_demo.md` 新增“同范围历史位置指引（EA-100）”章节；`tests/unit/test_demo_docs_contract.py` 新增契约测试，无 fixture 函数 23/23 直接调用通过。
8. **硬约束**：开工核对 base=`24703066b864dba4f4b9889a8e14d55530616524` 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（只报命中数）；未新增数据访问；未合并 main、未推送。
9. **验收与 CI 可见性**：专项、099/098F/097F/096F2 回归、同版非 live 双 job 本地未实跑（**未核实**，skip 不计通过），CI 可见性待 runner 推送后确认；本地仅语法编译、纯函数逻辑冒烟与演示契约无 fixture 函数直接调用通过；本地 pytest、真实浏览器、模型及服务未验证。
