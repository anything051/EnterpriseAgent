# EA-055 历史可见窗口告知与移出处理交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-055-history-window`
卡面模型：`deepseek-v4.1-flash`（`effort: ultra`；本轮断网合成，未调用任何模型服务）
基准/父提交：`38b7c75e`（EA-054-comparison-timing；完整 40 位 SHA 见最终回执）
范围：仅修改工作台 `ui.py`、专项单测并新增本交接；未改接口、存储、权限、依赖、模型提示或 054 测量脚本/历史归档。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、回归、扫描与本交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **窗口说明**：会话记录选择器旁新增 `已加载 N 条会话记录 · 仅显示最近 25 条` 说明；达到 25 条时补充“达到上限不代表一定有更早记录，也不代表记录已删除”，不推断更早记录存在或已删除。
- **当前记录移出**：刷新后若原当前记录不在已加载列表，工作台明确告警，清除 `source-` / `trace-call-` / `section-focus-` 与比较状态，清空旧选择并显示占位选择框，不把新记录静默当作原记录。
- **比较目标移出**：比较目标不在新加载列表时清除比较选择并明确告警，不自动替换为其他记录、不显示旧差额；当前记录仍在列表时保持当前记录与报告展示。
- **优先级保持**：显式新提交（`pending_run`）、记忆来源跳转（`MEMORY_PENDING_RUN_KEY`）、待核对提交（`PENDING_SUBMIT_KEY`）与恢复入口仍先于移出处理；移出处理不清除待核对提交状态。
- **专项测试**：复用 054 的 `scripts/comparison_timing.py` 合成 `SessionRun` 历史结构，在 `tests/unit/test_comparison_status.py` 新增 24/25 条窗口、同线程新增后返回最近 25、当前移出、比较目标移出、当前保持、窗口外记忆来源不误跳、切身份/线程隔离等断网 AppTest。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型输出与 live 用例。

## 2. 入口和调用链

1. 卡面专项命令：

   ```sh
   uv run pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py
   ```

