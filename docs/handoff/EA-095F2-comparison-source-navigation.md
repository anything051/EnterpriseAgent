# EA-095F2 销售比较来源导航退修二交接（离线合成）

- 任务卡：EA-095F2
- 分支：`sol/ea-095f2-comparison-source-navigation`
- 退修对象：`d70a79d6b301426f77653bcb98102334d16b1fcc`（EA-095F 候选）
- 累计基准：`d27b0e09325ef3226f73dba37794ecfd0d044778`（`origin/main`；本地 `main` 引用仍为陈旧祖先 `16680d4`，未改动）
- 候选链：`d27b0e09 → b894e003 → d70a79d6`，开工核对一致；本卡不合并、不推送。
- 范围：仅专项测试与交接记录；未改 `ui.py`、后端、权限、依赖，未触碰 036、真实数据、holdout 或公开数据集。

## 1. 本阶段实际实现

### 退修信逐项对应

| 退修项 | 实际处理 | 证据 |
| --- | --- | --- |
| 1. 按重绘后实际可见报告和调用控件核完整键集合 | 重写 `_assert_no_stale_focus`：不再全局禁止 `trace-call-`；按重绘后的“查看单次调用依据”控件判断——无控件时要求零个 `trace-call-` 键；有控件时要求唯一键等于当前可见报告（由“当前会话”和“会话记录”选择值推导）的精确键，且 session 值与控件值均为默认项 `0`。保留旧章节焦点、来源、导航意图、比较选择清除等断言；旧目标等于当前时不再断言同键缺席，仅旧目标异于当前时显式核对旧目标键不存在。 | `tests/unit/test_comparison_source_navigation.py::_assert_no_stale_focus`、`_visible_thread_id` |
| 2. 真实点击失效例先设多调用非默认焦点并证明生效 | 将“另一侧移出窗口后点击当前侧按钮”用例改为多调用合成记录（当前报告含 2 条前置调用 + 1 条销售调用，销售章节位于第 2 节）：先真实点击“定位对应调用”证明调用焦点到非默认第 3 条（索引 2），再真实点击“定位对应章节”证明章节焦点到第 2 节（索引 1）；随后移出另一侧并真实点击当前侧导航按钮触发失效。核验告警、无成功提示、无错误跳转、调用焦点回默认 `0`、章节焦点清除，并再次重绘确认无旧定位。 | `tests/unit/test_comparison_source_navigation.py::test_other_side_eviction_before_actual_current_side_click_invalidates` |
| 2. 身份切换不再共享原身份可见数据 | 身份切换前将 `FakeWorkbenchAPI` 的共享 runs 替换为独立的查阅侧合成记录（空审计、无调用控件），切换后核对展示该独立记录、不展示原分析员报告标识/证据/章节/问题，且无调用控件时 `trace-call-` 键为零。 | `tests/unit/test_comparison_source_navigation.py::test_identity_change_before_click_invalidates_and_clears_old_focus` |
| 3. 保留既有反例及正向双向点击 | 既有反例（移窗、等值换绑、侧别篡改、比较选择变化、线程切换、报告绑定不匹配等）与正向双向点击用例均保留；正向用例继续核对精确焦点与只读请求。 | 同文件既有测试 |

### 关于真实残留的静态核对

- CI #343 的 7 个失败均为 `_assert_no_stale_focus` 全局禁止 `trace-call-` 键；工作台清理后正常重绘会为当前报告重建默认调用下拉键，单凭键存在不能判定旧定位残留。
- 静态核对失效路径：`_consume_sales_source_navigation` 校验失败时调用 `_clear_evidence_state()`，清除 `source-`、`trace-call-`、`section-focus-`、`trace-nav-`、`sales-source-nav-` 与比较状态；随后重绘仅按当前可见报告重建默认键。未发现需要放宽断言的代码残留；运行期确认待同版 CI 实跑。
- 本次未改 `ui.py`，避免以放宽产品行为通过测试。

### 已完成

- 修正 `_assert_no_stale_focus` 为按实际可见报告与调用控件核对完整键集合。
- 强化多调用非默认焦点的真实点击失效用例，并增加二次重绘核对。
- 身份切换改用独立查阅侧可见记录，明确核对不展示原身份报告。
- 保留既有反例与正向双向点击用例。

### 未完成 / 待验证

