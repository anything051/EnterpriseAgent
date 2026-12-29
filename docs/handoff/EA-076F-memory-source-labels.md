# EA-076F 记忆来源标签退修交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-076f-memory-source-labels`
基线/父提交：`923ccf42`（EA-076 交付；由本卡取代，未合并）
父链（短 SHA，最近 8 个）：`923ccf42` ← `6cb25785` ← `a1f82faf` ← `e26371ee` ← `a6577a34` ← `28b7ebf9` ← `04c06fdc` ← `80f3d425`
范围：只改工作台 `ui.py`、专项/契约测试、演示文档与本交接；未改执行、权限、存储、API、依赖、锁文件、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡与 EA-076 终审退修意见完成实现、测试、文档、离线验证与交接；任务方向、范围与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **来源标签口径**：`_memory_source_label` 只排除报告错配（`report` 非空但不属于该运行）；`report=None` 不再误标“来源报告”，改为“来源运行（尚未生成报告）：…”，并保留既有无报告运行的只读定位能力。只有报告归属匹配时才输出“来源报告：…”。
- **禁用边界保留**：跨会话、窗口外、重复 `run_id` 歧义、报告错配仍不显示来源标签或定位入口；错配仍显示“来源运行归属无法核实，未提供定位入口。”。
- **专项正反例**：补无报告正例（标签前缀、仍可定位）与反例（错配、重复 `run_id` 歧义不标）；补缺日期/区域正例（显示“日期未知/区域未知”且不回显原始值）与反例（错配不标）。
- **点击时可见选卡**：075F 路径专项不再按内部 `run_id` 反推下标再取卡片，改为在点击当时按可见层级、摘要和入口旁标签唯一选卡，点击卡片内“定位来源运行”按钮；内部 `run_id` 只用于点击后的实际运行断言。相同摘要测试同样改为可见层级、摘要和标签唯一选卡。
- **演示与契约**：同步三分钟演示第 5 步与“记忆回查、来源运行与重试记录串联”加演，明确“来源报告”与“来源运行（尚未生成报告）”的区别、报告错配无入口、按可见层级/摘要/标签唯一选卡并点卡内按钮；文档契约锁定新措辞。
- **空白清理**：删除专项文件末尾多余空行；`git diff --check` 与从主线到当前候选的累计检查均为退出 0，覆盖新增交接文件。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、runner 密钥扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型采纳、live 与 holdout 未验证。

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

5. 调用链：`_render_workbench` 读取当前窗口 `runs` → `show_thread_runs` 消费/清理待定位意图 → `show_memory` 先以 `_history_run_binding_sets` 得到唯一可定位集合，再以 `_memory_window_runs` 建立窗口位置映射，并在渲染每张记忆卡片时调用 `_memory_source_label` 生成白名单标签；点击“定位来源运行”写入既有 `MEMORY_PENDING_RUN_KEY`，下一轮由 `_consume_memory_locate_intent` 一次性核对并消费。

## 3. 技术决策

- **`report=None` 保留定位但改文案**：无报告运行仍属于已核归属的运行，继续提供只读定位入口；用“来源运行（尚未生成报告）”与“来源报告”区分，避免把待生成报告冒充已有报告。AI 按终审意见实施。
- **错配只在 `_memory_source_label` 排除**：报告归属匹配才标“来源报告”；`report=None` 走来源运行前缀；非空错配返回 `None`，保持与 `_history_run_binding_sets`、`show_thread_runs` 的错配边界一致。AI 按终审意见实施。
- **测试不依赖内部下标选卡**：点击时用可见层级（工作/情景）、摘要与入口旁标签唯一选卡，并断言唯一命中；卡片内按钮也要求唯一。内部 `run_id` 只用于事后断言实际跳转，避免内部顺序或键名掩盖多卡同时匹配。AI 按终审意见实施。
- **交接新建不覆盖旧卡记录**：EA-076 交接保留为历史记录，本卡使用 `EA-076F-memory-source-labels.md`，避免覆盖同名文件。AI 提议。

## 4. 运行与测试

环境：macOS、zsh、Python 3.11.15（`uv` 离线虚拟环境），`UV_OFFLINE=1 UV_CACHE_DIR=/tmp/uv-cache-full`，`--offline --no-sync`；未改锁文件。

