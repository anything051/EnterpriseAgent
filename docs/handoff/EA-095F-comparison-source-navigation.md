# EA-095F 销售比较来源导航退修交接（离线合成）

- 任务卡：EA-095F
- 分支：`sol/ea-095f-comparison-source-navigation`
- 退修对象：`b894e003ab5349963f5110c880042c556b318cd2`
- 基准：`d27b0e09325ef3226f73dba37794ecfd0d044778`（`origin/main` 与退修对象父提交一致；本地 `main` 引用仍为陈旧祖先 `16680d4`，未改动）
- 范围：仅工作台比较导航 UI、专项测试、演示文档与契约、交接记录；未改后端、权限、依赖，未触碰 036、真实数据、holdout 或公开数据集。
- 提交状态：改动待 runner 自动提交；本卡不合并、不推送。

## 1. 本阶段实际实现

### 退修逐项对应

| 退修项 | 实际处理 | 证据 |
| --- | --- | --- |
| 1. 同日多条记录精确选中与同前缀下拉冲突 | 保留同前缀同日样例；测试改为精确核对当前“任务 ID”行唯一且属于第二条、不属于第一条；比较下拉在基础文案冲突时追加当前加载窗口序位，选中值仍为具体运行 ID；验证可见选项不同、可精确切换选中，并核对入口标签、跨报告/同报告定位反馈与失效警告不回显内部标识或原始请求 | `src/enterprise_rag/apps/enterprise_agent/ui.py` 中 `_sales_comparison_option_label`、`_sales_comparison_option_labels`、`show_sales_comparison`；`tests/unit/test_comparison_source_navigation.py::test_same_day_multiple_records_select_exact_target` |
| 2. 当前侧点击未核另一侧、指纹未覆盖证据绑定 | 意图同时记录当前运行、原比较选中运行、前日/后日运行 ID 与双侧指纹；消费时重核身份/会话/当前选择、原比较选择关系、双方运行唯一加载、重建有效比较、核侧别与双侧指纹；指纹覆盖证据 ID、调用引用、章节引用、内容摘要、快照、查询版本及指标。新增另一侧移窗、等值换绑（证据 ID 与调用/章节引用同步替换）、篡改侧别、改变比较选择等反例，其中前两组先变更合成数据再走实际按钮回调；失败清空旧焦点与比较选择且不显示成功提示 | 同文件 `_sales_record_from_run`、`_sales_navigation_fingerprint`、`_queue_sales_source_navigation`、`_consume_sales_source_navigation`；专项测试新增 `test_other_side_eviction_before_actual_current_side_click_invalidates`、`test_equal_value_evidence_rebind_before_actual_current_side_click_invalidates`、`test_pending_navigation_rejects_tampered_side`、`test_pending_navigation_rejects_changed_comparison_selection` |

### 已完成

- 同日同前缀比较项仅在有冲突时使用当前窗口序位消歧；无冲突记录保持原有文案，未改为按序位绑定。
- 双向导航（当前侧与另一侧、前日与后日）均重建原比较并核对侧别；有效路径仍保留既有跨报告清空比较、同报告保留比较与定位反馈。
- 证据指纹扩展为内部绑定核验，不回显证据 ID 或原始请求；身份变化、会话变化、只读请求边界与双向重绘回归用例保留。
- 演示文档同步说明双侧重核、同前缀序位区分与等值换绑失效；文档契约测试同步断言。

### 未完成 / 待验证

- 专项 AppTest、比较/定位回归、083F/094F3 回归、同版非 live 双 job 均未在本地实跑，交同版 CI。
- 真实浏览器与真实服务未验证；本卡仅覆盖离线合成 AppTest 设计。

## 2. 入口和调用链

- 工作台入口：`show_thread_runs` → `show_sales_comparison`。
- 比较下拉：`show_sales_comparison` → `_sales_comparison_option_labels(by_id)` → `_sales_comparison_option_label(run, window_position=...)`；仅在基础文案冲突时追加窗口序位，`selectbox` 值仍为 `run_id`。
- 入口按钮：`show_sales_comparison` 在比较 `ready` 且双侧运行均唯一加载时渲染，`on_click` 调用 `_queue_sales_source_navigation`，传入身份、会话、当前运行、原比较选中运行、目标运行、侧别、双侧运行 ID 与双侧指纹。
- 重绘核实：`show_thread_runs` 开头调用 `_consume_sales_source_navigation(identity, thread_id, runs, key)`；消费时重建 `_sales_comparison(current_run, selected_run)`，核对双方唯一运行、原选中关系、侧别和双侧指纹，失败调用 `_clear_evidence_state()` 清空旧焦点与比较选择。
- 严格绑定：`_sales_record_from_run` 复用 `evidence_links`、`_strict_sales_evidence`、唯一成功销售调用与唯一 SQL 证据校验，并返回内部证据绑定字段供指纹核验。

