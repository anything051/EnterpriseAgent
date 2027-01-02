# EA-109 交接：证据定位去额外 rerun（离线合成）

- 任务卡：EA-109-evidence-navigation-reruns（依赖 EA-108F-threshold-evidence-replay-fixes）
- 分支：`sol/ea-109-evidence-navigation-reruns`
- 基准（卡面 `base:`）：`8e93860537bf4a395a18cf14952cf255b35c78cc`
- 状态：产品代码、专项测试、合成 AppTest 反例、演示与文档契约、本交接已完成；本地仅做语法、纯函数空桩自测、文档静态、`git diff --check` 与敏感形状扫描；本地无预置 Python 环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，pytest/AppTest 与同版 CI 双 job 未在本地验证，待 runner 推送后实跑。

## 1. 本阶段实际实现

1. **两个定位按钮改为一次性回调意图（`src/enterprise_rag/apps/enterprise_agent/ui.py`）**：
   - 新增 `EVIDENCE_NAV_PREFIX = "evidence-nav-"`、`_evidence_fingerprint`、`_evidence_navigation_intent`、`_queue_evidence_navigation`、`_resolve_evidence_navigation`、`_consume_evidence_navigation`、`_clear_other_evidence_navigation`、`_clear_evidence_navigation_state`。
   - “定位对应调用”“定位对应章节”由“点击后改选中状态再 `st.rerun()`”改为 `on_click=_queue_evidence_navigation`，点击只触发一次脚本运行。
   - `show_report` 在 `_sync_evidence_focus`、`_show_sections`、`show_tool_trace` 之前消费意图：核对 `key_hash`、`scope`、`report_id`、身份（token 摘要）、会话、运行、证据项指纹、调用步骤指纹、章节指纹、`evidence_id` 双向一致与 `evidence_links` 唯一双向匹配；不直接沿用旧索引。`to_section` 还要求当前调用选择仍为来源调用。
   - 任一核验失败（重排、目标缺失、同 ID 换证据、绑定歧义、身份/会话/运行不匹配、当前选择变化）不跳转并清除该报告的 `section-focus-*`；`to_call` 成功时写入 `trace-call-*` 并清除章节焦点；`to_section` 成功时写入 `section-focus-*`。意图在消费时立即 `pop`，`main()` 结束时再兜底清空；切换身份/线程/运行与证据状态清理均包含该前缀。
   - 意图只保存哈希、局部标识、索引与上下文（`direction`、`key_hash`、`scope`、`report_id`、`identity`、`thread`、`run_id`、`evidence_id`、三类指纹），不保存原始报告、凭据或问题。
   - 未改业务接口、角色权限、数据读取范围、缓存、请求路径或写入；保留单报告、历史、销售回查、记忆定位和重试导航原语义。
2. **EA-108 四步固定基线计数改为 3/3/3/3（`tests/unit/test_inventory_coverage_replay.py`）**：
   - 新增 `_assert_single_read_window`，逐步断言四次逻辑操作（选 B200、定位对应调用、定位对应章节、记忆卡定位 A100 超时）各只发一次 `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/<当前会话>/runs`。
   - 合计从 6 遍渲染 × 3 = 18 条 GET 改为 4 遍渲染 × 3 = 12 条 GET，三类路径各 4 次；直读取证仍单列且不计入界面请求日志。保留 B200 调用/章节 JSON、焦点展开、旧 A100 回退、工作计数与报告/记忆不变等全部既有断言。
3. **新增合成 AppTest 反例（`tests/unit/test_evidence_navigation_reruns.py`）**：
   - 两个定位按钮各只触发一次只读窗口；定位后改选调用不重复跳转（意图只消费一次）。
   - 意图内容不含原始报告正文、问题、令牌、业务字段或接口值。
   - 换版失效：章节重排、调用重排、目标缺失、同 `evidence_id` 换证据、证据重复歧义、章节重复歧义，两个方向均不跳转且清除旧焦点。
   - 同局部 `evidence_id` 跨报告不串用：run-a 意图切到 run-b 后被丢弃；run-b 的合法定位使用 run-b 自己的调用索引。
   - 切换身份/会话反例：切到制度查阅令牌、切到其他会话后旧意图不应用且清空。
4. **演示与契约同步**：
   - `docs/enterprise_agent_demo.md` 的 EA-108 回查段更新为 EA-109 行为与 4 遍 × 3 = 12 条 GET，注明 EA-108 旧版分母 6 遍 × 3 = 18 条 GET 仅作版本记录；新增定位意图核验与反例说明。
   - `tests/unit/test_demo_docs_contract.py` 断言新分母、逐步 3/3/3/3、旧版分母版本注记与意图/反例文案；其余既有断言未放松。
