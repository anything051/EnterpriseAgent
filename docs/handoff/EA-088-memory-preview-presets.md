# EA-088 工作台记忆预览按问题切换交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-088-memory-preview-presets`
基线：`53f4ee8`（EA-087 合入后的 `main`；完整 40 位 SHA 见最终回执）
范围：仅新增第二个只读预览预设、预览状态按预设隔离与边界文案，以及离线合成测试与本交接；未改依赖或锁文件、未下载或运行公开集、未触碰 holdout、未改 EA-036。
贡献归属：AI 按任务卡实现并执行专项/相关验证、完成敏感模式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 默认示例预设 | 已保留 | `MEMORY_PREVIEW_QUERY` 与原按钮、原只读 GET 路径不变；预设列表第一项仍为默认示例，现有行为与测试契约保持兼容 |
| EA-087 库存补货预设 | 已完成 | 新增 `MEMORY_PREVIEW_INVENTORY_QUERY = "请核对华东仓库 A100 的安全库存和补货周期是什么？"`，与 `tests/unit/test_memory_context_truncation.py` 的固定查询一致 |
| 不开放自由输入 | 已完成 | 仅提供 `st.selectbox` 两预设选择；`_load_memory_preview` 与 `_memory_preview_rows` 均拒绝非预设查询 |
| 显式点击才请求 | 已保持 | 切换预设只重绘并清空旧预览，不自动请求；仅点击“预览示例问题的记忆召回”才发 `GET /agent/memories/context`，固定 `limit=8` |
| 切换清空旧结果 | 已完成 | 预览状态记录所选 `query`；预设切换后状态不匹配即清除，不显示旧数量、旧关联或旧卡片标注 |
| query 不一致拒显 | 已完成 | 响应 `query` 必须等于当前所选预设；缺失、其他预设或自由输入查询均返回不可核并显示“召回预览数据未知。”，不展示数量/关联 |
| 满 8 条不臆断截断 | 已完成 | 返回达到 `limit=8` 时显示“仅凭返回条数无法确认是否发生截断”，不声称已截断或必然截断 |
| 合成 AppTest 覆盖 | 已完成 | 新增 `tests/unit/test_workbench_memory_preview.py`，覆盖预设常量、query 严格匹配、切换清空、显式点击、limit=8、满 8 边界与只读约束 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_workbench_memory_preview.py`。
- UI 入口：`show_memory` 的“示例问题记忆召回预览”区 → `st.selectbox("示例问题预设", ...)` → 显式点击按钮 → `_load_memory_preview(token, identity, thread, role, selected_query)` → `GET /agent/memories/context?query=<所选预设>&thread_id=<当前会话>&limit=8` → `_show_memory_preview(..., selected_query)` → `_memory_preview_rows(..., query=selected_query)` → `_memory_preview_links`。
- 状态隔离：`MEMORY_PREVIEW_PRESET_KEY` 保存所选预设；`MEMORY_PREVIEW_STATE_KEY` 记录身份、角色、线程、查询、载荷/错误；`_memory_preview_state_matches` 同时校验身份、角色、线程与所选查询。
- 数据流：只读取已加载记忆列表与一次上下文响应，不新增写入、任务、运行、工具或模型调用。

## 3. 技术决策

- **保留常量与默认值兼容**：保留 `MEMORY_PREVIEW_QUERY` 作为默认示例查询与函数默认参数，新增 `MEMORY_PREVIEW_PRESETS` 有序映射；既有测试与调用方无需改写。AI 提议，符合“保留默认示例”的任务要求。
- **用下拉预设而非自由输入**：选择 `st.selectbox` 限定两个预设，复用仓库已有 AppTest selectbox 交互模式，避免引入新的自由查询入口。AI 提议，符合“不开放自由输入”。
- **查询绑定预览状态**：预览状态保存请求 `query`，切换预设后立即失效；`_memory_preview_rows` 增加可选 `query` 参数并在响应不一致时整体拒显。AI 提议，符合“切换清空旧结果、query 不一致拒显”。
- **满 8 条只提示边界**：不把 `len(items) == 8` 解释为已截断，仅说明无法凭返回条数确认截断，避免把上限误读为截断事实。AI 提议，符合“满 8 不能断言截断”。

## 4. 运行与测试

环境：项目 Python `3.11.15`，`UV_CACHE_DIR=/tmp/uv-cache`；项目核心依赖与 pytest 已离线同步。本机只读 uv 缓存中存在 `streamlit 1.67.0` 及其缺失依赖，通过临时 `PYTHONPATH` 注入（未写入仓库、未改 `pyproject.toml`/`uv.lock`）后实际运行 AppTest；`langgraph` 仍缺失，相关既有用例按 `importorskip` 跳过。

### 4.1 卡面专项命令

- 原样命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_memory_preview.py`
- 结果：`3 skipped in 0.06s`（当前项目 venv 未安装 `streamlit`，三个用例均按 `importorskip` 跳过，退出码 0；未把跳过当通过）。
- 注入只读缓存中的 `streamlit 1.67.0` 依赖后：`PYTHONPATH=<临时依赖目录> UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_memory_preview.py`
- 结果：`3 passed, 1 warning in 1.55s`（1 warning 为既有 `jieba`/`pkg_resources` 弃用提示）。

