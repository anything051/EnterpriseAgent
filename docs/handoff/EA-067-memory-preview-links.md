# EA-067 记忆预览反向标注交接

日期：2026-12-29（Asia/Shanghai）
分支：`sol/ea-067-memory-preview-links`
基准：`c34808f0`（EA-066 候选；开工前已核对当前 HEAD 与卡面基准一致）
父链（短 SHA，最近 6 个）：`c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f`
范围：仅修改工作台 `ui.py`、既有工作台测试与新增 EA-067 专项测试、本交接；未改 API、存储、权限、模型、依赖、演示文档、种子或迁移。断网合成，未触碰 holdout、外部服务、密钥、付费或发布；036 继续暂缓。
贡献归属：AI 按任务卡实现反向标注、专项测试、回归与交接；任务卡方向、范围与红线来自团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **复用 059F 严格匹配结果**：`_show_memory_preview` 仍只调用一次 `_memory_preview_rows`，将返回的 `matched` 与 `position` 交给新增的 `_memory_preview_links`；不按正文、裸序号或内部标识重新猜测，也不新增预览请求。
- **按层级与可见序号反向定位**：`_memory_preview_links` 以 `(tier, position)` 为临时键，把返回项序号映射到已加载列表的可见卡片；`show_memory` 在卡片标题下追加“本次示例召回第 N 条”。同一卡片被多个返回项指向时列出全部序号，例如“第 2、4 条”；重复序号去重后按返回顺序展示。
- **预览汇总区分返回项**：保留原“服务实际返回 N 条（按返回顺序展示）”文案，新增“返回项关联：已关联 X 条，未关联 Y 条。”，并明确未关联只表示未与当前已加载列表严格对应，不等于未召回，也不代表进入历史载荷或模型采纳。计数按实际返回条数，重复返回不会合并为唯一卡片数。
- **保留 058F/059F**：卡片原有顺序、正文、来源/归属、有效期、替代关系、来源运行定位与详情均不变；仅插入一条预览关联说明。未持久化映射、未展示 memory_id/fact_key/source 等内部字段、未补取内容。
- **状态清理**：关联映射是每次渲染的局部变量；空返回、异常载荷、预览请求失败、刷新记忆、列表失效、身份/线程切换、角色降权或当前状态不匹配时，旧映射不会继续渲染，也不新增请求或写入。
- **专项测试**：新增 `tests/unit/test_memory_preview_links.py`，用真实进程内 AppTest 覆盖：真实路由下预览第 1 条对应已加载列表第 2 条、跨层同可见序号、重复返回同卡片、未关联与内容/状态不匹配、重复已加载条目时不猜测、只读、刷新/空/异常/失败/失效/身份/线程/降权清理、058F 替代关系与 059F 来源定位。
- **既有测试同步**：`tests/unit/test_workbench_memory.py` 的“全部关联”断言改为核对“已关联 N 条，未关联 0 条”，避免新增汇总文案与旧负向断言冲突；其余既有行为未改。
- **未完成/待验证**：runner 自动提交后的候选完整 SHA、密钥扫描与推送、推送后同版双 job、小黄初审与固定 SHA 技术终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live、holdout、真实模型采纳未验证。

## 2. 入口和调用链

1. 卡面专项（本地离线缓存环境）：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv sync --offline --locked --extra agent
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q tests/unit/test_memory_preview_links.py
   ```

2. 记忆专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py
   ```

