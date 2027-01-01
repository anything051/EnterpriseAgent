# EA-105F2 库存排除原因二次退修交接（离线合成）

- 任务卡：EA-105F2（依赖 EA-105F；EA-105F 候选 `ffbdd2c5033f67f41bb7d858ef7ad2338139c576` 技术退修，不合并）
- 分支：`sol/ea-105f2-inventory-exclusion-reason-fixes2`
- 基准核对：开工 `git rev-parse HEAD` = `ffbdd2c5033f67f41bb7d858ef7ad2338139c576`，与卡面 `base:` 一致；工作树开工干净。
- 父链（核对时）：`ffbdd2c5033f67f41bb7d858ef7ad2338139c576`（EA-105F 候选）→ `a9da1e2821302a49366d8b242fe24486e07bb511`（EA-105）→ `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（main，EA-104）。
- 退修依据：任务卡引用 `coordination/ea/messages/20270101T160924Z-EA-105F-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内交接、测试、文档落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`，并新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送；未本地提交（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成退修改动、测试、文档、交接与静态/轻量自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现（区分 CI 失败与静态发现）

### 1.1 CI 失败修复（退修项 1）

- 失败点：`tests/unit/test_demo_docs_contract.py:1000` 仍断言“仅当 EA-097F 严格条件确认该次库存恰有同组第 1、2 次 `inventory_timeout` 失败”，而 `docs/enterprise_agent_demo.md:407` 已改为“仅在无矛盾的部分报告中，EA-097F …”。
- 修复：契约断言同步为正文措辞，明确“无矛盾的部分报告”前提；正文补充“严格双超时：”限定，保留原“非复用、无库存证据、无库存章节且停止原因/重试计数一致”全部条件；逐条核对后续断言，仅同步新增措辞，未删减原语义。

### 1.2 静态发现修复（退修项 2）

- 问题：`_valid_report_shape` 不校验内层类型，`_inventory_scope_report_contradicts` 中 `source_type not in sources`（`sources` 为集合）在 `evidence.source_type` 为列表时抛 `TypeError`，`step.get("tool") in missing_set`（`missing_set` 为集合）在成功审计 `tool` 为字典时抛 `TypeError`。
- 修复：证据内层先判 `source_type` 为字符串再查集合；成功审计先判 `tool` 为字符串再查 `missing_set`，非字符串按异常记录保守判矛盾并返回“待核对”；`missing_tools` 亦先判字符串再构造集合。未改变正常字符串记录的既有判定。

### 1.3 静态发现修复（退修项 3）

- 问题：声明缺库存（`missing_tools` 含 `inventory_status`）却有非 `api` 来源证据携带库存 `endpoint` 或 `on_hand` 等库存字段时，EA-097F 的 `_inventory_requery_notice` 会因 `_has_inventory_evidence` 拒判连续超时，但原矛盾检查只按 `TOOL_EVIDENCE_SOURCE` 的来源类型比对，可能回落为“结果不完整”。
- 修复：仅在 `inventory_status` 缺失时复用既有 `_has_inventory_evidence(evidence)` 判冲突，命中即返回“待核对”；不重复解析证据。保留合法缺销售且有库存证据（“结果不完整”）、单次超时（“结果不完整”）、严格双超时（“该次库存连续超时”）正例。

### 1.4 测试与文档

- `tests/unit/test_inventory_snapshot_comparison.py`：新增纯函数用例覆盖 `evidence.source_type` 为列表、成功审计 `tool` 为字典、非 `api` 来源携带库存 `endpoint` / `on_hand` 字段四类“待核对”反例及三类正例；新增离线合成 AppTest，验证同窗 B200/C300 正常记录仍可用、无 `app.exception`/`app.error`、四条异常记录均显示“待核对”且不回显原始类型值、endpoint、证据标识或工具名，全程只读 GET。
- `docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`：同步无矛盾前提、严格双超时条件、内层类型异常与非 `api` 库存证据冲突说明及 EA-105F2 测试覆盖说明。

## 2. 入口和调用链

- 入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_inventory_comparison(runs, current_run_id=...)` 对绑定但未通过严格核验的记录调用 `_inventory_scope_failure_reason(report, task)`，写入 `scope["failed"]` 的 `(position, sku, reason)`；`_inventory_scope_details` 使用白名单模板 `{sku}（第 {position} 条：{reason}）` 渲染。
- 判定链：`_inventory_scope_failure_reason` → `_valid_report_shape` → `_inventory_scope_report_contradicts`（仅读 `status`/`stop_reason`/`missing_tools`/`evidence`/`audit`/`sections`，缺库存时复用 `_has_inventory_evidence`）→ `_inventory_requery_notice`（复用 EA-097F 严格双超时条件）。
- 测试入口：`tests/unit/test_inventory_snapshot_comparison.py`（纯函数与 AppTest）、`tests/unit/test_demo_docs_contract.py`（文档契约）。

## 3. 技术决策

- 决策（AI 提议）：只做最小定点修复，不改 `_valid_report_shape` 的对外校验口径，也不放宽 EA-097F；在矛盾检查内先验字符串再查集合，异常类型一律保守归“待核对”，避免异常中断窗口对照与原因渲染。
- 决策（AI 提议）：非 `api` 库存证据冲突仅在缺 `inventory_status` 时复用 `_has_inventory_evidence`，避免影响“合法缺销售但保留库存证据”的正例。
- 决策（AI 提议）：本地无预置环境，按卡面硬约束不建/不装/不同步、不裸 `uv run`；完整测试交同版 CI 实跑，未本地通过不冒充通过。

## 4. 运行与测试（CI 与静态发现分列）

