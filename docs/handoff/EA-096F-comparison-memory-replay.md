# EA-096F 比较记忆复现退修交接（离线合成）

- 任务卡：EA-096F（依赖 EA-096）
- 分支：`sol/ea-096f-comparison-memory-replay`
- 基准：`e7327cf000a83ad8f707c96c4cbf0839dc1130c2`（EA-096 交付提交）
- 开工核对：`origin/main` = `e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`，候选链 `e5017a50 → e7327cf0` 一致；本地 `main` 引用仍为陈旧祖先 `16680d4`，与 EA-096 交接记录一致，未改动
- 范围：仅退修 `tests/unit/test_comparison_memory_replay.py` 并新增本交接；未改产品代码、后端、权限、依赖、数据、历史证据、holdout 或公开数据集；未改 EA-095F2 共享断言；未删除键或忽略前缀；未合并、未推送；EA-036 继续暂缓
- 贡献归属：AI 按任务卡退修专项测试、执行静态自查并记录交接；方向与红线来自任务卡及技术负责人退修信；未记录用户亲自编写代码、运行命令或复核实验

## 1. 本阶段实际实现

### 退修对应

| 退修项 | 实际处理 | 证据 |
| --- | --- | --- |
| 对回第二轮 partial 场景独立核完整状态 | 在点击 partial 记忆卡“定位来源运行”后，新增独立状态核对段，按实际可见线程、第二轮运行、第二轮报告 `task_id` 与制度章节定位唯一 `source` 键。 | `tests/unit/test_comparison_memory_replay.py` 中 `_report_key_hash` 与 `policy_section_indexes` 断言段 |
| 按实际线程、第二轮运行及报告和制度章节绑定核唯一 source 键与当前原文按钮 | 用 `thread_id`、`partial_run`、`partial_report["task_id"]` 计算 `partial_hash`；从 `partial_report["sections"]` 找到唯一“仓库制度原文”章节（索引 1），核其依据为 `document`；核“读取完整原文单元”按钮唯一且键为 `source-{partial_hash}-1`，全部 `source-` 前缀按钮键集合也仅此一项。 | 同上；`expected_source_key` 与 `source_buttons` 断言 |
| 未触发状态 | 核制度章节展开器未展开（`proto.expanded is False`），展开器内无原文文本；核 `harness.tools.policy_source_calls == []`。 | 同上；`policy_expanders`、`policy_source_calls` 断言 |
| 排除其他报告来源键 | 核 `first_hash`/`third_hash` 与 `partial_hash` 互异；核当前 `session_state` 无任何 `source-` 键，且无任何键或按钮键包含第一/第三轮报告哈希。 | 同上；`other_report_hashes` 断言 |
| 核无原文请求 | 核累计 `http_log` 中无 `/agent/sources/` 路径请求；定位跳转本身仍只发既有窗口 3 次只读 GET。 | 同上；`harness.http_log` 过滤断言与既有 `_window_requests` 断言 |
| 保留当前唯一 trace-call 默认项 | 核 `trace-call-` 键仅保留 `trace-call-{partial_hash}` 且值为 `0`，调用依据下拉默认值为 `0`；保留既有 `_assert_no_stale_focus`。 | 同上；`trace-call-` 过滤与 `_call_box_value` 断言 |
| 旧章节焦点、比较和待导航状态清除 | 核无 `section-focus-`、`trace-nav-` 键，比较选择为 `None`，`SALES_SOURCE_NAV_KEY`、`MEMORY_PENDING_RUN_KEY` 均为 `None`；保留既有 `_assert_no_stale_focus` 与 `_comparison_box(...).value is None`。 | 同上；状态键断言 |
| 继续实际点击走完后半段 | 保留并继续真实点击：历史下拉选回第三轮 → 比较选第一轮复现差额 → 同报告“查看后日销售依据” → “查看前日销售依据”回第一轮 → 比较选第三轮 → 跨报告“查看后日销售依据”；并在选回第三轮时补核 `source` 键重绑到第三轮制度章节（索引 2）且无第二轮哈希残留。 | 既有后半段段落与新增 `third_policy_section_index` 断言 |
| 保留逐跳请求及三份快照、记忆、工具和规划器不变核验 | 原有逐跳 `_expected_window`、`_work_snapshot`（含 planner/tools/attempts/runs）、`_memory_api`、三份报告 `deepcopy` 快照与最终 API 报告逐份相等断言全部保留；未删减。 | 既有断言段与最终审计段 |

