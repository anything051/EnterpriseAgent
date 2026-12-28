# EA-060 工具轨迹复用展示交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-060-trace-reuse`
基准：`6405bc51`（认领时核对 `origin/main` 与该 SHA 一致；完整 40 位 SHA 见最终回执）
继承：EA-059F 候选 `6405bc51`（工作树 HEAD 起始提交）
范围：工作台 UI、专项/回归测试、交接文档；未改 API、存储、执行逻辑、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成复现、实现、测试、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **严格复用判定**：新增 `_is_reused(step)`，仅当 `reused is True` 且 `status == "ok"` 时返回 `True`。字符串 `"false"`、`"true"`、整数 `1`、缺失值、非布尔值，以及 `failed`/`rejected`/未知状态均不肯定复用。
- **摘要与逐条展示**：`_tool_summary` 与 `tool_trace_rows` 统一改用 `_is_reused`。`show_tool_trace` 按审计条数汇总状态并追加明确复用数（如 `复用 1 条`）；复用条目在标题行标明 `已复用 · 原记录耗时 ...`，调用细节标明 `已复用保存结果 · 原记录耗时 ...`；非复用条目保持原展示。
- **不推算派生指标**：不展示或推算本轮新增执行数、节省时间、端到端延迟；不把复用条目的原记录耗时当成本轮耗时。报告独立统计 `重试 N 次 · 恢复时复用结果 N 条` 保持原样，不据审计行改写。
- **保留原顺序与证据联动**：`tool_trace_rows` 仍按审计顺序输出；`show_tool_trace` 的调用选择、报告章节定位、依据展示与跳转逻辑未变；不新增请求。
- **耗时降级**：`_format_elapsed` 与 `_format_seconds` 对负值、非有限值（NaN/Inf）、不可解析值、布尔值和溢出值统一返回 `耗时未知`。
- **旧报告可读**：缺失 `reused`、缺失字段、未知状态码、未知工具、悬空/重复依据仍按既有逻辑安全降级，不抛异常、不泄露原始标识或敏感字段。
- **测试覆盖**：新增严格复用/耗时单测；复用现有断网恢复夹具 `test_workbench_resume.harness` 与 `_arm_interruption` 增加真实恢复复用 AppTest 与超时重试 AppTest；扩展拒绝失败矛盾、旧数据异常、切换历史/线程与证据定位用例；同步更新工作台与场景回归的摘要断言。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()`。
2. 轨迹行构造：`show_tool_trace()` → `tool_trace_rows()` → `_tool_summary()` / `_is_reused()` / `_format_elapsed()`；证据联动仍由 `evidence_links()` 与 `_match_evidence()` 提供。
3. 恢复复用来源：`src/enterprise_rag/apps/enterprise_agent/agents/sessions.py` 的 `CoordinatedRun._journaled()` 命中已保存证据时，将原审计记录复制并标记 `reused=True`，保留原 `elapsed_ms`、`attempt` 与顺序；`report_agent()` 独立汇总 `reused_results`。
4. 专项测试：`tests/unit/test_workbench_trace.py`；恢复夹具来自 `tests/unit/test_workbench_resume.py`，底层为 `tests/unit/test_workbench_api.py` 的 `WorkbenchHarness`（内存会话存储、SQLite 记忆、真实 FastAPI 路由、真实 SessionService/LangGraph，仅 planner/tools/Redis 合成）。

## 3. 技术决策

- **用 `is True` 而非真值判断**：任务卡明确字符串 `"false"` 不得当复用，且旧数据可能把布尔写成字符串或数字；严格身份判断可避免 `bool("false")` 为真。AI 提议，符合任务卡。
- **复用需同时满足成功状态**：恢复复用只可能来自有证据的成功尝试；若审计记录与 `failed`/`rejected` 矛盾，或状态缺失/未知，则保守地不肯定复用。AI 提议，符合任务卡“缺失/异常/与失败矛盾时不肯定复用”。
- **不推算新增执行/节省时间/端到端延迟**：审计记录只携带单次尝试的原始耗时，无法可靠推导本轮新增执行或端到端节省；只展示审计条数、状态汇总、明确复用数和原记录耗时。AI 提议，符合任务卡。
- **报告统计与审计统计并列独立**：报告字段 `retries`/`reused_results` 是报告级独立统计，可能与旧报告或异常数据不一致；界面不改写、不互相校验覆盖，避免对不一致数据做过度推断。AI 提议。
- **耗时异常统一降级**：负值、NaN/Inf、不可解析与溢出值都显示 `耗时未知`，避免展示 `-1.00 ms`、`nan ms`、`inf ms` 或崩溃。AI 提议。
- **测试直接复用现有恢复夹具**：导入 `test_workbench_resume.harness` 与 `_arm_interruption`，不新建网络/外部服务替身，不引入额外依赖。AI 提议，符合任务卡“复用现有断网恢复夹具”。

## 4. 运行与测试

环境：Python 3.11.15。`uv run --offline pytest` 在本机仍因 `/tmp/uv-cache` 缺少 `pdfminer-six==20260107` 的离线索引条目而无法创建 `.venv`；沿用 EA-059F 的既有 Python 3.11.15 环境 `/tmp/old-venv-ea038/bin/python`，通过 `PYTHONPATH` 指向本工作区 `src` 与 `/tmp/uv-cache` 中按 `uv.lock` 版本和本机 WHEEL 标签筛选的缓存依赖执行同一套 pytest。仓库依赖、锁文件与代码未因此修改；runner 仍应以卡面 `uv run pytest` 在已同步环境实跑。

实测（2026-12-28，断网）：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `python -m pytest -q tests/unit/test_workbench_trace.py` | `16 passed in 5.36s`，0 failed |
| 工作台回归 | `python -m pytest -q tests/unit/test_workbench_*.py` | `88 passed in 39.15s`，0 failed |
| 恢复回归 | `python -m pytest -q tests/unit/test_workbench_resume.py tests/unit/test_workbench_reconcile.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_memory_reopen.py tests/unit/test_memory_write_recovery.py` | `69 passed in 14.34s`，0 failed |
| 非 live 全量 | `python -m pytest -q -m 'not live'` | `907 passed, 40 skipped, 5 deselected, 10 subtests passed in 73.68s`；pass/skip/fail = 907 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 相对 `origin/main` 的累计新增行与新增文件 | 见第 8 节 |

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例；未修改无关用例。

## 5. 问题与风险

- 本机未直接验证卡面 `uv run pytest` 的离线同步路径；runner 环境需确保依赖已同步（本机缓存缺 `pdfminer-six`）。
- 界面按审计行展示复用数，同时保留报告级 `reused_results` 独立统计；若旧报告或异常数据两者不一致，界面不自动调和，避免对不一致数据作推断。
- 复用展示只覆盖工作台轨迹；真实浏览器布局、窄屏体验、真实网络/模型/PostgreSQL/Redis/库存服务、live 用例与 holdout 均未验证。
- 未验证 runner 自动提交后的候选 SHA、推送、同版双 job、初审与固定 SHA 终审。

## 6. 后续接手

1. 先读 `ui.py` 中 `_format_elapsed`、`_format_seconds`、`_is_reused`、`_tool_summary`、`tool_trace_rows`、`show_tool_trace` 的改动；再读 `tests/unit/test_workbench_trace.py` 新增的严格复用单测、恢复复用 AppTest、超时重试 AppTest 与旧数据异常用例。
2. 复现顺序：先跑专项，再跑工作台回归与恢复回归，最后跑 `python -m pytest -q -m 'not live'`；确认 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把某条 `reused` 改成字符串 `"false"`，确认界面复用数减一且不再显示“已复用”；把复用条目的 `elapsed_ms` 改成 `-1`，确认显示“原记录耗时未知”；把一条 `status` 改为 `failed` 但保留 `reused=True`，确认不肯定复用。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现严格复用判定、状态汇总与复用数、逐条复用/原记录耗时展示、耗时降级、测试与扫描、交接文档 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现反例，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-060-trace-reuse`
- 基准/父提交短 SHA：`6405bc51`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：`6405bc51` ← `a548946` ← `661a55d` ← `6160fd5` ← `4b22a30` ← `12ab5c2`
- 相对主线累计差异：`git diff origin/main` 包含 EA-059F 与 EA-060 两阶段改动
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_trace.py`、`tests/unit/test_workbench_resume.py`、`tests/unit/test_workbench_scenarios.py`；新增 `docs/handoff/EA-060-trace-reuse.md`
- 累计扫描结果：相对 `origin/main` 的累计新增行与新增文件（含本交接文档）`files_scanned=5 patterns=8 lines_scanned=417 hits=0`
- 未验证边界：卡面 `uv run` 离线同步路径、真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