## 3. 技术决策

- **同前缀消歧只改可见文案**：以当前加载窗口的 1-based 序位区分冲突文案，避免暴露更多运行标识；选中值、导航意图与重核仍绑定 `run_id`，不按序位绑定。替代方案是展示更长运行 ID，但会扩大内部标识展示面，未采用。
- **原比较整体入意图、消费时重建**：意图保存原比较双方与选中关系，消费时不信任目标侧单记录，而是重建完整比较并核对侧别。替代方案是仅补查当前侧另一条记录，但难以同时覆盖选择变化、侧别篡改与等值换绑，未采用。
- **指纹覆盖实际证据绑定**：加入证据 ID、调用证据引用、章节证据引用、内容摘要、快照与查询版本，使同金额同位置下证据 ID 与引用同步替换也能被识别；这些字段仅内部参与哈希，不进入提示或回显。
- **失败即清理**：任何重核失败都清空旧依据焦点与比较选择并告警，不切换当前记录、不跳相邻记录、不重算或提交。
- 以上工程决策由 AI 按任务卡与现有工作台模式作出；未改变后端接口、权限或依赖。

## 4. 运行与测试

环境：工作树无预置 `.venv`；系统 `python3` 为 3.15.3，未安装 `pytest` / `streamlit`。按硬约束未创建环境、未安装/同步依赖、未执行裸 `uv run`。以下为实际执行的静态检查；运行测试交同版 CI。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基准核对 | `git rev-parse HEAD`、`git rev-parse origin/main`、`git rev-parse main`、`git merge-base --is-ancestor` | 开工时 `HEAD=b894e003`、`origin/main=d27b0e09`、退修对象父提交 `d27b0e09`，候选链一致；本地 `main=16680d4` 为陈旧祖先，未改动 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_comparison_source_navigation.py tests/unit/test_demo_docs_contract.py` | 退出码 0 |
| 累计空白检查 | `git diff --check`、`git diff --check d27b0e09325ef3226f73dba37794ecfd0d044778` | 均无输出，退出码 0 |
| 新增行敏感模式扫描 | 对累计新增行执行 `sk-` 后 16+ 字符、`ghp_`、`AKIA`、私钥形状正则自查 | 命中数：`sk=0`、`ghp=0`、`akia=0`、`private_key=0` |
| 专项 AppTest | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_comparison_source_navigation.py` |
| 比较/定位回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `tests/unit/test_sales_comparison.py`、`test_comparison_status.py`、`test_sales_breakdown.py`、`test_workbench_evidence.py` 等相关回归 |
| 083F / 094F3 回归 | 未执行（无预置环境） | 未核实；交同版 CI 执行 `pytest -q tests/unit/test_requery_comparison.py tests/unit/test_inventory_form_scope.py` |
| 同版非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑，skip 不计通过 |

## 5. 问题与风险

- 本地无预置环境，所有 AppTest 与回归均未本地实跑；不声明本地测试通过。
- 新增“先变更合成数据再走实际按钮回调”用例依赖同版 Streamlit AppTest 回调在重绘前使用按钮原参数；需同版 CI 实跑确认。
- 未做真实浏览器验证；未验证真实服务。
- 本地 `main` 引用落后于 `origin/main`；只以卡面基准与 `origin/main` 为准，未合并或推送。
- 036、后端、权限、依赖均未改动。

## 6. 后续接手

1. 阅读 `ui.py` 中 `_sales_record_from_run`、`_sales_navigation_fingerprint`、`_queue_sales_source_navigation`、`_consume_sales_source_navigation`、`_sales_comparison_option_labels` 与 `show_sales_comparison`。
2. 在已备环境运行专项 `pytest -q tests/unit/test_comparison_source_navigation.py`，再运行比较/定位与 083F/094F3 回归，分列 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版非 live 双 job 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 退修逻辑、同前缀消歧、证据绑定指纹、双侧重核、专项测试、演示文档与契约、交接记录、静态语法/空白/敏感扫描 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码或运行命令；退修范围来自任务卡与 EA 技术负责人退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |
