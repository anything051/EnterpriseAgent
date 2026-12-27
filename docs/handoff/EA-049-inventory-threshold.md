# EA-049 库存安全阈值差额展示交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-049-inventory-threshold`
基准：`c70b61f`（EA-048-demo-rehearsal，父链见最终回执）
范围：仅修改 EnterpriseAgent 工作台展示与单测，并新增本交接；未修改工具、后端、存储、模型提示、种子、权限、依赖或锁文件。断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成实现、单测、回归、全量复跑、扫描与交接；任务卡方向、范围和红线由团队/用户确认；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **工作台阈值展示**：在 `src/enterprise_rag/apps/enterprise_agent/ui.py` 增加固定快照库存安全阈值对比。对通过 EA-038 唯一绑定的 API 库存证据，在现有业务字段旁展示 `SKU`、`固定快照`、`可用量`、`安全库存`、`安全库存差额（可用量−安全库存）` 与 `阈值对比`（`低于`/`等于`/`高于`）。可用量仍按 `max(在库 − 预留, 0)` 计算；超额预留得到 0，不把负数当作可用量。
- **边界隔离**：只在 `evidence_links` 唯一匹配成功时传入 `verified=True`；异常、错配、重复证据、多个成功调用、多个章节引用、缺字段、非法数量、SKU/接口/快照不一致时，只显示“未形成肯定结论”，不输出肯定阈值对比。比较完全由当前报告证据即时计算，不写入会话状态，切换历史运行不会借用上一运行值。
- **口径说明**：在库存证据旁明确固定快照比较范围；不预测缺货、不生成采购量、不发起业务操作；销售按日及地区汇总，库存按商品独立查询；低于阈值不等于账实不符，也不触发 24 小时差异登记制度。
- **专项测试**：新增 `tests/unit/test_inventory_threshold.py` 共 18 项，覆盖 048 固定种子 C300（可用 10 比 9 高 1）与 B200（可用 5 比 8 低 3）、销售聚合不变、相等/超额预留、非法输入、038 绑定异常、AppTest 销售与库存分列、失败、历史切换与不借旧运行值。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交 SHA、推送后的同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例与真实外部网络。

## 2. 入口和调用链

1. 卡面专项命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_inventory_threshold.py
   ```

2. 文档、048 演练、038 绑定与工作台回归命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q \
     tests/unit/test_inventory_threshold.py \
     tests/unit/test_agent_evidence_binding.py \
     tests/unit/test_demo_rehearsal.py \
     tests/unit/test_demo_docs_contract.py \
     tests/unit/test_workbench_*.py
   ```

3. 非 live 全量命令：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'
   ```

4. 调用链：`AppTest.from_file(ui.py)` → `show_report` → `_show_sections` / `show_tool_trace` → `evidence_links`（EA-038 唯一绑定）→ `_show_evidence(..., verified=...)` → `_inventory_threshold_summary` → `_inventory_threshold_caption`；原有 `_available_quantity` 与 `_add_derived_evidence_fields` 继续提供可用量和白名单字段。
5. 关键函数：
   - `_valid_inventory_quantity`：校验非布尔整数且 `0..100000`。
   - `_inventory_endpoint_sku`：解析 `/inventory/{sku}` 路径并剔除查询串/片段。
   - `_inventory_threshold_summary`：仅对已唯一绑定、同快照、SKU 与接口一致、数量合法的 API 证据返回差额与分类。
   - `_inventory_threshold_caption`：生成中文对比说明。
   - `_show_evidence`：在原有 038 白名单证据展示旁增加阈值结果或“未形成肯定结论”。

## 3. 技术决策

- **沿用 038 唯一绑定，不另建匹配规则**：阈值结论只消费 `evidence_links` 的 `matched` 结果；失败调用、错工具、重复证据、歧义调用/章节均不进入肯定分支。选择依据是避免展示层绕过已有证据采纳规则；局限是原始证据字段仍按 038 既有行为展示，但不会被解释为肯定阈值结论。
- **不持久化阈值结果**：每次渲染从当前报告证据计算，不把对比写入 `session_state`。这样切换历史、身份或运行不会借用其他运行值；代价是每次渲染重复做纯计算，数据量很小。
- **固定快照静态对比**：要求外层与 `data.snapshot` 一致且非空，输出差额和 `低于/等于/高于`；不生成预测、采购量或业务动作。未硬编码快照值，便于固定快照切换时仍按证据自身快照比较，但不会跨快照比较。
- **非法输入拒绝**：数量必须是 `0..100000` 的整数（拒绝布尔值、字符串、负数与超界），并要求 SKU 与库存接口路径一致。这样超额预留仍可计算为 0，但缺字段、错配和非法数量不给肯定结论。
- **边界文案显式化**：把销售/库存口径和“低阈值不等于账实不符、不触发 24 小时制度”放在证据旁，避免用户把库存阈值与盘点差异或销售聚合混为一谈。

## 4. 运行与测试

环境：Python 3.11.15；`UV_CACHE_DIR=/tmp/uv-cache`；断网离线缓存；工作树内 `.venv` 由 `uv` 生成且已被 `.gitignore` 忽略。

| 检查 | 命令/范围 | 结果 |
| --- | --- | --- |
| 卡面专项（原样） | `uv run pytest -q tests/unit/test_inventory_threshold.py` | 18 passed，0 failed，0.59s |
| 专项离线复现 | `uv run --offline --locked --extra agent pytest -q tests/unit/test_inventory_threshold.py` | 18 passed，0 failed，0.55s |
| 文档/048/038/工作台回归 | 见第 2 节命令 | 125 passed，0 failed，26.47s |
| 非 live 全量首次 | `uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'` | 702 passed，40 skipped，1 failed；失败为未改动的 CourseRAG 前端流式 AppTest 15 秒超时 |
| 失败用例隔离复跑 | 同一 CourseRAG 用例单独运行 | 1 passed，0.92s |
| 非 live 全量复跑 | 同首次命令 | 703 passed，40 skipped，0 failed，5 deselected，10 subtests passed，38.86s |
| 语法编译 | `python3 -m compileall -q src/enterprise_rag/apps/enterprise_agent/ui.py tests/unit/test_inventory_threshold.py` | 通过 |
| 空白检查 | `git diff --check` | 通过，无输出 |
| 敏感模式扫描 | 本卡新增/修改文件：`sk-`/`sk_`、连字符后 16 位以上 slug、`ghp_` 20 位以上、`AKIA` 16 位、PEM 私钥头、UUID、长十六进制 | 0 命中 |

说明：首次全量失败与本次改动文件无交集；单独复跑和完整复跑均通过，因此保留首轮失败记录，不把它写成一次全绿。

## 5. 问题与风险

- 低阈值只表示固定快照下可用量低于安全库存，不是账实不符、盘点差异或 24 小时登记触发条件；界面已明示。
- 证据字段仍遵循 EA-038 白名单展示；未唯一绑定的证据可以查看原始字段，但不会得到肯定阈值结论。
- 未验证真实浏览器布局、真实模型/数据库/库存服务、live 用例和 runner 推送后的同版双 job；这些均不能由本卡的 AppTest 合成结果替代。
- 当前改动尚未由 runner 自动提交/推送；候选提交 SHA、父链和审查状态以 runner 回执为准。

## 6. 后续接手

1. 先读 `_inventory_threshold_summary`、`_show_evidence` 与 `tests/unit/test_inventory_threshold.py`，再运行卡面专项命令复现 C300/B200 两个实点。
2. 如后续扩展 SKU 或快照，先同步 `contracts.py` 的合法范围，再扩充本卡测试中的固定数据与接口路径校验。
3. 在真实浏览器中复核阈值字段、边界文案和历史切换后的可见性；不要把合成 AppTest 结果写成真实服务验收。

## 7. 个人贡献账本

| 归属 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | `ui.py` 阈值展示与边界隔离、`test_inventory_threshold.py` 18 项测试、文档/工作台回归、非 live 全量复跑、扫描、`git diff --check`、本交接 | 本文件、仓库 diff 与测试输出 |
| 用户已亲自完成 | 本卡未记录用户亲自编写代码、运行命令或复核实验；方向、范围与红线来自任务卡及团队约束 | 本文件第 1 节与任务卡 |
| 计划用户以后完成 | 考试后按入口复现 C300/B200 与异常路径，再决定是否扩展 SKU/快照或做真实浏览器验收 | 本文件第 6 节 |
