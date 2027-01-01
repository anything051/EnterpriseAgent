# EA-108 交接：阈值依据回查与旧记忆回退（离线合成）

- 任务卡：EA-108-threshold-evidence-replay（依赖 EA-107F-inventory-threshold-brief-fixes）
- 分支：`sol/ea-108-threshold-evidence-replay`
- 基准核对：开工 `git rev-parse HEAD` = `1c0118815bc27aad5dd9ecfea89fe6516d999258`，与卡面 `base:` 一致；工作树干净。
- 范围：只扩展 `tests/unit/test_inventory_coverage_replay.py`、追加 `docs/enterprise_agent_demo.md` 的 EA-108 演示段、追加 `tests/unit/test_demo_docs_contract.py` 的文档契约、新增本交接。未改产品代码、后端、请求、写入、控件、权限、分母或依赖；未喂真实数据、未触 holdout、未下载或运行公开集、未动 EA-036；未合并 main、未推送（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成离线回查断言、演示文档与契约、交接及静态自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

1. **从归纳回到原始库存依据再回退旧记忆**（`tests/unit/test_inventory_coverage_replay.py` 的同一四轮 AppTest 场景末尾追加，保留原四轮、107F/104、记忆与调用定位断言）：
   - 在最终 A100 成功报告的可见“低于安全库存归纳”中用正则读取 B200 实际来源序号（`低于项（按固定顺序）：B200（差额 -3，来源第 N 条）。`），按“会话记录”未筛选下拉列表的第 N 个选项位置用 `select_index(N-1)` 选中，不以预知运行 ID/标签驱动；随后独立直读进程内 `/runs` 核对选中记录任务商品为 B200、报告已完成且与运行唯一绑定，并交叉断言其等于 B200 运行。
   - 在 B200 报告点击库存章节的“定位对应调用”（第 2 条成功库存调用），核对调用下拉、`对应报告章节：第 2 节 · 库存快照`、`对应依据：库存 HTTP API`、`数据快照 qh-2026-06-v1`；再点击“定位对应章节”，核对 `▶ 当前定位章节` 仅落在库存章节且库存依据展开，双向回到同一调用。
   - 从可见依据 JSON 独立回算：在库 7 − 预留 2 = 可用量 5，5 − 安全库存 8 = 差额 -3；核对商品 B200、固定快照 `qh-2026-06-v1`、阈值关系“低于”。排除销售依据（PostgreSQL 销售汇总 / `daily_sales_v1` / 1 笔订单、6 件、¥480.00）以及 A100/C300 同名“库存快照”局部依据；核对同一运行内章节、成功调用、唯一库存证据三者共享同一证据标识，且与其他运行、销售证据互不相交。
   - 保留边界：断言归纳边界、对照边界与库存证据边界原文，并扫描“建议采购/应采购/需采购/建议补货/需要补货/补货量/采购 3/补货 3/合计缺口/缺口合计/当前缺货/已缺货”等外推短语均不出现；销售仅用于确认同范围、不相加、不归因到商品。
   - 保持 B200 库存焦点（调用第 2 条、章节焦点第 2 节）后，从可见“情景记忆”旧 A100 超时卡点击“定位来源运行”：当前报告切回 A100 部分结果；记忆面板仍显示历史 B200 卡（来源标记转为“其他运行”）而当前报告章节/调用/JSON/归纳中无 B200 依据或旧焦点；保留两次 `inventory_timeout` 失败审计（共 4 条审计记录、成功 2、拒绝 0、失败 2、其中已确认复用 0 条、两条重试关联）。
   - 单列新增界面 GET 明细与分母：新增阶段 4 次逻辑操作（按位置选 B200、定位对应调用、定位对应章节、记忆卡定位 A100 超时），其中两次按钮触发 `st.rerun()` 各 2 遍脚本、另两次各 1 遍，共 6 遍渲染 × 3 条只读 GET（`/agent/session`、`/agent/threads`、`/agent/threads/<thread>/runs` 各 6 次）= 18 条 GET；无新增 `GET /agent/memories`（全程仅首次显式“加载记忆”1 次）、无 `/agent/memories/context`、无 `/agent/sources/`、无 `/agent/tasks`、无 PUT/POST/恢复；报告、记忆 API、规划器/工具/尝试/运行计数不变。测试直读取证（`_runs`、`_memory_api` 直连进程内客户端）不计入 `http_log`。
