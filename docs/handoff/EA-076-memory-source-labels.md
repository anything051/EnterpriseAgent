# EA-076 记忆来源标签交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-076-memory-source-labels`
基准/当前 HEAD：`6cb25785`（EA-075F；开工前已核对工作区基准与卡面一致）
父链（短 SHA，最近 8 个）：`6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9` ← `04c06fdc` ← `80f3d425` ← `8c2962d3`
范围：仅修改工作台 `ui.py`、演示文档、文档契约与新增专项测试/本交接；未改依赖、锁文件、权限、种子、存储、API 或业务语义。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡实现白名单来源标签、补强窗口唯一性边界、编写专项测试与文档、运行离线验证并完成交接；任务方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **来源标签**：`show_memory` 对当前加载窗口内同身份、同会话、归属已核且唯一可定位的记忆来源，在“定位来源运行”入口旁展示 `来源报告：任务类型 · 业务日期 · 区域 · 已加载窗口第 N 条 · 当前选中/其他运行；仅可回查，不代表本轮采纳`。
- **白名单与降级**：任务类型只取 `MODES` 映射；业务日期只接受 `2026-06-01`、`2026-06-02`；区域只接受“华东”“华南”。缺失或非法字段显示“未知任务/日期未知/区域未知”，不回显原始问题、运行编号、记忆标识、载荷或自由文本。
- **相同摘要区分**：标签固定带已加载窗口顺序，且仍保留卡片原有层级和可见序号；相同摘要指向不同运行时可凭窗口顺序与“当前选中/其他运行”核对。
- **窗口唯一性**：`_history_run_binding_sets` 按 `run_id` 分组，重复 `run_id` 一律不进入可定位集合；`_memory_window_runs` 同样只保留窗口内唯一运行。报告错配继续由 EA-069F 边界排除，`report=None` 的待生成报告仍保持原可定位语义。
- **清理边界**：标签每次渲染均从当前窗口重新计算，不持久化、不缓存；切换身份/会话、窗口移出、重复歧义、报告错配、跨会话来源均不会显示来源标签或保留旧定位。未新增请求、写入、权限放宽或状态键。
- **演示文档**：更新三分钟演示、记忆回查加演与权限/来源跳转说明；用户步骤按可见层级、摘要与入口旁标签操作，不再要求内部控件键或运行编号。文档契约同步锁定新措辞和“不含内部键步骤”约束。
- **专项测试**：新增 `tests/unit/test_memory_source_labels.py` 共 8 条，覆盖白名单/缺字段降级、同摘要窗口顺序、当前选中/其他运行、重复 `run_id`、错配/跨会话、窗口移出、身份/会话切换清理，以及沿 EA-075F 真实合成路径核对实际报告、返回清理与只读计数。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、密钥扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。

## 2. 入口和调用链

1. 卡面专项：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_source_labels.py
   ```

2. 专项 + 文档契约：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_source_labels.py tests/unit/test_demo_docs_contract.py
   ```

3. 相关回归：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_history_report_binding.py \
     tests/unit/test_comparison_*.py tests/unit/test_workbench_*.py \
     tests/unit/test_demo_*.py
   ```

4. 非 live 全量：

   ```sh
   UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`_render_workbench` 读取当前窗口 `runs` → `show_thread_runs` 消费/清理待定位意图 → `show_memory` 先以 `_history_run_binding_sets` 得到唯一可定位集合，再以 `_memory_window_runs` 建立窗口位置映射，并在渲染每张记忆卡片时调用 `_memory_source_label` 生成白名单标签；点击“定位来源运行”仍写入既有 `MEMORY_PENDING_RUN_KEY`，下一轮由 `_consume_memory_locate_intent` 一次性核对并消费。

## 3. 技术决策

- **标签只从当前窗口派生，不写入 session state**：避免窗口移出、切换或异常重绘后保留旧标签；实现无需新增缓存键或清理路径。AI 提议。
- **窗口顺序取当前加载列表 1-based 位置**：与“会话记录”下拉顺序一致，可人工核对；不展示 `run_id`、短 SHA 或记忆标识。AI 提议。
- **重复 `run_id` 直接判为不可定位**：即使两条记录各自看起来合法，也无法唯一确定目标报告；因此从可定位集与标签映射中同时排除。AI 提议。
- **`report=None` 保持可定位**：沿用 EA-069F 已确认边界，不把待生成报告误判为错配；标签使用任务类型与白名单范围安全说明目标。AI 提议。
- **日期/区域常量集中复用**：任务校验与界面选择器共用 `BUSINESS_DAYS`、`BUSINESS_REGIONS`，避免标签白名单与可提交范围漂移；未改变既有可选值。AI 提议。

