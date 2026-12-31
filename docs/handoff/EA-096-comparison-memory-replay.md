# EA-096 比较—记忆—失败报告联动回查交接（离线合成）

- 任务卡：EA-096
- 分支：`sol/ea-096-comparison-memory-replay`
- 基准：`origin/main` = `e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`（开工 `HEAD` 与 `origin/main` 一致；本地 `main` 引用仍为陈旧祖先 `16680d4`，未改动）
- 依赖：EA-095F2（已合并归档于基准）
- 范围：仅新增离线合成专项测试、演示章节、文档契约与交接记录；未改产品代码、后端、权限、依赖、数据、历史证据、holdout 或公开数据集；EA-036 继续暂缓；未合并、未推送。

## 1. 本阶段实际实现

### 任务项逐项对应

| 任务项 | 实际处理 | 证据 |
| --- | --- | --- |
| 1. 复用 083F 的 AppTest + 进程内 FastAPI 及合成工具三轮 | 新增 `tests/unit/test_comparison_memory_replay.py`，复用 `test_requery_comparison.RequeryHarness`：首轮 `2026-06-01` 华南销售汇总；次轮 `2026-06-02` 华南 C300 业务概览在 `inventory_timeout` 下生成部分报告；恢复后第三轮同范围重新提交成功。 | 新测试 `test_apptest_comparison_memory_replay_across_failure_report`；`RequeryHarness` / `_submit` |
| 2. 加载记忆并建立有效比较，从第三轮实际点击查看前日销售依据，核第一轮唯一销售调用/章节/数据、比较清空 | 先显式点击“加载记忆”一次，再在比较下拉选首轮建立有效比较（0 笔、+3 件、¥180.00）；随后真实点击“查看前日销售依据”，核“会话记录”切到首轮、比较选择清除、旧差额消失、`查看单次调用依据` 唯一选项且焦点为 `0`、章节焦点落在“销售汇总”、首轮 SQL 证据/章节/查询参数/业务数据一致。 | 新测试“Load memory once ... click the earlier-day source button”段落 |
| 3. 按可见记忆卡内容与来源标签定位第二轮，核失败审计与零库存证据，不能显示旧差额或旧定位 | 用 `_memory_card` 按“情景记忆”卡内容（`SALES_SECOND_TEXT`、`POLICY_PASSAGE`，不含 `STOCK_C300_TEXT`）、状态标签（`PARTIAL_INVENTORY_STATUS`）、商品标签（`SKU_CAPTION_C300`）与来源标签（`业务概览 · 2026-06-02 · 华南 · 已加载窗口第 2 条 · 其他运行`）唯一定位部分卡，点击卡内“定位来源运行”；核 `FAILURE_AUDIT_TEXT`、`缺少依据：库存快照`、无库存章节/无 `/inventory/C300` 依据 JSON/无“安全库存对比”，旧差额与旧定位焦点均不显示，并复用 `_assert_no_stale_focus`。 | 新测试 `partial_card` 定位与断言段落 |
| 4. 再选第三轮和第一轮复现 +3 件与 +180 元，核后日按钮只定位第三轮，不能误跳同日失败记录 | 从部分报告在“会话记录”选回第三轮、再选首轮复现 0 笔、+3 件、¥180.00；当前为第三轮时点击“查看后日销售依据”，核仍停留第三轮、比较选择保留、焦点只落在第三轮销售章节（部分轮键缺席）；再从首轮选择第三轮并点击“查看后日销售依据”，核切换到第三轮而非同日失败的第二轮，比较选择清除且旧差额消失。 | 新测试“Select round 3 ... later-day button”两段 |
| 5. 每跳核请求方法、路径和次数，对照三份报告深快照及工具、规划器、记忆读写增量，区分测试取证与界面请求，导航只准既有只读刷新 | 每次下拉/按钮/定位后断言 `_window_requests == _expected_window(thread_id)`（3 次只读 GET）；“加载记忆”额外 1 次 `GET /agent/memories`；阶段内所有 UI 请求仅 GET 且路径在白名单内，记忆请求恰 1 次；三份报告 `copy.deepcopy` 深快照与最终 API 报告逐份相等；`_work_snapshot` 基线 `puts=3/thread_posts=1/resumes=0/planner=5/tools=8/attempts=8/runs=3` 全程不变；`_memory_api` 前后相等且无记忆写方法；直连 `_runs`/`_memory_api` 取证断言不写入 `http_log`。 | 新测试请求核对、`saved_reports`、`phase_start` 与最终审计段落 |
| 6. 若遇真实缺陷先留证反馈，不绕过按钮或改产品；演示写可操作步骤及局限 | 全程经真实 AppTest 按钮/下拉与进程内 FastAPI 路由；未改产品代码；静态核对未发现需改产品的缺陷（运行期待同版 CI 实跑确认）。在 `docs/enterprise_agent_demo.md` 新增“比较—记忆—失败报告联动回查（EA-096）”章节，写明 6 步可操作步骤与局限，并在 `tests/unit/test_demo_docs_contract.py` 增加契约测试。 | `docs/enterprise_agent_demo.md`、`test_demo_docs_contract.py::test_demo_describes_comparison_memory_replay` |

