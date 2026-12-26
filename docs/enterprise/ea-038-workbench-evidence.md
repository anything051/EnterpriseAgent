# EA-038F 工作台证据展示退修交接

> 分支：`sol/ea-038f-workbench-evidence`
> 基线：`b94def1`（EA-038 候选；父链 `c412345`）
> 日期：2026-12-27
> 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_evidence.py` 与本文件；未改动产品接口、鉴权、评分、原文检查路径、恢复语义，未新增依赖，未访问真实数据、外部服务或 holdout。
> 贡献归属：AI 按 EA-038F 退修卡完成实现、合成 AppTest 与本地验证；用户确认范围与安全红线，尚未亲自复核或复现。
> 提交：本轮改动由 runner 在密钥扫描后自动提交；当前基线为 `b94def1`。

## 1. 本轮实际实现

1. **文档版本与原文局部容错**：文档依据只显示“有版本定位信息”或“缺少版本定位信息”，不再因 `version_id` 非空显示“已核验”；定位不完整时仍明确提示不可读取。原文读取按钮仅点击后调用既有鉴权 `/agent/sources/...` 接口，403、401、超时和普通错误均在当前引用内脱敏提示，不中断其他章节、调用链、选择框和页面。多引用控件使用独立 key，成功与失败结果不跨引用复用；重绘不会自动重取原文。
2. **双向判定统一**：`evidence_links` 与 `tool_trace_rows` 共用同一匹配结果，章节侧与调用侧对共享证据、重复证据、悬空、错工具、歧义等给出一致原因。共享两个章节时调用侧不再显示“已纳入报告”，也不再提供唯一关联按钮；依据内容仅标为“引用依据（未确认唯一关联）”。摘要、详情、选中面板统一区分：已纳入；失败/拒绝的确定未采纳；缺 ID、缺审计、错工具、歧义等“未能确认采纳”。
3. **焦点同步与状态隔离**：新增 `_sync_evidence_focus`，从不同章节反查调用或手动切换调用时清除旧 `section-focus`；章节“定位对应调用”与调用“定位对应章节”互斥同步。切换运行、线程、身份及程序化新建线程/运行会清理旧 `enterprise_run-*`、`source-*`、`trace-call-*`、`section-focus-*` 状态；交互重绘不重复提交任务、运行记录或原文请求。
4. **业务量与白名单**：证据区保留 SQL/API 白名单，SQL 增加“销售额（元）”，由整数 `revenue_cents` 精确换算（如 `145000 → ¥1,450.00`，`1 → ¥0.01`）；API 增加“可用量”，沿用报告口径由在库减预留（下限 0）计算。缺失或非整数源值标“未知”，不补零；仍不输出原始 SQL、调用/证据/执行键、任意嵌套字段或文档原文内容。
5. **测试覆盖**：锁定文件扩充至 17 项合成 AppTest/纯函数测试，覆盖多引用独立点选、原文成功/403/超时、共享证据整页无矛盾、缺审计、焦点反查与调用切换、运行/线程/身份切换、销售额元换算、可用量及缺值未知、敏感字段脱敏与既有权限回归。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `show_report(token, result, scope=None)`。
- 主链路：`show_report` → `_sync_evidence_focus` → `_show_sections(..., audit=...)` → `show_tool_trace(...)` → `_show_execution_record`。
- 关联判定：`evidence_links(audit, evidence, sections)` 统一产出 `calls` 与 `sections`；`_match_evidence` 同时检查成功状态、工具来源、证据唯一性、章节唯一性和成功调用唯一性。`tool_trace_rows` 直接使用 `evidence_links` 的调用侧原因，保证摘要、详情与按钮一致。
- 证据展示：`_show_evidence` 是 SQL/API/文档的唯一渲染出口；`_add_derived_evidence_fields` 只在白名单结果上补“销售额（元）”和“可用量”。文档原文按钮仍调用既有 `GET /agent/sources/{source_id}/{version_id}/{unit_id}`，请求异常由 `_source_error_message` 转为局部脱敏提示。
- 状态键：`trace-call-{sha256(scope|report_id)[:16]}`、`section-focus-{同哈希}`；原文按钮 key 为 `source-{key_prefix}`，章节、重复记录和单次调用面板分别使用独立前缀。
- 清理链路：`_clear_evidence_state`（运行/单次报告切换）、`_clear_thread_state`（线程切换）、`_clear_state_with_prefixes`（身份切换与程序化新建运行/线程）统一清理 UI 选择状态。

## 3. 技术决策

- **版本文案不冒充核验**：只依据定位字段是否存在显示“有/缺少版本定位信息”；真正的原文读取结果由用户点击后接口返回决定。由 AI 按退修卡实现，范围由任务卡确认。
- **原文异常就地降级**：`request()` 继续复用既有鉴权与错误映射，`_show_evidence` 捕获 `UIError` 并只输出固定中文提示，避免异常中断整页或泄露请求 ID、路径和内部标识。
- **单一关联真相**：调用侧与章节侧都调用 `_match_evidence`；共享章节冲突优先于唯一匹配。对无法确认的调用，摘要/详情/选中面板统一使用“未能确认采纳”，失败/拒绝仍保持确定“未纳入”。
- **焦点双保险**：按钮显式清除旧焦点；渲染前 `_sync_evidence_focus` 再按当前选中调用校验，处理手动下拉切换和状态残留。线程/运行/身份切换通过回调与身份分支清理状态。
- **金额与可用量口径**：金额使用整数除法与两位补零，不经过浮点；可用量沿用现有报告与评测的 `max(on_hand - reserved, 0)` 口径，任一源值缺失或非整数时输出“未知”。
- **白名单而非透传**：未知来源、任意嵌套字段、令牌、摘要、执行键、调用键、证据键和文档内部标识均不进入证据 JSON；文档原文仍需点击后按既有鉴权路径读取。

## 4. 运行与测试

### 4.1 环境

- Python 3.11.15；使用 `UV_CACHE_DIR=/tmp/uv-cache` 离线锁定依赖。
- `uv sync --locked --offline --extra agent` 后，Streamlit 1.67.0 与测试依赖可用；未联网、未安装替代浏览器组件、未读取真实数据。

### 4.2 卡面锁定专项

命令：`UV_CACHE_DIR=/tmp/uv-cache UV_OFFLINE=1 uv run pytest -q tests/unit/test_workbench_evidence.py`

结果：`17 passed in 3.16s`（0 failed / 0 skipped）。

### 4.3 EA-037F 回归专项

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --locked --offline --no-sync pytest -q tests/unit/test_workbench_trace.py`

