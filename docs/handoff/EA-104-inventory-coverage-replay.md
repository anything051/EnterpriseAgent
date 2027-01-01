# EA-104 库存覆盖失败重查完整演练交接（离线合成）

- 任务卡：EA-104（依赖 EA-103F-inventory-comparison-ci-fixes）
- 分支：`sol/ea-104-inventory-coverage-replay`
- 基准核对：开工 `git rev-parse HEAD` = `53e6dd46cc7985922f94253b5aba8fb04a12ca48`，与卡面 `base:` 一致；工作树干净。
- 父链（核对时）：`53e6dd46cc7985922f94253b5aba8fb04a12ca48` → `4ba64f4e517537ecb08bce7368b3a7d57df58e0b`（EA-103）→ `b910c178a8ede6469d9f65cbd9f7a63103df1b6e`（EA-102）→ `f43b85142c1b93458a3f3f2a1e1ae0d124817f97`（EA-101F）。
- 说明：任务卡引用的协调信 `coordination/ea/messages/20270101T110317Z-EA-103F-PASS-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；按任务卡正文与仓库内 EA-103F/101F/096F2 交接、测试与演示文档落实。
- 范围：仅新增 `tests/unit/test_inventory_coverage_replay.py`、新增本交接，并在 `docs/enterprise_agent_demo.md` 追加 EA-104 演示说明、`tests/unit/test_demo_docs_contract.py` 追加对应文档契约。未改产品代码、后端、请求、写入、控件、权限、分母或冲突优先；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送、未在沙盒内提交（`.git` 只读，候选提交由 runner 自动暂存生成）。
- 贡献归属：AI 按任务卡完成离线集成演练、演示文档与契约、交接与静态自查；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

1. **离线完整重查演练**（`tests/unit/test_inventory_coverage_replay.py`）：复用 `RequeryHarness`（继承 `ComparisonHarness`，沿用 `RequeryTools` 的 `inventory_timeout` 超时替身与生产形状 `/inventory/{sku}` 端点）、096F2 的记忆卡定位/状态辅助与固定种子文件；同一分析员同一会话通过 AppTest 表单与进程内 FastAPI 依次提交 2026-06-02 华南 B200 成功、C300 成功、A100 库存连续两次超时（`inventory_timeout`）部分报告、恢复后手动重新提交 A100 成功；不预置报告、不直接注入报告或替换待验计算。
2. **独立运行、审计与证据**：核对 4 个独立 `run_id`、4 次 PUT、0 次恢复、无 `/agent/tasks`；核对每轮工具调用次数（成功概览 3 次、超时概览 4 次，A100 连续两次库存调用）、销售/库存证据数据与内容摘要、唯一调用与证据绑定、跨报告证据与执行键互不相交；A100 缺项报告仅保留销售与制度证据，审计恰有两次同组库存失败（第 1、2 次，`inventory_timeout`、无证据、非复用），`stop_reason=missing_evidence`、重试 1、复用 0；旧缺项报告在后续成功只新增记录、未被改写。
3. **2/3 → 3/3 覆盖核验与种子阈值**：第三轮回选可信概览（B200）核 2/3（缺 A100，未通过核验位置按实际“会话记录”选项计算）；第四轮 A100 成功后核 3/3、旧 A100 缺项位置仍在，销售仍为 1 笔订单、6 件、¥480.00 不叠加；B200 可用 5/安全库存 8/差额 -3、C300 可用 10/安全库存 9/差额 +1、A100 可用 13/安全库存 10/差额 +3 均由 `data/enterprise_agent/demo/inventory.json` 固定种子独立推导并断言单报告阈值说明、阈值 JSON 与三商品对照表。
4. **可见记忆定位与只读提示**：显式“加载记忆”一次后，从可见情景记忆卡定位旧 A100 缺项报告（卡片无库存成功证据、状态为部分结果、SKU 说明为 A100）；报告无库存证据或库存章节，只读重查提示准确指向 A100 范围，同范围记录提示按实际选项位置指向后一次同范围 A100 成功记录；再从“会话记录”选中该成功记录复核完整三商品对照表与旧缺项位置。
5. **只读与取证分离**：回看全程仅 10 次只读 GET（3 轮界面操作各 3 次会话/会话列表/运行列表 GET，加 1 次显式加载记忆 GET），无 PUT/POST、恢复、`/agent/tasks`、原文或记忆上下文请求；操作前后四份报告、运行列表、记忆 API 与 `_work_snapshot`（PUT/建会话/恢复/规划器/工具/尝试/运行）不变；测试取证直连 `harness.client` 请求不计入 `http_log`，单独断言日志长度不变。
6. **演示文档与契约**：`docs/enterprise_agent_demo.md` 新增“库存覆盖失败重查完整演练（EA-104）”说明；`tests/unit/test_demo_docs_contract.py` 新增 `test_demo_describes_inventory_coverage_replay` 锁定关键口径与局限。

## 2. 入口和调用链

- 专项测试：`tests/unit/test_inventory_coverage_replay.py::test_apptest_inventory_coverage_failure_requery_replay`。
- 入口：`tests/unit/test_requery_comparison.py` 的 `_open_analyst` → AppTest 工作台；`_submit` 走真实表单控件与 `httpx` 重定向到进程内 FastAPI；`show_thread_runs` → `show_report`（EA-097/098/100 提示）与 `show_inventory_comparison`（EA-101/102/103 对照与范围说明）。
- 数据流：四轮合成提交 → 运行/报告/审计/证据 → 显式加载记忆 → 记忆卡定位旧 A100 缺项 → 重查提示与同范围位置指引 → 从会话记录选中后一次 A100 成功记录 → 三商品对照表与旧缺项位置 → 只读请求与前后快照比对。
- 输入为固定演示种子（合成快照与库存 JSON、制度样例）与合成 planner/tools/RAG/Redis 替身；不访问真实数据或外部服务。

## 3. 技术决策

- 直接复用 `RequeryHarness` 而非另建替身：它同时满足“复用 `ComparisonHarness`（继承关系）”与“已有 `inventory_timeout` 超时替身”，且库存端点保持生产形状 `/inventory/{sku}`，避免复制逻辑。
- 断言全部通过真实表单与进程内 FastAPI 生成的报告与记忆完成，不注入报告、不调用比较函数直接造数；旧缺项与后续成功只新增记录。
- 位置类断言（覆盖范围未通过位置、同范围提示位置、对照表来源序号、记忆来源窗口位置）均按实际运行列表/实际“会话记录”选项顺序计算，不硬编码固定序号；本仓运行列表为最新在前，测试同时校验实际选项与提示位置一致。
- 阈值期望从固定种子文件独立推导（可用量 = 在库 − 预留，差额 = 可用量 − 安全库存），不引用被测 UI 计算结果。
- 测试取证与界面读取分离：取证直连 `harness.client` 并断言不增加 `http_log`；界面回看只断言日志中的只读 GET 集合与计数。
- 以上工程决定由 AI 依据任务卡与仓库既有测试模式作出，无新增外部服务、费用或破坏性操作。

## 4. 运行与测试

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 基准核对 | 通过 | `git rev-parse HEAD` = `53e6dd46cc7985922f94253b5aba8fb04a12ca48`，与卡面一致；工作树开工干净 |
| Python 语法检查 | 通过 | `python3 -m py_compile tests/unit/test_inventory_coverage_replay.py tests/unit/test_demo_docs_contract.py` 退出 0 |
| 已跟踪文件 `git diff --check` | 退出 0 | 文档与契约测试无空白错误 |
| 新增文件空白检查 | 通过 | 新测试文件尾随空白行数 0 |
| 新增行敏感形状扫描 | 0 命中 | 对已跟踪新增行与新测试文件全行扫描（`sk-` 后 16+、`ghp_`/`gho_`/`ghs_`/`ghr_`、`AKIA`、私钥头、`xox` 令牌），只报命中数 |
| 专项 pytest | 未执行 → 未核实 | 本地无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`；按硬约束未建环境、未安装、未同步、未执行裸 `uv run`；交同版 CI |
| EA-103F/096F2 与演示契约回归 | 未执行 → 未核实 | `tests/unit/test_inventory_snapshot_comparison.py`、`tests/unit/test_comparison_memory_replay.py`、`tests/unit/test_demo_docs_contract.py` 交同版 CI；skip 不计通过 |
| 同版非 live 双 job | 未执行 → 未核实 | 由 runner 推送后触发；skip 不计通过 |
| 真实浏览器、模型及服务 | 未验证 | 本卡仅离线合成测试与静态检查 |

## 5. 问题与风险

- 本地无预置环境，专项与回归均未实跑，不声明本地通过；CI 可见性待 runner 推送后确认，若 CI 暴露真实链路缺陷将保留失败输出与状态证据反馈、不放宽断言。
- 协调信不在本仓工作树内，按任务卡正文落实；若信件另有细则以审查方核对为准。
- 运行列表顺序依赖 `started_at DESC`（仓库既有测试同口径）；测试按实际选项计算位置并同时核对顺序假设。
- 未做真实浏览器、真实模型、真实库存服务或外部服务验证。
- 沙盒禁止写入 `.git`，本卡未本地提交/推送；候选完整 SHA 由 runner 自动暂存提交产生（未核实）。

## 6. 后续接手

1. 先读本文件第 1 节与 `tests/unit/test_inventory_coverage_replay.py` 中四轮提交、报告审计、记忆定位与回看快照段，再对照 `docs/enterprise_agent_demo.md` 的 EA-104 小节。
2. 在已备环境运行专项、EA-103F/096F2 与演示契约回归及同版非 live 双 job，分列 pass/skip/fail，skip 不计通过。
3. 适合用户亲自做的小改动：把第三轮 A100 超时次数改为 1 次并观察重查提示隐藏；把第四轮 A100 改回超时并观察覆盖保持 2/3、旧缺项位置不变；调整固定种子中 A100 安全库存后观察阈值说明与对照表同步变化。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 按任务卡新增离线完整重查演练、演示说明与文档契约、交接记录，并完成语法、空白与敏感形状静态检查 | 本文件、`tests/unit/test_inventory_coverage_replay.py`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动 | 本文件第 6 节 |