## 4. 运行与测试

环境：macOS 本地 worktree，Python 3.11.15，断网，`UV_CACHE_DIR=/tmp/uv-cache-full`，使用 `uv.lock` 的本地离线缓存；未调用外部服务或模型。

| 检查 | 实际命令 | 结果 |
| --- | --- | --- |
| 环境同步 | `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --extra agent --extra course` | 退出码 0，离线缓存满足依赖；未改锁文件 |
| 卡面专项首轮 | `pytest -q tests/unit/test_memory_source_labels.py` | 7 passed / 1 failed；失败为测试把记忆区历史摘要误当报告章节，已改为只核报告章节块 |
| 卡面专项复跑 | 同上 | `8 passed in 3.12s`（pass 8 / skip 0 / fail 0），退出码 0 |
| 专项 + 文档契约 | 同上 + `tests/unit/test_demo_docs_contract.py` | `23 passed in 3.45s`（pass 23 / skip 0 / fail 0），退出码 0 |
| 相关回归（27 文件） | 第 2 节第 3 条 | `261 passed in 82.37s`（pass 261 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | 第 2 节第 4 条 | `1 failed, 1071 passed, 40 skipped, 5 deselected, 10 subtests passed in 166.57s`；失败为既有 CourseRAG AppTest 15 秒超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 同上，仅该用例 | `1 passed in 0.92s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 4 条 | `1072 passed, 40 skipped, 5 deselected, 10 subtests passed in 141.79s`（pass 1072 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 本次 5 个新增/修改文件全文，7 类模式（密钥前缀、连字符长 slug、GitHub/AWS 令牌、私钥标记、UUID、32 位以上长十六进制） | `files_scanned=5 patterns=7 hits=0` |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG 超时与 EA-075F 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。

## 5. 问题与风险

- 本卡未改产品 API、存储、权限或模型；若后续调整 `MODES`、任务日期/区域白名单、EA-068 待定位消费或 EA-069F 报告绑定，需要同步复跑本专项。
- 标签只证明当前窗口内存在唯一绑定且字段通过白名单；它不证明记忆被本轮规划器选入、被模型采纳，也不证明来源内容真实。
- 测试为离线合成 AppTest、进程内路由与隔离 SQLite 记忆存储，不代表真实浏览器布局、真实 PostgreSQL/Redis/库存服务、真实模型或网络。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件、`docs/handoff/EA-068-memory-locate-window.md`、`docs/handoff/EA-069F-history-report-binding.md` 与 `docs/handoff/EA-075F-memory-trace-rehearsal.md`，再对照 `ui.py` 的 `_memory_source_label`、`_memory_window_runs`、`_history_run_binding_sets`、`show_memory`、`show_thread_runs`。
2. 复现顺序：先跑卡面专项，再跑专项 + 文档契约与相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把 `BUSINESS_REGIONS` 临时加入一个非法区域，确认标签显示“区域未知”且不触发旧测试回退；把 `_memory_window_runs` 改为保留重复 `run_id`，确认重复歧义测试失败；删除某张卡片的 `source_label` 判定，确认“仅可回查，不代表本轮采纳”与当前选中/其他运行测试失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 实现来源白名单标签、窗口唯一性与清理边界；新增 8 条专项测试；更新演示文档与文档契约；运行专项/回归/非 live 全量、空白检查与交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现“标签核对 → 工作/情景回查 → 返回清理 → 只读计数”闭环，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-076-memory-source-labels`
- 当前 HEAD / 基线：`6cb25785`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认；完整基线/父链见最终回执）
- 本卡 diff 清单：修改 `docs/enterprise_agent_demo.md`；修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；修改 `tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_source_labels.py`；新增 `docs/handoff/EA-076-memory-source-labels.md`；未修改依赖、锁文件、权限、存储、API、种子或迁移
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
