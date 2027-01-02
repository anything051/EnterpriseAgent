# EA-110 交接：原文回查点击绑定一致性

- 任务卡：EA-110-source-read-binding（依赖 EA-109F-evidence-navigation-fixes）
- 分支：`sol/ea-110-source-read-binding`
- 基准（卡面 `base:`）：`3a53542a7ad5571080bcf6a5d06ce0dd6ea150a9`
- 状态：已实现一次性原文点击绑定意图、专项合成 AppTest、演示文档与文档契约同步；本地无预置依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未改后端、权限、依赖、CI 或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **复现与静态核查（`ui.py::_show_evidence` 原实现）**：
   - 核查全部 3 个调用点：`show_tool_trace` 当前选中调用依据、`_show_sections` 重复证据项分支、`_show_sections` 普通章节分支；三者原先均以 `source-{key_prefix}` 作为按钮 key，点击后的重跑直接读取当前 `document` 的 `source_id` / `version_id` / `unit_id`。
   - 由于章节区与调用区的 `key_prefix` 只由 `key_hash` 与位置序号构成，若同一运行同一展示位置在“旧页面渲染”与“点击重跑”之间换版（例如线程模式每次重跑重新拉取 runs，服务端同 `run_id` 同位置文档定位变化），旧按钮点击会读到用户未选的新版本。属于静态可复现风险，不是已确认线上故障；合成 AppTest 的换版点击与请求日志回归用于锁定修复后的拒绝读取行为。
2. **一次性点击绑定（`src/enterprise_rag/apps/enterprise_agent/ui.py`）**：
   - 新增 `SOURCE_READ_PREFIX`、`SOURCE_READ_INVALIDATED_MESSAGE`、`_source_read_binding`、`_queue_source_read`、`_clear_source_read_state`。
   - 原文按钮改为 `st.button(..., on_click=_queue_source_read, args=(intent,))`，不再在按钮返回值分支内直接请求；按钮 key 仍为 `source-{key_prefix}`，未写入原文、令牌或真实标识。
   - 点击时回调保存一次性意图 `{key_hash, key_prefix, binding}`；`binding` 为 SHA-256 指纹，覆盖身份、会话、运行、`scope`、`report_id`、展示位置（`key_prefix`）、`source_id`、`version_id`、`unit_id` 与证据项指纹（`_evidence_fingerprint(item)`），意图中不保存原文、令牌或原始标识。
   - 重跑时 `_show_evidence` 仅在当前同展示位置计算出的 `binding` 与意图完全一致时执行一次 `GET /agent/sources/...`；不一致、定位缺失或位置消失时不请求任一原文、不展示旧内容、不自动重试，并提示“原文定位或页面状态已变化，未读取原文；请重新确认当前项后再点击“读取完整原文单元”。”。意图在消费或本轮结束时清除，用户再次点击当前项会绑定当前内容并正常读取。
   - `show_report` 在章节区与调用区渲染结束后清理未消费的原文意图并提示失效；`main()` 的 `finally` 增加 `_clear_source_read_state()`，保证普通刷新、自动重跑或异常退出后不残留待读意图。
   - 原 `_show_evidence` 的 403/超时本地失败提示、缺定位提示、重复证据标识提示与独立读取行为均保留。
3. **专项回归（`tests/unit/test_source_read_binding.py`）**：
   - 覆盖：章节区同位置同 ID 换版、调用区同位置同 ID 换版、章节区与调用区合法重复展示互不串用、重复证据项独立读取、章节重排失效、展示位置移出失效、运行移出窗口失效、缺定位失效与恢复后可读、换身份/会话失效、403 本地失败不自动重试、普通刷新不自动读取、意图仅保存指纹不泄漏原始标识/原文/令牌，以及 `_source_read_binding` 对身份/会话/运行/位置/定位/内容指纹的敏感性。
4. **演示与文档契约同步**：
   - `docs/enterprise_agent_demo.md` 三分钟演示第 4 步补充失效提示说明，并新增“原文回查点击绑定一致性（EA-110）”章节。
   - `tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_source_read_binding` 锁定演示说明与回归文件存在。
