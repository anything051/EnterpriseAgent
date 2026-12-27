# EA-047F 演示文档退修交接

日期：2026-12-27（Asia/Shanghai）
分支：`sol/ea-047f-workbench-demo`
基准：`5d2953e`（完整 40 位 SHA 见最终回执）
范围：修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`，新增本交接文档；未修改产品代码、依赖、锁文件、迁移、配置、数据、历史评测归档或课程内容；断网合成，未触碰 holdout。
贡献归属：AI 按任务卡完成文档退修、契约测试、回归实测、扫描与交接；用户确认方向与红线，任务卡约束属团队；未记录用户亲自编写代码、运行命令或复核实验。

## 1. 本阶段实际实现

- **演示主线改为两轮不同任务**：首轮“销售汇总”（2026-06-01 / 华东），次轮“业务概览”（2026-06-02 / 华南 / C300）。明确建议从“新建会话”开始，沿用旧会话时按两轮描述重新选择参数；时间轴标为三分钟排练预算，不承诺实跑时长。
- **固定数据口径纠偏**：销售汇总明确为按日期和地区聚合的字段，给出匹配数与快照分母，不写成界面返回订单明细或评测比率；2026-06-02 华南实际订单商品为 C300，B200 只作为独立“库存快照”查询，不属于该华南销售订单。
- **补实际权限切换**：演示加入制度查阅令牌切换，核验旧分析员会话、报告与销售/概览/库存入口不可见；再切回分析员令牌，原会话与两条报告恢复且不新增运行。
- **补记忆完整口径**：文档说明 `enable_memory=True` 默认、SQLite 路径优先级、父目录自动创建与 WAL/写权限条件、`enable_memory=False` 行为、线程过滤、禁用/空/拒绝/无效令牌/不可用提示；区分点击“加载记忆”的显式 GET 与任务执行中的服务端读取；列明“可列出 / 实际选入 / 传入规划器 / 真实模型是否采纳”四边界并链接 EA-044。
- **纠正报告状态与内部阶段混用**：明确 `report=null` 对应内部 `incomplete`，是唯一可由用户手动“继续任务”的情况；`report.status=incomplete` 对应内部 `report_incomplete`，是已有报告但未取得有效结果，不能据此手动继续。补充已有报告重放不重执行业务、`_record_memory` 已有记忆不重复写、episodic 缺失可补记且不宣称恰好一次。
- **区分正常演示与离线故障对照**：正常三分钟演示不停止服务、不注入故障；故障对照仅用于 `evaluate_reliability` 的隔离 ASGI 应用，并链接 V0.6.0 / `enterprise-reliability-dev-v0.6.0` 历史归档报告，标注不代表当前候选重跑。
- **缓存前提与命令一致**：README 与演示文档的断网命令改为不固定 `/tmp/uv-cache`，说明复用本机已准备缓存；README 与演示文档的专项命令和全量非 live 命令一致。
- **契约测试加强**：从 6 项扩展到 10 项，按章节/编号步骤/命令块解析，锁定首轮与次轮任务差异、权限切换、C300/B200 归属、记忆四边界与 UI 提示、`report=null` 与 `report.status=incomplete` 的映射、正常/故障边界和 README/演示命令一致性，不再只做全局关键词匹配。
- **未完成/待验证**：runner 敏感扫描与自动提交、候选提交 SHA、推送后同版双 job、初审与固定 SHA 终审；真实浏览器、真实 PostgreSQL/Redis/Ollama/库存服务、live 用例与真实三分钟实跑时长。

## 2. 入口和调用链

1. 文档入口：
   - `README.md` 顶部 E2 条目 → `docs/enterprise_agent_demo.md#三分钟演示` / `#断网合成验证`。
   - `docs/enterprise_agent_demo.md` 的“三分钟演示” → 两轮任务、权限切换、证据定位、记忆加载与收尾口径。
   - 同页“重复提交、只读核对与手动继续” → 幂等、`report=null` / `report.status=incomplete` 差异、只读核对与手动继续。
   - 同页“记忆：显式展示与服务端读取” → API 默认与 SQLite 路径、显式 GET 与服务端读取、状态提示、四边界与复现步骤。
   - 同页“正常演示与离线故障对照” → 历史可靠性报告与固定故障清单。
2. 契约测试入口：

   ```sh
   UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_demo_docs_contract.py
   ```

   测试读取 `README.md`、`docs/enterprise_agent_demo.md`、`ui.py`、`api.py`、`memory/store.py` 与历史可靠性报告，解析标题、编号步骤、表格、命令块和链接；缓存目录仅为本机沙盒执行参数，文档不固定该目录。
3. 实现核对路径：
   - 权限切换：`ui.py` 令牌变化 → `_clear_identity_state` → `GET /agent/threads` 按 owner 隔离 → 任务类型 `available = list(MODES) if role == "analyst" else ["policy"]`。
   - 记忆路径：`api.py` 默认 `enable_memory=True` → `SQLiteMemoryStore` → UI 点击后 `GET /agent/memories?include_inactive=true&thread_id=...`；任务执行时 `SessionService._memory_context` / `/agent/tasks` 的 `memory.context` 独立读取。
   - 状态路径：`_reconcile_pending_submit` 将 `report is None` 映射为 `incomplete`，将 `report.status == "incomplete"` 映射为 `report_incomplete`；只有前者进入可手动“继续任务”分支。

## 3. 技术决策