5. 未改 CI、依赖、后端、权限或数据；未下载或运行公开集、未触 holdout；EA-036 未动；未合并 main、未推送。

## 2. 入口和调用链

- 界面入口：`show_report` → `_consume_evidence_navigation` → `_sync_evidence_focus` → `_show_sections`（“定位对应调用”按钮）/ `show_tool_trace`（“定位对应章节”按钮）。
- 回调链：按钮 `on_click=_queue_evidence_navigation` → 写入 `st.session_state["evidence-nav-<key_hash>"]` → 同一轮脚本 `show_report` 在渲染前 `_consume_evidence_navigation` → `_resolve_evidence_navigation`（`evidence_links` + 指纹/上下文核验）→ 写入 `trace-call-*` / `section-focus-*`。
- 清理链：`_clear_evidence_state`、`_clear_identity_state`、`_clear_thread_state`、销售来源导航清理与 `main()` 兜底均清理 `evidence-nav-`；`show_report` 清理其他报告的遗留意图。
- 专项测试入口：`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay` 的 EA-108/109 段；新增 `tests/unit/test_evidence_navigation_reruns.py`。
- 文档契约入口：`tests/unit/test_demo_docs_contract.py::test_demo_describes_threshold_evidence_replay`。

## 3. 技术决策

- **回调意图替代额外 `st.rerun()`**：参考既有重试导航 `_queue_retry_navigation`，回调在脚本运行前写入意图，脚本渲染前消费，从而每次定位只执行 1 遍脚本（3 条只读 GET），避免原先“点击运行 1 遍 + `st.rerun()` 再运行 1 遍”的 6 条 GET。
- **按指纹与上下文核验，不沿用旧索引**：意图保存调用步骤、章节与证据项的 SHA-256 指纹及 `scope`/身份/会话/运行；消费时用最新报告重新计算 `evidence_links` 并核对双向唯一绑定。任何报告换版、重排、目标缺失、同 ID 换证据或歧义都会使核验失败，从而不跳转并清除旧焦点。
- **不增加常规渲染的解析次数**：意图由 `_show_sections` / `show_tool_trace` 已计算好的 `links` 构造，不额外调用 `evidence_links`；只有存在待消费意图时才在消费阶段调用一次 `evidence_links` 复核最新报告。
- **失效保守处理**：换版时宁可失效不跳转，也不按旧索引或猜测的新位置跳转；切换身份/线程/运行时同时清空意图与旧焦点，避免残留。
- 决策由 AI 提议并在任务卡范围内实施；用户仅确认范围方向，未亲自改代码或运行测试。

## 4. 运行与测试

| 项目 | 结果 | 证据/说明 |
|---|---|---|
| base 核对 | 通过 | `git rev-parse HEAD` = `8e93860537bf4a395a18cf14952cf255b35c78cc`，与卡面一致；分支 `sol/ea-109-evidence-navigation-reruns` |
| Python 语法编译 | 通过 | `python3 -m py_compile` 覆盖 `ui.py`、`test_inventory_coverage_replay.py`、`test_evidence_navigation_reruns.py`、`test_demo_docs_contract.py`，退出 0（CPython 3.13.13） |
| 纯函数空桩自测 | 通过 | 本机 CPython 3.13.13，空桩 `streamlit`/`contracts`/`tools` 后直接调用真实 `_evidence_navigation_intent`、`_resolve_evidence_navigation`、`_consume_evidence_navigation`：双向有效解析、5 类上下文不匹配、章节/调用重排、目标缺失、同 ID 换证据、证据/章节歧义、意图只消费一次、无效清焦点、缺少选择键均符合预期，输出 `PURE_FUNCTION_CHECK_OK` |
| 文档段静态核对 | 通过 | 读取 `docs/enterprise_agent_demo.md` EA-108 段并核对新增契约字符串，输出 `DOC_SECTION_CHECK_OK` |
| `git diff --check` | 通过 | 退出 0 |
| 新增行敏感形状扫描 | 0 命中 | 对全 diff 新增行、新增测试与交接文件共 864 行扫描凭据形状正则（`sk-` 后 16+、`gh[pors]_`、`AKIA`、私钥头、`xox`、`Bearer` 后 12+、password/secret/api_key/access_token 字面量赋值），命中数 0 |
| pytest / AppTest 专项与回归 | **本地未验证** | 无预置 `.venv`，系统 Python 无 `streamlit`/`pytest`/`bm25s` 等项目依赖；按硬约束未建/未装/未同步、未裸跑 `uv run`；交同版 CI 实跑 |
| 同版非 live 双 job | **未触发（待 runner）** | 本地不能推送；`test`（`uv run --locked --extra course --extra agent pytest -m 'not live'`）与 `release-containers` 待 runner 推送后的同版 CI |
| 真实浏览器 / 模型 / 库存服务 | **未验证** | 本卡仅离线合成，无对应服务 |

