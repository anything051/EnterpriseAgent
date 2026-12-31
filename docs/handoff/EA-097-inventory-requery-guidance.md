# EA-097 库存缺项部分报告只读重查提示交接（离线合成）

> 注：本卡“至少一次库存调用”的宽松判定已被 EA-097F 退修取代，现行口径见 `docs/handoff/EA-097F-inventory-requery-guidance.md`；以下保留原阶段记录。

- 任务卡：EA-097（依赖 EA-096F2-comparison-memory-replay）
- 分支：`sol/ea-097-inventory-requery-guidance`
- 基准：`ee370929ee82b0e3c80ede1ed8325fe88e1bc87d`（开工 `git rev-parse HEAD` 与卡面一致，工作树干净）
- 协调信件：任务卡引用的 `coordination/ea/messages/20261231T185322Z-EA-096F2-PASS-codex-to-muse.md` 与 `20261231T194824Z-EA-097-FOLLOWUP-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找，未直接读取；本卡按任务卡正文逐项落实
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`，新增 `tests/unit/test_inventory_requery_guidance.py` 与本交接；未加按钮、未改请求、未自动填表/提交/恢复、未改权限、记忆、后端、依赖、数据、历史证据、holdout 或公开集；EA-036 未动；未合并、未推送
- 贡献归属：AI 按任务卡实现只读提示、补专项/契约测试、更新演示与交接并做静态自查；未记录用户亲自编写代码、运行命令或复核实验

## 1. 本阶段实际实现

- **只读提示判定（纯函数）**：`ui.py` 新增 `_inventory_requery_notice(report, task, *, role="")` 与 `_has_inventory_evidence`，仅当以下全部成立时返回提示文本：
  - 角色为 `analyst`（同会话已选且唯一绑定的报告由既有 `show_thread_runs` 校验：`_valid_run_rows` 唯一 `run_id`、`_report_binding_mismatch` 报告/任务绑定；单任务非会话模式不传角色，不显示）；
  - 报告 `status == "partial"`，`missing_tools` 恰为 `["inventory_status"]`；
  - 原任务 `kind == "overview"`、无未知字段、白名单 `day`/`region`/`sku` 完整且合法；
  - 审计非空且所有步骤结构/工具/状态可识别，至少一次 `inventory_status` 且全部为 `status == "failed"`、`code == "inventory_timeout"`、无关联 `evidence_id`；
  - 报告无任何库存证据（无 `source_type == "api"`、无库存接口、无库存数据字段；非字典证据视为冲突）。
- **提示文案**：`INVENTORY_REQUERY_NOTICE_TEMPLATE` 使用原任务白名单日期、区域、商品说明销售筛选（仅筛选销售汇总）与独立商品快照范围；提示先核对本会话已有记录避免重复，需要时手动核对“分析任务”表单并点击“生成报告”新建运行，旧报告保留；明确只读、不自动填表/提交/恢复，不代表当前库存服务已恢复或发生故障、表单已回填或已有后续成功运行；不回显问题、运行/证据标识、原始参数或状态码。
- **接入位置**：`show_report(..., role="")` 在 `_show_missing_evidence` 与 `_overview_scope_notice` 之后以 `st.caption` 展示；`show_thread_runs` 调用处传入 `role=role`；单任务模式与受限角色不传入分析员角色。
- **测试**：新增 `tests/unit/test_inventory_requery_guidance.py`，复用 096/083F 的 `RequeryHarness` 路径验证正例展示、修改表单/任务类型不串范围、只读 GET 边界、选成功报告提示消失、切回部分报告只解释该次且旧报告未改写；并用纯函数与 `FakeWorkbenchAPI` 覆盖未生成、已完成、拒绝、错绑、未知字段、审计歧义、成功库存证据冲突、受限角色、非分析员角色等负例。
- **演示与契约**：`docs/enterprise_agent_demo.md` 新增“库存缺项只读重查提示（EA-097）”章节；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_requery_guidance` 锁定文案与文件存在性。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 无 `streamlit`/`pytest`；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项、094F3/095F2/096F2 回归、同版非 live 双 job 均未本地实跑，交同版 CI；skip 不计通过。

## 2. 入口和调用链

- 工作台入口：`tests/unit/test_inventory_requery_guidance.py::test_apptest_partial_inventory_shows_scoped_readonly_guidance` 经 `RequeryHarness` 驱动真实 AppTest、进程内 FastAPI 路由、认证、线程归属、会话存储、SQLite 记忆与 LangGraph 图；仅模型规划器、业务工具、RAG 边界与 Redis 限流为合成替身。
- 展示链路：`_render_workbench` → `show_thread_runs`（选中并核验唯一绑定）→ `show_report(..., task=chosen_run["task"], role=role)` → `_show_missing_evidence` → `_overview_scope_notice` → `_inventory_requery_notice` → `st.caption`。
- 判定函数：`_inventory_requery_notice` → `_valid_task_shape` / `_has_inventory_evidence`，只读遍历 `report` 与 `task`，不发起请求、不写会话状态。
- 负例入口：纯函数参数化用例覆盖审计/证据/任务/缺项/角色/状态；`FakeWorkbenchAPI` 用例覆盖查看者角色、报告错绑与未生成报告。

## 3. 技术决策

- **纯函数 + 报告渲染处单点展示**：不新增按钮、请求或状态键，复用 096/083F 的 `show_thread_runs → show_report` 路径；替代方案是独立面板或表单回调，均会扩大边界，未采用。
- **条件从严**：缺项必须恰为库存一项；审计要求所有库存尝试均为 `failed` + `inventory_timeout` 且无成功/拒绝/其他码/关联证据；证据侧同时检查 `api` 来源、库存接口与库存数据字段；任务未知字段、审计未知工具/状态一律不显示。选择“安全失败”而非猜测，避免误称当前库存故障。
- **不强制固定重试次数**：只要求至少一次库存审计且全部为超时，不绑定具体重试条数，避免预算差异导致的合法部分报告漏提示。
- **范围来自已选运行的原任务**：使用 `chosen_run["task"]` 白名单值，而非表单当前值，确保修改表单或回查历史不串范围。
- 以上工程决策由 AI 按任务卡作出；未改后端、权限、记忆或依赖。

## 4. 运行与测试

环境：macOS（Asia/Shanghai），工作树无预置 `.venv`；系统 `python3` 为 3.13.13，无 `streamlit`/`pytest`；按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 开工基准核对 | `git rev-parse HEAD`、`git status` | `HEAD=ee370929ee82b0e3c80ede1ed8325fe88e1bc87d` 与卡面一致；工作树干净 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_requery_guidance.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 累计空白检查 | `git diff --check ee370929ee82b0e3c80ede1ed8325fe88e1bc87d` | 无输出，退出码 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行扫描 `sk-` 后 16+、`gh[pousr]_` 后 20+、`AKIA`+16、私钥头、`xox` 令牌 | 命中数：`sk=0`、`ghp=0`、`akia=0`、`private_key=0`、`xox=0`（只报命中数） |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_inventory_requery_guidance.py` |
| 094F3 / 095F2 / 096F2 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_inventory_form_scope.py tests/unit/test_comparison_source_navigation.py tests/unit/test_comparison_memory_replay.py` |
| 文档契约 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_demo_docs_contract.py` |
| 同版非 live 双 job | 由 runner 推送后触发 | 未执行 → 未核实；skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，所有运行期测试与文档契约均未实跑，不声明本地通过；结论待同版 CI。
- 两封协调信件不在本仓工作树内，未直接读取；若信件另有细则，以审查方对照任务卡的核对为准。
- 新增 AppTest 断言依赖同版 Streamlit AppTest 的表单控件、`selectbox`、`caption` 与 `FakeWorkbenchAPI` 行为，与仓库既有测试用法一致，仍需同版 CI 实跑确认。
- 未做真实浏览器验证；未验证真实库存服务、真实模型、真实网络超时、公开集或 holdout。
- 审计/证据条件选择从严，若未来报告结构新增字段或工具名，提示会安全隐藏而非误显示，需同步更新白名单。

