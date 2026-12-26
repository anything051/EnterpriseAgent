# EA-038 工作台证据展示交接

> 分支：`sol/ea-038-workbench-evidence`
> 基准：`c412345`（EA-037F 候选；父链 `8b7b238 → 4d30e5f → e8dfa74 → 112d4bd`）
> 日期：2026-12-27
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、新增 `tests/unit/test_workbench_evidence.py` 与本文件；未改动产品接口、鉴权、评分、原文检查路径与恢复语义，未新增依赖，未访问真实数据、外部服务或 holdout。
> 贡献归属：AI 按任务卡完成实现、合成 AppTest 与本地验证；用户确认范围与安全红线，尚未亲自复核或复现。

## 1. 本轮实际实现

1. **报告章节与工具调用双向唯一关联**：新增纯展示辅助 `evidence_links(audit, evidence, sections)`，沿用 EA-037F 的匹配规则（`ok` + 工具/来源类型一致 + 非空 `evidence_id` + 唯一依据 + 唯一成功关联），并补充“唯一章节引用”校验。章节侧显示“关联工具调用：第 N 条 · 工具 · 成功”与“定位对应调用”按钮；调用侧显示“对应报告章节：第 X 节 · 标题”与“定位对应章节”按钮。无匹配、来源不匹配、重复依据、悬空引用、多次成功调用、多章节共享同一依据均给出固定中文原因，不串用。
2. **`_show_evidence` 显式业务字段白名单**：SQL 仅展示 `query_id`、`parameters.day/region`、`data.order_count/units/revenue_cents`；API 仅展示 `endpoint`（去掉查询串与片段）、`data.sku/snapshot/on_hand/reserved/safety_stock`；文档仅展示行号、页码、章节路径与“文档版本已核验/未知”，不展示 `source_id/version_id/unit_id/chunk_id` 等原始标识。未知来源类型不再 `st.json` 透传未知字段。
3. **脱敏与遗留兼容**：`evidence_id`、`call_id`、`execution_key`、`content_hash`、令牌、身份摘要、未知字段与敏感状态码不进入 `_show_evidence` 输出；缺失标题/正文/耗时/尝试次数/任务 ID 继续显示未知占位，不写 0 耗时、不生成时间戳。
4. **交互状态隔离**：调用选择框 key 为 `trace-call-{sha256(scope|report_id)[:16]}`，章节定位 key 为 `section-focus-{同哈希}`；切换线程或报告时不会串用选中项与定位状态；点选只改会话状态，不重复提交任务或写入运行记录。
5. **测试覆盖**：新增 12 项合成 AppTest/纯函数测试，覆盖双向点选、rerun 不重复请求、缺 ID/错工具/重复/悬空/歧义/多章节冲突、未知来源不透传、畸形标量字段脱敏、文档缺失定位信息、遗留报告缺字段、切线程不串选中、403/500 权限与异常回归、原文单元读取路径。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `show_report(token, result, scope=None)`。
- 数据流：`show_report` → 状态/缺失依据提示 → `_show_sections(..., audit=...)` → `show_tool_trace(...)` → `_show_execution_record`。
- 关键纯展示辅助：
  - `evidence_links(audit, evidence, sections)`：返回 `{"calls": [...], "sections": [...]}`，不包含原始 ID；`calls` 与 `audit` 顺序对齐，`sections` 与 `sections` 顺序对齐。
  - `_ok_evidence_indices(steps)`：统计成功且属于证据类工具的调用下标；`tool_trace_rows` 与 `evidence_links` 共用，保证采纳与关联口径一致。
  - `_pick_fields(source, spec)` 与 `EVIDENCE_BUSINESS_FIELDS`：按白名单递归提取业务字段并转中文标签。
  - `_show_evidence`：SQL/API/文档三类依据的唯一渲染出口；文档“读取完整原文单元”仍调用既有 `/agent/sources/{source_id}/{version_id}/{unit_id}`。
  - `_show_sections`：章节卡片内显示证据、关联调用与“定位对应调用”；定位章节时显示“▶ 当前定位章节”并展开对应依据。
  - `show_tool_trace`：调用链与单次调用依据面板；显示关联章节与“定位对应章节”。
- 选中状态：`trace-call-{key_hash}`、`section-focus-{key_hash}`；`key_hash = sha256(f"{scope or ''}|{report_id or ''}".encode()).hexdigest()[:16]`。

## 3. 技术决策

- **双向关联口径**：复用 EA-037F `_match_evidence` 判定调用采纳；新增章节侧反向索引与 `section_refs` 唯一性校验。多章节引用同一依据时两侧均标记 `ambiguous_section`，避免一侧声称唯一匹配而另一侧无法定位。
- **定位交互**：使用按钮写入会话状态后 `st.rerun()`，而不是在每个章节内嵌独立选择框；AppTest 可直接点击按钮并验证 selectbox 值与展开状态，且不产生新的网络请求。由 AI 提出，范围由任务卡确认。
- **白名单而非黑名单**：`_show_evidence` 从“排除若干字段后整包 JSON”改为显式字段表，未知字段默认丢弃；`endpoint` 额外剥离查询串/片段，防止参数化令牌进入界面。
- **文档版本脱敏**：文档依据不再显示 UUID 形式的 `version_id`，改为“文档版本已核验/未知”；原文读取仍使用内部定位信息，保持原文检查语义不变。
- **状态隔离**：选中与定位状态全部按 `scope|report_id` 哈希隔离；切换线程、会话记录或报告时自动使用新 key，不继承其他线程选中项。

