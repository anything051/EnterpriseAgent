# EA-037F 工作台工具调用链退修交接

> 分支：`sol/ea-037f-workbench-trace`
> 基准：`8b7b238`（EA-037 候选；父链 `4d30e5f → e8dfa74 → 112d4bd → 6e2e739`）
> 日期：2026-12-26
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_trace.py` 与本文件；不改产品接口、鉴权、评分、原文检查、恢复语义，不新增依赖，不访问真实数据或外部服务。
> 贡献归属：AI 按任务卡完成退修实现、合成 AppTest 与本地验证；用户确认范围与安全红线，尚未亲自复核或复现。

## 1. 本轮实际实现

1. **区分调用成功与报告采纳**：`tool_trace_rows` 现在接收 `audit`、`evidence`、`sections`，逐条判定报告采纳。仅当 `status=ok`、工具与来源类型匹配（销售→sql、库存→api、制度→document）、`evidence_id` 非空、依据存在且唯一、成功关联唯一、章节实际引用该依据时，才标记“已纳入报告”；其余明确显示“未纳入（原因）”。
2. **点选单次调用定位**：`show_tool_trace` 改为接收 token 与报告上下文，新增“查看单次调用依据”选择框。选中后展示对应依据（来源名称、数据快照/JSON 或原文定位），无匹配时显示明确原因；失败尝试与后续成功尝试按各自记录匹配，不串用。
3. **遗留报告健壮性**：`show_report`、章节与执行记录全部改为安全取值。缺字段显示“未知/耗时未知/尝试次数未知”，缺耗时不写 0；未知工具显示“未知工具”；悬空引用显示“未找到对应依据”；缺失证据标识显示“未关联依据”；重复证据 ID 显示警告并逐条展开，不静默覆盖；状态码按白名单映射，未知码统一显示“其他状态码”；业务章节排在工具调用链之前，异常/状态提示置顶；不生成任何时间戳。
4. **脱敏**：调用链与依据展示不渲染 `call_id`、`execution_key`、`evidence_id`、令牌、令牌摘要或未知原始状态码。
5. **测试夹具修正与覆盖**：合成夹具中的 `ok` 审计记录补齐与 evidence/sections 一致的 `evidence_id`；AppTest 覆盖点选、rerun 不重复请求、缺 ID/错工具/冲突/悬空/无章节/歧义、超时后成功、永久失败部分结果、拒绝/复用/未知码/旧报告、切换会话/线程不串选中。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `show_report(token, result, scope=None)`。
- 数据流：`show_report` → 状态/缺失依据提示 → `_show_sections` → `show_tool_trace` → `_show_execution_record`。
- 纯展示辅助：
  - `tool_trace_rows(audit, evidence=None, sections=None)`：生成脱敏展示行与采纳状态。
  - `_match_evidence`：按 ok + 工具/来源类型 + 非空 ID + 唯一依据 + 唯一成功关联 + 对应章节判定采纳。
  - `_show_evidence`：统一渲染 sql/api/document 依据；document 仅展示行号与版本，不展示原始执行标识。
  - `_show_sections`：处理缺失标题/正文、未关联依据、悬空引用与重复证据 ID。
  - `_show_execution_record`：缺字段显式显示未知，不伪造耗时或时间轴。
- 选择框 key 由 `sha256(scope|task_id)` 派生，切换线程、会话记录或新报告时自动重置选中项。

## 3. 技术决策

- **单次调用选择方式**：使用 `selectbox` 选择调用序号并联动依据面板，避免为每条调用增加按钮与额外 rerun 状态；AppTest 可直接选择序号验证，且不触发任务请求。由 AI 提议，用户通过任务卡确认退修范围。
- **采纳判定**：把“调用成功”与“报告采纳”拆成独立字段与文案；对未知工具、重复依据、错误来源、悬空引用、缺章节、多次成功关联同一依据分别给出固定中文原因，避免凭 `ok` 断言已写入报告。
- **状态码脱敏**：采用固定白名单映射，未知码统一为“其他状态码”，防止内部或敏感状态码直接进入界面。
- **布局顺序**：业务报告章节优先于工具调用链，状态与异常提示置顶，执行记录置底。
- **兼容性**：不引入新依赖；未改动 API 路由、鉴权、评分、原文读取路径与恢复语义。

## 4. 运行与测试

### 4.1 环境说明

本执行沙盒默认 `uv` 缓存目录不可写，`uv run` 首次同步会因缓存初始化失败；按协作规范设置 `UV_CACHE_DIR=/tmp/uv-cache`，使用本地锁定依赖离线建立 `.venv` 后执行测试。runner 环境可直接执行卡面命令 `uv run pytest -q tests/unit/test_workbench_trace.py`。

### 4.2 专项测试（目标命令）

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_workbench_trace.py`

