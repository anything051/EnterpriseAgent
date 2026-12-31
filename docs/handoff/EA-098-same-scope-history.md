# EA-098 同会话同范围历史记录只读提示交接（离线合成）

- 任务卡：EA-098（依赖 EA-097F-inventory-requery-guidance）
- 分支：`sol/ea-098-same-scope-history`
- 基准：开工 `git rev-parse HEAD` = `fea79e2e3514e3c50b4456377f71f06612594d95`，与卡面 `base:` 一致；工作树干净
- 说明：任务卡引用的 `coordination/ea/messages/20261231T215712Z-EA-097F-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文逐项落实
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（同范围历史提示判定与渲染）、新增 `tests/unit/test_same_scope_history.py`、同步 `docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`、新增本交接；未改后端、权限、请求、数据、依赖、holdout、公开集，EA-036 未动；未合并 main、未推送
- 贡献归属：AI 按任务卡实现提示判定、测试、文档契约与静态/逻辑自查；未记录用户亲自编写代码、运行命令或复核实验

## 1. 本阶段实际实现

- **提示触发**：仅当 `_inventory_requery_notice`（EA-097）可见、角色为 `analyst` 时，在 `show_report` 中紧跟 EA-097 提示下方追加 `st.caption` 只读说明；原报告判断与 EA-097 提示不变。非线程单次提交路径不传窗口，不显示该提示。
- **窗口与范围**：复用 `show_thread_runs` 已加载的同会话运行窗口（`runs`，最近 25 条）与当前选中 `run_id`；排除当前记录自身；要求候选任务为白名单业务概览任务且 `day`/`region`/`sku` 与当前任务严格相同，不比较 `question`，任务含未知字段或参数非法即排除。
- **可计入条件**（`_same_scope_completed_run` / `_strict_completed_overview_evidence`）：
  - 唯一绑定：窗口内 `run_id` 计数唯一（当前记录与候选记录均要求唯一），候选报告 `task_id == run_id`（`_report_matches_run`）；
  - 时间：`_strict_tz_datetime` 仅接受明确带时区（`tzinfo` 与 `utcoffset` 均非空，`Z` 归一化）的 ISO 字符串并按 UTC 比较，必须严格晚于当前记录开始时间；缺失、无时区、非法、同刻或更早均不计入，当前记录开始时间缺失/无时区时整体不计；
  - 状态：候选报告通过 `_valid_report_shape`，`status == "completed"` 且 `missing_tools == []`；
  - 证据：证据项均为字典、`evidence_id` 非空且不重复；来源类型仅允许 `sql`/`api`/`document`；`sql` 与 `api` 证据各恰一条；销售证据经 `_verified_report_evidence(..., "sales_summary", "sql")` 唯一绑定到调用与章节并通过 `_strict_sales_evidence`（快照、`daily_sales_v1`、严格参数与数据、内容摘要），参数 `day`/`region` 与任务一致；库存证据经 `_verified_report_evidence(..., "inventory_status", "api")` 唯一绑定并通过 `_inventory_threshold_result(verified=True)`（快照、接口、严格数据、内容摘要），`SKU` 与任务一致；
  - 冲突/错绑（重复证据标识、重复同类证据、重复成功调用、缺章节、悬空章节、来源未知、非字典项、摘要不符、参数/商品跨范围等）任一出现即不计入。
- **展示与边界**：`_same_scope_history_notice` 只在可核实条数大于 0 时追加 `SAME_SCOPE_HISTORY_NOTICE_TEMPLATE.format(count=...)`，只展示条数并引导从“会话记录”核对，不泄露运行/证据标识、问题文本、原始值或任务参数；零条不追加、不推断窗口外；文案明确仅范围相同，不证明问题相同、重试关系、旧报告已补齐或服务恢复；纯 `st.caption`，无按钮/控件、无自动跳转/请求/状态写入。
- **测试**：新增 `tests/unit/test_same_scope_history.py`：正例（单条/多条、不同问题、含制度 `document` 证据）、零条不追加、缺失/同刻/更早/无时区/非法时间、多组时区换算、跨范围（日期/区域/商品/任务类型/未知字段/空问题）、唯一绑定（当前缺失、重复当前、重复候选、报告错绑、未生成、空运行标识）、23 类证据冲突/结构异常、受限角色、EA-097 门控；AppTest 覆盖多条候选仅计可核实、只读无写入、受限角色与错绑、切会话隔离与窗口移出（候选移出、当前移出）；三轮真实 harness AppTest（首轮同范围完成、次轮库存超时部分、恢复后第三轮完成）验证回看第二轮可见 1 条、第三轮无提示、重选只发 3 次只读 GET 且报告深快照不变。
- **文档与契约**：`docs/enterprise_agent_demo.md` 新增“同范围历史记录只读提示（EA-098）”章节；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_same_scope_history_hint` 同步断言章节与 UI 常量。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`/`langgraph`/`psycopg` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项、097F/096F2 回归、演示契约与同版非 live 双 job 均未本地实跑，交同版 CI。

## 2. 入口和调用链

- 入口：`tests/unit/test_same_scope_history.py`；三轮回看用例 `test_apptest_three_round_replay_shows_one_then_none` 复用 `test_requery_comparison.RequeryHarness` 与 Streamlit `AppTest` 驱动 `enterprise_rag.apps.enterprise_agent.ui`。
- 核心位置：`ui.py` 的 `SAME_SCOPE_HISTORY_NOTICE_TEMPLATE`、`_strict_tz_datetime`、`_strict_completed_overview_evidence`、`_same_scope_completed_run`、`_same_scope_history_count`、`_same_scope_history_notice`；`show_report` 在 EA-097 提示后渲染；`show_thread_runs` 把已加载窗口 `runs` 与选中 `chosen` 传入 `show_report`。
- 数据流：`GET /agent/threads/{thread}/runs` → `show_thread_runs`（加载窗口与当前选中）→ `show_report` → `_inventory_requery_notice` 可见时 → `_same_scope_history_notice` → `_same_scope_history_count` 统计可核实候选 → 只读 `st.caption`。无新增请求或写入。

## 3. 技术决策

- 采用方案：提示判定放在 `show_report` 内、复用 `show_thread_runs` 已取回的窗口数据，不新增接口或状态键；时间解析单列严格函数 `_strict_tz_datetime`，不复用会把无时区当 UTC 的 `_parse_datetime`；候选证据校验复用既有 `_verified_report_evidence`、`_strict_sales_evidence`、`_inventory_threshold_result`、`_valid_task_shape`、`_valid_report_shape`、`_report_matches_run`。
- 替代方案：在后端新增查询接口或写入会话状态缓存——会违反“不新增数据访问/不改后端/不写状态”约束，未采用；按问题文本匹配——卡面明确排除，未采用。
- 依据：卡面“仅唯一绑定、明确带时区且开始时间严格更晚、已完成无缺项、销售和库存证据各自通过既有严格契约、摘要、唯一绑定和参数范围校验”与只读红线。
- 决策归属：方案来自任务卡约束；AI 负责具体实现与测试组织。

## 4. 运行与测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 分支/基准核对 | `git rev-parse HEAD`；`git branch --show-current` | `fea79e2e3514e3c50b4456377f71f06612594d95` = 卡面 base；分支 `sol/ea-098-same-scope-history` |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_same_scope_history.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 累计空白检查 | `git diff --check` | 退出码 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行与新增文件扫描（`sk-` 后 16+ 字符、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥头、`xox` 令牌） | 命中数：0（只报命中数） |
| 纯函数逻辑冒烟（非正式测试） | 临时脚本以 stub 模块（streamlit/psycopg 等，不安装、不改仓库）导入 `ui.py`，用合成报告跑 `_same_scope_history_count`/`_same_scope_history_notice` 正反例（多条、时区、跨范围、错绑、证据冲突、受限角色、制度证据） | 全部断言通过；**不替代** pytest/AppTest，仅本地逻辑核对 |
| 文档契约字符串核对（非 pytest） | 临时脚本按 `test_demo_docs_contract.py` 断言逐项核对 EA-098 章节与 UI 常量 | 缺失项 0；**不替代** pytest |
| 专项 AppTest | `pytest -q tests/unit/test_same_scope_history.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 097F 回归 | `pytest -q tests/unit/test_inventory_requery_guidance.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 096F2 回归 | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 演示契约 | `pytest -q tests/unit/test_demo_docs_contract.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 同版非 live 双 job | 由 runner 推送后触发同版 CI | 未执行 → **未核实**；skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，专项、097F/096F2 回归、演示契约与同版非 live 双 job 均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 提示仅统计同会话已加载窗口；窗口外更早记录与未加载候选不会计入，若产品需要跨窗口统计需另行设计（本卡明确不推断窗口外）。
- 候选判定较严格：缺 `started_at`、无时区、报告结构或证据摘要/绑定任一不满足即安全隐藏；若未来报告契约变化需同步更新。
- 新增 AppTest 依赖同版 Streamlit AppTest 的 `selectbox`/`caption` 行为与既有 `FakeWorkbenchAPI`、`RequeryHarness`；纯函数逻辑冒烟不能替代同版 CI。
- 未做真实浏览器验证；未验证真实库存服务、真实模型、真实网络超时、公开集或 holdout。

## 6. 后续接手

1. 先读本文件与 `docs/enterprise_agent_demo.md` 的“同范围历史记录只读提示（EA-098）”章节，再读 `ui.py` 的 `SAME_SCOPE_HISTORY_NOTICE_TEMPLATE`、`_strict_tz_datetime`、`_strict_completed_overview_evidence`、`_same_scope_completed_run`、`_same_scope_history_count`、`_same_scope_history_notice` 及 `show_report`/`show_thread_runs` 调用点，最后读 `tests/unit/test_same_scope_history.py`。
2. 在已备环境运行专项、097F/096F2 回归、演示契约与同版非 live 全量双 job，分列 pass / skip / fail，skip 不计通过。
3. 适合用户亲自做的小改动：把某条已完成候选的 `started_at` 改为与当前同刻，确认提示条数减少；把候选 `sku` 改为 `B200`，确认跨范围不计入；把候选销售证据 `content_hash` 改错，确认安全隐藏提示。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 同范围历史提示判定与只读渲染、专项测试与 AppTest 用例、演示文档与契约同步、语法/空白/敏感扫描、纯函数逻辑冒烟、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **仅分析员、原报告判断不变**：`_same_scope_history_notice` 复用 `_inventory_requery_notice` 门控并要求 `role == "analyst"`，未改 EA-097 判定与渲染；证据：`ui.py` 的 `_same_scope_history_notice`、`show_report` 与 `test_hint_requires_analyst_role`、`test_hint_only_appears_beside_visible_requery_notice`、`test_apptest_hint_hidden_for_restricted_role_and_binding_mismatch`。
2. **排除自身、严格同概览/日期/地区/SKU、不按问题文本**：`_same_scope_history_count` 排除当前 `run_id`，候选任务按 `kind == "overview"` 与 `day`/`region`/`sku` 严格相等判定，不比较 `question`；证据：`_same_scope_completed_run`、`test_hint_excludes_cross_scope_or_malformed_candidate_task`、`test_hint_counts_later_completed_same_scope_and_hides_internals`。
3. **唯一绑定、明确带时区且开始严格更晚、已完成无缺项、证据严格契约/摘要/唯一绑定/参数范围**：`_strict_tz_datetime` 拒绝无时区；`counts` 核窗口内 `run_id` 唯一；`_report_matches_run` 与 `_valid_report_shape` 核绑定与结构；`status == "completed"` 且 `missing_tools == []`；`_strict_completed_overview_evidence` 复用既有严格销售/库存契约并核唯一证据、唯一调用/章节、摘要与参数范围；证据：`test_hint_requires_strictly_later_timezone_aware_start`、`test_hint_timezone_conversion`、`test_hint_requires_unique_current_and_candidate_binding`、`test_hint_excludes_conflicting_or_untrusted_candidate_reports`（23 类反例）。
4. **只展示可核实条数并引导从会话记录核对，零条不追加，不推断窗口外**：`SAME_SCOPE_HISTORY_NOTICE_TEMPLATE` 仅含 `{count}` 与只读说明；`_same_scope_history_notice` 在 `count <= 0` 返回 `None`；证据：`test_hint_zero_count_is_not_appended`、`test_hint_counts_later_completed_same_scope_and_hides_internals`（断言不回显标识/问题/原始值/参数）、窗口移出用例。
5. **说明仅范围相同，不证明问题相同/重试关系/旧报告已补齐/服务恢复；不泄露标识/问题/原始值；无控件/跳转/请求/写入；不改权限或后端**：文案含全部限定语，渲染仅 `st.caption`，未改后端与权限；证据：`SAME_SCOPE_HISTORY_NOTICE_TEMPLATE`、`show_report`、`test_apptest_hint_counts_only_verifiable_records_and_stays_read_only`（仅 3 类只读 GET、全程无写方法）、`test_apptest_hint_is_scoped_to_current_thread_and_loaded_window`。
6. **三轮合成 AppTest 回看第二轮可见一条、第三轮无提示，验证无额外请求或写入**：`test_apptest_three_round_replay_shows_one_then_none`（首轮同范围完成、次轮库存超时部分、恢复后第三轮完成；第二轮回看仅 1 条、第三轮无提示、重选 3 次只读 GET、报告深快照不变）；本地未实跑 → 交同版 CI。
7. **覆盖多条、缺失或同刻或更早时间、时区换算、跨范围、错绑、证据冲突、受限角色、切会话与窗口移出**：对应单元/AppTest 用例已列出；本地仅纯函数逻辑冒烟，正式测试未实跑 → 交同版 CI。
8. **演示契约和交接同步**：`docs/enterprise_agent_demo.md` 新增 EA-098 章节，`tests/unit/test_demo_docs_contract.py` 新增断言；本交接文件新增。
9. **硬约束与 CI 可见性**：开工核对 base 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；专项、097F/096F2 回归、演示契约、同版非 live 双 job 均未本地实跑（**未核实**，skip 不计通过），CI 可见性待 runner 推送后确认；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（只报命中数）；真实浏览器、模型及服务未验证。未合并 main、未推送。
