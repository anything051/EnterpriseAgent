# EA-101 同快照跨商品库存只读对照交接（离线合成）

> 注：本卡专项测试的 A100 预期与 fake 身份问题已由 EA-101F 退修修正，现行记录见 `docs/handoff/EA-101F-inventory-comparison-ci-fixes.md`；以下保留原阶段记录。

- 任务卡：EA-101（依赖 EA-100-history-position-guide）
- 分支：`sol/ea-101-inventory-snapshot-comparison`
- 基准核对：开工 `git rev-parse HEAD` = `009af16330bf1aa75c1418cca035ee40dcb2f30b`，与卡面 `base:` 一致；工作树干净；基准提交即 EA-100 终审 PASS 快进合并后的 `main`。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T035616Z-EA-100-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文与仓库内 EA-100/EA-099/EA-098F 交接记录落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（新增同快照跨商品只读对照与严格记录复用，不改后端）、新增 `tests/unit/test_inventory_snapshot_comparison.py`、扩展 `tests/unit/test_demo_docs_contract.py`、更新 `docs/enterprise_agent_demo.md`、新增本交接。未改原有销售比较、同范围提示、EA-097 提示、权限、排序、请求或后端；未加交互控件或状态写入；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成实现、测试、文档同步、静态检查与纯函数逻辑冒烟；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **严格记录复用（沿用 EA-099 单份报告解析）**：把原 `_strict_completed_overview_evidence` 的主体抽为 `_strict_completed_overview_record`，保持证据结构、唯一标识、唯一销售/库存证据、`_report_evidence_links` 单次解析、`_verified_report_evidence_from_links` 唯一调用与章节绑定、`_strict_sales_evidence`、`_inventory_threshold_result`（固定快照、严格契约、摘要、接口）、白名单范围与 SKU 校验不变；原函数改为返回记录是否存在的布尔包装，语义不变。记录额外带出销售三元组与库存原始字段（`on_hand`、`reserved`、`safety_stock`、`snapshot`）供冲突判断。
- **候选记录**：新增 `_overview_task_scope` 与 `_completed_overview_comparison_record`；仅当任务为白名单内完整业务概览（键集限 `kind/question/day/region/sku`、类型与白名单合法）、运行与报告唯一绑定（`report.task_id == run_id`）、报告形状合法、`status == completed` 且 `missing_tools == []`、严格记录通过时才产出候选；同范围候选先按任务日期/地区预筛再解析，当前记录只解析一次并在主循环复用。
- **对照计算**：新增 `_inventory_comparison(runs, *, current_run_id)`。要求窗口每行均为含非空唯一 `run_id` 的字典以核实未筛选列表来源序号；当前记录必须在窗口且为可核实完整概览；只纳入与当前记录同销售日期、同区域且通过严格记录的候选（不同白名单 SKU 分组）。销售汇总（订单数、件数、销售额）必须完全一致，否则返回冲突；同 SKU 库存字段（快照、在库、预留、安全库存）必须一致，否则返回冲突；同 SKU 同值重复合并为一行并并列升序来源序号；不足两个可信商品返回不足。行按白名单 `A100/B200/C300` 顺序输出，列含商品、可用量、安全库存、带符号差额（`_signed_integer`）、阈值关系（`低于/高于/等于安全库存`）与本轮未筛选会话列表来源序号（从 1 起）。
- **只读渲染**：新增 `show_inventory_comparison(current_run_id, runs, *, role="")`，仅分析员；冲突时只输出 `INVENTORY_COMPARISON_CONFLICT_WARNING`（提示需核对、不任取最新），不出表格；就绪时输出标题、对照口径（同范围销售一致、不相加、不归因到商品、日期地区仅筛销售）、独立固定快照说明、`st.table(rows)`、来源序号说明与边界说明（不推断趋势/采购量/盘点差异）。未使用按钮、选择框、请求或 `session_state` 写入。调用点位于 `show_thread_runs` 中 `show_report` 与 `show_sales_comparison` 之后，仅 `role == "analyst" and identity` 时调用。
- **专项测试（新增 `tests/unit/test_inventory_snapshot_comparison.py`）**：
  - 纯函数：2026-06-02 华南 B200（可用 5、安全库存 8、差额 -3）与 C300（可用 10、安全库存 9、差额 +1）、销售同为 1 笔订单 6 件 48000 分，双向当前记录均就绪且不相加；同值重复合并并列来源序号；同范围销售冲突与同 SKU 库存字段冲突均拒绝；跨日期/跨区域/失败缺项/错绑/摘要异常排除；当前不合格、单 SKU、重复 `run_id`、缺 `run_id` 均不出表；同范围候选每份只解析一次（含摘要异常候选共 4 次，跨范围与部分报告解析前淘汰）。
  - 合成 AppTest（`FakeWorkbenchAPI`）：表行数值与来源序号、切记录、窗口重排后序号更新、切会话、窗口移出后隐藏、重复合并、销售/库存冲突提示需核对、混合异常窗口仍只列可信商品、受限角色不展示；全程仅 GET、`fake.runs` 不变、无额外写入；对照文本不泄露运行/证据标识与问题。
  - 合成 AppTest（`ComparisonHarness` 真实 AppTest + 进程内 FastAPI + 合成工具）：同线程提交 2026-06-02 华南 B200 与 C300 两份业务概览，核对表格、销售 6 件 ¥480.00 不翻倍、固定快照与边界文案、切记录不新增写入。
