# EA-107F 交接：库存低于安全线归纳退修（离线合成）

- 分支：`sol/ea-107f-inventory-threshold-brief-fixes`
- 基准（父提交）：`1ab643f7f0cfe27b09f5c0960629656ae25960ff`（EA-107 候选，未合并）
- 累计审查基准（main）：`3535a7ba6bb47d6cad0e6720b305ef2ba026e9be`
- 状态：代码与文档已改；本地无预置 Python 环境，按卡面硬约束未建/未装/未同步，pytest 与真实浏览器/模型/库存服务均未在本地验证，待同版 CI 实跑。

## 1. 本阶段实际实现

1. **修复专项夹具重复键**（`tests/unit/test_inventory_threshold_brief.py`）：`_inventory_run` 不再把含 `sku` 的 `EA104_*` 字典直接 `**data` 传给 `_inventory_for(sku, ...)`；保留 `data["sku"] == sku` 一致性断言，排除重复 `sku` 键，不修改共享字典，保留 `snapshot/on_hand/reserved/safety_stock` 等其余覆盖值。七项测试均走真实 `_inventory_run` → `_overview_run` 夹具与 AppTest/真实 `_inventory_comparison` 调用链，无直接函数空桩替代。
2. **加强重排/移出/切会话断言**（同文件 `test_apptest_brief_reorder_eviction_switch_and_read_only`）：除原有 `_window_after` 与全 GET 外，显式断言当前会话与选中记录 selectbox 值；断言每次重排、移出、切会话的新请求中实际存在对应窗口的 `/agent/threads/<thread>/runs` GET，且仅命中该窗口，避免“all 空集”误过。
3. **消除概览全页禁词碰撞**：将 `INVENTORY_THRESHOLD_BRIEF_BOUNDARY_CAPTION` 的“不建议采购量”改为“不提供采购数量”（`src/enterprise_rag/apps/enterprise_agent/ui.py`），未放松 `tests/unit/test_workbench_overview_scope.py:260` 的原有“建议采购/应采购/需采购”禁词回归；同步更新专项断言、`docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`。
4. **EA-104 四轮流程纳入归纳断言**（`tests/unit/test_inventory_coverage_replay.py`）：在既有 `scope_three`/`scope_four` 旁新增 `_threshold_brief_text`，用实际 `positions_three`/`positions_four` 核验 B200 差额 `-3` 与来源序号、低于占比 `1/2 → 1/3`；核验 A100 在 2/3 时缺证、3/3 时转为可信，表格来源序号只计新成功记录（旧超时记录不重复计入差额/来源），失败记录仍在范围说明中保留且不出现“缺少可信报告的商品”。原读写、记忆、计数与冲突边界断言全部保留。
5. 未改请求、控件、写入、缓存、权限、后端、依赖或 CI 配置；未喂真实数据、未碰 holdout、未下载公开集、未动 EA-036；未合并 main、未推送、未本地提交。

## 2. 入口和调用链

- 入口：分析员进入业务概览，窗口内库存对照 `status == "ready"` 时由 `show_inventory_comparison` 渲染。
- 数据流：窗口 runs → `_inventory_comparison`（沿用既有严格校验/去重/冲突优先/整数差额）→ `threshold_brief`（`low`/`equal`/`verified`）→ `_inventory_threshold_brief_lines`（边界 caption 改为“不提供采购数量”）→ `st.caption`。
- 测试入口：
  - 专项：`tests/unit/test_inventory_threshold_brief.py`（7 项）。
  - 四轮归纳：`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay`。
  - 概览禁词回归：`tests/unit/test_workbench_overview_scope.py::test_apptest_same_thread_overview_scope_switches_c300_to_b200`。
  - 文档契约：`tests/unit/test_demo_docs_contract.py::test_demo_describes_inventory_threshold_brief`。

## 3. 技术决策

- **夹具去重不复制共享字典**：在 `_inventory_run` 内以字典推导生成新 `overrides` 并排除 `sku`，保留一致性断言；替代方案是改 `_inventory_for` 签名（会影响其他测试）或原地 `pop`（会污染共享 `EA104_*`）。选择前者，改动最小且不改变既有公共夹具。
- **边界用词“不提供采购数量”**：准确表达“不提供采购数量建议/不生成采购数量”，同时不与既有全页禁词“建议采购”相撞；不删除或放宽原禁词测试。
- **四轮断言复用实际 positions**：用 `positions_three`/`positions_four` 而非硬编码序号，避免窗口排序变化时断言失效；同时以精确表格行验证旧超时记录未重复计入来源。

