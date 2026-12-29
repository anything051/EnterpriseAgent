# EA-074 重试记录双向导航交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-074-trace-retry-navigation`
基线：`28b7ebf9`（EA-073H 候选；完整 SHA 见最终回执）
父链（短 SHA，最近 6 个）：`28b7ebf9` ← `04c06fdc` ← `80f3d425` ← `8c2962d3` ← `dcc3ef74` ← `2f80e6b5`
范围：仅修改工作台 `ui.py`、新增专项测试与交接文档；未改执行、权限、存储、API、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成实现、专项/回归/非 live 全量复跑、敏感扫描与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **只读双向入口**：在“查看单次调用依据”面板中，仅对 `_retry_links` 已核实且双方互指的重试对，首次失败显示“查看重试记录”，重试显示“查看首次失败”。按钮只登记导航意图，不触发重试、恢复或任何写入。
- **严格关系校验**：新增 `_verified_retry_targets`，要求首败/重试角色互补、双向引用一致且目标存在；不按审计相邻位置推断，缺失 `execution_key`/`call_id`/`tool`、歧义或多于两次尝试的组合不提供入口。
- **重绘关系校验**：按钮通过 `on_click` 回调保存来源/目标序号、角色、报告绑定和 `_retry_pair_fingerprint`（内部标识与状态字段的 SHA-256 摘要，不展示）；下一轮 `show_report` 在渲染前消费并重新核对当前审计，关系或身份改变时丢弃意图并保留原手动选择。
- **焦点与证据隔离**：消费导航后立即调用 `_sync_evidence_focus`；从成功重试返回首次失败会清除不适用章节焦点，失败行不继承成功证据；成功重试仍保留既有“定位对应章节”入口与复用标记。
- **切换清理**：`trace-nav-` 前缀加入证据/线程/身份清理；`show_report` 额外清理非当前报告的旧导航意图，避免跨报告残留。未提交的按钮导航在无报告分支不会继续生效。
- **专项 AppTest**：新增 `tests/unit/test_trace_retry_navigation.py` 6 项，覆盖双向往返与复用、持续失败互看、缺失/歧义/孤立/三次尝试不提供入口、重绘关系改变不误跳、旧意图不覆盖手动选择与复用标记、报告/线程/身份切换隔离；真实 harness 用例每步核对 `_work_snapshot`，合成用例每步核对写请求计数。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `show_tool_trace()` / `_show_sections()`。
2. 重试对来源：`tool_trace_rows()` → `_retry_links()` 严格身份分组；`_verified_retry_targets(rows)` 生成双向目标映射。
3. 点击入口：`show_tool_trace()` 渲染“查看重试记录”/“查看首次失败”按钮，`on_click=_queue_retry_navigation` 写入 `session_state["trace-nav-<key_hash>"]`，不调用任何 API。
4. 消费入口：下一次脚本运行先进入 `show_report()` → `_clear_other_retry_navigation()` → `_consume_retry_navigation()`；校验绑定、当前手动选择、当前重试关系与指纹后，写入 `trace-call-<key_hash>` 并调用 `_sync_evidence_focus()`。
5. 焦点入口：`_show_sections()` 读取 `section-focus-<key_hash>`；导航到失败调用时 `_sync_evidence_focus()` 清除焦点，成功重试仍可通过“定位对应章节”写入焦点。
6. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_navigation.py
   ```

## 3. 技术决策

- **只读意图 + 消费时校验，而非在按钮回调直接改选择**：Streamlit 的 selectbox 已实例化后不能再安全改写其 widget 状态；同时按钮点击后的重绘可能带来新报告。采用非 widget 的 `trace-nav-` 意图，在下一轮 `show_report` 渲染 selectbox 前校验并消费，可同时满足“不触发执行”和“关系改变不误跳”。替代方案是在按钮内直接改 `trace-call-` 并 `st.rerun()`，但会受 widget 实例化顺序和重绘数据变化影响。AI 提议，任务卡要求只读、不误跳、不残留。
- **关系指纹而非信任序号**：仅比较首败/重试序号和角色时，同序号下换成另一组调用仍可能误跳；指纹纳入 `execution_key`、`call_id`、`tool`、`attempt`、`status`、`code`、`reused` 的摘要，既不展示内部标识，又能识别重绘后的关系替换。替代方案是只存序号，但无法覆盖同序号换对。AI 提议，任务卡要求重绘关系改变不误跳。
- **保留原手动选择**：消费前要求当前 selectbox 索引等于意图来源序号；不相等或校验失败时直接丢弃意图，不写回选择，也不改复用标记。AI 提议，任务卡要求保留原手动选择与复用标记。
- **切换清理与跨报告清理双保险**：`trace-nav-` 纳入既有证据/线程/身份清理前缀，并在 `show_report` 清理非当前 `key_hash` 的旧意图，覆盖报告、线程、身份切换以及跨报告注入场景。AI 提议，任务卡要求不残留意图、不跨报告。

## 4. 运行与测试

环境：Python 3.11.15（项目 `.venv`；本工作树初始无 `.venv`，按离线缓存 `/tmp/uv-cache-full` 执行 `uv sync --offline --extra agent --extra course --group dev` 后同步，未联网）。全部命令均在仓库根目录执行。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_trace_retry_navigation.py` | `6 passed in 5.15s`（pass 6 / skip 0 / fail 0），退出码 0 |
| 既有重试链接回归 | 同上，`tests/unit/test_trace_retry_links.py` | `10 passed in 5.06s`（pass 10 / skip 0 / fail 0），退出码 0 |
| 工作台/轨迹相关回归 | 同上，`test_trace_retry_links.py`、`test_trace_retry_navigation.py`、`test_workbench_trace.py`、`test_workbench_evidence.py`、`test_workbench_scenarios.py`、`test_overview_failure_rehearsal.py`、`test_comparison_status.py`、`test_memory_locate_window.py`、`test_history_report_binding.py` | `107 passed in 46.39s`（pass 107 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1055 passed, 40 skipped, 5 deselected, 10 subtests passed in 152.48s`；失败为既有 CourseRAG AppTest 15s 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 上述失败隔离复跑 | 同上，`tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | `1 passed in 0.90s`，退出码 0 |
| 非 live 全量复跑 | 同首轮全量命令 | `1056 passed, 40 skipped, 5 deselected, 10 subtests passed in 123.90s`（pass 1056 / skip 40 / fail 0），退出码 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改行与新增文件 | 见第 8 节，0 命中 |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时未改任何无关代码，隔离与完整复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 本卡未改执行、权限、存储、API 或依赖；重试关联本身仍沿用 EA-073/073G 的严格身份与两次尝试规则。
- 导航按钮依赖当前报告在每次重绘时仍保持同一已验证重试对；若服务端历史报告内容变化，旧意图会被丢弃并保留原手动选择，这是保守行为，不会自动跳到新关系。
- 关系指纹只保存在会话状态中用于校验，不展示、不入库；若后续调整 `_retry_links` 字段语义，需要同步核对指纹输入。
- 新增测试复用现有合成 harness / FakeWorkbenchAPI；不代表真实模型、真实 PostgreSQL/Redis/库存服务或真实浏览器布局。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_verified_retry_targets()`、`_retry_pair_fingerprint()`、`_queue_retry_navigation()`、`_consume_retry_navigation()`，再对照 `show_tool_trace()` 与 `show_report()` 的调用顺序。
2. 复现顺序：先跑卡面专项 `tests/unit/test_trace_retry_navigation.py`，再跑 `tests/unit/test_trace_retry_links.py` 与工作台回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `_consume_retry_navigation` 中 `selected_index != source_order - 1` 的判断去掉，确认“保留原手动选择”用例失败；把 `_retry_pair_fingerprint` 校验改成恒真，确认“重绘关系改变”用例失败；把 `trace-nav-` 从 `_clear_evidence_state` 移除，确认切换隔离用例失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现只读双向重试导航、意图校验/指纹、焦点与切换清理；新增 6 项专项测试并运行专项/回归/非 live 全量、敏感扫描与交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现导航与关系校验用例，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-074-trace-retry-navigation`
- 当前 HEAD / 基线：`28b7ebf9`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- 本卡 diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_trace_retry_navigation.py`；新增 `docs/handoff/EA-074-trace-retry-navigation.md`；未修改执行、权限、存储、API、依赖、锁文件、种子或迁移
- 敏感模式扫描：新增/修改行与新增文件 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=3 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
