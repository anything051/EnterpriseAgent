# EA-073G 工具轨迹重试关联退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-073g-trace-retry-links`
基线：`80f3d425`（EA-073F 终审退修候选；完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`80f3d425` ← `8c2962d3` ← `dcc3ef74` ← `2f80e6b5` ← `2f785577` ← `68de456f`
范围：仅修改工作台重试关联判定与专项测试、新增交接文档；未改执行、API、持久化、权限、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成实现、专项测试、回归、非 live 全量复跑与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **第二条状态码必须可核**：`_valid_retry_group` 现要求第二条 `code` 为非空字符串；第二条 `status=ok` 时 `code` 必须为 `ok`，第二条 `status=failed` 时 `code` 不能为 `ok`。成功配非 `ok` 码、失败配 `ok` 码、空/空白/`None`/列表/字典等不可核状态码一律整组不关联。
- **失败行禁止复用**：首条失败行 `reused=True` 或第二条失败行 `reused=True` 时整组不关联；第二条成功且 `reused=True` 的正例继续保留。
- **显式非布尔 reused 不可信**：两条记录只要显式携带非布尔 `reused`（字符串、整数、`None` 等）即整组不关联；字段缺省仍按未复用处理。
- **补单元与界面反例**：`tests/unit/test_trace_retry_links.py` 新增矛盾状态码/失败复用/非布尔复用单元反例与正例，新增 AppTest 矛盾组不标记且脱敏；原有成功·复用、失败重试等正例保持不变。
- **补复用先败后成工作流证据**：新增基于真实 `SessionService`/LangGraph/AppTest 的中断恢复用例：首败 `inventory_timeout` 后重试成功并从执行日志复用，断言首败行无成功证据、重试成功行定位到“库存快照”章节、审计条数/成功失败/重试/复用计数不变。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()`。
2. 轨迹构造：`show_tool_trace()` → `tool_trace_rows()` → `_retry_links()` → `_retry_identity()` / `_strict_retry_attempt()` / `_valid_retry_group()` / `_retry_reused_flag()` / `_retry_result()`；证据采纳仍由 `evidence_links()` 与 `_match_evidence()` 提供，原逻辑未改。
3. 生产审计来源：`SessionService._run()` → `CoordinatedRun.execute()` → `_journaled()`；同一调用重试共享 `execution_key` 与 `call_id`，`attempt` 按 1、2 递增，仅当前一次失败码属于 `TRANSIENT` 时才继续重试；恢复时读取已提交证据并标记 `reused=True`。本次只在 UI 读取已有字段，不改写执行或持久化。
4. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py
   ```

## 3. 技术决策

- **矛盾/不可核整组不推断**：同一三元组只要任一字段矛盾或不可核，整组不标记重试关联。替代方案是仅跳过该行或按剩余字段推断，但会让审计链自相矛盾；整组不关联更保守。AI 提议，任务卡规定“矛盾/不可核整组不作重试关联”。
- **失败行与非布尔 reused 视为矛盾**：执行层只在成功证据上标记复用，且 `reused` 为布尔字段；失败行 `reused=True` 或显式非布尔值说明记录不可信，整组不关联。字段缺省保持兼容，按 `False` 处理。AI 提议。
- **不引入状态码白名单到第二条失败行**：任务卡只要求第二条 `code` 为有效字符串且与状态不矛盾；未新增白名单，避免执行层新增失败码时 UI 少标。AI 提议。
- **复用工作流证据走真实恢复路径**：新增用例复用 EA-045 的中断点与 EA-070F 的合成 planner/工具/内存存储，让首败→重试成功→中断→恢复复用真实发生，而非预置报告；断言首败无成功证据、重试定位正确且汇总计数不变。AI 提议，任务卡要求补该证据。
- **不改汇总分母与既有采纳规则**：重试信息只附着在对应审计行和选中面板，不改变 EA-060F 已锁定的审计条数口径。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15（项目 `.venv`，断网离线同步缓存 `/tmp/uv-cache-full`；本工作树初始无 `.venv`，已按 `uv sync --offline --extra agent --extra course --group dev` 从缓存同步）。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_links.py` | `10 passed in 5.08s`（pass 10 / skip 0 / fail 0） |
| 工作台/轨迹回归 | 同上，运行 `test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_scenarios.py`、`test_overview_failure_rehearsal.py`、`test_agent_recovery_report.py`、`test_comparison_rehearsal.py` | `54 passed in 23.85s`（pass 54 / skip 0 / fail 0） |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1049 passed, 40 skipped, 5 deselected, 10 subtests passed in 148.96s`；失败为既有 CourseRAG AppTest 15s 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`） |
| 上述失败隔离复跑 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.89s` |
| 非 live 全量复跑 | 同首轮全量命令 | `1050 passed, 40 skipped, 5 deselected, 10 subtests passed in 124.01s`（pass 1050 / skip 40 / fail 0） |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离与全量复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 仅当同一三元组恰好两条记录、首条 `attempt=1` 且失败码属于可重试白名单、第二条 `attempt=2` 且状态为字符串 `failed`/`ok`、第二条状态码与状态不矛盾、失败行未复用且显式 `reused` 为布尔时才显示重试关联；其余安全降级为不关联。
- `RETRYABLE_FAILURE_CODES` 与 `agents/sessions.py` 的 `TRANSIENT` 需人工保持同步；若执行层新增可重试码，UI 需同步更新，否则会少标而非误标。
- 第二条失败行未限定状态码白名单；若上游写入任意非空字符串，UI 会显示“其他状态码”但仍可关联。这是按任务卡“有效字符串”口径作出的选择。
- 生产当前最多重试 2 次；实现只支持两条可核记录，更长链按异常组整体不推断。
- 新增工作流证据复用 EA-045/EA-070F 的合成 planner、业务工具、内存存储与进程内 FastAPI/AppTest/LangGraph 路径；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 的固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `RETRYABLE_FAILURE_CODES`、`_strict_retry_attempt`、`_retry_identity`、`_retry_reused_flag`、`_valid_retry_group`、`_retry_links`、`tool_trace_rows` 与 `show_tool_trace`，再对照 `tests/unit/test_trace_retry_links.py` 的正反例、AppTest 与复用恢复工作流用例。
2. 复现顺序：先跑卡面专项，再跑工作台/轨迹回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把成功重试的 `code` 改为 `inventory_unavailable`，确认不再关联；把失败重试的 `reused` 改为 `True`，确认整组不标记；把第二条 `reused` 改为字符串 `"true"`，确认页面不报错且不关联。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 收紧第二条状态码/复用校验，补单元与 AppTest 反例及复用先败后成工作流证据，运行专项/回归/非 live 全量并撰写交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现矛盾状态码/失败复用/非布尔复用反例，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-073g-trace-retry-links`
- 当前 HEAD / 基线：`80f3d425`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- 本卡 diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_trace_retry_links.py`；新增 `docs/handoff/EA-073G-trace-retry-links.md`；未修改执行、API、持久化、权限或依赖
- 073 链累计 diff 清单（自 `dcc3ef74` 起，含 073/073F/073G）：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_trace_retry_links.py`；新增 `docs/handoff/EA-073-trace-retry-links.md`、`docs/handoff/EA-073F-trace-retry-links.md`、`docs/handoff/EA-073G-trace-retry-links.md`
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=3 patterns=7 lines_scanned=384 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
