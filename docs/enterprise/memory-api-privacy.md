# EA-022 记忆 API 日志脱敏与授权隔离核查

> 分支：`sol/ea-022-memory-api-privacy`
> 基准：`de19f45d`（完整提交值见最终回执；认领时工作树 `HEAD` 与任务卡一致）
> 日期：2026-12-26
> 卡面模型：`deepseek-v4.1-flash`（`effort: ultra`；本轮测试未调用任何模型服务）
> 范围：仅新增 `tests/unit/test_memory_api_privacy.py` 与本说明；未改产品代码、配置、依赖或 `uv.lock`
> 贡献归属：测试、运行记录与本文由 AI 按任务卡完成；用户仅确认任务范围与红线，尚未亲自复核

## 1. 结论摘要

在断网 `TestClient`、临时 SQLite 和合成标记条件下，企业记忆 API 的请求关联、日志脱敏和 owner 隔离核查通过：

- 每个响应都带有 `X-Request-ID` 和同值的 `X-Trace-ID`；错误响应体中的 `request_id` 与响应头一致。
- 应用 logger `enterprise_rag.api.main` 每个请求产生一条 INFO 关联日志，包含 `request_id`、方法、路由模板、状态码和耗时；动态 ID 请求记录的是路由模板而不是实际路径 ID。
- 应用日志消息、日志参数、错误响应体与响应头均未出现合成凭据、查询、正文、事实、实际记忆 ID、线程标记或运行标记。
- 授权成功响应的业务字段会返回查询、正文、事实、来源、线程、运行和动态 ID；这些是正常业务返回，不作为日志或错误响应泄露。
- 另一有效凭据读取和删除他人记忆均返回 `404 not_found`，原记录保持不变；合法删除后使用同一线程与运行重放写入返回 `409 memory_source_deleted`。

上述结论仅覆盖应用层 `TestClient` 实测和发行配置静态阅读；代理层日志、真实服务部署和生产日志采集未验证。

## 2. 实测契约矩阵

测试入口：`tests/unit/test_memory_api_privacy.py::test_memory_api_privacy_matrix_and_log_correlation`。
测试使用现有 `create_enterprise_app` 入口、临时 SQLite 文件和合成标记，不连接真实服务、模型或数据库。

| 场景 | 请求 | 实测状态 | `error.code` | 关键契约与脱敏观察 |
| --- | --- | --- | --- | --- |
| 合法写入 | `POST /agent/memories/sessions` | 201 | 无 | 返回 `episodic`、`semantic`、`superseded`；业务字段含动态 ID、线程、运行、来源与正文/事实；日志与响应头不含这些标记 |
| 同权限另一 owner 列表 | `GET /agent/memories`（另一有效凭据） | 200 | 无 | 返回空列表，证明该有效凭据可访问同一组记忆路由且看不到对方数据 |
| 带查询的上下文 | `GET /agent/memories/context?query=...` | 200 | 无 | 返回 `query`、`items`、`rendered` 和匹配事实；查询与业务内容仅出现在授权正文中 |
| 动态 ID 读取 | `GET /agent/memories/{memory_id}` | 200 | 无 | 返回完整 `MemoryItem`；应用日志只记录路由模板 `/agent/memories/{memory_id}` |
| 另一 owner 跨读 | `GET /agent/memories/{memory_id}`（另一有效凭据） | 404 | `not_found` | 统一错误体 `error.code`、`error.message`、`request_id`；不泄露记忆是否存在 |
| 另一 owner 跨删 | `DELETE /agent/memories/{memory_id}`（另一有效凭据） | 404 | `not_found` | 统一错误体；未删除原记录 |
| 原记录复核 | `GET /agent/memories/{memory_id}`（原 owner） | 200 | 无 | 返回内容与跨读/跨删前完全一致 |
| 缺失凭据 | `GET /agent/memories` | 401 | `unauthorized` | `WWW-Authenticate: Bearer`；统一错误体；日志不记录凭据 |
| 错误凭据 | `GET /agent/memories`（合成无效凭据） | 401 | `unauthorized` | 与缺失凭据相同；响应体不反射无效凭据 |
| 字段校验失败 | `POST /agent/memories/sessions`（非法字段与合成正文/事实） | 422 | `invalid_request` | 统一错误体；不反射请求正文、事实、查询或线程/运行标记 |
| 合法删除 | `DELETE /agent/memories/{memory_id}`（原 owner） | 204 | 无 | 空响应体；保留安全响应头、请求 ID 与关联日志 |
| 删除后读取 | `GET /agent/memories/{memory_id}`（原 owner） | 404 | `not_found` | 统一错误体；确认记录已删除 |
| 删除后重放 | `POST /agent/memories/sessions`（同一线程与运行） | 409 | `memory_source_deleted` | 统一错误体提示使用新的运行 ID；不反射原正文或事实 |

