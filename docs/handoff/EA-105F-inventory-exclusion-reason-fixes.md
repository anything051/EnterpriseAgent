# EA-105F 库存排除原因退修交接（离线合成）

- 任务卡：EA-105F（依赖 EA-105-inventory-exclusion-reasons；EA-105 候选 `a9da1e2821302a49366d8b242fe24486e07bb511` 技术退修，不合并）
- 分支：`sol/ea-105f-inventory-exclusion-reason-fixes`
- 基准核对：开工 `git rev-parse HEAD` = `a9da1e2821302a49366d8b242fe24486e07bb511`，与卡面 `base:` 一致；工作树开工干净。
- 父链（核对时）：`a9da1e2821302a49366d8b242fe24486e07bb511`（EA-105 候选）→ `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（main，EA-104）→ `53e6dd46cc7985922f94253b5aba8fb04a12ca48`（EA-103F）→ `4ba64f4e517537ecb08bce7368b3a7d57df58e0b`（EA-103）→ `b910c178a8ede6469d9f65cbd9f7a63103df1b6e`（EA-102）→ `f43b85142c1b93458a3f3f2a1e1ae0d124817f97`（EA-101F）。
- 退修依据：任务卡引用 `coordination/ea/messages/20270101T150640Z-EA-105-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内交接、测试、文档落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`，并新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送；未本地提交（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成退修改动、测试、文档、交接与静态/轻量自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

1. **修复退修项 1（Fake 参数形状）**：`test_apptest_scope_coverage_failure_reasons_and_readonly` 将运行列表改为 `runs={"thread-a": runs}` 传入 `FakeWorkbenchAPI`，避免 `self.threads` 用列表构造字典键；保留记忆、报告深快照、只读与逐条原因断言。
2. **修复退修项 2（AppTest 拆分与切换核对）**：将 `test_apptest_scope_coverage_failure_reasons_reorder_eviction_switch_roles` 拆为四个独立测试：
   - 重排/移出/切会话测试只用原 fake：先核对同 SKU 两种原因在初始位置（第 1、3 条），再将同一批保留记录真实重排，核对原因随新位置变化（第 2、4 条）且旧位置不再出现；随后移出失败记录并核对记录/原因消失、表格与计数；最后切到 `thread-b`，核对切换前后会话选项、选中项、对应 `GET /agent/threads/thread-b/runs` 非空、只读无额外写入/记忆请求，以及旧原因与旧位置不残留。
   - 单项可信、冲突优先、受限角色拆为各自独立测试，避免后创建的 AppTest 覆盖原 `httpx.Client.request` 导致切换会话落到错误 fake。
3. **修复退修项 3（静态发现：矛盾状态分类）**：`_inventory_scope_failure_reason` 改为先排除矛盾报告，再复用严格双超时判定；新增 `_inventory_scope_report_contradicts`，只读既有字段、不重复解析证据：
   - 按 `agents/sessions.py` 的 missing 与 present 互斥语义：`partial` 却 `stop_reason` 为 `done`/`permission_denied` 或无证据、声明缺失工具却有对应来源证据/成功审计/章节、`completed` 却声明缺失工具或 `stop_reason != done`、结构不合法等，优先返回“待核对”。
   - 合法缺其他工具（如缺 `sales_summary` 但保留库存成功证据、成功审计与库存章节）不判矛盾，返回“结果不完整”。
   - 保留单次超时（“结果不完整”）与严格双超时（“该次库存连续超时”）区别、原有计数、来源位置与冲突优先；仅改原因分类，不改后端或解析次数。
4. **测试与文档**：白名单测试保留 `partial_other` 反例并改为期待“待核对”，新增真实缺销售保留库存成功、缺项却有成功审计、缺项却有对应证据、`partial` 却 `done`、`completed` 却 `missing_evidence` 等用例；演示文档与契约同步矛盾判定、EA-105F 退修测试与 CI/静态发现区分。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_inventory_comparison(runs, current_run_id=...)` 在遍历同范围记录时，对绑定但未通过严格核验的记录调用 `_inventory_scope_failure_reason(report, task)`，写入 `scope["failed"]` 的 `(position, sku, reason)`；`_inventory_scope_details` 使用白名单模板 `{sku}（第 {position} 条：{reason}）` 渲染。
- 判定链：`_inventory_scope_failure_reason` → `_valid_report_shape` → `_inventory_scope_report_contradicts`（仅读 `status`/`stop_reason`/`missing_tools`/`evidence`/`audit`/`sections`）→ `_inventory_requery_notice`（复用 EA-097F 严格双超时条件）。
- 测试入口：`tests/unit/test_inventory_snapshot_comparison.py`（纯函数白名单、解析次数、只读、重排/移出/切会话、单项、冲突、受限角色）与 `tests/unit/test_demo_docs_contract.py`（文档契约）。

