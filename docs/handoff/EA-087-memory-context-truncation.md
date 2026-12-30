# EA-087 记忆干扰下的实际上下文截断验证交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-087-memory-context-truncation`
基线：`5ae0ba5`（EA-086F 合入后的 `main`；完整 40 位 SHA 见最终回执）
范围：仅新增离线合成测试与本交接；未改产品代码、未接入 EA-086 重排、未下载或运行公开集、未触碰 holdout、未改依赖或锁文件；EA-036 继续暂缓。
贡献归属：AI 按任务卡编写冻结样例、执行专项/相关/非 live 验证、完成敏感模式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 配对样例冻结 | 已完成 | 同一查询下固定 2 条有效事实；无干扰组仅含这两条事实；干扰组加入 2 条仅同步状态、4 条跨区域、4 条跨商品、2 条低于阈值的无关记录，使预标注合格项达到 12 条（>8） |
| 真实服务截断路径 | 已完成 | 直接走临时 SQLite 上的真实 `MemoryService.record_session` 与 `MemoryService.context(..., limit=8)`；通过 monkeypatch 捕获 `select_relevant_memories` 的候选、分数、来源与入选顺序，不替换选择逻辑 |
| 阈值与截断区分 | 已完成 | 逐条记录区分 `score < MIN_RELEVANCE` 与“合格但因 `limit=8` 被截断”；并单列每次 seed 产生的低相关情景摘要 |
| 候选来源与入选顺序 | 已完成 | 捕获候选层级计数、语义记忆 `source` 标签、实际返回顺序与分数；核验规划器路径时复用既有 `RecordingPlanner` 和 `_spy_memory_selection` |
| 线程历史隔离 | 已完成（核心路径） | 两个场景各自使用独立临时 SQLite、独立目标线程、无上一轮运行；核心路径显式传 `working=[]`，完整路径断言 `kwargs["working"] == []` 与 `thread_history == []` |
| 规划器实际载荷 | 测试已写，运行跳过 | 完整 FastAPI/SessionService/RecordingPlanner 断言已加入，但本环境缺可选依赖 `langgraph`，实测跳过；真实规划器接收未验证 |
| 结果保留 | 已完成 | 固定样例下两条有效事实均未遗漏；2 条同步状态干扰分数高于事实但未挤掉；4 条跨商品合格项因 limit=8 截断。阴性结果如实保留，未调题或调阈值 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_memory_context_truncation.py`。
- 核心调用链：`SeedRecord` → `MemoryService.record_session`（临时 SQLite）→ `MemoryService.context(owner, QUERY, limit=8, working=[])` → `select_relevant_memories(candidates, QUERY, limit=8)` → `relevance_score` / `MIN_RELEVANCE` → 按分数、层级、时间排序后截断。
- 完整调用链（有 `langgraph` 时）：真实 FastAPI `PUT /agent/threads/{thread}/runs/{run}` → `SessionService._memory_context(..., limit=8)` → `MemoryService.context` → `workflow` 构造规划器 `HumanMessage` → `RecordingPlanner.payloads` 捕获 `memory_context` 与 `thread_history`。
- 数据流：每条 `SeedRecord` 用独立 session/run 写入一条语义事实；消息固定为“保存设置。”，其情景摘要与查询无词面重叠，作为低相关候选单列，不冒充业务事实。

## 3. 技术决策

- **同一查询、两个隔离场景**：查询固定为“请核对华东仓库 A100 的安全库存和补货周期是什么？”。基线只写两条有效事实；干扰组追加预标注干扰。两场景使用不同 SQLite 文件和目标线程，避免前一轮运行写入的情景记忆污染后一轮。
- **预标注先于运行**：有效事实、同步状态、跨区域、跨商品、无关记录均在测试常量中固定并标注；断言保留实际顺序与覆盖结果，不以“必须退化”为目标。
- **独立时间戳**：每条记录写入不同 `occurred_at`，使同分候选的稳定排序可复现；排序仍完全由真实 `select_relevant_memories` 完成。
- **核心与完整路径分层**：核心测试不依赖可选 `langgraph`，在当前离线环境可实测真实 `MemoryService` 选择与 limit=8；完整路径测试用 `pytest.importorskip("langgraph.graph")` 保护，缺依赖时明确跳过而不是替换成假规划器。
- **不接入 086 重排**：本轮只验证现有词面相关性选择与截断，不调用 EA-086/086F 的对照重排函数。

## 4. 运行与测试

环境：`uv 0.11.10`、项目 Python `3.11.15`；沙盒内使用 `UV_CACHE_DIR=/tmp/uv-cache` 让 `uv run` 使用既有缓存建立项目 venv。未安装缺失的可选依赖 `langgraph`、`streamlit`，未改 `pyproject.toml` 或 `uv.lock`。

### 4.1 专项

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_context_truncation.py`

结果：`1 passed, 1 skipped in 0.05s`。跳过项为完整规划器路径，原因：`could not import 'langgraph.graph': No module named 'langgraph'`。

