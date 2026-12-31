# EA-097F 库存缺项只读重查提示退修交接（离线合成）

- 任务卡：EA-097F（依赖 EA-097-inventory-requery-guidance；退修 EA-097 候选 `821d4d4805aeca634766222e6551a1acb09c2620`）
- 分支：`sol/ea-097f-inventory-requery-guidance`
- 基准：开工 `git rev-parse HEAD` = `821d4d4805aeca634766222e6551a1acb09c2620`，累计基准 `main` = `ee370929ee82b0e3c80ede1ed8325fe88e1bc87d`（即 HEAD 父提交），均与卡面一致；工作树干净
- 退修信：任务卡引用的 `coordination/ea/messages/20261231T205425Z-EA-097-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文逐项落实
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（提示判定）、`tests/unit/test_inventory_requery_guidance.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`，新增本交接；未改后端、权限、请求，未新增按钮或自动操作，未改依赖、数据、holdout、公开集，EA-036 未动；未合并 main、未推送
- 贡献归属：AI 按退修信修改判定与测试、同步文档契约并做静态自查；未记录用户亲自编写代码、运行命令或复核实验

## 1. 本阶段实际实现

- **退修 1（CI 两例身份不一致）**：`tests/unit/test_inventory_requery_guidance.py` 原从 `test_workbench_api` 引入 `ANALYST_TOKEN`（`ea043-...`），而 `FakeWorkbenchAPI._role`（来自 `test_workbench_memory`）只识别本模块合成身份，导致三处 fake 分析员调用登录后 `app.error`、提示隐藏并非来自目标路径。现统一改用 `test_workbench_memory.ANALYST_TOKEN`（`VIEWER_TOKEN` 原本即来自该模块），不改鉴权；保留 `_open_fake_app` 的“无异常无错误”断言，并在各 fake 用例中显式选中 `会话记录` 的 `run-a1`，确认实际进入受限身份（页面出现“已取得部分结果/缺少依据：库存快照”）、错绑（“报告归属无法核实”）、未生成（“尚未生成报告”）、已完成（“已完成”）路径，不以登录失败证明提示隐藏。
- **退修 2（“持续超时”口径）**：`_inventory_requery_notice` 改为复用 `_retry_identity`、`_strict_retry_attempt`、`_valid_retry_group`、`_retry_reused_flag`：
  - 审计中恰有两条 `inventory_status` 记录，执行键与调用 ID 同组且非空，按序为 `attempt == 1`、`2`，均为 `status == "failed"` + `code == "inventory_timeout"`，非复用（`reused` 为 `False` 或缺失），`evidence_id` 为空；
  - 停止原因与重试计数一致：`stop_reason == "missing_evidence"`、`retries == 1`、`reused_results == 0`（均为严格整数/字符串判定，`bool` 不算整数）；
  - 所有审计步骤先判型再查询集合：`tool`、`status`、`code` 必须为非空字符串后才做白名单/状态查询，避免列表/字典等非可哈希值触发异常；
  - 证据与章节冲突：`evidence` 非列表或含库存证据（`api` 来源、库存接口、库存字段、非字典项）不显示；新增 `_has_inventory_section_conflict` 检查 `sections` 必须为列表、每节 `title/text/evidence_id` 为非空字符串、章节标题不含“库存”、正文不含“安全库存/在库”、章节 `evidence_id` 必须指向已存在的证据；任一不满足不显示；
  - 保留角色 `analyst`、同会话唯一绑定（既有 `show_thread_runs` 校验）、三轮范围与只读无副作用校验。
- **专项测试**：更新正例夹具为完整可信字段（`sections`、`execution_key`、`call_id`、`reused`、`retries`、`reused_results`）；新增单次、三次、重复首试、乱序/跳号、异组执行键/调用 ID、空/缺标识、首试或重试复用、非布尔复用、非法 attempt（bool/str/0/None）、额外成功库存审计、库存步骤带 `evidence_id`、非字典步骤、`tool/status/code` 为列表或字典、矛盾 `stop_reason`、矛盾 `retries`/`reused_results`、库存章节冲突（标题/正文/悬空 evidence_id/缺字段/非列表）等反例；新增含制度章节与制度审计步骤的正例。
- **文档与契约**：`docs/enterprise_agent_demo.md` 的 EA-097 章节由“至少一次库存调用”改为“恰有两条同组库存调用（执行键与调用 ID 一致且非空），按序为第 1、2 次尝试且均为 failed + inventory_timeout（非复用、无关联证据）”，并补充停止原因/重试计数一致、库存章节冲突与各类反例；`tests/unit/test_demo_docs_contract.py` 同步断言并断言章节不含“至少一次”。旧卡交接 `docs/handoff/EA-097-inventory-requery-guidance.md` 顶部加一行指向本退修交接，未改写其历史记录。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项、083F/094F3/095F2/096F2 回归、文档契约与同版非 live 双 job 均未本地实跑，交同版 CI；skip 不计通过。

## 2. 入口和调用链

- 工作台入口：`tests/unit/test_inventory_requery_guidance.py::test_apptest_partial_inventory_shows_scoped_readonly_guidance` 经 `RequeryHarness` 驱动真实 AppTest、进程内 FastAPI 路由、认证、线程归属、会话存储、SQLite 记忆与 LangGraph 图；仅模型规划器、业务工具、RAG 边界与 Redis 限流为合成替身。
- 展示链路：`_render_workbench` → `show_thread_runs`（选中并核验唯一绑定）→ `show_report(..., task=chosen_run["task"], role=role)` → `_show_missing_evidence` → `_overview_scope_notice` → `_inventory_requery_notice` → `st.caption`。
- 判定函数：`_inventory_requery_notice` → `_valid_task_shape` / `_retry_identity` / `_strict_retry_attempt` / `_valid_retry_group` / `_retry_reused_flag` / `_has_inventory_evidence` / `_has_inventory_section_conflict`，只读遍历 `report` 与 `task`，不发起请求、不写会话状态。
- 负例入口：纯函数参数化用例覆盖任务/缺项/状态/角色/审计重试形状/非字符串字段/停止原因/重试计数/证据/章节；`FakeWorkbenchAPI` 用例覆盖查看者角色、报告错绑、未生成报告与已完成报告（均先选中记录进入目标渲染路径）。

## 3. 技术决策

- **采用严格两次同组超时判定**（AI 按退修信决定）：与 083F/096F2 及现有重试契约（同一次库存调用首试 `attempt=1` 与重试 `attempt=2` 共享 `call_id` 与 `execution_key`，最大 2 次）对齐；替代原“至少一次且全部超时”的宽松口径。代价是预算不足只跑一次或复用既有结果的报告不显示提示（安全隐藏），局限是未来重试上限或报告字段变化需同步更新。
- **停止原因限定 `missing_evidence`**（AI 决定）：`permission_denied`/`time_budget`/`call_budget`/`no_tool_calls`/`done` 等与“库存调用首试与重试均超时”矛盾，安全隐藏；若未来合法流程产生其他缺项停止原因，需按契约扩展。
- **章节冲突检查从严**（AI 决定）：除既有库存证据扫描外，校验章节结构与库存标题/正文，防止证据被隐藏但章节仍声称库存成功；制度章节标题与正文（“24 小时内登记差异”）不触发。
- **未改鉴权与后端**：仅调整测试身份来源与提示纯函数，不改权限、请求、状态存储、按钮或自动行为。

## 4. 运行与测试

| 项目 | 命令/条件 | 结果 |
| --- | --- | --- |
| 环境自检 | `ls .venv`、`python3 -m pytest` 检查 | 无 `.venv`；系统 `python3` 3.13.13 缺 `pytest`/`streamlit`/`fastapi`；按硬约束未建/未装/未同步、未裸 `uv run` |
| 静态语法 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_requery_guidance.py tests/unit/test_demo_docs_contract.py` | 退出 0（`COMPILE_OK`） |
| 累计空白检查 | `git diff --check` | 退出 0 |
| 新增行敏感形状扫描 | 仅扫描 `git diff` 新增行（sk-/ghp_/AKIA/私钥头/xox） | 新增 249 行；命中数：`sk=0`、`ghp=0`、`akia=0`、`private_key=0`、`xox=0`（只报命中数） |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_inventory_requery_guidance.py` |
| 083F 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_requery_comparison.py` |
| 094F3 / 095F2 / 096F2 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_inventory_form_scope.py tests/unit/test_comparison_source_navigation.py tests/unit/test_comparison_memory_replay.py` |
| 文档契约 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_demo_docs_contract.py` |
| 同版非 live 双 job | 由 runner 推送后触发 | 未执行 → 未核实；skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，专项、回归、文档契约与同版非 live 双 job 均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认。
- 退修信不在本仓工作树内，未直接读取；按任务卡正文逐项落实，若信件另有细则以审查方对照任务卡核对为准。
- 新增 AppTest 断言依赖同版 Streamlit AppTest 的 `selectbox`/`caption`/`success` 与 `FakeWorkbenchAPI` 行为；`_select` 复用 `test_workbench_api` 既有用法。
- 未做真实浏览器验证；未验证真实库存服务、真实模型、真实网络超时、公开集或 holdout。
- 严格判定下，重试预算不足（仅 1 次）、复用结果、`execution_key` 为空、章节/证据结构异常都会安全隐藏提示；若未来报告契约变化需同步更新。

