# EA-114 交接：制度演练溯源证明

- 任务卡：EA-114（制度演练溯源证明，L1，基准 `9ba7b09`）
- 分支：`sol/ea-114-policy-demo-provenance`
- 状态：仅增强既有 `tests/unit/test_demo_rehearsal.py` 的进程内 AppTest→FastAPI 两轮演练与交接；未改样本、生产实现、权限、依赖或 CI；未合并 main、未推送。本地无预置 pytest/streamlit 环境，按硬约束未建/未装/未同步、未裸跑 `uv run`，未本地实跑 pytest/AppTest；同版非 live 双 job 待 runner 推送后 CI 实跑。

## 1. 本阶段实际实现

1. **按调用区组件范围选择读取按钮（`tests/unit/test_demo_rehearsal.py`）**：
   - 新增 `_call_entry_block`、`_section_blocks`、`_block_text`、`_text_values`、`_policy_expander`、`_source_requests` 辅助，按 `app.container` 的实际组件范围定位选中的第 3 条调用依据容器与制度原文展开区。
   - 先断言 `查看单次调用依据` 选中第 3 条（0 起始值 2），选项依次为销售汇总、库存快照、仓库制度；断言第 3 节容器含“关联工具调用：第 3 条 · 仓库制度 · 成功”，调用区含“**第 3 条调用依据** · 仓库制度 · 成功”“对应报告章节：第 3 节 · 仓库制度原文”“对应依据：仓库制度原文”“原文第 1–2 行”。
   - 依据当前会话与第二轮运行 ID 重算 `key_hash`，断言全页两个同名“读取完整原文单元”按钮的 key 依次为 `source-{key_hash}-2`（第 3 节展开区）与 `source-{key_hash}-call-3`（制度调用区）；点击调用区容器内的唯一读取按钮，不再按全页第一个同名按钮猜测。
2. **点击前后请求与工具读取证明**：
   - 点击前断言 `GET /agent/sources/` 请求为 0、`tools.policy_source_calls` 为 0。
   - 点击后断言 `GET /agent/sources/{source_id}/{version_id}/{unit_id}` 恰好 1 次且状态 200，`tools.policy_source_calls` 恰好 1 次且三项 ID 与路径一致。
3. **只在目标调用区核对展示**：
   - 断言演示制度整单元与引用片段同值（`POLICY_SOURCE_TEXT == POLICY_PASSAGE`）；目标调用区 `st.text` 精确为 `[POLICY_SOURCE_TEXT, POLICY_PASSAGE]` 两处同值。
   - 目标调用区精确断言区间 `[0, len(POLICY_SOURCE_TEXT))` 与可读第 1–N 个字符说明出现 1 次、“引用片段（纯文本）：”出现 1 次、限定说明 `SOURCE_EXCERPT_VERIFIED_NOTE` 出现 1 次。
   - 非目标区域（第 3 节展开区、各报告章节容器、其他容器）均无区间说明、纯文本片段标题或限定说明串显；章节容器 `st.text` 仍各自只有原报告章节文本。
4. **定位回章节与加载记忆后的清理**：
   - 点击“定位对应章节”后保留原定位章节与展开区断言，并断言原文 GET 仍为 1 次、工具源读取仍为 1 次、`_work_snapshot` 与基线一致、无记忆 GET；调用区与制度展开区无原文与片段结果残留。
   - 点击“加载记忆”后保留原记忆 GET 参数与工作/情景记忆文案断言，并再次断言无额外原文 GET、工具源读取不变、报告与业务执行计数不变、读取结果已清理。
5. **保留与未改**：原有销售→库存→制度两轮演练、权限、记忆、来源运行定位等业务与记忆断言全部保留；EA-109F 至 EA-112F 既有测试未删改；未改生产实现、样本、文档契约、依赖或 CI。

## 2. 入口和调用链

