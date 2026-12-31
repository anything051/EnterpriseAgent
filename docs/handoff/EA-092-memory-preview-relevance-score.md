# EA-092 工作台记忆预览词面相关分展示交接

日期：2026-12-31（Asia/Shanghai）
分支：`sol/ea-092-memory-preview-relevance-score`
基线：`5891aa4`（EA-091 交付提交；完整 40 位 SHA 见最终回执）
范围：仅修改 EA 工作台记忆预览 UI、相关测试与本交接；未改接口、权限、排序、评分公式、存储、持久化、依赖或锁文件，未新增请求，未下载或运行公开集，未触碰 holdout，未改 EA-036。
贡献归属：AI 按任务卡实现并执行专项、相关、同版非 live 全量验证、敏感模式与格式自查并记录交接；方向与红线来自任务卡及团队约束；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 已关联条目展示服务端分数 | 已完成 | 仅对当前 analyst、同线程、同题且严格关联成功的预览行，把 context 已返回的 `score` 格式化为四位小数并追加到该行说明旁 |
| 词面相关分说明 | 已完成 | 至少展示一个有效分数时追加说明：“词面相关分（0 至 1，四位小数）由服务端返回，仅用于排序；不能证明记忆包含答案、代表置信度或已被模型采纳。” |
| 非法分数拒显 | 已完成 | 缺失、布尔、字符串、非有限（nan/inf/-inf）、越界（<0 或 >1）及非数值类型一律不展示，不回显原值，也不写入预览行 |
| 未关联项不显分 | 已完成 | 未通过双向严格关联的条目仍显示“未关联”，即使响应携带有效分数也不展示 |
| 不重算、不改序 | 已完成 | UI 只读取 context 响应中的 `score` 与既有返回顺序，不调用评分函数、不排序；合成反例用乱序分数验证界面保持响应顺序 |
| 原边界与默认文案保留 | 已完成 | 保留超 8 条整体拒显、满 8 条与不足 8 条上限文案、双向对应、错题拒显、默认示例问题说明与隐私字段隐藏；未新增原文、内部字段、请求、持久化或权限 |
| 合成反例 | 已完成 | 新增非法分数矩阵单测与 8 条非法分数 AppTest；新增合成响应乱序分数、未关联带分、切换与刷新清理 AppTest；超 8 条响应携带有效分数时整体拒显 |
| 089 进程内真实路由 AppTest | 已完成 | 扩展真实路由测试：核对两预设逐项分数与次序、库存题通知分数高于事实、切换/刷新/切线程/降权清理、无模型和工具调用 |
| 回归 | 已完成 | 专项、相关回归与同版非 live 全量均执行，详见第 4 节 |
| runner 推送后流程 | 未验证 | 候选完整 SHA、同版双 job、初审与固定 SHA 终审由后续流程核实 |

## 2. 入口和调用链

- UI 实现：`src/enterprise_rag/apps/enterprise_agent/ui.py`
  - `MEMORY_PREVIEW_SCORE_NOTE`：词面相关分口径说明常量。
  - `_memory_preview_score_text(item)`：只接受非布尔 `int`/`float`、有限且位于 `[0, 1]` 的分数，返回四位小数字符串；其他值返回 `None`。
  - `_memory_preview_rows(...)`：仅在 `position is not None` 的严格关联行上调用上述校验，校验通过才给该行附加 `score` 文本；未关联或非法值不附加。
  - `_show_memory_preview(...)`：在既有“第 i 条 · 层级 · 对应已加载列表第 p 条”后追加“ · 词面相关分 x.xxxx”；有有效分数时追加口径说明；未关联行保持原样。
- 专项入口：`tests/unit/test_workbench_memory_preview.py`（23 个用例）。
- 真实路由链路：`WorkbenchHarness` → 进程内 FastAPI `TestClient` → 真实 `/agent/memories/context` → `MemoryService.context` → `select_relevant_memories` → `render_context`；AppTest 只读取响应中的 `score`，不在前端重算。
- 相关期望更新：`tests/unit/test_memory_rehearsal.py` 的 `_expected_preview_lines` 按同一规则为真实路由预览行补上分数文本。

## 3. 技术决策

- **分数校验放在 UI 展示层，不改服务端契约**：任务只授权 EA 预览 UI、测试与交接；服务端 `MemoryItem.score` 已存在且由 `select_relevant_memories` 写入。AI 按任务卡实施。
- **只对严格关联成功的行附加 `score`**：沿用 `_memory_preview_rows` 已有双向关联判断，未关联项不显分，避免把响应中无法对应的分数错误归到已加载行。AI 按任务卡实施。
- **非法分数静默省略且不回显原值**：缺失、布尔、字符串、非有限、越界值不进入行字典、不进入界面文本；比显示“未知”更不易泄露原始载荷。AI 按任务卡实施。
- **有效分数才追加口径说明**：避免没有展示任何分数时出现无对应内容的说明；默认说明文案保持不变。AI 按任务卡实施。
- **保留原测试契约**：仅在分数有效时新增行字段，既有精确比较 `_memory_preview_rows` 返回结构的测试保持通过；`test_memory_rehearsal.py` 仅同步新展示文案的期望行。AI 按任务卡实施。

## 4. 运行与测试

环境说明：当前工作树没有 `.venv`，沙盒不允许写 `~/.cache/uv`，因此未执行安装、未联网、未改锁文件；使用本机 Python 3.11.15 加只读 uv 缓存归档叠加层运行等价 `pytest` 命令。卡面原样 `uv run pytest -q tests/unit/test_workbench_memory_preview.py` 未由执行方直接执行，留给 runner 环境实跑。

### 4.1 专项

- 命令：`PYTHONPATH="src:tests/unit:<只读 uv 缓存叠加层>" <python3.11> -m pytest -q tests/unit/test_workbench_memory_preview.py`
- 结果：`23 passed, 3 warnings in 5.95s`。

### 4.2 相关回归

- 命令：`... -m pytest -q tests/unit/test_workbench_memory_preview.py tests/unit/test_workbench_memory.py tests/unit/test_memory_preview_links.py tests/unit/test_memory_context_truncation.py tests/unit/test_memory_context_path.py tests/unit/test_history_report_binding.py tests/unit/test_memory_selector_query_terms.py tests/unit/test_memory_rehearsal.py`
- 结果：`78 passed, 3 warnings in 28.15s`。

### 4.3 同版非 live 全量

- 命令：`... -m pytest -q -m "not live"`
- 结果：`1204 passed, 40 skipped, 5 deselected, 3 warnings, 10 subtests passed in 174.33s`。
- 过程记录：首次全量有 1 项 `tests/unit/test_memory_rehearsal.py::test_memory_rehearsal_connects_list_preview_and_planner_context` 失败，原因是该既有测试对预览行做精确等值比较、尚未包含新增分数文案；同步 `_expected_preview_lines` 后单跑 `1 passed in 2.14s`，随后全量复跑通过。
- 跳过与排除：40 项跳过（未配置 `RAG_TEST_DATABASE_URL` / `ENTERPRISE_TEST_READER_URL` 等数据库与可选依赖路径）；5 项 live 用例按 `-m "not live"` 显式排除。

### 4.4 真实路由关键数字

以下为 `test_apptest_memory_preview_real_route_dual_presets_order_links_and_isolation` 中固定合成种子经真实 `/agent/memories/context` 返回并由界面展示的分数，不是生产数据或模型结果。

- 默认示例问题（8 条，按返回顺序）：`0.4804 / 0.3901 / 0.3901 / 0.3901 / 0.3649 / 0.3402 / 0.3208 / 0.3043`。
- 库存补货问题（8 条，按返回顺序）：`0.7489 / 0.6407 / 0.6217 / 0.5975 / 0.4553 / 0.4553 / 0.4553 / 0.4553`。
- 库存题通知高于事实：两条同步通知分数为 `0.7489`、`0.6407`，两条目标事实分数为 `0.6217`、`0.5975`，`min(通知) > max(事实)` 断言通过。

