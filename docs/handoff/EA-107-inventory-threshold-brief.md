# EA-107 库存低于安全线只读归纳交接（离线合成）

- 任务卡：EA-107（依赖 EA-106-inventory-comparison-cost）
- 分支：`sol/ea-107-inventory-threshold-brief`
- 基准核对：开工 `git rev-parse HEAD` = `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be`，与卡面 `base:` 一致；工作树开工干净。
- 父链（核对时）：`3535a7ba6bb47d6cad0e6720b305ef2ba026e9be`（main，EA-106 合并后）→ `3928a00cd74f4659b376c0280216f88d7a34bf64`（EA-105F2）→ `ffbdd2c5033f67f41bb7d858ef7ad2338139c576`（EA-105F）→ `a9da1e2821302a49366d8b242fe24486e07bb511`（EA-105）→ `f8ec6c42681caf96bb17e95f4f857056ea9cec1d`（main，EA-104）。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T190609Z-EA-106-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内 EA-106/105F2/104 交接、测试和实现落实。
- 范围：仅改 `src/enterprise_rag/apps/enterprise_agent/ui.py`（只读归纳与展示）、新增 `tests/unit/test_inventory_threshold_brief.py`、在 `docs/enterprise_agent_demo.md` 追加 EA-107 演示说明、在 `tests/unit/test_demo_docs_contract.py` 追加文档契约、新增本交接。未改请求、控件、写入、缓存、权限、后端、CI 或依赖；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送、未本地提交（候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成产品展示、离线合成测试、演示与契约、直接函数实测、静态自查与交接；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

1. **同次去重归纳数据**：`_inventory_comparison` 在既有 `INVENTORY_SKUS` 固定顺序与去重循环内，直接用已核验记录的整数 `difference` 生成 `threshold_brief`（`low`、`equal`、`verified`）；不解析 `差额（可用量−安全库存）` 格式化文案、不二次读取证据、不增加 `evidence_links` 解析次数。
2. **只读归纳展示**：`_inventory_threshold_brief_lines` 仅在 `status == "ready"` 且归纳结构合法时生成两条只读 caption，显示于 ready 逐行表旁：
   - 第一条：`低于项数/已核验商品数 = N/M`；按固定顺序列低于项 `SKU（差额 ±X，来源第 … 条）`；等于安全库存单独辨别且不计入低于；明确未核验商品不参与、不推断其达标（有缺证时列出缺少可信报告的 SKU）。
   - 第二条：仅限已核验商品与当前固定快照，不合计不同商品缺口、不按区域或销售归因、不建议采购量、不暗示实时缺货，本归纳只读。
3. **原有优先级保持**：`show_inventory_comparison` 仍在非分析员直接返回、冲突与核验不足提前返回、非 ready 不展示表格；归纳只挂在 ready 分支，因此冲突、核验不足、不可用及受限角色均不展示。既有表格、来源序号、历史原因、覆盖说明、冲突溯源和对照边界均未改。
4. **测试覆盖**（`tests/unit/test_inventory_threshold_brief.py`）：合成 AppTest 覆盖多项低于固定顺序与重复快照合并来源序号、等于与无低于且有缺证、冲突/核验不足/不可用/受限角色隐藏、重排与窗口移出及切会话、标识不泄漏与只读、同次解析次数不增加；并覆盖 EA-104 四轮口径（B200 差额 -3，2/3 时 1/2，3/3 时 1/3，旧 A100 超时不重复计数）。未改 EA-106/105F2/销售既有测试，保留其回归。

## 2. 入口和调用链

- 入口：`show_inventory_comparison`（仅 `role == "analyst"`）→ `_inventory_comparison(runs, current_run_id=...)`。
- 数据流：已加载窗口行 → `_completed_overview_comparison_record`（沿用既有严格校验）→ 去重与冲突优先 → ready 行与 `threshold_brief` → `_inventory_threshold_brief_lines` → `st.caption`。
- 展示顺序：对照口径 caption → 固定快照 caption → `st.table(summary["rows"])` → 归纳两条 caption → 原来源序号/边界/核验范围说明。
- 专项测试：`tests/unit/test_inventory_threshold_brief.py`。

## 3. 技术决策

- **复用同次计算而非重新解析**：归纳字段直接在 `_inventory_comparison` 去重循环里从 `record["difference"]` 整数生成，避免解析展示文案和重复调用 `evidence_links`；由 AI 按任务卡约束决定。
- **固定顺序与来源序号**：沿用 `INVENTORY_SKUS` 顺序与同组 `positions`，重复同值快照并列来源序号，与表格口径一致。
- **独立边界 caption**：在归纳旁明示不合计缺口、不归因区域/销售、不建议采购量、不暗示实时缺货与只读边界，避免对业务问题作超出核验范围的推断。
- **不改原分支结构**：保持冲突、核验不足、不可用与受限角色原有提前返回，未新增状态或控件。