结果：`13 passed in 1.41s`。

覆盖：采纳匹配与脱敏、缺失字段/未知码、重复/冲突/悬空/歧义依据、点选与 rerun 不重复请求、超时后成功、永久失败部分结果、拒绝/复用/旧报告、线程与会话切换重置选中、权限与 403 回归、空/缺失审计占位。

### 4.3 现有测试回归

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -m 'not live' -q`

- 首次全量：`1 failed, 577 passed, 40 skipped, 5 deselected, 10 subtests passed`；失败项为 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal`（AppTest 15 秒超时，本轮未修改 CourseRAG）。
- 单独重跑该失败项：`1 passed in 0.95s`。
- 随后全量重跑：`578 passed, 40 skipped, 5 deselected, 10 subtests passed in 13.56s`，0 failed。
- 40 个 skip 均因未配置迁移后的测试数据库；未把 skip 计为通过。

### 4.4 未核实项（缺环境）

- **真实浏览器双宽截图：未生成**。本沙盒禁止本地端口绑定（`bind` 报 `PermissionError: [Errno 1] Operation not permitted`），且环境无 Playwright/浏览器依赖；按卡面要求未安装替代组件。
- **Docker/双 job CI/数据库测试：未在本机实跑**。本机无 Docker daemon 与测试数据库；容器构建、迁移后测试与 CI 状态未核实。
- **`uv lock --check`/离线构建**：本轮未改动 `pyproject.toml` 与 `uv.lock`，未重复执行锁定校验。

## 5. 问题与风险

- 真实浏览器桌面/窄屏布局、折叠区体验与截图仍未核实。
- Docker、迁移后 40 个数据库测试与双 job CI 未在本机验证。
- `test_streamlit_login_streaming_citations_and_refusal` 在本轮首次全量中出现一次超时，单独与后续全量通过；原因未定位，未修改该测试。
- 线程模式 rerun 仍会按既有逻辑 `GET` 会话记录列表；不会重复 `POST /agent/tasks` 或 `PUT` 运行记录，但网络请求次数会随 rerun 增加。
- 中文摘要与状态码为固定映射；后续新增工具或错误码需在 `ui.py` 补充，否则落到通用兜底文案。

## 6. 后续接手

1. 先读 `ui.py` 的 `_match_evidence`、`tool_trace_rows`、`show_tool_trace`、`show_report`，再跑专项测试确认匹配与脱敏断言。
2. 在具备本地端口绑定与浏览器环境的机器补双宽脱敏截图；在具备 Docker daemon 与测试数据库的环境重跑双 job CI。
3. 适合用户亲自做的小改动：调整中文摘要措辞；为新增错误码补白名单映射；在可截图环境复核窄屏折行与折叠区。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 本轮退修实现（采纳匹配、点选定位、遗留报告容错、脱敏）、13 项合成 AppTest、全量回归与本文档 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_trace.py`、本文件 |
| 用户已亲自完成 | 确认退修范围、安全红线与模型选择（任务卡） | 任务卡与项目协作规则 |
| 计划用户以后完成 | 复核展示与文案、亲自复现专项测试、在具备环境时补截图与 CI/数据库验证 | 待办 |
