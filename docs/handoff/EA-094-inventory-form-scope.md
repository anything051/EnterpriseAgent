# EA-094 库存表单口径说明交接（离线合成）

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-094-inventory-form-scope`
基线：`e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`（开工核对：当前 `HEAD` 与 `origin/main` 均为该提交，与卡面 `base` 一致；本地 `main` 引用停留在较早的 `16680d4`，是 `origin/main` 的祖先，不是本卡基线）
范围：仅在“商品”控件附近增加静态口径说明、专项离线 AppTest、演示文档与契约、本交接；未改接口、请求、权限、报告逻辑、记忆、排序、依赖、锁文件、runner、EA-036、公开集或 holdout。

## 1. 本阶段实际实现

- **商品控件静态口径说明**：`src/enterprise_rag/apps/enterprise_agent/ui.py` 新增 `OVERVIEW_FORM_SCOPE_NOTICE` 与 `INVENTORY_FORM_SCOPE_NOTICE`，并在“商品”下拉框之后用 `st.caption` 固定输出。
  - 业务概览：`口径说明：销售日期与区域只筛选销售汇总，不影响库存；库存仅按商品查询固定快照，非实时数据，且无仓区维度。`
  - 库存快照：`口径说明：库存仅按商品查询固定快照，非实时数据，且无仓区维度。`
  - 说明为纯静态文案，不含数字、不预告取数成功、不展示推测数值；切换任务类型时随控件分支整体重绘，不残留旧说明，也不触发任何写请求。
- **专项 AppTest**：新增 `tests/unit/test_inventory_form_scope.py`（3 项）。
  - 覆盖业务概览与库存快照两模式的静态说明、模式切换后说明与控件无残留（销售模式不显示商品控件与说明）、切换全程无写请求。
  - 覆盖同 SKU `C300` 先后以 `2026-06-01 华东` 与 `2026-06-02 华南` 提交业务概览：`sku` 保持不变，仅 `day`/`region` 变化；库存模式提交载荷仅含 `kind`/`question`/`sku`，不含 `day`/`region`。
  - 覆盖静态文案无数字/无成功与库存数值承诺，并锁定 UI 源码位置与演示文档口径。
- **演示文档**：`docs/enterprise_agent_demo.md` 增加“商品控件口径说明”段落，说明两模式文案、不预告成功、不展示数值、切换无残留/无额外提交、同 SKU 换日期区域时商品参数不变。
- **未完成/待验证**：runner 敏感扫描后的自动提交、候选完整 SHA、推送后同版非 live 全量双 job、小黄初审与固定 SHA 技术终审均尚未发生。

## 2. 入口和调用链

- 启动入口：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `main` → `_render_workbench`。
- 静态说明位置：`_render_workbench` 中 `with st.form(f"task-{kind}")` → `if kind in {"overview", "inventory"}` → `st.selectbox("商品", ...)` 之后 `st.caption(...)`。
- 数据流：`kind` 决定显示 `OVERVIEW_FORM_SCOPE_NOTICE` 或 `INVENTORY_FORM_SCOPE_NOTICE`；文案不读取任何接口、报告、任务或记忆数据，不改变 `payload` 字段。
- 测试入口：`tests/unit/test_inventory_form_scope.py`，复用 `ScenarioAPI`、`_open_app`、`_select`、`_submit_report` 与真实 AppTest；工具、模型与外部服务均为合成替身。

## 3. 技术决策

- **选择**：把口径说明做成 `ui.py` 顶层常量，并紧贴“商品”控件用 `st.caption` 静态渲染。
- **替代方案**：在报告或库存证据区重复说明需要展开或查看结果才能看到，无法在提交前解释筛选口径；新增后端字段超出本卡范围。
- **依据**：任务卡要求“仅在商品控件附近加静态说明”；静态常量不引入请求、状态或报告逻辑变更，便于测试与文档契约锁定。
- **局限**：说明只解释筛选与查询口径，不代表真实库存来源已验证，也不保证模型采纳；真实浏览器视觉布局与换行未核实。

## 4. 运行与测试

环境：工作树内没有预置 `.venv`；按任务卡硬约束，未新建或同步环境、未安装依赖、未执行裸 `uv run`，也未本地运行 pytest。系统 `python3` 为 3.13.13，仅用于无依赖的语法编译检查。

| 验证 | 实际命令 | 结果 |
| --- | --- | --- |
| 基线核对 | `git rev-parse HEAD`、`git rev-parse origin/main` | 均为 `e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`，与卡面一致 |
| 语法编译 | `python3 -m py_compile src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_form_scope.py` | 退出码 0 |
| 累计 diff 空白检查 | `git diff --check` | 无输出，退出码 0 |
| 敏感模式扫描（新增行与修改/新增文件全文） | `sk-` 后 16+ 字符、`ghp_` 16+、`AKIA` 16 位、`BEGIN ... PRIVATE KEY` 形状 | 命中数 0（回执只报命中数） |
| 专项测试（`tests/unit/test_inventory_form_scope.py`） | 未执行（无预置环境） | 未验证；交同版 CI 实跑 |
| 080 / 093F2 回归 | 未执行（无预置环境） | 未验证；交同版 CI 实跑 |
| 同版非 live 全量双 job | 未执行（runner 推送后触发） | 未验证；skip 不计为通过 |

## 5. 问题与风险

- 本地无预置环境，因此所有 pytest、080/093F2 回归与非 live 全量结果均未核实；不声明任何本地通过结果。
- 本卡为断网合成 AppTest；不代表真实浏览器布局、真实库存服务、真实模型采纳或线上效果已验证。
- 本地 `main` 引用落后于 `origin/main`（`16680d4` vs `e6c7003`）；本卡只以卡面 `base` 与 `origin/main` 为准，未改动或合并 `main`。
- 未触碰 holdout、公开集、真实数据与 live 用例；未改 EA-036。

## 6. 后续接手

1. 阅读顺序：先看 `src/enterprise_rag/apps/enterprise_agent/ui.py` 顶部两个常量与 `_render_workbench` 表单区；再看 `tests/unit/test_inventory_form_scope.py` 三组用例；最后对照 `docs/enterprise_agent_demo.md` 的“商品控件口径说明”段落。
2. 复现顺序：在已备环境中先运行卡面专项，再运行 `tests/unit/test_workbench_overview_scope.py` 与 `tests/unit/test_memory_conflict_rehearsal.py`，最后运行非 live 全量并分列 pass/skip/fail；skip 不计为通过。
3. 适合用户亲自做的小改动：把业务概览文案中的“不影响库存”改为更明确的“不改变库存查询范围”，同步更新文档与测试；新增一个“制度查阅”角色用例，确认不显示商品控件与口径说明；把库存模式文案改成两模式共用常量，确认两处渲染仍无残留。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 商品控件静态口径说明、两模式与切换专项 AppTest、同 SKU 换日期区域参数断言、演示文档与契约、语法与空白检查、敏感模式扫描、本交接 | 本文件、仓库 diff、静态命令输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版非 live 双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-094-inventory-form-scope`
- 基线提交：`e6c7003b06fe7ea65a8ef1d42180dd9ea209accf`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`docs/enterprise_agent_demo.md`；新增 `tests/unit/test_inventory_form_scope.py`、`docs/handoff/EA-094-inventory-form-scope.md`
- 敏感模式扫描：新增行与修改/新增文件全文 4 类模式均 0 命中
- 未验证边界：本地专项/回归/非 live 全量、真实浏览器布局、真实库存服务与模型、live 用例、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