### 已完成

- 新增 `_report_key_hash`，按实际线程/运行/报告 `task_id` 计算报告键哈希；三份报告均核 `task_id == run_id` 且哈希互异。
- 在第二轮 partial 定位后新增完整状态核对段：唯一 `source` 键、当前原文按钮、未触发状态、排除其他报告来源键、无原文请求、唯一 trace-call 默认项、旧章节焦点/比较/待导航状态清除。
- 在选回第三轮后补核 `source` 键重绑与第二轮哈希不残留。
- 保留后半段真实点击、逐跳请求、三份深快照、记忆/工具/规划器不变核验。
- 新增本交接记录。

### 未完成 / 待验证

- 本地无预置环境（无 `.venv`，系统 `python3` 3.13.13 无 `streamlit`），按卡面要求不建环境、不安装、不同步、不裸 `uv run`；专项与回归均未本地实跑，交同版 CI。
- 若同版 CI 出现真实残留或断言失败，应按退修要求先留证反馈，不改产品代码。

## 2. 入口和调用链

- 专项入口：`pytest -q tests/unit/test_comparison_memory_replay.py`
- 测试主体：`test_apptest_comparison_memory_replay_across_failure_report`
- 关键辅助：`_report_key_hash`、`_memory_card`、`_report_bindings`、`_click_card_locate`、`_assert_no_stale_focus`
- 数据流：`RequeryHarness` 启动进程内 FastAPI + AppTest 工作台；三轮合成任务生成第一轮销售、第二轮超时 partial、第三轮恢复完成三份报告；先加载记忆并比较，再真实点击前日/后日按钮与记忆卡定位；本轮退修在第二轮 partial 定位后核对该报告的 `source` 按钮键、未触发状态与清理后的会话状态。
- 关键键规则：`show_report` 以 `sha256(f"{thread_id}:{run_id}|{report_task_id}")[:16]` 生成报告键哈希；制度章节原文按钮键为 `source-{hash}-{section_index}`。

## 3. 技术决策

- **报告键按实际报告绑定**：不沿用固定 `THREAD` 或仅按 `run_id` 推断，新增 `_report_key_hash` 显式使用实际 `thread_id`、`run_id` 与 `report["task_id"]`；与 UI 的 `show_report` 键规则一致。依据：退修信要求按实际线程、第二轮运行及报告和制度章节绑定。
- **只核对、不改产品**：`_clear_evidence_state` 已清理 `source-`/`trace-call-`/`section-focus-`/`trace-nav-`/`sales-source-nav-` 与比较状态；本轮只以断言核验，不修改产品代码、不删键、不忽略前缀。依据：任务卡红线与“发现真实残留先留证反馈、不改产品”。
- **未触发用请求与调用记录证明**：固定演示制度章节正文与完整原文在单行场景下文本相同，故不依赖页面文本是否含原文，而以 `policy_source_calls == []`、无 `/agent/sources/` 请求、展开器未展开且展开器内无原文文本共同证明未触发。
- **共享断言不修改**：继续复用 `test_comparison_source_navigation` 的 `_assert_no_stale_focus`、`_current_run_value`、`_call_box_value`，仅移除本文件不再使用的 `_key_hash` 导入。

## 4. 运行与测试