## 6. 后续接手

1. 先读 `docs/enterprise_agent_demo.md` 的“库存缺项只读重查提示（EA-097）”章节，再读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `INVENTORY_REQUERY_NOTICE_TEMPLATE`、`_has_inventory_evidence`、`_has_inventory_section_conflict`、`_inventory_requery_notice`、`show_report` 调用点，以及 `tests/unit/test_inventory_requery_guidance.py` 的重试形状/非字符串/章节冲突参数化用例。
2. 在已备环境运行专项 `pytest -q tests/unit/test_inventory_requery_guidance.py`，再运行 083F/094F3/095F2/096F2 回归、文档契约与同版非 live 全量双 job，分列 pass / skip / fail，skip 不计通过。
3. 适合用户亲自做的小改动：把重试第二条审计的 `attempt` 改为 3，确认提示消失并观察 `_valid_retry_group` 的作用；把 `stop_reason` 改为 `time_budget`，确认提示消失；把制度章节正文改为含“安全库存”字样，确认提示安全隐藏并据此决定是否调整章节正文检查规则。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 退修 1 测试身份与路径断言修正、退修 2 严格重试判定与章节冲突检查、专项反例与正例扩展、演示文档与契约同步、静态语法/空白/敏感扫描、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡与退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对退修信）

