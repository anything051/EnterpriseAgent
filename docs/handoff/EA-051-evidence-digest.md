# EA-051 派生结论摘要一致性校验交接

日期：2026-12-28（Asia/Shanghai）
分支：`sol/ea-051-evidence-digest`
基准/父提交：`ef898263`（EA-050-sales-comparison）
继承链：`ef898263` → `7832b198`（EA-049F）→ `8bfc5fce`（EA-049）→ `c70b61ff`（EA-048）→ `a74a63aa`（EA-047F）
范围：仅修改工作台 UI、专项单测并新增本交接；未修改工具、存储、后端、依赖、种子、模型提示或新增请求。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成摘要校验实现、反例与 AppTest 扩展、049F/050/工作台回归、非 live 全量复跑、扫描与交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **复用工具摘要算法**：`ui.py` 直接复用 `tools.content_digest`，避免展示层与工具层算法漂移；严格校验原始 `content_hash` 必须存在、为 64 位小写十六进制，并与严格业务契约校验后的 `data` 重新计算值一致。
- **库存阈值两入口统一校验**：新增 `_inventory_threshold_result`，先完成 EA-038 唯一绑定、固定快照、`InventoryData` 严格契约与精确 endpoint 校验，再核对摘要。报告章节与工具调用链都经 `_show_evidence`，因此两入口同时生效；摘要失败不给肯定差额，只显示“缺失 / 格式无效 / 与数据不一致”原因，不展示摘要原值。
- **销售双侧比较校验**：`_strict_sales_evidence` 在 `SalesData` 严格契约通过后核对摘要；`_sales_comparison` 对当前与另一条记录分别调用同一路径，任一侧缺失、格式异常、错配或两侧互换摘要均不出差额。原地区、日期、快照、查询版本、任务范围、唯一绑定与权限判断顺序保持有效。
- **独立有效项与报告保留**：摘要失败的库存项只取消其肯定阈值结论，不删除原报告、章节、证据定位或其他有效项；销售比较仍仅在 analyst 身份与显式选择下展示，viewer 边界不变。
- **口径说明**：库存与销售比较结果增加统一提示：摘要校验仅核对业务数据与原始摘要一致，不能证明来源真实，不覆盖查询参数，也不替代严格契约与唯一绑定。
- **测试更新**：新增 `tests/unit/test_evidence_digest.py`（35 项）；更新 `test_inventory_threshold.py`、`test_sales_comparison.py` 的合成正例为工具一致摘要，并覆盖合法单字段变化但旧摘要、两侧互换摘要、缺失、类型/长度/大小写/非十六进制/空白异常、变化后清选择、换新摘要并显式重选后才重算、两入口 AppTest 与权限边界。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交完整 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实 PostgreSQL/Redis/库存服务、真实浏览器、live 用例与真实外部网络。

## 2. 入口和调用链

1. 卡面专项命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_evidence_digest.py
   ```

2. 断网锁定专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked pytest -q tests/unit/test_evidence_digest.py
   ```

3. 049F/050 专项：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked pytest -q \
     tests/unit/test_inventory_threshold.py tests/unit/test_sales_comparison.py
   ```

4. 工作台、证据绑定、演练与文档契约回归：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_evidence_digest.py tests/unit/test_inventory_threshold.py \
     tests/unit/test_sales_comparison.py tests/unit/test_workbench_*.py \
     tests/unit/test_agent_evidence_binding.py tests/unit/test_demo_rehearsal.py \
     tests/unit/test_demo_docs_contract.py
   ```

5. 非 live 全量：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

6. 库存调用链：`AppTest.from_file(ui.py)` → `show_report` → `_show_sections` / `show_tool_trace` → `_show_evidence` → `_inventory_threshold_result` → `_content_hash_error` → `tools.content_digest`。
7. 销售调用链：`show_thread_runs` → `show_sales_comparison` → `_sales_comparison` → `_sales_record_from_run` → `_strict_sales_evidence` → `_content_hash_error` → `tools.content_digest`。

## 3. 技术决策