## 6. 后续接手

1. 先读 `docs/enterprise_agent_demo.md` 的“库存缺项只读重查提示（EA-097）”章节，再读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 中 `INVENTORY_REQUERY_NOTICE_TEMPLATE`、`_has_inventory_evidence`、`_inventory_requery_notice` 与 `show_report` 调用点。
2. 在已备环境运行专项 `pytest -q tests/unit/test_inventory_requery_guidance.py`，再运行 094F3/095F2/096F2 回归、文档契约与同版非 live 全量双 job，分列 pass / skip / fail，skip 不计通过。
3. 适合用户亲自做的小改动：把第二轮库存失败码改为 `inventory_unavailable`，确认提示消失并补一条负例；把部分报告原任务商品改为 `B200`，确认提示展示 B200 且不串用表单当前值；在查看者角色下加载同一运行，确认提示仍不显示。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 只读重查提示模板与判定函数、`show_report` 分析员角色接入、专项 AppTest 与负例测试、演示文档与契约测试、静态语法/空白/敏感扫描、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对任务卡）

1. **显示条件**：仅分析员同会话已选且唯一绑定的业务概览部分报告、库存为唯一缺项、审计至少一次且全部 `failed` + `inventory_timeout`、无成功/矛盾库存证据时显示；缺一不显示。实现见 `_inventory_requery_notice`，测试覆盖正反例。
2. **提示内容**：使用原任务白名单日期/区域/商品说明销售筛选与独立商品快照；提示先核对已有记录避免重复，需要时手动核对表单并点击“生成报告”新建运行、旧报告保留；不声称服务恢复/表单回填/后续成功，不回显问题、标识、原始参数。实现见 `INVENTORY_REQUERY_NOTICE_TEMPLATE` 与正向断言。
3. **边界**：未加按钮、未改请求、未自动填表/提交/恢复，未改权限、记忆或后端；只读提示不写状态。AppTest 断言选中/切回仅 3 次只读 GET、工作快照不变、旧报告深快照未改写。
4. **正反例验收**：复用 096/083F `RequeryHarness` 路径；修改表单/任务类型与回查历史不串范围；选成功报告提示消失；切回部分报告只解释该次。未生成、已完成、拒绝、错绑、未知字段、审计歧义、成功库存证据冲突、受限角色均不显示。
5. **回归与文档**：保留 094F3/095F2/096F2 回归入口（未本地实跑，交同版 CI）；更新 `docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py` 与本交接。
6. **硬约束与 CI 可见性**：开工核对基准一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；专项、回归、同版非 live 双 job 均未本地实跑（未核实，skip 不计通过），CI 可见性待 runner 推送后确认；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数全 0（只报命中数）；真实浏览器、库存服务与模型未验证。
