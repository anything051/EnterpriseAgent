# EA-078 记忆定位重绘优化交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-078-memory-locate-rerun`
基线：`15f687d7`（EA-077 已合并；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9`
范围：仅改工作台记忆定位点击、离线计时脚本与测试、新增独立脱敏实测归档与本交接；未改执行、权限、存储、API、依赖、锁文件、种子、迁移或旧归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成工作台单次渲染改动、脚本/测试更新、正式实测、聚焦回归、非 live 全量复跑、扫描与交接；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **定位点击由两次渲染降为单次（6 次 GET → 3 次 GET）**：在 `src/enterprise_rag/apps/enterprise_agent/ui.py` 新增 `_set_memory_locate_intent`，记忆卡内 `定位来源运行` 按钮改用 `on_click` 回调写入 `MEMORY_PENDING_RUN_KEY`，移除按钮处理函数里的 `st.rerun()`。回调在脚本运行前执行，随后同一次渲染中 `show_thread_runs` 照常重新请求 `/agent/session`、`/agent/threads` 与 `/agent/threads/{thread_id}/runs`（共 3 个只读 GET），并对照本次返回的 `locatable_run_ids` 消费与校验待定位意图，再切换到目标运行。
- **不缓存、不绕鉴权、不复用过期运行**：未引入任何请求缓存或跨渲染运行复用；每次点击后仍重新鉴权并重新读取运行列表，只有目标 `run_id` 仍在当前可定位集合内才切换，否则保留原选中并提示不可定位；身份/会话切换、运行读取失败、畸形运行列表等路径仍清理待定位意图。
- **保留 075F/076F 可见定位与只读断言**：来源标签“当前选中/其他运行”更新、唯一可见记忆卡选卡、待定位意图消费、三章（销售汇总/库存快照/仓库制度原文）、库存成功证据、首次失败记录、报告契约、旧销售文本缺席、只读快照不变、无新提交/恢复/工具/模型/记忆写入/重复请求等检查全部保留；错跳/异常/快照变化/重复请求计测量失败，标签/章节/证据/失败记录不符计业务契约失败，样本不丢弃。
- **离线计时脚本与专项测试更新为 EA-078 口径**：`scripts/memory_locate_timing.py` 的协议版本、运行前缀、分支、基准短 SHA 更新为 `ea-078-memory-locate-timing-v1` / `ea-078-memory-locate-timing` / `sol/ea-078-memory-locate-rerun` / `15f687d7`；`expected_window_requests` 由每类 2 次改为 1 次（共 3 个只读 GET），窗口/报告文案改为“`on_click` 回调后单次渲染”。专项测试 `tests/unit/test_memory_locate_timing.py` 同步断言 3 次 GET 与新归档前缀。
- **相关测试按单次渲染更新**：`tests/unit/test_memory_locate_window.py`、`tests/unit/test_history_report_binding.py` 的注入偏移与运行列表 GET 计数由 +2 改为 +1；`tests/unit/test_workbench_scenarios.py` 的端到端请求总数由 57 改为 54（三类 GET 各由 18 改为 17）。
- **新归档**：`docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230-033950-977ed472/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`），沿用 3 预热 + 30 正式、两组平衡轮转、P50 中位数与 P95 最近秩口径；不含原始载荷、线程/运行/证据标识、令牌或敏感值。
- **正式实测结果（来源：上述归档 `metrics.json` / `report.md`）**：`working` 30/30 有效，P50 64.71 ms，P95 98.22 ms，业务状态 `first_overview:30`；`episodic` 30/30 有效，P50 65.27 ms，P95 98.58 ms，业务状态 `first_overview:30`；两组测量失败 0、业务契约失败 0、窗口请求均为 3 个只读 GET（`min=max=3`，每组 total 90）、只读快照增量均为 0；预热各 3/3 有效。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、runner 敏感扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_locate_timing.py
   ```

