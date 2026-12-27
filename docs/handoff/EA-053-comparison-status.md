# EA-053 比较报告状态文案区分交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-053-comparison-status`
卡面模型：`deepseek-v4.1-flash`（`effort: ultra`；本轮断网合成，未调用任何模型服务）
基准/父提交：`5f62a730`（EA-052-comparison-rehearsal；完整 40 位 SHA 见最终回执）
范围：仅修改工作台、单测并新增本交接；未改后端、权限、存储、种子、依赖、模型提示或请求。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、回归、扫描与本交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **报告状态中文映射**：`ui.py` 新增 `_sales_report_state_label` 与 `_sales_missing_evidence_label`，复用现有 `STATUSES`：`completed`→已完成、`partial`→已取得部分结果、`incomplete`→未取得有效结果、`denied`→当前角色无权执行；报告未生成→报告尚未生成；未知状态或结构→状态未知。
- **选择器文案**：`_sales_comparison_option_label` 不再把 `partial`/`denied`/`incomplete`/缺失报告一律标为“未完成”，改为上述明确状态；部分报告的状态文案附缺失依据，且只通过 `TOOL_EVIDENCE_SOURCE` 白名单映射到“销售汇总 / 库存快照 / 仓库制度 / 未知工具”，不展示原始工具名、错误码或标识。
- **拒算原因**：`_sales_record_from_run` 区分报告尚未生成、部分结果、无有效结果、拒绝及状态未知；`_sales_comparison` 保留“当前记录：”与“另一条记录：”侧别前缀。部分报告的拒算原因可说明缺失依据，不提示对已结束报告继续执行。
- **不放宽比较条件**：`completed`、任务类型与日期/地区、严格销售契约、内容摘要、唯一绑定条件保持原样；`completed` 但 `missing_tools` 非空仍拒算，改为明确提示“已完成但缺少依据：……”。
- **专项测试**：新增 `tests/unit/test_comparison_status.py`，覆盖状态选择器、当前/另一侧拒算、缺失依据白名单与防泄漏、部分报告含合法销售证据仍不出差额、完成报告缺依据仍拒算、未知/畸形报告、AppTest 多状态拒算，以及复用 EA-052 `ComparisonHarness` 的库存永久失败概览链。
- **052 会话链实测**：同线程先提交完整概览、再提交库存永久失败的概览、最后提交同地区异日完整销售。部分报告保留独立销售与制度依据、`missing_tools=["inventory_status"]`、无库存证据/无库存差额；双向选择均拒算且原因分别带“当前记录 / 另一条记录”；切换当前记录清空选择；比较前后 `PUT`、线程、resume、planner、工具、attempt、run 与记忆载荷均不增加；完整概览与完整销售的正常 300→480 比较仍可用。
- **回归断言更新**：`tests/unit/test_sales_comparison.py` 中旧的“报告未完成”断言更新为明确状态；未削弱原有快照、契约、摘要、绑定与无差额断言。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实 PostgreSQL/Redis/库存服务、真实浏览器、真实模型输出与 live 用例。

## 2. 入口和调用链

1. 卡面专项命令（当前沙盒需指定可写缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_comparison_status.py
   ```

2. 断网锁定专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_comparison_status.py
   ```

3. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs` → `show_report` / `show_sales_comparison` → `_sales_comparison_option_label` 与 `_sales_comparison` → `_sales_record_from_run` → `_sales_report_state_label` / `_sales_missing_evidence_label` → `_strict_sales_evidence` → `_content_hash_error` → `tools.content_digest`。
4. 输入输出：输入为同线程运行记录的 `report.status`、`report.missing_tools`、任务范围与严格销售证据；选择器输出带明确状态的中文标签；拒算输出 `{"status": "unavailable", "reason": "当前记录/另一条记录：…"}`，不产生差额、不发起业务请求、不写存储。

## 3. 技术决策

- **复用现有状态映射而非新造枚举**：直接使用 `STATUSES`，避免工作台报告区与比较选择器口径漂移；替代方案是为比较单独维护文案表，但会增加不一致风险。
- **缺失依据采用证据工具白名单**：以 `TOOL_EVIDENCE_SOURCE` 为允许集合，再映射到现有 `TOOL_NAMES`；未知值统一显示“未知工具”。替代方案是直接展示 `missing_tools` 或 `stop_reason`，但会透出内部标识/错误码，不采用。
- **保持完成条件不降级**：`partial` 即使带有合法销售证据也不能生成差额；`completed` 仍须通过任务、严格契约、摘要与唯一绑定检查。未为文案需求放宽任何业务条件。
- **复用 EA-052 会话链**：在测试子类中仅切换库存工具为永久失败，复用 `ComparisonHarness` 的真实 AppTest、进程内 API、认证、线程归属、存储与 LangGraph 流程；替代方案是手填报告，但无法验证提交、拒算与只读边界。
- 以上实现方案由 AI 提议并完成；范围、红线与验收口径来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略；使用可写缓存 `/tmp/uv-cache2`，未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面原始命令 | `uv run pytest -q tests/unit/test_comparison_status.py`（未设置缓存环境变量） | 未进入测试：默认 `~/.cache/uv` 在沙盒中不可写（Operation not permitted）；设置 `UV_CACHE_DIR=/tmp/uv-cache2` 后见下一行 |
| 卡面专项（可写缓存） | `UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_comparison_status.py` | 18 passed，0 failed，2.99s |
| 断网锁定专项 | 见第 2 节命令 2 | 18 passed，0 failed，3.19s |
| 新专项 + 050 + 052 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py tests/unit/test_comparison_rehearsal.py` | 61 passed，0 failed，7.68s |
| 049F 至 052 回归 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_inventory_threshold.py tests/unit/test_sales_comparison.py tests/unit/test_evidence_digest.py tests/unit/test_comparison_rehearsal.py` | 122 passed，0 failed，8.23s |
| 工作台回归 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_workbench_*.py` | 71 passed，0 failed，25.12s；含超时恢复、查阅隔离与切换清选择 |
| 非 live 全量首次 | `UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'` | 825 passed，40 skipped，1 failed，5 deselected，10 subtests passed，76.02s；失败为未改动的 CourseRAG 流式 AppTest 15s 超时 |
| 失败用例隔离复跑 | `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0 failed，0.88s |
| 非 live 全量复跑 | 同首次命令 | 826 passed，40 skipped，0 failed，5 deselected，10 subtests passed，51.85s |
| 语法编译 | `.venv/bin/python -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_sales_comparison.py tests/unit/test_comparison_status.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 新增/修改行：令牌前缀、连字符后 16 位以上 slug、云访问密钥、PEM 私钥头、UUID、32 位以上长十六进制 | 扫描 572 行，0 命中 |

说明：非 live 全量首轮失败与本次改动无交集，隔离复跑与完整复跑均通过；40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live。所有 AppTest 均为断网合成，不代表真实浏览器或真实服务验收。

## 5. 问题与风险

- 本机默认 `~/.cache/uv` 在当前沙盒不可写，卡面命令需设置 `UV_CACHE_DIR=/tmp/uv-cache2`；这是环境限制，不是代码或依赖失败。
- 比较状态文案仅基于合成报告与固定种子；真实 PostgreSQL/Redis/库存服务、真实模型输出、真实浏览器渲染与 live 用例均未验证。
- 部分报告中的缺失依据只按白名单显示；未知工具统一显示“未知工具”，不展示原始错误码或标识，因此排障仍需查看服务端审计记录。
- 比较仍只表示同地区日销售汇总的后日减前日，不按 SKU，不能解释为趋势、库存变化或因果。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审以 runner 与审查回执为准。

## 6. 后续接手

1. 先读 `tests/unit/test_comparison_status.py` 的状态单测、AppTest 参数化用例与 `test_apptest_partial_inventory_failure_preserves_evidence_and_refuses_both_ways`，再对照 `ui.py` 的 `_sales_report_state_label`、`_sales_missing_evidence_label`、`_sales_record_from_run`、`_sales_comparison_option_label` 与 `show_sales_comparison`。
2. 复现顺序：先跑卡面专项，再跑 049F 至 052 与工作台回归，最后跑非 live 全量；每次保留 pass/skip/fail 分列结果。
3. 适合用户亲自做的小改动：在真实浏览器中制造一次库存永久失败并核对概览与双向拒算；在真实服务环境核对状态文案和缺失依据；runner 推送后核对同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 修改工作台状态映射与拒算原因、更新 050 文案断言、新增 EA-053 专项与 052 合成链测试、完成专项/049F-052/工作台/非 live 实测、扫描、`git diff --check` 与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现状态与双向拒算、在真实浏览器/服务环境复核，并核对推送后同版双 job 与双审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-053-comparison-status`
- 基准/父提交：`5f62a730`（EA-052-comparison-rehearsal；完整 40 位 SHA 见最终回执）
- 父链（短 SHA）：`5f62a730`（EA-052）← `5be961c3`（EA-051）← `ef898263`（EA-050）← `7832b198`（EA-049F）← `8bfc5fce`（EA-049）← `c70b61ff`（EA-048）
- 候选提交：待 runner 敏感扫描后自动提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_sales_comparison.py`；新增 `tests/unit/test_comparison_status.py`、`docs/handoff/EA-053-comparison-status.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型输出、live 用例、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
