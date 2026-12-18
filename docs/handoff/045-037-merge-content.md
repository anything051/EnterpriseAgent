# 045-037 内容级合并交接

日期：2026-12-19（Asia/Shanghai）  
任务分支：`sol/frontend-rbac-docker`  
任务基线：`5fde4010d222dac650dd57d27cb366189e737717`  
执行前 HEAD：`023aff549ca4ff0e563f37c76b74f92735759054`  
`origin/main`：`1b947f24e6d26f3e059d1170f4a8d1d0e09b47da`

## 本阶段实际实现

- 未执行 `git fetch`、`git merge`、`rebase`、推送或合并进 `main`。
- 按 `origin/main` 相对基线的 165 条路径做内容级应用：162 条非冲突路径逐文件导出，3 条共同修改文件手工保留双方功能。
- `src/enterprise_rag/api/main.py`：保留 037 的 403 错误码，同时加入 main 的 trace store 注入、请求/trace 头、trace 查询端点、shutdown hooks 和问答 `trace_id` 返回。
- `src/enterprise_rag/apps/course_rag/api.py`：保留 037/043 的认证、RBAC owner 隔离、SSE 和 session 路由，同时加入 main 的问答 `trace_id` 返回及认证保护的 `/traces/{trace_id}`。
- `compose.release.yaml`：保留 CourseRAG 的 `007_user_sessions.sql`、认证环境变量，同时加入 main 的 `ENTERPRISE_MEMORY_DB_PATH`。
- 未冲突路径与 `origin/main` 内容逐一核对：165 条路径均存在，162 条非冲突路径无内容差异。
- 本阶段未生成本地提交；工作区由 runner 按规则自动暂存、提交和推送任务分支。

## 入口和调用链

- 通用 API：`enterprise_rag.api.main:create_app`；请求中间件生成 request/trace ID，`RAGService.ask` 写入 `FileTraceStore`，授权请求通过 `/traces/{trace_id}` 读取同 app/collection 的 trace。
- CourseRAG：`enterprise_rag.apps.course_rag.api:create_course_app`；认证登录 → owner scope → 课程/会话/SSE 路由，问答结果携带 trace ID。
- 发布冒烟：`scripts/smoke_frontend_rbac_docker.sh`；Compose 初始化 `course-db` → `course-api` → `course-ui`，再检查登录、隔离和 SSE。

## 技术决策

- 采用逐文件内容导出而不是 Git 合并，符合本卡要求并避免沙盒只读 Git 元数据导致 merge commit 失败。选择由 AI 根据任务卡执行，用户已授权任务分支开发。
- 三处冲突以功能叠加为准：037/043 的认证、owner 隔离、SSE/session 保留；main 的 observability trace 能力保留。未引入额外行为。
- Compose 冒烟使用临时 `/tmp/045-release-smoke.env` 凭据；未写入仓库、报告或聊天。

## 运行与测试

1. 静态编译：

   `UV_CACHE_DIR=/tmp/uv-cache uv run python -m compileall -q src tests`

   通过。

2. Compose 配置预检（临时非敏感占位值）：

   `COURSE_RAG_AUTH_SECRET=... RAG_EMBEDDING_REVISION=test ... docker compose -f compose.release.yaml config -q`

   通过；缺失必填环境变量时的首次失败是预期配置保护。

3. 完整 Python 验收：

   `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`

   **155 passed, 35 skipped, 3 warnings, 10 subtests passed in 2.04s**。跳过项来自未安装的 Streamlit/langgraph、未配置测试数据库或未启用 live model；没有失败测试。

4. 真实 Docker 冒烟：

   `COURSE_RELEASE_API_PORT=18045 COURSE_RELEASE_UI_PORT=18545 COMPOSE_PROJECT_NAME=enterprise-rag-045-037-smoke ENV_FILE=/tmp/045-release-smoke.env COURSE_SMOKE_USERNAME=... COURSE_SMOKE_PASSWORD=... COURSE_SMOKE_MEMBER_USERNAME=... COURSE_SMOKE_MEMBER_PASSWORD=... BUILDX_CONFIG=/tmp/045-buildx sh scripts/smoke_frontend_rbac_docker.sh`

   通过：Compose 配置、release 镜像构建、course-db/course-api/course-ui 健康检查、密码登录与错误密码拒绝、member/admin RBAC 和课程/session 隔离、SSE 拒答流（`events=6`, `deltas=2`）。随后执行 `docker compose ... down --volumes --remove-orphans` 清理容器、网络和临时卷。

## 问题与风险

- `uv` 默认缓存目录在沙盒中不可写；使用 `UV_CACHE_DIR=/tmp/uv-cache` 后测试正常。该环境限制不属于代码失败。
- 35 个 pytest 项目被跳过；真实模型回答、已有数据库卷升级、enterprise 全套 release 冒烟仍未核实。
- Docker 冒烟覆盖本卡要求的 CourseRAG 登录/RBAC/SSE 路径，未启动 enterprise-db/enterprise-api 全链路。
- 大量 main 的评测数据、文档和新增模块已按卡面落入工作区；未发现单文件超过 1MB 的新路径。

## 后续接手

1. 审查本文件与 diff，确认 runner 生成的单亲提交后再决定是否合并 main；本阶段没有执行合并。
2. 配置真实 Ollama/测试数据库后复跑被跳过的 live/e2e 项目。
3. 针对已有数据库卷先备份，再执行 `007_user_sessions.sql` 并重复 RBAC/session/SSE 冒烟。

## 个人贡献账本

- **AI 已完成**：内容级应用 origin/main、三处冲突整合、静态编译、完整 pytest、Compose 配置预检、真实 Docker 冒烟、清理和本交接记录。
- **用户已亲自完成**：本阶段未记录用户亲自编写代码或测试。
- **计划用户以后完成**：审查 diff 和未核实项，决定是否允许合并 main；配置真实服务后复现 live/e2e 验证。
