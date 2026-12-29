# EA-069F 历史报告归属绑定退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-069f-history-report-binding`
当前父提交：`65a1d545`（EA-069 候选；完整 SHA 见最终回执）
累计基线：`8d44fce7`（EA-068 候选，与 `origin/main` 一致）
父链（短 SHA）：`65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf`
范围：本卡修改工作台 `ui.py`、EA-069 专项测试，并新增本交接；累计差异仍包含 EA-069 的既有夹具最小校正与交接。未改 API、存储、权限、依赖、演示文档、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡复现退修、实现复核与提示、拆分并补强 AppTest、运行专项/回归/非 live 全量、完成交接；方向、范围与红线来自任务卡和团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **已知错配不提供记忆定位**：`show_memory` 不再把归属错配的运行加入 `current_run_ids`，因此错配 B 的记忆行不显示“定位来源运行”；同线程且指向错配运行时明确提示“来源运行归属无法核实，未提供定位入口。”。
- **消费前复核归属**：`show_thread_runs` 在消费 `MEMORY_PENDING_RUN_KEY` 前调用同一归属判定，只把归属有效的运行交给 `_consume_memory_locate_intent`。点击后才错配的目标被拒绝跳转，原有效 A、A 的报告与焦点状态保留，待定位意图被清除，不新增请求、写入、恢复或自动重试。
- **修复后不补跳**：竞态拒绝后重绘不保留意图；错配报告修复后仍停留在 A，只有显式再次点击“定位来源运行”才切换到 B。
- **保留既有边界**：`report=None` 仍视为可定位并显示“继续任务”；待提交严格 `expected_run_id` 核对与非线程单报告路径未改；原选择移出窗口仍沿用 EA-055 的清理与提示。
- **专项测试拆分**：EA-069 原“点击已错配 B 再警告”的错误期望已拆为“已知错配 B 无定位入口”和“点击后第二次历史读取才错配”两类 AppTest；另覆盖原选择移出与 `report=None` 定位。保留不外显、请求计数、全 GET、无写入与状态清理断言。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、密钥扫描、推送、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live、holdout、真实模型采纳未验证。

## 2. 入口和调用链

1. 卡面专项（本工作树缺少预置 `.venv`，使用本机离线缓存与锁文件补齐环境，未联网、未改依赖）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --frozen --extra agent pytest -q tests/unit/test_history_report_binding.py
   ```

2. 定向回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --frozen --extra agent pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_comparison_*.py \
     tests/unit/test_workbench_*.py tests/unit/test_demo_*.py \
     tests/unit/test_sales_comparison.py tests/unit/test_tiered_memory.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --frozen --extra agent pytest -q -m 'not live'
   ```

4. 调用链：`main` 读取 `/agent/threads/{thread}/runs` → `_valid_run_rows` 做结构校验 → `show_thread_runs` 调 `_history_run_binding_sets` 分出可定位与错配运行 → `_consume_memory_locate_intent` 仅接收可定位集合 → 成功才清证据并改选，失败只提示并清除意图 → 当前有效选择继续渲染。`show_memory` 用同一分组把可定位 ID 交给 `memory_sections`；预览反向关联保持显示，但错配运行没有定位按钮并显示归属无法核实提示。

## 3. 技术决策

- **单一归属分组函数**：新增 `_history_run_binding_sets`，同时供 `show_memory` 和 `show_thread_runs` 使用，避免展示层与意图消费层对“可定位”判断漂移。替代方案是两处各自过滤，但容易再次出现 EA-069 的错配定位漏洞。AI 提议。
- **失败定位不切选择、不清有效状态**：目标在第二次读取中变成错配时，不执行 `_clear_evidence_state`，保留仍有效的 A 与焦点；只弹出一次性意图并提示。替代方案是沿用切换后再清状态，但这会把 A 切到错配 B，违背退修要求。AI 提议。
- **错配提示与一般无法确认分开**：已知归属错配显示“归属无法核实”；缺失运行或不可确认运行继续显示原“来源运行无法确认”，避免把不同原因混为一谈。AI 提议。
- **预览关联不等同于可定位**：示例召回仍按已加载列表做反向标注；运行归属错配只影响定位资格，不伪造或清除记忆内容关联。AI 提议。
- **`report=None` 保持可定位**：只排除已确认错配的报告，不把待生成报告误判为错配，保留原“继续任务”恢复路径。AI 提议。
- **测试使用真实 AppTest 与第二次 GET 变更**：复用 EA-068 的“下一次重绘第二次历史读取时变更数据”方式，不直接改内部函数返回值，确保覆盖点击后的真实竞态。AI 提议。

## 4. 运行与测试

环境：CPython 3.11.15，离线缓存 `/tmp/uv-cache-full`，命令均带 `--offline --frozen --extra agent`；未修改 `pyproject.toml`/`uv.lock`。