2. 断网锁定专项（本轮实际执行）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py
   ```

3. 调用链：`AppTest.from_file(ui.py)` → `main` → `show_thread_runs`（窗口说明、当前记录移出检测、清证据/比较状态、占位选择）→ `show_report` / `show_sales_comparison`（比较目标移出检测、清选择、不显示旧差额）→ `show_memory`（仅对已加载窗口内运行提供定位）。
4. 输入输出：输入为已授权 `GET /agent/threads/{thread}/runs` 返回的最近最多 25 条运行记录及显式用户选择；输出为只读说明、告警与占位选择框，不新增旧记录查询、不发起业务写入或重执行。

## 3. 技术决策

- **上限常量与文案集中**：在 `ui.py` 定义 `HISTORY_WINDOW_LIMIT = 25`，窗口说明由 `_history_window_caption` 统一生成；替代方案是散落硬编码，但会与存储 `LIMIT 25` 口径漂移。
- **移出状态按线程隔离**：使用 `HISTORY_EVICTED_PREFIX + thread_id` 保存移出提示状态，并在切换身份/线程时清除；替代方案是仅依赖本次 rerun 的临时判断，但提示会在后续重绘中消失。当前记录被移出时清空 `enterprise_run-{thread}` 并以 `index=None` 渲染占位，避免 Streamlit 自动落到首条新记录。
- **比较目标移出按旧选择检测**：在 `show_sales_comparison` 比较 scope 变化前读取旧选择；旧选择不在新 `by_id` 时告警并清除。替代方案是仅清空不提示，但不满足明确告知与不误替换的可核验性。
- **复用 054 合成结构而非新造夹具**：测试通过 `test_comparison_timing.timing.build_history(25)` 切片/复制并生成确定性 UUID 变体，保持 `SessionRun` 与 `SalesData` 摘要契约；替代方案是手写松散字典，但会降低与生产结构的一致性。
- **局限**：UI 只能看到 API 已返回的列表，无法知道服务端是否存在第 26 条更早记录；文案只声明“达到上限不代表…”，不做数量推断。

## 4. 运行与测试

环境：CPython 3.11.15，uv 0.11.10，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，macOS arm64。依赖使用 `UV_CACHE_DIR=/tmp/uv-cache-full` 断网锁定缓存，未调用模型、数据库、网络或外部服务。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 卡面专项（原始命令） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py` | 66 passed，0 failed，8.01s |
| 断网锁定专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked pytest -q tests/unit/test_comparison_status.py tests/unit/test_sales_comparison.py` | 66 passed，0 failed，8.01s |
| 049F→055 比较链回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --no-sync pytest -q tests/unit/test_inventory_threshold.py tests/unit/test_evidence_digest.py tests/unit/test_sales_comparison.py tests/unit/test_comparison_rehearsal.py tests/unit/test_comparison_status.py tests/unit/test_comparison_timing.py` | 159 passed，0 failed，13.47s |
| 工作台与演示回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --no-sync pytest -q tests/unit/test_workbench_*.py tests/unit/test_demo_rehearsal.py` | 74 passed，0 failed，27.42s |
| 非 live 全量首次 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'` | 844 passed，1 failed，40 skipped，5 deselected，10 subtests passed，78.39s；失败为未改动的 CourseRAG 流式 AppTest 15s 超时 |
| 失败用例隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0 failed，0.88s |
| 非 live 全量复跑 | 同首次命令 | 845 passed，0 failed，40 skipped，5 deselected，10 subtests passed，54.97s |
| 语法检查 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --no-sync python -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_comparison_status.py` | 通过 |
| 空白检查 | `git diff --check`；`git diff --no-index --check /dev/null docs/handoff/EA-055-history-window.md` | 均无输出 |
| 敏感模式扫描 | 扫描 3 个改动/新增文件、2981 行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 0 命中 |

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例。非 live 首轮失败的 CourseRAG 流式 AppTest 与本次改动无交集，隔离复跑和完整复跑均通过；未修改该无关用例。未重跑 054 整套测量，未修改 `docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228/` 历史归档。

## 5. 问题与风险

- 覆盖范围是断网 AppTest 合成路径；未验证真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务或生产延迟。
- 窗口上限来自 `SessionStore.history` 既有 `LIMIT 25`；本卡未改存储或接口，UI 无法判断 25 条之外是否还有历史记录，因此只做非推断性告知。
- 非 live 全量首轮出现既有 CourseRAG 流式 AppTest 15s 超时（054 交接已记录同类偶发问题），隔离复跑和完整复跑通过；本轮未修复无关用例。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后同版双 job、初审与固定 SHA 终审均待后续流程核实。

## 6. 后续接手

1. 先读 `ui.py` 中 `HISTORY_WINDOW_LIMIT`、`_history_window_caption`、`_history_evicted_key`、`show_thread_runs` 与 `show_sales_comparison`，再对照 `tests/unit/test_comparison_status.py` 的 EA-055 测试段。
2. 复现顺序：先跑卡面专项，再跑比较链与工作台回归，最后跑非 live 全量；不要为本卡重跑 054 测量或修改归档。
3. 适合用户亲自做的小改动：在真实浏览器中分别制造第 26 次运行并核对当前记录移出/比较目标移出提示；在真实服务环境验证 24/25 条窗口与记忆来源移出；runner 推送后核对同版双 job、候选 SHA 与双审记录。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 设计并实现窗口说明、当前/比较目标移出处理、状态清理与优先级保持；复用 054 合成结构新增断网 AppTest；执行专项、比较链、工作台与非 live 全量；编写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现真实环境交互，核对推送后同版双 job 与双审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-055-history-window`
- 基准/父提交：`38b7c75e`（EA-054-comparison-timing；完整 40 位 SHA 见最终回执）
- 父链（短 SHA）：`38b7c75e`（EA-054）← `f31f2ac5`（EA-053）← `5f62a730`（EA-052）← `5be961c3`（EA-051）← `ef898263`（EA-050）
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_comparison_status.py`；新增 `docs/handoff/EA-055-history-window.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型输出、live 用例、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