| 步骤 | 命令 | 实测结果 |
| --- | --- | --- |
| 卡面专项 | 第 2 节第 1 条 | `9 passed in 3.38s`（pass 9 / skip 0 / fail 0），退出码 0 |
| 专项 + 文档契约 | 第 2 节第 2 条 | `24 passed in 3.40s`（pass 24 / skip 0 / fail 0），退出码 0 |
| 相关回归（27 文件） | 第 2 节第 3 条 | `262 passed in 80.45s`（pass 262 / skip 0 / fail 0），退出码 0 |
| 非 live 全量首轮 | 第 2 节第 4 条 | `1 failed, 1072 passed, 40 skipped, 5 deselected, 10 subtests passed in 168.80s`；失败为既有 CourseRAG AppTest 超时（`test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`），退出码 1 |
| 失败用例隔离复跑 | 仅该用例 | `1 passed in 0.94s`，退出码 0 |
| 非 live 全量复跑 | 第 2 节第 4 条 | `1073 passed, 40 skipped, 5 deselected, 10 subtests passed in 132.69s`（pass 1073 / skip 40 / fail 0 / deselected 5），退出码 0 |
| 空白检查（工作区） | `git diff --check` | 退出码 0，无输出 |
| 空白检查（主线到候选） | 在临时副本中从 `origin/main` 叠加全部候选文件后执行 `git diff --cached --check`（覆盖新增文件） | 退出码 0，无输出 |
| 敏感模式扫描 | 累计 diff 涉及的 6 个文件全文，7 类模式（密钥前缀、连字符后 16 位以上 slug、GitHub/AWS 令牌、私钥标记、UUID、32 位以上长十六进制） | `files_scanned=6 patterns=7 hits=0` |

说明：40 个 skip 均为未配置迁移测试数据库的用例；5 个 deselected 为 live 用例。首轮 CourseRAG AppTest 超时与 EA-075F/EA-076 记录同类，未改无关代码；隔离与完整复跑均通过，按原始结果保留。

## 5. 问题与风险

- 本卡未改产品 API、存储、权限或模型；若后续调整 `MODES`、任务日期/区域白名单、EA-068 待定位消费或 EA-069F 报告绑定，需要同步复跑本专项。
- “来源运行（尚未生成报告）”只说明当前窗口内存在唯一且归属已核的运行，不证明该运行会生成报告、被本轮规划器选入或被模型采纳。
- 测试为离线合成 AppTest、进程内路由与隔离 SQLite 记忆存储，不代表真实浏览器布局、真实 PostgreSQL/Redis/库存服务、真实模型或网络。
- 非 live 全量首轮再次出现一次无关 CourseRAG AppTest 超时；隔离与完整复跑通过，仍需在 runner 固定环境复验。
- 未验证 runner 自动提交后的候选完整 SHA、runner 敏感扫描结果、推送后同版双 job、小黄初审与固定 SHA 技术终审。

## 6. 后续接手

1. 先读本文件、`docs/handoff/EA-076-memory-source-labels.md`、`docs/handoff/EA-075F-memory-trace-rehearsal.md` 与 `docs/handoff/EA-069F-history-report-binding.md`，再对照 `ui.py` 的 `_memory_source_label`、`_memory_window_runs`、`_history_run_binding_sets`、`show_memory`、`show_thread_runs`。
2. 复现顺序：先跑卡面专项，再跑专项 + 文档契约与相关回归，最后跑非 live 全量并分列 pass/skip/fail；若 CourseRAG AppTest 超时再次出现，先隔离复跑并保留首轮记录。
3. 适合用户亲自做的小改动：把某条无报告运行的 `report` 临时改为错配报告，确认标签变为“来源运行归属无法核实，未提供定位入口。”；把 `_memory_source_label` 中 `report is None` 分支改回“来源报告”，确认无报告测试失败；在 075F 测试中复制一张同层级、同摘要、同标签的可见卡片，确认唯一选卡断言失败。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按终审意见修正无报告标签与定位边界；补无报告/缺字段正反例；075F 专项改为点击时可见唯一选卡并点卡内按钮；同步演示、契约与交接；运行专项/回归/非 live 全量、空白检查与敏感扫描 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现“标签核对 → 工作/情景回查 → 返回清理 → 只读计数”闭环，并核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-076f-memory-source-labels`
- 当前 HEAD / 基线：`923ccf42`（本卡改动由 runner 自动提交，候选完整 SHA 待提交后确认；完整父链见最终回执）
- 累计 diff 清单（相对主线 `6cb25785`）：修改 `docs/enterprise_agent_demo.md`；新增 `docs/handoff/EA-076-memory-source-labels.md`（EA-076 遗留，本卡未改）；新增 `docs/handoff/EA-076F-memory-source-labels.md`；修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；修改 `tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_memory_source_labels.py`；未修改依赖、锁文件、权限、存储、API、种子或迁移
- 未验证边界：真实模型/数据库/库存服务/网络、真实浏览器、live 用例、holdout、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、小黄初审与固定 SHA 技术终审