## 4. 运行与测试

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` = `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be`，与卡面一致；工作树开工干净 |
| Python 语法检查 | 通过 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_threshold_brief.py` 退出 0 |
| 直接函数实测（空桩第三方导入） | 通过 | 在 CPython 3.13.13 上以空桩处理未参与被测函数的第三方导入，直接调用真实 `_inventory_comparison` 与 `_inventory_threshold_brief_lines`：多项低于/重复快照、等于+缺证、冲突隐藏、EA-104 2/3→3/3 全部断言通过 |
| `git diff --check` | 退出 0 | 已跟踪修改无空白错误；新文件尾随空白检查通过 |
| 新增行敏感形状扫描 | 0 命中 | 对新增行与新测试/交接/文档全行扫描（`sk-` 后 16+、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥头、`xox` 令牌），只报命中数 |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| EA-106/105F2/104/099 与销售、演示契约回归 | 未执行 → 未核实 | 交同版 CI；skip 不计通过 |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未本地实跑，不声明本地通过；CI 可见性待 runner 推送后确认，若 CI 暴露真实链路缺陷将保留失败输出与状态证据反馈、不放宽断言。
- 本地直接函数实测使用空桩处理未参与被测函数的第三方导入，虽执行真实 `_inventory_comparison`/`_inventory_threshold_brief_lines` 代码，但不等价于完整依赖环境下的 pytest 运行；AppTest 交互、只读请求与不泄漏断言交同版 CI 实跑。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 归纳为历史固定快照的只读分类，不代表实时缺货、库存服务状态或采购建议；未核验商品不参与，不推断其达标。
- 沙盒未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节与 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `INVENTORY_THRESHOLD_BRIEF_*`、`_inventory_threshold_brief_lines`、`_inventory_comparison` 的 `threshold_brief` 段，再看 `tests/unit/test_inventory_threshold_brief.py`。
2. 在已备环境运行本专项、EA-106/105F2/104/099、销售与演示契约回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把 A100 安全库存改为与可用量相等，观察它从低于项移到“等于安全库存（单独辨别）”；把 B200 库存改为超时缺项，观察低于项数/已核验商品数从 1/2 变化并显示未核验不参与；在重复 B200 快照前插入异值记录，观察冲突优先使归纳与表格一并隐藏。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡新增只读归纳与展示、离线合成专项测试、演示文档与契约、交接记录，并完成语法、空白、敏感形状与直接函数静态/离线实测 | 本文件、`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_threshold_brief.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、本地命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 双 job 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：在 `ui.py` 的 ready 库存对照表旁新增只读归纳（复用同次去重整数差额，固定顺序列低于项 SKU/差额/来源序号，报低于项数/已核验商品数，等于单独辨别，未核验不参与且不推断达标，边界声明不合计缺口/不归因/不建议采购/不暗示实时缺货/只读）；冲突、核验不足、不可用及受限角色仍不展示。新增 `tests/unit/test_inventory_threshold_brief.py`，同步 `docs/enterprise_agent_demo.md` 与 `tests/unit/test_demo_docs_contract.py`，新增本交接。未改请求、控件、写入、缓存、权限或后端。
- **证据（测试输出与关键数字）**：基准 `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be` 一致；`py_compile` 退出 0；`git diff --check` 退出 0；新增行敏感形状扫描命中数 0；直接函数实测全部通过，关键输出包括：多项低于 `2/3` 且 `A100（差额 -4，来源第 2 条）、B200（差额 -3，来源第 3、4 条）`；等于+缺证 `0/2` 且 `A100（差额 0，来源第 2 条）`、`缺少可信报告：B200`；EA-104 四轮口径 `1/2`（B200 来源第 3 条、缺 A100）→ `1/3`（B200 来源第 4 条、A100 +3 不算低于、旧 A100 超时仍在核验说明但不重复计）；冲突返回 `[]` 归纳。本地 pytest、EA-106/105F2/104/099 与销售/演示契约回归、同版非 live 双 job、真实浏览器、模型与服务均未验证（未核实，交同版 CI，skip 不计通过）。
- **候选完整 SHA / 父链 / 累计 diff 清单**：候选完整 SHA 由 runner 自动暂存提交产生（未核实）；父提交 `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be`（main，EA-106 合并后），父链见文首；对 main `3535a7ba6bb47d6cad0e6720b305ef2ba026e9be` 累计 diff 清单：`src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_inventory_threshold_brief.py`、`tests/unit/test_demo_docs_contract.py`、`docs/enterprise_agent_demo.md`、`docs/handoff/EA-107-inventory-threshold-brief.md`。
- **风险与未核实项**：本地无预置环境，未执行 pytest 与任何回归/双 job，不声明本地通过；本地直接函数实测经空桩处理未使用导入，不等价完整依赖环境或 AppTest 交互；协调信不在工作树内；沙盒未本地提交，候选完整 SHA 未核实。