### 4.1 上轮 CI 证据（任务卡提供，本地未核实）

- 基准候选 `ffbdd2c5033f67f41bb7d858ef7ad2338139c576` 同版 CI #371：`test` job `164617761938` 非 live 1523 过、1 失败（`tests/unit/test_demo_docs_contract.py:1000`）、5 未选、3 警告；`release-containers` job `164617762242` 认证 6/6。上轮两例与四轮演练已过。

### 4.2 本卡静态/轻量自查（本地实跑）

- `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_snapshot_comparison.py tests/unit/test_demo_docs_contract.py`：退出 0。
- `git diff --check f8ec6c42681caf96bb17e95f4f857056ea9cec1d..`：退出 0（见回执）。
- 新增行常见敏感形状扫描：命中数 0（见回执，只报命中数）。
- 轻量静态提取逻辑检查：`LOGIC_CHECK_OK 8`（仅验证 `_inventory_scope_report_contradicts` 相关提取逻辑，不等价于 pytest / AppTest）；文档新增契约短语存在性检查 `DOC_CONTRACT_PHRASES_OK 5`。

### 4.3 未验证项

- 本地 pytest、专项 AppTest、104/103F/097F、历史、销售及文档回归：未执行（系统 Python 缺 `pytest`/`streamlit`/`fastapi`，无预置 `.venv`，按硬约束未建/未装/未同步、未裸 `uv run`）。
- 本卡修复后同版非 live 双 job（`test` + `release-containers`）与固定 SHA 终审：未核实，交 runner 推送后 CI。
- 真实浏览器、真实模型、真实库存服务与外部服务：未验证；未运行公开集或 holdout。

## 5. 问题与风险

- 本地无预置环境，pytest 专项与回归均未本地实跑，不声明本地通过；若 CI 暴露真实链路缺陷将保留失败输出与状态证据反馈、不放宽断言。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 轻量静态提取检查不等价于 AppTest 或真实依赖集成；AppTest 与文档契约须由同版 CI 实跑确认。
- 原因是对历史记录的只读分类，不推断故障、不建议自动重试，也不代表当前缺货或服务状态。
- 沙盒未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节与 `ui.py` 中 `_inventory_scope_failure_reason`、`_inventory_scope_report_contradicts`，再对照 `tests/unit/test_inventory_snapshot_comparison.py` 新增的纯函数与 AppTest。
2. 在已备环境运行专项、EA-104/103F/097F、历史与销售回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把缺库存报告的销售证据 `source_type` 改为列表，观察原因从“结果不完整”变为“待核对”且界面无异常；在缺库存报告的 `evidence` 中追加一条 `source_type="sql"` 且 `data={"on_hand": 18}` 的证据，观察原因变为“待核对”；把合法缺销售报告中的库存证据改为非 `api` 但带库存字段，观察其从“结果不完整”变为“待核对”。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡同步 CI 失败契约与正文、修复内层类型集合判断异常、缺库存时复用库存证据判冲突、补充纯函数与 AppTest、更新文档、本交接及静态/轻量自查 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：`ui.py` 在 `_inventory_scope_report_contradicts` 中先验字符串再查集合（`evidence.source_type`、成功审计 `tool`、`missing_tools`），异常类型保守返回“待核对”；仅在缺 `inventory_status` 时复用 `_has_inventory_evidence` 判冲突。`test_inventory_snapshot_comparison.py` 新增两类内层类型反例、两类非 `api` 库存证据反例及三类正例，并新增同窗 AppTest 验证正常记录可用、无异常、无原值泄漏。`test_demo_docs_contract.py` 与 `docs/enterprise_agent_demo.md` 同步无矛盾前提、严格双超时条件、内层类型异常与非 `api` 库存证据说明。新增本交接。未改后端、请求、写入、控件、缓存、权限、canonical E2 业务语义、评分或历史归档。
- **证据（测试输出与关键数字）**：基准 `ffbdd2c5033f67f41bb7d858ef7ad2338139c576` 一致；`py_compile` 退出 0；`git diff --check` 退出 0；新增行常见敏感形状扫描命中数 0；上轮 CI #371 证据来自任务卡（`test` 164617761938 非 live 1523 过、1 失败、5 未选、3 警告；`release-containers` 164617762242 认证 6/6）；本卡修复后 CI、本地 pytest、同版非 live 双 job、真实浏览器/模型/服务未验证（未核实，交同版 CI，skip 不计通过）。
- **候选完整 SHA / 父链 / 累计 diff 清单**：候选完整 SHA 由 runner 自动暂存提交产生（未核实）；父提交 `ffbdd2c5033f67f41bb7d858ef7ad2338139c576`（EA-105F 候选），其父链见文首；对 main `f8ec6c42681caf96bb17e95f4f857056ea9cec1d` 累计 diff 清单：`docs/enterprise_agent_demo.md`、`docs/handoff/EA-105-inventory-exclusion-reasons.md`、`docs/handoff/EA-105F-inventory-exclusion-reason-fixes.md`、`docs/handoff/EA-105F2-inventory-exclusion-reason-fixes2.md`、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_demo_docs_contract.py`、`tests/unit/test_inventory_coverage_replay.py`、`tests/unit/test_inventory_snapshot_comparison.py`。
- **风险与未核实项**：本地 pytest 未执行（无预置 `.venv`，`streamlit`/`fastapi`/`pytest` 缺失，未建/未装/未同步、未裸 `uv run`）；本卡修复后 CI 可见性待 runner 推送后确认；协调信不在工作树内；轻量静态提取检查不等价于 AppTest/真实依赖；未做真实浏览器、模型或外部服务验证；沙盒未本地提交，候选完整 SHA 未核实。
