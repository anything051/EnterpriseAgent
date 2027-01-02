# EA-111F 交接：原文响应核对退修

- 任务卡：EA-111F（EA 技术负责人 20270102T081212Z RETURN 信范围，累计对 main `5563782f`）
- 分支：`sol/ea-111f-source-response-fixes`
- 基准（卡面 `base:`）：`45e09b9dbf47b9775d7ff62f875793f81c6de037`（EA-111 候选，终审退修，未合并）
- 状态：已按退修意见取消生产代码中的非 UUID 字符串回退、补充不可编码正文的保守拒绝、更新成功读取替身为固定合成 UUID，并新增真实 `SourceView` JSON 成功响应与同值非法字符串反例；本地无 pytest/streamlit 依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未改后端、权限、共享契约、依赖、CI 或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **三项定位仅按 UUID 值相等（`src/enterprise_rag/apps/enterprise_agent/ui.py`）**：
   - `_same_source_locator_id` 删除“解析失败则回退字符串相等”的测试兼容分支；任一值非非空字符串或不可解析为 UUID 时直接返回 `False`。
   - `document_id`、`version_id`、`unit_id` 三项均须可解析并按 `UUID(...)` 值相等；合法大小写表示仍视为相等。
2. **不可编码正文保守拒绝（同文件）**：
   - `_verified_source_text` 在调用 `text_hash(source_text)` 时捕获 `UnicodeEncodeError` 并返回 `None`；JSON 解码成功但含孤立代理码位的正文沿用统一提示 `SOURCE_RESPONSE_UNVERIFIED_MESSAGE`，不替换字符、不泄漏原文或堆栈、不重试、不新增请求。
3. **成功读取替身与专项测试**：
   - `tests/unit/test_workbench_evidence.py`、`tests/unit/test_source_read_binding.py` 中涉及成功原文读取的合成路径与替身改为固定合成 UUID（`aaaaaaaa-...`/`bbbbbbbb-...`/`cccccccc-...`、`dddddddd-...`/`eeeeeeee-...`/`ffffffff-...`、`11111111-...`/`22222222-...`/`33333333-...`、`44444444-...`/`55555555-...`/`66666666-...`）；403/404、超时、缺定位等非成功路径与未触发成功读取的场景/追踪测试保持不动。
   - `tests/unit/test_source_response_consistency.py` 至少一组成功响应改由真实 `SourceView` 构造并经 `model_dump_json()` 序列化为 HTTP JSON 响应；三项错配分别使用三个不同合法 UUID（`77777777-...`/`88888888-...`/`99999999-...`）；新增同值非法字符串直接校验与 AppTest 反例；新增孤立代理码位反例并断言统一提示、无原文/堆栈泄漏、显式点击 1 次 GET、刷新不重取。
4. **演示与交接同步**：
   - `docs/enterprise_agent_demo.md` 第 4 步及“原文响应一致性核对（EA-111 / EA-111F）”章节更新为 UUID 值相等、拒绝同值非法字符串与不可编码正文保守拒绝。
   - `tests/unit/test_demo_docs_contract.py::test_demo_describes_source_response_consistency` 同步新措辞与代码符号断言。
   - `docs/handoff/EA-111-source-response-consistency.md` 顶部加注说明 EA-111F 已取代其非 UUID 字符串回退描述；本文件为 EA-111F 新交接，不覆盖既有文件。
