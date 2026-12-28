# EA-059 记忆召回示例预览交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-059-memory-preview`
基准：`661a55d5`（EA-058F 候选，已核对 `origin/main` 一致；完整 40 位 SHA 见最终回执）
范围：工作台 UI、专项单测、交接文档；未改 API、存储、模型、权限、依赖、迁移或数据；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、测试、实测、扫描与文档；用户确认方向/范围/红线，任务卡约束属团队；未记录用户亲自编写代码或运行命令。

## 1. 本阶段实际实现

- 在记忆（只读）区新增“预览示例问题的记忆召回”入口：仅在记忆已成功加载且存在当前线程时显示，固定展示 EA-044 合成 `QUERY`，点击前不请求 `GET /agent/memories/context`。
- 仅点击按钮时调用一次现有 `GET /agent/memories/context`，参数固定为 `query=<EA-044 QUERY>`、`thread_id=<当前线程>`、`limit=8`；不把自由输入、实际问题或记忆正文放进查询串。
- 预览严格按服务返回顺序展示“数量、层级、在已加载列表的对应序号”。只有同层、同标识、内容一致且当前有效、并在已加载列表中唯一的可见记录才关联；重复标识、内容不一致、失效/过期、跨线程不可见或格式未知时仅显示“未关联”。
- 预览不输出额外正文、原始 `rendered`、`memory_id`、令牌或底层错误细节，并明确提示“不代表本次任务实际载荷或模型采纳；不写入，也不触发模型或业务执行”。
- 预览状态纳入 `_clear_memory_state`：显式刷新/重试记忆、切换身份或线程、提交任务或恢复导致记忆状态失效时清除旧预览；重绘不自动重查。空结果、401/403/404、超时/连接失败、500、异常或畸形响应均安全降级。
- 未改动 058F 的替代关系计算与“定位来源运行”逻辑；原有记忆/工作台回归通过。

## 2. 入口和调用链

