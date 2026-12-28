# EA-068 记忆来源定位窗口竞争交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-068-memory-locate-window`
基准：`3112e5dd`（EA-067 候选；开工前已核对当前 HEAD 与卡面基准一致）
父链（短 SHA，最近 6 个）：`3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6`
范围：仅修改工作台 `ui.py`、新增 EA-068 专项测试、本交接；未改 API、存储、权限、模型、依赖、演示文档、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡复现竞争、实现修复、编写专项测试与回归、完成交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **先复现再修复**：在修改 `ui.py` 前运行初始 7 条专项测试，结果为 6 failed / 1 passed；失败覆盖目标刚移出窗口时无提示、空列表后 B 重新出现时自动跳转、错误身份仍可跳转、原选择同时移出时缺少 055 提示等。
- **定位意图绑定当轮上下文**：`show_memory` 写入 `MEMORY_PENDING_RUN_KEY` 时补充 `identity`，与 `thread`、`run_id` 一起保存；不保存原始令牌，只保存既有身份摘要。
- **一次性消费并核验**：新增 `_consume_memory_locate_intent`，每次渲染先弹出意图；仅当身份、线程一致，`run_id` 为非空字符串且仍在本次已加载 `by_id` 内时才返回定位目标。其余情况立即丢弃，不补取、不重试、不写入。
- **失败明确提示**：目标不在已加载窗口或历史读取为空时显示“来源当前无法定位；未自动切换到其他记录，不推断记录已删除，也不会自动重试或补取。”；有效原选择及其报告/证据保留，原选择也移出时继续走 EA-055 的移出窗口清理与提示。
- **空窗口/异常不留旧跳转**：空列表、运行记录格式异常、常规运行列表读取失败、待核对提交阻塞等路径都会消费或清除待定位意图；同时通过 `_remember_history_selection` 记住原选择，恢复渲染时优先还原原选择，避免 Streamlit 控件状态被清理后默认选中新的首条记录（例如 B 重新出现时自动跳 B）。
- **保留既有规则**：正常来源定位仍只清证据定位与比较状态（`source-`/`trace-call-`/`section-focus-`/`sales-comparison-`），不额外请求记忆；待核对提交、显式提交、恢复、预览标注、替代关系与 055 窗口行为均未改动。
- **专项测试**：新增 `tests/unit/test_memory_locate_window.py`，共 9 条断网合成 AppTest，覆盖：目标移出但 A 仍在、空窗口后 B 再出现、正常定位一次性与证据清理、坏/错身份/错线程意图、身份与线程切换、运行列表读取失败、原选择同时移出沿用 055、运行记录格式异常、待核对提交阻塞。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、密钥扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live、holdout、真实模型采纳未验证。

## 2. 入口和调用链

1. 卡面专项（本地离线缓存环境）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_locate_window.py
   ```

2. 记忆、窗口、提交核对、演示与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_comparison_*.py \
     tests/unit/test_workbench_*.py tests/unit/test_demo_*.py
   ```

3. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

4. 调用链：`show_memory` 点击“定位来源运行” → 写入 `{identity, thread, run_id}` 到 `MEMORY_PENDING_RUN_KEY` → `st.rerun()` → `main` 读取当前会话运行列表 → `show_thread_runs` 调用 `_consume_memory_locate_intent` 一次性核对 → 成功时 `_clear_evidence_state` 并选中目标运行；失败时提示“来源当前无法定位”并保留有效原选择；随后仍执行 055 的窗口移出检测。空列表/格式异常/读取失败/待核对阻塞路径在 `show_thread_runs` 或 `main` 中清除意图并记住原选择。

## 3. 技术决策

- **意图一次性消费而非缓存重试**：任务要求“完成一次定位”且“不自动重试、不补取”，因此在 `show_thread_runs` 入口即弹出，避免空列表提前返回或阻塞渲染留下旧意图。AI 提议。
- **身份写入待定位意图**：只比较 `thread` 无法覆盖身份切换后的极端残留；写入既有 `identity` 摘要可在消费时再次核对，不接触原始令牌。AI 提议。
- **失败保留原选择、原选择移出走 055**：定位失败不改当前选中键，也不清证据；只有原选择本身不在已加载窗口时才由既有 055 逻辑清理并提示，避免把 A 误判为定位成功。AI 提议。
- **跨空窗口记住原选择**：Streamlit 在控件未渲染时会清理 widget key；若不保存，空列表后 B 重新出现可能默认选中首条 B。新增非 widget 的 `enterprise_run-saved-<thread>`，沿用 `enterprise_run-` 前缀清理规则，随身份/线程切换自动清除。AI 提议。
- 决策归属：以上均为 AI 按任务卡与既有 055/058F/059F/066 结构作出的工程决定；任务卡方向、范围与红线由团队/用户确认。

## 4. 运行与测试