3. 演示与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q \
     tests/unit/test_demo_*.py tests/unit/test_workbench_*.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync pytest -q -m 'not live'
   ```

5. 调用链：`show_memory` →（仅分析员、当前线程、显式点击）`_load_memory_preview` → `GET /agent/memories/context` → `_show_memory_preview` → `_memory_preview_rows`（059F 双侧严格契约匹配）→ `_memory_preview_links`（临时 `(层级, 可见序号)` 反向映射）→ 已加载卡片循环插入 `_memory_preview_link_caption`。058F 替代关系仍由 `memory_sections` → `_memory_relations` 生成；059F 来源定位仍由 `_memory_run_id` 与 `定位来源运行` 按钮处理。

## 3. 技术决策

- **复用同一次渲染结果而非重建匹配**：反向标注直接消费 `_memory_preview_rows` 的输出，避免预览区与卡片区采用两套规则造成漂移。AI 提议。
- **键使用 `(tier, position)` 而非 position 或 memory_id**：满足“层级与可见序号共同定位”，避免工作记忆第 2 条与情景记忆第 2 条串位；不在渲染层读取/展示内部标识。AI 提议。
- **重复返回列出全部序号**：同一已加载卡片被多个返回项严格匹配时显示“第 2、4 条”，同时汇总仍按返回项计数；若已加载列表自身重复导致候选不唯一，则保持未关联，不猜。AI 提议。
- **映射不进入 session state**：关联仅在 `show_memory` 当轮局部存在，随空/异常/刷新/失效/切换/降权自然消失，不产生持久化映射、额外请求或写入。替代方案是缓存映射，但会扩大状态失效面，未采用。AI 提议。
- **汇总明确区分关联与召回**：显示返回条数下的已关联/未关联计数，并写明未关联不等于未召回、不代表历史载荷或模型采纳，避免把当前列表匹配结果说成服务端召回结论。AI 提议。
- 决策归属：以上均为 AI 按任务卡与既有 058F/059F/066 结构作出的工程决定；任务卡方向、范围与红线由团队/用户确认。

## 4. 运行与测试

环境：macOS（Asia/Shanghai）、Python 3.11.15（项目 `.venv` 由 uv 管理）、离线缓存 `UV_CACHE_DIR=/tmp/uv-cache-full`；未启动 PostgreSQL、Redis、Ollama、库存服务或网络。首次 `--offline --no-sync` 因 `.venv` 为空失败，随后从本地完整缓存执行 `uv sync --offline --locked --extra agent`（无网络）；卡面命令在已备环境中按 `--no-sync` 复跑。

| 检查 | 命令 | 实际结果 |
| --- | --- | --- |
| 卡面专项 | `pytest -q tests/unit/test_memory_preview_links.py` | 4 passed，0 failed，3.02s |
| 定向回归 | `pytest -q tests/unit/test_memory_preview_links.py tests/unit/test_workbench_memory.py tests/unit/test_memory_rehearsal.py tests/unit/test_demo_docs_contract.py` | 43 passed，0 failed，14.56s |
| 记忆专项 | `pytest -q tests/unit/test_memory_*.py tests/unit/test_tiered_memory.py` | 85 passed，0 failed，6.36s |
| 演示与工作台回归 | `pytest -q tests/unit/test_demo_*.py tests/unit/test_workbench_*.py` | 112 passed，0 failed，45.03s |
| 非 live 全量首次 | `pytest -q -m 'not live'` | 1 failed，979 passed，40 skipped，5 deselected，10 subtests passed，116.81s；失败为既有 `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` AppTest 15s 超时 |
| 失败用例隔离复跑 | 同用例单独执行 | 1 passed，0 failed，0.79s |
| 非 live 全量复跑 | `pytest -q -m 'not live'` | 980 passed，40 skipped，0 failed，5 deselected，10 subtests passed，88.87s |
| 空白检查 | `git diff --check` | 见第 8 节 |
| 敏感形态扫描 | 对最终 diff 新增行与新增文件扫描 7 类模式 | 见第 8 节 |

关键断言：

- 真实路由用例先核对已加载情景记忆顺序为“较新无关、较旧匹配”，再核对 `/agent/memories/context` 只返回匹配项；AppTest 渲染“第 1 条 · 情景记忆 · 对应已加载列表第 2 条”，且只在情景记忆第 2 张卡片显示“本次示例召回第 1 条”。
- 跨层用例同时存在工作记忆第 2 条、情景记忆第 2 条与语义记忆第 2 条，三者分别标注返回序号 1、2、4（情景重复返回）与 3，未发生裸序号串位。
- 未关联用例返回 6 条，汇总“已关联 4 条，未关联 2 条”；内容不一致与状态不匹配项均不标注。
- 清理用例逐步验证空返回、坏载荷、读取超时、刷新、列表失效、角色降权、身份切换与线程切换后无旧标注；整个过程中无非 GET 记忆/任务请求，无记忆写入。
- 058F 用例保留“本行已被第 2 条直接替代”和“本行直接替代第 1 条”的双向关系；059F 用例保留来源文案与“定位来源运行”按钮。

说明：40 个 skip 为未配置迁移测试数据库；5 个 deselected 为 live 用例；非 live 首次 CourseRAG AppTest 超时为既有偶发问题，隔离复跑与全量复跑均通过。新测试为断网合成 AppTest，不代表真实模型、数据库、库存服务或浏览器验收。

## 5. 问题与风险

- 关联只针对当前已加载列表；若列表被服务端 limit 截断或响应不完整，界面会安全显示未关联，不补取内容，也不推断未召回。
- 预览返回重复项会列全序号；已加载列表自身存在重复候选时保持不猜。未验证真实服务在极端重复/分页响应下的展示。
- 未验证真实浏览器布局与窄屏可读性；未验证真实 PostgreSQL/Redis/Ollama/库存服务、live 用例、holdout 或真实模型采纳。
- 未执行 runner 密钥扫描、自动提交、推送及推送后的同版双 job；未进入初审/终审，未合并 main。
- 036 继续暂缓，本卡未触碰。

## 6. 后续接手

1. 先读 `ui.py` 的 `_memory_preview_rows`、`_memory_preview_links`、`_memory_preview_link_caption`、`_show_memory_preview`、`show_memory` 卡片循环；再读 `tests/unit/test_memory_preview_links.py` 的四条 AppTest 用例。
2. 复现顺序：先跑卡面专项，再跑记忆专项与演示/工作台回归，最后跑非 live 全量；确认 40 skip 与 5 deselected 的来源。
3. 适合用户亲自做的小改动：把预览响应中同一记忆复制两次，确认卡片显示“第 2、4 条”；把已加载列表中的匹配项改为 `active=false` 后刷新，确认旧标注消失；把预览 query 改为其他值，确认整体降级为“召回预览数据未知”且无旧标注。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 复用 059F 匹配结果实现反向标注、汇总计数与边界文案、专项 AppTest、既有测试同步、回归/非 live 全量、空白与敏感扫描、交接文档 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节复现反例、核对 runner 推送后的同版双 job 与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-067-memory-preview-links`
- 当前基准/父提交短 SHA：`c34808f0`（完整 40 位 SHA 见最终回执；候选提交由 runner 自动提交）
- 父链（短 SHA，最近 6 个）：`c34808f0` ← `cddfcdfe` ← `fae462cf` ← `e6e3939d` ← `76a79df6` ← `1be3936f`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory.py`；新增 `tests/unit/test_memory_preview_links.py`、`docs/handoff/EA-067-memory-preview-links.md`
- 空白检查：`git diff --check` 退出码 0，无输出
- 扫描结果：对最终 diff 新增行、新增文件与修改文件全文执行 7 类模式扫描（OpenAI `sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥标记、UUID、32 位以上长十六进制），三类范围均 `hits=0`
- 未验证边界：真实浏览器/网络/模型/PostgreSQL/Redis/库存服务、live、holdout、runner 自动提交后的候选 SHA、推送后同版双 job、初审与固定 SHA 终审