2. **可按界面复现的面试演示**（`docs/enterprise_agent_demo.md` 新增“阈值依据回查与旧记忆回退演练（EA-108）”）：从 EA-104 四轮场景出发，按界面逐步写出读归纳来源序号→按未筛选选项位置选 B200→定位对应调用/章节→回算 7−2=5、5−8=−3→排除销售与同名局部依据→从情景记忆卡回退 A100 超时→区分记忆面板与当前报告→只读 GET 明细与分母→局限。
3. **文档契约**（`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_threshold_evidence_replay`）：锁定上述关键口径、数字、边界、只读分母与局限，并断言回归文件存在。
4. 未完成/未验证：本地无预置 Python 依赖环境，未运行 pytest/AppTest、未运行真实浏览器/模型/库存服务；未发现真实错绑（仅代码走查，运行态待 CI 核实）；同版 CI 专项真跑 + 非 live 双 job 待 runner 推送后触发。

## 2. 入口和调用链

- 测试入口：`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay`（复用 `RequeryHarness` + 进程内 FastAPI + AppTest 四轮场景）。
- 数据流：四轮提交/记忆回查完成后，当前为 A100 成功报告 → `_threshold_brief_text` 读可见归纳 → `select_index` 切换“会话记录” → `show_thread_runs` → `show_report`（`_show_sections` / `show_tool_trace` 的“定位对应调用”“定位对应章节”）→ `show_inventory_comparison` / `_inventory_threshold_brief_lines` / `_show_evidence`；随后 `show_memory` 的“定位来源运行” → `_consume_memory_locate_intent` → `_clear_evidence_state` → A100 部分报告。
- 演示文档：`docs/enterprise_agent_demo.md` 的“阈值依据回查与旧记忆回退演练（EA-108）”段；契约：`tests/unit/test_demo_docs_contract.py::test_demo_describes_threshold_evidence_replay`。

## 3. 技术决策

- **沿用 EA-104 场景而非新建夹具**：直接在同一条四轮 AppTest 末尾追加，避免重复搭建四轮提交与记忆载荷；保留全部既有断言，新增阶段只读，不改产品代码。
- **按可见选项位置选择**：从可见归纳正则解析来源序号 N，再用 `select_index(N-1)` 选中，避免用预知运行 ID 驱动；独立直读 `/runs` 验证选中任务商品为 B200（取证不计界面日志）。
- **独立回算而非复用预置阈值**：从当前可见库存 JSON 的原始在库/预留/安全库存字段计算 7−2=5、5−8=−3，并与阈值摘要逐字段对照；同时用固定种子与报告证据交叉核对。
- **GET 分母按实际脚本遍数计**：`st.rerun()` 的按钮点击在 AppTest 中执行 2 遍脚本（该口径由既有 `test_workbench_scenarios` 的 51 条窗口 GET = 17×3 请求计数佐证），故新增阶段为 6 遍 × 3 = 18 条 GET；若同版 CI 显示遍数口径变化，按真实失败输出定位，不调整业务代码或放宽断言。
- **记忆面板与当前报告分离取证**：通过 `_memory_card` 验证历史 B200 卡仍在记忆区，同时只对 `_section_blocks`、`_call_entry_block`、`_all_json_objects` 与阈值/归纳 caption 断言旧 B200 焦点、依据、归纳不残留。

## 4. 运行与测试

| 项目 | 结果 | 证据/说明 |
|---|---|---|
| base 核对 | 通过 | `git rev-parse HEAD` = `1c0118815bc27aad5dd9ecfea89fe6516d999258` |
| Python 语法编译 | 通过 | `python3 -m py_compile tests/unit/test_inventory_coverage_replay.py tests/unit/test_demo_docs_contract.py` 退出 0（CPython 3.13.13） |
| EA-108 文档契约 | 通过 | 直接导入 `test_demo_docs_contract` 调用 `test_demo_describes_threshold_evidence_replay()`，输出 `DOC_CONTRACT_OK` |
| `git diff --check` | 通过 | 退出 0 |
| 新增行敏感形状扫描 | 0 命中 | 对全 diff 新增行与交接文件扫描 `sk-` 后 16+、`ghp_`、`AKIA`、`Bearer`、私钥头、password/secret/api_key 字面量等，共 564 行 0 命中 |
| pytest / AppTest（专项与回归） | **本地未验证** | 工作区无 `.venv`，系统 Python 无 pytest/streamlit；按卡面硬约束“无预置环境不建不装不同步、禁裸 uv run”未安装未同步；交同版 CI 专项真跑 + 非 live 双 job |
| 真实浏览器 / 模型 / 库存服务 | **未验证** | 本卡仅离线合成，无对应服务 |
| 同版 CI 双 job | **未触发（待 runner）** | 本地无法推送；候选提交与 CI 结果由 runner 生成 |

