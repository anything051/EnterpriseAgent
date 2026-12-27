# EnterpriseAgent 本地演示

EnterpriseAgent 使用合成的青禾公司业务快照 `qh-2026-06-v1`。分析员可查询销售、库存、仓库制度或三源汇总；制度查阅角色只可查看制度。V0.6 工作台把报告保存在当前令牌与角色的会话中，并通过 `/agent/threads` 使用 LangGraph 四角色受控流程。API 默认开启记忆，但工作台只在点击“加载记忆”后读取展示；任务执行中的记忆上下文由服务端独立读取。

V1.0 容器环境请按 [独立部署与恢复指南](deployment.md) 启动，再使用本页的任务和来源回查步骤。

## 证据口径与未验证边界

本页只描述 EnterpriseAgent 本地合成演示，不引用或改写 CourseRAG 022 的 A–D development 指标，也不报告成功率、准确率或延迟结论；两类口径不可直接比较。本页只给出固定查询的聚合计数与全快照订单总数（全快照 5 笔；2026-06-01 华东筛选命中 2 笔，2026-06-02 华南筛选命中 1 笔），不计算评测比率，也没有评测百分比或耗时指标。

| 口径 | 演示数字/样例 | 来源 | 等级 | 未验证边界 |
| --- | --- | --- | --- | --- |
| 固定合成快照 | 销售汇总是按销售日期和地区聚合的字段，全快照共 5 笔订单；2026-06-01 华东筛选命中 2 笔（聚合订单数 2 笔，不是全快照总分母）、销售件数 12、销售额 ¥1,450.00；2026-06-02 华南筛选命中 1 笔（聚合订单数 1 笔，不是全快照总分母）、销售件数 6、销售额 ¥480.00，该日该地区实际订单商品为 C300。库存是独立查询：A100 在库 18、预留 5、可用 13（13 = 18 - 5）；C300 在库 11、预留 1、可用 10（10 = 11 - 1）；B200 在库 7、预留 2、可用 5（5 = 7 - 2）。制度时限 24 小时。销售数字是聚合结果，不是界面返回的订单明细，也不是评测比率。 | `migrations/enterprise_agent/005_business_snapshot.sql`、`data/enterprise_agent/demo/inventory.json`、`data/samples/enterprise_inventory.md` | 合成固定样例，非评测统计 | 本卡未启动真实 PostgreSQL、模型、库存服务或浏览器重跑 |
| 三分钟按钮流程 | 按钮名称、首轮销售汇总、次轮业务概览、制度查阅权限切换、记忆显式读取与来源跳转来自当前 UI 源码，由文档契约测试锁定 | `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py` | 代码/文档契约核对 | 真实浏览器布局、滚动、窄屏体验与真实模型耗时未核实 |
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

以下按钮均为当前 Streamlit 工作台的真实按钮，前置条件不可省略。时间轴是**三分钟排练预算**，不是实跑时长承诺；真实模型和本地服务可能更慢。演示使用固定合成快照；预期数字来自上表，不把本页当作真实服务或真实模型的重跑记录。正常演示使用健康服务，不注入故障。

建议从侧栏“新建会话”开始；若沿用已有会话，则按下面两轮描述重新选择参数并分别提交，避免把旧任务误当本轮结果。

