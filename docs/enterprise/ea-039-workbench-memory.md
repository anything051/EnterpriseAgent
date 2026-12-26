# EA-039 工作台只读记忆展示交接

> 分支：`sol/ea-039-workbench-memory`
> 基线：`900fce0`（EA-038F；父链 `b94def1` ← `c412345`）
> 日期：2026-12-27
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、新增 `tests/unit/test_workbench_memory.py` 与本文件；未改动记忆写入、删除重放防护、共享复用语义、接口、鉴权、评分、原文检查与恢复语义，未新增依赖，未访问真实数据、外部服务或 holdout。
> 贡献归属：AI 按 EA-039 任务卡完成实现、合成 AppTest 与本地验证；用户确认任务范围与安全红线，尚未亲自复核或复现。
> 候选提交：本轮工作区改动由 runner 密钥扫描后自动提交；当前父提交为 `900fce0`（完整提交值见最终回执）。

## 1. 本轮实际实现

1. **主视图只读记忆区**：在既有业务工作台主视图底部新增“记忆（只读）”区，调用既有 `GET /agent/memories`，不新增写入或删除按钮，不调用任何记忆写入、删除或恢复接口。
2. **三层展示与按需展开**：按 `working` / `episodic` / `semantic` 顺序展示“工作记忆 / 情景记忆 / 语义记忆”；每条显示内容、状态、来源、归属范围、有效期与失效原因，时间、类型、置信度等细节放入“记忆详情”折叠区。
3. **显式白名单**：只读取 `tier`、`content`、`active`、`valid_until`、`invalidation_reason`、`kind`、`confidence`、`occurred_at`、`created_at` 及用于比较的 `thread_id`；不展示令牌、身份摘要、owner 摘要、执行键、记忆/线程/运行/来源标识、fact key、内容哈希、未知字段或原始状态码。未知字段不透传，缺失或非法字段明确显示“未知”/“状态未知”/“原因未知”。
4. **有效期与过期口径**：请求携带 `include_inactive=true`，保留被替代或已过期历史行用于只读审计；`valid_until` 解析为 UTC 展示，按当前时间判定“有效/已过期”，并结合 `active` 与 `invalidation_reason` 展示“已失效（被新事实替代）”“已失效（已有更新事实，本行保留）”“已失效”等中文状态。
5. **缓存与状态隔离**：记忆响应按“当前身份 + 当前线程”缓存在 `st.session_state`，普通 rerun 不重复请求；切换线程、切换身份、新建线程/运行或恢复任务时清理缓存并重新读取；响应异常按当前区块局部降级，不中断报告、任务表单或其他交互。
6. **测试覆盖**：新增 6 项合成测试（纯函数 + Streamlit AppTest），覆盖三层展示、白名单脱敏、过期/缺失/未知字段、线程切换、身份切换、rerun 不重复请求、只读无写删请求、403/404/500/连接异常与既有鉴权回归。

未完成/待验证：真实浏览器桌面与窄屏截图、Docker 双 job CI 全实跑（缺环境，见第 4.6 节）。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main()`，在任务表单与报告区之后调用 `show_memory(token, identity, thread if threaded else None)`。
- 请求链路：`show_memory` → `_load_memory` → 既有 `request(token, "GET", "/agent/memories", params=...)`；参数为 `include_inactive=true`，有当前线程时附加 `thread_id`。
- 展示链路：`memory_sections(payload, current_thread=..., now=...)` → `_memory_row` → `_memory_source` / `_memory_scope` / `_memory_status` / `_memory_reason` / `_format_datetime` 等纯展示辅助；页面只渲染白名单后的行字典。
- 缓存键：`st.session_state["enterprise_memory"]`，同时保存 `identity`、`thread`、`loaded`、`payload` 或 `error`；身份或线程不匹配时重新请求。
- 清理链路：`_clear_memory_state()` 在身份切换、线程切换（`_clear_thread_state`）、新建/恢复运行和重新生成任务后调用；`_clear_thread_state` 同时清理既有证据选择状态。
- 异常链路：`_memory_error_message` 将 401/403/404/连接失败/其他错误转为局部中文提示；404 显示“记忆功能未启用或不可用”，其他错误使用 `st.warning`，不写入 `app.error`，不阻塞主页面。

## 3. 技术决策

- **只读且保留历史**：使用既有 `include_inactive=true` 口径展示过期/被替代语义记忆，避免静默隐藏历史；不新增写/删入口。由 AI 按任务卡“按既有口径展示有效期/过期状态”决定，范围由任务卡确认。
- **来源与归属用派生标签**：记忆接口的 `source` 和 `source_session` 含原始线程/运行/记忆标识，直接展示会违反“原始标识不展示”；因此只显示来源类型（当前会话最近任务/会话结束摘要/抽取的事实或偏好）和归属范围（当前会话/本人历史会话/仅当前身份可见），不输出原始标识。
- **状态码中文化**：`kind`、`active`、`invalidation_reason` 全部映射为中文；未知值统一显示“未知类型/原因未知/状态未知”，不反射原始状态码。
- **缓存与刷新边界**：普通交互 rerun 直接复用缓存，避免重复请求；只有身份、线程或任务生命周期变化时失效缓存，保证切换不串状态且新任务后能读到新记忆。
- **异常局部降级**：记忆读取失败不影响既有报告、证据与工具调用链展示；错误信息不包含令牌或原始响应内容。

## 4. 运行与测试

### 4.1 环境

- Python 3.11.15（项目 `.venv`），`uv 0.11.10`，断网离线缓存 `UV_CACHE_DIR=/tmp/uv-cache`。
- 使用 `UV_OFFLINE=1` 与锁文件依赖；未联网安装、未改 `uv.lock`、未新增依赖。

### 4.2 卡面锁定专项

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run --locked --offline \
  --extra course --extra agent pytest -q tests/unit/test_workbench_memory.py
```