### 4.5 格式与敏感模式自查

- `git diff --check`：无输出，退出码 0。
- 对完整 diff 新增行（389 行）执行 7 类模式扫描（`sk` 前缀、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位以上、PEM 私钥标记、UUID、32 位以上长十六进制）：`hits=0`。
- 仓内文件仅保留短 SHA，完整 40 位基线 SHA 只写入最终回执。

## 5. 问题与风险

- **卡面命令未由执行方原样实跑**：本地无 `.venv` 且 uv 缓存只读；已用同 Python 3.11 与只读缓存叠加层完成等价测试，runner 仍需按卡面命令实跑确认。
- **展示语义边界**：词面相关分只反映服务端词面重合度与排序用途，不能证明记忆包含答案、代表置信度或已被模型采纳；界面已明确说明。
- **未验证项**：runner 自动提交后的候选完整 SHA、推送后同版双 job、小黄初审、EA 技术负责人固定 SHA 终审、真实浏览器/数据库/模型/外部服务、公开集与 holdout。
- **跳过项**：数据库相关与缺失可选依赖的 40 项跳过未在本轮验证；live 用例未运行。
- **未触碰项**：未改 EA-036、未改既有归档、未安装新依赖、未改评分公式与排序、未改接口或权限。

## 6. 后续接手

1. 阅读顺序：先看 `ui.py` 的 `MEMORY_PREVIEW_SCORE_NOTE`、`_memory_preview_score_text`、`_memory_preview_rows` 与 `_show_memory_preview`；再看 `tests/unit/test_workbench_memory_preview.py` 的非法分数矩阵、合成 AppTest 与真实路由分数断言。
2. 复现顺序：在具备依赖的环境先跑卡面专项；再跑第 4.2 节相关回归与第 4.3 节非 live 全量；核对两预设分数次序、库存题通知高于事实、切换与降权清理。
3. 适合用户亲自做的小改动：把合成响应中的两个有效分数对调，确认界面按返回顺序显示而不重排；把某条有效分数改成字符串或 `nan`，确认界面不回显；在真实路由测试中把库存题通知内容改为普通事实，观察“通知高于事实”断言变化。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 预览分数校验与展示、口径说明、合成反例、真实路由分数断言、既有期望同步、专项/相关/非 live 全量验证、敏感模式与格式自查、本交接 | 本文件、仓库 diff、第 4 节测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现并完成小改动；核对 runner 推送后的同版双 job、初审与固定 SHA 终审 | 本文件第 6 节 |

## 8. 回执信息

- 分支：`sol/ea-092-memory-preview-relevance-score`
- 基线（父提交）：`5891aa4`（EA-091 交付提交；完整 40 位 SHA 见最终回执）
- 父链（短 SHA，最近 8 个）：`5891aa4` ← `26fe2b4` ← `f64810b` ← `afbe268` ← `d414409` ← `53f4ee8` ← `5ae0ba5` ← `7a24914`
- 候选提交：待 runner 敏感扫描后自动暂存、提交并推送；本地未提交、未推送、未合并 `main`
- diff 清单：修改 `src/enterprise_rag/apps/enterprise_agent/ui.py`、`tests/unit/test_workbench_memory_preview.py`、`tests/unit/test_memory_rehearsal.py`；新增 `docs/handoff/EA-092-memory-preview-relevance-score.md`；无其他文件改动
- 敏感模式扫描：完整 diff 新增行 7 类模式 0 命中；`git diff --check` 无输出
- 未验证边界：卡面 `uv run pytest` 原样命令、runner 自动提交后的候选完整 SHA、推送后同版双 job CI、初审与固定 SHA 终审、真实浏览器/数据库/模型/外部服务、公开集与 holdout