2. 正式实测复现（默认自动分配新目录，拒绝覆盖旧归档与非空目录）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent python scripts/memory_locate_timing.py --samples 30 --warmup 3
   ```

3. 相关回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_workbench_*.py \
     tests/unit/test_demo_*.py tests/unit/test_overview_failure_rehearsal.py \
     tests/unit/test_comparison_*.py tests/unit/test_history_report_binding.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 工作台调用链：`_render_workbench` 先请求 `/agent/session`、`/agent/threads` 与 `/agent/threads/{thread_id}/runs` → `show_thread_runs` 通过 `_consume_memory_locate_intent` 校验并切换选中运行 → `show_report` / `_show_sections` / `show_tool_trace` 展示目标三章与证据 → `show_memory` 渲染记忆卡与 `memory-locate-<tier>-<index>` 按钮；点击后 `_set_memory_locate_intent` 在脚本运行前写入 `MEMORY_PENDING_RUN_KEY`，本次渲染由 `show_thread_runs` 消费，不再触发 `st.rerun()`。
6. 计时脚本调用链：`run_measurement` → `balanced_order` → 每样本 `SampleSession._setup`（全新 harness、登录、演示制度、新建会话、首轮概览注入首次库存超时并校验重试成功、次轮华东销售、加载记忆、基线快照、可见卡片唯一选卡）→ `measure_session` → `click_locate_button`（仅计时 `button.click().run()`）→ `_window_checks`（期望 3 个只读 GET）/ `_snapshot_checks` / `_inspect_located_ui` → `summarize_group` → `build_metrics` → `write_archive`。

## 3. 技术决策

- **用 `on_click` 回调替代按钮内 `st.rerun()`**：原实现点击后先完整渲染一次（3 个 GET），再 `st.rerun()` 触发第二次渲染（再 3 个 GET），合计 6 个只读 GET。改为回调在脚本运行前写入待定位意图，使同一次渲染即可完成鉴权、运行列表读取、意图校验与切换，实测降为 3 个只读 GET。替代方案（保留 `st.rerun()` 只做前端去重/缓存）被否决，因为会引入缓存或绕过每次鉴权/新鲜运行校验的风险。AI 按任务卡目标实施。
- **不缓存请求与运行列表**：为满足“严禁缓存绕鉴权/复用过期运行”，每次点击仍重新请求会话、线程与运行列表，并只对本次返回的可定位集合校验目标 `run_id`。AI 依据任务卡红线实施。
- **保持失败分类与不丢样口径**：沿用 EA-077 的测量失败/业务契约失败分列与分母保留策略，仅把窗口请求期望改为单次渲染的 3 个只读 GET。AI 依据 EA-077 既有口径实施。
- **归档隔离**：继续拒绝写入旧归档、其子目录、等价路径、损坏符号链接与非空目标；新增 EA-078 独立归档，不改写 EA-077 历史归档。AI 按任务卡“新归档、不动旧归档”实施。

## 4. 运行与测试

环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`；离线依赖已同步至项目 `.venv`，`network=false`。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `22 passed in 2.50s`（pass 22 / skip 0 / fail 0），退出码 0 |
| 相关回归（29 文件） | 第 2 节第 3 条 | `286 passed in 83.84s`（pass 286 / skip 0 / fail 0），退出码 0 |
| 正式实测 | 第 2 节第 2 条 | 写入 `docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230-033950-977ed472/`；`working` 30/30、P50 64.71 ms、P95 98.22 ms；`episodic` 30/30、P50 65.27 ms、P95 98.58 ms；两组失败 0、窗口请求均 3 个只读 GET；预热各 3/3 |
| 非 live 全量首轮 | 第 2 节第 4 条 | `1 failed, 1094 passed, 40 skipped, 5 deselected, 10 subtests passed in 166.07s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.91s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 4 条 | `1095 passed, 40 skipped, 5 deselected, 10 subtests passed in 138.56s`（pass 1095 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | `git add -N` 后 `git diff --check` 再 `git reset` | 退出码 0，无输出（覆盖新增文件） |
| 敏感模式扫描 | 新增/修改文件与归档全文，7 类模式 | `files_scanned=12 patterns=7 hits=0`（工作台、脚本、4 个测试、归档 5 文件、交接） |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-071/EA-075F/EA-076F/EA-077 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。

## 5. 问题与风险

- 本卡仅改工作台记忆定位点击路径，未改执行、权限、存储、API、依赖或模型；若后续调整 `ui.py` 的记忆卡渲染、来源标签、待定位消费或报告章节/重试导航，需要同步复跑本专项与相关回归。
- 计时只覆盖离线合成 AppTest 的“卡内定位点击→本次点击运行返回”；不代表真实浏览器布局/滚动、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或线上延迟。
- 首轮库存首次超时与重试为离线合成注入；重试路径包含生产固定退避，不是真实网络超时等待。
- 窗口请求口径固定为单次渲染的 3 个只读 GET；若未来 UI 再次改变渲染次数或新增只读请求，脚本会将其计为测量失败而不是静默放过，需要显式复核口径。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件、`docs/handoff/EA-077-memory-locate-timing.md`、`docs/handoff/EA-075F-memory-trace-rehearsal.md` 与 `docs/handoff/EA-076F-memory-source-labels.md`，再对照 `ui.py` 的 `_set_memory_locate_intent`、`show_memory`、`_consume_memory_locate_intent`、`show_thread_runs`，以及 `scripts/memory_locate_timing.py` 的 `expected_window_requests`、`_window_checks`、`measure_session`。
2. 复现顺序：先跑卡面专项，再跑相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `expected_window_requests` 中 `/agent/session` 次数改为 2，确认窗口请求模式失败并保留样本；把 `_set_memory_locate_intent` 临时改为写入错误 `run_id`，确认错配警告且不误跳；把 `ui.py` 中按钮临时改回 `st.rerun()`，确认窗口请求计数回到 6 并触发测量失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 工作台定位点击单次渲染改造、离线计时脚本与测试更新、EA-078 正式脱敏实测归档与交接；执行卡面专项、相关回归、非 live 全量首轮/隔离复跑/复跑、空白检查与敏感扫描 | 本文件、仓库 diff、归档 `report.md`/`metrics.json`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现“单次渲染 3 GET 定位首轮概览 → 三章/库存成功证据/首败记录 → 只读与请求核对”，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-078-memory-locate-rerun`
- 基线提交：`15f687d7`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`15f687d7` ← `5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`；候选完整 SHA 待 runner 回执确认
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`scripts/memory_locate_timing.py`、`tests/unit/test_memory_locate_timing.py`、`tests/unit/test_memory_locate_window.py`、`tests/unit/test_history_report_binding.py`、`tests/unit/test_workbench_scenarios.py`；新增 `docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230-033950-977ed472/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`）与 `docs/handoff/EA-078-memory-locate-rerun.md`；未修改旧归档
- 敏感模式扫描：新增/修改文件与归档全文 7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）`files_scanned=12 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 终审