结果：**6 passed**（0 failed / 0 skipped，最近一次 1.32s），退出码 0。

### 4.3 工作台回归

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run --no-sync pytest -q \
  tests/unit/test_workbench_memory.py \
  tests/unit/test_workbench_evidence.py \
  tests/unit/test_workbench_trace.py
```

结果：**36 passed**（0 failed / 0 skipped），退出码 0。

### 4.4 全量非 live 回归

命令：

```bash
UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run --locked --offline \
  --extra course --extra agent pytest -m 'not live' -q
```

结果：**601 passed, 40 skipped, 5 deselected, 10 subtests passed**（多次复跑一致，最近一次 18.93s），退出码 0，0 failed。40 个 skip 均为未配置迁移后测试数据库的数据库用例；未将 skip 计为通过。

补充记录：在未启用 `agent` extra 的一次较早全量运行中，结果为 550 passed、76 skipped、1 failed；失败项是既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 超时，单独复跑该用例为 **1 passed in 0.90s**。该现象与 EA-038F 交接记录一致；锁定 extra 的全量运行已全部通过。

### 4.5 锁文件、构建与配置检查

- `UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv lock --check --offline`：退出码 0。
- `UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv build --wheel --offline`：`Successfully built dist/enterprise_rag-1.0.0-py3-none-any.whl`（构建产物已清理，未入库）。
- `RAG_DB_OWNER_PASSWORD=ci-placeholder RAG_DB_APP_PASSWORD=ci-placeholder docker compose config --quiet`：退出码 0（仅配置解析，未启动服务）。

### 4.6 未验证项（缺环境）

- **Docker / 同版锁定双 job CI 全实跑：未完成**。`docker info` 退出码 1（Docker daemon 不可用），因此无法在本地执行 `.github/workflows/ci.yml` 的 `test` 与 `release-containers` job；远端 CI 结果未核实。
- **桌面与窄屏脱敏截图：未生成**。沙盒内本地端口绑定返回 `PermissionError: [Errno 1] Operation not permitted`，无法启动真实 Streamlit 服务；环境虽有 Playwright CLI，但按卡面要求未安装替代组件、未绕过沙盒。真实浏览器布局与折叠体验未核实，本轮以 Streamlit AppTest 组件树交互实测为准。

## 5. 问题与风险

- Docker 双 job CI、迁移后数据库测试和 release-containers 仍需在具备 Docker daemon 的环境补跑；当前只能报告本地锁定 extra 非 live 结果。
- 真实浏览器桌面/窄屏截图与布局体验仍需在允许本地端口绑定的环境复核。
- 记忆内容本身来自当前身份可读的 API 返回；展示区已做字段白名单与标识脱敏，但记忆正文若由用户写入敏感内容，仍会按产品语义展示给同一身份。
- 记忆列表当前最多展示 API 默认返回的 50 条（`limit` 未显式传递）；如产品需要分页或筛选，应另行设计只读交互，避免影响“rerun 不重复请求”的缓存边界。
- 既有 `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 偶发超时仍存在；本轮未修改该无关测试。

## 6. 后续接手

1. 先读 `ui.py` 的 `memory_sections`、`_memory_row`、`_memory_source`、`_memory_scope`、`_memory_status`、`_load_memory`、`show_memory` 与 `main()` 中的清理链路，再运行 `tests/unit/test_workbench_memory.py` 核对白名单、过期状态和切换隔离。
2. 在具备 Docker daemon 的环境执行 CI `test` 与 `release-containers` job；在允许本地端口绑定的环境补桌面/窄屏脱敏截图。
3. 适合用户亲自做的小改动：调整中文状态/来源文案；在只读前提下增加按层级筛选；在真实浏览器环境复核折叠区与窄屏换行体验。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 只读记忆展示实现、白名单与状态映射、缓存/切换隔离、6 项合成测试、锁定 extra 与全量非 live 回归、构建/配置检查、本文档 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`、本文件 |
| 用户已亲自完成 | 确认 EA-039 任务范围、安全红线、断网合成约束与模型选择（任务卡） | 任务卡与项目协作规则 |
| 计划用户以后完成 | 复核记忆展示文案与白名单、亲自复现专项测试、在具备环境时补 Docker/双 job CI/真实浏览器截图 | 待办 |
