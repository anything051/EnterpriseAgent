# 027 补目录迁移与 CourseRAG 端到端演示

日期：2026-12-17。任务分支：`sol/catalog-migration-demo`。未推送、未合并；交接文档待 runner 提交。

## 本阶段实际实现

- 在本机 `course_rag` 数据库以 PostgreSQL 17.12 超级用户 `anything` 应用仓库内的 [004_catalog.sql](../../migrations/course_rag/004_catalog.sql)。迁移成功提交，创建 `course_rag.courses`、`chapters`、`points`、`materials`。
- 迁移给 `rag_app` 授予 `course_rag` schema 的 `USAGE`，以及四张目录表的 `SELECT, INSERT`。复核四张表均无 `UPDATE`、`DELETE` 权限。
- `scripts/demo_course_rag.py` 完整实跑成功：上传示例 PDF、真实问答、citation/evidence 关联、来源回读及显式拒答均通过。随后对本次演示课程做了一次只读 API 重放，以直接记录返回的 citations 数量与 evidence 关联；没有新增演示课程。
- 本分支本任务只新增本交接记录；迁移 SQL 和演示脚本均为既有文件。代码提交：待 runner 提交。

## 入口与调用链

- 迁移：`/opt/homebrew/opt/postgresql@17/bin/psql -X -d course_rag -v ON_ERROR_STOP=1 -f migrations/course_rag/004_catalog.sql`。
- 演示：`COURSE_RAG_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py`。
- 演示先从 `~/agent-work/.rag-dsn` 读取 `rag_app` DSN，再检查 token、PostgreSQL、迁移表、pgvector、Ollama 模型与真实模型探针；通过后启动回环地址上的 FastAPI，依次创建课程/章节/材料、导入 `data/samples/course_memory.pdf`、提问、按 evidence locator 回读原文、发出无依据问题，最后关闭 API 子进程。
- 课程 ID：`4e4d0acb-fc58-4a70-8b9d-ae677c700569`；材料 ID：`96ab25e0-61b2-4ade-b9ec-a4daf1358114`；RAG document ID：`39d25e1b-5a2b-4cd7-8d16-ec676dea3e4e`；version ID：`c0edd195-9cfc-4e0b-afde-a8fa657956fc`。这些值用于精确核对及清理，不含 DSN 或 bearer token。

## 技术决策

- 原样应用仓库已有事务迁移，避免另写与版本控制定义不同的 DDL。执行身份先经 `pg_roles.rolsuper` 核实为超级用户；PostgreSQL 连接使用本机 socket 默认角色。选择及执行由 AI 根据任务卡授权完成。
- 演示继续使用脚本已有的严格预检和本机 Ollama `qwen3.5:9b`、`bge-m3:latest`；没有用 mock 或替代模型。随机 bearer token 仅在进程环境中临时生成。DSN 仅由脚本读取，从未写入命令输出、报告或 Git。
- 为展示 live 响应中的 citations 字段，第一次一键演示后用同一演示课程做只读 API 请求重放。未改脚本，也未额外创建演示课程。

## 运行与测试证据

环境：macOS，本机 PostgreSQL 17.12，Python 3.11.15（由 `uv` 为项目创建环境），uv 0.11.10；本机 Ollama 模型探针均成功。

迁移前以只读查询确认：`role=anything`、`rolsuper=true`、`rag_app=true`、`course_rag` schema 与目录表不存在、`rag` schema 已存在。迁移命令退出码 0，输出：

```text
BEGIN
CREATE SCHEMA
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
GRANT
GRANT
COMMIT
```

权限复核实测：

```text
schema_usage=true
chapters:select=true,insert=true,update=false,delete=false
courses:select=true,insert=true,update=false,delete=false
materials:select=true,insert=true,update=false,delete=false
points:select=true,insert=true,update=false,delete=false
```

预检命令：

```text
COURSE_RAG_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py --preflight-only
```

退出码 0，13 项检查全部 PASS：本地 bearer token、DSN 文件可读、`rag_app`、`course_rag`、PostgreSQL 17、pgvector、catalog 表、`rag.collections`、`qwen3.5:9b` 存在且生成探针有响应、`bge-m3:latest` 存在且 SHA-256 digest 有效、1024 维 embedding 探针返回有限值。

一键演示完整命令退出码 0，关键输出：

