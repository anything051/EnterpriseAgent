# EnterpriseAgent 本地演示

EnterpriseAgent 使用合成的青禾公司业务快照 `qh-2026-06-v1`。分析员可查询销售、库存、仓库制度或三源汇总；制度查阅角色只可查看制度。V0.6 工作台把报告保存在当前令牌与角色的会话中，并通过 `/agent/threads` 使用 LangGraph 四角色受控流程。

V1.0 容器环境请按 [独立部署与恢复指南](deployment.md) 启动，再使用本页的任务和来源回查步骤。

## 证据口径与未验证边界

本页只描述 EnterpriseAgent 本地合成演示，不引用或改写 CourseRAG 022 的 A–D development 指标，也不报告成功率、准确率或延迟结论；两类口径不可直接比较。比例型数字同时给出分母；本页只有固定查询匹配比（2/2、1/1），没有评测百分比或耗时指标。

| 口径 | 演示数字/样例 | 来源 | 等级 | 未验证边界 |
| --- | --- | --- | --- | --- |
| 固定合成快照 | 2026-06-01 华东返回 2/2 条匹配订单（2 笔返回/2 笔匹配），合计 12 件、¥1,450.00；A100 在库 18 件、预留 5 件、可用 13 件（13 = 18 - 5）。2026-06-02 华南返回 1/1 条匹配订单，合计 6 件、¥480.00；B200 在库 7 件、预留 2 件、可用 5 件（5 = 7 - 2）。制度时限 24 小时 | `migrations/enterprise_agent/005_business_snapshot.sql`、`data/enterprise_agent/demo/inventory.json`、`data/samples/enterprise_inventory.md` | 合成固定样例，非评测统计 | 本卡未启动真实 PostgreSQL、模型、库存服务或浏览器重跑 |
| 三分钟按钮流程 | 按钮名称与前置条件来自当前 UI 源码，由文档契约测试锁定 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py` | 代码/文档契约核对 | 真实浏览器布局、滚动与窄屏体验未核实 |
| 断网工作台回归 | 使用内存 HTTP 替身与合成 planner/tools/store；测试通过数见交接记录 | `tests/unit/test_workbench_reconcile.py`、`tests/unit/test_workbench_resume.py`、`tests/unit/test_workbench_scenarios.py` | 断网合成替身 | 不代表真实模型、真实网络超时、真实 PostgreSQL/Redis/库存服务或部署结果 |

## 配置与启动

1. 按 [主项目启动说明](../README.md#本地启动) 配置 `.env`、PostgreSQL、Chat 和 Embedding。本地配置示例使用 Ollama 的 `qwen3.5:9b` 与 `nomic-embed-text:latest`；本卡未重跑真实模型，Chat 模型仍需支持原生工具调用。
2. 分别生成 `ENTERPRISE_DB_READER_PASSWORD`、`ENTERPRISE_ANALYST_TOKEN`、`ENTERPRISE_VIEWER_TOKEN`。将只读密码和数据库端口填入 `ENTERPRISE_READER_URL`。制度索引默认使用 `RAG_DATABASE_URL`，可用 `ENTERPRISE_RAG_DATABASE_URL` 指向独立的已迁移数据库。
3. 运行 `docker compose up -d --wait`。空数据卷会自动加载合成销售快照和只读账号。已有数据卷应手动应用迁移。下列命令从 `.env` 中读取配置，数据库必须是本地演示实例。再次执行会幂等补齐快照并设置指定的只读账号密码。

~~~bash
set -a
. ./.env
set +a
docker compose exec -e ENTERPRISE_DB_READER_PASSWORD -T db psql -v ON_ERROR_STOP=1 -U rag_owner -d enterprise_rag < migrations/enterprise_agent/005_business_snapshot.sql
~~~

从 V0.5 升级时，对已有数据卷应用会话迁移，再启动企业 API。空数据卷会自动应用 `006_agent_state.sql`。企业 API 首次启动会在专用 schema 初始化 LangGraph 检查点表。独立的 `ENTERPRISE_RAG_DATABASE_URL` 也需要应用此迁移。

~~~bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U rag_owner -d enterprise_rag < migrations/enterprise_agent/006_agent_state.sql
~~~

在仓库根目录开三个终端，分别启动库存 HTTP 服务、业务 API 和 Streamlit。若启用了本地 BGE 重排，在三条 `uv run` 命令都加 `--extra rerank`。

~~~bash
uv run --locked --extra agent uvicorn enterprise_rag.apps.enterprise_agent.tools.inventory:create_inventory_app --factory --host 127.0.0.1 --port 8003
~~~

~~~bash
uv run --locked --extra agent uvicorn enterprise_rag.apps.enterprise_agent.api:create_enterprise_app --factory --host 127.0.0.1 --port 8002
~~~

~~~bash
uv run --locked --extra agent streamlit run src/enterprise_rag/apps/enterprise_agent/ui.py --server.address 127.0.0.1 --server.port 8502
~~~

## 三分钟演示

以下按钮均为当前 Streamlit 工作台的真实按钮，前置条件不可省略。演示使用固定合成快照；预期数字来自上表，不把本页当作真实服务或真实模型的重跑记录。

1. **0:00–0:40 前置与首轮报告**：打开 [业务工作台](http://127.0.0.1:8502)，在侧栏“访问令牌”输入分析员令牌，确认身份为“分析员”。点击侧栏“载入演示制度”，等待出现“演示制度已可检索。”；没有会话时可先点击“新建会话”，不点击时首次“生成报告”也会自动创建会话。在“分析任务”区确认“任务类型”为“业务概览”，“问题”保留默认值，“销售日期”为 `2026-06-01`、“区域”为“华东”、“商品”为 `A100`，再点击“生成报告”。预期出现“业务报告”和“已完成”：2/2 条匹配订单、12 件、¥1,450.00；A100 在库 18 件、预留 5 件、可用 13 件；制度证据显示 24 小时时限。
2. **0:40–1:20 同线程第二轮**：保持侧栏“当前会话”不变，再次选择“业务概览”，将问题改为“核对 2026-06-02 华南销售与 B200 库存，并引用盘点差异制度。”，选择“销售日期” `2026-06-02`、“区域”为“华南”、“商品”为 `B200`，点击“生成报告”。预期“会话记录”出现两条历史且第二轮自动选中；固定快照返回 1/1 条匹配订单、6 件、¥480.00，B200 在库 7 件、预留 2 件、可用 5 件，制度时限仍为 24 小时。
3. **1:20–2:10 证据双向定位**：在“会话记录”选中第二轮。在“工具调用链”的“查看单次调用依据”中依次切换 SQL、库存 HTTP 和制度文档，核对“对应依据”及“数据快照 qh-2026-06-v1”。在报告章节点击“定位对应调用”，在调用依据处点击“定位对应章节”，确认双向定位不会新增运行。制度依据处点击“读取完整原文单元”，核对可读回原文。
4. **2:10–2:40 按需读取记忆**：滚动到“记忆（只读）”，点击“加载记忆”；只有显式点击后才会请求当前身份的会话记忆。若出现可定位来源，点击“定位来源运行”，确认回到对应历史运行且不触发新提交、恢复或记忆写入。
5. **2:40–3:00 收尾与故障口径**：说明演示数据为合成固定快照，不是 CourseRAG A–D 评测结果。若 API 进程在任务运行中退出，重启服务后用原令牌打开原会话，选择未完成记录并手动点击“继续任务”；已提交的成功工具结果会复用，原模型、工具和时间预算仍有效。若提交结果不明，页面只做只读核对，不自动重提或恢复，详见下一节。

## 重复提交、只读核对与手动继续

**服务端契约**：`POST /agent/threads` 创建会话；`PUT /agent/threads/{thread_id}/runs/{run_id}` 提交任务，`run_id` 由客户端生成。幂等键是“同一线程 + 同一 `run_id` + 同一载荷”，不是“相同任务文本”：

- 同一 `run_id`、同一载荷重放时复用已有运行，不新建运行；已有报告直接返回，不重新规划、执行工具或重复写记忆。未完成运行可能继续既有检查点，工作台不会因 PUT 结果不明自动重放或恢复。
- 同一 `run_id` 对应不同载荷时返回 `409 thread_conflict`，不覆盖已有任务。
- 同一线程存在未完成运行时，不同 `run_id` 也返回 `409 thread_conflict`；完成后不同 `run_id` 才创建新运行。
- `GET /agent/threads/{thread_id}/runs` 只读；`POST /agent/threads/{thread_id}/runs/{run_id}/resume` 由工作台在用户点击“继续任务”时调用，已完成运行重复恢复返回同一报告。

**工作台行为**：点击“生成报告”会生成新的 `run_id`。若 PUT 发生网络错误、5xx 或 2xx 空体/坏 JSON，页面进入“本次提交核对”，只通过 `GET .../runs` 只读核对，不自动重新提交或恢复：

- 核对到 `completed`、`partial`、`denied` 或 `report_incomplete`：定位原运行并释放挂起，不新建运行。
- 核对到 `incomplete`：禁止新提交；需要继续时由用户手动点击“继续任务”。
- 核对到 `not_found`、`mismatch` 或 `reconcile_failed`：保留安全阻断，只提供“刷新核对”或“放弃本次提交”，不展示历史报告当作本轮结果。
- “放弃本次提交”仅停止本地核对，不能取消服务端可能已开始的执行；若服务端实际已创建运行，之后重新提交可能产生重复任务。需要另开路径时可点击侧栏“新建会话”。

## 断网合成验证

不启动 PostgreSQL、Ollama、库存服务或网络，使用项目现有缓存运行文档契约与合成工作台回归：

~~~bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q \
  tests/unit/test_demo_docs_contract.py \
  tests/unit/test_workbench_reconcile.py \
  tests/unit/test_workbench_resume.py \
  tests/unit/test_workbench_scenarios.py
~~~

需要复核全部非 live 用例时，使用离线缓存并分别列出通过、跳过与失败；缺少测试数据库导致的 skip 不计为通过：

~~~bash
UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
~~~

断网路径验证的是文档、真实 UI 组件树和内存 HTTP/服务替身；真实浏览器、真实网络超时、真实 PostgreSQL/Redis/模型/库存服务、live 用例及同版双 job CI 仍未核实。

## 接口与回查

接口文档在 [本地 API 文档](http://127.0.0.1:8002/docs)。`POST /agent/tasks` 保留 V0.5 单智能体 E1 对照；V0.6 主线使用上一节的会话路由。两种入口都接受 `overview`、`sales`、`inventory` 与 `policy` 四种任务。

会话访问同时依赖原角色和原令牌，更换令牌后历史会话不再可访问。V0.6 保留最近三条同会话任务概要，供角色理解上下文，任务的显式日期、地区和商品继续决定实际工具范围。工作流只重试明确的暂时性错误。依赖故障时显示已核验的证据及缺失来源。

## 复现 E0/E1

运行时需已启动 PostgreSQL、本机 Ollama 和库存 HTTP 服务。评测自行启动两个隔离的 ASGI 应用，共用同一任务、模型、预算和合成快照。E0 只开放 SQL/API，E1 同时开放制度检索。也可在两条命令加 `--extra rerank` 复现实测配置。

~~~bash
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate run --run-id enterprise-dev-local
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate summarize runs/enterprise/enterprise-dev-local
~~~

评测保存配置、逐例响应、来源回查结果、指标和失败说明。授权阻断单列。没有模型用量的样本保留为缺失值。常规测试使用独立的测试数据库，分别设置 `RAG_TEST_DATABASE_URL` 与 `ENTERPRISE_TEST_READER_URL`。[案例与判分依据](../data/enterprise_agent/evaluation/v0.5.0/cases.json)

## 复现 E1/E2 与故障对照

~~~bash
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate_reliability run --run-id enterprise-reliability-local
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate_reliability summarize runs/enterprise/enterprise-reliability-local
~~~

固定故障包含一次库存超时和始终返回无效数据。关闭重试组仅执行两条故障任务。运行真实模型时仍由本机库存服务提供正常结果。[故障清单](../data/enterprise_agent/evaluation/v0.6.0/faults.json)
