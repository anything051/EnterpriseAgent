# EA-048 演示连贯演练交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-048-demo-rehearsal`
基准：`a74a63a`（完整 40 位 SHA 见最终回执）
范围：新增 `tests/unit/test_demo_rehearsal.py` 与本交接；修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；未修改产品代码、依赖、锁文件、迁移、配置、原始种子或历史归档；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成演练测试、文档口径修正、契约同步、回归实测、扫描与交接；用户确认任务方向与红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **新增演示连贯演练测试**：`tests/unit/test_demo_rehearsal.py` 共 3 项，复用 EA-043 的进程内真实鉴权、路由、线程所有权、`SessionService`、LangGraph 图、临时 SQLite 与 `AppTest`；仅模型、业务工具和外部 RAG 入库为合成替身，且工具返回的销售/库存/制度值由固定种子只读解析，不预置整段 HTTP 报告。
- **按 047F 按钮顺序演练**：覆盖分析员登录、载入演示制度、新建会话、首轮销售（2026-06-01 华东）、次轮业务概览（2026-06-02 华南 / C300）、切换制度查阅再返回、证据双向定位、读取完整原文单元、显式加载记忆并定位回首轮销售，以及重绘不重复提交。
- **核查阅身份两种条件**：空白查阅身份下无“当前会话”且不显示分析员数据；已有本人会话时先以查阅身份新增两条仓库制度运行，再切回时只显示本人会话与两条记录，不显示分析员销售/库存/调用链。修正指南中一概“当前会话为空”的假设。
- **只读对账固定种子**：直接解析 `migrations/enterprise_agent/005_business_snapshot.sql` 的插入行（不执行迁移脚本），按日期地区汇总核出 2026-06-01 华东 2 笔 / 12 件 / ¥1,450.00、2026-06-02 华南 1 笔 / 6 件 / ¥480.00，并明确全快照共 5 笔，避免把筛选后的订单数写成快照总分母；独立核 `inventory.json` 的 C300 可用 10（11 - 1）与制度原文 24 小时。
- **核对工具参数与只读交互**：断言实际工具参数为销售日期/地区、库存 C300、制度 `discrepancy`；证据定位、原文读取、记忆加载与来源跳转均不新增 PUT、规划、工具执行、resume 或记忆写入；保留 EA-043 原夹具文件不变并通过回归。
- **文档与契约同步**：`docs/enterprise_agent_demo.md` 修正快照分母和查阅身份口径，并把演练测试加入离线回归命令；`README.md` 同步命令；`tests/unit/test_demo_docs_contract.py` 锁定新口径、两种查阅条件与演练测试入口。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例与真实时长。

## 2. 入口和调用链

1. 卡面专项与单条离线复现命令（使用本机已准备缓存）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_demo_rehearsal.py
   ```

2. 文档与工作台回归命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_demo_docs_contract.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_workbench_reconcile.py \
     tests/unit/test_workbench_resume.py \
     tests/unit/test_workbench_scenarios.py
   ```

3. 非 live 全量命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

4. 调用链：`AppTest.from_file(ui.py)` → 真实 Streamlit 组件与按钮回调 → `httpx.Client.request` 仅重定向到进程内 `TestClient` → `create_enterprise_app` 真实鉴权、线程路由、`SessionService` 与 `CoordinatedRun` 图 → `DemoPlanner` / `DemoTools` 合成边界 → 临时 `SQLiteMemoryStore` → 真实报告/证据/记忆渲染。
5. 关键函数与文件：
   - 种子只读解析：`_snapshot_rows`、`_aggregate_sales`、`_inventory_items`、`_policy_passage`、`_policy_source_text`。
   - 合成边界：`DemoRAG.ingest`、`DemoPlanner.__call__`、`DemoTools.execute`、`DemoTools.policy_source`、`DemoHarness`。
   - 三个测试：`test_seed_snapshot_reconciles_demo_numbers_read_only`、`test_apptest_demo_rehearsal_buttons_seed_values_and_blank_viewer`、`test_apptest_viewer_existing_own_session_shows_two_runs_without_analyst_data`。
   - 文档：`README.md` 的离线回归命令、`docs/enterprise_agent_demo.md` 的“证据口径与未验证边界”“三分钟演示”“断网合成验证”。

