# EA-073F 工具轨迹重试关联退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-073f-trace-retry-links`
基线：`8c2962d3`（EA-073 终审退修候选，完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`8c2962d3` ← `dcc3ef74` ← `2f80e6b5` ← `2f785577` ← `68de456f` ← `be5bc1b3`
范围：仅修改工作台重试关联判定与新增专项测试、交接文档；未改执行、API、持久化、权限、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成实现、专项测试、回归、非 live 全量复跑与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **仅标记可核两条记录**：`_valid_retry_group` 要求同三元组恰好两条记录，首条 `attempt=1`、`status=failed`，第二条 `attempt=2`、`status` 为字符串 `failed`/`ok`；三条及以上异常组整体不推断。
- **首次失败码必须可重试**：新增 `RETRYABLE_FAILURE_CODES`（与 `agents/sessions.py` 的 `TRANSIENT` 对齐：`inventory_timeout`、`inventory_unavailable`、`sql_timeout`、`interrupted`）；`inventory_invalid` 等不可重试码后接 `ok/2` 不再关联。
- **非字符串安全降级**：`status`、`code` 先做 `isinstance(..., str)` 再查集合/白名单，`list`/`dict` 等不可哈希值不再触发 `TypeError`；`attempt` 继续拒绝布尔、字符串与缺失值。
- **补反例与 AppTest**：`tests/unit/test_trace_retry_links.py` 增加三连尝试、不可重试码、列表/字典状态与状态码、布尔尝试号反例；新增 AppTest 覆盖异常组不标记且脱敏、复用重试展示“已复用”、跨调用选择/会话记录/当前会话切换隔离。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()`。
2. 轨迹构造：`show_tool_trace()` → `tool_trace_rows()` → `_retry_links()` → `_retry_identity()` / `_strict_retry_attempt()` / `_valid_retry_group()` / `_retry_result()`；证据采纳仍由 `evidence_links()` 与 `_match_evidence()` 提供，原逻辑未改。
3. 生产审计来源：`SessionService._run()` → `CoordinatedRun.execute()` → `_journaled()`；同一调用重试共享 `execution_key` 与 `call_id`，`attempt` 按 1、2 递增，且仅当前一次失败码属于 `TRANSIENT` 时才继续重试。本次只在 UI 读取已有字段，不改写执行或持久化。
4. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py
   ```

## 3. 技术决策

- **异常组整体不推断**：同一三元组出现 3 条及以上记录时视为异常组，整组不标记。替代方案是截取前两条或逐对标记，但生产 `max_attempts=2`，多出记录意味着数据异常，整体不推断更保守。AI 提议，任务卡规定“只对可核两条记录标记、异常组整体不推断”。
- **首次失败码按 `TRANSIENT` 白名单校验**：与执行层实际重试条件保持一致，避免把不可重试失败误画成重试链。UI 侧保留本地常量，避免引入 `agents.sessions` 的 langchain/langgraph 依赖。AI 提议。
- **类型先于成员判断**：所有状态/状态码在集合查询前做字符串校验，非字符串统一安全降级为不关联；展示仍只输出白名单标签与审计序号。AI 提议。
- **不改汇总分母与既有采纳规则**：重试信息只附着在对应审计行和选中面板，不改变 EA-060F 已锁定的审计条数口径。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15（项目 `.venv`，断网离线同步缓存 `/tmp/uv-cache-full`）。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py` | `7 passed in 3.42s`（pass 7 / skip 0 / fail 0） |
| 工作台/轨迹回归 | 同上，运行 `test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_scenarios.py`、`test_overview_failure_rehearsal.py`、`test_agent_recovery_report.py`、`test_comparison_rehearsal.py` | `54 passed in 23.25s`（pass 54 / skip 0 / fail 0） |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1046 passed, 40 skipped, 5 deselected, 10 subtests passed in 140.25s`；失败为既有 CourseRAG AppTest 15s 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`） |
| 上述失败隔离复跑 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.94s` |
| 非 live 全量复跑 | 同首轮全量命令 | `1047 passed, 40 skipped, 5 deselected, 10 subtests passed in 112.34s`（pass 1047 / skip 40 / fail 0） |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离与全量复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 仅当同一三元组恰好两条记录、首条 `attempt=1` 且失败码属于可重试白名单、第二条 `attempt=2` 且状态为字符串 `failed`/`ok` 时才显示重试关联；三条以上、不可重试码、非字符串或重复尝试均安全降级为不关联。
- `RETRYABLE_FAILURE_CODES` 与 `agents/sessions.py` 的 `TRANSIENT` 需人工保持同步；若执行层新增可重试码，UI 需同步更新，否则会少标而非误标。
- 生产当前最多重试 2 次；实现只支持两条可核记录，更长链按异常组整体不推断。
- 070F 复用的是其既有合成 planner、业务工具、内存存储与进程内 FastAPI/AppTest/LangGraph 路径；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 的固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `RETRYABLE_FAILURE_CODES`、`_strict_retry_attempt`、`_retry_identity`、`_valid_retry_group`、`_retry_links`、`tool_trace_rows` 与 `show_tool_trace`，再对照 `tests/unit/test_trace_retry_links.py` 的正反例与 AppTest。
2. 复现顺序：先跑卡面专项，再跑工作台/轨迹回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把有效链首条 `code` 改为 `inventory_invalid`，确认不再关联；把同一三元组再追加第三条 `ok/3`，确认整组不标记；把第二条 `status` 改为列表 `["ok"]`，确认页面不报错且不标记。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 退修严格两条可核关联、可重试码校验与非字符串降级，补反例与 AppTest，运行专项/回归/非 live 全量并撰写交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现异常组与不可重试码反例，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-073f-trace-retry-links`
- 当前 HEAD / 基线：`8c2962d3`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_trace_retry_links.py`；新增 `docs/handoff/EA-073F-trace-retry-links.md`；未修改执行、API、持久化、权限或依赖
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=3 patterns=7 lines_scanned=299 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
