# EA-059F 记忆预览角色与有效性退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-059f-memory-preview`
基准：`661a55d5`（已核对 `origin/main` 一致；完整 40 位 SHA 见最终回执）
继承：EA-059 候选 `a548946b`（工作树 HEAD 起始提交）
范围：工作台 UI、专项单测、交接文档；未改 API、存储、模型、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成复现、实现、测试、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- **仅分析员可预览**：`show_memory` 增加 `role` 参数，仅当 `role == "analyst"` 且当前线程非空时渲染示例预览区与按钮；viewer 仍可加载、刷新并查看本人普通记忆，未改变服务端权限与 API。
- **当轮身份/角色/线程校验**：预览按钮由 `on_click` 回调改为当轮脚本内联处理；`main()` 每轮先请求 `/agent/session` 得到当前角色，再进入 `show_memory`。每轮写入 `enterprise_memory_preview_guard`（identity/role/thread），`_load_memory_preview` 仅在角色为分析员、guard 与当前参数一致、已加载记忆状态匹配当前身份/线程时才发请求。
- **降权与切换清理**：角色非分析员时清除旧预览结果；`_memory_preview_state_matches` 增加角色校验；旧按钮点击在降权轮不会创建按钮、不会发请求；身份/线程切换继续复用 `_clear_memory_state` 清理预览与 guard。
- **返回项按真实契约双侧核验**：`_memory_preview_rows` 现在同时核验：
  - 响应 `query` 必须等于固定示例 `MEMORY_PREVIEW_QUERY`，否则视为不可核并降级为“召回预览数据未知”；
  - 已加载侧与返回侧均为 `active=True`、`invalidation_reason` 一致且为空、`valid_until` 可解析且未过期（缺失视为不可核）；
  - 返回侧与已加载侧的 `valid_until`、`invalidation_reason` 一致；
  - 原始层级一致（已加载记录自身的 `tier` 必须与所在分区一致，返回项按 `(tier, memory_id)` 同层匹配）；
  - 正文两侧均为非空字符串且完全一致；
  - 同层同标识在已加载列表中唯一；
  - `working` 返回项 `thread_id` 必须匹配当前线程；`episodic`/`semantic` 不限制合法跨线程长期记忆。