### 已完成

- 新增 `tests/unit/test_comparison_memory_replay.py`（离线合成联动专项，覆盖三轮、比较、来源导航、记忆定位失败报告、后日按钮不误跳、请求/增量/深快照核对）。
- 新增演示章节与文档契约测试。
- 新增本交接记录。

### 未完成 / 待验证

- 本地无预置环境：无 `.venv`，系统 `python3` 为 3.13.13 且未安装 `pytest` / `streamlit` / `langgraph`；按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。专项、083F/094F3/095F2 回归与同版非 live 双 job 均未本地实跑，交同版 CI。
- 真实浏览器与真实服务未验证；本卡仅覆盖离线合成 AppTest 与进程内路由。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_comparison_memory_replay.py::test_apptest_comparison_memory_replay_across_failure_report`。
- 夹具：`RequeryHarness`（继承 `OverviewFailureHarness` → `ComparisonHarness` → `DemoHarness`）→ `TestClient(create_enterprise_app(...))` + `httpx.Client.request` 重定向到进程内 FastAPI；仅模型规划器、业务工具、RAG 边界与 Redis 限流为合成替身。
- 三轮提交：`_submit` → 工作台 `生成报告` → `PUT /agent/threads/{thread}/runs/{run}` → `SessionService` → LangGraph 四角色流程；`RequeryTools.inventory_timeout` 注入 `ToolFailure("inventory_timeout")`。
- 比较与来源导航：`show_sales_comparison` 按钮 `on_click=_queue_sales_source_navigation` → 下次 `show_thread_runs` 开头 `_consume_sales_source_navigation`；跨报告时 `_clear_evidence_state()` 清比较选择与旧焦点，再写入目标 `trace-call-{hash}` / `section-focus-{hash}`。
- 记忆定位：`show_memory` 卡内“定位来源运行” → `_set_memory_locate_intent` → `show_thread_runs` 的 `_consume_memory_locate_intent` → `_clear_evidence_state()` 并切换 `会话记录`。
- 只读刷新：每次重绘经 `GET /agent/session`、`GET /agent/threads`、`GET /agent/threads/{thread}/runs`；“加载记忆”额外 `GET /agent/memories?include_inactive=true&thread_id=...`。

## 3. 技术决策

- **复用 083F 夹具而非新建 mock**：直接继承 `RequeryHarness` 与既有 `_submit`/`_memory_card` 思路，保持三轮业务参数、合成工具与真实路由/记忆存储一致，避免另造一套替身。
- **用“可见内容 + 来源标签”唯一定位记忆卡**：同时核对卡片内容（销售/制度文本、库存文本有无）、报告状态标签、商品范围标签与窗口序位/当前选中标签，避免按内部 ID 或卡片顺序猜测。
- **后日按钮同时覆盖同报告与跨报告两种路径**：当前为第三轮时点击“查看后日销售依据”验证同报告定位且保留比较选择；从首轮选择第三轮再点击验证跨报告跳转落在第三轮而非同日失败的第二轮。
- **深快照 + 增量 + 请求日志三重核对**：`copy.deepcopy` 三份报告、`_work_snapshot` 执行计数、`_memory_api` 内容与 `http_log` 方法/路径共同证明导航/比较/记忆只读且不产生业务或记忆写入；直连取证与 UI 请求分列。
- **不改产品**：任务卡限定仅扩离线演练、演示与交接；未发现需先改产品的静态缺陷，运行期行为交同版 CI 确认。
- 以上工程决策由 AI 按任务卡作出；未改变后端接口、权限或依赖。

## 4. 运行与测试

环境：工作树无预置 `.venv`；系统 `python3` 为 3.13.13，未安装 `pytest` / `streamlit` / `langgraph`。按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。以下为实际执行的静态检查；运行测试交同版 CI。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基准核对 | `git rev-parse HEAD`、`git rev-parse origin/main`、`git rev-parse main` | `HEAD=e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`、`origin/main=e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf` 一致；本地 `main=16680d4` 为陈旧祖先，未改动 |
| 语法编译 | `python3 -m py_compile tests/unit/test_comparison_memory_replay.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 累计空白检查 | `git diff --check`、`git diff --check e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`；新文件另做行尾空白/制表符/CRLF 检查 | 均无空白错误，退出码 0 |
| 新增行敏感形状扫描 | 对新增/修改行扫描 `sk-`、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥标记、`xox` 令牌、凭据赋值与 UUID 形状 | 命中数：0（详见第 8 节） |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_comparison_memory_replay.py` |
| 083F / 094F3 / 095F2 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py tests/unit/test_comparison_source_navigation.py` |
| 比较/定位/记忆/演示契约相关回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_sales_comparison.py tests/unit/test_memory_report_status.py tests/unit/test_demo_docs_contract.py` 等 |
| 同版非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑，skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，所有 AppTest 与回归均未本地实跑；不声明本地测试通过。
- 新测试依赖同版 Streamlit AppTest 的重绘、`on_click`/`on_change` 与 `app.container` 行为；需同版 CI 实跑确认。
- 记忆卡正文会保留第三轮库存摘要，页面整页文本同时包含历史记忆面板与当前报告；测试已按“当前章节/依据 JSON/来源标签”区分，未用整页文本判断库存依据是否清除。
- 未做真实浏览器验证；未验证真实服务、真实模型、真实网络超时或公开集/holdout。
- 本地 `main` 引用落后于 `origin/main`；只以卡面基准与 `origin/main` 为准，未合并或推送。
- 036、产品代码、后端、权限、依赖均未改动。

## 6. 后续接手

1. 阅读 `tests/unit/test_comparison_memory_replay.py` 的三轮夹具、`_memory_card` 定位与“加载记忆 → 比较 → 前日导航 → 记忆定位部分报告 → 后日导航”顺序。
2. 在已备环境运行专项，再运行 083F/094F3/095F2 与比较/记忆/演示契约回归，最后运行非 live 全量，分列 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版非 live 双 job 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 新增 EA-096 离线联动专项测试、演示章节、文档契约测试、交接记录与静态语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码或运行命令；范围与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |

## 8. 回执（对技术负责人信件逐项）

1. **三轮复用 083F**：复用 `RequeryHarness` 与合成工具，首轮华南前日销售、次轮后日 C300 两次 `inventory_timeout` 部分报告、第三轮同范围重新提交成功；报告级断言覆盖唯一销售调用/章节/数据、两次失败审计与无库存依据、第三轮独立证据/执行标识。
2. **加载记忆并建立有效比较 → 前日按钮**：显式点击“加载记忆”一次后选首轮建立有效比较；真实点击“查看前日销售依据”后核首轮唯一销售调用/章节/数据与比较清空。
3. **记忆定位失败报告**：按可见卡片内容 + 状态/商品/来源标签唯一定位部分卡并点击“定位来源运行”；核失败审计、零库存证据、旧差额与旧定位不显示。
4. **复现差额与后日按钮**：第三轮与首轮复现 +3 件、+180 元；同报告与跨报告两种后日按钮路径均只定位第三轮，不误跳同日失败的第二轮。
5. **请求/增量/深快照/取证分列**：每跳核对方法/路径/次数（3 次只读 GET；加载记忆额外 1 次）；阶段内无写方法、无业务/记忆增量；三份报告深快照与记忆 API 前后一致；直连取证不进入 `http_log`。
6. **未绕过按钮、未改产品；演示含步骤与局限**：演示章节已写入可操作步骤与局限；静态核对未发现需改产品的缺陷，运行期结论待同版 CI。
7. **CI 可见性**：本地无预置环境，专项、083F/094F3/095F2 回归、非 live 全量与双 job 均未本地实跑，均标“未核实”，交同版 CI；skip 不计通过。
8. **敏感形状扫描**：新增/修改行扫描密钥/凭据与 UUID 形状，命中数 0（只报命中数）。
9. **真实浏览器与服务**：未验证，如实标注。