环境：macOS（Asia/Shanghai）、Python 3.11.15（项目 `.venv` 由 uv 管理）、离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未启动 PostgreSQL、Redis、Ollama、库存服务或网络。首次使用默认 `/tmp/uv-cache` 时因缓存元数据版本不兼容（`.msgpack` 与当前 uv 的 `.http`）离线解析失败，改用已备完整缓存 `/tmp/uv-cache-full` 执行 `uv sync --locked --offline --extra agent`（无网络）；卡面命令随后可直接复跑。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 修复前复现 | 初始 7 条专项测试 | 6 failed，1 passed；失败覆盖目标移出无提示、空窗口后自动跳 B、错误身份可跳转等 |
| 卡面专项 | `pytest -q tests/unit/test_memory_locate_window.py` | 9 passed，0 failed，4.08s |
| 定向回归 | `pytest -q tests/unit/test_memory_*.py tests/unit/test_comparison_*.py tests/unit/test_workbench_*.py tests/unit/test_demo_*.py` | 240 passed，0 failed，64.35s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，988 passed，40 skipped，5 deselected，10 subtests passed，120.59s；失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.95s |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | 989 passed，40 skipped，0 failed，5 deselected，10 subtests passed，94.75s |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感形态扫描 | 对最终 diff 新增行与新增文件扫描 7 类模式 | 三类范围均 hits=0 |

关键断言：

- 目标移出但 A 仍在：点击来源 B 后的下一次历史读取移除 B，AppTest 显示“来源当前无法定位”，选择仍为 A 且 A 报告可见；后续 B 重新出现不会自动跳 B。
- 空窗口后 B 再出现：下一次读取为空时提示无法定位并清除意图；仅 B 恢复时选择保持为空，不自动选中 B。
- 正常定位：仍一次性选中目标 B，清除 A 的 `trace-call-`/`section-focus-` 等证据状态，不新增记忆读取、任务写入、恢复或来源请求。
- 错身份/错线程/坏 `run_id`：不跳转；同身份同线程但不可核目标给出明确提示，其余静默丢弃。
- 原选择也移出：同时显示“来源当前无法定位”和 055 原当前记录移出窗口提示，选择清空且不自动切换新记录。
- 运行列表读取失败/格式异常/待核对提交阻塞：待定位意图清除，恢复后不跳转，原选择在仍可加载时恢复。

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例；非 live 首次 CourseRAG AppTest 为既有偶发问题（EA-067 交接亦记录同类偶发），隔离复跑与全量复跑均通过。新测试为断网合成 AppTest，不代表真实模型、数据库、库存服务或浏览器验收。

## 5. 问题与风险

- 定位只针对当前已加载窗口；目标移出或列表为空时明确提示无法定位，不推断删除、不补取、不自动重试。
- 跨空窗口保存的原选择是本地 session state 的非 widget 键，不落库、不发请求；身份/线程切换会随 `enterprise_run-` 前缀清理。
- 未验证真实浏览器布局与窄屏可读性；未验证真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、holdout 或真实模型采纳。
- 未执行 runner 密钥扫描、自动提交、推送及推送后的同版双 job；未进入初审/终审，未合并 main。
- 036 继续暂缓，本卡未触碰。

## 6. 后续接手

1. 先读 `ui.py` 的 `show_memory` 定位按钮、`_consume_memory_locate_intent`、`_remember_history_selection`、`show_thread_runs`，再读 `tests/unit/test_memory_locate_window.py` 的 9 条 AppTest。
2. 复现顺序：先跑卡面专项，再跑记忆/窗口/提交核对/演示/工作台回归，最后跑非 live 全量；确认 40 skip 与 5 deselected 的来源。
3. 适合用户亲自做的小改动：把 `RacyLocateAPI` 的移出时机提前到点击当轮，确认不误跳；在空窗口后只恢复 B，确认选择仍为空；把待定位意图的 `identity` 改成其他值，确认静默丢弃且不跳转。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现定位窗口竞争、实现身份绑定与一次性消费、失败提示与原选择保留、跨空窗口选择恢复、专项 AppTest、回归/非 live 全量、空白与敏感扫描、交接文档 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现竞争反例、核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-068-memory-locate-window`
- 当前基准/父提交短 SHA：`3112e5dd`（完整 40 位 SHA 见最终回执；候选提交由 runner 自动提交）
- 父链（短 SHA，最近 6 个）：`3112e5dd` ← `c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_memory_locate_window.py`、`docs/handoff/EA-068-memory-locate-window.md`
- 空白检查：`git diff --check` 退出码 0，无输出
- 扫描结果：对最终 diff 新增行、新增文件与修改文件全文执行 7 类模式扫描（OpenAI `sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制），三类范围均 `hits=0`
- 未验证边界：真实浏览器/网络/模型/PostgreSQL/Redis/库存服务、live、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
