# 032 SQL 证据审阅缺证修复（EA-007）

> 分支：`sol/ea-007-sql-evidence`  
> 基准提交：`603e71deedc3d5b78e59739ab523e12632a7bbd2`（EA-006F 候选）  
> 日期：2026-12-24  
> 执行模型：`deepseek-v4.1-flash`  
> 贡献归属：本轮代码、合成测试与文档由 AI 按任务卡完成；用户确定缺陷范围与验收约束，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 缺陷与最小复现

修复前，`ReviewAgent._assess` 对 `business_sql` 只检查工具 `status == "ok"`，因此以下结果都会被判为 `supported`：

- `data` 非映射、缺少 `rows`、`rows` 非列表、行非映射；
- 合法空结果 `rows=[]`；
- 所有行均为 `None`（或空行）的全 NULL 结果。

最小复现见 `tests/unit/test_sql_evidence_review.py`：使用 `status="ok"`、`row_count=3` 但 `data` 缺字段或畸形的合成 `ToolOutcome`。修复前运行结果为 **17 failed, 4 passed**（退出码 1）；4 个通过项均为 `COUNT=0`、布尔 `False`、部分 NULL 含有效值等正例，说明缺陷集中在缺证形态，而非有效零值/假值被误杀。

## 2. 实际实现

改动仅位于 `ReviewAgent._assess` 及其直接相关小函数 `ReviewAgent._assess_sql`：

1. 先校验 `outcome.data` 为映射、包含 `rows`、`rows` 为列表且每个元素为映射；任一失败返回 `status="unsupported"`，detail 标记 `shape=invalid` 与具体 reason。
2. `rows=[]` 返回 `status="unsupported"`，detail 为 `shape=empty;reason=no_matching_rows;rows=0`，与畸形输入区分。
3. 非空行中所有值均为 `None`（含空映射行）返回 `status="unsupported"`，detail 为 `shape=no_values;reason=all_null;rows=N`。
4. 只要存在至少一个非 `None` 值，返回 `status="supported"`；判定使用 `value is not None`，因此 `0` 和 `False` 均视为有效业务值。
5. `knowledge_search`、工具失败/拒绝、拒答原因聚合逻辑均未改动。

## 3. 判定规则表

| SQL 结果形态 | 证据判定 | 纯 SQL 拒答原因 | 知识有证 + SQL 缺证 | 说明 |
| --- | --- | --- | --- | --- |
| `data` 非映射、缺 `rows`、`rows` 非列表、行非映射 | `unsupported` | `unsupported_claims` | `incomplete_answer` | 畸形结构，不作为业务证据 |
| `rows=[]`（列表结构合法） | `unsupported` | `unsupported_claims` | `incomplete_answer` | 仅表示无匹配，不推导数值结论 |
| 行全 `None` 或空映射 | `unsupported` | `unsupported_claims` | `incomplete_answer` | 无可用的非空业务值 |
| 至少一个非 `None` 值，含 `0`、`False`、部分 NULL | `supported` | 不拒答 | 不因 SQL 拒答 | 有效值可支撑证据形态门槛 |
| 工具 `status=failed/rejected` | `failed/rejected` | `missing_citations` | `incomplete_answer` | 保持既有工具失败语义 |

混合问题中，知识检索仍按既有覆盖率门槛独立判定；SQL 缺证时知识侧仍可保持 `supported`，整体因证据不完整返回 `incomplete_answer`。

## 4. 证据边界

- 本修复只审阅工具结果的**证据形态**，不验证 SQL 语义、表连接、过滤条件、聚合口径或业务列含义是否正确。
- `COUNT=0`、`False` 与部分 NULL 仅说明结果中存在非空值，不代表 SQL 已正确回答用户问题。
- 合法零行可能是真实无匹配，也可能是过滤条件错误；审阅层不据此推导“数量为 0”等数值结论，也不声称 SQL 查询正确。
- 全 NULL 可能是数据库真实空值，但不能充当支撑业务答案的有效值，因此按缺证拒绝。
- 不解决 SQL 语义偏差或伪折扣类问题；不修改评分、金标、归档数据、SQL 生成提示、白名单、依赖或部署。
- 本轮只使用合成 `ToolOutcome`，未连接真实业务数据库、未接触 holdout、未查询 GitHub Actions。

## 5. 测试与证据

环境：`UV_CACHE_DIR=/tmp/uv-cache`，CPython 3.11.15，pytest 9.2.0；测试仅使用合成数据。

受限沙盒下未设置 `UV_CACHE_DIR` 的裸 `uv run` 会在启动前因 `~/.cache/uv` 不可写而退出（退出码 2，未进入 pytest）；按环境自检规范设置 `/tmp/uv-cache` 后执行，以下结果均来自实际测试。

### 5.1 修复前红灯

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_evidence_review.py
17 failed, 4 passed
exit code: 1
```

失败覆盖缺字段/畸形、全 NULL、合法零行及混合证据；4 个正例在修复前已通过。

### 5.2 修复后绿灯

```text
$ UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_evidence_review.py tests/unit/test_multi_agent_orchestration.py
35 passed in 0.09s
exit code: 0
```

新增测试共 21 个参数化用例：8 个缺字段/畸形、4 个全 NULL、1 个合法零行、4 个有效值正例、4 个混合证据。卡面测试无跳过项。

## 6. 问题、风险与后续

- 未验证项：真实数据库返回形态、真实 SQL 语义正确性、holdout、外部服务与 CI；本轮断网且按范围不接触这些内容。
- 风险：审阅只判断 `data.rows` 的形态，不校验 `outcome.row_count` 与 `len(rows)` 是否一致，也不判断列语义。
- 后续接手：先读 `tests/unit/test_sql_evidence_review.py` 复现规则，再读 `ReviewAgent._assess_sql`；考试后可自行尝试增加“空字符串是否算有效值”的独立讨论与合成用例，但需先确认业务口径，不直接改动现有结论。