1. 工作台入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()` → `show_memory(...)`。
2. 显式加载记忆：点击“加载记忆” → `_load_memory` → `GET /agent/memories?include_inactive=true&thread_id=...` → `memory_sections(...)`。
3. 示例预览：点击“预览示例问题的记忆召回” → `_load_memory_preview` → `GET /agent/memories/context` → `MemoryService.context(owner_id, query, thread_id=..., limit=8)` → `_memory_preview_rows(...)` → `_show_memory_preview(...)`。
4. 失效清理：`_clear_memory_state()` 同时清理 `enterprise_memory`、`enterprise_memory_pending_run` 与 `enterprise_memory_preview`；由刷新、身份/线程切换、提交、恢复等既有路径复用。
5. 专项测试：`tests/unit/test_workbench_memory.py` 新增纯函数关联规则测试、Fake API AppTest 测试，以及复用 EA-044 `WorkbenchHarness`、真实进程内 FastAPI 路由、真实 `MemoryService`、临时 SQLite 与断网 AppTest 的端到端测试。

## 3. 技术决策

- **复用现有上下文路由**：不新增 API，直接调用 `GET /agent/memories/context`，确保预览与任务实际读取使用同一服务端筛选逻辑。替代方案是前端自行筛选或另建路由，会偏离“现有接口”要求，未采用。AI 提议，任务卡确认。
- **只在已加载列表内关联**：以 `memory_sections` 的可见列表和原始已加载 payload 建立 `(tier, memory_id)` 索引；要求候选唯一、状态为有效、内容精确一致。无法唯一核实时只显示“未关联”，不补取、不展示正文或标识。AI 提议，符合任务卡隐私与证据边界。
- **状态与缓存边界**：预览结果放入独立 session state，并纳入现有 `_clear_memory_state`；重绘只渲染不请求。错误分类复用安全文案，不拼接底层异常。AI 提议。
- **入口范围**：预览挂在已加载记忆的当前线程视图，不新增服务端角色判断；API 仍按身份隔离，分析员为卡面主场景，已有记忆读取权限的身份不会因新增 UI 获得新 API 权限。AI 提议，未改变权限契约。
- **测试复用 044 路径**：不预置 HTTP 响应或 mock `MemoryService.context`；使用真实路由、真实服务与临时 SQLite，只在 AppTest 断网环境验证。AI 提议，任务卡要求。

## 4. 运行与测试

环境：Python 3.11.15。任务卡命令 `uv run pytest -q tests/unit/test_workbench_memory.py` 在本机首次离线同步时因 `/tmp/uv-cache` 缺少 `pdfminer-six==20260107` wheel 失败，未联网下载；随后使用本机既有 Python 3.11.15 环境 `/tmp/old-venv-ea038/bin/python`，通过 `PYTHONPATH` 指向本工作区 `src` 与 `/tmp/uv-cache` 中锁文件版本的缓存依赖（含 agent/course extra）执行同一套 pytest。仓库依赖、锁文件与代码未因此修改；runner 仍应以卡面 `uv run pytest` 在已同步环境实跑。

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 专项（最终） | `python -m pytest -q tests/unit/test_workbench_memory.py` | `24 passed in 8.89s`，0 failed |
| 记忆/工作台回归（最终） | `python -m pytest -q tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py tests/unit/test_workbench_*.py` | `164 passed in 35.96s`，0 failed |
| 非 live 全量（最终） | `python -m pytest -q -m 'not live'` | `903 passed, 40 skipped, 5 deselected, 10 subtests passed in 66.98s`，0 failed |
| 空白检查 | `git diff --check` | 退出码 0，无输出 |
| 敏感模式扫描 | 对 diff 新增行与新增文件扫描 `sk-`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、私钥 PEM 头、UUID、32 位以上连续十六进制 | `files_scanned=3 patterns=7 lines_scanned=826 hits=0` |

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例。过程首次非 live 全量出现 1 个失败，定位为本机临时 `PYTHONPATH` 选中了不完整的 `pandas` 缓存归档（环境问题），改用完整缓存归档后全量通过；未修改无关用例。

## 5. 问题与风险

- 本机未直接验证卡面 `uv run pytest` 的离线同步路径；runner 环境需确保 `agent` extra 与 dev 依赖已同步。测试代码本身已在 Python 3.11.15 + 锁文件版本依赖下实跑通过。
- 预览关联只基于当前已加载列表；若 API `limit` 截断、跨身份不可见或加载列表未包含目标，界面会安全显示“未关联”，不会额外补取。
- 预览不等同于任务实际载荷，也不证明模型采纳；未验证真实浏览器、网络、模型、PostgreSQL、Redis、库存服务或 live 用例。
- 未验证 holdout、真实部署、同版双 job、runner 自动提交后的候选 SHA、初审与固定 SHA 终审。
- 未改动 058F 关系和来源跳转，但真实浏览器布局与窄屏体验未核实。

## 6. 后续接手

1. 先读 `ui.py` 中 `MEMORY_PREVIEW_*` 常量、`_memory_preview_rows`、`_load_memory_preview`、`_show_memory_preview` 与 `show_memory` 的预览块；再读 `tests/unit/test_workbench_memory.py` 新增的纯函数、Fake AppTest 和 `preview_harness` 真实链路测试。
2. 复现顺序：先跑专项，再跑记忆/工作台回归，最后跑 `python -m pytest -q -m 'not live'`；确认 40 个 skip 与 5 个 deselected 的来源。
3. 适合用户亲自做的小改动：把预览上下文响应中的一条记录改成重复标识，确认界面只显示“未关联”；在已加载列表加入一条已过期语义记忆，确认预览不关联；切换线程后确认旧预览消失且请求计数不增加。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 工作台预览实现、状态失效清理、关联/降级逻辑、专项与真实链路测试、回归/全量/扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现、扩展重复标识/过期/切换线程反例，并核对 runner 推送后的同版双 job | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-059-memory-preview`
- 基准/父提交短 SHA：`661a55d5`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 6 个）：`661a55d5` ← `6160fd5c` ← `4b22a309` ← `12ab5c2b` ← `0e02e0a7` ← `5b220f68`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`；新增 `docs/handoff/EA-059-memory-preview.md`
- 未验证边界：卡面 `uv run` 离线同步路径、真实浏览器/网络/模型/数据库/库存服务、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