### 4.2 相关回归

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_memory_retrieval_distractors.py tests/unit/test_memory_ranking_contrast.py tests/unit/test_memory_context_path.py`

结果：`21 passed, 4 skipped in 0.29s`。4 个跳过均来自 `test_memory_context_path.py` 缺少 `langgraph`。

### 4.3 非 live 全量

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q -m 'not live'`

结果：`24 errors during collection`（均为缺少 `streamlit` 的 UI/计时测试导入失败），另有 `2 skipped`（缺少 `langgraph`）与 `5 deselected`；未进入执行阶段。

补充：排除上述 24 个缺少 `streamlit` 的收集错误文件后，命令 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q -m 'not live' --ignore=...` 的结果为 `619 passed, 129 skipped, 5 deselected, 10 subtests passed in 10.94s`。跳过项主要来自缺少 `langgraph`、`streamlit` 或未配置迁移测试库 `RAG_TEST_DATABASE_URL`，不当作通过。

### 4.4 关键实测数字

`MIN_RELEVANCE = 0.12`。核心路径使用真实 `MemoryService.context(limit=8)`：

- 无干扰组：候选 4（语义 2、情景摘要 2），预标注合格项 2，入选 2；顺序 `fact-cycle`（0.6217）→ `fact-stock`（0.5975）；覆盖 2/2，干扰入选 0，遗漏 0。
- 干扰组：候选 28（语义 14、情景摘要 14），预标注合格项 12（>8），入选 8；顺序 `sync-board`（0.7489）→ `sync-normal`（0.6407）→ `fact-cycle`（0.6217）→ `fact-stock`（0.5975）→ `region-cycle-2`（0.4553）→ `region-stock-2`（0.4553）→ `region-cycle`（0.4553）→ `region-stock`（0.4553）。
- 干扰组覆盖 2/2，入选干扰 6（2 条同步状态 + 4 条跨区域），遗漏 0；4 条跨商品记录分数合格但因 `limit=8` 截断；2 条预标注无关语义记录与 14 条情景摘要未通过阈值。
- 结论：在这组预先冻结的配对样例中，高词面重叠的“仅同步状态”记录可以排到有效事实之前，但未挤掉两条事实；截断实际命中分数较低的跨商品合格项。该结论仅针对固定合成样例，不代表真实记忆分布或模型采纳。

## 5. 问题与风险

- **环境缺项**：本环境缺可选依赖 `langgraph` 与 `streamlit`；完整规划器载荷测试、044 上下文路径测试及大量 UI/计时测试被跳过或收集失败。未安装依赖、未改产品来绕过。
- **规划器接收未核实**：测试已写 `RecordingPlanner.payloads` 与 `_spy_memory_selection` 断言，但本次运行因缺少 `langgraph` 跳过，不能声称规划器实际载荷已实测。
- **词面分数局限**：仅同步状态记录因重复查询词获得 0.7489/0.6407，高于两条事实的 0.6217/0.5975；本轮未改产品评分，也未接入 086 重排。
- **样例边界**：单一查询、固定 2 条有效事实、10 条干扰；均为合成中文文本，不代表真实用户记忆分布、线上效果、模型采纳或 holdout。
- **未验证边界**：runner 自动提交后的候选完整 SHA、推送后的同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审、真实 PostgreSQL/Redis/Ollama/外部服务、live 用例与 holdout 均未验证。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_memory_context_truncation.py` 的 `VALID_FACTS`、`INTERFERENCE_DISTRACTORS`、`_spy_select`、`_summarize` 与核心断言；再看 `memory/service.py` 的 `MIN_RELEVANCE`、`relevance_score`、`select_relevant_memories` 与 `MemoryService.context`。
2. 复现顺序：先跑卡面专项；在具备 `langgraph` 的环境重跑完整规划器测试并核对 `memory_context` 与 `thread_history`；再跑相关回归和非 live 全量，按缺依赖/缺数据库分列 skip 与 error。
3. 适合用户亲自做的小改动：增加 1 条同步状态干扰，观察两条事实是否仍保留；把一条跨区域干扰改成更高词面重叠，核对截断对象如何变化；在具备 `langgraph` 后运行完整路径测试，比较规划器载荷与 `MemoryService.context` 返回值。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 冻结配对样例、核心真实服务截断测试、规划器路径测试代码、专项/相关/非 live 子集验证、敏感模式自查、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；在具备可选依赖后核对规划器实际载荷；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-087-memory-context-truncation`
- 基线提交：`5ae0ba5`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`5ae0ba5` ← `7a24914` ← `b1d3948` ← `73e1563` ← `fcfd88c` ← `2951074` ← `71c5c86` ← `ff46e9e`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：新增 `tests/unit/test_memory_context_truncation.py`、`docs/handoff/EA-087-memory-context-truncation.md`；无其他文件改动
- 敏感模式扫描：7 类模式（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制）覆盖两个新增文件全文；`files_scanned=2 patterns=7 lines_scanned=532 hits=0`；`git diff --check` 与新增文件 `--no-index --check` 均无输出
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、规划器实际接收（缺 `langgraph`）、真实模型/数据库/服务、live 用例与 holdout