- **只改文档和契约测试**：产品实现已具备权限隔离、显式记忆读取、服务端记忆注入和报告状态区分；本轮只纠正文档口径并用契约测试锁定，避免扩大范围。AI 按任务卡执行。
- **用结构化解析而非单关键词断言**：契约测试按 Markdown 章节、编号步骤、表格行、代码块和源码片段核对，降低“关键词出现在错误位置仍通过”的风险。AI 提议。
- **缓存目录不固定为 `/tmp/uv-cache`**：文档改为复用本机已准备缓存，并说明缓存不可写时可设置 `UV_CACHE_DIR`；本机沙盒实跑仍使用已有 `/tmp/uv-cache` 作为临时执行参数，不写入文档前提。AI 提议，符合任务卡要求。
- **历史报告只做归档引用**：链接 `enterprise-reliability-20261120` 并标注 V0.6.0 / 数据集版本与短 SHA，明确不代表当前候选重跑，不把历史数字冒充本轮实测。AI 按任务卡执行。

## 4. 运行与测试

环境：macOS ARM64，Python 3.11.15，断网；`UV_CACHE_DIR=/tmp/uv-cache` 使用本机已准备缓存并离线创建/复用 `.venv`；未启动 PostgreSQL、Ollama、Redis、库存服务或浏览器。

| 命令 | 退出码 | 结果 | 说明 |
| --- | --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_demo_docs_contract.py` | 0 | `10 passed in 0.04s` | 卡面专项；直接执行 `uv run` 时沙盒默认缓存不可写，按文档说明改指向已准备缓存 |
| 文档所列 4 文件断网命令 | 0 | `38 passed in 14.04s` | 契约 + 核对/恢复/场景回归 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra agent pytest -q tests/unit/test_workbench_*.py` | 0 | `71 passed in 22.00s` | 7 个工作台相关测试文件 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline --locked --extra course --extra agent pytest -q -m 'not live'`（首次） | 1 | `1 failed, 681 passed, 40 skipped, 5 deselected, 10 subtests passed in 63.13s` | 既有 `test_streamlit_login_streaming_citations_and_refusal` AppTest 15 秒超时，与本轮文档/契约改动无关 |
| 单跑上述既有超时用例 | 0 | `1 passed in 0.88s` | 复跑通过，未修改无关用例 |
| 非 live 全量（最终） | 0 | `682 passed, 40 skipped, 5 deselected, 10 subtests passed in 35.70s` | 40 个 skip 均为未配置迁移后测试数据库；5 个 deselected 为 live；skip 不计为通过 |
| `git diff --check` | 0 | 无输出 | 通过 |
| 敏感模式累计扫描 | 0 | 0 命中 | 扫描最终 diff：令牌前缀、云访问密钥前缀、私钥头、UUID、32 位以上连续十六进制、连字符后长 slug |

## 5. 问题与风险

- 未验证真实浏览器布局、窄屏、滚动、真实模型耗时或三分钟内真实完成；时间轴只是排练预算。
- 未验证真实 PostgreSQL、Redis、Ollama、库存服务、live 用例及部署环境；断网测试使用合成替身与真实 UI 组件树。
- 非 live 首次出现既有 CourseRAG AppTest 偶发超时，单跑与第二次全量均通过；本轮未修改该用例。
- 40 个 skip 来自缺少迁移后的测试数据库，不能计为通过。
- 真实模型是否采纳注入记忆仍未核实；文档只引用 EA-044 已验证的“可列出 → 实际选入 → 传入规划器”边界。
- runner 推送后的同版双 job、候选提交 SHA、初审与固定 SHA 终审尚未发生。

## 6. 后续接手

1. 阅读顺序：`docs/enterprise_agent_demo.md` 的“三分钟演示” → “重复提交、只读核对与手动继续” → “记忆：显式展示与服务端读取” → “正常演示与离线故障对照”；对照 `tests/unit/test_demo_docs_contract.py` 的 10 个契约用例。
2. 复现：先跑卡面专项，再跑文档所列 4 文件命令、`test_workbench_*.py` 和非 live 全量；分别记录通过、跳过与失败。
3. 适合用户亲自做的小改动：把演示中“C300 库存 11/1/10”与原始快照表逐行核对；在本地 UI 实际做一次分析员 ↔ 制度查阅切换；在有真实模型时记录两轮任务耗时，确认排练预算是否需要调整。

## 7. 个人贡献账本

| 类别 | 内容 | 证据 |
| --- | --- | --- |
| AI 已完成 | 文档退修、10 项结构化契约测试、专项/工作台/非 live 实测、首次超时复跑说明、扫描、`git diff --check` 与本交接 | 仓库 diff、本文件与测试输出 |
| 用户已亲自完成 | 仅确认任务范围与红线；未记录用户亲自编写代码、运行命令或复核实验 | 任务卡与协作规范 |
| 计划用户以后完成 | 考试后按第 6 节阅读复现；真实浏览器/模型演示计时；按真实耗时调整排练预算 | 待办 |

## 8. 回执信息

- 分支：`sol/ea-047f-workbench-demo`
- 基准短 SHA：`5d2953e`（完整 40 位 SHA 与父链见最终回执）
- diff 清单：修改 `README.md`、`docs/enterprise_agent_demo.md`、`tests/unit/test_demo_docs_contract.py`；新增 `docs/handoff/047F-workbench-demo.md`
- 未验证边界：真实浏览器/模型/数据库/库存服务、live 用例、真实三分钟耗时、runner 自动提交与推送后的同版双 job、初审/终审