1. **0:00–0:35 前置与首轮“销售汇总”**：打开 [业务工作台](http://127.0.0.1:8502)，在侧栏“访问令牌”输入分析员令牌，确认身份为“分析员”。点击侧栏“载入演示制度”，等待出现“演示制度已可检索。”。点击“新建会话”（若沿用已有会话，确认“当前会话”为本次排练所用会话）。在“分析任务”区将“任务类型”选为“销售汇总”，问题使用销售汇总默认值或“汇总 2026-06-01 华东销售。”，选择“销售日期” `2026-06-01`、“区域”为“华东”，点击“生成报告”。预期出现“业务报告”和“已完成”，只有“销售汇总”章节：订单数 2 笔（筛选命中 2 笔；全快照共 5 笔，不是全快照总分母）、销售件数 12、销售额 ¥1,450.00。首轮不展示库存；若另行引用 A100 库存，必须标注为独立库存快照参考（在库 18、预留 5、可用 13），不能写成本次销售汇总的返回字段。
2. **0:35–1:10 同线程第二轮“业务概览”**：保持侧栏“当前会话”不变，将“任务类型”改为“业务概览”，问题填写“核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。”，选择“销售日期” `2026-06-02`、“区域”为“华南”、“商品”为 `C300`，点击“生成报告”。预期“会话记录”出现两条历史且第二轮自动选中；第二轮包含“销售汇总”“库存快照”“仓库制度原文”三章。销售汇总仍是按日期和地区聚合：订单数 1 笔（筛选命中 1 笔；全快照共 5 笔，不是全快照总分母）、销售件数 6、销售额 ¥480.00，且 2026-06-02 华南实际订单商品为 C300；C300 库存为在库 11、预留 1、可用 10；制度时限 24 小时。B200 不属于这笔华南销售订单；如需展示 B200，只能另选“库存快照”做独立库存查询（在库 7、预留 2、可用 5）。
3. **1:10–1:55 制度查阅权限切换与恢复**：在侧栏把“访问令牌”替换为制度查阅令牌。确认身份变为“制度查阅”：若该身份尚无本人会话，侧栏不显示“当前会话”；若已有本人会话，则只显示该身份自己的会话与记录（例如两条仓库制度运行），不能一概假设“当前会话为空”。无论哪种条件，原分析员会话、报告与调用记录不可见，“任务类型”只保留“仓库制度”，销售汇总、业务概览和库存快照入口不可见。不要把旧会话 ID 或销售任务当作查阅角色可执行内容；直接访问原分析员线程的运行接口应被拒绝（404）。随后重新输入分析员令牌，确认身份恢复为“分析员”，原会话和两条报告重新可见，选中第二轮仍为原报告，且没有新增运行。
4. **1:55–2:25 证据双向定位与原文**：在“会话记录”选中第二轮。在“工具调用链”的“查看单次调用依据”中依次切换 PostgreSQL 销售汇总、库存 HTTP 和仓库制度原文，核对“对应依据”及“数据快照 qh-2026-06-v1”。在报告章节点击“定位对应调用”，在调用依据处点击“定位对应章节”，确认双向定位不会新增运行。制度依据处点击“读取完整原文单元”，核对可读回原文。
5. **2:25–2:50 记忆显式读取与来源运行定位**：保持当前分析员会话，滚动到“记忆（只读）”。未点击前应显示“尚未读取”；点击“加载记忆”后才会发出 `GET /agent/memories?include_inactive=true&thread_id=<当前会话>`。在当前会话可确认来源的运行记忆上点击“定位来源运行”，确认“会话记录”跳到对应历史运行（如首轮销售）并显示原报告，不触发新提交、恢复或记忆写入；其他历史会话的记忆即使可列出，也不能跨会话定位。普通重绘不会自动发起新请求或清除已加载状态；切换会话或身份会清除已加载记忆，需要再次显式点击。
6. **2:50–3:00 收尾口径**：说明演示数据为合成固定快照，销售数字是日期/地区聚合字段，不是订单明细，也不是 CourseRAG A–D 或 EnterpriseAgent 评测比率。正常演示不停止服务、不注入故障；只读核对、报告状态差异和离线故障测试见后续小节。

## 可选加演：同线程销售比较

本加演是可选项，不改变“三分钟演示”的两轮主流程与三分钟排练预算，也不是真实服务或真实模型的重跑记录。卡面执行模型为 `deepseek-v4.1-flash`（按任务卡指定；本加演为断网合成，不调用任何模型服务）。

前置：完成“三分钟演示”第 1、2 步，当前分析员会话已有两条记录：华东 2026-06-01 销售汇总（首轮）和华南 2026-06-02 业务概览（次轮）。

1. **先核对跨区拒算**：保持“会话记录”选中华南 2026-06-02 业务概览，在“销售报告只读比较”的“选择另一条历史记录”中显式选择华东 2026-06-01 销售汇总。预期显示“销售报告比较：不出差额（地区不同（华南 / 华东），只能比较同地区）。”，不显示“差额（后日−前日）”。跨地区不生成任何差额。
2. **同线程新增第三轮**：保持“当前会话”不变，将“任务类型”改为“销售汇总”，问题填写“汇总 2026-06-01 华南销售。”，选择“销售日期” `2026-06-01`、“区域”为“华南”，点击“生成报告”。预期出现“2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。”，“会话记录”变为三条，且新提交后比较选择被清空。
3. **正向显式比较**：在“选择另一条历史记录”中显式选择华南 2026-06-02 业务概览。预期显示“比较口径：同地区 华南 · 2026-06-01 → 2026-06-02（后日减前日）。”；前日 2026-06-01 华南为 1 笔订单、3 件、¥300.00，后日 2026-06-02 华南为 1 笔订单、6 件、¥480.00，差额为订单笔数 0 笔、件数 +3 件、金额 ¥180.00；两侧均标注“对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）”。
4. **反向显式比较**：在“会话记录”切到华南 2026-06-02 业务概览，原比较选择被清空；重新显式选择华南 2026-06-01，仍按后日减前日，显示同样的 300→480 元、1→1 笔、3→6 件与 +180 元、0 笔、+3 件。
5. **章节、调用位置与库存阈值**：第二轮业务概览的库存章节与调用依据显示“安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1”，并提示“安全库存对比仅比较当前固定快照；不预测缺货、不生成采购量、不发起业务操作。”。该对比是固定快照阈值比较，不作因果归因。
6. **口径与只读边界**：比较只针对同地区日销售汇总（不按 SKU），不推断趋势、库存变化或因果关系，不发起业务请求；显示数值来自工具证据与配套摘要（摘要仅核对业务数据与原始摘要一致，不能证明来源真实，不覆盖查询参数）。比较、定位对应章节/调用和记忆定位不会重跑工具或新增 PUT、resume、记忆写入；切换运行或身份会清空比较选择；切换为制度查阅令牌后，比较区、原分析员报告与销售/库存数据均不可见。

本加演为断网合成演练，不代表真实浏览器、真实 PostgreSQL/库存服务、真实模型或同版双 job 验收。

## 重复提交、只读核对与手动继续

**服务端契约**：`POST /agent/threads` 创建会话；`PUT /agent/threads/{thread_id}/runs/{run_id}` 提交任务，`run_id` 由客户端生成。幂等键是“同一线程 + 同一 `run_id` + 同一载荷”，不是“相同任务文本”：

- 同一线程 + 同一 `run_id` + 同一载荷重放时复用已有运行，不新建运行。若 `report=null`，运行尚未生成报告，可能从既有检查点继续；若已有报告（含 `report.status=incomplete`），直接返回该报告，不重新规划或执行业务工具。
- 已有报告重放仍会调用 `_record_memory`，但记忆已存在时不重复写；若该运行的 episodic 摘要缺失，`_record_memory` 可按已保存报告补记一次。报告写入与记忆写入不是同一个原子事务，不宣称恰好一次。
- 同一 `run_id` 对应不同载荷时返回 `409 thread_conflict`，不覆盖已有任务。
- 同一线程存在 `report=null` 的运行记录时，不同 `run_id` 也返回 `409 thread_conflict`；`report.status=incomplete` 是已生成报告，不算 `report=null` 的未完成运行，之后可用新 `run_id` 提交新任务。
- `GET /agent/threads/{thread_id}/runs` 只读；`POST /agent/threads/{thread_id}/runs/{run_id}/resume` 由工作台在用户点击“继续任务”时调用。对已有报告重复恢复只返回同一报告，不重执行业务；`report=null` 才可能续跑检查点。

**报告状态与内部核对阶段不可混用**：

| 服务端事实 | 工作台内部阶段 | 行为 |
| --- | --- | --- |
| `report=null` | `incomplete` | 运行已创建但尚未生成报告；禁止新提交，只有这种情况由用户手动点击“继续任务”恢复 |
| `report.status=incomplete` | `report_incomplete` | 已有报告，但报告状态为“未取得有效结果”；定位并展示该报告，不提供“继续任务”，不能据此手动继续；需要新任务时使用新 `run_id` |
| `report.status=completed` / `partial` / `denied` | 同名阶段 | 定位并展示已有报告，不新建运行 |

**工作台行为**：点击“生成报告”会生成新的 `run_id`。若 PUT 发生网络错误、5xx 或 2xx 空体/坏 JSON，页面进入“本次提交核对”，只通过 `GET .../runs` 只读核对，不自动重新提交或恢复：

- 核对到 `report=null`（内部阶段 `incomplete`）：禁止新提交；需要继续时由用户手动点击“继续任务”。
- 核对到已有报告，即 `completed`、`partial`、`denied` 或 `report.status=incomplete`（内部阶段 `report_incomplete`）：定位原运行并释放挂起，不新建运行；后一种不能据此手动继续。
- 核对到 `not_found`、`mismatch` 或 `reconcile_failed`：保留安全阻断，只提供“刷新核对”或“放弃本次提交”，不展示历史报告当作本轮结果。
- “放弃本次提交”仅停止本地核对，不能取消服务端可能已开始的执行；若服务端实际已创建运行，之后重新提交可能产生重复任务。需要另开路径时可点击侧栏“新建会话”。

## 记忆：显式展示与服务端读取

`create_enterprise_app` 的 `enable_memory` 默认为 `True`。未注入 `memory_store` 时，SQLite 路径按 `memory_db_path` 参数 → `ENTERPRISE_MEMORY_DB_PATH` 环境变量 → `EnterpriseSettings.memory_db_path` → `runs/enterprise-memory/<app_id>.sqlite3` 解析。`SQLiteMemoryStore` 会自动创建父目录并启用 WAL；运行 API 的进程必须能创建并读写该目录及 SQLite 文件（WAL 还需要同目录写权限），否则 API 启动失败。`enable_memory=False` 时不注册 `/agent/memories` 路由。

**两条读取路径必须区分**：

- **工作台显式 GET 展示**：只有点击“加载记忆”才请求 `GET /agent/memories?include_inactive=true&thread_id=<当前会话>`。页面重绘、切换历史运行或普通交互不会自动请求；该区没有写入或删除按钮。API 按身份隔离；带当前线程时，工作记忆只对应当前会话，情景记忆和语义记忆仍属于当前身份的全部历史会话，因此界面可能显示“本人历史会话”条目，但跨会话来源没有“定位来源运行”入口。
- **任务执行中服务端读取**：提交任务时，服务端独立调用 `SessionService._memory_context`（E2）或 `/agent/tasks` 的 `memory.context`（E1），按当前问题筛选最多 8 条记忆并写入规划器载荷，不需要用户先点击“加载记忆”。任务完成并保存报告后，`_record_memory` 记录会话摘要与可抽取事实；已有 episodic 摘要不重复写，缺失时可从已保存报告补记。

**读取状态与提示**：

| 状态 | 实际请求/返回 | 工作台提示与行为 |
| --- | --- | --- |
| 禁用 | `enable_memory=False`，路由未注册，返回 404 | “记忆功能未启用或不可用。”；已有报告仍保留 |
| 空 | 200 且三层均为空 | “工作记忆：暂无与当前会话匹配的记录”“情景记忆：暂无记录”“语义记忆：暂无记录” |
| 拒绝 | 403 | “记忆读取失败：当前角色无权查看记忆。”；旧记忆内容清除，按钮变为“重试读取” |
| 令牌无效 | 401 | “记忆读取失败：访问令牌无效。” |
| 服务不可用 | 连接失败或超时 | “记忆读取失败：记忆服务暂不可用。” |

**四个边界不可混写**，详见 [EA-044 记忆上下文真实路径交接](handoff/044-memory-context.md)：

1. **可列出**：`GET /agent/memories` 返回当前身份可查看的记忆（可含失效项），不等于全部会被任务使用。
2. **实际选入**：`MemoryService.context` 按问题相关性、层级、时间和 `limit=8` 选入上下文；EA-044 合成路径中，可列出快照为工作 1 条、情景 8 条、语义 5 条（其中 2 条失效），实际选入 6 条。
3. **传入规划器**：选入项进入图状态 `memory_context`，并出现在 `data_agent` / `knowledge_agent` 的规划器载荷；EA-044 验证两次规划器载荷均与选入结果一致，`thread_history` 单独计数。
4. **真实模型是否采纳**：未核实。EA-044 使用记录型规划器替身，只证明“可列出 → 实际选入 → 传入规划器”，不证明真实模型会采纳或正确使用记忆。

**可复现的权限切换与来源跳转**：按“三分钟演示”第 3 步切换为制度查阅令牌，应看不到原分析员会话、报告及销售/概览/库存入口；切回分析员令牌后原会话和报告恢复。按第 5 步在点击“加载记忆”后，只对当前会话中可确认来源的记忆点击“定位来源运行”，应定位到对应历史运行且 PUT、resume、记忆写入计数均不增加；跨会话条目没有定位入口。

## 断网合成验证

不启动 PostgreSQL、Ollama、库存服务或网络，使用本机已按 `uv.lock` 准备的 `uv` 缓存运行文档契约、演示连贯演练与合成工作台回归。命令不要求固定缓存目录；若默认缓存目录不可写，可将 `UV_CACHE_DIR` 指向可写目录并在其中准备或复用缓存：

~~~bash
uv run --offline --locked --extra agent pytest -q \
  tests/unit/test_demo_docs_contract.py \
  tests/unit/test_demo_rehearsal.py \
  tests/unit/test_workbench_reconcile.py \
  tests/unit/test_workbench_resume.py \
  tests/unit/test_workbench_scenarios.py
~~~

`tests/unit/test_demo_rehearsal.py` 以只读方式解析 `005_business_snapshot.sql`、`inventory.json` 与制度原文，并按本页按钮顺序演练空白查阅身份与已有本人会话两种条件；输出只含脱敏的预期/实际对照，不包含令牌、UUID 或长哈希，不当作浏览器、真实服务或时长实测。同线程销售比较加演由 `tests/unit/test_comparison_rehearsal.py` 锁定：复用 EA-048 的 DemoHarness，通过真实 AppTest 与进程内 API 提交三轮任务，核对跨区拒算、两向 300→480 比较、C300 阈值与只读边界。

需要复核全部非 live 用例时，使用离线缓存并分别列出通过、跳过与失败；缺少测试数据库导致的 skip 不计为通过：

~~~bash
uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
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

## 正常演示与离线故障对照

上面的三分钟演示是正常路径：使用健康本地服务，不停止 API、数据库或库存服务，也不在真实环境制造超时、坏 JSON、权限拒绝或进程故障。故障对照只用于离线可靠性开发集：`evaluate_reliability` 启动隔离的 ASGI 应用，并按固定故障清单在库存适配器注入超时或无效数据，不应在真实演示环境执行这类故障注入。

~~~bash
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate_reliability run --run-id enterprise-reliability-local
uv run --locked --extra agent python -m enterprise_rag.apps.enterprise_agent.evaluate_reliability summarize runs/enterprise/enterprise-reliability-local
~~~

固定故障清单是 [V0.6.0 faults.json](../data/enterprise_agent/evaluation/v0.6.0/faults.json)，包含一次库存超时和始终返回无效数据；关闭重试组仅执行两条故障任务。历史实测报告见 [EnterpriseAgent E1/E2 可靠性开发集（enterprise-reliability-20261120）](evaluation_runs/enterprise/enterprise-reliability-20261120/report.md)：版本为 V0.6.0 / 数据集 `enterprise-reliability-dev-v0.6.0`，归档代码短 SHA 为 `b2f2452`。该文件是历史归档，不代表当前候选提交的重跑结果；本卡未重跑 live 模型。
