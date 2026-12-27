# EA-052 比较加演连贯演练交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-052-comparison-rehearsal`
卡面模型：`deepseek-v4.1-flash`（`effort: ultra`；本轮断网合成，未调用任何模型服务）
基准/父提交：`5be961c3`（EA-051-evidence-digest；完整 40 位 SHA 见最终回执）
范围：仅新增专项演练测试、补充演示说明与文档契约并新增本交接；未修改产品代码、种子、依赖、模型提示、存储或请求。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成演练设计、测试、文档、回归、扫描与本交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **同线程三轮真实提交演练**：新增 `tests/unit/test_comparison_rehearsal.py`，复用 EA-048 的 `DemoHarness` 与 `DemoRAG`/`DemoPlanner`/`DemoTools`，经真实 AppTest、进程内 FastAPI 路由、Bearer 认证、线程归属、`InMemorySessionStore` 与 LangGraph 流程提交三轮任务（华东 2026-06-01 销售、华南 2026-06-02 业务概览、华南 2026-06-01 销售）。未手填报告、未绕过摘要、未直接调用比较函数。
- **跨区拒算**：当前为华南 2026-06-02 业务概览时显式选择华东 2026-06-01 销售，显示“销售报告比较：不出差额（地区不同（华南 / 华东），只能比较同地区）。”，不显示差额，工作快照不变。
- **两向比较**：当前华南 2026-06-01 选华南 2026-06-02 概览，以及切到华南 2026-06-02 概览后重新选华南 2026-06-01，均显示“比较口径：同地区 华南 · 2026-06-01 → 2026-06-02（后日减前日）。”；前日 1 笔 / 3 件 / ¥300.00，后日 1 笔 / 6 件 / ¥480.00，差额 0 笔 / +3 件 / ¥180.00；两侧标注“对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）”。
- **阈值与口径**：华南 2026-06-02 业务概览显示“安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1”，并保留固定快照阈值、不预测缺货/采购、不因果归因的提示；比较区保留“不按 SKU、不推断趋势/库存变化/因果关系、不发起业务请求”的提示与摘要口径提示。
- **数据来源与摘要核对**：通过 `GET /agent/threads/{thread_id}/runs` 核对三条运行均为 `completed`，每条 SQL 证据的 `snapshot`、`query_id`、`parameters`、`data` 与 `content_hash`（`content_digest(SalesData)`）一致；库存证据为 `/inventory/C300` 且摘要一致；页面渲染的 JSON 业务数据与工具数据一致，内部标识、摘要与令牌不出现在渲染文本。
- **只读与边界**：比较、章节/调用定位、记忆加载与来源运行跳转后，`PUT`、线程创建、resume、planner、工具调用、attempt 与 run 计数均不增加，记忆 API 载荷不变；切换当前运行、切换身份或记忆跳转均清空比较选择；切换为制度查阅令牌后比较区、原报告与销售/库存数据不可见，越权访问原线程返回 404。
- **发现的测试替身缺陷与处理**：EA-048 `DemoTools` 的库存 endpoint 仍带 `?token=...`，与 EA-049F 严格契约要求的 `/inventory/{sku}` 不一致，导致 C300 阈值摘要显示“未形成肯定结论（库存接口不匹配）”。本卡未改产品代码或 EA-048 原演练文件，只在 EA-052 专用 `ComparisonTools` 子类中使用与生产工具同形的 endpoint；初始失败证据见第 4 节。
- **文档与契约**：`docs/enterprise_agent_demo.md` 保留原两轮与三分钟排练预算，新增可选“同线程销售比较”加演章节（含执行模型说明），并在断网合成验证段落列出本专项；`tests/unit/test_demo_docs_contract.py` 新增契约断言锁定原三分钟流程与可选加演口径。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实 PostgreSQL/Redis/库存服务、真实浏览器、真实模型与 live 用例。

## 2. 入口和调用链

1. 卡面专项命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_comparison_rehearsal.py
   ```

2. 断网锁定专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_comparison_rehearsal.py
   ```

3. 049F 至 051 专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_inventory_threshold.py tests/unit/test_sales_comparison.py \
     tests/unit/test_evidence_digest.py
   ```

4. 文档、原演练与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_demo_docs_contract.py tests/unit/test_demo_rehearsal.py \
     tests/unit/test_comparison_rehearsal.py tests/unit/test_workbench_*.py \
     tests/unit/test_agent_evidence_binding.py
   ```

5. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

6. 调用链：`AppTest.from_file(ui.py)` → 令牌校验 → `select_thread` / `show_thread_runs` → `show_report` → `_show_sections` / `show_tool_trace` / `_show_evidence`；提交走 `POST /agent/threads` 与 `PUT /agent/threads/{thread_id}/runs/{run_id}` → `SessionService` → `DemoPlanner` → `DemoTools` → `content_digest` → 报告保存；比较走 `show_sales_comparison` → `_sales_comparison` → `_sales_record_from_run` → `_strict_sales_evidence` → `_content_hash_error` → `tools.content_digest`。

## 3. 技术决策

