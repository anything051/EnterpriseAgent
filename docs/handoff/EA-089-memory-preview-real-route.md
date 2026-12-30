# EA-089 双预设真实路由与上限提示交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-089-memory-preview-real-route`
基线：`d414409`（EA-088 合入后的 `main`；完整 40 位 SHA 见最终回执）
范围：仅调整 EA 工作台记忆预览的展示上限文案、超限响应拒显，补充进程内 FastAPI + 临时库 + 合成 AppTest 的双预设真实路由测试与本交接；未改接口、权限、排序、依赖或锁文件，未下载或运行公开集，未触碰 holdout，未改 EA-036。
贡献归属：AI 按任务卡实现并执行专项、相关、非 live 全量验证、敏感模式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 不足 8 条与空态上限提示 | 已完成 | `_show_memory_preview` 在返回条数小于 8（含 0 条）时显示“本次预览请求上限为 limit=8 条；当前返回 N 条。”，空态仍保留“本次示例问题未召回记忆。” |
| 满 8 条边界文案 | 已保留 | 返回 8 条时继续显示“本次返回已达到 limit=8 条上限；仅凭返回条数无法确认是否发生截断。”，不声称已截断 |
| 超 8 条异常响应拒显 | 已完成 | 展示层在生成关联前检查响应 `items` 长度，超过 8 条时显示“召回预览数据未知。”并返回空关联，不展示数量、关联或已加载行反向标注 |
| 双预设真实路由测试 | 已完成 | 新增进程内 FastAPI、临时 SQLite 记忆库、真实 `/agent/threads`、`/agent/memories`、`/agent/memories/context` 与合成 AppTest 用例，复用 EA-087 的 2 条有效事实、10 条干扰事实与 2 条低相关事实，并补充默认题 3 条合成事实 |
| 同线程两题实际顺序 | 已完成 | 同一线程分别请求默认题与库存补货题，核对真实服务返回顺序与界面展示顺序一致；库存题保持 EA-087 的 8 条实际顺序，默认题按当前相关性排序返回 8 条 |
| 双向关联 | 已完成 | 逐条核对预览区“第 i 条 · 语义记忆 · 对应已加载列表第 p 条”与已加载卡片“本次示例召回第 i 条”双向一致，且未命中卡片无反向标注 |
| 切换与隔离 | 已完成 | 覆盖预设切换及切回无旧结果、切线程及切回无旧结果、分析员降级为查阅员后不沿用、恢复分析员后不自动复用旧预览 |
| 请求与无副作用 | 已完成 | 重新绘制不新增 context 请求；每次点击预览仅新增 1 次 `GET /agent/memories/context`；全程无写入、无业务任务、无规划器/工具调用 |
| 敏感字段隐藏 | 已完成 | 真实路由测试核对响应与已加载列表中的 `memory_id`、`source`、`source_session`、`run_id`、`fact_key` 等不进入界面文本 |
| 合成反例 | 已完成 | 用 9 条且前 9 条均可匹配已加载行的响应验证整体拒显，确认不输出数量、关联与反向标注 |

## 2. 入口和调用链

- 专项入口：`tests/unit/test_workbench_memory_preview.py`（6 个用例）。
- UI 入口：`show_memory` 的“示例问题记忆召回预览”区 → `st.selectbox("示例问题预设", ...)` → 显式点击按钮 → `_load_memory_preview(...)` → `GET /agent/memories/context?query=<所选预设>&thread_id=<当前会话>&limit=8` → `_show_memory_preview(...)` → `_memory_preview_rows(...)` → `_memory_preview_links(...)`。
- 展示上限：`_show_memory_preview` 在调用 `_memory_preview_rows` 前拒绝 `len(items) > 8` 的响应；合法响应按返回条数显示满 8 边界文案或不足 8 上限文案。
- 真实路由链路：`WorkbenchHarness` 构建 `create_enterprise_app` → `TestClient` 进程内 FastAPI → `httpx.Client.request` 重定向到 `TestClient` → 真实 bearer 鉴权、线程与记忆路由 → `MemoryService` → 临时 `SQLiteMemoryStore`。
- 数据流：`POST /agent/memories/sessions` 仅用于测试前置写入；界面运行期只读 `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/{id}/runs`、`GET /agent/memories` 与 `GET /agent/memories/context`。

## 3. 技术决策

- **超限拒显放在展示层而非 `_memory_preview_rows`**：原有 `test_memory_preview_rows_preserve_order_and_require_contract_match_on_both_sides` 使用 20 条载荷验证关联退化矩阵，属于需保留的原测试；将 `>8` 拒显放在 `_show_memory_preview` 可在进入关联计算前整体拒绝，既不破坏原测试，也保证界面不产生错误关联。AI 提议，符合“保留原测试、超 8 拒显、禁止错误关联”。
- **复用 EA-087 固定事实并补充默认题事实**：直接导入 `VALID_FACTS`、`INTERFERENCE_DISTRACTORS`、`BELOW_THRESHOLD_DISTRACTORS`，保证库存题与 087 交接口径一致；默认题补充 `fact:warehouse_discrepancy`、`fact:duty_owner`、`preference:response_style` 三条合成事实，使两题返回集合不同且可核对交叉干扰。AI 提议，符合“复用 087 干扰事实”。
- **以真实接口响应为顺序基准并显式断言固定顺序**：测试先用真实 `/agent/memories/context` 获取两题响应并断言固定内容顺序，再核对 AppTest 展示顺序与反向卡片标注，避免只验证 UI 自洽。AI 提议，符合“核实际顺序和双向关联”。
- **临时依赖叠加而不改项目依赖**：本机项目 venv 无 `streamlit`/`langgraph`；为取得 AppTest 实测证据，从本机只读 uv 缓存按 Python 3.11 兼容 wheel tag 解析临时 `PYTHONPATH`，未写入仓库、未改 `pyproject.toml`/`uv.lock`、未联网安装。

