# EA-095 销售比较来源导航交接（离线合成）

- 任务卡：EA-095
- 分支：`sol/ea-095-comparison-source-navigation`
- 基准：`d27b0e09325ef3226f73dba37794ecfd0d044778`（与开工时 `HEAD`、`origin/main` 一致；本地 `main` 引用为陈旧祖先 `16680d4`，未改动）
- 范围：仅工作台 UI、专项测试、演示文档与契约测试；未改后端、权限、依赖，未触碰 036、真实数据、holdout 或公开数据集。

## 1. 本阶段实际实现

- 在 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的销售报告只读比较区新增两个只读入口：“查看前日销售依据”“查看后日销售依据”，仅在 `_sales_comparison` 返回 `ready` 且两侧运行均可唯一定位时渲染。
- 新增 `sales-source-nav-` 意图队列：按钮回调只记录身份、会话、当前运行、目标运行、日期/地区与绑定指纹；下一次重绘时由 `_consume_sales_source_navigation` 重新核实身份、会话、当前选择、目标运行唯一性、严格销售证据绑定、日期/地区与指纹。
- 核实通过后复用既有 `trace-call-{key_hash}` 与 `section-focus-{key_hash}` 定位销售调用与章节；跨报告时按既有规则清空比较选择并明确提示“原比较选择已清除，未自动重算或提交”；当前记录本身为前日/后日时保留比较选择并只定位当前报告依据。
- 核实失败（来源移出加载窗口、身份/会话变化、绑定变化等）时清空旧依据焦点与比较选择，提示 `SALES_SOURCE_NAV_INVALID_WARNING`，不切换当前记录、不跳到相邻记录，不重算或提交。
- 新增 `tests/unit/test_comparison_source_navigation.py`，覆盖有效比较入口、当前记录为前日/后日两向点击、同日多条记录精确选中、多调用/多章节严格绑定、重绘保持、部分报告/错配/重复绑定无入口、来源移窗、当前记录移窗、身份变化、会话变化与只读 HTTP 边界。
- 点击前来源移窗/身份/会话变化用例通过直接写入与按钮回调同结构的待核实意图模拟状态变化；有效点击与重绘仍走真实 AppTest 按钮回调。
- 更新 `docs/enterprise_agent_demo.md` 增加“比较来源导航（EA-095）”演示说明；`tests/unit/test_demo_docs_contract.py` 增加对应文档契约。

## 2. 入口和调用链

- 工作台入口：`show_thread_runs` → `show_report` → `show_sales_comparison`。
- 入口按钮：`show_sales_comparison` 在 `summary["status"] == "ready"` 后调用 `_queue_sales_source_navigation`（`on_click`）记录意图。
- 重绘核实：`show_thread_runs` 开头调用 `_consume_sales_source_navigation(identity, thread_id, runs, key)`。
- 严格绑定：`_sales_record_from_run` 复用 `evidence_links`、`_strict_sales_evidence`、唯一成功销售调用与唯一 SQL 证据校验，并返回 `section_index`、`call_index`、`section_number`、`call_number`。
- 比较结果：`_sales_comparison` 仍按后日减前日输出差额与拆分；新增字段只用于内部定位，不改变展示口径。
- 焦点定位：核实通过后写入 `trace-call-{key_hash}` 与 `section-focus-{key_hash}`，由既有 `show_tool_trace` 与 `_show_sections` 消费；`_sync_evidence_focus` 继续校验焦点一致性。

## 3. 技术决策

- **点击队列 + 重绘重核**：使用 `on_click` 记录意图，再在重绘入口重核，避免在按钮回调中直接依赖旧渲染数据。替代方案是点击时直接改当前运行并设置焦点，但无法在来源移窗/身份变化时安全失效。
- **绑定指纹**：指纹包含运行标识、日期、地区、章节索引、调用索引与销售指标；任一项变化都使入口失效，不按列表顺序或调用序号猜测。
- **同报告保留比较、跨报告清空比较**：当前记录就是前日/后日时只定位当前报告依据；切换到另一条报告时按既有规则清空比较选择并提示，不自动重算。
- **失败即清理**：任何重核失败都清空旧焦点与比较选择并告警，不切换当前记录，不残留旧依据。
- **只读边界**：导航只改本地会话状态，不新增 HTTP 请求；重绘仅产生既有只读 GET 刷新，不提交、不恢复、不写记忆。
- 以上工程决策由 AI 按任务卡与现有工作台模式作出；未改变后端接口、权限或依赖。

## 4. 运行与测试

环境：工作树无预置 `.venv`；系统 `python3` 为 3.13.13，未安装 `streamlit` / `pytest`。按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。以下为实际执行的静态检查；专项与回归交同版 CI 实跑，当前均标“未核实”。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基准核对 | `git rev-parse HEAD`、`git rev-parse origin/main`、`git rev-parse main` | `HEAD=origin/main=d27b0e09325ef3226f73dba37794ecfd0d044778`；本地 `main=16680d4` 为陈旧祖先，未改动 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_comparison_source_navigation.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 空白检查 | `git diff --check`、`git diff --check d27b0e09325ef3226f73dba37794ecfd0d044778` | 均无输出，退出码 0 |
| 敏感模式扫描 | 对累计新增行执行 `sk-` 后 16+ 字符、GitHub 令牌前缀、AWS 访问键前缀、私钥形状正则自查 | 命中数均 0（仅报命中数） |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_comparison_source_navigation.py` |
| 083F / 094F3 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py` |
| 同版非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑，skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，专项 AppTest、083F/094F3 回归与同版非 live 双 job 均未在本地实跑；不声明本地测试通过。
- 新增按钮位于 `st.columns` 内，需在同版 Streamlit 1.67.0 的 AppTest/真实浏览器中确认布局与可点击性。
- 未做真实浏览器验证；本卡仅面向离线合成 AppTest。
- 本地 `main` 引用落后于 `origin/main`；只以卡面基准与 `origin/main` 为准，未合并或推送。
- 036、后端、权限、依赖均未改动。

## 6. 后续接手

1. 阅读 `ui.py` 中 `SALES_SOURCE_NAV_*`、`_sales_navigation_fingerprint`、`_queue_sales_source_navigation`、`_consume_sales_source_navigation`，以及 `show_thread_runs` 的消费位置和 `show_sales_comparison` 的按钮渲染位置。
2. 在已备环境运行 `pytest -q tests/unit/test_comparison_source_navigation.py`，再运行 `tests/unit/test_sales_comparison.py`、`tests/unit/test_comparison_status.py`、`tests/unit/test_sales_breakdown.py`、`tests/unit/test_requery_comparison.py`、`tests/unit/test_inventory_form_scope.py`，分列 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版 CI 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 比较来源导航 UI、重核与安全失效逻辑、专项 AppTest、演示文档与契约、交接记录、静态语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码或运行命令；范围来自任务卡与 EA 技术负责人信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |
