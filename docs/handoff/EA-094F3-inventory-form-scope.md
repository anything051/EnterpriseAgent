# EA-094F3 库存表单口径说明退修交接（离线合成）

- 任务卡：EA-094F3
- 分支：`sol/ea-094f3-inventory-form-scope`
- 基准：`origin/main` = `e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`
- 候选链：`e6c7003b` → `fac8e301` → `42549b7e` → `fea988f0`
- 退修依据：任务卡引用的 `20261231T094514Z-EA-094F2-RETURN-codex-to-muse.md`
- 范围：仅修改 `tests/unit/test_inventory_form_scope.py` 并新增本交接；未改产品代码、默认值、断言强度。

## 1. 本阶段实际实现

- `_form_children` 改为经 `_child_nodes` 读取 `Block.children`：字典时按子节点索引顺序取 values，列表时原样使用，叶节点终止递归；定位同时含“商品”与“生成报告”的表单块。保留 `_scope_captions` 的“商品之后、生成报告之前、唯一 caption、全页去重”校验。
- 两套夹具中 12 处表单内字段（商品/销售日期/区域）由 `_select`（逐项 `run`）改为 `test_demo_rehearsal._select_option`（只 `select` 不 `run`），问题同批暂存，点击“生成报告”一次提交；任务类型仍用 `_select`。
- 将原先在暂存阶段读取控件的断言移到点击提交后的同一次运行之后，使断言检查真实提交值（C300 等）；未新增或删减关键断言。
- 第二轮仅改日期、区域、问题，不重选商品；保留精确 PUT、task、工具实参、同快照哈希、唯一证据、模式与角色回归断言。

## 2. 入口和调用链

- 专项入口：`tests/unit/test_inventory_form_scope.py`
- 位置核验：`_scope_captions` → `_form_children` → `_child_nodes` 递归 `app.main`，按子节点顺序检查“商品”与“生成报告”之间的口径 caption。
- 单次提交核验：`ScenarioAPI` 路径检查 `fake.requests` / `fake.put_payloads`；`OverviewScopeHarness` 路径检查 `harness.http_log` / `harness.requests("PUT")` / `harness.tools.calls`。
- 批量暂存：`test_demo_rehearsal._select_option`（`selectbox.select(value)` 不触发 `run`），配合 `_set_question` 与 `_click(app, "生成报告")` 一次提交。

## 3. 技术决策

- **按字典值遍历子节点**：依据退修信已只读核对的 uv.lock 同版 Streamlit 1.67.0 `testing/v1/element_tree.py:3283,3306`，`Block.children` 是字典，`list(children)` 取键，导致 `_form_children` 找不到表单块；改为按索引顺序遍历 values。
- **批量暂存**：Streamlit 表单控件在 `run` 时未提交即回退默认值，逐项 `run` 会把暂存商品冲回 A100；同批 `select` 后一次点击提交可保持所选商品。
- **仅改测试**：本次无真实浏览器错传证据，不改产品代码与默认值。

## 4. 运行与测试

环境：工作树无预置 `.venv`；按硬约束未建/未装/未同步、未执行裸 `uv run`。系统 `python3` 为 3.13.13，仅用于无依赖语法编译，不代表项目运行时环境。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基线与候选链 | `git rev-parse origin/main`、`git log --oneline -4` | `origin/main=e6c7003b`，候选链 `e6c7003b→fac8e301→42549b7e→fea988f0` 一致；本地 `main` 为陈旧祖先 `16680d4`，未改动 |
| 语法编译 | `python3 -m py_compile tests/unit/test_inventory_form_scope.py` | 退出码 0 |
| 累计空白检查 | `git diff --check`、`git diff --check e6c7003b` | 均无输出，退出码 0 |
| 敏感模式扫描 | 对累计新增行执行 `sk-`+16、`ghp_`、`AKIA`、私钥形状正则自查 | 命中数均 0（仅报命中数） |
| 专项测试 | 未执行（无预置环境） | 未核实；交同版 CI 实跑，skip 不计通过 |
| 080 / 093F2 回归 | 未执行（无预置环境） | 未核实；交同版 CI 实跑 |
| 非 live 全量双 job | 未执行（runner 推送后触发） | 未核实；交同版 CI 实跑 |

## 5. 问题与风险

- 本地无预置环境，专项、回归、全量与双 job 均未核实，不声明本地通过。
- 未在真实浏览器验证；本次只针对离线合成 AppTest。
- 本地 `main` 引用落后于 `origin/main`；只以卡面基准与 `origin/main` 为准，未合并或推送。

## 6. 后续接手

1. 读 `tests/unit/test_inventory_form_scope.py` 的 `_child_nodes` / `_form_children` / `_scope_captions` 与两套夹具的批量暂存时序。
2. 在已备环境跑专项 `pytest tests/unit/test_inventory_form_scope.py -q`，再跑 080 / 093F2 回归与非 live 全量；分列 pass / skip / fail，skip 不计通过。
3. 核对 runner 推送后的同版 CI 与固定 SHA 技术终审；本卡不合并、不推送。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `_form_children` 字典子节点修复、12 处批量暂存改造、断言随提交后运行重排、静态语法/空白/敏感扫描、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码或运行命令；退修范围来自任务卡与退修信 | 本文件与任务卡 |
| 计划用户以后完成 | 在已备环境复现专项与回归、核对同版 CI、按需做小改动并记录 | 本文件第 6 节 |

## 8. 退修信逐项回执

1. **`_form_children` 字典子节点（:153、:354 失败点）**：`_child_nodes` 对 `Block.children` 字典按子节点索引顺序遍历 values，叶节点终止；定位同表单“商品 → 唯一口径 caption → 生成报告”，保留全页去重、角色与模式回归。
2. **批量暂存（:228 商品被冲回 A100）**：两套夹具 12 处（224–226、255–256、297、358–360、408–409、465）表单内商品/销售日期/区域改用 `test_demo_rehearsal._select_option`（只 select 不 run），任务类型仍用 `_select`；问题同批暂存，点击“生成报告”一次提交。
3. **第二轮不重选商品、保留强断言**：第二轮仅改日期、区域、问题，保留精确 PUT、task、工具实参、同快照哈希、唯一证据等断言；未改默认值、未改产品、未弱化或跳过断言。
4. **CI 可见性**：本地无预置环境未实跑；专项、080/093F2、非 live 全量与双 job 交同版 CI 实跑，当前均标“未核实”，skip 不计通过。
