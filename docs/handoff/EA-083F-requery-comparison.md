# EA-083F 重新比较覆盖退修交接

日期：2026-12-30（Asia/Shanghai）
分支：`sol/ea-083f-requery-comparison`
基线：`d4c1f346`（EA-083 候选；完整 40 位 SHA 见最终回执）
父链（短 SHA，最近 8 个）：`d4c1f346` ← `4260d88a` ← `cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae`
范围：仅增强专项测试、同步演示文档/文档契约并新增本交接；未改产品代码、后端、权限、数据、模型、依赖、锁文件、脚本或历史归档。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；EA-036 继续暂缓。
贡献归属：AI 按任务卡完成覆盖退修、演示契约同步、回归与交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **第三轮前快照与逐份未改写核对**：在第三轮提交前用 `copy.deepcopy` 保存首轮与次轮报告；第三轮后逐份断言 `first_report == saved_first_report`、`partial_report == saved_partial_report`；回查结束再次拉取运行列表，逐份核对首轮、次轮、第三轮报告均未被改写。
- **第二轮库存审计显式计数**：用 `inventory_audits` 列表锁定第二轮恰有两条 `inventory_status` 审计，逐项为 `(attempt=1, failed, inventory_timeout)` 与 `(attempt=2, failed, inventory_timeout)`；并显式断言无 `source_type == "api"` 证据、无 `/inventory/C300` 端点证据，替代可能空集为真的 `all(...)`。
- **部分报告拒算负例与恢复比较顺序**：保留“当前部分记录拒算”和“另一条部分记录拒算”两个负例；随后重选首轮恢复有效比较，加载记忆后、点击部分卡前断言首轮仍选中且 `订单笔数 0 笔`、`件数 +3 件`、`金额 ¥180.00` 可见；点击部分卡跳转后断言选择清空、旧差额与当前库存依据不再显示；再回第三轮重选首轮复现差额。
- **只读与 3 GET 边界保留**：每次记忆定位仍断言只发出会话、会话列表、运行列表 3 次只读 GET；导航、比较与加载记忆不产生写入、提交或恢复；`_work_snapshot` 与记忆 API 数据保持不变。
- **演示与契约同步**：`docs/enterprise_agent_demo.md` 的“库存恢复后重新比较（EA-083）”章节补充两次 failed 审计且无成功库存依据、第三轮前快照与回查后逐份核对、加载记忆保持比较选择等表述；`tests/unit/test_demo_docs_contract.py` 新增 3 条断言锁定新文案。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版双 job、小黄初审与固定 SHA 技术终审尚未发生。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_requery_comparison.py::test_apptest_recover_inventory_requery_and_recompare`。
- 复用夹具：`RequeryHarness` / `RequeryTools` → `OverviewFailureHarness`；在同一进程内 AppTest 会话、真实 FastAPI 路由、认证、线程归属、SQLite 记忆与 LangGraph 图上执行，仅模型/工具/RAG/Redis 为合成替身。
- 报告读取：`_runs(harness, thread_id)` 经 `GET /agent/threads/{thread_id}/runs` 返回运行列表；断言读取 `report` 的 `status`、`missing_tools`、`reused_results`、`audit`、`evidence`。
- 比较与记忆：`show_sales_comparison` → `_sales_comparison`；`show_memory` → `_consume_memory_locate_intent` → `_clear_evidence_state` / `_clear_sales_comparison_state`。
- 超时注入：`RequeryTools.inventory_timeout` 在 `inventory_status` 上抛出 `ToolFailure("inventory_timeout")`，第三轮前关闭。

## 3. 技术决策

- **用报告全量快照证明未改写**：直接对报告 dict 做深拷贝并逐份相等比较，比只比较 `run_id` 或摘要更直接，能捕获任何字段级改写。
- **显式数量替代空集真**：先断言 `len(inventory_audits) == 2` 再逐项比对 `(attempt, status, code)`，并独立断言无成功库存证据，避免 `all([])` 通过。
- **把“加载记忆不清选择”放在重选首轮之后**：严格按退修顺序覆盖“部分负例 → 恢复首轮 → 加载记忆 → 点击部分卡前确认 → 跳转后清除 → 回第三轮复现”，同时保留既有 3 GET 与只读断言。
- **不改产品代码**：任务卡限定为测试覆盖与文档/契约/交接，未触碰 `src/`。

## 4. 运行与测试

环境：macOS（Asia/Shanghai），`uv 0.11.10`，Python `3.11.15`，断网，`UV_CACHE_DIR=/private/tmp/uv-cache-full`。离线同步 `--extra agent --extra course` 完成；`rerank` 额外依赖因缓存缺少 `onnxruntime` 未安装，本轮测试不需要。

| 类别 | 命令 | 结果 |
| --- | --- | --- |
| 卡面专项 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_requery_comparison.py` | `1 passed in 2.15s`（pass 1 / skip 0 / fail 0） |
| 专项 + 文档契约 | 同上并加入 `tests/unit/test_demo_docs_contract.py` | `19 passed in 2.15s`（pass 19 / skip 0 / fail 0） |
| 相关回归（16 文件） | 同上并运行比较/概览/记忆/演示 16 个测试文件 | `131 passed in 51.65s`（pass 131 / skip 0 / fail 0） |
| 非 live 全量 | `UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'` | `1127 passed, 40 skipped, 5 deselected, 10 subtests passed in 149.59s`（pass 1127 / skip 40 / fail 0 / deselected 5） |
| 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 累计敏感模式扫描 | 对 EA-083 至当前工作区累计 5 个改动文件扫描 7 类模式 | 自查 `hits=0`（详见第 8 节） |

