# EA-049F 库存证据契约校验退修交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-049f-inventory-threshold`
基准：`8bfc5fce`（EA-049-inventory-threshold 候选提交）
继承链：`8bfc5fce` → `c70b61ff`（EA-048）→ `a74a63aa`（EA-047F）→ `5d2953eb`（EA-047）
范围：仅修改工作台 UI、专项单测并新增本交接；未修改工具、后端、存储、模型提示、种子、权限、依赖或锁文件。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成反例复现、契约校验修复、测试扩展、回归、全量复跑、扫描与交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **严格复用库存契约**：`src/enterprise_rag/apps/enterprise_agent/ui.py` 的 `_inventory_threshold_summary` 改为通过 `contracts.InventoryData` 与 `contracts.SNAPSHOT` 校验：
  - 外层 `snapshot` 与内层 `data.snapshot` 均须为 `qh-2026-06-v1` 且一致；
  - `SKU` 限定为 `A100`/`B200`/`C300`；
  - `endpoint` 必须精确等于工具产出的相对路径 `/inventory/{sku}`，拒绝外站同路径 URL、协议相对地址、查询串、片段、尾斜杠、大小写差异及非字符串；
  - 继续使用契约的严格整数范围与 `extra="forbid"`；畸形结构或校验异常安全降级为 `None`；
  - 仍要求 EA-038 唯一绑定（`verified=True`）才输出肯定差额。
- **非库存 API 提示降级**：新增 `_suspected_inventory_api`。明确非库存（接口路径不含 `inventory` 且数据无库存字段）时省略库存提示，不阻断该 API 依据的原有展示；疑似库存但校验失败时保留“安全库存对比：未形成肯定结论”提示。未改动 `APIEvidence` 契约。
- **反例与入口测试**：`tests/unit/test_inventory_threshold.py` 由 18 项扩展到 44 项，新增：
  - 内外快照同换 `other-snapshot`、SKU 与路径同步改 `Z999`、外站同路径 URL 等反例；
  - 查询串/片段/尾斜杠/协议相对/大小写/非字符串 endpoint、额外字段、非契约 SKU、非字典 data、畸形 item 等严格校验与异常降级用例；
  - 合法 SKU 全量接受、明确非库存 API 分类与 AppTest（省略库存提示且保留依据展示）；
  - 断网 AppTest 覆盖章节入口与调用入口，确认三类反例均无肯定差额、无 `安全库存对比` 业务字段，仅保留无结论提示；
  - 原卡正例（C300 高 1、B200 低 3）、相等/超额预留、038 绑定失败、历史切换与失败不借旧值用例全部保留。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例与真实外部网络。

## 2. 入口和调用链

1. 卡面专项命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked pytest -q tests/unit/test_inventory_threshold.py
   ```

2. 显式 agent extra 复现：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q tests/unit/test_inventory_threshold.py
   ```

3. 证据绑定、演练、文档契约与工作台回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_inventory_threshold.py \
     tests/unit/test_agent_evidence_binding.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_demo_docs_contract.py \
     tests/unit/test_workbench_*.py
   ```

4. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

5. 调用链：`AppTest.from_file(ui.py)` → `show_report` → `_show_sections` / `show_tool_trace` → `evidence_links`（EA-038 唯一绑定）→ `_show_evidence(..., verified=...)` → `_inventory_threshold_summary` / `_suspected_inventory_api` → `_inventory_threshold_caption`；原有 `_available_quantity` 与 `_add_derived_evidence_fields` 继续提供可用量和白名单字段。
6. 关键函数：
   - `_inventory_threshold_summary`：契约校验 + 固定快照差额计算。
   - `_suspected_inventory_api`：区分“明确非库存”与“疑似库存但校验失败”。
   - `_inventory_threshold_caption`：生成中文对比说明。
   - `_show_evidence`：按分类决定展示肯定差额、无结论提示或省略库存提示。

## 3. 技术决策

- **复用 `InventoryData`/`SNAPSHOT` 而非重复手写校验**：契约已是 SKU、快照、数量范围和严格类型的唯一来源，复用可避免展示层与契约漂移；代价是每次渲染做一次 Pydantic 校验（数据量极小），且 `extra="forbid"` 意味着未来若扩展库存字段须先更新契约。
- **endpoint 采用精确字符串匹配**：旧 `urlsplit` 只取路径，会接受外站同路径；精确等于 `/inventory/{sku}` 与工具产出及 `evaluate.py` 的校验口径一致，同时拒绝查询串、片段、尾斜杠、大小写变体。
- **非库存 API 采用保守分类**：只有接口路径不含 `inventory` 且数据无库存字段时才判定为明确非库存；缺少 endpoint/data 或空数据等无法判断的结构仍按疑似库存处理，保留无结论提示，避免漏提示。
- **不新增契约字段**：本卡范围仅 UI/单测/交接，未改 `APIEvidence`；未来若引入多种 API 资源，建议在契约中增加显式资源类型而不是继续扩展字符串启发式。
- 以上方案由 AI 提议并实现；方向、范围与红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 `uv` 生成且被 `.gitignore` 忽略。`/tmp/uv-cache` 缺少部分 wheel 元数据，使用本地 `~/.cache/uv` 只读复制到可写 `/tmp/uv-cache2` 后离线同步，全程未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 退修复现（修复前） | 三个反例调用 `_inventory_threshold_summary(verified=True)` | 均返回肯定差额：快照同换仍为高 1；Z999 仍为高 1；外站同路径仍为高 1 |
| 卡面专项（离线） | `uv run --offline --locked pytest -q tests/unit/test_inventory_threshold.py` | 44 passed，0 failed，0.92s |
| 专项显式 agent extra | 同命令加 `--extra agent` | 44 passed，0 failed，0.93s |
| 证据绑定/演练/文档/工作台回归 | 见第 2 节命令 | 151 passed，0 failed，28.21s |
| 非 live 全量首次 | 见第 2 节命令 | 728 passed，40 skipped，1 failed，5 deselected，10 subtests passed，67.06s；失败为未改动的 CourseRAG 前端流式 AppTest 超时 |
| 失败用例隔离复跑 | `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0.79s |
| 非 live 全量复跑 | 同首次命令 | 729 passed，40 skipped，0 failed，5 deselected，10 subtests passed，38.88s |
| 语法编译 | `python3 -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_threshold.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式累计扫描 | 本卡修改/新增文件及相对主线累计 diff：常见密钥前缀、连字符长 slug、私钥头、UUID、长十六进制 | 0 命中（见下） |

说明：非 live 全量首次失败用例与本次改动文件无交集，隔离复跑与完整复跑均通过；保留首轮失败记录，不写成一次全绿。继承链见文件头；相对主线 `16680d42` 的累计差异由分支全部提交组成，本卡仅追加 3 个文件（`ui.py`、专项测试、本交接）。

## 5. 问题与风险

- 低阈值只表示固定快照下可用量低于安全库存，不是账实不符、盘点差异或 24 小时登记触发条件；界面已明示。
- 严格 `extra="forbid"` 与精确 endpoint 校验会拒绝任何偏离契约的库存证据，符合退修要求；若后续扩展库存字段或接口版本，须同步更新契约与本卡测试。
- 非库存分类为启发式：路径含 `inventory` 或数据含库存字段时按疑似库存提示无结论；若未来出现含该词的其它 API 资源，建议改为显式资源类型。
- 未验证真实浏览器布局、真实模型/数据库/库存服务、live 用例和 runner 推送后的同版双 job；这些均不能由本卡的 AppTest 合成结果替代。
- 当前改动尚未由 runner 自动提交/推送；候选提交 SHA、父链和审查状态以 runner 回执为准。

## 6. 后续接手

1. 先读 `_inventory_threshold_summary`、`_suspected_inventory_api`、`_show_evidence` 与 `tests/unit/test_inventory_threshold.py`，复跑三个退修反例与 C300/B200 正例。
2. 如后续扩展 SKU、快照或 API 资源，先改 `contracts.py` 的合法范围/资源类型，再补对应测试，不要只在展示层放宽。
3. 在真实浏览器中复核章节与调用两个入口的库存提示、边界文案和历史切换后的可见性；不要把合成 AppTest 结果写成真实服务验收。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 反例复现；`ui.py` 契约校验与非库存提示降级；专项测试 18→44 项；151 项相关回归；非 live 全量复跑；扫描、`git diff --check`、本交接 | 本文件、仓库 diff 与测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按入口复现退修反例与正例，再决定是否扩展契约资源类型或做真实浏览器验收 | 本文件第 6 节 |
