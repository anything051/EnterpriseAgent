# EA-094F2 库存表单口径说明退修交接

- 任务卡：EA-094F2
- 分支：`sol/ea-094f2-inventory-form-scope`
- 基准：`origin/main` = `e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`
- 候选链：`e6c7003b` → `fac8e301` → `42549b7e`
- 退修依据：任务卡引用的 `20261231T084039Z-EA-094F-RETURN-codex-to-muse.md`
- 范围：仅修改 `tests/unit/test_inventory_form_scope.py` 并新增本交接；未改产品代码。

## 1. 本阶段实际实现

- `_scope_captions` 改为从 AppTest 元素树定位同时包含“商品”和“生成报告”的表单块，校验口径说明位于“商品”之后、“生成报告”之前，且表单内唯一、全页无额外同前缀说明；不再依赖源码字符串拼接或缩进。
- `ScenarioAPI` 夹具补齐 overview 两轮与 inventory 模式的提交时序断言：选择表单字段并填写问题后仍无写请求，点击“生成报告”后恰好新增一次 PUT；第二轮只改日期、区域和问题，不重选商品，仍回读 `sku=C300`。
- `OverviewScopeHarness` 夹具同步补齐 overview 两轮与 inventory 模式的时序断言：点击前无新增 PUT、无工具调用、无其他非 GET 请求；点击后恰好一次 PUT。
- 保留并强化原有任务、工具参数、唯一库存证据及同快照哈希断言；新增 inventory 报告 `content_hash` 与第一轮、与 `content_digest(InventoryData)` 的一致性校验。
- 保留模式切换（overview / inventory / sales / policy）和受限角色（viewer）回归断言。
- 未改 `src/` 产品代码，未触碰 EA-036、holdout、真实数据或公开集。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_inventory_form_scope.py`
- 位置核验：`_scope_captions` → `_form_children` → `app.main.children` 递归定位表单块；按子节点顺序检查“商品”与“生成报告”之间的说明。
- 单次提交核验：`ScenarioAPI` 路径检查 `fake.requests` / `fake.put_payloads`；`OverviewScopeHarness` 路径检查 `harness.http_log` / `harness.requests("PUT")` / `harness.tools.calls`。
- 提交后回读：`OverviewScopeHarness` 继续通过 `_runs(harness, thread_id)` 回读任务与报告，并核对唯一 `api` 证据、快照、端点、数据和哈希。

## 3. 技术决策

- **位置核验采用 AppTest 元素树，而非源码文本匹配**：避免 `st.caption` 源码拼接、换行或缩进变化造成假通过/假失败，直接验证用户可见顺序。
- **时序核验同时检查请求与工具调用**：表单内字段选择在 AppTest 中显式触发 rerun，但不应产生 PUT 或工具调用；点击提交后才允许一次 PUT，从而区分“字段暂存”和“提交”。
- **保留第二轮不重选商品的路径**：继续验证同 SKU 下只改日期、区域和问题时库存参数不被误改，并保留同快照哈希对照。
- **未修改产品代码**：本次退修仅补测试和交接；任务卡未提供真实浏览器错传证据，不能据此改动产品行为。

## 4. 运行与测试

环境：工作树内无预置 `.venv`；按任务卡硬约束，未新建或同步环境、未安装依赖、未执行裸 `uv run`。系统 Python 为 `3.15.3`，仅用于无依赖语法编译，不代表项目运行时环境（项目要求 Python 3.11–3.12）。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基线与候选链 | `git rev-parse HEAD`、`git rev-parse origin/main`、`git log --oneline` | `origin/main=e6c7003b`，候选链 `e6c7003b → fac8e301 → 42549b7e` 一致；本地 `main` 指针为陈旧祖先 `16680d4`，未改动 `main` |
| 语法编译 | `python3 -m py_compile tests/unit/test_inventory_form_scope.py` | 退出码 0 |
| 累计空白检查 | `git diff --check`、`git diff --check e6c7003b`；新增 handoff 行尾空白检查 | 均无输出，退出码 0 |
| 敏感模式扫描 | 对累计新增行执行四类 shell 等价正则自查 | 四类命中数均为 0（仅报命中数） |
| 专项测试 | 未执行（无预置环境） | 未核实；交同版 CI 实跑，skip 不计通过 |
| 080 / 093F2 回归 | 未执行（无预置环境） | 未核实；交同版 CI 实跑 |
| 非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑 |

## 5. 问题与风险

- 本地无预置环境，所有 pytest、回归和 CI 结果均未核实；不声明本地通过。
- 未在真实浏览器验证布局、表单交互或错传；本次只验证离线合成 AppTest。
- 本地 `main` 引用落后于 `origin/main`；本卡只以卡面基准和 `origin/main` 为准，未合并或推送 `main`。
- 未发现需要改动产品代码的证据；若同版 CI 仍暴露错传，应按“控件值 → PUT payload → 回读 task/证据 → 触发顺序”顺序保留证据后再决定是否退修产品。

## 6. 后续接手

1. 先读 `tests/unit/test_inventory_form_scope.py` 的 `_form_children`、`_scope_captions` 与两套夹具的提交时序断言，再看 `src/enterprise_rag/apps/enterprise_agent/ui.py` 的表单渲染区。
2. 在已备环境中运行专项 `pytest tests/unit/test_inventory_form_scope.py -q`，再运行 080 / 093F2 回归与非 live 全量；分别记录 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版 CI 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 表单位置核验、两套夹具与库存模式提交时序断言、保留并强化任务/工具/证据/哈希断言、静态语法与空白检查、敏感模式扫描、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；退修范围来自任务卡与退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |

## 8. 退修信逐项回执

1. **表单提交时序**：两套夹具均增加“字段暂存期间无写请求、点击一次仅一次 PUT”的断言；overview 两轮与 inventory 模式均覆盖。
2. **第二轮只改日期、区域和问题、不重选商品**：两套夹具均保留并断言商品控件仍为 `C300`，PUT/task 中 `sku=C300`。
3. **不跳过/削弱 task、工具参数、唯一库存证据、同快照哈希**：原有断言保留；新增 PUT 精确 payload、inventory 证据哈希与 `content_digest` 校验。
4. **`_scope_captions` 位置核验**：已改为表单元素树顺序校验，要求说明位于商品之后、提交按钮之前且唯一，不再绑定源码拼接/缩进。
5. **保留已过模式和受限角色回归**：overview / inventory / sales / policy 切换与 viewer 角色断言保留。
6. **未证实真实浏览器错传、勿改产品**：未改产品代码；真实浏览器与线上行为标注为未核实。