相关回归命令（16 文件）：

```sh
UV_CACHE_DIR=/private/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
  tests/unit/test_requery_comparison.py tests/unit/test_comparison_rehearsal.py \
  tests/unit/test_overview_failure_rehearsal.py tests/unit/test_memory_report_status.py \
  tests/unit/test_memory_sku_scope.py tests/unit/test_demo_docs_contract.py \
  tests/unit/test_memory_source_labels.py tests/unit/test_memory_trace_rehearsal.py \
  tests/unit/test_workbench_overview_scope.py tests/unit/test_workbench_memory.py \
  tests/unit/test_memory_locate_window.py tests/unit/test_memory_locate_timing.py \
  tests/unit/test_memory_rehearsal.py tests/unit/test_workbench_api.py \
  tests/unit/test_workbench_scenarios.py tests/unit/test_demo_rehearsal.py
```

说明：40 个 skip 来自缺少迁移后的测试数据库，不计为通过；5 个 deselected 为 live 用例；本轮未修改无关用例。

## 5. 问题与风险

- 本卡仅增强专项测试、演示文档、文档契约与交接，未改产品代码；未发现需单报的新产品缺陷。
- 本演练为断网合成 AppTest 与进程内路由；工具替身不代表真实库存服务、真实模型或真实网络超时，不能据此宣称线上可靠性、性能或真实浏览器体验。
- 记忆卡正文会保留第三轮库存摘要，页面整页文本同时包含历史面板与当前报告；审查时应按当前章节/证据 JSON 区分“当前依据”，不要用整页文本判断库存依据是否清除。
- 未验证真实浏览器布局/滚动、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、真实模型采纳与 holdout；runner 推送后的同版双 job、候选提交完整 SHA、小黄初审与固定 SHA 技术终审尚未发生。

## 6. 后续接手

1. 阅读顺序：先看 `tests/unit/test_requery_comparison.py` 中第三轮前快照、库存审计逐项断言与“恢复首轮 → 加载记忆 → 点击部分卡 → 回第三轮”的顺序；再看 `docs/enterprise_agent_demo.md` 的 EA-083 章节与 `tests/unit/test_demo_docs_contract.py` 对应契约。
2. 复现顺序：先跑卡面专项，再跑 16 文件相关回归，最后跑非 live 全量并分列 pass/skip/fail。
3. 适合用户亲自做的小改动：把第二轮库存失败码改为 `inventory_unavailable`，同步更新审计断言并确认部分报告仍拒算；把第三轮商品改为 B200，确认比较差额仍只按销售口径、不归因于商品；加载记忆后不点部分卡，直接切换比较记录，确认旧差额与选择按预期清理。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 报告快照与逐份未改写断言、两条 failed 审计与无成功库存依据断言、比较顺序与加载记忆保持断言、演示文档与契约同步、专项/相关/非 live 回归、空白与累计扫描、本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-083f-requery-comparison`
- 基线提交：`d4c1f346`（完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`d4c1f346` ← `4260d88a` ← `cf57803b` ← `761122b3` ← `df11c2ad` ← `7df3d329` ← `147d54bc` ← `4990a1ae`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `tests/unit/test_requery_comparison.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `docs/handoff/EA-083F-requery-comparison.md`
- 累计敏感模式扫描：7 类模式（`sk-` 后 16 位以上 slug、`ghp_` 后 20 位以上、`AKIA` 后 16 位、私钥标记、UUID、长十六进制、连字符后 16 位以上 slug）均 0 命中
- 未验证边界：真实模型/数据库/库存服务/网络、live 用例、holdout、真实浏览器布局、runner 自动提交后的候选 SHA、推送后同版双 job CI、初审与固定 SHA 终审