5. **未改动**：未改后端 `api.py`、`core/documents.py`、`core/citations.py`、共享契约、依赖、CI、数据；未触 holdout，未下载运行公开集，EA-036 未动。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py::main` → `_render_workbench` → `show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence`。
- 原文读取链：显式点击 `读取完整原文单元` → EA-110 一次性意图绑定校验 → `request(token, "GET", f"/agent/sources/{source_id}/{version_id}/{unit_id}")` → `_verified_source_text(reply, source_id=..., version_id=..., unit_id=...)`。
- 核对链：响应字段类型检查 → `_same_source_locator_id` 三项 UUID 值相等（失败即拒绝）→ `text_hash(source_text)`（`UnicodeEncodeError` 即保守拒绝）→ 与响应 `text_sha256` 精确比较 → 通过 `st.text(source_text)`，否则 `st.warning(SOURCE_RESPONSE_UNVERIFIED_MESSAGE)`。
- 后端只读链未变：`api.py::source` → `BusinessTools.policy_source` → `RAGService.store.source`（`PostgresStore.source`）→ `SourceView`（三项 UUID 字段）。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 选择依据与局限 | 决策来源 |
|---|---|---|---|---|
| 定位比较 | 三项均必须可解析为 UUID 并按 UUID 值相等；保留大小写等合法表示 | 保留字符串回退；或仅字符串精确比较 | 真实契约三项均为 UUID；回退会让两端同值非法字符串放行，直接字符串比较又会拒绝合法大小写表示。局限：UUID 解析不接受任意非标准占位符。 | 按退修意见 |
| 不可编码正文 | 仅在响应核对处捕获 `UnicodeEncodeError`，返回拒绝并沿用统一提示 | 使用 `errors="replace"`/`surrogatepass`；或让异常上抛 | 不替换字符、不泄漏原文或堆栈、不重试；仅保守拒绝该响应，不扩大改动到后端或共享契约。 | 按退修意见 |
| 合成 UUID | 成功读取替身使用固定合成 UUID；另以真实 `SourceView` 构造并 JSON 序列化一组成功响应 | 继续使用 `doc-source-a` 等占位字符串 | 使成功与错配用例都满足真实 UUID 契约，避免负例仅因夹具非法而“假通过”。 | AI 工程决定，待审查 |
| 文档同步 | 新交接 + EA-111 顶部取代注 + 演示与文档契约同步 | 覆盖 EA-111 旧交接 | 保留阶段历史可追溯，同时避免旧描述误导当前实现。 | AI 工程决定，待审查 |

## 4. 运行与测试

| 项目 | 结果 | 说明 |
|---|---|---|
| 改动 Python 文件 AST 解析（`ui.py` 与 4 个测试文件） | `AST_OK` | 仅语法解析，非运行 pytest |
| 提取 `ui.py` 中 `_nonempty_str`/`_same_source_locator_id`/`_verified_source_text` 实测辅助函数 | `HELPER_CHECKS_OK` | 覆盖大小写 UUID 相等、不同 UUID 错配、同值非 UUID 拒绝、孤立代理码位拒绝、真实 `SourceView` JSON 往返；非完整 AppTest |
| `git diff --check` | 退出 0 | 无空白/冲突标记问题 |
| 新增行敏感形状扫描（正则覆盖 `sk-`、`xox*`、`Bearer` 后 12+、password/secret/api_key/access_token 赋值） | 0 命中 | 扫描 276 行新增内容（含本交接文件） |
| `python3 -c "import pytest, streamlit"` | `ModuleNotFoundError` | 系统 Python 3.13.13 无项目测试依赖；工作区无 `.venv`；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 本地 pytest / AppTest（专项、原文绑定、证据、演示契约及全量非 live） | **本地未验证（未核实）** | 无预置依赖环境；未执行 pytest |
| 同版非 live 双 job（`test` 与 `release-containers`） | **未本地触发（待 runner 推送后 CI）** | 本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 服务 | **未验证** | 本卡仅离线合成测试与静态/辅助函数检查 |

- 预期行为（未实测，待 CI 核实）：正常显式点击恰好 1 次原文 GET；失效点击 0 次；普通刷新不重取；403/404 与超时只显示本地失败提示且不自动重试；EA-109 四步 12 条 GET 与两轮 48 次基线不变；同值非法字符串与孤立代理码位均走统一提示且不泄漏原文。

## 5. 问题与风险

- 本地无依赖环境，新增与既有 AppTest 未实跑；需同版 CI 验证，尤其是新增 `SourceView` 构造/JSON 响应、同值非法字符串 AppTest 与孤立代理码位 AppTest。
- 定位比较现严格要求三项均可解析为 UUID；若未来测试或契约仍出现非 UUID 来源标识，将被保守拒绝，这是按真实 `SourceView` 契约的预期取舍。
- 摘要比较仍为精确字符串比较（`text_hash` 小写十六进制），大小写或空白差异按不一致拒绝。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件、`docs/handoff/EA-111-source-response-consistency.md` 顶部取代注、`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_same_source_locator_id` / `_verified_source_text`，以及 `tests/unit/test_source_response_consistency.py`。
2. 在已备环境运行：`pytest -q tests/unit/test_source_response_consistency.py` → `tests/unit/test_source_read_binding.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_demo_docs_contract.py` → `tests/unit/test_workbench_api.py` → `tests/unit/test_demo_rehearsal.py` → 全量非 live。
3. 适合用户亲自做的小改动：把专项测试中某一错配 UUID 改回请求 UUID，观察仅该项恢复可读；把 `_same_source_locator_id` 的解析失败分支改回字符串比较，观察同值非法字符串反例失败；把孤立代理码位反例的正文改为正常中文，观察统一提示消失且原文显示。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 取消非 UUID 字符串回退；捕获 `UnicodeEncodeError` 保守拒绝；成功读取替身改固定合成 UUID；新增真实 `SourceView` JSON 成功响应、不同合法 UUID 错配、同值非法字符串与孤立代理码位反例；同步演示与文档契约；完成 AST/辅助函数/diff/敏感形状自查并写本交接 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_source_response_consistency.py`、`tests/unit/test_source_read_binding.py`、`tests/unit/test_workbench_evidence.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与相关回归，核对同版 CI 双 job 与基线请求数，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：`ui.py` 取消 `_same_source_locator_id` 的非 UUID 字符串回退，三项定位均须可解析并按 UUID 值相等（保留合法大小写）；`_verified_source_text` 对严格 UTF-8 不可编码正文（如孤立代理码位）保守拒绝并沿用统一提示，不替换/不泄漏/不重试；成功读取替身改固定合成 UUID；专项测试补真实 `SourceView` JSON 成功响应、不同合法 UUID 错配、同值非法字符串与孤立代理码位反例；同步演示、文档契约与交接。未改后端、权限、共享契约、依赖或 CI。
- **证据（测试输出与关键数字）**：base `45e09b9dbf47b9775d7ff62f875793f81c6de037`；AST `AST_OK`（5 文件）；辅助函数实测 `HELPER_CHECKS_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中；系统 Python 无 `pytest`/`streamlit`，工作区无 `.venv`。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**，以 runner 推送后同版 CI 为准。
- **风险与未核实项**：本地无预置依赖环境未实跑新增与既有 AppTest；非 UUID 定位一律拒绝为按真实 `SourceView` 契约的严格取舍；核对仅证明响应与请求自洽，不代表来源真实性验证；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