- **复用 EA-048 演练而不是另起 FakeWorkbenchAPI**：直接复用 `DemoHarness` 的进程内 API、会话与 LangGraph 链路，代价是需要为华南 2026-06-01 与生产同形库存 endpoint 扩展测试子类；优点是提交、鉴权、存储、报告与摘要路径都是真实实现。
- **EA-052 专用子类修正测试替身**：不改 EA-048 原演练文件，也不放宽阈值断言；仅在 `ComparisonTools` 中将库存 endpoint 改为生产工具实际输出的 `/inventory/{sku}`，使 EA-049F/051 阈值路径可被真实演练。
- **文档只加可选加演**：不改“三分钟演示”两轮步骤与预算，不替换原有断网验证命令；新增章节明确模型、跨区拒算、两向比较、阈值与只读边界，并由文档契约锁定。
- 以上方案由 AI 提议并实现；方向、范围和红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略；使用可写缓存 `/tmp/uv-cache2`，未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面专项（精确命令） | `UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_comparison_rehearsal.py` | 2 passed，0 failed，1.49s |
| 断网锁定专项 | 见第 2 节命令 2 | 2 passed，0 failed，1.54s |
| 049F 至 051 专项 | 见第 2 节命令 3 | 120 passed，0 failed，7.19s |
| 文档/原演练/工作台回归 | 见第 2 节命令 4 | 110 passed，0 failed，28.58s |
| 非 live 全量首次 | 见第 2 节命令 5 | 807 passed，40 skipped，1 failed，5 deselected，10 subtests passed，73.05s；失败为未改动的 CourseRAG 前端流式 AppTest 超时 |
| 失败用例隔离复跑 | `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0.92s |
| 非 live 全量复跑 | 同首次命令 | 808 passed，40 skipped，0 failed，5 deselected，10 subtests passed，48.63s |
| 语法编译 | `python3 -m compileall -q tests/unit/test_comparison_rehearsal.py tests/unit/test_demo_docs_contract.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 新增/修改行：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制 | 扫描 1045 行，0 命中 |

**保留的初始失败证据**：在未使用 `ComparisonTools` 前，EA-052 演练对第二轮业务概览断言 C300 阈值时失败：

```text
AssertionError: assert '安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1' in '...'
```

页面实际显示“安全库存对比：未形成肯定结论（库存接口不匹配）。”；根因是 EA-048 测试替身 endpoint 带 `?token=`，与 EA-049F 严格 endpoint 契约不一致。处理方式见第 1、3 节，未改产品与 EA-048 原文件。

说明：非 live 全量首轮失败与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live。所有 AppTest 均为断网合成，不代表真实浏览器或真实服务验收。

## 5. 问题与风险

- EA-048 `DemoTools` 的库存 endpoint 仍带 `?token=`，本卡只在 EA-052 专用子类中改为生产同形；EA-048 原演练没有覆盖阈值结论，后续若要让原演练也覆盖阈值，需单独评估是否更新其测试替身。
- 比较仅基于固定种子与合成报告；真实 PostgreSQL 聚合、真实模型输出、真实浏览器渲染和 live 服务均未验证。
- 非 live 首轮仍出现既有 CourseRAG 流式 AppTest 偶发超时（与 EA-040 至 051 记录一致），本轮未修改无关用例。
- 比较只表示同地区日销售汇总的后日减前日，不按 SKU，不能解释为趋势、库存变化或因果；C300 安全库存对比仅基于固定快照。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后双 job、初审与固定 SHA 终审以 runner 与审查回执为准。

## 6. 后续接手

1. 先读 `tests/unit/test_comparison_rehearsal.py` 的 `ComparisonTools`/`ComparisonHarness`、主演练用例与 `docs/enterprise_agent_demo.md` 的“可选加演：同线程销售比较”，再对照 `ui.py` 的 `show_sales_comparison`、`_sales_comparison`、`_sales_record_from_run` 与 `_inventory_threshold_result`。
2. 复现：先跑卡面专项，再跑 049F 至 051、文档/原演练/工作台回归，最后跑非 live 全量并分列通过、跳过与失败。
3. 适合用户亲自做的小改动：在真实浏览器按三分钟脚本走完后按可选加演走一遍；在真实服务环境核对 C300 阈值与跨区拒算；runner 推送后核对同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增 EA-052 同线程比较演练测试与文档契约、补充可选加演说明、保留初始失败证据、完成专项/049F-051/工作台/非 live 实测、扫描、`git diff --check` 与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现演练、在真实浏览器/服务环境复核，并核对推送后同版双 job 与双审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-052-comparison-rehearsal`
- 基准短 SHA：`5be961c3`（EA-051-evidence-digest；完整 40 位 SHA 见最终回执）
- 父链（短 SHA）：`5be961c3`（EA-051）← `ef898263`（EA-050）← `7832b198`（EA-049F）← `8bfc5fce`（EA-049）← `c70b61ff`（EA-048）← `a74a63aa`（EA-047F）← `5d2953eb`（EA-047）← `dea2f625`（EA-046G）
- 候选提交：待 runner 敏感扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_comparison_rehearsal.py`；新增 `docs/handoff/EA-052-comparison-rehearsal.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、真实模型输出、live 用例、同版双 job CI、runner 自动提交后的候选 SHA 与初审/固定 SHA 终审