- 入口：`tests/unit/test_demo_rehearsal.py::test_apptest_demo_rehearsal_buttons_seed_values_and_blank_viewer`。
- 调用链：AppTest 打开 `ui.py` → 点击“定位对应调用” → `show_report` → `_show_sections`（第 3 节容器与“仓库制度原文”展开区）与 `show_tool_trace`（第 3 条调用依据容器）→ 点击调用区“读取完整原文单元” → `_queue_source_read` 写入一次性意图 → `_show_evidence` 校验一次性意图与绑定 → `request(token, "GET", "/agent/sources/{source_id}/{version_id}/{unit_id}")` → `_verified_source_text`（三项 ID 与整单元摘要）→ `_verified_source_excerpt`（`locator.start/end` 切片逐字相等与片段摘要）→ 目标调用区 `st.text` 输出整单元与独立纯文本片段、`st.caption` 输出区间与限定说明。
- 测试替身：`DemoPlanner`/`DemoTools` 仅替代模型规划与外部工具/原文服务边界；路由、鉴权、会话归属、会话存储、记忆存储与 LangGraph 图均为真实实现；报告与记忆未预载。

## 3. 技术决策

| 决策 | 采用方案 | 替代方案 | 选择依据与局限 | 决策来源 |
|---|---|---|---|---|
| 读取按钮定位 | 先定位选中的调用依据容器，再取容器内按钮并核对 `-call-3` key | 继续用全页第一个同名按钮 | 全页第一个同名按钮属于第 3 节展开区，无法证明读的是调用区；按组件容器与 key 双核对可证明范围 | 按任务卡要求 |
| 请求计数口径 | 统计 `GET /agent/sources/` 全路径并核对三项 ID | 仅查特定路径末尾状态 | 只查单路径无法发现误发其他原文请求；全路径计数同时证明零额外请求 | AI 工程决定 |
| 非目标区域断言 | 核对区间、片段标题、限定说明与 `st.text` 数量不在非目标区域串显 | 断言原文值全页不出现 | 演示样本第 3 节报告正文本身与整单元同值，直接断言原文值全页不出现会误判；改为核对读取结果载体与目标区两处 `st.text` | AI 工程决定（演示样本局限） |
| 生产缺陷处置 | 静态复核未发现需上报的生产缺陷，不改生产 | 调整生产展示逻辑 | 本卡范围仅增强演练与交接；若后续实跑发现缺陷应先报不擅改生产 | 按任务卡要求 |
| 本地环境 | 不建/不装/不同步，不裸跑 `uv run` | 临时安装 pytest/streamlit | 硬约束禁止预置外环境操作；本地只做语法、diff 与敏感形状自查 | 按任务卡要求 |

## 4. 运行与测试

| 检查项 | 实际执行 | 结果 |
|---|---|---|
| 基准核对 | `git rev-parse --short=12 HEAD` | `9ba7b09a9300`，与卡面 base 一致 |
| 语法检查 | `python3 -c "import ast; ast.parse(open('tests/unit/test_demo_rehearsal.py', encoding='utf-8').read())"` | 输出 `AST_OK` |
| diff 空白检查 | `git diff --check` | 退出 0 |
| 新增行敏感形状扫描 | 对新增测试 149 行与交接 81 行共 230 行扫描 `sk-`/`sk_` 前缀、连字符后 16 位以上 slug、`ghp_`、`AKIA`、PEM 私钥头、UUID、32 位以上十六进制 | 命中数 0 |
| 本地 pytest / AppTest（专项与 EA-109F 至 EA-112F 回归） | 未执行 | **未本地验证（未核实）**：系统 Python 3.13.13 无 `pytest`/`streamlit`，工作区无 `.venv`；按硬约束未建/未装/未同步、未裸跑 `uv run` |
| 同版非 live 双 job | 未本地触发 | **未核实**：本地不能推送；由 runner 提交推送后同版 CI 实跑 |
| 真实浏览器 / 模型 / 服务 | 未执行 | **未验证**：本卡仅离线合成测试与静态检查 |

预期行为（未实测，待 CI 核实）：点击前原文 GET 为 0；点击调用区读取按钮后恰好 1 次三项 ID GET 200 与 1 次工具源读取；目标调用区两处同值 `st.text`、区间与限定说明各 1 次；非目标区域无读取结果串显；定位回章节与加载记忆后读取结果清理、无额外原文请求、报告与业务执行计数不变；EA-109F 至 EA-112F 回归保持不变。

## 5. 问题与风险

