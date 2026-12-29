# EA-074F 重试记录双向导航退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-074f-trace-retry-navigation`
基线：`a6577a34`（EA-074 候选；完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`a6577a34` ← `28b7ebf9` ← `04c06fdc` ← `80f3d425` ← `8c2962d3` ← `dcc3ef74`
范围：仅修改工作台 `ui.py`、专项测试与新增本交接文档；未改执行、权限、存储、API、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成退修实现、反例测试、反向验证、专项/回归/非 live 全量复跑、敏感扫描与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **点击当轮有效、早退即丢弃**：新增 `_clear_retry_navigation_state()`，只清理 `trace-nav-` 前缀；`main()` 以 `try/finally` 包裹 `_render_workbench()`，因此按钮回调写入的导航意图若在本轮未进入 `show_report` 被消费，会在本轮结束时立即丢弃，覆盖空历史、运行记录读取失败、运行记录格式异常、`report=None`、提交核对阻塞，以及异常或 `st.rerun()` 中断路径。
- **修复来源第 1 条的默认索引误判**：`_consume_retry_navigation()` 在比较来源序号前要求 `trace-call-<key_hash>` 选择键真实存在；报告暂缺后恢复时选择键缺失不再默认取索引 0，旧意图不会把第 1 条误跳到第 2 条。
- **保留既有约束**：身份/线程/报告隔离、`_verified_retry_targets()` 双向关系核验、`_retry_pair_fingerprint()` 重绘指纹、手动选择保护、证据焦点同步与正常双向往返均保持不变；清理仅作用于 `trace-nav-`，不触碰无关会话状态。
- **专项反例测试**：在 `tests/unit/test_trace_retry_navigation.py` 新增 5 个参数化早退反例（空历史、读取失败、坏格式、报告暂缺、提交阻塞）和 1 个选择键缺失反例；每例断言无残留 `trace-nav-`、恢复后不自动跳、重新点击才成功、无新增执行，并核对无关状态保留；原有 6 项正例与防护用例全部保留，专项合计 12 项。
- **反向验证**：将 `ui.py` 临时还原到基线 `a6577a34` 后运行专项，新增 6 项全部失败、原 6 项通过；恢复修复后 12 项全部通过，确认反例能抓住原阻断点。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台脚本入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `try: _render_workbench() finally: _clear_retry_navigation_state()`。
2. 点击入口：`show_tool_trace()` 的“查看重试记录”/“查看首次失败”按钮通过 `on_click=_queue_retry_navigation` 写入 `session_state["trace-nav-<key_hash>"]`，不调用任何 API。
3. 正常消费：`show_report()` → `_clear_other_retry_navigation()` → `_consume_retry_navigation()`；后者要求绑定一致、`trace-call-<key_hash>` 选择键存在且索引等于来源序号、当前重试关系与指纹一致，才写入目标选择并调用 `_sync_evidence_focus()`。
4. 早退丢弃：`_render_workbench()` 在空历史、`GET /agent/threads/{thread}/runs` 失败、`_valid_run_rows()` 判坏格式、`report is None`、`PENDING_BLOCKING_PHASES` 提交阻塞等路径提前返回，未进入 `show_report()`；返回时 `finally` 统一清理 `trace-nav-`，恢复报告时无旧意图可消费。
5. 焦点入口：`_show_sections()` 读取 `section-focus-<key_hash>`；导航到失败调用时 `_sync_evidence_focus()` 清除不适用焦点，成功重试仍保留“定位对应章节”。
6. 专项测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_trace_retry_navigation.py
   ```

## 3. 技术决策

- **在脚本运行末尾清理，而非下一轮开头清理**：下一轮开头清理会让残留意图先被 `show_report()` 消费再清除，仍可能在恢复同报告时自动跳转；放在 `main()` 的 `finally` 中可保证意图只在点击当轮有效，并覆盖早退、异常和 `st.rerun()`。AI 提议，任务卡要求“点击当轮有效、未渲染也当轮丢弃”。
- **选择键缺失直接丢弃，而非默认索引 0**：报告未渲染时 widget 状态会被移除，恢复后 selectbox 默认显示索引 0；若意图来源恰为第 1 条，默认值会误判为匹配。要求键存在可避免旧点击在后续无关重绘时生效，同时不改变正常手动选择。AI 提议，任务卡点名来源第 1 条恢复误跳问题。
- **只清 `trace-nav-` 前缀**：复用 `_clear_state_with_prefixes("trace-nav-")`，不扩展清理范围，避免误清选择、焦点、比较或报告状态。AI 提议，任务卡要求勿清无关状态。
- **反例参数化覆盖五类早退**：使用现有 `FakeWorkbenchAPI` 扩展只控制 `GET /runs` 响应，不改产品接口或测试夹具语义；每例恢复后再次点击验证正常路径仍可用。AI 提议，任务卡要求用现有 redraw 夹具补反例。

## 4. 运行与测试

环境：Python 3.11.15（项目 `.venv`；本工作树初始无依赖，按离线缓存 `/tmp/uv-cache-full` 执行 `uv sync --offline --extra agent --group dev` 后同步，未联网；默认 `~/.cache/uv` 在沙盒不可写）。全部命令均在仓库根目录执行。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项（缓存目录） | `UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_trace_retry_navigation.py` | `12 passed in 7.79s`（pass 12 / skip 0 / fail 0），退出码 0 |
| 专项离线复跑 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_navigation.py` | `12 passed in 7.75s`（pass 12 / skip 0 / fail 0），退出码 0 |
| 反向验证（旧 `ui.py`） | 临时还原 `ui.py` 到 `a6577a34` 后跑同一专项命令 | `6 failed, 6 passed in 7.08s`；新增 6 项反例全部失败，原 6 项通过；随后恢复修复代码 |
| 重试/历史窗口/工作台回归 | 同上，`test_trace_retry_links.py`、`test_trace_retry_navigation.py`、`test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_scenarios.py`、`test_workbench_reconcile.py`、`test_workbench_resume.py`、`test_overview_failure_rehearsal.py`、`test_comparison_status.py`、`test_memory_locate_window.py`、`test_history_report_binding.py`、`test_workbench_api.py` | `139 passed in 66.00s`（pass 139 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1061 passed, 40 skipped, 5 deselected, 10 subtests passed in 153.87s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 上述失败隔离复跑 | 同上，`tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.89s`，退出码 0 |
| 非 live 全量复跑 | 同首轮全量命令 | `1062 passed, 40 skipped, 5 deselected, 10 subtests passed in 125.36s`（pass 1062 / skip 40 / fail 0），退出码 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离与完整复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 本卡仅修复导航意图生命周期与选择键缺失误判，未改执行、权限、存储、API 或依赖；重试关联仍沿用 EA-073/073G/074 的严格身份与两次尝试规则。
- 导航意图在 `main()` 的 `finally` 中统一丢弃，依赖 Streamlit 每次交互都会执行脚本入口；若后续改为在回调内直接改选择或引入非 `main()` 的报告渲染入口，需要同步调整清理位置。
- 选择键存在性校验会拒绝“来源第 1 条且选择键被外部移除”的旧意图，这是保守行为；正常点击当轮选择键存在，不受影响。
- 新增测试复用现有合成 harness / `FakeWorkbenchAPI`；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_consume_retry_navigation()`、`_clear_retry_navigation_state()`、`_render_workbench()` 与 `main()`，再对照 `show_report()` 的消费顺序和 `tests/unit/test_trace_retry_navigation.py` 新增早退反例。
2. 复现顺序：先跑卡面专项 `tests/unit/test_trace_retry_navigation.py`，再跑重试/历史窗口/工作台回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：去掉 `main()` 的 `try/finally` 清理，确认早退反例失败并残留 `trace-nav-`；去掉 `_consume_retry_navigation()` 的选择键存在判断，确认来源第 1 条选择键缺失反例误跳；把清理改为清空更多前缀，确认无关状态保留断言失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 修复导航意图点击当轮清理与选择键缺失误判；新增 6 项早退/缺失键反例并做反向验证；运行专项/回归/非 live 全量、敏感扫描与交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现早退反例并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-074f-trace-retry-navigation`
- 当前 HEAD / 基线：`a6577a34`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- 本卡 diff 清单（自 `a6577a34` 起）：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_trace_retry_navigation.py`；新增 `docs/handoff/EA-074F-trace-retry-navigation.md`；未修改执行、权限、存储、API、依赖、锁文件、种子或迁移
- 074 链累计 diff 清单（自 `28b7ebf9` 起，含 074/074F）：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_trace_retry_navigation.py`、`docs/handoff/EA-074-trace-retry-navigation.md`、`docs/handoff/EA-074F-trace-retry-navigation.md`
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=3 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