| 场景 | 命令 | 实际结果 |
| --- | --- | --- |
| 卡面专项 | `pytest -q tests/unit/test_history_report_binding.py` | 10 passed，0 failed，3.50s |
| 核心相关回归 | 记忆/预览/比较/工作台记忆 5 个文件 | 104 passed，0 failed，29.78s |
| 定向回归 | 记忆、比较、工作台、演示、销售比较、分层记忆 | 296 passed，0 failed，69.86s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，998 passed，40 skipped，5 deselected，10 subtests passed，127.06s；失败为既有偶发 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 15 秒超时 |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.90s |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | 999 passed，40 skipped，0 failed，5 deselected，10 subtests passed，98.48s |

关键断言：

- 已知错配 B：记忆区不显示定位按钮并显示“来源运行归属无法核实，未提供定位入口。”；示例召回仍显示“对应已加载列表第 1 条”和“本次示例召回第 1 条”，但无定位入口，验证预览关联与可定位标记一致。
- 点击后第二次读取错配：`MEMORY_PENDING_RUN_KEY` 被清除，选择仍为 A，A 报告与“▶ 当前定位章节”保留，错配 B 标题/正文不显示；新增请求全为 GET，无任务/来源/恢复请求、无写入、无自动重试。
- 修复后：重绘仍停在 A，不补跳；显式点击“定位来源运行”后切到 B，B 报告显示，旧焦点清理，记忆请求仍为 1 次。
- 原选择移出：竞态中 A 被移出、B 错配时同时显示定位失败、归属无法核实与 EA-055 移出提示，选择为空且不显示任何报告。
- `report=None`：仍显示定位入口，点击后进入“这次任务尚未生成报告”并保留“继续任务”，无错配提示。

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例。首次非 live 全量的 CourseRAG AppTest 超时是 EA-067/EA-068/EA-069 交接均记录过的既有偶发问题，隔离复跑与第二次全量均通过，未修改该用例或配置。

## 5. 问题与风险

- 未验证真实浏览器布局、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、holdout 或真实模型采纳；当前证据均为断网合成 AppTest。
- 首次非 live 全量仍有既有 CourseRAG AppTest 偶发超时，需在 runner 同版双 job 中继续观察。
- 归属防护仍在工作台渲染层；历史接口仍可能返回错配行，未改 API/存储。
- `show_memory` 只对当前已加载窗口中的运行判断可定位；窗口外运行继续按 EA-068 提示无法定位，不补取、不推断删除。
- runner 自动提交后的候选 SHA、密钥扫描、推送、同版双 job、初审与固定 SHA 技术终审尚未发生，均标“未核实”。

## 6. 后续接手

1. 先读 `docs/handoff/EA-068-memory-locate-window.md`、`docs/handoff/EA-069-history-report-binding.md` 与本文件，再读 `ui.py` 中 `show_memory`、`_history_run_binding_sets`、`_consume_memory_locate_intent`、`show_thread_runs`。
2. 复现顺序：先跑卡面专项 10 条；重点看 `test_locate_intent_rechecks_binding_before_jump_and_does_not_replay_after_fix` 的第二次历史读取变更；再跑定向回归与非 live 全量。
3. 适合用户亲自做的小改动：
   - 为 `_history_run_binding_sets` 补一个直接单测，覆盖 `report=None`、缺字段报告与正常报告的集合划分。
   - 调整“来源运行归属无法核实”提示文案并同步更新专项断言，确认不改变行为。
   - 在真实浏览器或测试数据库环境手工验证错配行与修复后的显式定位体验，记录与合成 AppTest 的差异。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 退修复现、`show_memory` 与定位意图复核、10 条专项 AppTest、相关回归与非 live 全量、空白/敏感扫描、本交接 | 本分支 diff、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_history_report_binding.py`、本文件 |
| 用户已亲自完成 | 任务卡方向、范围、红线与固定分支约束确认（由团队/用户提供） | 任务卡卡面 |
| 计划用户以后完成 | 考试后按第 6 节复现竞态、调整提示文案、真实环境核对、审查 runner 候选与双 job | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-069f-history-report-binding`
- 当前父提交短 SHA：`65a1d545`（完整 SHA 见最终回执；runner 自动提交后的候选完整 SHA 待生成，未核实）
- 累计父链（短 SHA，最近 6 个）：`65a1d545` ← `8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf`
- 本卡 diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_history_report_binding.py`；新增 `docs/handoff/EA-069F-history-report-binding.md`
- 累计 diff 清单（相对 `8d44fce7`）：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_evidence.py`、`tests/unit/test_workbench_memory.py`、`tests/unit/test_workbench_scenarios.py`、`tests/unit/test_workbench_trace.py`；新增 `tests/unit/test_history_report_binding.py`、`docs/handoff/EA-069-history-report-binding.md`、`docs/handoff/EA-069F-history-report-binding.md`
- 空白检查：`git diff --check` 退出码 0，无输出
- 敏感形态扫描：对最终 diff 新增行、新增文件与修改文件全文扫描 7 类模式，三类范围均 `hits=0`
- 未验证边界：真实浏览器/网络/模型/PostgreSQL/Redis/库存服务、live、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
