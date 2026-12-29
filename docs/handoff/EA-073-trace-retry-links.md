# EA-073 工具轨迹重试关联交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-073-trace-retry-links`
基线：`dcc3ef74`（EA-072 终审候选，本 worktree 已精确检出；完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`dcc3ef74` ← `2f80e6b5` ← `2f785577` ← `68de456f` ← `be5bc1b3` ← `65a1d545`
范围：仅修改工作台 `show_tool_trace`、新增专项测试与交接；未修改执行、API、持久化、权限、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成实现、专项测试、回归、非 live 全量复跑与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **严格重试链识别**：`tool_trace_rows` 新增 `_retry_links`，仅当审计记录同时满足以下条件时建立关联：
  1. `execution_key`、`call_id`、`tool` 均为非空字符串且三者精确一致；
  2. 尝试次数为严格正整数（拒绝字符串、布尔值和缺失值）；
  3. 组内首条必须是 `attempt=1` 且 `status=failed`，后续尝试序号连续递增；
  4. 每次后续尝试前一条必须失败，且后续状态只允许 `failed`/`ok`；一旦成功，不再接受同组后续尝试。
- **展示首次失败与重试审计序号和结果**：有效链的首条在标题追加 `首次失败`，后续尝试追加 `重试`；卡片摘要下显示重试关联说明，例如 `首次失败（审计序号 2 · 失败 · 库存查询超时）；后续重试审计序号 3（成功 · 正常）`，重试行同时标明首次失败审计序号和本次重试结果。选中“查看单次调用依据”时也显示同一关联说明。
- **脱敏边界**：关联计算只使用内部键，展示只输出审计序号、尝试序号、白名单状态和 `_code_label` 安全结果；不展示 `execution_key`、`call_id`、`evidence_id`、原始 `code`、参数或载荷。严格复用的成功重试只追加 `已复用`。
- **旧数据安全降级**：缺少关联键、缺工具、尝试次数不连续、重复尝试、非失败起点、首条为拒绝或成功后继续追加的记录均不显示重试关联，不按工具名或相邻顺序猜测。
- **专项测试**：新增 `tests/unit/test_trace_retry_links.py`，覆盖严格正反例、合成 AppTest 先败后成与脱敏，以及复用 EA-070F 的 `OverviewFailureHarness` 真实进程内工作流验证“失败→成功”和“失败→失败”两条路径。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()`。
2. 轨迹构造：`show_tool_trace()` → `tool_trace_rows()` → `_retry_links()` → `_retry_identity()` / `_strict_retry_attempt()` / `_valid_retry_group()` / `_retry_result()`；证据采纳仍由 `evidence_links()` 与 `_match_evidence()` 提供，原逻辑未改。
3. 生产审计来源：`SessionService._run()` → `CoordinatedRun.execute()` → `_journaled()`；同一调用重试共享 `execution_key` 与 `call_id`，`attempt` 按 1、2 递增。本次只在 UI 读取已有字段，不改写执行或持久化。
4. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_trace_retry_links.py
   ```

## 3. 技术决策

- **关联键采用三元组精确匹配**：只以 `execution_key + call_id + tool` 建链，不按工具名、审计相邻位置或尝试次数单独猜测。依据是生产 `_journaled` 对同一重试调用复用这两个内部键，且 `ToolAudit` 同时保留工具与尝试序号；三元组能避免跨调用、跨工具或异常数据误关联。AI 提议，任务卡只规定“严格关联条件”。
- **从失败开始且尝试连续**：要求首条 `attempt=1` 且失败，后续严格 `+1`，成功即终止。替代方案是只要同键就展示，但会把截断、重复或成功后的异常追加误画成重试；当前方案宁可安全不关联。AI 提议。
- **只展示安全派生文本**：UI 不直接格式化原始审计字段，而经 `TOOL_STATUS_NAMES`、`_code_label` 和白名单结果拼接；内部键只参与分组。这样满足“禁展示原始键/调用标识/载荷”，也避免未知状态码泄漏。AI 提议。
- **不改汇总分母与既有采纳规则**：不新增重试统计到顶部汇总，避免改变 EA-060F 已锁定的审计条数口径；重试信息附着在对应审计行和选中面板。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15，断网；新 worktree 无 `.venv`。首次 `uv run --offline --no-sync pytest` 因环境未同步、缺少 `pytest` 退出 2；随后使用已准备的离线缓存执行 `uv run --offline --locked --extra agent` 建立本地 `.venv`，未联网、未改依赖或锁文件。之后均使用 `.venv` 与 `--offline --no-sync`。

实测（2026-12-29，断网）：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项（最终） | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_trace_retry_links.py` | `4 passed`，0 failed |
| 轨迹/工作台/恢复/070F/文档契约聚焦 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_workbench_trace.py tests/unit/test_workbench_resume.py tests/unit/test_workbench_scenarios.py tests/unit/test_overview_failure_rehearsal.py tests/unit/test_demo_docs_contract.py` | `47 passed in 16.61s`，0 failed |
| 演示/工作台回归 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_workbench_*.py tests/unit/test_demo_rehearsal.py tests/unit/test_demo_docs_contract.py tests/unit/test_comparison_rehearsal.py tests/unit/test_breakdown_rehearsal.py tests/unit/test_overview_failure_rehearsal.py` | `118 passed in 55.60s`，0 failed |
| 非 live 全量首轮 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1043 passed, 40 skipped, 1 failed, 5 deselected, 10 subtests passed in 144.92s`；失败为无关的 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` AppTest 15s 超时 |
| 上述失败隔离复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.90s` |
| 非 live 全量复跑 | `UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1044 passed, 40 skipped, 0 failed, 5 deselected, 10 subtests passed in 112.00s` |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，7 类模式 0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离和全量复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 只有同时带有效 `execution_key`、`call_id`、`tool` 且从失败第 1 次尝试连续递增的审计记录才会显示重试关联；旧报告或畸形记录会安全降级为不关联，这是有意的保守边界。
- 生产当前最多重试 2 次；实现支持连续多尝试，但真实进程内工作流只验证了 2 次尝试（失败后成功、失败后仍失败）。更长的合成链没有真实服务语义背书。
- 070F 复用的是其既有合成 planner、业务工具、内存存储与进程内 FastAPI/AppTest/LangGraph 路径；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 的固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_strict_retry_attempt`、`_retry_identity`、`_valid_retry_group`、`_retry_links`、`tool_trace_rows` 与 `show_tool_trace`，再对照 `tests/unit/test_trace_retry_links.py` 的正反例。
2. 复现顺序：先跑卡面专项，再跑演示/工作台回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把一条有效链的 `attempt` 改为字符串 `"2"`，确认重试标记消失；把首条状态改为 `rejected`，确认不再关联；把成功重试的 `reused` 改为 `True`，确认结果文本只追加 `已复用` 且内部键仍不出现在页面。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现严格重试链与脱敏展示、新增专项测试、运行聚焦回归与非 live 全量、记录首轮偶发失败与复跑、撰写交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现严格反例并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-073-trace-retry-links`
- 当前 HEAD / 基线：`dcc3ef74`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执，候选提交完整 SHA 待 runner 自动提交后确认
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_trace_retry_links.py`、`docs/handoff/EA-073-trace-retry-links.md`；未修改执行、API、持久化、权限或依赖
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（`sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥标记、UUID、32 位以上长十六进制）`files_scanned=3 patterns=7 lines_scanned=414 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
