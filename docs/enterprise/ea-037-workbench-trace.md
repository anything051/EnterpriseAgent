# EA-037 工作台工具调用链展示

> 分支：`sol/ea-037-workbench-trace`
> 基准：`4d30e5f`（EA-035 交付；父链 `e8dfa74 → 112d4bd → 6e2e739`）
> 日期：2026-12-26
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`，新增 `tests/unit/test_workbench_trace.py` 与本文件；不改接口、鉴权、评分、原文检查、恢复语义，不新增依赖，不访问真实数据或外部服务。
> 贡献归属：AI 按任务卡完成实现、合成替身测试与本地验证；用户确认任务范围与安全红线，尚未亲自复核或复现。

## 1. 结论

1. 综合任务报告主视图现在直接展示**工具调用链**：调用顺序、中文工具名、状态、耗时和脱敏结果摘要；每次调用的尝试次数、状态码与复用标记放在“调用细节”折叠区按需展开。
2. 展示层只读取 `audit` 中的 `tool`、`status`、`code`、`elapsed_ms`、`attempt`、`reused` 并映射为固定中文文案；不输出 `call_id`、`execution_key`、令牌、令牌身份摘要或业务原始数据。
3. 原有“工具调用记录”折叠区保留任务 ID、总耗时、模型调用次数、Token 统计、预算丢弃数与 Agent 步骤，改名为“任务执行记录”；原先逐条打印 `call_id` 的文本已移除。

## 2. 实现与入口

### 2.1 关键函数与数据流

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `show_report(token, result)`。
- 纯展示辅助：
  - `_tool_summary(step)`：按 `status` / `tool` / `code` 映射中文脱敏摘要；成功但 `reused=True` 时显示“已复用本次任务保存的结果”。
  - `tool_trace_rows(audit)`：按输入顺序生成展示行，仅包含 `order`、`tool`、`status`、`elapsed`、`summary`、`attempt`、`code`、`reused`。
  - `show_tool_trace(audit)`：输出“工具调用链”子标题、总数统计和逐条折叠卡片；空审计显示“本次任务没有工具调用记录。”。
- 主视图顺序：报告状态与缺失依据 → 工具调用链 → 业务报告分节（含原有来源展开）→ 任务执行记录。
- 结果摘要映射覆盖：
  - 成功：销售汇总 / 库存快照 / 仓库制度 / 权限校验 / 未知工具。
  - 已拒绝：`permission_denied`、`invalid_arguments`、`invalid_call_id`、`already_obtained`、`already_attempted`、`tool_unavailable` 及兜底文案。
  - 失败：库存超时/不可用、销售查询超时、执行中断、等待预算、模型超时及兜底文案。

### 2.2 脱敏边界

- 主视图与折叠区均不读取或渲染 `execution_key`、`evidence_id`、令牌、身份摘要或原始证据行。
- 调用细节只显示尝试次数、固定状态码和是否复用；不再显示调用标识。
- 合成测试数据与合成替身 API 仅位于 `tests/unit/test_workbench_trace.py`，不落盘真实数据。

## 3. 验证与证据

### 3.1 专项测试（目标命令）

命令：`uv run pytest -q tests/unit/test_workbench_trace.py`

结果：`5 passed in 0.60s`。

覆盖内容：

- `tool_trace_rows` 的顺序、中文工具名/状态、耗时格式、结果摘要映射、未知状态兜底，以及不暴露 `call_id` / `execution_key`。
- Streamlit `AppTest` 真实组件交互：合成替身 API、点击“生成报告”、主视图调用链与“调用细节”折叠区断言。
- 线程模式下的 `st.rerun()` 与历史记录切换（`run-old` 与新 run 往返选择）。
- 角色切换（分析员 → 制度查阅）、权限拒绝报告、403 异常路径回归；断言令牌与令牌身份摘要不出现在渲染文本中。
- 空审计占位展示。

### 3.2 现有测试回归

命令：`uv run --locked --extra course --extra agent pytest -m 'not live' -q`

- 首次全量：`1 failed, 569 passed, 40 skipped, 5 deselected, 10 subtests passed`；失败项为 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`。
- 单独重跑该失败项：`1 passed in 0.87s`。
- 随后两次完整重跑：均为 `570 passed, 40 skipped, 5 deselected, 10 subtests passed`，0 failed。
- 40 个 skip 均因本机未配置迁移后的测试数据库；未把 skip 计为通过。

### 3.3 锁定与双 job CI 可执行步骤

- `uv lock --check`：通过。
- `uv build --wheel --offline`：成功构建 `enterprise_rag-1.0.0-py3-none-any.whl`。
- `docker compose config --quiet`（补充合成密码变量）：通过。
- 使用 `tools/release/ci_fixture.py` 生成临时环境文件后：`python3 tools/release/check_config.py --env-file ...` 通过；`docker compose --env-file ... -f compose.release.yaml -p ci-release config --quiet` 通过。
- **未核实（缺环境）**：本机 Docker daemon 不可用（`docker info` 返回非 0），因此 CI job 1 的 `docker compose up -d --wait` 与数据库测试、job 2 的镜像构建/启动/双应用鉴权冒烟未实际运行；未安装 Docker 或替代服务。

### 3.4 截图

- **未生成（缺环境）**：本执行沙盒禁止本地端口绑定，启动 Streamlit 或本地合成 API 时均报 `PermissionError: [Errno 1] Operation not permitted`。因此没有桌面/窄屏脱敏截图，也没有安装浏览器依赖或替代组件；已用 `AppTest` 完成真实组件交互实测。

### 3.5 硬规则自查

- 对完整 diff 新增行与新增文件执行令牌前缀、长十六进制、UUID、长连字符 slug 等模式扫描：`0 hits`。
- 未改动锁文件、依赖、迁移、数据、配置或凭据文件。

## 4. 风险与未核实项

- 桌面与窄屏视觉截图、真实浏览器布局未核实（原因见 3.4）。
- Docker daemon、数据库迁移后的 40 个测试与双 job CI 的容器部分未在本机实跑（原因见 3.3）。
- 首次全量回归出现过一次 CourseRAG 前端测试偶发失败，随后单测与两次全量均通过；未修改该测试，原因未定位。
- 中文摘要为固定映射，后续如新增工具或错误码，需要在 `ui.py` 补充映射，否则会落到通用兜底文案。

## 5. 后续接手

1. 先读 `ui.py` 的 `show_tool_trace` / `tool_trace_rows` / `show_report`，再运行目标测试确认调用链展示与脱敏断言。
2. 在具备 Docker daemon 与本地端口绑定权限的环境重跑双 job CI 与 40 个数据库测试，并补齐桌面/窄屏截图。
3. 适合用户亲自做的小改动：调整结果摘要中文措辞；为新增错误码补映射；在可截图环境复核窄屏折行与折叠区体验。

## 6. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 调用链展示、脱敏辅助函数、AppTest 专项测试、文档与本地可执行验证 | 本文件、`tests/unit/test_workbench_trace.py`、本次候选改动 |
| 用户已亲自完成 | 确认任务范围、安全红线与串行排期 | 任务卡与项目协作规则 |
| 计划用户以后完成 | 复核展示文案与布局、在 Docker 环境实跑 CI、亲自复现专项测试 | 待办 |
