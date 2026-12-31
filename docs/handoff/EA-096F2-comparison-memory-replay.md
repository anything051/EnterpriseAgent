# EA-096F2 比较记忆复现退修交接（离线合成）

- 任务卡：EA-096F2（依赖 EA-096F-comparison-memory-replay）
- 分支：`sol/ea-096f2-comparison-memory-replay`
- 基准：`e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`（EA-095F2 交付提交）
- 开工核对：`origin/main` = `e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`；候选链 `e5017a50 → e7327cf0 → 0156f63e` 一致（`HEAD` = `0156f63ef75e11a9e8cfe4302716db6a4a2206d9`）；本地 `main` 引用仍为陈旧祖先 `16680d4`，沿用前序口径以 `origin/main` 为准，未改动
- 范围：仅退修 `tests/unit/test_comparison_memory_replay.py` 并新增本交接；未改产品代码、EA-095F2 共享函数、后端、权限、依赖、数据、历史证据、holdout 或公开数据集；未清键、未忽略前缀、未弱化或跳过断言；未合并、未推送；EA-036 继续暂缓
- 贡献归属：AI 按任务卡及退修信退修专项测试、执行静态自查并记录交接；未记录用户亲自编写代码、运行命令或复核实验

## 1. 本阶段实际实现

### 对退修信两项

| 退修项 | 实际处理 | 证据 |
| --- | --- | --- |
| 1. 场景专用完整校验替代 `_assert_no_stale_focus` 调用并移除无用导入 | 删除 `tests/unit/test_comparison_memory_replay.py` 对 `_assert_no_stale_focus` 的导入与调用；保留并扩展第二轮 partial 定位后的场景专用核对段：核 `source-` 键精确集合、唯一当前 `trace-call-{partial_hash}` 且值为 `0`、唯一调用下拉默认 `0`、无 `section-focus-`/`trace-nav-`/`sales-source-nav-` 键、比较选择与 `SALES_SOURCE_NAV_KEY`/`MEMORY_PENDING_RUN_KEY` 均为 `None`。未改 `tests/unit/test_comparison_source_navigation.py` 共享函数。 | 本文件、`tests/unit/test_comparison_memory_replay.py` diff |
| 2. 完整 `source-` 键集合替代零键断言 | 将“无 `source-` 键”断言改为 `set(source_state_keys) == {expected_source_key}`，并核该键值为 `False`、唯一“读取完整原文单元”按钮 `value` 为 `False`；保留制度章节索引 `[1]` 与 `document` 证据绑定、无其他报告哈希来源、无 `/agent/sources/` 请求与 `policy_source_calls == []`。切回第三轮时同样核 `source-` 键集合精确重绑到 `{source-{third_hash}-{third_policy_section_index}}`、键值与按钮值均为 `False`、制度章节证据绑定及无第一/第二轮来源残留、无原文请求。 | 同上 |

### 纠正 F 的零键假设

- 前序 EA-096F 交接（F）把返回第二轮后的 `source-` 状态假设为“无任何 `source-` 键”，并据此调用 `_assert_no_stale_focus` 及断言零键；实际界面会为唯一“读取完整原文单元”按钮写入 `source-{partial_hash}-{section_index}` 状态键（未点击时为 `False`）。
- 本轮按退修信纠正：不再假设零键，改为核完整 `source-` 键集合恰为当前报告唯一原文键，且键值与按钮值均为 `False`；切回第三轮同样核集合重绑。未通过清键、忽略前缀或弱化断言规避。

### 已完成

- 退修信第 1 项与第 2 项全部落地；移除无用导入；新增第二轮与第三轮完整 `source-` 集合、值、证据绑定与无原文请求核对。
- 保留重新比较（第一轮复现差额）、同报告与跨报告两种后日点击、逐跳只读请求、三份深快照、记忆/工具/规划器不变核验及最终 API 比对。
- 新增本交接记录。

### 未完成 / 待验证

- 工作树无预置 `.venv`，系统 `python3` 3.13.13 无 `streamlit`；按卡面要求不建环境、不安装、不同步、不裸 `uv run`，专项与回归均未本地实跑，交同版 CI。
- 若同版 CI 出现真实残留或断言失败，应先保留失败输出与状态证据反馈，不改产品代码。

## 2. 入口和调用链

- 入口：`tests/unit/test_comparison_memory_replay.py::test_apptest_comparison_memory_replay_across_failure_report`（复用 `RequeryHarness`，Streamlit `AppTest` 驱动 `enterprise_rag.apps.enterprise_agent.ui`）。
- 关键位置：第二轮 partial 记忆卡定位后的场景专用状态核对段；历史下拉选回第三轮后的 `source-` 集合重绑核对段；后续重新比较、两种后日点击与最终审计段。
- 数据流：三轮合成提交 → 内存/工具/报告快照 → 记忆卡定位第二轮 → 精确核对状态与 `source-` 键 → 选回第三轮并重绑核对 → 重新比较与后日跳转 → 只读请求与最终快照比对。

## 3. 技术决策

- 采用方案：删除对共享 `_assert_no_stale_focus` 的调用，改用本场景内联完整核对；`source-` 状态按精确集合与 `False` 值核对，不修改共享函数、不修改产品代码。
- 依据：退修信明确要求场景专用校验与完整 `source-` 键集合；共享函数被 095F2 复用，不应改动其既有语义。
- 决策归属：方案来自技术负责人退修信与任务卡硬约束；AI 负责具体断言组织与交接记录。

## 4. 运行与测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 分支/基准核对 | `git rev-parse origin/main`；`git rev-list --parents -n 1 HEAD` | `origin/main=e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf`；`HEAD=0156f63ef75e11a9e8cfe4302716db6a4a2206d9` 父提交 `e7327cf0` |
| 语法编译 | `python3 -m py_compile tests/unit/test_comparison_memory_replay.py` | 退出码 0 |
| 累计空白检查 | `git diff --check e5017a50d9f3cdb6bd82c2ee4196ca1b161f9dbf` | 退出码 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行扫描（`sk-` 后 16+ 字符、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥头、`xox` 令牌） | 命中数：0（只报命中数） |
| 专项 AppTest | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 083F / 094F3 / 095F2 回归 | `pytest -q tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py tests/unit/test_comparison_source_navigation.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 同版非 live 双 job | 由 runner 推送后触发同版 CI | 未执行 → **未核实**；skip 不计通过 |

## 5. 问题与风险

- 本轮所有运行期断言均未本地实跑，不声明本地测试通过；结论待同版 CI。
- 新增断言依赖同版 Streamlit AppTest 的按钮 `.key`/`.value`、`session_state` 键与展开器行为；与仓库既有测试用法一致。
- 未做真实浏览器验证；未验证真实服务、真实模型、真实网络超时或公开集/holdout。
- 本地 `main` 引用落后于 `origin/main`，沿用前序口径以 `origin/main` 为准；未合并、未推送。

## 6. 后续接手

1. 先读本文件与 `tests/unit/test_comparison_memory_replay.py` 中第二轮状态核对段、第三轮重绑段，再对照 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_clear_evidence_state`、`show_report` 与 `_show_evidence`。
2. 在已备环境运行专项，再运行 083F/094F3/095F2 回归与同版非 live 全量双 job，分列 pass / skip / fail，skip 不计通过。
3. 若 CI 暴露真实残留，按退修信要求先保留失败输出与状态证据反馈，不直接改产品代码。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡与退修信退修专项测试：移除共享调用与无用导入，改为场景专用完整核对与精确 `source-` 键集合/值/证据绑定/无原文请求核对，并完成静态语法、空白、敏感扫描与交接记录 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡及退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对退修信）

1. **场景专用完整校验替代 `_assert_no_stale_focus`**：已删除本文件导入与调用，保留并扩展第二轮完整状态核对（含无 `sales-source-nav-` 残留、旧焦点与比较清空、唯一当前 `trace-call` 及默认值）；未改 095F2 共享函数；结论待同版 CI 实跑确认。
2. **完整 `source-` 键集合替代零键断言**：已改为精确集合 `{expected_source_key}`，核键值与唯一原文按钮 `value` 均为 `False`；保留制度章节与证据绑定、无其他报告来源、无原文请求；切回第三轮核集合同样精确重绑；未清键、未忽略前缀、未弱化或跳过。
3. **纠正 F 的零键假设**：已在本交接明确纠正并说明实际状态键来源与修复方式。
4. **保留其余流程与约束**：保留重新比较、两种后日点击、逐跳请求、三份快照、记忆/工具/规划器不变核验与最终比对；未改产品代码。
5. **CI 可见性**：工作树无预置环境，专项、083F/094F3/095F2 回归、同版非 live 双 job 均未本地实跑，全部标“未核实”，交同版 CI；skip 不计通过。
6. **静态检查**：累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0（只报命中数）。
