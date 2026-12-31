# EA-098F 同会话同范围历史提示退修交接（离线合成）

- 任务卡：EA-098F（依赖 EA-098-same-scope-history，修候选 `4b640d452f2934583651fde64250187c2505d217`）
- 分支：`sol/ea-098f-same-scope-history`
- 基准核对：开工 `git rev-parse HEAD` = `4b640d452f2934583651fde64250187c2505d217`，与卡面 `base:` 一致；`4b640d4^` = `fea79e2e3514e3c50b4456377f71f06612594d95`，与卡面累计基准一致。本工作树本地 `main` 引用为 `16680d4`（是 `fea79e2` 的祖先，落后于累计基准），累计 diff 按卡面明确 SHA `fea79e2` 计算；未发现候选链不一致。
- 说明：任务卡引用的退修信 `coordination/ea/messages/20261231T225932Z-EA-098-RETURN-codex-to-muse.md` 不在本仓工作树内，未到工作目录外查找、未直接读取；本卡按任务卡正文逐项落实。
- 范围：仅修改 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_strict_tz_datetime`、修改 `tests/unit/test_same_scope_history.py`、新增本交接。未改严格晚于比较、后端/权限/请求、控件或自动操作；未改演示文档契约；未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；未合并 main、未推送。
- 贡献归属：AI 按任务卡完成两项退修、测试补充、静态检查与纯函数冒烟；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **退修 1（CI 失败：测试预期写错）**：`tests/unit/test_same_scope_history.py` 的 `test_hint_timezone_conversion` 中，原输入 `("2026-06-02T09:30:00+08:00", "2026-06-02T02:00:00Z", 0)` 预期改为 `1`（`09:30+08:00` = `01:30Z`，`02:00Z` 晚 30 分钟）。保留原输入，并补同一基准 `09:30+08:00` 的 Z 格式同刻 `01:30:00Z` 与早一秒 `01:29:59Z` 两个预期为 `0` 的参数用例。未删除或跳过任何用例。
  - 性质区分：这是 **CI 唯一失败**，根因是测试参数预期错误，不是产品逻辑错误；原实现严格晚于比较本身正确，未改动。
- **退修 2（静态边界：UTC 转换越界）**：`_strict_tz_datetime` 将 `datetime.fromisoformat`、时区存在判断与 `astimezone(timezone.utc)` 全部放入 `try`，统一捕获 `(ValueError, OverflowError)` 并返回 `None`。`0001-01-01T00:00:00+01:00`（转 UTC 下溢）与 `9999-12-31T23:59:59-01:00`（转 UTC 上溢）按不可核实处理；仅在新解析函数内保护，未改 `_parse_datetime` 或其他时间处理。
  - 性质区分：这是**静态边界**，CI 原先未失败是因为没有覆盖越界输入；未改严格晚于比较语义。
- **新增测试**：
  - `test_hint_hidden_when_current_start_overflows_utc`：当前记录开始时间越界时 `_strict_tz_datetime` 返回 `None`，计数为 0，提示不追加。
  - `test_hint_excludes_only_overflowing_candidate`：窗口含越界候选与正常晚于当前记录的候选时，仅越界候选被排除，正常候选仍计 1 条且提示显示 1 条。
- **未完成 / 待验证**：工作树无预置 `.venv`，系统 `python3` 3.13.13 未安装 `pytest`/`streamlit`/`fastapi`/`langgraph`/`psycopg` 等；按卡面硬约束未建环境、未安装、未同步、未执行裸 `uv run`。专项、097F/096F2 回归、演示契约、同版非 live 双 job 未本地实跑，交同版 CI。

## 2. 入口和调用链

- 入口：`tests/unit/test_same_scope_history.py`；相关函数 `_strict_tz_datetime` 位于 `src/enterprise_rag/apps/enterprise_agent/ui.py`。
- 调用链：`_same_scope_history_count` 读取当前与候选 `started_at` → `_strict_tz_datetime`（严格时区 + UTC 归一化，越界返回 `None`）→ `_same_scope_completed_run` 严格晚于比较 → 计数 → `_same_scope_history_notice` 只读展示。越界当前记录使整体计数为 0；越界候选仅该候选被排除。

## 3. 技术决策

- 采用方案：把 `astimezone` 移入 `try` 并捕获 `OverflowError`（与 `ValueError` 一并返回 `None`），最小改动且不改变合法输入行为。
- 替代方案：在比较处捕获异常——会把保护扩散到调用方，且卡面要求“仅在新解析函数内保护转换”，未采用；放宽为不转换直接比较——会引入时区比较错误，未采用。
- 决策归属：方案来自任务卡退修要求；AI 负责具体实现与测试组织。

## 4. 运行与测试

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 分支/基准核对 | `git rev-parse HEAD`、`git rev-parse 4b640d4^`、`git merge-base --is-ancestor main fea79e2` | HEAD=`4b640d4`；父=`fea79e2`；本地 `main`=`16680d4` 是 `fea79e2` 祖先（落后），累计基准按卡面 SHA `fea79e2` |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_same_scope_history.py` | 退出码 0 |
| 纯函数逻辑冒烟（非正式测试） | AST 提取 `ui.py` 中实际 `_strict_tz_datetime` 函数体，用合成时间串断言 | 合法时区转换、Z 同刻/早一秒、无时区、两个越界输入全部通过；**不替代** pytest |
| 累计空白检查 | `git diff --check fea79e2...` | 退出码 0 |
| 新增行敏感形状扫描 | 对累计 diff 新增行扫描密钥形状 | 命中数：0（只报命中数） |
| 专项 `pytest` | `pytest -q tests/unit/test_same_scope_history.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 097F 回归 | `pytest -q tests/unit/test_inventory_requery_guidance.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 096F2 回归 | `pytest -q tests/unit/test_comparison_memory_replay.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 演示契约 | `pytest -q tests/unit/test_demo_docs_contract.py` | 未执行（无预置环境）→ **未核实**；交同版 CI |
| 同版非 live 双 job | runner 推送后同版 CI | 未执行 → **未核实**；skip 不计通过 |
| 真实浏览器 / 模型 / 服务 | — | 未验证 |

## 5. 问题与风险

- 本地无预置环境，所有 pytest 与同版 CI 双 job 未实跑；CI 可见性待 runner 推送后确认，不声明本地通过。
- 退修 1 属测试预期错误（CI 唯一失败），退修 2 属未覆盖的静态边界（越界转换异常）；二者性质不同，已分别修复并在测试中固化。
- 越界时间按不可核实处理，不参与计数；与既有“缺失/无时区/非法时间不计入”口径一致。
- 未做真实浏览器验证；未验证真实模型、库存服务、公开集或 holdout。

## 6. 后续接手

1. 先读本文件，再读 `ui.py` 的 `_strict_tz_datetime` 与 `tests/unit/test_same_scope_history.py` 的 `test_hint_timezone_conversion`、`test_hint_hidden_when_current_start_overflows_utc`、`test_hint_excludes_only_overflowing_candidate`。
2. 在已备环境运行专项、097F/096F2 回归、演示契约与同版非 live 双 job，分列 pass / skip / fail，skip 不计通过。
3. 适合用户亲自做的小改动：把越界候选时间改为合法但早于当前记录的时间，确认仍不计入；把正常候选时间改为与当前同刻，确认提示条数减少。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 退修 1 测试预期修正与 Z 格式补充、退修 2 越界保护与两条边界测试、语法/空白/敏感扫描、纯函数逻辑冒烟、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向与红线来自任务卡 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI 与固定 SHA 终审、按需完成第 6 节小改动并记录 | 本文件第 6 节 |

## 8. 回执（逐项对退修）

1. **退修 1（CI 唯一失败 `test_hint_timezone_conversion`）**：`2026-06-02T09:30:00+08:00` 对 `2026-06-02T02:00:00Z` 预期由 0 改为 1；保留原输入，补 `01:30:00Z` 与 `01:29:59Z` 均预期 0；未删除/跳过用例。证据：`tests/unit/test_same_scope_history.py` 的 `test_hint_timezone_conversion`。
2. **退修 2（静态边界）**：`_strict_tz_datetime` 内 `astimezone` 已受 `try/except (ValueError, OverflowError)` 保护，越界返回 `None`；补当前越界不提示、候选越界仅排除该条且正常候选仍计数两条测试。证据：`ui.py` 的 `_strict_tz_datetime`、`test_hint_hidden_when_current_start_overflows_utc`、`test_hint_excludes_only_overflowing_candidate`。
3. **硬约束**：开工核对 base=`4b640d4`、累计基准=`fea79e2`（`4b640d4^`）一致；仅离线合成，未喂真实数据、未碰 holdout、未下载公开集、EA-036 未动；无预置环境未建/未装/未同步、未裸 `uv run`；累计 `git diff --check` 退出 0；新增行敏感形状扫描命中数 0；未新增数据访问，未回显内部标识与原始请求；未合并 main、未推送。
4. **验收与 CI 可见性**：专项、097F/096F2 回归、演示契约、同版非 live 双 job 本地未实跑（**未核实**，skip 不计通过），CI 可见性待 runner 推送后确认；本地仅语法编译与纯函数逻辑冒烟通过；本地 pytest、真实浏览器、模型及服务未验证。
