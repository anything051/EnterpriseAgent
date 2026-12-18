# 037 全栈交付：流式 UI + 权限 + Docker

日期：2026-12-18。任务分支：`sol/frontend-rbac-docker`。本任务未修改 README，未合并 `main`，未推送。

## 盘点结论

- 现有 `src/enterprise_rag/apps/course_rag/api.py` 已提供 FastAPI 课程目录、问答、原文读取、PDF 高亮预览与评测导出；`src/enterprise_rag/apps/course_rag/ui.py` 已使用 Streamlit 展示课程、引用与拒答字段。
- 现有缺口：只有单一静态 `COURSE_RAG_TOKEN`，没有密码登录、两级角色、课程/会话所有者隔离和流式响应；课程表没有 `owner_id`，也没有会话/消息表。
- 现有 `compose.release.yaml` 已有 `course-db`、`course-api`、`course-ui` 和健康检查，`migrations/course_rag/004_catalog.sql` 只建目录表；`.env.release.example` 仍要求静态课程令牌。
- 本次复用现有 FastAPI/Streamlit/PostgreSQL/Compose 与 PDF 预览能力，只补认证、所有者字段、会话持久化、SSE 流式渲染、高亮回读和配置/冒烟脚本。

## 本阶段实际实现

### 1. 流式聊天 UI

- 新增 `POST /sessions/{session_id}/questions/stream`，返回 `text/event-stream`，事件依次包含 `status`、多个 `delta`、可选的 `refusal`、最终 `answer` 与 `done`。
- `CourseClient.stream_question` 解析 SSE；Streamlit 在账号模式下用 `st.write_stream` 逐段显示回答，服务端持久化完整 `Answer`（含 citations/evidence）后重载会话。
- 账号模式的引用区复用现有来源回读，新增 `<mark>` 引用片段高亮和 PDF 预览高亮；拒答时显示明确“拒答状态”及原因。
- 说明：当前 `RAGService.ask` 仍先完成检索、结构化生成与证据校验，再分块发送已校验答案；这不是模型原始 token 级流式生成。这样避免把未校验草稿提前暴露给用户。

### 2. 登录、RBAC 与隔离

- 新增 `src/enterprise_rag/apps/course_rag/auth.py`：PBKDF2-HMAC-SHA256 密码哈希（310,000 次迭代、随机盐）、HMAC-SHA256 签名会话令牌、用户名/角色校验。
- 新增 `POST /auth/login`、`GET /auth/me`、`GET /auth/config`；账号和签名密钥只从 `COURSE_RAG_USERS`、`COURSE_RAG_AUTH_SECRET` 环境变量读取，配置中不保存明文密码。
- 两级角色：`member` 只能管理/访问自己的知识库（课程）并访问自己的会话；`admin` 可查看和管理所有课程、访问评测归档，但会话仍严格按所有者隔离（管理员也不能读取其他用户会话）。
- 新增 `migrations/course_rag/007_user_sessions.sql`：为课程增加 `owner_id`，新增 `sessions` 与 `messages` 表，并仅授予运行角色所需的最小权限。
- 新增会话 API：`GET/POST /sessions`、`GET /sessions/{id}`、`POST /sessions/{id}/questions`、`POST /sessions/{id}/questions/stream`。
- 旧 `COURSE_RAG_TOKEN` 仅作为显式配置的本地兼容路径保留；Compose 发布配置改用账号与签名密钥，不提供静态后门。

### 3. Docker Compose 与冒烟

- `compose.release.yaml` 的 `course-db` 初始化挂载新增 `007_user_sessions.sql`；`course-api` 改为注入 `COURSE_RAG_AUTH_SECRET` 与 `COURSE_RAG_USERS`，复用已有 `course-db`/`course-api`/`course-ui` 健康检查。
- `compose.yaml` 同步挂载 `007_user_sessions.sql`，避免本地单库模式缺少会话表。
- 更新 `.env.release.example` 与 `.env.example`，补充签名密钥、哈希用户 JSON 的配置说明；哈希 JSON 在 Compose env 文件中使用单引号以保留 `$`。
- 新增 `scripts/smoke_frontend_rbac_docker.sh`：`--config-only` 校验 Compose；完整模式启动 `course-db`/`course-api`/`course-ui`，检查健康、登录、成员/管理员越权拒绝、会话隔离、SSE 拒答流与消息持久化。
- 同步更新 `tools/release/check_config.py` 与 `tools/release/smoke.py`，移除对静态课程令牌的发布依赖；发布冒烟可通过 `COURSE_SMOKE_USERNAME`/`COURSE_SMOKE_PASSWORD` 登录。

## 入口和调用链

- 生成哈希用户条目：`uv run python -m enterprise_rag.apps.course_rag.auth --username admin --role admin`，交互输入密码，输出可合并到 `COURSE_RAG_USERS` 的 JSON；密码不会进入命令行历史或 Git。
- 账号登录：`POST /auth/login` → `verify_password` → `issue_token`；后续请求由 `authenticate` 校验签名、过期时间及当前用户角色。
- 课程隔离：`CourseCatalog._course(..., owner_id=...)` 在每次课程、资料、问答、原文读取前校验所有者；`member` 传自己的 `owner_id`，`admin` 传 `None` 读取全部课程。
- 会话隔离：`CourseSessionStore.get/append/list` 均以 `app_id + owner_id + session_id` 查询；跨用户会话返回 404。
- 流式问答：`POST /sessions/{id}/questions/stream` → 校验会话所有者与课程访问 → 持久化用户消息 → `RAGService.ask` → 持久化助手消息 → SSE `delta`/`refusal`/`answer`/`done`。
- 一键启动与冒烟：

```bash
cp -n .env.release.example .env.release
chmod 600 .env.release
# 填写数据库密码、COURSE_RAG_AUTH_SECRET、COURSE_RAG_USERS 与模型配置
UV_CACHE_DIR=/tmp/uv-cache uv run --locked python tools/release/check_config.py --env-file .env.release
ENV_FILE=.env.release sh scripts/smoke_frontend_rbac_docker.sh --config-only
ENV_FILE=.env.release COURSE_SMOKE_USERNAME=admin COURSE_SMOKE_PASSWORD='...' \
  COURSE_SMOKE_MEMBER_USERNAME=member COURSE_SMOKE_MEMBER_PASSWORD='...' \
  sh scripts/smoke_frontend_rbac_docker.sh
```

## 技术决策与边界

- 复用现有 Streamlit，不引入前端构建链；新账号模式在 UI 启动时读取 `/auth/config`，自动选择登录表单或旧令牌输入，旧测试与本地演示不被强制迁移。
- 会话令牌采用轻量 HMAC 签名格式，避免为单机演示引入额外 JWT 依赖；令牌不含明文密码，但当前没有服务端撤销列表，角色变更/用户删除通过重新查用户配置即时失效。
- 知识库隔离采用应用层所有者校验；管理员可跨用户管理课程，但会话保持所有者私有。若后续要求管理员审计会话，需要单独设计审计角色与授权记录。
- 迁移对已有数据卷不会自动重跑；升级已有 `course_data` 卷时必须手工应用 `007_user_sessions.sql`。新库由 Compose 初始化顺序自动执行。
- 已有 `.env.release` 中的旧 `COURSE_RAG_TOKEN` 不再被发布 Compose 注入；升级时必须替换为 `COURSE_RAG_AUTH_SECRET` 与 `COURSE_RAG_USERS`。

## 运行与测试证据

环境：macOS ARM64；项目 `.venv` 由 `uv` 管理，Python 3.11.15；`uv 0.11.10`。本机 Docker CLI/Compose 可用，但 Docker daemon 未启动。

已实测：

1. 全量测试（当前 venv 已含 `--extra course` 安装的 Streamlit）：

```text
UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q
103 passed, 31 skipped, 10 subtests passed in 3.32s
```

其中 31 项跳过为既有环境门槛：缺少 `RAG_TEST_DATABASE_URL`、`RAG_RUN_LIVE` 或默认依赖未安装 `langgraph`；不是本次改动失败。新增的 `tests/unit/test_course_frontend_rbac.py` 覆盖密码哈希/令牌、登录、成员/管理员课程隔离、会话隔离、SSE delta/引用/拒答，以及 Streamlit 登录与流式 UI。

2. Compose 配置与发布预检（使用临时测试 env，不包含真实凭据）：

```text
UV_CACHE_DIR=/tmp/uv-cache uv run --locked python tools/release/check_config.py --env-file /tmp/037-release-smoke.env
Release credentials and loopback port bindings checked

ENV_FILE=/tmp/037-release-smoke.env sh scripts/smoke_frontend_rbac_docker.sh --config-only
[PASS] docker compose config
```

3. 迁移脚本静态检查：`sh -n scripts/smoke_frontend_rbac_docker.sh` 通过；`migrations/course_rag/007_user_sessions.sql` 已纳入 Compose 初始化挂载。

未核实：

- 完整 `scripts/smoke_frontend_rbac_docker.sh` 的容器启动/健康/真实 PostgreSQL 迁移与端到端请求未核实：本机 `docker version` 报 `failed to connect to the docker API at unix:///Users/anything/.docker/run/docker.sock ... no such file or directory`。
- 真实模型下的 SSE 回答内容与 PDF 高亮未核实：本机没有设置 `RAG_TEST_DATABASE_URL`/`RAG_RUN_LIVE`，且没有启动 Ollama 模型服务。
- 已有数据卷的 007 迁移升级未核实；新卷初始化路径仅在 Compose 配置层验证。

## 问题与风险

- 当前流式是“校验后答案分块发送”，不是模型 token 级流式；若需要首 token 延迟指标，需要扩展生成适配器、引用绑定与流式校验协议。
- 登录接口未加入限流/锁定；公开部署前应在反向代理或应用层补充限流、TLS、会话撤销与密钥轮换。
- `COURSE_RAG_USERS` 以 JSON 环境变量注入，用户较多时应迁移到数据库/身份提供方；密码哈希仍需按环境妥善保管。
- 管理员可管理全部课程，但不读取他人会话；如业务要求管理员审计会话，需要明确授权边界并新增审计记录。
- Compose `config --format json` 会把字面 `$` 序列化为 `$$`，`tools/release/check_config.py` 已兼容校验；不要在未验证的情况下把 `$$` 原样写入密码哈希环境变量。

## 后续接手

1. 在 Docker Desktop 启动 daemon 后，按上面命令运行完整冒烟，重点核对 `course-db` 初始化日志中 `007_user_sessions.sql` 是否成功、`course-api` `/readyz` 是否通过，以及成员/管理员隔离断言。
2. 在一个已有 `course_data` 卷上备份后手工执行 `psql ... -f migrations/course_rag/007_user_sessions.sql`，再验证旧课程对管理员可见、成员只能看到自己的课程。
3. 用真实 Ollama 配置运行 `RAG_RUN_LIVE=1 ... pytest -m live` 和浏览器手工流程：登录、上传资料、流式问答、打开引用高亮、触发拒答、切换账号验证会话隔离。
4. 可选的小改动（留给后续理解阶段）：为登录失败增加限流；把 `COURSE_RAG_USERS` 迁入数据库；为管理员增加只读审计会话视图（需先确认隐私边界）。

## 个人贡献账本

- **AI 已完成**：认证/令牌/密码哈希、课程所有者隔离、会话表与 API、SSE 流式端点、Streamlit 登录与流式 UI、引用高亮回读、拒答状态、Compose/env/配置校验/冒烟脚本、单元测试与本文档。证据：本文件“运行与测试证据”与工作区 diff。
- **用户已亲自完成**：本阶段仅确认任务范围与分支约束；没有要求或记录用户亲自编写本次代码/测试。
- **计划用户以后完成**：审查 diff、启动 Docker daemon 跑完整冒烟、备份后迁移已有数据卷、用真实模型手工验证；完成前不得记为用户已完成。
