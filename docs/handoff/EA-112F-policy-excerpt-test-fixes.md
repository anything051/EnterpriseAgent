# EA-112F 交接：引用片段对齐专项测试退修

- 任务卡：EA-112F（EA 技术负责人 20270102T111433Z RETURN 信范围，累计对 main `4e04bca8`）
- 分支：`sol/ea-112f-policy-excerpt-test-fixes`
- 基准（卡面 `base:`）：`c42e0dee99bd2ab71b6d843b14806cc87ec5f862`（EA-112 候选，终审退修，未合并）
- 状态：仅按退修意见修复专项测试中 B 成功响应未显式携带 B 三项 ID、两样本区间相同、A→B→A 逐步断言不足的问题，并新增本交接；未改生产实现、演示、文档契约、依赖、CI 或数据。本地无 pytest/streamlit 依赖环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。未合并 main、未推送。

## 1. 本阶段实际实现

1. **B 成功响应显式使用 B 定位（`tests/unit/test_policy_excerpt_alignment.py`）**：
   - 在 `test_apptest_duplicate_display_and_switch_do_not_leave_excerpt_residue` 中，B 的 `_source_view_response` 显式传入 `source_id=SOURCE_ID_B`、`version_id=VERSION_ID_B`、`unit_id=UNIT_ID_B`；此前默认仍为 A 的三项 ID，被 EA-111F 定位校验正确拒绝，导致 B 成功响应不显示引用片段。
2. **两样本区间改为不同**：
   - `source_b` 前缀改为更长文本（`制度乙补充说明\n`），`excerpt_b` 改为更长片段（`第一条：乙制度引用片段较长一些。`）；A 区间为 `(4, 16)`、B 区间为 `(8, 24)`，测试内断言 `(start_a, end_a) != (start_b, end_b)`，并断言 `excerpt_a`/`excerpt_b` 互不为对方样本子串。
3. **A→B→A 逐步断言加强**：
   - 新增 `_text_values(app)` 辅助，按 `app.text` 精确值区分完整原文单元与独立纯文本片段。
   - A 首次点击：断言仅 1 次 `GET DOC_PATH_A`；完整单元与片段分别以精确 `app.text` 值出现且各 1 次；B 的原文、片段、区间均不出现；区间标题与“引用片段（纯文本）：”各 1 次；定位一致说明存在。
   - B 点击：断言路径追加 `GET DOC_PATH_B`；完整单元与片段分别以精确 `app.text` 值出现且各 1 次；A 的原文、片段、区间均不残留；区间标题与纯文本片段标题各 1 次；定位一致说明存在。
   - 切换调用（`_select_call(app, 1)`）：断言不新增 GET；A/B 原文与片段均不残留，区间与定位一致说明均消失。
   - 回到 A（点击章节 A 的原文按钮）：断言路径追加第 2 次 `GET DOC_PATH_A`；A 原文与片段精确值恢复且各 1 次；B 原文、片段、区间不残留；区间标题与纯文本片段标题各 1 次；定位一致说明存在。
   - 普通刷新（`app.run()`）：断言不新增 GET；A/B 原文与片段、区间、定位一致说明均清理。
4. **保留项**：非法区间参数化、重复句指定位置、旧记录缺项与错配降级、EA-110/111F 定位与摘要校验、正常点击一次 GET、失效零次、403/404、EA-109F 12 GET 与两轮 48、定位与记忆回归等既有测试均未删改。
5. **未改动**：未改 `ui.py` 等生产实现、`docs/enterprise_agent_demo.md`、`test_demo_docs_contract.py`、共享契约、依赖、CI、数据；未触 holdout，未下载运行公开集，EA-036 未动。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_policy_excerpt_alignment.py::test_apptest_duplicate_display_and_switch_do_not_leave_excerpt_residue`。
- 调用链：AppTest 打开 `ui.py` → 显式点击“读取完整原文单元” → `_queue_source_read` → `_show_evidence` 校验一次性意图绑定 → `request(token, "GET", f"/agent/sources/{source_id}/{version_id}/{unit_id}")` → `_verified_source_text`（三项 UUID 值相等 + 完整单元 `text_sha256`）→ `_verified_source_excerpt`（`locator.start/end` 切片逐字相等 + 片段摘要 `text_hash(content)`）→ `st.text` 输出完整单元与独立纯文本片段。
- 测试替身：`_source_view_response` 用真实 `SourceView` 构造并以 `model_dump_json()` 序列化为 HTTP 响应；`_open` 使用 `FakeWorkbenchAPI` 记录请求路径。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 选择依据与局限 | 决策来源 |
|---|---|---|---|---|
| B 响应定位 | 显式传 B 三项 ID | 放宽 `_verified_source_text` 校验或删断言 | 退修明确要求不放宽绑定；B 响应必须与请求路径一致才能通过 EA-111F | 按退修意见 |
| 样本区间区分 | 不同长度前缀 + 不同长度片段，断言区间不同 | 保持同区间、仅改片段内容 | 同区间无法暴露“旧区间换算残留”回归，退修明确要求区间不同 | 按退修意见 |
| 精确值区分 | 断言 `app.text` 精确值列表，而非仅全文子串 | 只用 `_rendered_text` 子串包含 | 完整原文包含片段子串，仅子串断言无法证明独立纯文本片段元素存在或旧片段不残留 | 按退修意见 |
| 实现范围 | 仅改专项测试 + 新增交接 | 同步改生产或演示 | 退修限定“仅修专项与交接，不改生产实现” | 按退修意见 |

## 4. 运行与测试

| 项目 | 命令/方式 | 结果 | 备注 |
|---|---|---|---|
| 语法编译 | `python3 -m py_compile tests/unit/test_policy_excerpt_alignment.py` | 退出 0（`PY_COMPILE_OK`） | 系统 Python 3.13.13 |
| 区间与互斥自检 | stdlib 脚本复算 `source_a/source_b` 区间并校验互不为子串 | `RANGES (4, 16) (8, 24)`、`RANGE_CHECK_OK` | 仅验证测试常量与区间逻辑，不等同 AppTest |
| `git diff --check` | `git diff --check` | 退出 0（`DIFF_CHECK_OK`） | 无空白/冲突标记 |
| 新增行敏感形状扫描 | 对 `git diff` 新增行做凭据形状正则扫描 | 0 命中（含本交接文件） | 仅静态扫描，未输出任何密钥 |
| 本地 pytest / AppTest（专项、原文绑定、原文响应、证据、演示契约、记忆与全量非 live） | `python3 -c "import pytest, streamlit, httpx"` 预检 | **本地未验证（未核实）**：系统 Python 无 `pytest`，工作区无 `.venv`；按硬约束未建/未装/未同步、未裸跑 `uv run` | 需同版 CI 实跑 |
| 同版非 live 双 job（`test` 与 `release-containers`） | 未本地触发 | **未核实**：本地不能推送；由 runner 提交推送后同版 CI 实跑 | — |
| 真实浏览器 / 模型 / 服务 | 未执行 | **未验证** | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置依赖环境，退修后的专项与既有回归未本地实跑；需同版 CI 验证 A→B→A 各步断言、精确 `app.text` 计数与 `_select_call`/刷新清理。
- `app.text` 精确值计数依赖当前 `_show_evidence` 每次仅输出一次完整单元与一次片段；若未来生产实现新增同值 `st.text` 输出，需要同步调整计数断言。
- 未运行公开集或 holdout，未下载数据，EA-036 未动；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件与 `tests/unit/test_policy_excerpt_alignment.py::test_apptest_duplicate_display_and_switch_do_not_leave_excerpt_residue`，再读 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_verified_source_text` / `_verified_source_excerpt` / `_show_evidence`。
2. 在已备环境运行：`pytest -q tests/unit/test_policy_excerpt_alignment.py` → `tests/unit/test_source_response_consistency.py` → `tests/unit/test_source_read_binding.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_demo_docs_contract.py` → 记忆与全量非 live。
3. 适合用户亲自做的小改动：把 `_source_view_response(source_b, ...)` 的 `unit_id` 改回 `UNIT_ID`，观察 B 成功响应被 EA-111F 拒绝；把 `source_b` 前缀改回与 A 等长，观察区间不同断言失败；把 B 片段改回与 A 等长，观察精确值区分断言变化。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 修复专项 B 成功响应显式 B 三项 ID；样本改为不同区间并断言互斥；加强 A→B→A 逐步路径/整单元/区间/独立纯文本片段/清理断言；新增本交接；完成语法、区间自检、diff 与敏感形状扫描 | 本文件、`tests/unit/test_policy_excerpt_alignment.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与相关回归，核对同版 CI 双 job，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：仅修改 `tests/unit/test_policy_excerpt_alignment.py` 的 `test_apptest_duplicate_display_and_switch_do_not_leave_excerpt_residue`：B 成功响应显式传 `source_id=SOURCE_ID_B`、`version_id=VERSION_ID_B`、`unit_id=UNIT_ID_B`；两样本改用不同长度前缀与片段，断言区间 `(4, 16)` 与 `(8, 24)` 不同；新增 `_text_values` 按 `app.text` 精确值逐步核对 A→B→切调用→A→刷新，检查路径、完整单元、新区间、独立纯文本片段、旧区间/旧片段清理与无额外 GET。新增本交接；未改生产实现、演示、文档契约、依赖、CI 或数据。
- **证据（测试输出与关键数字）**：base `c42e0dee99bd2ab71b6d843b14806cc87ec5f862`；`python3 -m py_compile tests/unit/test_policy_excerpt_alignment.py` 退出 0；区间自检 `RANGES (4, 16) (8, 24)`、`RANGE_CHECK_OK`；`git diff --check` 退出 0；新增行敏感形状扫描 0 命中；本地无 `pytest`/`streamlit` 环境，pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**。
- **风险与未核实项**：本地无预置依赖环境未实跑退修后专项与既有回归，需同版 CI 实跑确认；精确 `app.text` 计数依赖当前一次完整单元/一次片段输出；未运行公开集或 holdout，EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