## 3. 技术决策

- 采用“按工具映射证据来源/成功审计/章节”的互斥检查（复用既有 `TOOL_EVIDENCE_SOURCE` 与 `TOOL_NAMES`），而不是一概禁止缺项报告出现库存证据；避免把合法的“缺销售但库存成功”误判为矛盾（AI 工程决定，依据 `agents/sessions.py` 的 `missing = required - present` 与 `status = partial if evidence else incomplete`）。
- 矛盾判定优先于严格双超时判定，确保矛盾报告不会被误归为“该次库存连续超时”或“结果不完整”；不新增证据解析调用，保持单份报告一次解析。
- 测试拆分独立 AppTest，避免 `monkeypatch.setattr(httpx.Client, "request", fake)` 的全局覆盖在同一测试内串用 fake；重排/移出/切会话仅使用原 fake。

## 4. 运行与测试

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `HEAD = a9da1e2821302a49366d8b242fe24486e07bb511` 与卡面一致；开工工作树干净 |
| `py_compile`（ui.py 与两个测试文件） | 退出 0 | Python 3.13.13 |
| 轻量静态提取逻辑检查 | `LOGIC_CHECK_OK 10` | 仅用 AST 提取改动函数做离线合成断言，不等价 AppTest/真实依赖 |
| `git diff --check` | 退出 0 | 最终交付前执行 |
| 新增行敏感形状扫描 | 命中数 0 | 最终交付前执行，回执只报命中数 |
| 本地 pytest | 未验证 | 无预置 `.venv`，`streamlit` 缺失；按卡面未建/未装/未同步、未裸 `uv run`，交同版 CI |
| 同版非 live 双 job | 未在本地验证 | 任务卡载明 EA-105 终审证据：CI #370 `test` 164590004341 非 live 1519 过、2 失败、5 未选、3 警告；`release-containers` 164590004046 认证 6/6；EA-105F 修复后的 CI 结果待 runner 推送后确认 |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态/轻量检查 |

### CI 发现与静态发现区分

- **CI #370（EA-105 候选，任务卡载明，未在本地复跑）**：`test` job 164590004341 非 live 1519 过、2 失败、5 未选、3 警告；失败点对应退修项 1（Fake 运行列表参数形状）与退修项 2（同一测试内多 AppTest 覆盖 `httpx.Client.request` 导致 `thread-b` 实为 `thread-a` 数据）；`release-containers` 164590004046 认证 6/6。
- **静态发现（EA-105F 退修项 3）**：审阅 `_inventory_scope_failure_reason` 时发现对矛盾状态处理不全，原白名单测试 `partial_other` 声明缺 `sales_summary` 却保留销售成功审计、SQL 证据和销售章节，仍被归为“结果不完整”；本卡已改为“待核对”，并补充真实缺销售保留其他工具成功的部分报告为“结果不完整”。
- EA-105F 修复后的 CI 结果尚未产生（未核实，交 runner 推送后同版 CI 与固定 SHA 终审）。

## 5. 问题与风险

