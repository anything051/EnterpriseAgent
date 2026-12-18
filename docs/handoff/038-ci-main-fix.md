# 038 修复 main CI（RAG checks）交接记录

日期：2026-12-18。任务分支：`sol/ci-main-fix`（基于 `main` 67c8104）。未合并 `main`、未推送；提交由 runner 负责。

## 1. 本阶段实际实现

- 修复 EnterpriseAgent 自有 `SQLiteMemoryStore` 的关闭注册：不再调用 FastAPI 0.165.0 已移除的 `app.add_event_handler("shutdown", ...)`，改为通过 `create_app(..., shutdown_hooks=...)` 在应用 lifespan 的 `finally` 中执行关闭回调。
- 修复只读 release 容器无法创建默认记忆库的问题：在 `compose.release.yaml` 的 `enterprise-api` 环境变量中显式设置 `ENTERPRISE_MEMORY_DB_PATH=/tmp/enterprise-memory/${ENTERPRISE_APP_ID:-enterprise-agent-v05}.sqlite3`，复用现有 `/tmp` tmpfs。
- 新增 2 项单元回归测试：`test_owned_memory_store_closes_on_shutdown` 验证自有记忆库在 lifespan 关闭时被关闭；`test_memory_db_path_env_is_respected` 验证 `ENTERPRISE_MEMORY_DB_PATH` 生效。
- 未修改 `.github/workflows/ci.yml`。

## 2. 入口和调用链

- 应用创建：`enterprise_rag.api.main.create_app` → `register` → `create_enterprise_app` 内的 `register(app, rag)` → 创建 `SQLiteMemoryStore` → 追加 `shutdown_hooks`。
- 生命周期：FastAPI lifespan `finally` → `reranker.close()`（如存在）→ 依次执行 `shutdown_hooks` → `owned_memory_store.close()`。
- Release 启动：`compose.release.yaml` 的 `enterprise-api` → `uvicorn enterprise_rag.apps.enterprise_agent.api:create_enterprise_app --factory` → 读取 `ENTERPRISE_MEMORY_DB_PATH` → 在 `/tmp/enterprise-memory/` 建库。

## 3. 技术决策

- **采用 lifespan 钩子**：项目 `create_app` 已使用 `lifespan`，新增可选 `shutdown_hooks` 列表比依赖 Starlette 旧事件 API 更稳定，也不改变现有调用方。
- **采用 release compose 显式配置记忆库路径**：默认 `runs/enterprise-memory/<app_id>.sqlite3` 面向本地开发；release 容器 `read_only: true`，必须显式指向可写的 `/tmp` tmpfs。未改动代码默认路径，避免影响本地文档与开发行为。
- **局限**：release 容器中的记忆库位于 tmpfs，容器重启后丢失；若需要持久化，应另加可写 volume 并处理非 root 用户权限。该取舍由 AI 按本次 CI 修复范围决定，待审查方确认。

## 4. 运行与测试

环境：工作目录 `wt-038-ci-main-fix`，uv 0.11.10，Python 3.11.15，`UV_CACHE_DIR=/tmp/uv-cache`。本机 Docker daemon 不可用（`/Users/anything/.docker/run/docker.sock` 不存在，Docker.app 无可执行文件），因此未在本地启动 Postgres/release 容器。

实际执行：

```text
$ UV_PROJECT_ENVIRONMENT=/tmp/venv-check-038-<pid> UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
121 passed, 33 skipped, 3 warnings, 10 subtests passed in 5.16s

$ UV_CACHE_DIR=/tmp/uv-cache uv run --locked --extra course --extra agent pytest -m 'not live' -q
123 passed, 40 skipped, 5 deselected, 10 subtests passed in 1.06s

$ UV_CACHE_DIR=/tmp/uv-cache uv lock --check
Resolved 100 packages in 4ms  (通过)

$ UV_CACHE_DIR=/tmp/uv-cache uv build --wheel
Successfully built dist/enterprise_rag-1.0.0-py3-none-any.whl

$ python3 tools/release/check_config.py --env-file /tmp/enterprise-release.env
Release credentials and loopback port bindings checked

$ docker compose --env-file /tmp/enterprise-release.env -f compose.release.yaml -p ci-release config --quiet
(通过；解析后的 ENTERPRISE_MEMORY_DB_PATH=/tmp/enterprise-memory/enterprise-agent-v05.sqlite3)
```

CI 失败证据（GitHub Actions run 50304357941，通过 `gh run view --log-failed` 获取）：

- `test` job：3 failed, 158 passed, 5 deselected；失败均为 `AttributeError: 'FastAPI' object has no attribute 'add_event_handler'`，位置 `src/enterprise_rag/apps/enterprise_agent/api.py:145`。本地无数据库时这些用例被跳过，故此前未暴露。
- `release-containers` job：`ci-release-enterprise-api-1 exited (1)`，`dependency failed to start: container ci-release-enterprise-api-1 exited (1)`；`course-api` 健康。

未核实：带真实 Postgres/pgvector 的 3 项集成测试与 release 容器实际启动，因本机 Docker daemon 不可用未在本地实跑；需由 runner/CI 复跑确认。

## 5. 问题与风险

- 失败根因是新合并的 033-tiered-memory（commit 0d0e766）引入：`app.add_event_handler` 在 FastAPI 0.165.0 已不存在；同时默认记忆库路径在 release 只读根文件系统下不可写。
- 036-observability-loadtest 的默认 trace 目录 `runs/traces` 在只读容器同样不可写，但 `RAGService.ask` 已捕获 `OSError` 并仅记录告警，不影响启动或问答结果，本次未改。
- release 记忆库当前落在 tmpfs，非持久化；若后续需要跨重启保留记忆，应新增 volume 并验证 `USER 10001` 写权限。
- 未涉及密钥、外部服务调用或破坏性操作。

## 6. 后续接手

1. 阅读 `src/enterprise_rag/api/main.py` 的 `lifespan` 与 `src/enterprise_rag/apps/enterprise_agent/api.py` 的 `shutdown_hooks` 注册。
2. 在可用 Docker 环境复跑 `.github/workflows/ci.yml` 的 `test` 与 `release-containers` 两个 job。
3. 若需要 release 记忆持久化，设计可写 volume 并在容器内验证非 root 用户权限。

## 7. 个人贡献账本

- **AI 已完成**：失败根因定位、lifespan 关闭钩子修复、release compose 记忆路径配置、回归测试、文档与本地验证。
- **用户已亲自完成**：本阶段无；用户仅通过任务卡给出范围与约束。
- **计划用户以后完成**：审查本次修复取舍（特别是 release 记忆库临时目录方案），并决定是否需要持久化 volume。
