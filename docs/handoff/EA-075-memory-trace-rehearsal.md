# EA-075 记忆与轨迹串联彩排交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-075-memory-trace-rehearsal`
基线：`e26371ee`（EA-074F；完整 SHA 见最终回执，候选 SHA 待 runner 自动提交后确认）
父链（短 SHA，最近 6 个）：`e26371ee` ← `a6577a34` ← `28b7ebf9` ← `04c06fdc` ← `80f3d425` ← `8c2962d3`（完整 SHA 见最终回执）
范围：仅新增专项测试、更新演示文档与文档契约测试、新增本交接；未改产品、依赖、权限、存储、API、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡完成测试、文档契约同步、回归/非 live 全量复跑、敏感扫描与交接；任务卡方向、范围和红线来自技术负责人排期及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **新增串联专项**：`tests/unit/test_memory_trace_rehearsal.py` 复用 `OverviewFailureHarness`，在同一分析员会话先提交首轮 `2026-06-01` 华东销售汇总，再提交 `2026-06-02` 华南 `C300` 业务概览；离线替身让库存首次尝试返回 `inventory_timeout`，同一次运行内自动重试成功，形成 4 条审计记录（成功 3、拒绝 0、失败 1、复用 0）。
- **历史来源与本轮依据隔离**：核对首轮证据标识与执行键不出现在本轮概览证据/审计；本轮章节只含第二轮销售、库存快照与制度原文；工作记忆与情景记忆可保留两轮来源，情景摘要包含首轮销售正文，但记忆条目不进入本轮报告依据。
- **完整只读链路**：切回首轮 → 点击“加载记忆”（一次列表 GET）→ 点击固定题预览（一次上下文 GET）→ 对来源记忆点击“定位来源运行”跳回本轮概览 → 从第 2 节“库存快照”点击“定位对应调用”选中第 3 条成功调用 → 点击“查看首次失败”到第 2 条失败调用 → 点击“查看重试记录”回到第 3 条成功调用 → 点击“定位对应章节”展开“库存 HTTP API”依据。
- **每步工作快照**：上述每一步都核对 `_work_snapshot`（PUT、线程创建、resume、规划器、工具执行、尝试记录、运行数）与记忆 API 快照不变；失败行不继承成功证据，也不提供“定位对应章节”。
- **演示契约同步**：`docs/enterprise_agent_demo.md` 新增“可选加演：记忆回查、来源运行与重试记录串联”；`tests/unit/test_demo_docs_contract.py` 新增契约用例锁定步骤、文案、只读边界与测试入口。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实模型、真实 PostgreSQL/Redis/库存服务、live 用例与 holdout 未验证。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_report()` → `_show_sections()` / `show_tool_trace()`；记忆区 `show_memory()`。
2. 记忆来源：`GET /agent/memories`（工作记忆来自当前线程最近运行，情景记忆来自 SQLite）；`GET /agent/memories/context`（固定示例问题只读召回）。
3. 来源运行定位：`show_memory()` 的“定位来源运行”写入 `MEMORY_PENDING_RUN_KEY` → 下一轮 `show_thread_runs()` 的 `_consume_memory_locate_intent()` 校验身份、线程与运行绑定后切换“会话记录”，不发起写请求。
4. 章节到调用：`_show_sections()` 的“定位对应调用”写入 `trace-call-<key_hash>` 并清除章节焦点；`show_tool_trace()` 读取该选择。
5. 重试双向导航：`tool_trace_rows()` → `_retry_links()` / `_verified_retry_targets()`；按钮经 `_queue_retry_navigation()` 写入 `trace-nav-<key_hash>`，下一轮 `show_report()` → `_consume_retry_navigation()` 校验绑定、手动选择、双向关系与 `_retry_pair_fingerprint()` 后切换调用。
6. 章节定位：`show_tool_trace()` 的“定位对应章节”写入 `section-focus-<key_hash>` 并 `st.rerun()`；`_show_sections()` 展开对应依据。
7. 专项测试入口：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_trace_rehearsal.py
   ```

## 3. 技术决策

- **复用 `OverviewFailureHarness` 而不是新造 harness**：它已提供真实 AppTest、进程内 FastAPI、真实会话存储、隔离 SQLite 记忆存储与 LangGraph 工作流，并带四个演示销售范围。只需用 `_flaky_inventory` 让库存首次超时，即可触发既有 `sessions.py` 的瞬态自动重试（`max_attempts=2`），不修改产品代码。替代方案是单独写 mock UI 或新增故障开关，会引入重复设施或改动产品。AI 提议，任务卡要求不改产品。
- **把记忆定位作为真实跳转**：先切回首轮销售汇总，再点击来源记忆的“定位来源运行”回到本轮概览，确保验证的是切换而不是原地重绘；同时能直接对照历史销售正文与本轮报告章节。替代方案是直接停留在本轮概览上点击定位，无法证明跳转有效。AI 提议。
- **每步同时核对工作快照与记忆 API 快照**：只看 UI 文案不能排除后台重跑或记忆写入；因此每次只读操作后都断言 PUT、resume、planner、tools、attempts、runs 与记忆返回不变。替代方案是只在结尾检查一次，无法定位哪一步越界。AI 提议。
- **演示契约只锁定新增加演**：沿用 EA-070F 的做法，在演示文档新增可选加演并在 `test_demo_docs_contract.py` 锁定；不改三分钟主流程、README 或既有命令。替代方案是把新测试加入 focused 命令，但会扩大文档与契约改动面，且 EA-074 也未这样做。AI 提议。