环境：macOS，`python3` = `/opt/homebrew/Caskroom/miniconda/base/bin/python3`（3.13.13）；工作树无 `.venv`，无 `streamlit` 等依赖；按卡面要求不建不装不同步。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 基线核对 | `git rev-parse origin/main`；`git rev-parse HEAD`；`git log --oneline e5017a50..HEAD` | `origin/main=e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`；`HEAD=e7327cf000a83ad8f707c96c4cbf0839dc1130c2`；区间仅 `e7327cf` |
| 语法编译 | `python3 -m py_compile tests/unit/test_comparison_memory_replay.py` | 退出码 0 |
| 累计空白检查 | `git diff --check e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`；新增交接文件另查行尾空白/制表符/CRLF | 退出码 0；交接文件命中数 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行做 shell 等价正则扫描（`sk-` 后 16+ 字符、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥头、`xox` 令牌） | 命中数：0（只报命中数） |
| 专项 AppTest | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 083F / 094F3 / 095F2 回归 | `pytest -q tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py tests/unit/test_comparison_source_navigation.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 同版非 live 双 job | 由 runner 推送后触发同版 CI | 未执行 → **未核实**；skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，本轮所有运行期断言均未本地实跑，不声明本地测试通过；结论待同版 CI。
- 新增断言依赖同版 Streamlit AppTest 的按钮 `.key`、展开器 `.text`/`proto.expanded`、`session_state.keys()` 行为；与仓库既有测试用法一致。
- 固定演示制度章节正文与完整原文文本相同，故“未触发”以调用记录、请求日志、展开器状态与展开器文本共同核验，而非仅看整页文本。
- 未做真实浏览器验证；未验证真实服务、真实模型、真实网络超时或公开集/holdout。
- 本地 `main` 引用落后于 `origin/main`，沿用 EA-096 口径以 `origin/main` 为准；未合并、未推送。
- 036、产品代码、后端、权限、依赖、EA-095F2 共享断言均未改动。

## 6. 后续接手

1. 先读本文件与 `tests/unit/test_comparison_memory_replay.py` 中第二轮 partial 定位后的新增状态核对段，再对照 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_clear_evidence_state`、`show_report` 与 `_show_evidence`。
2. 在已备环境运行专项，再运行 083F/094F3/095F2 回归与同版非 live 全量双 job，分列 pass / skip / fail，skip 不计通过。
3. 若 CI 暴露真实残留，按退修信要求先保留失败输出与状态证据反馈，不直接改产品代码。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡退修专项测试：新增报告键绑定、partial 完整状态核对、第三轮 source 键重绑断言，并完成静态语法/空白/敏感扫描与交接记录 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡及退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |

## 8. 回执（对退修信逐项）

1. **回第二轮 partial 独立核完整状态**：已在记忆卡定位后独立核对线程、运行、报告、制度章节与状态键；结论待同版 CI 实跑确认。
2. **唯一 source 键与当前原文按钮**：按实际 `thread_id`、`partial_run`、`partial_report["task_id"]` 与制度章节索引绑定，核按钮键唯一为 `source-{partial_hash}-1`。
3. **未触发状态与无原文请求**：核 `policy_source_calls == []`、无 `/agent/sources/` 请求、制度展开器未展开且无原文文本。
4. **排除其他报告来源键**：核 `session_state` 无 `source-` 键，且无键或按钮键包含第一/第三轮报告哈希。
5. **保留当前唯一 trace-call 默认项、旧章节焦点/比较/待导航状态清除**：核仅 `trace-call-{partial_hash}=0`、调用下拉默认 0；无 `section-focus-`/`trace-nav-` 键，比较选择、`SALES_SOURCE_NAV_KEY`、`MEMORY_PENDING_RUN_KEY` 均为 `None`；保留 `_assert_no_stale_focus`。
6. **继续实际点击走完后半段**：保留历史选回第三轮、重新比较、同报告与跨报告两种后日点击、最终快照；选回第三轮时补核 `source` 键重绑与第二轮哈希不残留。
7. **逐跳请求与三份快照、记忆、工具、规划器不变**：原有逐跳只读 GET、三份 `deepcopy` 报告、`_work_snapshot`、`_memory_api` 与最终 API 比对断言全部保留。
8. **真实残留处理原则**：本轮未改产品；若同版 CI 发现真实残留，先留证反馈，不改产品。
9. **CI 可见性**：本地无预置环境，专项、083F/094F3/095F2 回归、同版非 live 双 job 均未本地实跑，全部标“未核实”，交同版 CI；skip 不计通过。
10. **扫描与空白**：累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（只报命中数）。