- 本地无预置环境：无 `.venv`，系统 `python3` 为 3.13.13 且未安装 `pytest` / `streamlit`；按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。专项、比较/定位、083F/094F3 回归与同版非 live 双 job 均未本地实跑，交同版 CI。
- 真实浏览器与真实服务未验证；本卡仅覆盖离线合成 AppTest 设计。

## 2. 入口和调用链

- 工作台入口：`show_thread_runs` → `show_report` → `_show_sections` / `show_tool_trace`；分析员比较入口 `show_sales_comparison`。
- 导航队列与消费：`show_sales_comparison` 的导航按钮回调 `_queue_sales_source_navigation` → 下次 `show_thread_runs` 开头的 `_consume_sales_source_navigation`。
- 失败清理：`_consume_sales_source_navigation` 校验失败 → `_clear_evidence_state()` → `st.warning(SALES_SOURCE_NAV_INVALID_WARNING)`；重绘当前记录时 `show_report` 按当前报告重建默认 `trace-call-` 键。
- 测试入口：`tests/unit/test_comparison_source_navigation.py`，复用 `tests/unit/test_sales_comparison.py` 与 `tests/unit/test_workbench_evidence.py` 的离线合成夹具。

## 3. 技术决策

- **按可见控件核对键集合而非禁止前缀**：默认项本身会被正常重绘重建；以“控件是否存在 + 当前可见报告精确键 + 默认值”判定残留，避免误伤正常重绘，也保留对旧目标键的核对。替代方案是忽略 `trace-call-` 前缀或取消断言，均未采用。
- **多调用焦点用真实按钮点击建立**：使用带前置调用的合成报告，先证明调用/章节焦点确实为非默认，再移出另一侧触发真实按钮回调失效，覆盖“先有非默认定位、后失效回默认”的完整路径。
- **身份切换用独立查阅侧记录**：避免共享 `runs` 导致查阅身份仍看到原分析员报告，明确验证不展示原身份报告。
- 以上工程决策由 AI 按任务卡与退修信作出；未改变后端接口、权限或依赖。

## 4. 运行与测试

环境：工作树无预置 `.venv`；系统 `python3` 为 3.13.13，未安装 `pytest` / `streamlit`。按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。以下为实际执行的静态检查；运行测试交同版 CI。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基准与候选链核对 | `git rev-parse HEAD`、`git rev-parse origin/main`、`git rev-parse main`、`git log --oneline -5` | 开工 `HEAD=d70a79d6`、`origin/main=d27b0e09`、候选链 `d27b0e09→b894e003→d70a79d6` 一致；本地 `main=16680d4` 为陈旧祖先，未改动 |
| 语法编译 | `python3 -m py_compile tests/unit/test_comparison_source_navigation.py` | 退出码 0 |
| 累计空白检查 | `git diff --check`、`git diff --check d27b0e09325ef3226f73dba37794ecfd0d044778` | 均无输出，退出码 0 |
| 新增行敏感形状扫描 | 对累计新增行执行密钥/私钥形状正则自查 | 命中数：`sk=0`、`ghp=0`、`akia=0`、`private_key=0` |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_comparison_source_navigation.py` |
| 比较/定位回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行比较/定位相关回归 |
| 083F / 094F3 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py` |
| 同版非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑，skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，所有 AppTest 与回归均未本地实跑；不声明本地测试通过。
- 多调用非默认焦点与身份切换用例依赖同版 Streamlit AppTest 在点击后重绘的行为；需同版 CI 实跑确认。
- 未做真实浏览器验证；未验证真实服务。
- 本地 `main` 引用落后于 `origin/main`；只以卡面基准与 `origin/main` 为准，未合并或推送。
- 036、后端、权限、依赖均未改动。

## 6. 后续接手

1. 阅读 `tests/unit/test_comparison_source_navigation.py` 中 `_assert_no_stale_focus`、`test_other_side_eviction_before_actual_current_side_click_invalidates`、`test_identity_change_before_click_invalidates_and_clears_old_focus`。
2. 在已备环境运行专项 `pytest -q tests/unit/test_comparison_source_navigation.py`，再运行比较/定位与 083F/094F3 回归，分列 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版非 live 双 job 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 专项辅助函数修正、多调用失效与身份切换用例、交接记录、静态语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码或运行命令；退修范围来自任务卡与 EA 技术负责人退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |
