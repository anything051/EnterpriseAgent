# EA-094F 库存表单口径说明退修交接（离线合成）

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-094f-inventory-form-scope`
基线核对：`HEAD=fac8e3018d7752a7cc3aa7dfb7114da9f0f3b9b8`，`HEAD^=e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`，`origin/main=e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`；候选链 `e6c7003b → fac8e301` 一致，未动 `main`、未推送。
范围：仅修改 `tests/unit/test_inventory_form_scope.py` 并新增本交接；未改产品代码、鉴权、文档口径、依赖、锁文件、EA-036、holdout 或公开集。

## 1. 本阶段实际实现

- **统一夹具身份**：`ScenarioAPI` 用例改用 `test_workbench_scenarios` 的 `ANALYST_TOKEN` / `VIEWER_TOKEN`（此前误用 `test_workbench_api` 令牌，登录后触发 401 与 `app.error`）；080 `OverviewScopeHarness` 用例继续使用 `test_workbench_api` 的令牌。
- **去掉源码绑定**：删除对 `ui.py` 源码字符串、缩进和常量拼接的断言；改为核对 AppTest 实际渲染的 `口径说明：…` caption 值、两模式与控件是否同现、以及演示文档口径。保留无数值、无成功/取数承诺与控件位置（仅当“商品”控件存在时在表单内渲染一次）核验。
- **完整模式与角色验收**：保留销售切换，补制度（`policy`）模式；补受限角色（制度查阅）切换后无“商品/销售日期/区域”控件、无口径说明残留、全程无额外提交（仅 GET）。模式/角色往返后显式切回业务概览复核说明恢复。
- **复用 080 合成链**：新增 `OverviewScopeHarness` 用例，同一 `C300` 先 `2026-06-01 华东` 再 `2026-06-02 华南`：逐轮 GET 回读实际 `run["task"]`，对照 `tools.calls` 中 `sales_summary` 日期/区域变化、`inventory_status` 仅 `{"sku":"C300"}`，并核对两轮库存证据 `snapshot=qh-2026-06-v1`、`data`/`content_hash` 相同、`evidence_id` 不同；补库存快照提交与销售/制度/受限角色切换无额外提交。
- **未完成/待验证**：本地无预置环境，专项全实跑、080/093F2 回归、非 live 全量、双 job CI 均未本地执行，交同版 CI；runner 自动提交后的候选 SHA、推送与终审尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench`；静态说明位于 `st.form(f"task-{kind}")` 内“商品” `st.selectbox` 之后，由 `st.caption` 渲染 `OVERVIEW_FORM_SCOPE_NOTICE` / `INVENTORY_FORM_SCOPE_NOTICE`。
- 专项入口：`tests/unit/test_inventory_form_scope.py`（4 项）。
  - 前 3 项用 `ScenarioAPI` + `AppTest`：模式/制度/受限角色切换、同 SKU 改日期区域载荷、文案与文档口径。
  - 第 4 项用 080 `OverviewScopeHarness`（真实 AppTest → 进程内 FastAPI `TestClient` → bearer 鉴权/线程归属 → LangGraph → 合成 planner/tools），只替换模型、工具、RAG 与 Redis。
- 数据流：`kind` 选择静态说明；说明不读取接口/报告/记忆、不改变 `payload` 字段；库存任务 PUT 载荷仅 `kind/question/sku`，库存工具参数仅 `sku`，证据固定快照 `qh-2026-06-v1`。

## 3. 技术决策

- **身份统一**：直接复用各合成夹具自带令牌，避免跨夹具令牌混用导致的登录后错误；080 链保持其原有令牌，不弱化鉴权路径。
- **位置核验方式**：以渲染行为验证“商品控件存在 ⇔ 口径说明 caption 恰好一次”，不再绑定源码缩进/拼接字符串；实际渲染值与文档分别核对。
- **逐轮回读**：除 PUT 外，每轮 GET `/agent/threads/{id}/runs` 读取真实 `task` 与 `report.evidence`，并对照 `harness.tools.calls`，确保验证的是执行链而非仅请求体。
- **未验边界**：真实浏览器视觉布局、真实模型采纳、真实库存服务与 live 用例未验证；断网合成测试不代表线上效果。