## 4. 运行与测试

| 项目 | 结果 | 证据/说明 |
|---|---|---|
| base 核对 | 通过 | `git rev-parse HEAD` 与卡面 base 均为 `1ab643f7f0cfe27b09f5c0960629656ae25960ff` |
| Python 语法编译 | 通过 | `python3 -m py_compile` 检查 `ui.py` 与 3 个测试文件，退出 0（CPython 3.13.13） |
| 空白/冲突检查 | 通过 | `git diff 3535a7ba... --check` 退出 0 |
| 新增行敏感形状扫描 | 0 命中 | 对 `git diff 3535a7ba...` 新增行扫描常见凭据形状，命中数 0 |
| pytest（非 live 全量） | **本地未验证** | 工作区无 `.venv`，系统 Python 无 pytest/依赖；按卡面硬约束“无预置环境不建不装不同步、禁裸 uv run”，未安装未同步；交同版 CI 实跑 |
| 真实浏览器 / 模型 / 库存服务 | **未验证** | 本卡仅离线合成，无对应服务 |

**CI 失败与静态缺证区分**：EA-107 候选 CI #376 的 `test` 非 live 为 1530 过、8 失败、5 未选、4 警告，`release-containers` 认证 6/6；8 项失败按退修信对应为专项 7 项夹具重复 `sku` 与概览 1 项“建议采购”禁词碰撞，本卡已分别修复，但本地未复跑，最终以本卡同版 CI 双 job 结果为准。本地目前只有静态证据（语法、diff --check、敏感形状 0），不构成 pytest 通过证据。

## 5. 问题与风险

- 本地无法实跑 AppTest，`_inventory_run` 修复与新增 selectbox/runs GET 断言需由同版 CI 验证；若 AppTest 的“会话记录” selectbox 值格式与预期有差异，需按 CI 报错定位。
- 旧阶段交接 `docs/handoff/EA-107-inventory-threshold-brief.md` 保留原阶段记录，其中仍写“不建议采购量”；当前实现已改为“不提供采购数量”，以本文件为准。
- 未改 EA-106/105F2/104 既有行为与边界；但需在 CI 中确认 106/105F2/104、概览、销售与文档回归全绿。

## 6. 后续接手

1. 先看本文件与 `git diff 3535a7ba...` 累计 diff，再读 `ui.py` 的 `INVENTORY_THRESHOLD_BRIEF_*`、`_inventory_threshold_brief_lines`、`_inventory_comparison`。
2. 复现顺序：同版 CI 非 live 全量 → 单独跑 `test_inventory_threshold_brief.py` → `test_inventory_coverage_replay.py` → `test_workbench_overview_scope.py` → 文档契约。
3. 适合用户亲自做的小改动：把边界文案再改成其他不含“建议采购”的等价表述并同步专项/演示/契约；在四轮演练中新增一条断言；手工核对 `_inventory_run` 对共享字典零修改。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 修复夹具重复键、加强重排/移出/切会话断言、改边界文案、补 EA-104 四轮归纳断言、同步演示与契约、写本交接、完成语法/diff/敏感扫描 | 本文件、`git diff 3535a7ba...` |
| 用户已亲自完成 | 本阶段无（用户仅确认范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后按第 6 节复现 CI 与阅读改动，并独立完成至少一项小改动/断言 | 待后续记录 |

## 8. 回执摘要（候选 SHA / 父链 / 累计 diff）

- 候选完整 SHA：由 runner 暂存提交后生成（本交接撰写时未提交，故未核实；本地工作区基于 `1ab643f7f0cfe27b09f5c0960629656ae25960ff`）。
- 父链：`<候选> → 1ab643f7f0cfe27b09f5c0960629656ae25960ff → 3535a7ba6bb47d6cad0e6720b305ef2ba026e9be (main)`。
- 对 main `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be` 累计 diff 清单：`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_threshold_brief.py`、`tests/unit/test_inventory_coverage_replay.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、`docs/handoff/EA-107-inventory-threshold-brief.md`、`docs/handoff/EA-107F-inventory-threshold-brief-fixes.md`。