所有响应均实测包含：

- `Cache-Control: private, no-store`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: no-referrer`
- `X-Request-ID` 与同值 `X-Trace-ID`

## 3. 请求关联、日志与脱敏核查

### 3.1 正向日志捕获与关联

测试先证明日志通道有正向记录，再断言无敏感标记，避免空捕获导致假通过：

1. 每个请求清空 `caplog` 后执行。
2. 断言 `enterprise_rag.api.main` 恰好产生一条 INFO 记录。
3. 断言日志格式、`record.msg`、`record.args` 和格式化后的消息包含本次响应的请求 ID、方法、路由模板和状态码。
4. 断言 `record.args[0]` 等于响应头 `X-Request-ID`，且错误响应体中的 `request_id` 与响应头一致。
5. 完成正向捕获后，再检查日志消息、日志参数、响应头和错误响应体不含合成敏感标记。

动态 ID 路由的日志路由模板为 `/agent/memories/{memory_id}`；测试断言实际记忆 ID 不出现在日志、响应头或错误响应体中。

### 3.2 脱敏断言覆盖的合成标记类别

测试只使用短合成值，覆盖以下类别，不在本文或回执中复制具体合成凭据原值：

- 分析角色有效 bearer 凭据
- 查看角色有效 bearer 凭据
- 合成无效 bearer 凭据
- 合成查询标记
- 合成消息正文标记
- 合成事实内容标记
- 合成线程标记
- 合成运行标记
- 写入后动态生成的记忆 ID（包括情景记忆 ID 和语义记忆 ID）

对每个请求检查的载体包括：应用日志 `record.msg`、`repr(record.args)`、`record.getMessage()`、全部响应头，以及所有错误响应体。授权成功响应体不按错误响应处理，而是单独核对业务字段。

### 3.3 授权成功响应的业务字段

以下字段属于授权成功响应契约，测试明确断言其存在，不作为泄露：

- 写入 201：`episodic`、`semantic`、`superseded`；记忆项中的 `memory_id`、`tier`、`content`、`source`、`source_session`、`thread_id`、`run_id`、时间字段、`confidence`、`fact_key`、`kind`、`active` 等。
- 上下文 200：`query`、`items`、`rendered`。
- 读取 200：完整 `MemoryItem` 字段。
- 删除 204：空响应体。

错误响应只允许统一结构 `error.code`、`error.message` 和顶层 `request_id`；401 另带 `WWW-Authenticate: Bearer`。

## 4. 静态推断：发行配置

以下结论来自对仓内发行配置的静态阅读，不是容器或真实服务实测：

- `compose.release.yaml` 的 `enterprise-api` 启动命令包含 `--no-access-log`、`--no-proxy-headers` 和 `--log-config tools/release/uvicorn.json`。
- `tools/release/uvicorn.json` 将 `enterprise_rag` logger 设为 INFO 并输出到 stderr，将 `uvicorn.access` 设为 WARNING。
- `Dockerfile` 的默认运行命令同样包含 `--no-access-log` 和 `--no-proxy-headers`。

因此，发行配置静态上关闭了 uvicorn 访问日志并禁用代理头信任，应用层关联日志使用路由模板而非原始 URL。该静态结论不能证明上游代理、容器运行时或生产日志采集不会记录请求 URL、查询或请求体。

### 4.1 “同权限另一 owner”的静态口径

`create_enterprise_app` 的记忆路由统一依赖 `operator`，不在路由内再按 `analyst`/`viewer` 角色区分记忆读写删权限；两种有效 bearer 凭据都会映射到各自的 owner。当前公开入口只配置一个分析角色凭据和一个查看角色凭据，无法通过该入口直接创建两个角色标签相同的 owner。

本测试使用这两种有效凭据：另一有效凭据访问自己的记忆列表返回 200，跨 owner 读取/删除返回 404，原记录保持不变。该口径是当前入口下的可执行核查，不等同于“同一角色标签下多账号”的独立验证。

## 5. 运行与测试记录

### 5.1 环境

- 工作区：`wt-EA-022-memory-api-privacy`，分支 `sol/ea-022-memory-api-privacy`。
- 工具链：`uv 0.11.10`，项目 `.venv` 使用 `CPython 3.11.15`。
- 断网：未访问网络，未调用真实模型或外部服务。
- 依赖自检：首次直接创建 `.venv` 时，构建依赖因断网无法取得；随后使用 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline` 从本地缓存完成环境同步（安装 68 个包）。未修改 `pyproject.toml` 或 `uv.lock`。