## 8. 回执

- **改了什么**：新增 `tests/unit/test_inventory_coverage_replay.py`（四轮真实表单+进程内 FastAPI 演练、独立运行/审计/证据核对、2/3→3/3 与种子阈值、可见记忆定位、只读提示与位置指引、只读与取证分离）；`docs/enterprise_agent_demo.md` 追加 EA-104 说明；`tests/unit/test_demo_docs_contract.py` 追加 `test_demo_describes_inventory_coverage_replay`；新增本交接。未改产品代码。
- **证据（测试输出与关键数字）**：基准 `53e6dd46cc7985922f94253b5aba8fb04a12ca48` 一致；`py_compile` 退出 0；已跟踪 `git diff --check` 退出 0，新文件尾随空白 0；新增行敏感形状扫描命中数 0；专项/回归/同版双 job 因无预置环境未本地实跑（未核实，交同版 CI，skip 不计通过）；关键预期数字：4 次 PUT/0 恢复/4 运行、规划器 8/工具 13/尝试 13、覆盖 2/3→3/3、销售 1 笔/6 件/¥480.00、A100 13/10/+3、B200 5/8/-3、C300 10/9/+1、回看 10 次只读 GET。
- **风险与未核实项**：本地 pytest、真实浏览器、真实模型与外部服务均未验证；CI 可见性待 runner 推送后确认；协调信不在工作树内；沙盒禁止写 `.git`，未本地提交，候选完整 SHA 由 runner 自动暂存提交产生（未核实），父链如上；diff 清单为上述 4 个文件（新增测试、新增交接、演示文档、文档契约测试）。
