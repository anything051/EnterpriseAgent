# EA-060F 审计条数表述退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-060f-trace-reuse`
基准：`0e5353ce`（继承 EA-060 候选；完整 40 位 SHA 见最终回执）
父链：`0e5353ce` ← `6405bc51` ← `a548946` ← `661a55d` ← `6160fd5` ← `4b22a30`
范围：工作台汇总文案、专项/回归断言、交接文档；不改 API、存储、执行逻辑、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、断言更新、测试、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **汇总口径改为审计条数**：`show_tool_trace` 将汇总前缀「共 N 次调用」改为「共 N 条审计记录」，明确分母是审计记录条数，不是本轮工具调用次数；恢复时复制并标记 `reused=True` 的原记录属于审计记录，但不是本轮调用。
- **复用数标明为子集**：复用统计改为「其中已确认复用 M 条」，仍基于严格 `_is_reused`（`reused is True` 且 `status == "ok"`）；字符串 `"false"`/`"true"`、整数、失败、拒绝或未知状态均不计入。
- **保留原有统计**：成功/拒绝/失败/未知状态统计保持原样；报告级「重试 N 次 · 恢复时复用结果 N 条」原样保留，不根据审计行改写；不推算本轮执行次数、新增执行数、节省时间或端到端延迟。
- **断言同步**：`tests/unit/test_workbench_trace.py`（8 处）、`tests/unit/test_workbench_resume.py`（1 处）、`tests/unit/test_workbench_scenarios.py`（3 处）中旧「共 N 次调用 … 复用 M 条」锁定断言全部改为新口径；其余 EA-060 行为断言未改。
- **未回退既有行为**：严格 `_is_reused`、复用条目原记录耗时展示与异常降级、审计原顺序、证据联动、报告统计独立性均保持不变。
- **退修关系**：本卡是对 EA-060 交接（`docs/handoff/EA-060-trace-reuse.md`）中汇总文案的表述退修；EA-060 的实现行为不变，仅修订审计条数口径与关联断言。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()`。
2. 汇总文案：`show_tool_trace()` 先调用 `tool_trace_rows()` 生成审计行，再按 `len(rows)` 与状态计数拼接汇总 caption；复用数来自 `row["reused"]` 之和。
3. 严格复用判定：`tool_trace_rows()` → `_tool_summary()` / `_is_reused()` / `_format_elapsed()`；证据联动仍由 `evidence_links()` 与 `_match_evidence()` 提供。
4. 报告统计：`show_report()` 独立展示报告字段 `retries` 与 `reused_results`，与审计行汇总并列展示、互不覆盖。

## 3. 技术决策

- **用「审计记录」而非「调用」**：审计行既包含本轮实际尝试，也包含恢复时复用并标记的原记录；以「调用次数」作分母会把复用条目误计为本轮调用。AI 提议，任务卡明确要求。
- **复用数使用「其中已确认复用 M 条」**：强调复用数是审计记录的子集，且「已确认」对应严格 `_is_reused`；`M=0` 时也保留该字段，保持无复用和旧数据场景的展示一致。AI 提议，任务卡给出示例。
- **只改汇总口径，不扩大文案范围**：`工具调用链`、`查看单次调用依据`、`该次调用未成功` 等文案指向单条交互或单条原因，不属于本次汇总分母表述；为遵守最小退修范围未改动。AI 提议。
- **不推算派生指标**：沿用 EA-060 决策，审计记录无法可靠推导本轮执行次数、新增执行数、节省时间或端到端延迟。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15，断网。卡面 `uv run --offline pytest -q tests/unit/test_workbench_trace.py` 在本机仍因 `/tmp/uv-cache` 缺少 `pdfminer-six==20260107` 的离线条目而在创建 `.venv` 时失败（与 EA-060 记录一致）；随后沿用 EA-060 已验证的 `/tmp/old-venv-ea038/bin/python`，通过 `PYTHONPATH` 指向本工作区 `src` 与 `/tmp/uv-cache` 中按锁文件版本和本机 WHEEL 标签筛选的缓存依赖，执行同一套 pytest。未修改依赖、锁文件或代码环境。

实测（2026-12-28，断网）：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `python -m pytest -q tests/unit/test_workbench_trace.py` | `16 passed in 6.00s`，0 failed |
| 工作台回归 | `python -m pytest -q tests/unit/test_workbench_*.py` | `88 passed in 40.29s`，0 failed |
| 恢复回归 | `python -m pytest -q tests/unit/test_workbench_resume.py tests/unit/test_workbench_reconcile.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_memory_reopen.py tests/unit/test_memory_write_recovery.py` | `69 passed in 15.32s`，0 failed |
| 非 live 全量 | `python -m pytest -q -m 'not live'` | `907 passed, 40 skipped, 5 deselected, 10 subtests passed in 81.50s`；pass/skip/fail = 907 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 相对 `origin/main` 的累计新增行与新增文件 | 见第 8 节 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例；未修改无关用例。

## 5. 问题与风险

- 本机未直接验证卡面 `uv run pytest` 的离线同步路径；runner 环境需确保依赖已同步（本机缓存缺 `pdfminer-six`）。
- 界面仍保留 `工具调用链`、`查看单次调用依据`、`该次调用未成功` 等历史文案，均非本次审计汇总分母；若后续要求全面统一措辞，应另开任务卡。
- 审计汇总与报告级 `reused_results` 仍为独立统计；若旧报告或异常数据两者不一致，界面不自动调和，避免过度推断。
- 真实浏览器布局、真实网络/模型/PostgreSQL/Redis/库存服务、live 用例与 holdout 均未验证。
- 未验证 runner 自动提交后的候选 SHA、推送、同版双 job、初审与固定 SHA 终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 中 `show_tool_trace` 的汇总两行，再检索测试中的新口径断言。
2. 复现顺序：先跑专项，再跑工作台回归与恢复回归，最后跑 `python -m pytest -q -m 'not live'`；确认 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把某条复用记录的 `reused` 改成字符串 `"false"`，确认「其中已确认复用」减一且不再显示「已复用」；把一条 `status="failed"` 的记录保留 `reused=True`，确认不计入已确认复用；保持审计条数不变，确认汇总前缀显示「条审计记录」。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 修改审计汇总口径、更新 12 处旧断言、运行专项/回归/非 live 全量、敏感模式扫描、撰写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现文案与反例，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-060f-trace-reuse`
- 基准/父提交短 SHA：`0e5353ce`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：`0e5353ce` ← `6405bc51` ← `a548946` ← `661a55d` ← `6160fd5` ← `4b22a30`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_trace.py`、`tests/unit/test_workbench_resume.py`、`tests/unit/test_workbench_scenarios.py`；新增 `docs/handoff/EA-060F-trace-reuse.md`
- 累计扫描结果：相对 `origin/main` 的累计新增行与新增文件（含本交接文档）`files_scanned=6 patterns=7 lines_scanned=497 hits=0`
- 未验证边界：卡面 `uv run` 离线同步路径、真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