## 4. 运行与测试

环境：工作树内无 `.venv`，系统 `python3` 为 3.13.13 且缺 `streamlit/fastapi/pytest`。按卡面硬约束未新建/安装/同步环境、未执行裸 `uv run`，未本地跑 pytest。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基线/候选链核对 | `git rev-parse HEAD HEAD^`、`git log --oneline -2` | `fac8e301` 的父提交为 `e6c7003b`，与 `origin/main` 一致 |
| 语法编译 | `python3 -m py_compile tests/unit/test_inventory_form_scope.py` | 退出码 0 |
| 累计 diff 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描（累计新增行） | `sk-` 后 16+ 字符、`ghp_`、`AKIA`、私钥形状 | 命中数 0（只报命中数） |
| 专项测试 | 未执行（无预置环境） | 未验证；交同版 CI 实跑 |
| 080 / 093F2 回归 | 未执行（无预置环境） | 未验证；交同版 CI 实跑 |
| 非 live 全量 + 双 job CI | 未执行（runner 推送后触发） | 未验证；skip 不计为通过 |

## 5. 问题与风险

- 所有 pytest 结果本地均未核实，不声明任何通过数字；需同版 CI 实际执行并分列 pass/skip/fail。
- 专项为断网合成 AppTest；真实浏览器布局、真实模型、真实库存服务与 live 行为未核实。
- 本地无预置环境是唯一阻塞；未触碰 holdout、公开集、真实数据与 EA-036。

## 6. 后续接手

1. 先读 `tests/unit/test_inventory_form_scope.py` 四个用例与 `ui.py` 表单区，再对照 `docs/enterprise_agent_demo.md` 的“商品控件口径说明”段落。
2. 在已备环境中依次运行：`pytest tests/unit/test_inventory_form_scope.py`、`pytest tests/unit/test_workbench_overview_scope.py tests/unit/test_memory_conflict_rehearsal.py`、非 live 全量；分列 pass/skip/fail。
3. 适合用户亲自做的小改动：把业务概览文案改为更明确的“不改变库存查询范围”并同步文档与测试；为制度查阅角色补一次真实点击提交后的无商品/无口径残留断言；核对 080 链中库存证据固定快照字段在真实服务返回下的口径。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 统一夹具身份、去源码绑定改核渲染值与文档、补制度/受限角色/无额外提交、复用 080 链逐轮回读 task/tools.calls/固定快照证据、语法与空白检查、敏感扫描、本交接 | 仓库 diff、本文件、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；范围与红线来自任务卡与团队约束 | 任务卡、本文件 |
| 计划用户以后完成 | 考试后按第 6 节复现并做小改动；核对 CI 双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 退修逐项回执

1. **统一夹具身份 / 去源码绑定**：已改用 ScenarioAPI 自身令牌；删除 `ui.py` 源码字符串与缩进/拼接断言；改核实际渲染 caption 与演示文档，保留无数值、无成功承诺及“商品”控件同现位置核验。
2. **完整验收**：保留销售切换，补制度模式与受限角色切换（无商品、无口径残留、无额外提交）；复用 080 `OverviewScopeHarness`，同一 `C300` 改日期与区域，逐轮 GET 回读实际 `task`，对照 `tools.calls` 销售参数变化、库存仅 `sku` 与同固定快照证据。真实浏览器/模型/库存服务未验证并已标注。

## 9. 回执信息

- 分支：`sol/ea-094f-inventory-form-scope`
- 基线/候选：`e6c7003b06fe7ea65a8ef1d42180dd9ea209accf` → `fac8e3018d7752a7cc3aa7dfb7114da9f0f3b9b8`
- 本轮 diff：修改 `tests/unit/test_inventory_form_scope.py`；新增 `docs/handoff/EA-094F-inventory-form-scope.md`
- 敏感模式扫描：累计新增行 4 类模式命中数 0
- 未验证边界：本地专项/080/093F2/非 live 全量/双 job CI、真实浏览器/模型/库存服务、live、holdout、runner 自动提交后的候选 SHA、推送与终审
