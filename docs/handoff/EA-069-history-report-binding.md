# EA-069 历史报告归属绑定交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-069-history-report-binding`
基准：`8d44fce7`（EA-068 候选；开工前核对 `origin/main` 与该完整 SHA 一致，本地 `main` 引用较旧未采用）
父链（短 SHA，最近 5 个）：`8d44fce7` ← `3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf`
范围：仅修改工作台 `ui.py`、新增 EA-069 专项测试、最小校正 4 个既有测试夹具、本交接；未改 API、存储、权限、依赖、演示文档、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡复现错配、实现修复、编写专项测试与回归、校正夹具、完成交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **先复现再修复**：修改 `ui.py` 前新增 `tests/unit/test_history_report_binding.py` 7 条断网合成 AppTest，初始结果为 4 failed / 3 passed；失败覆盖普通选择错配、记忆来源定位错配、失效焦点与比较状态清理、有效比较混入错配记录。
- **归属校验**：新增 `_report_matches_run` 与 `_report_binding_mismatch`；线程历史行仅在 `report` 为 dict 且 `report.task_id == run_id` 时视为已绑定。
- **错配处理**：`show_thread_runs` 命中错配时显示“报告归属无法核实”警告，清空证据/焦点/比较状态与待定位意图，不调用 `show_report`、不进入销售比较、不提供“继续任务”或定位入口，不自动改选、补查、写入或重试；`report=None` 仍走原有“继续任务”恢复。
- **比较隔离**：`show_sales_comparison` 的候选列表排除错配运行；`_sales_record_from_run` 的 `task_id` 检查保留作纵深防御。
- **保留边界**：`_valid_run_rows(..., expected_run_id=...)` 的提交核对严格判定未改；非线程单报告（`POST /agent/tasks`）不经过线程绑定校验。
- **夹具校正**：4 个既有测试文件中线程历史夹具的 `report.task_id` 原先与 `run_id` 不一致，与真实线程契约（`sessions.py` 写入 `task_id=self.run`）不符；最小校正为 `task_id = run_id`，并让线程 PUT 替身按运行 ID 绑定新报告，未改动任何原断言。
- **专项测试**：7 条覆盖普通选择错配、记忆来源定位错配与重绘、焦点/比较状态清理、修正后恢复、比较选项排除错配、`report=None` 恢复、提交核对严格判定、非线程独立报告。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、密钥扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live、holdout、真实模型采纳未验证。

## 2. 入口和调用链

1. 卡面专项（本地离线缓存环境）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_history_report_binding.py
   ```

2. 定向回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_comparison_*.py \
     tests/unit/test_workbench_*.py tests/unit/test_demo_*.py \
     tests/unit/test_sales_comparison.py tests/unit/test_tiered_memory.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 调用链：`main` 读取 `/agent/threads/{thread}/runs` → `_valid_run_rows` 做结构校验（待提交核对仍带 `expected_run_id` 严格比对）→ `show_thread_runs` 选择运行 → 新增 `_report_binding_mismatch` 判定 `report.task_id != run_id` → 错配时清状态并显示“报告归属无法核实”，正常时 `show_report` → `show_sales_comparison`（候选排除错配）。来源定位：`show_memory` 写 `MEMORY_PENDING_RUN_KEY` → `_consume_memory_locate_intent` 一次性消费 → 选中目标运行 → 同一归属校验拦截错配。

## 3. 技术决策

- **在渲染入口而非全局行校验拦截**：若把 `_valid_run_rows` 改成对所有历史行强制 `task_id == run_id`，一条错配会让整段历史报“格式无法确认”，正常 A 无法查看、也无法手动重选。因此在 `show_thread_runs` 按选中行判定并提示，保留正常 A 与提交核对严格判定。AI 提议。
- **错配时清空证据/焦点/比较状态**：错配报告不渲染，旧焦点若保留可能在修正后指向错误章节；`_clear_evidence_state` 同时清 `source-`/`trace-call-`/`section-focus-`/`sales-comparison-`。AI 提议。
- **比较候选项排除错配**：错配运行不应以任何比较身份出现，即使 `_sales_record_from_run` 已有二次检查；排除后正常 A 的比较选项更干净。AI 提议。
- **夹具最小校正**：真实契约下线程运行报告的 `task_id` 等于 `run_id`（`sessions.py` 的 `report_agent` 与 `ScenarioAPI` PUT 均如此）；旧夹具不一致属合成数据错误，校正不削弱断言。AI 提议。
- 决策归属：以上均为 AI 按任务卡与既有 055/068 结构作出的工程决定；任务卡方向、范围与红线由团队/用户确认。

## 4. 运行与测试

环境：macOS（Asia/Shanghai）、Python 3.11.15（项目 `.venv` 由 uv 管理）、离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；断网，无外部服务、模型或真实数据。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 修复前复现 | 新增专项 7 条（修改 `ui.py` 前） | 4 failed，3 passed；失败覆盖普通选择、来源定位、焦点清理、比较隔离 |
| 卡面专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_history_report_binding.py` | 7 passed，0 failed，2.35s |
| 定向回归（夹具校正后） | `pytest -q tests/unit/test_memory_*.py tests/unit/test_comparison_*.py tests/unit/test_workbench_*.py tests/unit/test_demo_*.py tests/unit/test_sales_comparison.py tests/unit/test_tiered_memory.py` | 296 passed，0 failed，68.68s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，995 passed，40 skipped，5 deselected，10 subtests passed，124.83s；失败为既有偶发 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.90s |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | 996 passed，40 skipped，0 failed，5 deselected，10 subtests passed，97.07s |
| live 单列 | `pytest -q -m live` | 5 skipped（未配置 `RAG_RUN_LIVE`/`RAG_TEST_DATABASE_URL`），1036 deselected |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感形态扫描 | 对最终 diff 新增行、新增文件与本交接扫描 7 类模式 | 7 类均 hits=0 |