- **文档与契约**：`docs/enterprise_agent_demo.md` 新增“同快照跨商品库存只读对照（EA-101）”；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_snapshot_comparison`。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`/`langgraph` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项 pytest、销售比较/098F 至 100/096F2 回归、演示契约（pytest 形式）、同版非 live 双 job 本地均未实跑，交同版 CI。

## 2. 入口和调用链

- 入口：工作台 `show_thread_runs` → 选中已完成业务概览后 `show_report` → `show_sales_comparison` → `show_inventory_comparison`。
- 核心调用链：`show_inventory_comparison` → `_inventory_comparison` → `_completed_overview_comparison_record` → `_overview_task_scope` / `_report_matches_run` / `_valid_report_shape` → `_strict_completed_overview_record` → `_report_evidence_links`（每份同范围候选 1 次）→ `_verified_report_evidence_from_links`（销售、库存复用）→ `_strict_sales_evidence` / `_inventory_threshold_result`。当前记录在 `_inventory_comparison` 中只解析一次并在主循环复用。
- 数据流：仅使用调用方已加载的 `runs`（同会话最近 25 条窗口）与 `current_run_id`；输出本地表格行与说明文案，不发起任何 HTTP 请求、不写状态。

## 3. 技术决策

- **表格元素选择 `st.table`**：静态展示，不引入交互控件或回调；行数据为字典列表，列为固定中文业务字段。替代方案为 `st.dataframe` 或 `st.markdown` 表格；选择 `st.table` 以贴合“只读并排对照、不加控件”。
- **冲突即拒绝而非取最新**：按任务卡要求，同范围销售不一致或同快照同 SKU 库存字段不一致直接不出对照并提示需核对；不按开始时间或窗口顺序挑选。决策依据为任务卡。
- **当前记录解析复用**：当前记录与候选用同一严格记录函数；主循环对当前记录复用首次结果，避免重复调用 `evidence_links`，与 EA-099 的单份报告一次解析口径一致。
- **来源序号映射要求**：窗口行畸形或 `run_id` 重复/缺失时无法核实下拉列表顺序，直接不出对照（不猜测序号），与 EA-100 的位置映射降级思路一致。
- **角色与调用点**：沿用现有 `role == "analyst" and identity` 门控，避免新增权限分支。

## 4. 运行与测试

- 环境：系统 `python3` 3.13.13；项目要求 3.11+ 且未预置 `.venv`；`pytest`、`streamlit`、`fastapi`、`langgraph` 等未安装。按卡面硬约束未安装依赖、未同步、未裸 `uv run`。
- 已执行静态检查：
  - `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_snapshot_comparison.py tests/unit/test_demo_docs_contract.py` 退出 0。
  - 演示契约测试文件全部无 fixture 函数直接调用：24/24 通过（含新增 EA-101 契约）。
  - 纯函数逻辑冒烟（临时桩替换 `streamlit`/`dotenv`/契约模型后执行 `ui.py` 中真实函数）：B200/C300 对照行、重复合并、销售冲突、库存冲突、单 SKU、重复/缺失 `run_id`、混合异常窗口解析次数 4 均符合预期；同一冒烟下 EA-099 同范围计数仍为 1。
  - 累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（仅报命中数）。
- 未验证（未核实）：pytest 专项、销售比较与 EA-098F 至 EA-100/EA-096F2 回归、同版非 live 双 job、真实浏览器、真实模型/PostgreSQL/Redis/库存服务；skip 不计通过。CI 可见性待 runner 推送后确认。

## 5. 问题与风险

- 本地无预置环境，所有 pytest 与同版 CI 双 job 未实跑；不声明本地通过。
- 新增 AppTest 使用 `st.table`，测试通过 `app.table` 读取表格值并兼容 DataFrame/列表；若同版 Streamlit 的 AppTest 表格 API 有差异，需在 CI 首跑时核对。
- 真实数据、真实浏览器布局、模型与服务均未验证。
- 对照只在同销售范围与同一固定快照下成立；不同快照或跨范围记录被排除，不能据此推断趋势、采购量或盘点差异。

## 6. 后续接手