1. **退修 1（CI 两例）**：三处 fake 分析员调用统一使用 `test_workbench_memory.ANALYST_TOKEN`，`FakeWorkbenchAPI._role` 识别该身份，鉴权未改；保留无异常无错误断言，并在各用例选中 `run-a1` 后分别断言受限身份页面出现报告与“缺少依据：库存快照”、错绑出现“报告归属无法核实”、未生成出现“尚未生成报告”、已完成出现“已完成”，证明进入目标路径而非登录失败。证据：`tests/unit/test_inventory_requery_guidance.py` 导入与 `test_apptest_guidance_hidden_for_viewer_and_mismatched_binding`、`test_apptest_guidance_hidden_for_completed_report`。
2. **退修 2（“持续超时”口径）**：`_inventory_requery_notice` 复用 `_retry_identity`/`_strict_retry_attempt`/`_valid_retry_group`，要求恰两条同组非空执行键与调用 ID 的库存审计，按序 1、2 且均 `failed`/`inventory_timeout`、非复用、无证据；停止原因非 `missing_evidence`、`retries != 1`、`reused_results != 0`、成功库存证据或库存章节冲突均不显示；`tool/status/code` 先判型再查询，非字符串不抛异常。正例夹具使用完整可信字段；反例覆盖单次、三次、重复、乱序/跳号、异组、空/缺标识、复用（含非布尔）、畸形 attempt/步骤、非字符串字段、矛盾停止原因/重试计数、库存证据与章节冲突。文档与契约已去除“至少一次”并同步新口径。
3. **硬约束与 CI 可见性**：开工核对 base 与累计 main 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；专项、083F/094F3/095F2/096F2 回归、文档契约、同版非 live 双 job 均未本地实跑（未核实，skip 不计通过），CI 可见性待 runner 推送后确认；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数全 0（只报命中数）；真实浏览器、模型及服务未验证。未合并 main、未推送。