- **保留既有约束**：固定查询、`limit=8`、显式单次只读、返回顺序与层级展示、058F 替代关系与来源定位逻辑、无额外正文/标识泄露、无模型触发均未改变。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_memory(..., role=role)`。
2. 显式加载记忆：点击“加载记忆” → `_load_memory` → `GET /agent/memories?include_inactive=true&thread_id=...` → `memory_sections(...)`。
3. 示例预览（仅分析员）：点击“预览示例问题的记忆召回” → 当轮内联调用 `_load_memory_preview(token, identity, thread, role)` → 校验 guard 与记忆状态 → `GET /agent/memories/context`（固定 `query`、`thread_id`、`limit=8`）→ `_memory_preview_rows(...)` → `_show_memory_preview(...)`。
4. 失效清理：`_clear_memory_state()` 清理 `enterprise_memory`、`enterprise_memory_pending_run`、`enterprise_memory_preview` 与 `enterprise_memory_preview_guard`；刷新、身份/线程切换、提交、恢复等既有路径复用。
5. 专项测试：`tests/unit/test_workbench_memory.py` 更新关联规则单测、Fake API AppTest 与复用 EA-044 `WorkbenchHarness` 的真实路由端到端测试。

## 3. 技术决策

- **移除预览按钮的 `on_click` 回调**：Streamlit 回调在脚本主体重新拉取 `/agent/session` 之前执行，旧回调携带旧角色/身份/线程，降权时仍可能发请求。改为内联按钮判断后，点击在当轮角色刷新之后处理；替代方案是保留回调并在回调内再查会话，但那会引入额外请求且仍存在时序窗口，未采用。AI 提议，符合任务卡“旧回调不能发请求”。
- **guard 防御纵深**：每轮写入当前 identity/role/thread guard，`_load_memory_preview` 仅接受与 guard 一致的调用；即使测试或未来代码直接调用旧参数也不会发请求。AI 提议。
- **响应 query 不一致视为不可核**：固定示例预览必须对应固定查询；返回 `query` 缺失或不一致时返回 `None` 并安全降级，不展示数量/关联，不追加请求。AI 提议，符合“矛盾或不可核时不肯定关联”。
- **双侧有效性按同一时刻评估**：返回项与已加载项都用 `_memory_state` 计算状态，并比较 `valid_until`/`invalidation_reason`，防止一侧有效、另一侧失效或字段矛盾时误关联。AI 提议。
- **不限制跨线程长期记忆**：仅对 `working` 强制当前线程；`episodic`/`semantic` 保持原可见范围，由服务端返回与已加载列表决定。AI 提议。

## 4. 运行与测试

环境：Python 3.11.15。`uv run --offline pytest` 在本机仍因 `/tmp/uv-cache` 缺少 `pdfminer-six==20260107` 的离线索引条目而无法创建 `.venv`；沿用 EA-059 的既有 Python 3.11.15 环境 `/tmp/old-venv-ea038/bin/python`，通过 `PYTHONPATH` 指向本工作区 `src` 与 `/tmp/uv-cache` 中锁文件版本的缓存依赖（含 agent/course extra）执行同一套 pytest。仓库依赖、锁文件与代码未因此修改；runner 仍应以卡面 `uv run pytest` 在已同步环境实跑。

复现（修复前，2026-12-28）：

- viewer 进入工作台并加载本人记忆后可见“预览示例问题的记忆召回”，点击后 `context_requests` 从 0 变为 1（预期 0）。
- `_memory_preview_rows` 对返回项 `active=False`、`valid_until` 已过期的同层同标识同正文记录仍返回 `matched=True`（预期 `False`）。

修复后实测：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `python -m pytest -q tests/unit/test_workbench_memory.py` | `25 passed in 10.11s`，0 failed |
| 相关回归 | `python -m pytest -q tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py tests/unit/test_workbench_*.py` | `165 passed in 37.45s`，0 failed |
| 非 live 全量 | `python -m pytest -q -m 'not live'` | `904 passed, 40 skipped, 5 deselected, 10 subtests passed in 67.81s`，0 failed |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 累计敏感模式扫描 | 对相对 `origin/main` 的累计新增行与新增文件扫描 OpenAI 风格 `sk` 连字符前缀、连字符后 16 位以上连续 slug、GitHub `ghp_` 前缀 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上连续十六进制 | 见第 8 节 |

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例；未修改无关用例。

## 5. 问题与风险

- 本机未直接验证卡面 `uv run pytest` 的离线同步路径；runner 环境需确保依赖已同步。
- 预览关联仍只基于当前已加载列表与一次上下文响应；若列表被 `limit` 截断或服务端返回不完整，界面安全显示“未关联”，不会补取。
- 预览不等同于任务实际载荷，也不证明模型采纳；未验证真实浏览器、网络、模型、PostgreSQL、Redis、库存服务或 live 用例。
- 未验证 holdout、真实部署、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审。
- 未改动 058F 关系与来源跳转；真实浏览器布局与窄屏体验未核实。

## 6. 后续接手

1. 先读 `ui.py` 中 `MEMORY_PREVIEW_*` 常量、`_memory_preview_item_valid`、`_memory_preview_validity_fields`、`_memory_preview_rows`、`_load_memory_preview`、`show_memory` 的预览块；再读 `tests/unit/test_workbench_memory.py` 新增的 `_context_item`、双侧契约单测、同令牌降权与身份切换测试。
2. 复现顺序：先跑专项，再跑记忆/工作台回归，最后跑 `python -m pytest -q -m 'not live'`；确认 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把返回项的 `active` 改为 `False` 确认界面只显示“未关联”；把响应 `query` 改成其他值确认整体降级为“召回预览数据未知”；把分析员令牌在会话中途降为 viewer 并点击旧按钮，确认请求计数不增加。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复现两项缺陷、角色门控与内联点击、guard 清理、双侧有效性/契约核验、专项与回归测试、全量测试、扫描与交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现并验证反例，核对 runner 推送后的同版双 job 与终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-059f-memory-preview`
- 基准/父提交短 SHA：`661a55d5`（完整 40 位 SHA 见最终回执）
- 继承候选短 SHA：`a548946b`
- 父链（短 SHA，最近 6 个）：`a548946b` ← `661a55d5` ← `6160fd5c` ← `4b22a309` ← `12ab5c2b` ← `0e02e0a7`
- 相对主线累计差异：`git diff origin/main` 包含 EA-059 与 EA-059F 两阶段改动
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`；新增 `docs/handoff/EA-059F-memory-preview.md`
- 累计扫描结果：相对 `origin/main` 累计新增行与新增文件（含继承 EA-059 文档）`files_scanned=4 patterns=7 lines_scanned=1178 hits=0`
- 未验证边界：卡面 `uv run` 离线同步路径、真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
