# EA-111 交接：制度原文响应一致性

> 注：本文件记录 EA-111 原始交付。EA-111F 退修已取消非 UUID 字符串回退，并要求响应正文不可按严格 UTF-8 编码时保守拒绝；当前行为以 `docs/handoff/EA-111F-source-response-fixes.md` 与最新代码为准。

- 任务卡：EA-111-source-response-consistency（依赖 EA-110-source-read-binding）
- 分支：`sol/ea-111-source-response-consistency`
- 基准（卡面 `base:`）：`5563782fb1f74048b28e615b706a93732d359d1c`
- 状态：已实现企业工作台成功原文响应的定位与完整单元摘要核对，补齐合成 AppTest、既有仅返回 `source_text` 的成功替身、演示文档与文档契约；本地无预置依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未改后端、权限、共享契约、依赖、CI 或数据；未合并 main、未推送。

## 1. 本阶段实际实现

1. **真实契约与摘要口径核查**：
   - `src/enterprise_rag/core/documents.py::SourceView` 含 `document_id`、`version_id`、`unit_id`、`parser_profile_id`、`source_text`、`text_sha256` 等字段；FastAPI 返回时 UUID 字段序列化为标准小写带连字符字符串。
   - 存储端 `src/enterprise_rag/adapters/postgres.py::source` 直接读取 `rag.source_units.text_sha256`；写入/比较使用 `documents.py::text_hash`，即对完整单元 `source_text` 按 UTF-8 计算 SHA-256 小写十六进制摘要，与检索片段 `Evidence.content_hash`（仅对片段 `content` 计算）不是同一口径。
   - 企业 `/agent/sources/{document_id}/{version_id}/{unit_id}` 路由由 `BusinessTools.policy_source` 返回真实 `SourceView`；当前 base 未发现受支持的旧服务契约冲突。
2. **显示前核对（`src/enterprise_rag/apps/enterprise_agent/ui.py`）**：
   - 新增 `SOURCE_RESPONSE_UNVERIFIED_MESSAGE`、`_same_source_locator_id`、`_verified_source_text`。
   - `_show_evidence` 成功读取原文后、`st.text` 之前调用 `_verified_source_text`：要求响应为字典且 `document_id`、`version_id`、`unit_id`、`source_text`、`text_sha256` 均为字符串；三项定位与点击请求一致（UUID 按 UUID 语义比较，非 UUID 合成标识按字符串精确比较）；使用 `text_hash(source_text)` 复算完整单元摘要并与 `text_sha256` 精确比较。
   - 缺字段、类型异常、任一 UUID/定位错配、摘要不符或正文变动时，不显示原文或内部值，只提示“原文响应与请求定位或摘要不一致，无法核对，未显示原文。”；不回退旧内容、不重试、不新增请求。
   - 正常路径保留中文多行原文显示；空正文仍走既有“未返回原文内容。”分支。核对只证明本次响应与请求定位/摘要自洽，不宣称为来源真实性验证。
3. **既有替身按真实契约补齐**：
   - `tests/unit/test_workbench_evidence.py` 新增 `_source_response`，默认与自定义成功替身返回完整 `SourceView` 字段（含三项 UUID/标识、`text_sha256`、`parser_profile_id`、分页与段落字段）。
   - 同步 `tests/unit/test_source_read_binding.py`、`tests/unit/test_workbench_scenarios.py`、`tests/unit/test_workbench_trace.py` 的成功替身；保留 403/404、失效点击 0 次、显式点击 1 次、刷新不重取与 EA-109 四步 12 条 GET / 两轮 48 次基线原意。
4. **EA-111 专项回归（`tests/unit/test_source_response_consistency.py`）**：
   - 覆盖章节区与调用区正常中文多行原文、真实 UUID 表示、`document_id`/`version_id`/`unit_id` 三项分别错配、调用区错配、缺字段与错误类型、错误摘要、摘要后正文变动、章节/调用重复位置隔离（拒绝文本不泄漏）、404 本地失败且不重取。
   - 所有拒绝用例使用可区分的合成文本并断言不泄漏；正常路径断言显式点击 1 次 GET、刷新不再请求且不保留原文。
5. **演示与文档契约**：
   - `docs/enterprise_agent_demo.md` 三分钟演示第 4 步补充响应核对说明，并新增“原文响应一致性核对（EA-111）”章节。
   - `tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_source_response_consistency`。