## 5. 问题与风险

- 本地无预置依赖环境，新增的 AppTest 断言（尤其 `select_index` 按位置选择、`st.rerun()` 两遍脚本计数、`_all_json_objects` 取可见 JSON、记忆卡标签随选中切换）未经本地实跑；以同版 CI 实跑为准。
- 代码走查未发现真实错绑；若 CI 暴露真实错绑，保留失败复现与证据并回报，不放宽断言、不扩改业务代码。
- 未修改 EA-107F/104/105F2/106、销售、记忆与调用定位既有断言；需 CI 确认这些回归与新增段全绿。
- 未运行公开集或 holdout，未下载数据，EA-036 未动。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_coverage_replay.py` 末尾 EA-108 段，再读 `docs/enterprise_agent_demo.md` 的 EA-108 段与 `docs/handoff/EA-107F-inventory-threshold-brief-fixes.md`。
2. 在已备环境按顺序运行：`test_inventory_coverage_replay.py` 专项 → `test_inventory_threshold_brief.py` → `test_inventory_snapshot_comparison.py` → 记忆/调用定位回归 → 同版非 live 全量双 job。
3. 适合用户亲自做的小改动：把 B200 在库/预留改为其他固定种子值，核对 7−2=5、5−8=−3 的回算断言随种子更新；在 B200 报告故意切换一次“会话记录”后回选，观察旧焦点清理；把演示文档中的“来源第 4 条”按实际窗口顺序复现核对一次。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 扩展 EA-104 四轮场景的阈值依据回查/记忆回退断言、新增 EA-108 演示段与文档契约、写本交接、完成语法/diff/敏感形状/文档契约自查 | 本文件、`tests/unit/test_inventory_coverage_replay.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后按第 6 节在已备环境复现专项与回归、核对同版 CI 双 job 与固定 SHA 终审，并独立完成至少一项小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：仅在 `tests/unit/test_inventory_coverage_replay.py` 末尾追加只读回查段（读可见归纳 B200 来源序号→按未筛选选项位置选 B200→独立核 B200→库存章节↔第 2 条库存调用↔唯一依据双向定位→独立回算 7−2=5、5−8=−3→排除销售与 A100/C300 同名依据→从情景记忆卡回退 A100 超时→确认旧 B200 焦点/依据/归纳不残留、保留失败审计→单列 18 条新增界面 GET 与分母、测试直读不计日志、计数不变）；在 `docs/enterprise_agent_demo.md` 追加 EA-108 界面演示段；在 `tests/unit/test_demo_docs_contract.py` 追加文档契约；新增本交接。未改产品代码、请求、写入、控件、权限或依赖。
- **证据（测试输出与关键数字）**：基准 `1c0118815bc27aad5dd9ecfea89fe6516d999258` 一致；`py_compile` 退出 0；EA-108 文档契约直跑通过（`DOC_CONTRACT_OK`）；`git diff --check` 退出 0；全 diff 新增行 490 行 + 交接文件 74 行，敏感形状扫描 0 命中；新增阶段界面 GET = 6 遍 × 3 = 18 条（三类路径各 6 条），新增 PUT/POST/恢复/业务写入为 0，记忆 GET 全程仍为 1；独立回算 7−2=5、5−8=−3；B200 来源序号按可见归纳读取而非运行 ID。本地 pytest/AppTest、EA-107F/104 与记忆/调用定位回归、同版 CI 双 job、真实浏览器/模型/库存服务均**未本地验证（未核实）**，以 runner 推送后的同版 CI 为准。
- **风险与未核实项**：本地无预置环境，未运行 pytest/AppTest；`st.rerun()` 两遍脚本的 18 条 GET 分母依赖既有请求计数口径，需 CI 实跑确认；未发现真实错绑（仅走查）；候选完整 SHA 由 runner 自动暂存提交产生（未核实）；未运行公开集或 holdout，EA-036 未动。