## 5. 问题与风险

- 本地无预置依赖环境，新增回调意图与合成 AppTest 反例未本地实跑；以同版 CI 结果为准。
- 既有调用定位/记忆定位/销售回查/重试导航测试均通过点击按钮验证状态；本次改为回调后在同一次脚本运行内消费，预期状态一致，但仍需 CI 实跑确认所有相关回归。
- 新增 AppTest 测试依赖 `test_workbench_trace.FakeWorkbenchAPI` 与 `_report` 夹具；若夹具接口后续变化需同步维护。
- 意图失效采用保守不跳转策略；若产品希望“换版后按新绑定自动跟随”，需另行评审，不在本卡范围。
- 未运行公开集或 holdout，未下载数据，EA-036 未动。

## 6. 后续接手

1. 先读本文件、`tests/unit/test_evidence_navigation_reruns.py` 与 `docs/enterprise_agent_demo.md` 的 EA-108/109 段，再读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_evidence_navigation_intent` / `_resolve_evidence_navigation` / `_consume_evidence_navigation`。
2. 在已备环境按顺序运行：`test_evidence_navigation_reruns.py` → `test_inventory_coverage_replay.py` → 调用定位/重试导航/记忆定位/销售回查回归 → 同版非 live 全量。
3. 适合用户亲自做的小改动：把合成报告中的 `ev-stock-shared` 改成另一字符串并确认跨报告隔离测试仍成立；在 `_reorder_sections` 反例中只交换两个非库存章节，观察库存定位仍按新索引核验；调整 `_expected_window` 计数断言并复跑专项核对 3/3/3/3。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 实现一次性回调意图与渲染前核验、移除两个定位按钮的额外 `st.rerun()`、更新 EA-108 四步分母为 3/3/3/3 = 12、补合成 AppTest 换版失效/切换/同 ID 跨报告反例、同步演示与文档契约、写本交接、完成语法/纯函数/文档静态/diff/敏感形状自查 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_coverage_replay.py`、`tests/unit/test_evidence_navigation_reruns.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后按第 6 节在已备环境复现专项与回归、核对同版 CI 双 job，并独立完成至少一项小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：`ui.py` 将“定位对应调用”“定位对应章节”改为一次性 `on_click` 意图，在最新报告渲染前核验身份/会话/运行/来源与唯一双向绑定后应用，不沿用旧索引；无效或换版时不清跳并清旧焦点；意图只消费一次且不存原始报告/凭据/问题；清理逻辑覆盖身份/线程/运行切换。`test_inventory_coverage_replay.py` 将 EA-108 四步逐步断言为 3/3/3/3、合计 18→12，保留全部既有断言；新增 `test_evidence_navigation_reruns.py` 覆盖换版失效、切换与同局部 ID 跨报告反例；同步演示与契约并保留 EA-108 旧版 18 条分母版本注记。未改业务/权限/请求/缓存/CI/依赖。
- **证据（测试输出与关键数字）**：base `8e93860537bf4a395a18cf14952cf255b35c78cc` 一致；`py_compile` 全部退出 0；纯函数空桩自测 `PURE_FUNCTION_CHECK_OK`；文档段静态核对 `DOC_SECTION_CHECK_OK`；`git diff --check` 退出 0；全 diff 新增行、新增测试与交接文件共 864 行敏感形状扫描 0 命中；界面分母按新实现为 4 遍渲染 × 3 = 12 条 GET（逐步 3/3/3/3），旧版 EA-108 为 6 遍 × 3 = 18 条（仅版本记录）。本地 pytest/AppTest 专项与回归、同版非 live 双 job、真实浏览器/模型/库存服务均**未本地验证（未核实）**，以 runner 推送后的同版 CI 为准。
- **风险与未核实项**：本地无预置环境未运行 pytest/AppTest，回调消费与既有定位/记忆/销售/重试回归的兼容性待 CI 实跑确认；新增 AppTest 依赖既有合成夹具；未发现真实错绑（仅纯函数与静态走查）；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
