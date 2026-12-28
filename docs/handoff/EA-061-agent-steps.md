# EA-061 Agent 步骤记录展示交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-061-agent-steps`
基准：`e32beb4`（EA-060F 候选；完整 40 位 SHA 见最终回执）
父链：`e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d` ← `6160fd5`
范围：仅工作台 `ui.py`、专项测试与交接文档；未改 API、存储、执行、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、扫描与文档；用户/团队确认方向与红线；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **步骤展示**：`_show_execution_record` 在“任务执行记录”内按报告 `agent_steps` 原顺序展示 `Agent 步骤 N · 白名单角色 · 步骤记录耗时`，保留重复角色；同时保留“Agent 角色路径”箭头路径。
- **口径区分**：步骤区明确标注“按报告原顺序，可能含恢复前历史；步骤记录耗时不等同工具审计、模型调用或任务总时长，不做相加推导”。不把恢复前历史标成“本轮新增”，不把步骤映射到单条工具，不做延迟求和。
- **角色白名单**：新增 `AGENT_STEP_ROLES` 与 `_agent_step_role`；仅展示主管/数据/知识/报告四类角色。`name` 为列表、字典、未知字符串或非字符串时统一显示“未知角色”，不回显原值。
- **耗时降级**：新增 `_agent_step_elapsed`，复用 `_format_elapsed` 并捕获异常；缺失、布尔、负数、非有限、溢出或自定义对象抛错时显示“耗时未知”。展示不触发新请求，不读取或展示 `call_id`、`execution_key` 等内部字段。
- **旧报告兼容**：`agent_steps` 缺失时不渲染步骤区；空列表显示“Agent 步骤：未记录”；非列表显示“Agent 步骤：未知”。`_valid_report_shape` 不再强制要求 `agent_steps` 为列表，避免线程模式把旧报告或畸形步骤直接判为无效。
- **测试补充**：新增真实进程内正常报告对照、恢复流程步骤断言、重复与畸形步骤降级、辅助函数异常值单测、历史切换无残留与旧/空/非列表报告兼容；保留 060F 审计汇总、报告重试/复用统计与证据联动断言。
- **未完成/待验证**：runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、网络、模型、PostgreSQL、Redis、库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_thread_runs()` / `show_report()` → `_show_execution_record(report)`。
2. 报告来源：`sessions.CoordinatedRun` 的 `supervisor` / `data_agent` / `knowledge_agent` / `report_agent` 节点调用 `CoordinatedRun.step()`，生成 `AgentStep(name, elapsed_ms)` 并写入 `AgentReport.agent_steps`；恢复时沿用检查点中的历史步骤。
3. 线程模式校验：`_valid_run_rows()` → `_valid_report_shape()`；`agent_steps` 改为可选字段，展示层对缺失、空、非列表与畸形条目安全降级。
4. 展示格式化：`_show_execution_record` → `_agent_step_role()` / `_agent_step_elapsed()` → `_format_elapsed()`；不发起请求，不展示内部字段。

## 3. 技术决策

- **不改 `sessions.py`**：现有 `CoordinatedRun.step()` 已按执行顺序记录 `AgentStep(name, elapsed_ms)`，并在报告中原样保留重复角色与恢复历史；本卡问题在展示层，最小改动为只改工作台与测试。AI 提议。
- **`agent_steps` 在校验层可选**：旧报告可能没有该字段；线程模式若强制要求列表会导致整份报告不可读，因此移除该必需项，由展示层区分“未记录/未知”。AI 提议。
- **逐步展示但不求和**：步骤耗时只逐条呈现，不推导延迟、不把步骤与工具审计一一对应；恢复历史按报告记录展示并明确标注。AI 提议，任务卡明确要求。
- **白名单与异常安全**：角色只经白名单映射；耗时通过共享 `_format_elapsed` 并在步骤辅助函数捕获异常，保证异常数据不破坏整页渲染。AI 提议，任务卡明确要求。

## 4. 运行与测试

环境：Python 3.11.15；断网；使用本工作区 `.venv`（由本地离线缓存 `/tmp/uv-cache-full` 同步 `agent` 与 `course` extras）；仅合成数据，无外部服务与密钥。

实测（2026-12-28，断网）：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_workbench_trace.py` | `20 passed in 5.65s`，0 failed |
| 工作台回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_*.py` | `92 passed in 36.72s`，0 failed |
| 恢复回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q tests/unit/test_workbench_resume.py tests/unit/test_workbench_reconcile.py tests/unit/test_agent_graph_resume.py tests/unit/test_agent_interrupted_attempt.py tests/unit/test_agent_recovery_report.py tests/unit/test_agent_report_recovery.py tests/unit/test_agent_checkpoint_version.py tests/unit/test_memory_reopen.py tests/unit/test_memory_write_recovery.py` | `69 passed in 13.74s`，0 failed |
| 非 live 全量 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline pytest -q -m 'not live'` | `911 passed, 40 skipped, 5 deselected, 10 subtests passed in 70.93s`；pass/skip/fail = 911 / 40 / 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 相对 `origin/main` 的累计新增行与新增文件 | 见第 8 节 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例；未修改无关用例。`uv run` 默认缓存路径在沙盒内不可写，故显式设置 `UV_CACHE_DIR=/tmp/uv-cache-full`。

## 5. 问题与风险

- 本机 `uv run` 默认缓存路径不可写；runner 环境需确保依赖已同步或提供可写缓存目录。
- `_valid_report_shape` 放宽了 `agent_steps` 的类型约束；展示层已安全降级，但若后续有其他消费者依赖严格校验，应另行评估。
- 步骤耗时来自合成进程内报告或本地执行记录，不能外推为线上延迟、模型耗时或端到端性能。
- 真实浏览器布局、窄屏体验、真实网络/模型/PostgreSQL/Redis/库存服务、live 用例与 holdout 均未验证。
- 未验证 runner 自动提交后的候选 SHA、推送、同版双 job、初审与固定 SHA 终审。

## 6. 后续接手

1. 先读 `ui.py` 中 `_show_execution_record`、`_agent_step_role`、`_agent_step_elapsed` 与 `_valid_report_shape`，再对照 `tests/unit/test_workbench_trace.py` 新增用例。
2. 复现顺序：先跑专项，再跑工作台回归与恢复回归，最后跑 `python -m pytest -q -m 'not live'`；核对 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把某条步骤的 `elapsed_ms` 改为 `True`、`-1` 或 `NaN`，确认显示“耗时未知”；把 `name` 改为列表或字典，确认显示“未知角色”且不回显原值；复制一条重复角色，确认两条均按序号展示；删除 `agent_steps` 字段，确认旧报告仍可读。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 修改步骤展示与旧报告校验、补充 4 个专项用例并扩展恢复用例、运行专项/回归/非 live 全量、敏感扫描与空白检查、撰写本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现正常/恢复/畸形/旧报告场景，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-061-agent-steps`
- 基准/父提交短 SHA：`e32beb4`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：`e32beb4` ← `0e5353c` ← `6405bc5` ← `a548946` ← `661a55d` ← `6160fd5`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_trace.py`；新增 `docs/handoff/EA-061-agent-steps.md`
- 累计扫描结果：相对 `origin/main` 的累计新增行与新增文件（含本交接文档）`files_scanned=3 patterns=7 lines_scanned=366 hits=0`
- 未验证边界：卡面 `uv run` 默认缓存路径、真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