结果：`13 passed in 1.84s`。

### 4.4 全量非 live 回归

命令：`UV_CACHE_DIR=/tmp/uv-cache uv run --locked --offline --no-sync pytest -m 'not live' -q`

结果：`595 passed, 40 skipped, 5 deselected, 10 subtests passed in 16.82s`（0 failed）。

- 首次全量运行出现 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` 的既有 AppTest 15 秒偶发超时；单独复跑该用例 `1 passed in 0.90s`，随后全量重跑通过。该用例与本轮 EA-038F 改动无直接关系。
- 40 个 skip 均为未配置迁移后的测试数据库；未将 skip 计为通过。

### 4.5 锁文件、构建与配置检查

- `UV_CACHE_DIR=/tmp/uv-cache uv lock --check --offline`：退出码 0。
- `UV_CACHE_DIR=/tmp/uv-cache uv build --wheel --offline`：`Successfully built dist/enterprise_rag-1.0.0-py3-none-any.whl`（构建产物已清理，未入库）。
- `RAG_DB_OWNER_PASSWORD=ci-placeholder RAG_DB_APP_PASSWORD=ci-placeholder docker compose config --quiet`：退出码 0（仅配置解析，未启动服务）。

### 4.6 未验证项（缺环境）

- **Docker / 双 job CI 全实跑：未完成**。`docker info` 退出码 1（连接 Docker daemon 权限被拒），因此无法启动数据库、运行 40 项数据库测试或执行 `release-containers` job；远端 CI 结果未核实。
- **桌面与窄屏脱敏截图：未生成**。本地端口绑定返回 `PermissionError: [Errno 1] Operation not permitted`，且环境中无 Playwright/Selenium/pyppeteer 或可用 Chromium 自动化依赖；按卡面要求未安装替代组件，也未绕过。
- **真实浏览器布局、滚动定位与折叠体验：未核实**；本轮仅用 Streamlit AppTest 合成替身验证组件树、文案和交互。

## 5. 问题与风险

- 双 job CI、迁移后数据库测试和 release-container 认证仍需在具备 Docker 权限与测试数据库的环境补跑；当前只能报告本地非 live 回归结果。
- 真实浏览器截图与布局体验仍需在有端口绑定和浏览器自动化能力的环境复核。
- 原文读取结果按点击瞬时展示，下一次重绘不会保留，也不会自动重取；这是为了避免跨引用串用和重复业务请求，后续若产品需要持久化需单独设计状态键。
- `test_streamlit_login_streaming_citations_and_refusal` 的 AppTest 偶发超时仍存在，本轮未修改该无关测试。
- 可用量采用现有报告/评测的 `max(on_hand - reserved, 0)` 口径；若后续业务要求允许负可用量，需要同步调整报告、评测和证据区三处口径。
- 业务字段白名单为静态表，后续新增证据字段或工具时需同步更新白名单与派生字段，否则会被安全忽略。

## 6. 后续接手

1. 先读 `ui.py` 的 `evidence_links`、`_match_evidence`、`tool_trace_rows`、`_show_evidence`、`_sync_evidence_focus` 与 `show_report`，再运行 `tests/unit/test_workbench_evidence.py` 核对共享证据、原文错误和状态切换断言。
2. 在具备 Docker daemon 与测试数据库的环境执行 CI `test` job（含迁移后 40 项数据库测试）及 `release-containers` job；在具备端口绑定和浏览器自动化的环境补桌面/窄屏截图。
3. 适合用户亲自做的小改动：调整中文“未能确认采纳”文案；为新增业务字段补白名单与派生规则；在浏览器环境复核“定位对应章节/调用”后的滚动与折叠体验。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 三点退修实现、17 项锁定合成 AppTest/纯函数测试、EA-037 回归、全量非 live 回归、本地构建/配置检查、本文档 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_evidence.py`、本文件 |
| 用户已亲自完成 | 确认 EA-038F 退修范围、安全红线、断网合成约束与模型选择（任务卡） | 任务卡与项目协作规则 |
| 计划用户以后完成 | 复核退修文案与白名单、亲自复现专项测试、在具备环境时补 Docker/双 job CI/数据库/截图验证 | 待办 |