## 3. 技术决策

- **只读解析 SQL 而非执行迁移**：用正则提取 `005_business_snapshot.sql` 的 INSERT 行并独立聚合，避免启动 PostgreSQL 或执行迁移脚本；替代方案是执行 SQLite/psql 迁移，但不符合断网、只读与卡面约束。AI 按任务卡执行。
- **工具替身数据来自种子**：`DemoTools` 的销售、库存与制度值由固定种子解析，测试同时锁定种子对账和 UI 路径；未用预置 HTTP 报告绕过真实图与路由。AI 提议。
- **两种查阅身份分别建模**：空白查阅身份断言没有“当前会话”且无分析员数据；已有本人会话用两条仓库制度运行验证只显示本人记录。文档随之修正，不改产品语义。AI 按任务卡执行。
- **保留 043 原夹具**：不修改 `tests/unit/test_workbench_api.py`，通过导入其 harness/helper 复用，确保原夹具回归可独立复现。AI 按任务卡执行。
- **缺陷口径**：未发现需单报的产品缺陷；本轮修复的是 047F 指南中的两处文档口径问题（把筛选订单数写成快照分母、把查阅身份一概写成当前会话为空）。

## 4. 运行与测试

环境：macOS ARM64，Python 3.11.15（uv 离线环境），`UV_CACHE_DIR=/tmp/uv-cache`；未启动 PostgreSQL、Ollama、Redis、库存服务或浏览器。`.venv` 由已准备缓存创建，不提交。

| 命令 | 退出码 | 结果 | 说明 |
| --- | --- | --- | --- |
| 卡面原命令 `uv run pytest -q tests/unit/test_demo_rehearsal.py` | 2 | 未进入测试收集 | 本机沙盒默认缓存 `~/.cache/uv` 不可写，失败于缓存初始化；非测试失败，runner 环境按已准备缓存执行 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_demo_rehearsal.py` | 0 | `3 passed in 2.15s` | 卡面专项（已准备缓存） |
| 文档契约 + 演练专项 | 0 | `13 passed in 2.16s` | `test_demo_docs_contract.py` 与 `test_demo_rehearsal.py` |
| 文档 + 工作台 5 文件回归 | 0 | `41 passed in 14.09s` | 文档契约、演练、核对、恢复、场景 |
| `tests/unit/test_workbench_*.py` | 0 | `71 passed in 22.60s` | 7 个工作台测试文件，含 043 原夹具 |
| 非 live 全量（首次） | 1 | `1 failed, 684 passed, 40 skipped, 5 deselected, 10 subtests passed in 71.00s` | 既有 CourseRAG AppTest 15 秒超时，与本轮改动无关 |
| 既有超时用例单独复跑 | 0 | `1 passed in 0.89s` | `test_streamlit_login_streaming_citations_and_refusal` |
| 非 live 全量（最终） | 0 | `685 passed, 40 skipped, 5 deselected, 10 subtests passed in 37.48s` | 40 个 skip 均因未配置迁移后测试数据库；5 个 deselected 为 live；skip 不计通过 |
| `git diff --check` | 0 | 无输出 | 补丁格式检查通过 |
| 敏感形态累计扫描 | 0 | 0 命中 | 覆盖 `s`/`k` 凭据前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、32 位以上长十六进制；扫描最终 diff 与新增文件 |

### 脱敏预期/实际对照（单条离线复现命令）

| 检查项 | 预期（脱敏） | 实际（脱敏） |
| --- | --- | --- |
| 全快照订单总数 | 5 笔 | 解析 5 行，匹配 |
| 2026-06-01 华东销售聚合 | 2 笔 / 12 件 / ¥1,450.00 | 匹配，且不写成全快照总分母 |
| 2026-06-02 华南销售聚合 | 1 笔 / 6 件 / ¥480.00，订单商品 C300 | 匹配，B200 不属于该组 |
| C300 库存 | 在库 11、预留 1、可用 10 | 匹配（11 - 1 = 10） |
| 制度原文 | 24 小时内登记差异 | 匹配 |
| 制度入库按钮 | `POST /agent/demo/policy` 返回 201，载荷为制度原文 | 匹配 |
| 首轮/次轮工具参数 | 销售日期与地区、C300、`discrepancy` | 匹配 |
| 空白查阅身份 | 无“当前会话”，无分析员数据；越权 404/401/拒绝 | 匹配 |
| 已有本人会话 | 显示本人 1 个会话与 2 条记录，无分析员数据 | 匹配 |
| 证据定位与原文 | 双向定位成功、原文 GET 200，无新增提交/规划/工具/恢复 | 匹配 |
| 记忆显式读取与回首轮 | 仅点击后 1 次 GET，定位回首轮，无新增写入/提交/规划/恢复 | 匹配 |
| 脱敏 | 令牌、内部标识、长哈希不出现在渲染文本 | 匹配（`_assert_no_leak`） |
| 浏览器、真实服务、时长 | 不测量 | 未核实 |

## 5. 问题与风险

- 本卡只改测试、文档、契约与交接，未改产品代码或原始种子；未发现需单报的产品缺陷。
- 卡面原命令在本机沙盒因默认 uv 缓存不可写而未进入测试；使用已准备缓存 `UV_CACHE_DIR=/tmp/uv-cache` 后通过。runner 需在已准备缓存环境中执行卡面命令。
- 非 live 首次出现既有 CourseRAG AppTest 偶发超时（与 EA-040/043/044/045/046/046F/047F 记录一致），单跑与最终全量均通过；本轮未修改无关用例。
- 40 个 skip 来自缺少迁移后的测试数据库，不能计为通过；5 个 deselected 为 live。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与真实三分钟时长。
- runner 推送后的同版双 job、候选提交 SHA、初审与固定 SHA 终审尚未发生。

## 6. 后续接手

1. 阅读顺序：`tests/unit/test_demo_rehearsal.py` 的种子只读解析 → `DemoRAG` / `DemoPlanner` / `DemoTools` → 两个 `AppTest` 用例；再对照 `docs/enterprise_agent_demo.md` 的三分钟演示与断网合成验证、`tests/unit/test_demo_docs_contract.py` 的新断言。
2. 复现：先在已准备缓存下跑卡面专项，再跑 5 文件文档/工作台回归与 7 个 `test_workbench_*.py`，最后跑非 live 全量并分列通过、跳过、失败。
3. 适合用户亲自做的小改动：在真实浏览器按三分钟脚本走一遍空白与已有查阅会话；在真实服务环境验证 C300 库存与 24 小时制度原文；runner 推送后核对同版双 job 与候选 SHA。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增 3 项演示连贯演练与种子只读对账测试、修正文档口径与契约、同步 README 命令、专项/工作台/非 live 实测、扫描、`git diff --check` 与本交接 | 仓库 diff、本文件与测试输出 |
| 用户已亲自完成 | 仅确认任务范围与红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与协作规范 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现；真实浏览器/服务验证；核对推送后同版双 job 与双审 | 待办 |

## 8. 回执信息

- 分支：`sol/ea-048-demo-rehearsal`
- 基准短 SHA：`a74a63a`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA）：`a74a63a` ← `5d2953e` ← `dea2f62` ← `1a8d2bd` ← `6514662` ← `c98fa15` ← `b4d4c00`
- 候选提交：待 runner 敏感扫描后自动提交并推送，本地未提交、未推送、未合并 `main`
- diff 清单：修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `tests/unit/test_demo_rehearsal.py`；新增 `docs/handoff/048-demo-rehearsal.md`
- 未验证边界：真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实时长、同版双 job CI、runner 自动提交后的候选 SHA 与初审/终审流程