6. **未改动**：未改后端、API、权限、共享契约、数据库、依赖、CI、其他项目文件；未触 holdout，未下载运行公开集，EA-036 未动。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py::main` → `_render_workbench` → `show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence`。
- 原文读取链：显式点击 `读取完整原文单元` → EA-110 一次性意图绑定校验 → `request(token, "GET", f"/agent/sources/{source_id}/{version_id}/{unit_id}")` → `_verified_source_text(reply, source_id=..., version_id=..., unit_id=...)` → 通过则 `st.text(source_text)`，不通过则 `st.warning(SOURCE_RESPONSE_UNVERIFIED_MESSAGE)`。
- 后端只读链未变：`api.py::source` → `BusinessTools.policy_source` → `RAGService.store.source`（`PostgresStore.source`）→ `SourceView`。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 依据与局限 | 提议/确认 |
|---|---|---|---|---|
| 定位比较 | UUID 可解析时按 UUID 语义比较，否则按字符串精确比较 | 直接字符串比较；或强制所有 ID 必须为 UUID | 真实契约 UUID 序列化为标准字符串，语义比较兼容大小写/连字符差异；合成测试仍可用非 UUID 标识。局限：非 UUID 合成标识仅精确匹配。 | AI 工程决定，待审查 |
| 摘要口径 | 复用 `documents.text_hash(source_text)` 精确比较 | 直接使用响应 `text_sha256` 而不复算；或用检索片段 `content_hash` | 任务要求按完整单元摘要口径复算返回原文；复用既有函数避免口径漂移。局限：仅证明响应正文与响应摘要自洽，不证明来源真实性。 | AI 工程决定，待审查 |
| 失败展示 | 单独 `st.warning` 提示无法核对，不显示原文/内部值 | 回退到旧原文、自动重试或展示原始响应字段 | 任务明确不回退、不重试、不泄漏内部值；避免把自洽误称为真实性验证。 | 按任务卡约束 |

## 4. 运行与测试

| 项目 | 结果 | 说明 |
|---|---|---|
| `python3` AST 解析（`ui.py` 与全部改动/新增测试文件） | `AST_OK` | 仅语法解析，非运行测试 |
| `git diff --check` | 退出 0 | 无空白/冲突标记问题 |
| 新增行敏感形状扫描（含未跟踪测试文件与本交接） | 0 命中 | 正则覆盖 `sk-`、`xox*`、`Bearer` 后 12+、password/secret/api_key/access_token 赋值；共扫描 502 行新增内容 |
| `python3 -c "import pytest, streamlit"` | `ModuleNotFoundError: No module named 'pytest'` | 系统 Python 3.15.3 无项目依赖；工作区无 `.venv`；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 本地 pytest / AppTest（专项、原文、定位、记忆回归） | **本地未验证（未核实）** | 无预置依赖环境；未执行任何 pytest 命令 |
| 同版非 live 双 job（`test` 与 `release-containers`） | **未本地触发（待 runner 推送后 CI）** | 本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 服务 | **未验证** | 本卡仅离线合成 AppTest 与静态检查 |

- 预期行为（未实测，待 CI 核实）：正常显式点击恰好 1 次原文 GET；失效点击 0 次原文 GET；普通刷新不重取；403/404 与超时只显示本地失败提示且不自动重试；EA-109 四步 12 条 GET 与两轮 48 次基线不变。
- 说明：本卡未在本地复现任何 pytest 输出；若 CI 暴露 AppTest 行为与静态推导不一致，以同版 CI 输出为准并如实更正，不调参续命。

## 5. 问题与风险

- 本地无依赖环境，新增与既有测试未实跑；需 CI 验证全部合成 AppTest 与既有回归。
- 核对采用精确摘要比较：响应 `text_sha256` 若为不同大小写或带空白会按不一致拒绝；这是按现有 `text_hash` 口径的严格取舍。
- 核对只覆盖企业工作台显示前检查，不改后端；若未来服务契约变更（如字段重命名或摘要口径调整），需同步更新核对逻辑与测试替身。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_verified_source_text` / `_same_source_locator_id` / `_show_evidence`，以及 `tests/unit/test_source_response_consistency.py`。
2. 在已备环境运行：`pytest -q tests/unit/test_source_response_consistency.py` → `tests/unit/test_source_read_binding.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_evidence_navigation_reruns.py` → `tests/unit/test_workbench_scenarios.py` → `tests/unit/test_inventory_coverage_replay.py` → 记忆与全量非 live。
3. 适合用户亲自做的小改动：在专项测试里把某一错配响应改为正确摘要，观察仅该项恢复可读；把 `_verified_source_text` 的摘要比较去掉，观察正文变动反例失败；核对正常中文多行原文在页面与 `_rendered_text` 中的显示差异。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 核查 `SourceView`/存储摘要/UUID 表示；实现企业工作台成功原文响应的三项定位与完整单元摘要核对；补齐既有成功替身；新增 EA-111 专项合成 AppTest、演示文档章节与文档契约；完成 AST/diff/敏感形状自查并写本交接 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_source_response_consistency.py`、`tests/unit/test_source_read_binding.py`、`tests/unit/test_workbench_evidence.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与原文/定位/记忆回归，核对同版 CI 双 job 与基线请求数，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：`ui.py` 新增 `SOURCE_RESPONSE_UNVERIFIED_MESSAGE`、`_same_source_locator_id`、`_verified_source_text`，成功读取原文后按请求三项定位与 `text_hash(source_text)` 完整单元摘要核对，缺失/类型异常/错配/摘要不符/正文变动只提示无法核对且不显示原文、不回退、不重试；补齐 `test_workbench_evidence.py`、`test_source_read_binding.py`、`test_workbench_scenarios.py`、`test_workbench_trace.py` 的仅 `source_text` 成功替身；新增 `tests/unit/test_source_response_consistency.py`；同步 `docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`；新增本交接。未改后端、权限、共享契约、依赖或 CI。
- **证据（测试输出与关键数字）**：base `5563782fb1f74048b28e615b706a93732d359d1c`；`AST_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中（502 行）；系统 Python 导入 `pytest` 失败（`ModuleNotFoundError`），工作区无 `.venv`。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**，以 runner 推送后同版 CI 为准。
- **风险与未核实项**：本地无预置依赖环境未实跑新增与既有回归；UUID 语义比较与精确摘要比较为 AI 工程决定，待审查；核对仅证明响应与请求自洽，不代表来源真实性验证；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
