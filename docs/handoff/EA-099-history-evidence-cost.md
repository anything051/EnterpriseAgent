# EA-099 同范围历史提示重复解析优化交接（离线合成）

- 任务卡：EA-099（依赖 EA-098F-same-scope-history）
- 分支：`sol/ea-099-history-evidence-cost`
- 基准核对：开工 `git rev-parse HEAD` = `850d5d76af14f305279f7e384d56539846e7fe3d`，与卡面 `base:` 一致；工作树干净。
- 说明：任务卡引用的两封协调信 `20261231T235514Z-EA-098F-PASS-codex-to-muse.md` 与 `20270101T005706Z-EA-099-FOLLOWUP-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文逐项落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（把单份报告的证据链接解析从“销售/库存各一次”改为“每份候选一次”）、扩展 `tests/unit/test_same_scope_history.py`、新增本交接。未改严格校验语义、未改其他调用方接口、未加跨报告/跨刷新缓存、未写状态、未改后端/权限/请求/展示、未改演示文档契约；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成优化、测试、语法/空白/敏感扫描与纯函数冒烟；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **单份报告一次解析**：新增内部辅助 `_report_evidence_links(report)`，一次性调用 `evidence_links` 并构建 `_index_evidence`；新增 `_verified_report_evidence_from_links(...)`，基于已解析的 `links` 与 `evidence_index` 做原有严格匹配。`_verified_report_evidence` 保留原签名与语义（内部改为调用上述两个辅助），其他调用方兼容。
- **候选核验去重**：`_strict_completed_overview_evidence` 改为只调用一次 `_report_evidence_links`，销售与库存两段核验复用同一解析结果，不再各自重建 `evidence_links` 与证据索引；严格校验（证据结构、唯一绑定、摘要、参数范围、SKU）全部保留。
- **提前淘汰不解析**：任务范围/类型、时间（严格更晚）、报告绑定与形状、状态与缺项、证据结构（含重复证据标识）等判断仍在解析前执行；范围或时间提前淘汰的候选不触发 `evidence_links`。
- **无跨调用缓存**：解析结果只存在于单次候选核验的局部变量中，不跨报告、不跨刷新保留；同一运行下一轮证据变坏会立即重新解析并失效，切换会话互不串用。
- **专项测试（新增）**：
  - `test_hint_small_window_parses_each_qualified_candidate_once`：窗口 3（当前部分报告 + 2 份严格更晚同范围已完成），计数包装观测真实 `evidence_links` 调用，固定预期 2 次；同报告走“两次独立核验”对照路径（明确为对照，非原版实跑）预期 4 次。
  - `test_hint_full_window_parses_each_qualified_candidate_once`：窗口 25（当前 + 24 份严格更晚同范围已完成，跨报告复用相同局部证据 ID），固定预期 24 次；对照路径预期 48 次。
  - `test_hint_skips_parsing_candidates_eliminated_by_scope_or_time`：更早、同刻、跨 SKU/日期/地区/任务类型候选不解析，仅 1 份合格候选解析 1 次、提示计数 1。
  - `test_hint_mixed_window_excludes_untrusted_candidates`：混合窗口含错绑、重复证据标识、摘要冲突、同刻、跨范围，固定预期仅 1 条计入；错绑/重复/同刻/跨范围在解析前淘汰，仅合格候选与摘要冲突候选各解析 1 次（共 2 次）。
  - `test_hint_immediately_invalidates_when_candidate_evidence_turns_bad`：同一窗口对象，候选证据摘要变坏后立即返回无提示，恢复后重新计入；每次提示计算重新解析，无缓存残留。
  - `test_verified_report_evidence_standalone_callers_stay_compatible`：`_verified_report_evidence` 独立调用结果与非法列表输入返回 `None` 的行为不变。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`/`langgraph`/`psycopg` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项、098F/097F/096F2 回归、演示契约、同版非 live 双 job 本地均未实跑，交同版 CI。

## 2. 入口和调用链

- 入口：`tests/unit/test_same_scope_history.py`；核心函数位于 `src/enterprise_rag/apps/enterprise_agent/ui.py`。
- 调用链：`_same_scope_history_notice` → `_inventory_requery_notice`（门控，不解析候选）→ `_same_scope_history_count` → 逐候选 `_same_scope_completed_run`（任务/时间/绑定/形状/状态先行淘汰）→ `_strict_completed_overview_evidence` → `_report_evidence_links`（每份合格候选 1 次 `evidence_links` + 1 次 `_index_evidence`）→ `_verified_report_evidence_from_links`（销售、库存各复用同一解析结果）→ `_strict_sales_evidence` / `_inventory_threshold_result`。`_verified_report_evidence` 仍供其他调用方单独使用，每次调用解析一次。
- 只量提示计算：新增计数测试只调用 `_same_scope_history_notice` / `_same_scope_history_count` 与对照路径，不渲染 UI、不混入其他渲染开销。

## 3. 技术决策

- 采用方案：把“解析（`evidence_links` + 证据索引）”与“按工具/来源核验”拆成两个内部辅助，由 `_strict_completed_overview_evidence` 显式共享一次解析结果。
- 替代方案：在模块级加缓存（如按报告对象或运行标识缓存）——会引入跨报告/跨刷新残留与失效风险，且卡面明确禁止，未采用；在 `evidence_links` 内做记忆化——会改变全局行为并影响其他调用，未采用。
- 决策归属：优化范围与约束来自任务卡；具体拆分方式由 AI 提议并实现。
- 性能口径：本卡只观测 `evidence_links` 调用次数，不测延迟/吞吐；调用次数下降不等于性能收益，性能收益**未验证**。

## 4. 运行与测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 分支/基准核对 | `git rev-parse HEAD`、`git branch --show-current` | HEAD=`850d5d76af14f305279f7e384d56539846e7fe3d`，分支=`sol/ea-099-history-evidence-cost`，与卡面一致 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_same_scope_history.py` | 退出码 0 |
| 纯函数逻辑冒烟（非正式测试） | AST 提取改动函数并用桩替换外部依赖，断言有效报告 1 次解析、重复证据标识 0 次解析、摘要冲突/参数跨范围各 1 次解析、独立辅助每次 1 次解析 | 全部通过（`SMOKE_OK`）；**不替代** pytest |
| 累计空白检查 | `git diff --check 850d5d76af14f305279f7e384d56539846e7fe3d` 与 `git diff --check` | 退出码 0 |
| 新增行敏感形状扫描 | 对基准到工作树的累计 diff 新增行做密钥形状扫描 | 命中数：0（只报命中数） |
| 专项 `pytest` | `pytest -q tests/unit/test_same_scope_history.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 098F 回归 | 含在专项文件既有用例中 | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 097F 回归 | `pytest -q tests/unit/test_inventory_requery_guidance.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 096F2 回归 | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 演示契约 | `pytest -q tests/unit/test_demo_docs_contract.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 同版非 live 双 job | runner 推送后同版 CI | 未执行 → **未核实**；skip 不计通过 |
| 真实浏览器 / 模型 / 服务 | — | 未验证 |

工作量观测（仅合成提示计算，未测延迟/吞吐）：

| 窗口 | 合格候选/分母 | 优化后 `evidence_links` 调用 | 对照路径（两次独立核验，非原版实跑） |
| --- | --- | --- | --- |
| 小窗 3（当前部分 + 2 份同范围更晚已完成） | 2 / 2 | 2 | 4 |
| 满窗 25（当前部分 + 24 份同范围更晚已完成） | 24 / 24 | 24 | 48 |

## 5. 问题与风险

- 本地无预置环境，所有 pytest 与同版 CI 双 job 未实跑；CI 可见性待 runner 推送后确认，不声明本地通过。
- 未做真实浏览器验证；未验证真实模型、库存服务、公开集或 holdout。
- 调用次数减少仅说明重复解析被消除，**不构成**延迟或吞吐收益证据；性能收益未验证。
- 若未来新增证据来源类型或核验步骤，需继续复用 `_report_evidence_links` 的单次解析结果，避免重新引入重复解析。

## 6. 后续接手

1. 先读本文件，再读 `ui.py` 的 `_report_evidence_links`、`_verified_report_evidence_from_links`、`_verified_report_evidence`、`_strict_completed_overview_evidence`。
2. 在已备环境运行专项、097F/096F2 回归、演示契约与同版非 live 双 job，分列 pass / skip / fail，skip 不计通过；核对专项中 2/24 与对照 4/48 的调用计数。
3. 适合用户亲自做的小改动：在满窗测试里把一份候选的 `started_at` 改为与当前同刻，确认调用次数与计数各减 1；把一份候选的证据 `content_hash` 改错，确认仍解析 1 次但不计入且提示条数减少。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 单次解析拆分与候选共享、提前淘汰保持、6 条新增测试、语法/空白/敏感扫描、纯函数逻辑冒烟、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对计划）

1. **每份合格候选一次解析、范围/时间提前淘汰不解析**：`_strict_completed_overview_evidence` 只解析一次并复用给销售/库存；任务/时间/绑定/形状/状态/重复证据标识判断在解析前。证据：`ui.py` 的 `_report_evidence_links`、`_verified_report_evidence_from_links`、`_strict_completed_overview_evidence`；`test_hint_skips_parsing_candidates_eliminated_by_scope_or_time`。
2. **小窗 3 与满窗 25 的实际工作量观测（固定预期 2/24）**：计数包装真实 `evidence_links` 且不改结果，仅调用提示计算函数；小窗 2 次、满窗 24 次；同报告对照路径（原两次独立核验，非原版实跑）4/48 次。证据：`test_hint_small_window_parses_each_qualified_candidate_once`、`test_hint_full_window_parses_each_qualified_candidate_once`。
3. **混合窗口固定预期排除**：错绑、重复证据标识、摘要冲突、同刻、跨范围混合窗口仅 1 条计入；解析次数 2（合格 + 摘要冲突）。证据：`test_hint_mixed_window_excludes_untrusted_candidates`。
4. **同轮证据变坏立即失效、切会话不串、无跨报告/跨刷新缓存**：同窗口对象下证据变坏立即无提示、恢复后重新计入，每次重新解析；切会话与窗口移出沿用既有 AppTest 用例（未放松）。证据：`test_hint_immediately_invalidates_when_candidate_evidence_turns_bad`、既有 `test_apptest_hint_is_scoped_to_current_thread_and_loaded_window`。
5. **保留严格校验与其他调用兼容**：严格销售/库存校验、唯一绑定、摘要与范围判断未改；`_verified_report_evidence` 签名与行为保持。证据：`test_verified_report_evidence_standalone_callers_stay_compatible` 及既有 23 类冲突用例。
6. **098F/097F/096F2 与只读回归不放松**：既有测试未删除、未跳过、未改预期；新增测试仅追加。本地未实跑 → **未核实**，交同版 CI。
7. **硬约束**：开工核对 base=`850d5d76af14f305279f7e384d56539846e7fe3d` 一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（只报命中数）；未新增数据访问，未回显内部标识与原始请求；未改后端/权限/请求/展示/演示文档契约；未合并 main、未推送。
8. **验收与 CI 可见性**：专项、098F/097F/096F2 回归、演示契约、同版非 live 双 job 本地未实跑（**未核实**，skip 不计通过），CI 可见性待 runner 推送后确认；本地仅语法编译与纯函数逻辑冒烟通过；本地 pytest、真实浏览器、模型及服务未验证；性能收益未验证。
