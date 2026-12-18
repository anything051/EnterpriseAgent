# 043 真实 Docker 冒烟补测

日期：2026-12-19（Asia/Shanghai）  
任务分支：`sol/frontend-rbac-docker`  
基线提交：`7a7021e`（与 `origin/sol/frontend-rbac-docker` 对齐）

## 本阶段实际实现

- 在 Docker Desktop daemon 可用的 macOS ARM64 环境中，真实构建并启动 `compose.release.yaml` 的 `course-db`、`course-api`、`course-ui`。
- 运行 `scripts/smoke_frontend_rbac_docker.sh`，通过前端健康、账号登录、错误密码拒绝、member/admin 课程隔离、会话隔离、SSE 拒答流和消息持久化检查。
- 按卡面命令运行 `uv run pytest -q`，通过 101 项，跳过 33 项，10 个 subtests 通过。
- 本阶段只新增本报告；未推送，未合并 `main`。任务卡要求将 `origin/main` 合入任务分支，但用户红线明确禁止合并 main，因此未执行该操作；当前基线与 `origin/main` 的差异仍待用户审查。

## 入口和调用链

冒烟入口为 `scripts/smoke_frontend_rbac_docker.sh`。脚本先执行 Compose 配置校验，再执行：

`course-db`（初始化核心迁移与 `007_user_sessions.sql`）→ `course-api`（FastAPI `/healthz`、`/readyz`、`/auth/login`、课程/会话路由与 SSE）→ `course-ui`（Streamlit `/_stcore/health`）。

脚本中的 Python 客户端以两个临时账号登录，创建各自课程和 member 会话，验证跨用户请求返回 404、member 访问 `/evaluations` 返回 403，然后调用 `/sessions/{id}/questions/stream`，检查 `status`、`delta`、`refusal`、`answer`、`done` 事件及会话消息持久化。

## 运行与测试证据

临时凭据写入权限为 0600 的 `/tmp/043-release-smoke.env`，只用于本次运行，未写入仓库；密码和密钥不记录在本报告。Compose 项目名为 `enterprise-rag-043-smoke`，宿主端口为 API `18043`、UI `18543`。为避开宿主 Buildx 状态目录权限问题，使用 `BUILDX_CONFIG=/tmp/043-buildx`；Compose CLI 使用 `/tmp/043-bin/docker` 包装器转发到已安装的 Compose v5.6.1。

1. 发布配置预检：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run --locked python tools/release/check_config.py --env-file /tmp/043-release-smoke.env
   Release credentials and loopback port bindings checked
   ```

2. Compose 配置：

   ```text
   ENV_FILE=/tmp/043-release-smoke.env COMPOSE_PROJECT_NAME=enterprise-rag-043-smoke sh scripts/smoke_frontend_rbac_docker.sh --config-only
   [PASS] docker compose config
   ```

3. 真实镜像构建：

   ```text
   BUILDX_CONFIG=/tmp/043-buildx docker compose --env-file /tmp/043-release-smoke.env -f compose.release.yaml -p enterprise-rag-043-smoke build course-api
   Image enterprise-rag-release:1.0.0 Built
   ```

   构建使用 Dockerfile 锁定的 Python 基础镜像和 `uv.lock`；首次 BuildKit 依赖安装阶段日志为 `#12 DONE 429.0s`，完整构建成功。最终镜像检查结果：

   ```text
   image id: sha256:62dbb3bdce0c82c30c580f6f47582dddbc9e78ba209d3ac4fb78354aeabceb2c
   virtual size: 1,079,070,693 bytes（约 1.00 GiB；Docker CLI 显示约 1.08 GB）
   ```

4. 完整 Docker 冒烟：

   ```text
   [PASS] docker compose config
   [PASS] course-db, course-api and course-ui are healthy
   [PASS] API healthz, readyz and Streamlit health
   [PASS] password login and wrong-password rejection
   [PASS] member/admin RBAC and course/session isolation
   [PASS] SSE stream and refusal state: events=6 deltas=2
   SMOKE PASS: frontend, RBAC, session isolation and streaming checks passed
   real 28.91
   user 0.31
   sys 0.31
   ```

   该计时包含缓存构建、容器启动等待和全部 HTTP 冒烟请求。

5. 独立启动计时：销毁全新数据库卷后使用已构建镜像执行 `up -d --wait --no-build course-db course-api course-ui`，结果为：

   ```text
   real 13.06
   user 0.05
   sys 0.04
   ```

   随后实际请求返回：`/healthz` → `{"status":"ok"}`，`/readyz` → `{"status":"ready"}`，`/_stcore/health` → `ok`。

6. Python 验收测试：

   ```text
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
   101 passed, 33 skipped, 3 warnings, 10 subtests passed in 1.74s
   ```

   跳过项来自未安装本地 `langgraph`/Streamlit 测试模块、未设置 `RAG_TEST_DATABASE_URL` 或未启用 `RAG_RUN_LIVE`，不是本次 Docker 冒烟失败。

7. 清理：执行 `docker compose ... down --volumes --remove-orphans`。`enterprise-rag-043-smoke` 的三个容器、网络和 `course_data` 卷均已移除；清理后按项目名查询无残留。

## 技术决策与局限

- 使用独立 Compose 项目名和临时端口，避免影响已有 Docker 容器；使用新数据库卷，确保 `007_user_sessions.sql` 走全新初始化路径。
- 冒烟问题查询空课程，因此 SSE 走可核验的 `insufficient_evidence/no_candidates` 拒答分支，不需要 Ollama 真实模型调用；真实模型生成内容、PDF 高亮和已有数据卷升级迁移仍未核实。
- 首次执行若只设置 `ENV_FILE`，脚本宿主侧仍默认访问 `8001/8501`；本次使用显式 `COURSE_RELEASE_API_PORT=18043` 与 `COURSE_RELEASE_UI_PORT=18543` 解决。默认端口配置下不会显现，脚本可后续改为从 env 文件同步端口。
- 首次构建尝试因 Buildx 写入宿主 `~/.docker/buildx/activity` 被拒绝，classic builder 又不支持 Dockerfile 的 `RUN --mount`；通过临时 `BUILDX_CONFIG` 重新执行后构建成功。该环境 workaround 不改仓库文件。

## 后续接手

1. 用户审查本报告与 diff 后，决定是否允许将 `origin/main` 合入任务分支；本次没有执行合并。
2. 如需覆盖真实回答，启动并配置 Ollama 后在保留的测试窗口运行带模型的问答与 PDF 高亮流程；当前相关项标为未核实。
3. 如需升级已有 `course_data` 卷，先备份，再手工执行 `migrations/course_rag/007_user_sessions.sql` 并重复 RBAC/会话冒烟。

## 个人贡献账本

- **AI 已完成**：真实 Docker 构建、启动、健康检查、RBAC/SSE 冒烟、启动计时、镜像大小记录、pytest 验收、清理和本报告。
- **用户已亲自完成**：本阶段未记录用户亲自编写代码或测试。
- **计划用户以后完成**：审查差异与未核实项，决定是否合并 main，运行真实模型和已有卷升级验证。