5. **未改动**：未改后端、API、权限、数据库、依赖、CI、其他测试；未新增 `st.rerun()`、额外请求或缓存；未触 holdout，未下载运行公开集，EA-036 未动。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py::main` → `_render_workbench` → `show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence`。
- 点击链：`st.button("读取完整原文单元", key=f"source-{key_prefix}", on_click=_queue_source_read, args=(intent,))` → 回调写 `st.session_state["source-read-<key_hash>"]` → 重跑时 `_show_evidence` 读取并弹出意图 → 重新计算 `_source_read_binding` → 一致则 `request(token, "GET", f"/agent/sources/{source_id}/{version_id}/{unit_id}")`，不一致则 `st.warning(SOURCE_READ_INVALIDATED_MESSAGE)` 且不请求。
- 展示位置：报告章节区为 `{key_hash}-{index}` 或重复证据项 `{key_hash}-{index}-{dup_index}`；调用区为 `{key_hash}-call-{order}`；各自独立绑定，互不消费对方意图。
- 清理链：`show_report` 末尾清理本轮未消费意图；`main` 的 `finally` 调用 `_clear_source_read_state()`；`_clear_evidence_state` / `_clear_identity_state` / `_clear_thread_state` 仍通过既有 `source-` 前缀清理同时清除原文意图。

## 3. 技术决策

- 采用“渲染时绑定 + 回调一次性意图 + 重跑校验”的现有 EA-109 导航模式，而不是在按钮内直接比较上一次渲染数据：Streamlit 点击回调天然携带渲染时参数，可在重跑前把用户看到的位置与定位固定下来；重跑时再与最新报告比对，避免使用当前文档直接取数。
- `binding` 只保存 SHA-256 指纹，不保存原始 `source_id` / `version_id` / `unit_id`、令牌、原文或真实业务标识；既满足绑定校验，也避免把敏感形状放进可见键或新增缓存。决策由 AI 提出（工程实现细节）。
- 失效时保守拒绝读取且不自动重试，用户重新点击当前项即可恢复；不引入额外 `st.rerun()`、不新增请求、不改后端与权限。
- 保留 `source-{key_prefix}` 按钮 key 不变，避免影响既有测试对可见键与状态键的断言。

## 4. 运行与测试

| 检查 | 结果 | 说明 |
|---|---|---|
| `python3 -c "import ast; ..."` | `AST_OK` | 对 `ui.py`、`test_source_read_binding.py`、`test_demo_docs_contract.py` 做语法解析，非运行测试 |
| `git diff --check` | 退出 0 | 无空白/冲突标记问题 |
| 新增行敏感形状扫描（含未跟踪测试文件） | 0 命中 | 正则覆盖 `sk-`、`xox*`、`Bearer` 后 12+、password/secret/api_key/access_token 赋值；共扫描 628 行新增内容 |
| 本地 pytest / AppTest（专项、原文、定位、记忆回归） | **本地未验证（未核实）** | 工作区无 `.venv`；系统 Python 无 `streamlit`/`pytest` 等依赖；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 同版非 live 双 job（`test` 与 `release-containers`） | **未本地触发（待 runner 推送后 CI）** | 本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 服务 | **未验证** | 本卡仅离线合成 AppTest 与静态检查 |

- 预期行为（未实测，待 CI 核实）：正常显式点击恰好 1 次原文 GET；普通刷新不新增 GET 且不保留上次原文；失效点击 0 次原文 GET；EA-109 四步 12 GET 与两轮 48 次基线因未新增请求/重跑且基线不点击原文按钮而保持不变。
- 说明：本卡未在本地复现任何 pytest 输出；若 CI 暴露 AppTest 行为与静态推导不一致，以同版 CI 输出为准并如实更正，不调参续命。

## 5. 问题与风险

- 本地无依赖环境，新增测试未实跑；尤其需 CI 验证 Streamlit `on_click` 回调参数在点击重跑时确实取自上一轮渲染（与 EA-109 导航按钮同机制，静态判断成立）。
- 绑定采用证据项指纹，报告同位置证据项任何字段变化都会保守失效；这是有意的“最新内容与绑定一致才读”取舍，可能让用户在服务端轻微字段变化后需要重新点击一次。
- `show_report` 末尾会清理所有原文待读意图，若未来在同一脚本运行中渲染多个报告，需要重新评估该清理位置。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_source_read_binding` / `_queue_source_read` / `_show_evidence` 与 `show_report` 末尾清理逻辑。
2. 在已备环境运行：`pytest -q tests/unit/test_source_read_binding.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_evidence_navigation_reruns.py` → `tests/unit/test_workbench_scenarios.py` → `tests/unit/test_inventory_coverage_replay.py` → 记忆与全量非 live。
3. 适合用户亲自做的小改动：在专项测试里把换版后的第二次点击删掉，观察“必须重新确认当前项”的失败提示；把 `binding` 中的 `thread` 去掉观察换会话反例失败；核对 EA-109 四步 12 GET 与两轮 48 次基线未受本卡影响。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 定位并修复 `_show_evidence` 原文按钮换版读取风险；新增一次性点击绑定意图与指纹校验；补专项合成 AppTest、演示文档章节与文档契约；完成 AST/diff/敏感形状自查并写本交接 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_source_read_binding.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与原文/定位/记忆回归，核对同版 CI 双 job 与基线请求数，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：`ui.py` 新增 `SOURCE_READ_PREFIX`/`SOURCE_READ_INVALIDATED_MESSAGE`/`_source_read_binding`/`_queue_source_read`/`_clear_source_read_state`；`_show_evidence` 改为回调一次性意图，绑定身份、会话、运行、展示位置、文档定位与证据指纹，最新内容一致才读一次原文，失效不请求、不展示旧内容、不自动重试；`show_report` 与 `main` 清理未消费意图。新增 `tests/unit/test_source_read_binding.py`，同步 `docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`，新增本交接。未改后端、权限、依赖或 CI。
- **证据（测试输出与关键数字）**：base `3a53542a7ad5571080bcf6a5d06ce0dd6ea150a9`；`AST_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中（628 行）。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**，以 runner 推送后同版 CI 为准。
- **风险与未核实项**：本地无预置依赖环境未实跑新增与既有回归；`on_click` 回调参数取自上轮渲染的机制与 EA-109 导航一致但待 CI 实跑确认；证据项指纹变化会保守失效；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
