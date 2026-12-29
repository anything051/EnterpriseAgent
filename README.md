# EnterpriseRAG

可信 RAG 核心为本科毕设 **CourseRAG** 和 2027 届春招项目 **EnterpriseAgent** 共用。两个应用有各自的入口、作用域、演示数据和评测。

- **CourseRAG V0.4** 提供课程目录、材料版本、可信问答、PDF 原文高亮及开发评测归档导出。[CourseRAG 启动与演示](docs/course_rag_demo.md)
- **EnterpriseAgent V0.6** 的演示主线是 E2：企业 Streamlit 经 `/agent/threads` 持久会话调用 LangGraph 四角色受控流程，保存已验证的只读工具结果；`/agent/tasks` 的单智能体 E1 保留为对照，`/agent/tool-query` 仅在显式注入时注册，`orchestration/` 为独立实验。主链路归属见 [canonical 主链路](docs/enterprise/ea-032-canonical-mainline.md)。[EnterpriseAgent 三分钟演示](docs/enterprise_agent_demo.md#三分钟演示) 与 [断网合成验证](docs/enterprise_agent_demo.md#断网合成验证) 说明真实按钮前置、权限切换、记忆读取、重复提交与报告状态口径。

共享 API 支持中文文本 PDF、UTF-8 Markdown、混合检索、可选本地重排、结构化引用和证据校验。

项目面向课程问答和企业业务分析，重点是回答能够回到原文、证据不足时能够拒答。FastAPI、PostgreSQL/pgvector、LangGraph 和模型供应商包提供基础设施；项目实现版本化原文与偏移、scope 隔离、引用绑定、拒答策略和评测记录。示例课程材料与企业业务数据为自编或合成数据。当前开发集用于功能检查，正式毕设效果仍需独立保留集与人工复核。第三方来源和许可证见[声明](docs/third_party_notices.md)。

## 架构与数据流

```text
CourseRAG：课程 Streamlit → 课程 API / 课程目录 ──────┐
                                                    ↓
Core API (V0.1) ───────────────────────────→ Trusted RAG Core
  入库：PDF / Markdown → 原文解析 → 带位置切分 → Embedding
                                                     ↓
                              PostgreSQL + pgvector（版本 / scope）
                                                     ↑
  问答：scope 过滤 → 向量 + 中文 BM25 → RRF → 可选 BGE 重排
       → 结构化草稿 → 服务端绑定引用 → 支持 / 冲突 / 完整性审阅
       → 回答或拒答 + 原文定位 + 核验记录

EnterpriseAgent：企业 Streamlit → 企业 API → E2 持久会话（/agent/threads）/ LangGraph 四角色
  ├─ 知识工具 → 共享检索与引用绑定
  ├─ 数据工具 → 只读 SQL 模板 / 白名单库存 HTTP → 证据校验 → 报告
  └─ 对照与实验：/agent/tasks（E1 单智能体）、/agent/tool-query（条件注入）、orchestration/（独立实验）

评测：版本化语料 + 问题 / gold evidence → A–D 运行器
      → config / samples / metrics / failures → 报告与归档
```

课程问答调用共享生成与审阅流程；企业知识工具获取文档证据，企业工作流组合并校验 SQL、API 和文档证据。EnterpriseAgent 的唯一演示主线为 E2 会话链路；E1 单智能体对照、条件注入的 `/agent/tool-query` 与独立的 `orchestration/` 实验不构成第二条主线，归属与调用关系见 [EA-032 canonical 主链路](docs/enterprise/ea-032-canonical-mainline.md)。Chat 与 Embedding 通过适配器连接 Ollama 或 OpenAI。架构细节见[模块与调用契约](docs/architecture.md)及[原文与证据契约](docs/data_design.md)。

## 快速开始：离线演示

在仓库根目录运行下面一条命令。脚本仅使用 Python 标准库，不需安装依赖、启动模型或数据库：

```bash
python scripts/demo_rag.py
```

脚本回放已有 CourseRAG V0.3 D 组 LRU 问答和资产编号拒答，并校验归档哈希与引用切片。它不执行当前检索、生成或拒答逻辑，不能代表当前开发集或当前模型的实测效果。[演示输出及验证范围](docs/rag_offline_demo.md)。

## 本地启动

V1.0 提供两个独立数据库和两套界面的 Compose 发布方式。[容器部署、备份与恢复](docs/deployment.md)

已归档真实模型端到端执行和双库恢复演练。[V1.0 发布验收](docs/evaluation_runs/release/v1.0.0/report.md)

需要 Python 3.11、[uv](https://docs.astral.sh/uv/) 和 Docker Compose。使用 Ollama 时准备本地 Chat 与 Embedding 模型。也可分别将任一能力配置为 OpenAI API。

~~~bash
uv python install 3.11
uv sync --locked
test -f .env || cp .env.example .env
~~~

编辑本地 .env。分别用 `openssl rand -hex 24` 生成数据库管理密码、应用密码和每个集合的访问令牌。将应用密码同步填入 `RAG_DATABASE_URL`。如果更改数据库端口，同时更新连接串端口。Compose 将 PostgreSQL 暴露在本机回环地址，业务连接使用最小权限的 `rag_app`，首次启动的空数据卷自动应用迁移。

本地 Ollama 示例经 `qwen3.5:9b` 和 `nomic-embed-text:latest` 验证。若模型尚未下载，先按 [Ollama 文档](https://docs.ollama.com/) 安装并启动 Ollama，再运行下列命令。9B 模型需要相应的内存和磁盘空间。选择其他 Chat 模型时，先确认它能返回严格的 JSON。

~~~bash
ollama pull qwen3.5:9b
ollama pull nomic-embed-text
curl -fsS http://127.0.0.1:11434/api/tags
~~~

将 Embedding 模型的完整 digest 填入 `RAG_EMBEDDING_REVISION`。按所选模型设置维度与检索前缀。更换 Embedding 模型、修订、维度、解析器或切分配置时，使用新集合重新导入资料。V0.1 暂无在线索引切换命令。OpenAI 配置填写独立的供应商、模型、URL 和 Key，Embedding 维度须与模型实际输出一致。向云模型发送的内容限于已授权资料。

~~~bash
docker compose up -d --wait
~~~

已有 V0.1 数据卷时，数据库启动后执行一次兼容迁移。此 SQL 可重复执行，已有文档、索引 ID 与向量继续可用。新数据卷会自动执行。

~~~bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U rag_owner -d enterprise_rag < migrations/core/003_highlight_source.sql
~~~

~~~bash
uv run --locked uvicorn enterprise_rag.api.main:create_app --factory --host 127.0.0.1
~~~

访问本地接口文档 `http://127.0.0.1:8000/docs`。 `/healthz` 只检查 API 进程存活。再次启动 Compose 会保留既有数据。Docker 初始化 SQL 只对空数据卷自动执行。

CourseRAG 工作台需要 `course` 可选依赖，并分别启动 API 和 Streamlit。先按上文创建 `.env` 并启动数据库，再执行：

```bash
uv sync --locked --extra course
uv run --locked --extra course uvicorn enterprise_rag.apps.course_rag.api:create_course_app --factory --host 127.0.0.1 --port 8001
# 另开终端
uv run --locked --extra course streamlit run src/enterprise_rag/apps/course_rag/ui.py --server.address 127.0.0.1 --server.port 8501
```

打开 `http://127.0.0.1:8501`，输入课程令牌，上传示例课程 PDF，询问“在 LRU 页面置换算法中，优先淘汰哪个页面？”。预期答案是最长时间未被访问的页面，引用可回到 PDF 第 2 页。新建空课程后问同一问题，预期返回 `insufficient_evidence`。以上是实时服务演示步骤；离线回放不验证 API、模型判断或 PDF 高亮。

### CourseRAG FastAPI 一键演示

任务卡用的本地演示脚本会先运行完整就绪检查，再启动 CourseRAG FastAPI，创建一门临时课程、上传示例 PDF，发送问答请求，并按返回的 `evidence[].locator` 读取原文。它还发送一个无依据问题，打印实际的 `answer_status` 和 `refusal_reason`。脚本不使用 mock；缺少 PostgreSQL、课程目录表或 Ollama 模型时会列出缺件并停止。

脚本只从 `~/agent-work/.rag-dsn` 读取 `rag_app` DSN，值不会打印、写入报告或传给日志。先设置课程 API 的本地令牌，再运行：

~~~bash
export COURSE_RAG_TOKEN="$(openssl rand -hex 24)"
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py --preflight-only
UV_CACHE_DIR=/tmp/uv-cache uv run python scripts/demo_course_rag.py
~~~

预检核对 PostgreSQL 17+、`course_rag` 数据库和目录表、pgvector、`rag.collections`、当前角色 `rag_app`、Ollama `qwen3.5:9b`、`bge-m3` 以及 1024 维 Embedding。服务固定绑定 `127.0.0.1`，默认端口为 `8001`，可用 `--port` 调整。`--preflight-only` 只检查环境，不会启动服务。

### EnterpriseAgent 三分钟演示

EnterpriseAgent 本地演示需要先按[主项目启动说明](#本地启动)启动 PostgreSQL，并准备本地 Chat/Embedding 与库存 HTTP 服务。实际按钮顺序、首轮销售汇总/次轮业务概览、制度查阅权限切换、记忆显式读取与服务端读取边界、只读核对和报告状态差异见 [EnterpriseAgent 三分钟演示](docs/enterprise_agent_demo.md#三分钟演示)。

断网合成验证不启动模型、数据库或库存服务，只验证文档契约、演示/比较/拆分/记忆/概览失败连贯演练与现有内存替身工作台链路。命令复用本机已按 `uv.lock` 准备的 `uv` 缓存，不要求固定缓存目录；若默认缓存目录不可写，可将 `UV_CACHE_DIR` 指向可写目录并在其中准备或复用缓存：

~~~bash
uv run --offline --locked --extra agent pytest -q \
  tests/unit/test_demo_docs_contract.py \
  tests/unit/test_demo_rehearsal.py \
  tests/unit/test_comparison_rehearsal.py \
  tests/unit/test_breakdown_rehearsal.py \
  tests/unit/test_memory_rehearsal.py \
  tests/unit/test_overview_failure_rehearsal.py \
  tests/unit/test_workbench_reconcile.py \
  tests/unit/test_workbench_resume.py \
  tests/unit/test_workbench_scenarios.py
~~~

需要复核全部非 live 用例时，使用同一离线缓存并分别列出通过、跳过与失败；缺少测试数据库导致的 skip 不计为通过：

~~~bash
uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
~~~

该路径使用合成数据与进程内替身，不代表真实模型、真实 PostgreSQL/库存服务或部署结果；验证边界见 [断网合成验证](docs/enterprise_agent_demo.md#断网合成验证)。

## 检索、重排与证据策略

默认 `RAG_RETRIEVAL_MODE=hybrid` 和 `RAG_VALIDATION_MODE=gate`。中文 BM25S 与 pgvector 在同一发布快照内各取最多 20 条，使用 RRF 融合。语义审阅检查每条引用、组合支撑、其他候选中的冲突，并单独判断问题是否回答完整。没有可绑定引用的陈述会触发统一拒答。研究用的 `annotate` 保留有引用的草稿和判定，`off` 仅做基础引用绑定。设为 `vector` 和 `off` 可复现 V0.1 基线。

可选重排为固定版本的 BGE CrossEncoder INT8，在 CPU 上运行。若本地目录还没有模型文件，可按以下命令下载。可跳过下载直接使用混合检索与 RRF。运行时会校验两个文件的 SHA-256，重排超时或不可用时响应会标记实际使用的策略。

~~~bash
base=https://huggingface.co/Xenova/bge-reranker-base/resolve/280bcc27a84e0b898c251e06fddb25171bd9b101
mkdir -p .rag-models/bge
curl -fL "$base/tokenizer.json" -o .rag-models/bge/tokenizer.json
curl -fL "$base/onnx/model_int8.onnx" -o .rag-models/bge/model_int8.onnx
uv sync --locked --extra rerank
RAG_RERANKER_DIR=.rag-models/bge uv run --locked --extra rerank uvicorn enterprise_rag.api.main:create_app --factory --host 127.0.0.1
~~~

## API 演示

以下调用使用 .env 中 `course-demo` 的令牌。将其读入本地环境变量 `RAG_BEARER_TOKEN`，例如在 Bash 或 Zsh 中运行 `read -rs RAG_BEARER_TOKEN` 后输入令牌。

~~~bash
curl -fsS http://127.0.0.1:8000/healthz

curl -fsS http://127.0.0.1:8000/documents \
  -H "Authorization: Bearer $RAG_BEARER_TOKEN" \
  -F collection_id=course-demo \
  -F file=@data/samples/course_memory.pdf

curl -fsS http://127.0.0.1:8000/questions \
  -H "Authorization: Bearer $RAG_BEARER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"collection_id":"course-demo","question":"根据课程笔记，LRU 选择哪个页面？","k":5}'
~~~

答案的 `retrieval` 记录实际检索策略、候选 ID 和重排状态。开启证据审阅时，`verification` 记录每条陈述的判定、问题覆盖状态和可回读的冲突证据。答案的 `evidence[]` 包含 `source_id` 和 `locator`。用 `GET /documents/{source_id}/versions/{version_id}/units/{unit_id}` 加同一令牌读取原文。按 `[start, end)` 切片可复核引用。可在该路径后追加 `/highlight?start=…&end=…` 获取 PDF 字符框。优先使用引用的 `quote_span`，否则使用证据的 Chunk 范围。PDF 示例的 LRU 证据位于物理第 2 页。可用同一上传方式导入 `data/samples/enterprise_inventory.md`，用 `enterprise-demo` 集合与对应令牌询问盘点差异何时登记。两份材料均为本项目编写的公开演示样例，企业信息为合成数据。

- 首次发布索引返回 201。相同文档、原始字节和索引配置重复提交时返回相同的版本和索引 ID，状态码 200。上传时可传已有 `document_id` 为该文档增加修订。旧版本的引用仍能按授权读回。
- `gate` 区分同级冲突、仅剩过期资料、普通证据不足和审阅格式故障。冲突/过期资料可以回读。审阅 JSON 外层围栏可恢复，格式仍错时只重试一次；再失败不放行草稿。
- 引用由服务端绑定到本次候选证据。`support_status` 表示单条引用的支持性，组合结论在 `verification.claims` 中。`gate` 模式对证据不足、冲突或回答不完整返回 `insufficient_evidence`，并提供 `refusal_reason`。依赖故障返回 HTTP 错误和请求 ID。
- 默认每个文件最多 5 MiB，PDF 最多 100 页。保留 pypdf 的文本层，跳过空白或无文字页并报告页码。扫描件、加密 PDF 和不可信上传场景超出本地演示范围。页面旋转、几何异常或原文对齐不一致时返回 `page_only`，Markdown 返回 `text_only`。

拒答以 HTTP 200 返回 `answer_status=insufficient_evidence`；模型或数据库依赖故障则返回 HTTP 错误。主要拒答原因如下，审阅格式故障不算正确拒答：

| 原因 | 含义 |
| --- | --- |
| `no_candidates` / `no_draft` | 无可用候选 / 无生成陈述 |
| `missing_citations` / `unsupported_claims` | 缺少合法引用 / 陈述未通过支持审阅 |
| `contradictory_evidence` / `expired_evidence` | 存在冲突 / 只有过期资料，且须有真实可定位原文 |
| `incomplete_answer` | 现有答案未覆盖完整问题 |
| `review_unavailable` | 审阅格式有限重试后仍不可用，gate 不放行草稿 |

引用包含来源、版本、原文单元和字符范围 `[start, end)`。服务端将引用限制在本次 scope 和候选中，并核对内容与原文切片；按授权可读回原文，PDF 可返回字符高亮。单条引用有效不代表整条结论正确：支持性、冲突和问题覆盖仍依赖审阅模型及检索召回范围，应人工核对。[拒答实现与限制](docs/handoff/CourseRAG-evidence-v0.4.md)

## CourseRAG A–D 对照评测

022 已在 `course-rag-v0.4.1` 的 **development split** 上完成真实模型 A–D 运行：每组 120 道题（72 道可回答、48 道应拒答），未读取 holdout。运行器为每轮创建独立数据库作用域，B/C/D 共享混合检索、排序和生成；C 加支持性审阅，D 加拒答门槛。使用已启动的 PostgreSQL、声明在 `.env` 的本地模型和已核验的 BGE 文件。

~~~bash
run_id="rag-abcd-$(date -u +%Y%m%dT%H%M%SZ)"
RAG_RERANKER_DIR=.rag-models/bge UV_CACHE_DIR=/tmp/uv-cache uv run --extra rerank python -m enterprise_rag.evaluation run \
  --dataset data/course_rag/evaluation/v0.4.1 --development-export --split development \
  --groups A B C D --run-id "$run_id"
uv run --locked python -m enterprise_rag.evaluation summarize "runs/$run_id"
~~~

第一条命令保存配置、逐例记录、指标和失败说明。若任一组遇到模型、数据库或重排故障，运行器仍保存各组结果并以非零状态退出。第二条命令无需数据库和模型即可重算。公开开发集的实际结果见 [022 A–D 报告](docs/evaluation_runs/022-rag-abcd-schema/report.md)。该结果用于发现工程缺陷，正式毕设应另建独立测试集并进行人工复核。

### 022 归档评测数字（development）

下表来自 022 归档运行 `rag-abcd-schema-local-20261216` 和 `rag-abcd-schema-strong-20261217`，数据集 `course-rag-v0.4.1`，**全部为 development split**；本任务没有重跑模型。每组 120 题，代码提交为 `637ac9c`，本地 Chat 为 Ollama `qwen3.5:9b`，强模型 D 为 OpenAI-compatible `deepseek-chat`。

| 组 | Chat 模型 | 回答正确率（72 可答） | 正确拒答（48 应拒答） | 拒答原因正确 | 误拒答（72 可答） | Recall@5 / @10 | 引用支持 | 错误 / 超时 | P50 / P95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | `qwen3.5:9b` | 63/72（87.5%） | 28/48（58.3%） | 18/48（37.5%） | 2/72（2.8%） | 98.6% / 100% | 69/69（100%） | 0 / 0 | 4506 / 8391 |
| B | `qwen3.5:9b` | 61/72（84.7%） | 23/48（47.9%） | 17/48（35.4%） | 1/72（1.4%） | 98.6% / 100% | 68/68（100%） | 0 / 0 | 5080 / 8287 |
| C | `qwen3.5:9b` | 61/72（84.7%） | 23/48（47.9%） | 17/48（35.4%） | 1/72（1.4%） | 98.6% / 100% | 68/68（100%） | 0 / 0 | 21587 / 48323 |
| D | `qwen3.5:9b` | 60/72（83.3%） | 43/48（89.6%） | 29/48（60.4%） | 4/72（5.6%） | 98.6% / 100% | 66/66（100%） | 0 / 0 | 21587 / 48322 |
| D（强模型） | `deepseek-chat` | 57/72（79.2%） | 47/48（97.9%） | 45/48（93.8%） | 2/72（2.8%） | 98.6% / 100% | 62/62（100%） | 0 / 0 | 1866 / 3156 |

回答正确率以 72 道可回答题为分母；正确拒答和拒答原因准确率以 48 道应拒答题为分母；误拒答以 72 道可回答题为分母。引用支持率只统计可由 gold 规则判定的陈述。B/C/D 复用部分工作，延迟是实际测量阶段之和。两轮均为 development 运行，不能替代 holdout、人工复核或生产 SLA。[022 运行报告](docs/evaluation_runs/022-rag-abcd-schema/report.md) · [本地指标](docs/evaluation_runs/022-rag-abcd-schema/local/metrics.json) · [强模型指标](docs/evaluation_runs/022-rag-abcd-schema/strong/metrics.json)

本地 D 相比本地 C 多正确拒答 20/48 题，同时可回答题正确数少 1/72、误拒答多 3/72；强模型 D 的拒答表现更高，但其提供方和模型版本不同。以上差异只描述这次小型 development 运行，不能作因果或泛化结论。旧版 10 题运行仍保留在 [历史报告](docs/evaluation_runs/course-dev-20261120/report.md)，不应与本表直接比较。其他历史开发结果：EnterpriseAgent E0/E1 成功任务分别为 1/4、4/4（[报告](docs/evaluation_runs/enterprise/enterprise-dev-20261120/report.md)）；E1/E2 为 4/6、5/6（[可靠性报告](docs/evaluation_runs/enterprise/enterprise-reliability-20261120/report.md)）；V1.0 固定端到端用例 11/11、恢复 6/6（[发布验收](docs/evaluation_runs/release/v1.0.0/report.md)）。这些小样本仅用于相应历史功能验收，不能外推总体效果或生产性能。E0/E1/E2 的分组与路由归属见 [EA-032 canonical 主链路](docs/enterprise/ea-032-canonical-mainline.md)。

可选 Ragas 在独立环境中复核既有回答，记录附加审阅用量。该命令只接受本机 Ollama，评分单列。运行前用实际目录替换示例中的 `runs/<运行ID>`。

~~~bash
uv run --locked --project tools/ragas python tools/ragas/faithfulness.py --run 'runs/<运行ID>' --group B --question os-lru --output 'runs/<运行ID>/ragas.json'
~~~

## 容器模式

默认 Compose 只启动数据库。`api` profile 可同时启动容器化 API。若之前已在宿主机使用模型地址索引数据，可为容器使用独立 `RAG_APP_ID` 并重新导入对应资料。Embedding 的访问地址参与索引指纹。

~~~bash
RAG_APP_ID=enterprise-rag-container docker compose --profile api up -d --build
~~~

容器默认使用 `host.docker.internal:11434` 连接 Ollama。Linux 上需配置容器可达的 Ollama 地址。可分别设置 `RAG_CONTAINER_CHAT_BASE_URL` 和 `RAG_CONTAINER_EMBEDDING_BASE_URL`，OpenAI 默认使用官方 HTTPS API。基础 profile 适合向量或 RRF 路径，V1.0 双应用配置见部署指南。

## 测试

使用独立的本地测试数据库。设置 `RAG_TEST_DATABASE_URL` 为已初始化的应用连接串。运行企业数据库测试时另设 `ENTERPRISE_TEST_READER_URL`，使用测试库中的只读账号。测试数据通过随机应用 ID 隔离。默认测试不调用模型服务。启用真实模型验收前，确认 .env 的模型配置指向预期的本地或已授权端点。

~~~bash
uv run --locked pytest tests/unit
uv run --locked --extra course --extra agent pytest -m 'not live'
RAG_RUN_LIVE=1 RAG_RERANKER_DIR=.rag-models/bge uv run --locked --extra rerank pytest -m live -o log_cli=true -o log_cli_level=INFO
~~~

真实模型回归覆盖基础问答、混合重排、PDF 坐标、组合证据、冲突和问题覆盖。CourseRAG 另有数据库及界面回归。应用日志可通过 Python 日志配置启用 `enterprise_rag` 的 INFO 级别，记录请求 ID、耗时、状态和可得 Token 数。[V0.4 交接与实测](docs/handoff/V0.4.md)

## 项目文档

- [离线演示实跑输出与限制](docs/rag_offline_demo.md)
- [总体规划](PROJECT_PLAN.md)
- [架构与代码目录](docs/architecture.md)
- [开发路线图与验收门槛](docs/roadmap.md)
- [数据与证据契约](docs/data_design.md)
- [CourseRAG 与 EnterpriseAgent 评测协议](docs/evaluation.md)
- [EnterpriseAgent canonical 主链路与模块归属](docs/enterprise/ea-032-canonical-mainline.md)
- [开源调研与许可证](docs/open_source_references.md)
- [开发与交接规范](docs/development_workflow.md)
