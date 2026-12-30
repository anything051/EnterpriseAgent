# EA-077 记忆回查定位计时交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-077-memory-locate-timing`
基线：`5da55008`（EA-076F 已合并；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9` ← `04c06fdc`
范围：仅新增离线计时脚本、专项测试、新独立脱敏实测归档与本交接；未改产品代码、旧归档、依赖、锁文件、权限、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成脚本、专项测试、正式实测、聚焦回归、非 live 全量复跑、扫描与交接；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **离线计时脚本**：新增 `scripts/memory_locate_timing.py`。每样本独立创建全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话，复用 EA-075F/EA-076F 同线程路径：首轮 `2026-06-02` 华南 `C300` 概览的首次库存调用注入 `inventory_timeout`、同运行重试成功；次轮 `2026-06-01` 华东销售并停在次轮选中；随后显式点击“加载记忆”，校验工作/情景各 2 条并记录基线快照。
- **两组同目标回查**：`working` 组从工作记忆卡、`episodic` 组从情景记忆卡回到同一首轮概览。选卡按可见层级（`**工作记忆 ` / `**情景记忆 `）、可见摘要（工作记忆为首轮问题、情景记忆为库存成功文本）和入口旁来源标签唯一匹配，再点击卡内唯一“定位来源运行”按钮；内部 `run_id` 仅用于点击后断言，不用于下标选卡。
- **计时窗口**：单调钟 `time.perf_counter` 仅包围卡内“定位来源运行”按钮点击至该次 AppTest 重跑返回；首轮、次轮、登录、演示制度、新建会话、加载记忆、选卡、校验与归档写入均在窗口外。专项测试用注入时钟确认每样本仅读取两次、每次 500 ms。
- **逐样本核验**：点击后核对实际选中首轮、待定位意图已消费、来源标签从“其他运行”更新为“当前选中”且另一条为“其他运行”；目标三章（销售汇总/库存快照/仓库制度原文）与文本；库存成功证据（第 3 条库存调用成功、安全库存对比、`/inventory/C300`、固定快照）；首次失败记录（审计序号 2 失败 `inventory_timeout`、审计摘要“成功 3/失败 1”、首次失败与重试关联）；只读快照不变；无新提交、恢复、工具/模型调用、记忆写入、记忆读取、任务提交及重复/额外请求。
- **失败分类与不丢样**：错跳、动作/应用异常、无效时长、待定位意图残留、只读快照变化、新提交/恢复/工具/模型/记忆写入请求、窗口请求模式不符或重复请求均计入 `measurement_error`；标签、章节、库存证据、首败记录、报告契约或目标界面文本不符计入 `business_error`。设置阶段异常也生成失败记录；所有样本保留在各组分母中。
- **统计与归档**：两组按轮转平衡顺序交错执行；各预热 3 次单列且不计入统计；正式各 30 次。P50 用 `statistics.median`，P95 用最近秩 `ceil(0.95 * n) - 1`，逐条样本保留 6 位小数毫秒，汇总四舍五入 2 位；无机器耗时门槛、不宣称线上性能或模型采纳。归档写入 `docs/evaluation_runs/enterprise/ea-077-memory-locate-timing-20261230-021247-b928bc6f/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`），不含原始载荷、线程/运行/证据标识、令牌或敏感值。
- **正式实测结果（来源：上述归档 `metrics.json` / `report.md`）**：`working` 30/30 有效，P50 75.84 ms，P95 111.90 ms，业务状态 `first_overview:30`；`episodic` 30/30 有效，P50 77.19 ms，P95 112.61 ms，业务状态 `first_overview:30`；两组测量失败 0、业务契约失败 0、窗口请求均为 6 个只读 GET、快照增量均为 0；预热各 3/3 有效。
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

5. 调用链：脚本 `run_measurement` → 平衡轮转 `balanced_order` → 每样本 `SampleSession._setup`（全新 harness、登录、演示制度、新建会话、首轮概览注入首次库存超时并校验重试成功、次轮华东销售、加载记忆、基线快照、可见卡片唯一选卡）→ `measure_session` → `click_locate_button`（仅计时 `button.click().run()`）→ 窗口请求检查 `_window_checks` / 快照检查 `_snapshot_checks` / 界面与报告检查 `_inspect_located_ui` → `summarize_group` → `build_metrics` → `write_archive`。
6. 工作台调用链：`_render_workbench` → `show_memory` 渲染记忆卡与 `memory-locate-<tier>-<index>` 按钮，点击写入 `MEMORY_PENDING_RUN_KEY` 并 `st.rerun()` → 下一轮 `show_thread_runs` 的 `_consume_memory_locate_intent` 消费并切换会话记录 → `show_report` / `_show_sections` / `show_tool_trace` 展示目标三章、库存成功证据与首次失败记录。

## 3. 技术决策

- **复用 075F/076F 路径而非新造场景**：首轮华南概览库存首次超时重试成功、次轮华东销售、工作/情景记忆回查与来源标签均已由前卡验证；本卡只量化“卡内定位点击→重跑返回”，避免改动产品或引入新状态。AI 按任务卡实施。
- **按可见内容唯一选卡**：以可见层级、摘要与入口旁来源标签匹配目标卡，并断言唯一命中与卡内唯一按钮；内部 `run_id` 只用于点击后实际运行断言，避免内部顺序或键名掩盖多卡歧义。AI 按 EA-076F 退修口径实施。
- **窗口请求口径明确为两次渲染的 6 个只读 GET**：按钮处理函数内的 `st.rerun()` 会产生两次 AppTest 渲染，每次读取 `/agent/session`、`/agent/threads` 与该线程 `/runs`；脚本要求恰好该模式，任何记忆读取、写入、任务提交、恢复或额外重复请求都计测量失败，避免把重绘读取误判为动作请求。AI 依据实测 UI 行为确定。
- **错跳/异常与业务契约失败分列**：错跳或异常按任务卡要求计测量失败；标签、三章、库存证据、首败记录、报告契约与界面文本不符计业务契约失败；两者都保留在分母与失败清单。AI 依据 EA-071/EA-072 既有口径实施。
- **归档隔离**：脚本拒绝写入旧归档目录、其子目录、等价路径、损坏符号链接、非空目标与并发抢占目标；显式输出目录创建后不会被误判为旧归档（仅排除当前目标本身，显式旧归档名仍受保护）。AI 按任务卡“不动旧归档”实施。
- **统计口径固定**：P50 用中位数，P95 用最近秩；预热单列不计入正式统计；不设耗时门槛，不外推浏览器/线上性能/模型采纳。AI 依据 EA-042/EA-071 口径实施。

## 4. 运行与测试

环境：CPython 3.11.15，Streamlit 1.67.0，httpx 0.28.1，pytest 9.2.0，`macOS-27.3.1-arm64-arm-64bit`；离线依赖已同步至项目 `.venv`，`network=false`。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `22 passed in 2.50s`（pass 22 / skip 0 / fail 0），退出码 0 |
| 相关回归（29 文件） | 第 2 节第 3 条 | `286 passed in 84.76s`（pass 286 / skip 0 / fail 0），退出码 0 |
| 正式实测 | 第 2 节第 2 条 | 写入 `docs/evaluation_runs/enterprise/ea-077-memory-locate-timing-20261230-021247-b928bc6f/`；`working` 30/30、P50 75.84 ms、P95 111.90 ms；`episodic` 30/30、P50 77.19 ms、P95 112.61 ms；两组失败 0；预热各 3/3 |
| 非 live 全量首轮 | 第 2 节第 4 条 | `1 failed, 1094 passed, 40 skipped, 5 deselected, 10 subtests passed in 163.42s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.95s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 4 条 | `1095 passed, 40 skipped, 5 deselected, 10 subtests passed in 138.22s`（pass 1095 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | `git add -N` 后 `git diff --check` 再 `git reset` | 退出码 0，无输出（覆盖新增文件） |
| 敏感模式扫描 | 新增/修改文件与归档全文，7 类模式 | `files_scanned=8 patterns=7 hits=0`（脚本、专项测试、归档 5 文件、交接） |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-071/EA-075F/EA-076F 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。
另按卡面原始命令 `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_locate_timing.py` 复跑，结果为 `22 passed in 2.84s`。