- **逐字相符不等于结论正确**：`SOURCE_EXCERPT_VERIFIED_NOTE` 与本次断言只能证明报告引用片段与本次读取原文单元的对应切片逐字一致且片段摘要一致，不能证明来源真实性、不能证明业务结论已获支持，也不能替代权限、契约或人工复核。
- 本地无预置依赖环境，新增与既有 AppTest 未实跑；最终以 runner 推送后的同版 CI 双 job 为准。
- 演示样本“盘点异常”章节仅一行，整单元与引用片段同值；非目标区域“无串显”断言针对区间说明、纯文本片段标题、限定说明及目标区两处 `st.text`，不针对该同值正文本身。
- 静态复核未发现需上报的实际生产缺陷；若 CI 或后续实跑暴露缺陷，应先回报，不擅自修改生产实现。
- 未运行公开集或 holdout，未下载数据；EA-036 暂缓，公开子集待定；未合并 main、未推送。

## 6. 后续接手

1. 先读本文件、`tests/unit/test_demo_rehearsal.py` 的 `_call_entry_block`/`_assert_policy_read_cleared` 与制度演练断言，再读 `ui.py` 的 `_show_evidence` 文档分支与 `show_tool_trace` 调用依据区。
2. 在已备环境运行：`pytest -q tests/unit/test_demo_rehearsal.py` → `tests/unit/test_policy_excerpt_alignment.py` → `tests/unit/test_source_read_binding.py` → `tests/unit/test_source_response_consistency.py` → `tests/unit/test_workbench_evidence.py` → `tests/unit/test_memory_trace_rehearsal.py` → 全量非 live。
3. 适合用户亲自做的小改动：把调用区读取按钮的 `call-3` 断言改为 `call-2`，观察测试是否拒绝错区点击；把 `SOURCE_EXCERPT_VERIFIED_NOTE` 断言改为否定式，观察限定说明缺失能否被发现；临时给第 3 节展开区补一个读取结果，观察非目标区域串显断言是否失败。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
|---|---|---|
| AI 已完成 | 增强既有 `test_demo_rehearsal.py`：按调用区容器与 key 选择读取按钮、点击前后原文请求与工具读取计数、目标区同值 `st.text` 与区间/限定说明、非目标区无串显、定位回章节与加载记忆后的清理与计数不变；新增本交接；完成 AST、`git diff --check`、新增行敏感形状自查 | 本文件、`tests/unit/test_demo_rehearsal.py`、本地命令输出 |
| 用户已亲自完成 | 本阶段无（用户仅确认任务范围/方向，未亲自修改代码或运行测试） | — |
| 计划用户以后完成 | 考试后在已备环境实跑专项与 EA-109F 至 EA-112F 回归，核对同版 CI 双 job，并独立完成至少一项上述小改动 | 待后续记录 |

## 8. 回执摘要（改了什么 / 证据 / 风险与未核实项）

- **改了什么**：仅增强 `tests/unit/test_demo_rehearsal.py`：按实际调用区容器与按钮 key 选择制度调用区读取按钮，补齐点击前后原文请求与工具源读取证明、目标区整单元与独立片段两处同值 `st.text`、区间与可读范围及限定说明各一次、非目标区无串显、定位回章节与加载记忆后的清理与计数不变断言；保留原有业务与记忆断言；新增 `docs/handoff/EA-114-policy-demo-provenance.md`。未改生产、样本、权限、CI、依赖；未合并 main、未推送。
- **证据（测试输出与关键数字）**：基准 `9ba7b09`（短 SHA）一致；`AST_OK`；`git diff --check` 退出 0；新增测试 149 行与交接 81 行共 230 行敏感形状扫描 0 命中；点击前原文 GET 0、点击后三项 ID GET 1 次 200、工具源读取 1 次、目标区同值 `st.text` 2 处、区间/片段标题/限定说明各 1 次、定位回章节与加载记忆后原文 GET 仍为 1 且计数不变（以上为新增断言口径，非本地实跑输出）。本地 pytest/AppTest、同版非 live 双 job、真实浏览器/模型/服务均**未本地验证（未核实）**。
- **风险与未核实项**：本地无预置依赖环境未实跑；逐字相符不保证结论正确；演示样本整单元与片段同值导致非目标区断言限定为读取结果载体；静态复核未发现需上报的生产缺陷；未触 holdout、未下载公开集、EA-036 未动；候选完整 SHA 由 runner 自动暂存提交生成（未核实）。