```text
[PASS] FastAPI service: http://127.0.0.1:8001/healthz
[PASS] upload: status=ready chunks=2
[PASS] question: answer_status=answered refusal_reason=None
[PASS] evidence: source_id=39d25e1b-5a2b-4cd7-8d16-ec676dea3e4e page=2 excerpt=操作系统课程笔记
页面置换
先进先出（FIFO）选择最早进入内存的页面进行置换。
最近最少使用（LRU）选择最长时间未被访问的页面。
2 / 2
[PASS] refusal field: answer_status=insufficient_evidence refusal_reason=no_draft
```

针对同一 course ID 的 live API 重放退出码 0，实际问答及证据：

```text
[PASS] existing-course live question: answer_status=answered answer=在 LRU 页面置换算法中，优先淘汰最长时间未被访问的页面。
[PASS] citations: count=1 linked_evidence_ids=b583de94-05d5-5c69-8ec6-cee52cf7264d
[PASS] evidence: count=1
[PASS] source reread: source_id=39d25e1b-5a2b-4cd7-8d16-ec676dea3e4e page=2 excerpt=操作系统课程笔记
页面置换
先进先出（FIFO）选择最早进入内存的页面进行置换。
最近最少使用（LRU）选择最长时间未被访问的页面。
2 / 2
[PASS] refusal fields: answer_status=insufficient_evidence refusal_reason=no_draft
```

任务卡测试命令 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q`：`97 passed, 31 skipped, 10 subtests passed in 1.36s`，退出码 0。跳过项为需要 `RAG_TEST_DATABASE_URL` 的独立集成库、需要 `RAG_RUN_LIVE=1` 的测试，以及未安装可选 `langgraph` 的测试；本任务的真实 PostgreSQL/Ollama 演示另已按上文实跑。

## 演示数据清理、问题与风险

- 演示脚本只在 `finally` 里关闭 Uvicorn，不删除数据。当前数据库保留 1 个演示 course、1 个 chapter、1 个 PDF material，以及 RAG collection/document/version、1 个 index build、2 个 source units、2 个 chunks 和 1 个 blob。文件 SHA-256：`4f442080075ecc8cb260e323ea8bb33de50b12f0835fb31912700aa557eaf42d`。本任务未执行删除。
- 精准目标为上文 course ID 和 `app_id=course-rag-v04`、`collection_id=course-4e4d0acbfc584a708b9dae677c700569`。清理前先用这些键核对 `course_rag` 与 `rag` 关联行；`rag_app` 没有删除/更新权限，需由数据库维护者以受控超级用户事务清理。现有外键没有级联删除，建议顺序为：删该 document/index 下的 chunks → index builds 与 source units → 将 document 的 `active_revision` 置空后删 versions → documents → catalog materials/points/chapters/course。只有确认 `file_sha256` 未被其他 version 引用时才删 blob；只有确认 collection 下没有其他文档时才删 collection。删除后复核这些精确 ID 均无残留。当前没有课程数据删除 API。
- 未核实其他客户端是否同时使用该本机 PostgreSQL 实例；本次迁移仅新增目标 schema/table/grant，没有删除或改写既有记录。演示数据会持续占用本机数据库，直到维护者按上述关系清理。

## 后续接手与个人贡献账本

- 考试后建议先读 `scripts/demo_course_rag.py`，再沿 `src/enterprise_rag/apps/course_rag/api.py` → `catalog.py` → `RAGService`/`PostgresStore` 理解导入、问答与来源定位；随后在确认可清理窗口后复跑并清理此 course。
- 适合用户亲自做的小改动：为演示脚本增加 citations 数量和绑定 evidence 的输出；为本机演示建立仅限测试库的清理命令；修改演示问题后比较引用定位是否仍对应原文。
- **AI 已完成**：本机目录迁移、最小运行权限设置、真实 Ollama/PostgreSQL 一键演示与来源回读、只读 citations 重放、pytest、交接记录。证据为本文件命令与输出、既有迁移和演示入口。
- **用户已亲自完成**：提供并授权执行任务卡及本阶段范围；没有代码修改或实验由本记录归为用户亲自完成。
- **计划用户以后完成**：按入口调用链理解实现，亲自复跑与清理演示数据，并完成一个上列小改动；尚未发生。