- 本地无预置环境，pytest 专项与回归均未本地实跑，不声明本地通过；若 CI 暴露真实链路缺陷将保留失败输出与状态证据反馈、不放宽断言。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 轻量逻辑自检仅验证提取的判定函数，不等价于 AppTest 或真实依赖集成；AppTest 与文档契约须由 CI 实跑确认。
- 原因是对历史记录的只读分类，不推断故障、不建议自动重试，也不代表当前缺货或服务状态。
- 未做真实浏览器、真实模型、真实库存服务或外部服务验证；未运行公开集或 holdout。
- 沙盒未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节与 `ui.py` 中 `_inventory_scope_failure_reason`、`_inventory_scope_report_contradicts`、`_inventory_comparison` 的 `failed_records` 段，再对照 `tests/unit/test_inventory_snapshot_comparison.py` 的白名单与拆分后的 AppTest。
2. 在已备环境运行专项、EA-104/103F/097F、历史与销售回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把缺销售但保留库存成功的部分报告再补入销售成功审计，观察原因从“结果不完整”变为“待核对”；把严格双超时报告改为 `stop_reason=done`，观察原因变为“待核对”；在重排测试中交换两条 A100 记录，观察原因位置随列表位置同步变化。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡完成 Fake 参数修复、AppTest 拆分与切换核对、矛盾状态原因分类修复、测试与文档契约更新、本交接及静态/轻量自查 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：`ui.py` 新增 `_inventory_scope_report_contradicts` 并在 `_inventory_scope_failure_reason` 中优先处理矛盾状态（含声明缺项却有对应成功审计/证据/章节、`partial` 却 `done`、`completed` 却 `missing_evidence` 或声明缺项等），合法缺其他工具保留库存证据不判矛盾；`test_inventory_snapshot_comparison.py` 修正 Fake 参数为 `{"thread-a": runs}`，将单项/冲突/受限角色拆为独立 AppTest，重排移出与切会话只用原 fake 并核对切换前后选项、选中项、对应 runs GET、只读与旧原因残留，补充同 SKU 多种原因按新位置变化及矛盾/合法缺项用例；同步 `docs/enterprise_agent_demo.md` 与 `test_demo_docs_contract.py`；新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档。
- **证据（测试输出与关键数字）**：基准 `a9da1e2821302a49366d8b242fe24486e07bb511` 一致；`py_compile` 退出 0；`git diff --check` 退出 0；新增行敏感形状扫描命中数 0；轻量静态提取逻辑检查 `LOGIC_CHECK_OK 10`。CI #370 证据来自任务卡（EA-105 候选：`test` 164590004341 非 live 1519 过、2 失败、5 未选、3 警告；`release-containers` 164590004046 认证 6/6）；EA-105F 修复后 CI、本地 pytest、同版非 live 双 job、真实浏览器/模型/服务未验证（未核实，交同版 CI，skip 不计通过）。
- **候选完整 SHA / 父链 / 累计 diff 清单**：候选完整 SHA 由 runner 自动暂存提交产生（未核实）；父提交 `a9da1e2821302a49366d8b242fe24486e07bb511`（EA-105 候选），其父链见文首；对 main `f8ec6c42681caf96bb17e95f4f857056ea9cec1d` 累计 diff 清单：`docs/enterprise_agent_demo.md`、`docs/handoff/EA-105-inventory-exclusion-reasons.md`、`docs/handoff/EA-105F-inventory-exclusion-reason-fixes.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`、`tests/unit/test_inventory_coverage_replay.py`、`tests/unit/test_inventory_snapshot_comparison.py`。
- **风险与未核实项**：本地 pytest 未执行（无预置 `.venv`、`streamlit` 缺失，未建/未装/未同步、未裸 `uv run`）；EA-105F 修复后 CI 可见性待 runner 推送后确认；协调信不在工作树内；轻量静态提取检查不等价于 AppTest/真实依赖；未做真实浏览器、模型或外部服务验证；沙盒未本地提交，候选完整 SHA 未核实。