### 4.2 相关回归

命令：`PYTHONPATH=<临时依赖目录> UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_memory.py tests/unit/test_memory_preview_links.py tests/unit/test_memory_rehearsal.py tests/unit/test_memory_trace_rehearsal.py tests/unit/test_demo_docs_contract.py tests/unit/test_memory_context_truncation.py tests/unit/test_history_report_binding.py`

结果：`54 passed, 7 skipped in 21.75s`。跳过项均因缺少可选依赖 `langgraph.graph`；未安装依赖、未绕过测试。

补充工作台回归：`tests/unit/test_workbench_api.py`、`test_workbench_scenarios.py`、`test_workbench_evidence.py`、`test_workbench_overview_scope.py`、`test_workbench_reconcile.py`、`test_workbench_resume.py`、`test_workbench_trace.py` → `42 passed, 32 skipped in 22.24s`（跳过项同为缺少 `langgraph.graph`）。

### 4.3 格式与敏感模式自查

- `git diff --check`：无输出。
- 敏感模式自查（覆盖 `ui.py`、新增测试与交接文件）：`files_scanned=3 patterns=7 hits=0`（7 类：`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制）。

## 5. 问题与风险

- **本机缺可选依赖**：项目 venv 未装 `streamlit`（离线无法补齐 `pyarrow`）与 `langgraph`；专项原样命令为 3 skipped，AppTest 仅在临时注入只读缓存依赖后实测通过。runner 若同样缺 `streamlit`，卡面命令将全为跳过而非执行 AppTest。
- **未验证真实环境**：未验证真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型采纳、live 用例与 holdout；未下载或运行公开集；EA-036 继续暂缓。
- **边界口径**：满 8 条仅提示无法确认截断，不推断服务端是否还有更多候选；预览仍只代表固定示例问题，不代表任务实际载荷或模型采纳。
- **未验证流程**：runner 自动提交后的候选完整 SHA、推送后的同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审均未由执行方验证；执行方未推送、未合并 `main`。

## 6. 后续接手

1. 阅读顺序：先看 `ui.py` 中 `MEMORY_PREVIEW_*` 常量、`_memory_preview_rows`、`_memory_preview_state_matches`、`_load_memory_preview`、`_show_memory_preview` 与 `show_memory` 预览块；再看 `tests/unit/test_workbench_memory_preview.py` 的三组断言。
2. 复现顺序：在具备 `streamlit` 的环境运行卡面专项；再运行第 4.2 节相关回归；确认两个预设的 GET 参数、切换清空、响应 query 不一致拒显与满 8 边界文案。
3. 适合用户亲自做的小改动：在库存补货预设返回 8 条时改为 7 条并观察边界文案变化；把响应 `query` 改成另一个预设确认整体拒显；在无 `streamlit` 环境复现 `importorskip` 跳过并记录差异。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增第二预设、预设选择与状态隔离、query 严格校验、满 8 边界文案、合成测试、专项/相关验证与敏感模式自查、本交接 | 本文件、仓库 diff、第 4 节测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-088-memory-preview-presets`
- 基线提交：`53f4ee8`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`53f4ee8` ← `5ae0ba5` ← `7a24914` ← `b1d3948` ← `73e1563` ← `fcfd88c` ← `2951074` ← `71c5c86`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`；新增 `tests/unit/test_workbench_memory_preview.py`、`docs/handoff/EA-088-memory-preview-presets.md`；无其他文件改动
- 敏感模式扫描：见第 4.3 节，7 类模式 0 命中；`git diff --check` 无输出
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、`langgraph` 路径、真实浏览器/数据库/模型/外部服务、live 用例与 holdout