- **直接复用 `content_digest`**：替代方案是 UI 内复制 JSON 规范化与 SHA-256 逻辑；复用可保证与工具产出同源，代价是 UI 导入工具模块并依赖其现有纯函数行为。
- **摘要校验置于严格契约之后**：避免畸形数据被统一报成“缺摘要”，保留既有负例针对性；同时确保摘要只针对已通过严格契约的数据计算。
- **失败原因白名单化**：仅输出“证据摘要缺失 / 格式无效 / 与数据不一致”，不拼接或回显原始摘要值；未知异常按既有安全降级路径处理。
- **保留独立项与权限边界**：库存摘要失败只降级该项结论，不破坏报告或其它有效证据；销售比较不新增角色权限，也不增加任何业务写请求。
- 以上方案由 AI 提议并实现；方向、范围和红线来自任务卡及团队约束。

## 4. 运行与测试

环境：Python 3.11.15；uv 0.11.10；断网离线；工作树内 `.venv` 由 uv 生成且被 `.gitignore` 忽略；使用可写缓存 `/tmp/uv-cache2`，未联网。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面专项（精确命令） | `UV_CACHE_DIR=/tmp/uv-cache2 uv run pytest -q tests/unit/test_evidence_digest.py` | 35 passed，0 failed，2.78s |
| 卡面专项（离线锁定） | 见第 2 节命令 2 | 35 passed，0 failed，3.75s，3 条 jieba 依赖弃用警告 |
| 049F/050 专项 | 见第 2 节命令 3 | 85 passed，0 failed，4.18s |
| 工作台/证据绑定/演练/文档契约回归 | 见第 2 节命令 4 | 227 passed，0 failed，35.17s |
| 非 live 全量首次 | 见第 2 节命令 5 | 804 passed，40 skipped，1 failed，5 deselected，10 subtests passed，70.39s；失败为未改动的 CourseRAG 前端流式 AppTest 超时 |
| 失败用例隔离复跑 | `tests/unit/test_course_frontend_rbac.py::test_streamlit_login_streaming_citations_and_refusal` | 1 passed，0.91s |
| 非 live 全量复跑 | 同首次命令 | 805 passed，40 skipped，0 failed，5 deselected，10 subtests passed，47.57s |
| 语法编译 | `python3 -m compileall -q` 覆盖 UI 与 3 个专项测试文件 | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 新增/修改行：常见密钥前缀、连字符后 16 位以上 slug、GitHub/云厂商令牌、PEM 私钥头、UUID、32 位以上长十六进制 | 0 命中 |

说明：非 live 全量首轮失败与本次改动文件无交集，隔离复跑和完整复跑均通过；保留首轮失败记录，不写成一次全绿。所有 AppTest 均为断网合成，不代表真实浏览器或真实服务验收。

## 5. 问题与风险

- 摘要只核对 `data` 与原始摘要一致，不覆盖查询参数、任务范围或来源真实性；查询参数与唯一绑定仍由既有契约和 EA-038 校验负责。
- 严格摘要格式要求 64 位小写十六进制；若未来工具改为其它编码或摘要字段，须同步调整 UI 校验与测试。
- 仅验证合成报告与断网 AppTest；真实 PostgreSQL 聚合、真实库存 API、真实模型输出、真实浏览器和 live 服务未验证。
- 当前改动尚未由 runner 自动提交/推送；候选提交完整 SHA、推送后双 job、初审与固定 SHA 终审以 runner 与审查回执为准。

## 6. 后续接手

1. 先读 `_content_hash_error`、`_inventory_threshold_result`、`_strict_sales_evidence`、`_show_evidence`、`show_sales_comparison` 与 `tests/unit/test_evidence_digest.py`，复跑卡面专项。
2. 手工构造一份合法库存/销售证据，分别修改单字段、删除摘要、改坏格式、互换两侧摘要，确认无肯定差额且不显示原摘要。
3. 在真实浏览器与真实服务环境中复核定位保留、显式重选和权限边界；不要把合成 AppTest 结果写成真实服务验收。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 摘要校验复用、库存两入口与销售双侧比较接入、失败原因与口径提示、35 项专项测试、049F/050 与工作台回归、非 live 全量复跑、扫描、`git diff --check` 与本交接 | 本文件、仓库 diff、测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按第 6 节手工构造反例与真实环境复核，再决定是否扩展摘要覆盖范围或真实服务验收 | 本文件第 6 节 |