## 4. 运行与测试

环境：项目 Python `3.11.15`，`uv` 离线使用 `/tmp/uv-cache` 同步基础 venv；未改依赖文件。`langgraph.checkpoint.postgres` 与数据库测试环境变量缺失，相关用例按原测试跳过。

### 4.1 卡面原样命令

- 命令：`UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_workbench_memory_preview.py`
- 结果：`6 skipped in 0.12s`（项目 venv 未安装 `streamlit`，6 个用例均按 `importorskip` 跳过，退出码 0；未把跳过当通过）。

### 4.2 临时只读缓存叠加后的专项

- 做法：从本机只读 uv 缓存解析兼容 Python 3.11 的 `streamlit 1.67.0`、`langgraph 1.2.23` 及传递依赖，仅通过临时 `PYTHONPATH` 叠加，未写入仓库或项目 venv。
- 命令：`PYTHONPATH=<临时叠加层> .venv/bin/python -m pytest -q tests/unit/test_workbench_memory_preview.py`
- 结果：`6 passed in 4.25s`。

### 4.3 相关回归

- 命令：`PYTHONPATH=<临时叠加层> .venv/bin/python -m pytest -q tests/unit/test_workbench_memory_preview.py tests/unit/test_workbench_memory.py tests/unit/test_memory_preview_links.py tests/unit/test_memory_context_truncation.py tests/unit/test_memory_context_path.py tests/unit/test_history_report_binding.py`
- 结果：`51 passed in 24.54s`。

### 4.4 同版非 live 全量

- 命令：`PYTHONPATH=<临时叠加层> .venv/bin/python -m pytest -q -m "not live"`
- 结果：`1156 passed, 34 skipped, 5 deselected, 10 subtests passed in 154.65s`。
- 跳过分列：`langgraph.checkpoint.postgres` 缺失 1 项；未配置 `RAG_TEST_DATABASE_URL` 或 `ENTERPRISE_TEST_READER_URL` 的数据库相关用例 33 项；5 项 live 用例按 `-m "not live"` 显式排除。
- 过程记录：首次叠加层误选 cp313 的 `pyarrow`，导致 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 因 `pyarrow.lib` 无法导入失败；按 Python 3.11 wheel tag 重选叠加层后复跑该用例与专项为 `12 passed`，随后全量复跑通过。该失败属于临时叠加层选择问题，不是仓库改动。

### 4.5 格式与敏感模式自查

- `git diff --check`：无输出。
- 敏感模式扫描：覆盖 `ui.py`、新增测试与本交接共 3 个文件；7 类模式（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制）`hits=0`。

## 5. 问题与风险

- **项目 venv 缺可选依赖**：卡面原样命令在项目 venv 下为 6 skipped（缺 `streamlit`）；AppTest 实测依赖临时只读缓存叠加层，runner 环境若同样缺依赖将只得到跳过结果。
- **未验证真实环境**：未验证真实浏览器、真实 PostgreSQL/Redis/库存服务、真实模型采纳、live 用例与 holdout；未下载或运行公开集；EA-036 继续暂缓。
- **未验证流程**：runner 自动提交后的候选完整 SHA、推送后的同版双 job CI、小黄初审、EA 技术负责人固定 SHA 终审均未由执行方验证；执行方未推送、未合并 `main`。
- **边界口径**：满 8 条仍只说明无法确认是否截断，不代表服务端一定还有更多候选；预览只代表固定示例问题，不代表任务实际载荷或模型采纳；超 8 条拒显后不展示部分结果，也不做降级截取。

## 6. 后续接手

1. 阅读顺序：先看 `ui.py` 中 `_show_memory_preview` 的上限分支与超限拒显；再看 `tests/unit/test_workbench_memory_preview.py` 的 3 个新增合成用例、`real_route_harness` 与真实路由双预设用例。
2. 复现顺序：在具备 `streamlit` 与 `langgraph` 的环境先跑卡面专项；再跑第 4.3 节相关回归与第 4.4 节非 live 全量；核对两题返回顺序、双向标注、切换/切回/切线程/降权清空与请求计数。
3. 适合用户亲自做的小改动：把默认题 3 条事实中的一条改到更早时间并观察两题顺序变化；把库存题响应人为追加到 9 条确认整体拒显；把不足 8 条的提示文案改得更明确后复核测试断言。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 预览上限文案与超 8 拒显、双预设真实路由测试、合成反例、专项/相关/非 live 全量验证、敏感模式自查、本交接 | 本文件、仓库 diff、第 4 节测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-089-memory-preview-real-route`
- 基线提交：`d414409`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`d414409` ← `53f4ee8` ← `5ae0ba5` ← `7a24914` ← `b1d3948` ← `73e1563` ← `fcfd88c` ← `2951074`；完整 40 位 SHA 见最终回执
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory_preview.py`；新增 `docs/handoff/EA-089-memory-preview-real-route.md`；无其他文件改动
- 敏感模式扫描：3 个文件 7 类模式 0 命中；`git diff --check` 无输出
- 未验证边界：runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、`langgraph.checkpoint.postgres` 路径、真实浏览器/数据库/模型/外部服务、live 用例与 holdout