### 5.2 测试结果

| 测试 | 命令（均设置 `UV_CACHE_DIR=/tmp/uv-cache`） | 结果 | 退出码 | 说明 |
| --- | --- | --- | --- | --- |
| 卡面专项 | `uv run pytest -q tests/unit/test_memory_api_privacy.py` | 1 passed | 0 | 耗时 0.09s |
| 观测回归 | `uv run pytest -q tests/unit/test_observability.py` | 5 passed | 0 | 无跳过 |
| 发行安全回归 | `uv run pytest -q tests/unit/test_release_security.py` | 3 passed | 0 | 无跳过 |
| 分级记忆回归 | `uv run pytest -q tests/unit/test_tiered_memory.py` | 13 passed, 2 skipped | 0 | 2 项因缺少 `langgraph.graph` 跳过 |
| 删除重放回归 | `uv run pytest -q tests/unit/test_memory_delete_replay.py` | 14 passed, 3 skipped | 0 | 3 项因缺少 `langgraph.graph` 跳过 |
| 锁定基础组合 | `uv run --offline --locked pytest -q tests/unit/test_memory_api_privacy.py tests/unit/test_observability.py tests/unit/test_release_security.py tests/unit/test_tiered_memory.py tests/unit/test_memory_delete_replay.py` | 36 passed, 5 skipped | 0 | 未装 extra；5 项均因缺少 `langgraph.graph` 跳过 |
| 锁定 extra 组合 | `uv run --offline --locked --extra course --extra agent pytest -q <同上五文件>` | 未进入 pytest | 1 | 本地缓存缺少 `pyarrow==26.0.1`（`streamlit` 依赖），断网未安装；CI 同版 extra 组合未在本地核实 |

## 6. 实测、静态推断与未验证边界

### 6.1 实测覆盖

- `TestClient` 下的企业记忆写入、查询上下文、动态 ID 读取、跨 owner 读删拒绝、无效凭据、字段校验失败、合法删除、删除后读取和删除后重放。
- 应用 logger `enterprise_rag.api.main` 的正向日志捕获、请求 ID 关联、路由模板、状态码和日志参数。
- 应用日志、响应头和错误响应体的合成标记脱敏断言。
- 授权成功响应业务字段的单独核对。
- 临时 SQLite 文件上的 owner 隔离与删除标记行为。

### 6.2 静态推断

- 企业记忆路由的 owner 解析与记忆权限入口。
- `compose.release.yaml`、`Dockerfile` 和 `tools/release/uvicorn.json` 中的 uvicorn 访问日志、代理头和 logger 配置。

### 6.3 未验证

- 反向代理、网关、负载均衡器及其访问日志。
- 真实 uvicorn 进程、容器化发行栈、真实服务部署和健康检查。
- 生产日志采集、转发、留存、轮转、访问控制和集中审计。
- 真实模型、真实数据库、外部服务、真实业务数据、个人数据或锁定 holdout。
- 代理层是否记录完整 URL、查询参数、请求体或上游错误。
- 当前公开入口无法构造的两个同角色标签 owner；本轮以两种有效凭据的跨 owner 隔离替代验证。
- 本地锁定 `course` 与 `agent` extra 组合；缺少 `pyarrow==26.0.1` 缓存，需在同版 CI 环境复核。

`TestClient` 不会启动 uvicorn 访问日志；测试客户端自身的日志也不等同于应用 logger。本文不声称验证代理或真实服务。

## 7. 改动范围与提交前自查

- 新增：`tests/unit/test_memory_api_privacy.py`
- 新增：`docs/enterprise/memory-api-privacy.md`
- 未改：`src/`、`pyproject.toml`、`uv.lock`、部署配置、真实数据或既有测试。
- 提交前对完整 diff 运行等价敏感模式自查，结论为 0 命中；扫描命令未写入 diff。

## 8. 个人贡献账本

- **AI 已完成**：编写隐私矩阵测试、运行卡面与回归测试、记录实测输出、编写本文并做提交前自查；证据为本文件与 `tests/unit/test_memory_api_privacy.py`。
- **用户已亲自完成**：确认本卡范围、断网限制、仅两文件范围与禁止复制合成凭据等红线；尚未亲自运行测试或复核实现。
- **计划用户以后完成**：复核测试矩阵与文档边界，按第 5 节命令复跑，并在同版 CI 环境核对 `course` 与 `agent` extra 组合。