## 4. 运行与测试

### 4.1 环境说明

本执行沙盒默认 `uv` 缓存目录不可写；使用 `UV_CACHE_DIR=/tmp/uv-cache` 并修复了该临时缓存中指向错误 archive 的符号链接/缺失的新版 `.http` 条目后，以离线锁定依赖建立 `.venv`。上述缓存修复仅发生在 `/tmp/uv-cache`，未改动仓库文件。runner 环境可直接执行卡面命令 `uv run pytest -q tests/unit/test_workbench_evidence.py`。

### 4.2 专项测试（卡面命令，锁定模式）

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --locked --offline --no-sync pytest -q tests/unit/test_workbench_evidence.py`

结果：`12 passed in 1.82s`。

EA-037F 回归专项：`UV_CACHE_DIR=/tmp/uv-cache uv run --locked --offline --no-sync pytest -q tests/unit/test_workbench_trace.py` → `13 passed in 1.73s`。

### 4.3 全量非 live 回归

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --locked --offline --no-sync pytest -m 'not live' -q`

- 最终全量：`590 passed, 40 skipped, 5 deselected, 10 subtests passed in 15.27s`，0 failed。
- 过程中曾观察到 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 一次 AppTest 偶发超时（本轮未修改 CourseRAG，EA-037F 交接已记录同类偶发）；单独重跑 `1 passed in 0.86s`，随后全量通过。
- 40 个 skip 均因未配置迁移后的测试数据库；未将 skip 计为通过。

### 4.4 CI 可本地执行项

- `UV_CACHE_DIR=/tmp/uv-cache uv lock --check --offline`：退出码 0。
- `UV_CACHE_DIR=/tmp/uv-cache uv build --wheel --offline`：`Successfully built dist/enterprise_rag-1.0.0-py3-none-any.whl`（构建产物已移出工作区，`dist/` 本就在 `.gitignore`）。
- 按 CI 临时变量执行 `docker compose config --quiet`：退出码 0。
- 全量 pytest 已在 4.3 实跑，等价于 CI `test` job 的测试步骤（未设置 `RAG_TEST_DATABASE_URL`，故 40 项数据库测试 skip）。

### 4.5 未核实项（缺环境）

- **Docker / 双 job CI 全实跑：未完成**。`docker info` 退出码 1（无可用 daemon），`docker compose up -d --wait`、数据库迁移后 40 项测试与 `release-containers` job 无法在本机执行；CI 远端状态未核实。
- **桌面 + 窄屏脱敏截图：未生成**。沙盒本地端口绑定报 `PermissionError: [Errno 1] Operation not permitted`，且隔离环境无 Playwright/Selenium/pyppeteer 与 Chromium 自动化依赖；按卡面要求未安装替代组件。机器上虽有 `Google Chrome.app`，但无法在不可绑定端口的环境启动 Streamlit 并完成真实浏览器交互截图。
- **真实浏览器布局与折叠体验：未核实**；本轮仅以 Streamlit AppTest 合成替身验证组件树、交互与状态。

## 5. 问题与风险

- 真实浏览器桌面/窄屏排版、滚动定位与折叠区体验仍需在有端口绑定与浏览器自动化环境复核。
- Docker 双 job、迁移后数据库测试与 CI 远端结果未在本机验证。
- `test_streamlit_login_streaming_citations_and_refusal` 仍存在偶发 AppTest 超时；本轮未定位根因，未修改该测试。
- 业务字段白名单为静态表；后续新增证据字段或工具时需同步更新 `EVIDENCE_BUSINESS_FIELDS`，否则新字段会被安全地忽略（不展示）。
- 线程模式 rerun 仍按既有逻辑 `GET` 会话记录；不会重复 `POST /agent/tasks` 或 `PUT` 运行记录。
- `evidence_links` 的调用侧与章节侧口径统一为“成功证据类调用计数”，未知工具与权限校验调用不计入成功关联，与 EA-037F 保持一致。

## 6. 后续接手

1. 先读 `ui.py` 的 `evidence_links`、`_pick_fields`、`_show_evidence`、`_show_sections`、`show_tool_trace`，再跑 `tests/unit/test_workbench_evidence.py` 确认双向关联与白名单断言。
2. 在可绑定端口且具备浏览器自动化的环境补桌面/窄屏脱敏截图；在具备 Docker daemon 与测试数据库的环境重跑双 job CI。
3. 适合用户亲自做的小改动：调整中文原因文案；为新增证据字段补白名单映射；在浏览器环境复核“定位对应章节”后的滚动与折叠体验。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 双向唯一关联、业务字段白名单脱敏、定位按钮与状态隔离、12 项合成 AppTest/纯函数测试、EA-037F 与全量回归、本文档 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_evidence.py`、本文件 |
| 用户已亲自完成 | 确认 EA-038 范围、安全红线、串行依赖与模型选择（任务卡） | 任务卡与项目协作规则 |
| 计划用户以后完成 | 复核展示文案与白名单、亲自复现专项测试、在具备环境时补截图与 Docker/CI/数据库验证 | 待办 |