## 4. 运行与测试

环境：macOS，uv 管理的 CPython 3.11.15，断网（`UV_OFFLINE=1`），缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`，未配置测试数据库，未启动外部服务。

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 环境同步 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --extra agent --extra course` | 退出码 0，离线缓存满足依赖 |
| 卡面专项（原命令） | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run pytest -q tests/unit/test_memory_trace_rehearsal.py` | `1 passed in 2.02s`，退出码 0 |
| 专项 + 文档契约 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_trace_rehearsal.py tests/unit/test_demo_docs_contract.py` | `16 passed in 1.96s`，退出码 0 |
| 相关回归（10 文件） | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_rehearsal.py tests/unit/test_trace_retry_navigation.py tests/unit/test_trace_retry_links.py tests/unit/test_overview_failure_rehearsal.py tests/unit/test_demo_rehearsal.py tests/unit/test_workbench_trace.py tests/unit/test_workbench_memory.py tests/unit/test_memory_locate_window.py tests/unit/test_memory_preview_links.py tests/unit/test_workbench_scenarios.py` | `94 passed in 50.31s`（pass 94 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1 failed, 1063 passed, 40 skipped, 5 deselected, 10 subtests passed in 155.17s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 上述失败隔离复跑 | 同上，仅该测试 | `1 passed in 0.94s`，退出码 0 |
| 非 live 全量复跑 | 同首轮全量命令 | `1064 passed, 40 skipped, 5 deselected, 10 subtests passed in 127.15s`（pass 1064 / skip 40 / fail 0），退出码 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 新增/修改文件全文 | `files_scanned=4 patterns=7 hits=0`（见第 8 节） |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮全量的 CourseRAG 超时与 EA-074 记录同类，未改任何无关代码，隔离与完整复跑均通过，按原始结果保留记录。

## 5. 问题与风险

- 本卡未改产品代码；串联依赖 EA-074/EA-074F 的只读重试导航、EA-070F 的库存失败路径与 EA-066/EA-067 的记忆读取路径，后续若调整这些契约需同步复跑本专项。
- 测试只覆盖离线合成 AppTest 与进程内路由；不代表真实浏览器布局、真实模型采纳、真实 PostgreSQL/Redis/库存服务或真实网络。
- 固定题记忆预览在断网合成场景中可能返回空结果，本测试按实际返回接受“服务实际返回”或“本次示例问题未召回记忆。”，不把空结果补成非空。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑均通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读 `tests/unit/test_memory_trace_rehearsal.py` 的 `_prepare_two_runs()` 与主用例，再对照 `ui.py` 的 `show_memory()`、`show_thread_runs()`、`_show_sections()`、`show_tool_trace()`、`_consume_retry_navigation()`。
2. 复现顺序：先跑卡面专项，再跑专项 + 文档契约与相关回归，最后跑 `pytest -q -m 'not live'` 并分列 pass/skip/fail；若再次出现 CourseRAG AppTest 超时，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `_flaky_inventory` 改为始终失败，确认重试记录仍为两次失败且不出现“定位对应章节”；把“定位来源运行”的 `index=1` 改为 `index=0`，确认跳到首轮销售且库存章节不存在；把 `_consume_retry_navigation()` 的指纹校验改成恒真，确认“重绘关系改变”相关回归失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增 EA-075 串联专项、同步演示文档与文档契约、运行专项/回归/非 live 全量、敏感扫描与交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现记忆→来源运行→库存章节→成功/失败/重试→定位章节链路，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-075-memory-trace-rehearsal`
- 当前 HEAD / 基线：`e26371ee`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认；完整基线/父链见最终回执）
- 父链（短 SHA，最近 6 个）：见文首；完整 SHA 见最终回执
- 本卡 diff 清单：修改 `docs/enterprise_agent_demo.md`；修改 `tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_trace_rehearsal.py`；新增 `docs/handoff/EA-075-memory-trace-rehearsal.md`；未修改产品、执行、权限、存储、API、依赖、锁文件、种子或迁移
- 敏感模式扫描：新增/修改文件全文 7 类模式（OpenAI 密钥前缀、连字符后 16 位以上 slug、GitHub 令牌前缀、AWS 访问键前缀、私钥标记、UUID、32 位以上长十六进制）`files_scanned=4 patterns=7 hits=0`
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