## 5. 问题与风险

- 本卡未改产品代码、API、存储、权限或模型；若后续调整 `ui.py` 的记忆卡渲染、来源标签、待定位消费或报告章节/重试导航，需要同步复跑本专项。
- 计时只覆盖离线合成 AppTest 的“卡内定位点击→重跑返回”；不代表真实浏览器布局/滚动、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或线上延迟。
- 首轮库存首次超时与重试为离线合成注入；重试路径包含生产固定退避，不是真实网络超时等待。
- 窗口请求口径固定为两次渲染的 6 个只读 GET；若未来 UI 改变 `st.rerun()` 次数或新增只读请求，脚本会将其计为测量失败而不是静默放过，需要显式复核口径。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件、`docs/handoff/EA-075F-memory-trace-rehearsal.md`、`docs/handoff/EA-076F-memory-source-labels.md` 与 `docs/handoff/EA-071-overview-submit-timing.md`，再对照 `scripts/memory_locate_timing.py` 的 `SampleSession._setup`、`measure_session`、`_window_checks`、`_snapshot_checks`、`_inspect_located_ui`、`summarize_group`，以及 `ui.py` 的 `show_memory`、`_consume_memory_locate_intent`、`_show_sections`。
2. 复现顺序：先跑卡面专项，再跑相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `GROUP_SPECS["working"]["target_summary"]` 临时改为另一条记忆摘要，确认唯一选卡断言失败；把 `expected_window_requests` 中 runs 次数改为 1，确认窗口请求模式失败并保留样本；把 `_inspect_located_ui` 的“首次失败”检查改为固定字符串，确认首败记录检查能捕获。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增离线记忆回查定位计时脚本、专项测试、正式脱敏实测归档与交接；执行卡面专项、相关回归、非 live 全量首轮/隔离复跑/复跑、空白检查与敏感扫描 | 本文件、仓库 diff、归档 `report.md`/`metrics.json`、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现“工作/情景记忆唯一选卡 → 定位首轮概览 → 三章/库存成功证据/首败记录 → 只读与请求核对”，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-077-memory-locate-timing`
- 基线提交：`5da55008`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`5da55008` ← `923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9` ← `04c06fdc`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`；候选完整 SHA 待 runner 回执确认
- diff 清单：新增 `scripts/memory_locate_timing.py`、`tests/unit/test_memory_locate_timing.py`、`docs/evaluation_runs/enterprise/ea-077-memory-locate-timing-20261230-021247-b928bc6f/`（`config.json`、`metrics.json`、`report.md`、`samples.jsonl`、`warmup.jsonl`）、`docs/handoff/EA-077-memory-locate-timing.md`；未修改既有文件
- 敏感模式扫描：新增/修改文件与归档全文 7 类模式（`sk-` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）`files_scanned=8 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 终审