关键断言：

- 普通选择错配 B：显示“报告归属无法核实”，不显示错配标题/正文/任务 ID、不渲染“业务报告/工具调用链/销售报告只读比较”，无“继续任务/定位对应章节”，选择保持 B，请求全为 GET；切回 A 正常。
- 记忆来源定位错配 B：同样提示且不泄漏错配内容，`MEMORY_PENDING_RUN_KEY` 被清除，重绘不自动改选/重试/补取；修正 `task_id` 后重绘即正常显示 B 并可比较。
- 焦点清理：A 的 `section-focus-`/`trace-call-` 与已选 `sales-comparison-` 在定位到错配 B 后全部清除，页面不显示“▶ 当前定位章节”或旧差额；修正后恢复可选。
- 比较隔离：正常 A 的比较选项只含有效运行，不含错配 C；选择错配 C 为当前记录时不显示比较。
- 边界保留：`report=None` 仍显示“这次任务尚未生成报告”与“继续任务”，点击发送 1 次 resume POST；`_valid_run_rows([row])` 接受仅结构合法的错配行，但带 `expected_run_id` 时返回 `None`；非线程单报告使用独立 `task_id` 仍正常渲染。

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例；首次非 live 全量为既有 CourseRAG AppTest 偶发失败（EA-067/EA-068 交接亦记录同类偶发），隔离复跑与全量复跑均通过。新测试为断网合成 AppTest，不代表真实模型、数据库、库存服务或浏览器验收。

## 5. 问题与风险

- 本地无真实 PostgreSQL/Redis/Ollama/库存服务与真实模型；所有断言为断网合成 AppTest，不代表真实部署验收。
- 首次非 live 全量出现既有 CourseRAG AppTest 偶发失败（EA-067/EA-068 交接亦有记录），隔离复跑通过；未修改该用例。
- live 5 条未执行（缺 `RAG_RUN_LIVE` 与测试数据库配置），未核实。
- 提交核对路径仍对整批历史做严格 `task_id` 校验：若待核对期间历史里存在其他错配行，会进入“服务端运行记录格式无法确认”的保守分支；这是既有严格判定，本卡未改动。
- 未改 API/存储，历史接口仍会返回错配行；防护在工作台渲染层。

## 6. 后续接手

1. 先读 `docs/handoff/EA-068-memory-locate-window.md` 与本文件，再读 `ui.py` 中 `show_thread_runs`、`show_sales_comparison` 与新增 `_report_matches_run`/`_report_binding_mismatch`。
2. 复现：运行卡面专项命令，观察 7 条 AppTest 的错配与恢复断言；再跑非 live 全量确认无回归。
3. 适合用户亲自做的小改动：
   - 在 `tests/unit/test_history_report_binding.py` 增加“错配报告为 `partial`/`denied` 状态”用例，验证仍只提示归属无法核实且不泄漏缺失工具标签。
   - 把“归属无法核实”提示文案改为团队最终口径，并同步更新专项断言。
   - 在真实浏览器/测试数据库环境核对历史接口返回错配行时的表现，记录与合成环境的差异。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现、`ui.py` 归属校验与比较过滤、7 条专项测试、4 个既有夹具最小校正、回归、扫描、本交接 | 本分支提交；`tests/unit/test_history_report_binding.py`；`src/enterprise_rag/apps/enterprise_agent/ui.py` |
| 用户已亲自完成 | 任务卡方向、范围与红线确认（由团队/用户提供） | 本卡卡面 |
| 计划用户以后完成 | 考试后按调用链讲解、独立复现、选择并验证提示文案/边界场景、真实环境核对 | 上述“后续接手” |