1. 先读本文件，再读 `ui.py` 的 `_strict_completed_overview_record`、`_completed_overview_comparison_record`、`_inventory_comparison`、`show_inventory_comparison` 与 `show_thread_runs` 调用点，最后读 `tests/unit/test_inventory_snapshot_comparison.py`。
2. 在已备环境运行专项、销售比较/098F 至 100/096F2 回归、演示契约与同版非 live 双 job，分列 pass / skip / fail，skip 不计通过；重点核对 B200 5/8/-3、C300 10/9/+1 与销售 6 件 480 元不翻倍。
3. 适合用户亲自做的小改动：在测试窗口里把 B200 的在库改为 9（预留不变），确认出现“需核对”且无表格；把两条同值 B200 记录的时间顺序互换，确认合并行来源序号随窗口顺序更新且数值不变。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 严格记录抽取复用、候选与对照计算、只读表格与提示、专项纯函数与 AppTest 用例、演示文档与契约测试、语法/空白/敏感扫描、纯函数冒烟、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **仅分析员选中已完成概览时，基于同会话已加载窗口提供跨商品只读并排对照**：`show_thread_runs` 在 `show_report` 后按 `role == "analyst" and identity` 调用 `show_inventory_comparison`；`_completed_overview_comparison_record` 仅接受已完成、无缺项、唯一绑定且严格校验通过的完整业务概览。证据：`ui.py` 调用点与 `_inventory_comparison`；`test_comparison_requires_current_eligible_two_skus_and_verifiable_window`。
2. **仅纳入同销售日期与区域、不同白名单 SKU、同一固定库存快照的完整概览；沿用 099 单份报告解析复用**：候选按当前记录日期/地区预筛，`_strict_completed_overview_record` 复用 `_report_evidence_links` 单次解析并通过固定快照/严格契约/摘要/调用与章节绑定；当前记录只解析一次。证据：`test_comparison_parses_each_same_scope_candidate_once`（4 次）、`test_comparison_excludes_cross_scope_failed_mismatched_and_bad_digest`。
3. **销售汇总一致、不相加、不归因到 SKU、日期地区仅筛销售**：销售三元组集合大小大于 1 即冲突；展示口径明确“不相加、不归因到商品；日期与地区仅筛选销售”。证据：`test_comparison_blocks_on_same_scope_sales_conflict`、`test_seed_june_second_south_two_overviews_compare_b200_and_c300`、`test_apptest_same_thread_two_south_overviews_cross_sku_table`。
4. **每 SKU 只列一次，重复同值合并并列来源位置；库存/销售冲突时不出对照、提示需核对、不任取最新**：`_inventory_comparison` 分组去重并合并位置，冲突返回 `conflict`；渲染仅输出需核对提示。证据：`test_comparison_merges_duplicate_same_values_and_lists_positions`、`test_comparison_blocks_on_same_sku_inventory_field_conflict`、`test_apptest_duplicates_conflicts_exclusions_and_restricted_role`。
5. **当前报告不合格或不足两个可信商品不展示表格**：`_inventory_comparison` 返回 `unavailable`/`insufficient`，渲染直接返回。证据：`test_comparison_requires_current_eligible_two_skus_and_verifiable_window`。
6. **每行给商品、可用量、安全库存、带符号差额、阈值关系和本轮未筛选会话列表来源序号；注明独立固定快照；不推断趋势/采购量/盘点差异；不展示问题、内部标识、原始参数；不新增请求、写入、控件或权限，不改后端**：表格列与说明模板见 `ui.py`；`st.table` 为静态展示，无请求/状态写入；AppTest 断言仅 GET、`fake.runs` 与工作快照不变、对照文本不含运行/证据标识与问题。证据：`test_apptest_table_positions_switching_window_eviction_and_read_only`、`test_apptest_duplicates_conflicts_exclusions_and_restricted_role`。
7. **合成 AppTest 用 6 月 2 日华南两份报告交叉核对 B200 5/8/-3、C300 10/9/+1、销售 6 件 480 元不翻倍；核来源位置与切换；覆盖重复、冲突、跨范围、失败缺项、错绑、摘要异常、受限角色、切会话和窗口移出，无额外请求写入**：见 `test_inventory_snapshot_comparison.py` 各用例；真实合成管线 AppTest 见 `test_apptest_same_thread_two_south_overviews_cross_sku_table`。
8. **保留销售比较、098F 至 100 与 096F2 回归；演示与交接同步**：未改动既有功能与测试预期，新增测试仅追加；`docs/enterprise_agent_demo.md` 新增 EA-101 章节，契约测试锁定；本交接新增。本地未实跑回归 → **未核实**，交同版 CI。
9. **硬约束**：开工核对 base=`009af16330bf1aa75c1418cca035ee40dcb2f30b` 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0；未新增数据访问；未回显内部标识与原始请求；未改后端/权限；未合并 main、未推送。
10. **验收与 CI 可见性**：专项、销售比较/098F 至 100/096F2 回归、同版非 live 双 job 本地未实跑（**未核实**，skip 不计通过），CI 可见性待 runner 推送后确认；本地仅语法编译、演示契约无 fixture 函数直接调用与纯函数冒烟通过；本地 pytest、真实浏览器、模型及服务未验证。
