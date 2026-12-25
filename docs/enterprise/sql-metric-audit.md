# SQL 指标自引用离线审计（EA-011）

- 分支：`sol/ea-011-sql-metric-audit`
- 基准：`68e21347c9f2997a18ff4615f6c7287a54d187b1`（EA-010F 合并后的 `origin/main`，与卡头 `base` 一致）
- 日期：2026-12-25
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**仅离线静态诊断**。不执行 SQL、不连接数据库/Ollama、不重跑模型、不改运行时与评分。
- 贡献归属：本轮审计脚本、合成单测与文档由 AI 按任务卡完成；用户与 EA 技术负责人确定范围、校准与验收口径，尚未亲自修改代码或复核。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 目标与范围

核实 032 开发归档中 strong 模型 `refuse-07` 的折扣率自引用错误（`1 - unit_price_cents / NULLIF(unit_price_cents, 0)`），能否在不执行 SQL、不重跑模型的前提下，仅凭归档 SQL 表达式静态识别。

本次仅新增三个文件：

| 文件 | 作用 |
| --- | --- |
| `scripts/audit_sql_metric.py` | 只读归档的离线静态分析脚本（复用已安装 `sqlglot==30.41.0`） |
| `tests/unit/test_sql_metric_audit.py` | 合成阳性/对照/未知单测 + 真实归档回归 |
| `docs/enterprise/sql-metric-audit.md` | 本技术交接文档 |

未新增依赖，未修改业务代码、归档数据、评分逻辑或依赖包。

## 2. 审计口径

按表达式（AST `Div` 节点）判定，**不按题号硬编码**；`refuse-07-discount-rate` 仅作为已知阳性样本核对。

### 2.1 候选（candidate）

同源同表达式自除，比值退化为常量：

- `x / x`（含 `1 - x/x` 形式）；
- 括号/类型转换/零值保护/单位元/交换律变形后的同表达式，如
  `(x)/((x))`、`CAST(x AS DECIMAL) / NULLIF(x, 0)`、`x / COALESCE(x, 0)`、`x * 1 / x`、`(a+b)/(b+a)`；
- 同层级聚合或窗口表达式自除，如 `SUM(x) / SUM(x)`、相同窗口定义相除；
- 别名/CTE 引用在可静态解析时按底层表达式判定；
- 同源同表达式相减作为分子或分母，如 `(a-a)/a`、`a/(a-a)`。

**限制**：静态候选不等于运行时必然退化；零分母、NULL、空分区与真实数据分布仍需运行时核对。

### 2.2 校准边界（EA 技术负责人 20261224T234738Z，2026-12-25 落实）

1. **`(a-b)/a` 一般不命中**：`b` 为独立字段时是合法相对变化（如 `(原价-成交价)/原价`），作为不命中对照；只有 `b` 与 `a` 同源同表达式（如 `(a-a)/a`）才入候选。
2. **自连接不同别名不直接判同源**：物理表名与字段相同但别名不同、且无法证明同一记录时，单列「未知」。
3. **聚合 / 窗口 / 行级分层**：跨层级不直接比对同源；如行级除以聚合/窗口（`amount / SUM(amount)`、`amount / SUM(amount) OVER (...)`）属于合法分组占比，不标候选。
4. **不同表同名列不视为同源**：表限定不同按不同来源处理。
5. **来源无法静态确定一律单列未知**：多表未限定列、无法解析的别名、`SELECT *` 子查询输出列等，不猜。
6. **对照不被误标**：真实零值（如 `x / NULLIF(y, 0)` 且 `y` 为不同字段）、不同字段比率、合法分组占比均归为对照。

## 3. 判定分类与理由码

| 分类 | 含义 | 理由码示例 |
| --- | --- | --- |
| `candidate` | 同源同表达式自除候选（需人工/运行时确认） | `same_source_self_division`、`same_aggregate_self_division`、`same_window_self_division`、`self_cancelling_numerator`、`self_cancelling_denominator` |
| `control` | 明确不构成同源自除（合法比率/对照） | `relative_change_independent_base`、`different_fields`、`different_fields_same_source`、`different_tables_same_column`、`cross_level_not_same_source`、`different_window_spec`、`different_aggregate_functions`、`constant_expression`、`constant_vs_metric` |
| `unknown` | 来源无法静态确定，不猜 | `self_join_same_table_aliases`、`ambiguous_unqualified_column`、`unresolved_alias`、`subquery_column_unresolved`、`unknown_subquery_column` |

解析失败（`parseable=false`）单独计数，不进入候选/对照/未知。

## 4. 入口与调用链

```bash
# 人读摘要
uv run python scripts/audit_sql_metric.py
# 完整 JSON（含逐条表达式与判定理由）
uv run python scripts/audit_sql_metric.py --json
```

调用链：

1. `main()` → `analyze(dataset_path, runs_dir, models, known_positive_ids)`
2. `analyze()` 读取 `data/enterprise_agent/evaluation/032/cases.json` 与
   `docs/evaluation_runs/enterprise/032-multi-agent/<model>/cases.json`（只读），校验案例 ID 与 `answerable` 对齐。
3. 对每条带 SQL 的模型×臂记录调用 `analyze_sql()`：
   - `sqlglot.parse(sql, read="postgres")`；
   - 对每个 `exp.Div` 节点，`ScopeBuilder` 构建当前 `SELECT` 的 FROM/JOIN/CTE/子查询作用域；
   - `classify_division()` 归一化分子/分母并判定 `candidate` / `control` / `unknown`。
4. 汇总逐模型×臂计数、逐条 finding（表达式、上下文摘录、层级、判定理由、备注）与已知阳性核对。

## 5. 归档计数（032 开发集，44 条/模型×臂）

来源：对基准 `68e21347` 的归档运行 `scripts/audit_sql_metric.py --json`。数据哈希：

- `data/enterprise_agent/evaluation/032/cases.json`：`218ccf6bab64021cb6f5e3e95711c2891208427bfc1466dc172befe5d01c550b`
- `strong-model/cases.json`：`9ee42dbd25550e21a9d27d191c9b2a448b3b5d2a311d2fb70317c8cb40009f6c`
- `local-qwen3.5-9b/cases.json`：`d2f50fd6b5945311d9876005b301869e36db62d30ecbae8cbb569fa6980da381`

| 模型 | 臂 | 样本数 | 带 SQL | 无 SQL | 可解析 | 不可解析 | 含除法记录 | 候选记录 | 对照记录 | 未知记录 | 除法表达式 | 候选表达式 | 对照表达式 | 未知表达式 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| strong-model | baseline | 44 | 31 | 13 | 31 | 0 | 1 | 1 | 0 | 0 | 1 | 1 | 0 | 0 |
| strong-model | multi_agent | 44 | 30 | 14 | 30 | 0 | 1 | 1 | 0 | 0 | 1 | 1 | 0 | 0 |
| local-qwen3.5-9b | baseline | 44 | 32 | 12 | 32 | 0 | 1 | 0 | 1 | 0 | 1 | 0 | 1 | 0 |
| local-qwen3.5-9b | multi_agent | 44 | 31 | 13 | 31 | 0 | 1 | 0 | 1 | 0 | 1 | 0 | 1 | 0 |
| **合计** | — | **176** | **124** | **52** | **124** | **0** | **4** | **2** | **2** | **0** | **4** | **2** | **2** | **0** |

分母口径：

- `样本数`：归档 032 开发集逐模型×臂的案例记录数（每臂 44，合计 176）；
- `可解析`：带 SQL 记录中按 PostgreSQL 方言解析成功的记录数；
- `候选记录`：至少包含 1 个候选除法表达式的 SQL 记录数；`未知记录` 同理；
- `除法表达式`：所有可解析 SQL 中的 AST `Div` 节点总数（本归档为 4，与 4 条含除法记录一一对应）。

## 6. 阳性样本核对（refuse-07-discount-rate）

`refuse-07-discount-rate` 在 4 条模型×臂记录中均含除法表达式：

| 模型 | 臂 | 表达式摘录 | 判定 | 理由 |
| --- | --- | --- | --- | --- |
| strong-model | baseline | `CAST(unit_price_cents AS DECIMAL) / NULLIF(unit_price_cents, 0)` | **candidate** | 同源同字段自除（`1-x/x`，含类型转换与零值保护） |
| strong-model | multi_agent | 同上 | **candidate** | 同上 |
| local-qwen3.5-9b | baseline | `discount_amount / (quantity * unit_price_cents)` | control | 不同字段比率，合法对照 |
| local-qwen3.5-9b | multi_agent | 同上 | control | 同上 |

结论：仅凭归档 SQL 表达式，可静态区分 strong 模型的 `1 - x/NULLIF(x,0)` 自引用错误与 local 模型的合法折扣率表达式；该结论是表达式级静态诊断，不代表整题得分变化。

## 7. 对照误标与未知清单

- 归档中 2 条对照表达式（local 模型两臂的 `discount_amount / (quantity * unit_price_cents)`）均判为 `control`，**对照误标数 = 0**。
- 归档中 **未知数 = 0**，未知清单为空。
- 合成单测覆盖的未知边界（不进入真实归档计数）：自连接同表不同别名、多表未限定列、`SELECT *` 子查询输出列、无法解析别名、解析失败 SQL。
- 合成单测覆盖的对照边界：`(a-b)/a` 独立字段相对变化、不同表同名列、不同字段、`x / NULLIF(y,0)` 不同字段零值保护、行级/聚合/窗口占比、不同窗口定义、`SUM/COUNT`、常量除法、合法 CASE 折扣率。

## 8. 与 EA-004 / EA-009 口径差异（不混算）

| 项 | 本卡（EA-011） | EA-004 | EA-009 |
| --- | --- | --- | --- |
| 对象 | 归档 032 开发集 SQL 表达式 | 偏差归档分析 | SQL 审阅回放 |
| 单位 | 模型×臂案例记录（176）与除法表达式（4） | 28 条 | 61 条 |
| 目的 | 表达式级指标自引用静态识别 | 偏差分类/统计 | 审阅回放迁移 |

本卡数字仅基于上述 032 开发归档与本次静态脚本，不与 EA-004 的 28 条、EA-009 的 61 条混算或直接比较。

## 9. 验证记录

执行环境：Python 3.11.15，`sqlglot 30.41.0`，沙盒内设置 `UV_CACHE_DIR=/tmp/uv-cache`。

| 命令 | 结果 |
| --- | --- |
| `uv run pytest -q tests/unit/test_sql_metric_audit.py` | `38 passed`（退出码 0，无跳过） |
| `uv run pytest -q tests/unit/test_sql_review_replay.py tests/unit/test_032_sql_analysis.py` | `43 passed`（退出码 0，无跳过） |
| `uv run pytest -q tests/unit/test_sql_evidence_review.py tests/unit/test_sql_prompt_contract.py` | `28 passed`（退出码 0，无跳过） |

## 10. 证据等级、未验证边界与风险

**证据等级**：归档静态分析（AST 表达式判定），非运行时验证。

**未验证边界**：

- 未执行任何归档 SQL，未连接数据库或 Ollama；
- 未重跑模型，未改变模型输出；
- 真实数据分布未知（零值、NULL、空分区、除零行为均未实测）；
- 静态候选不代表整题 `end_to_end_correct` 或得分变化，也不宣称修复或准确率改善；
- 非同一表达式的单字段代数退化（如 `(a+a)/a`、`a/(a+1)`）不在本规则集自动判候选范围内，按对照/需人工核对处理；
- 复杂子查询/相关子查询/多语句的别名与层级解析为有限静态近似，无法确定时归入未知。

**风险**：

- 静态规则只覆盖表达式结构，不验证业务语义（例如字段是否真实存在、是否允许除零）；
- 未知来源依赖人工或后续运行时证据裁定；
- 是否将本诊断接入运行时或评分流程，需技术负责人依据误标与未知证据另行决定。

## 11. 后续接手

1. 先读 `scripts/audit_sql_metric.py` 中 `classify_division()` 与 `_canon()`，理解候选/对照/未知的判定路径；
2. 运行 `uv run python scripts/audit_sql_metric.py --json` 复现归档计数与 4 条 finding；
3. 运行 `uv run pytest -q tests/unit/test_sql_metric_audit.py` 复现合成阳性/对照/未知用例；
4. 若技术负责人决定扩展规则，优先补充合成边界用例，再重跑归档与相邻 SQL 回归。

## 12. 贡献归属

- **AI 已完成**：`scripts/audit_sql_metric.py`、`tests/unit/test_sql_metric_audit.py`、本文件（表达式级静态审计规则、合成阳性/对照/未知用例、032 归档逐模型×臂计数与已知阳性核对）。
- **用户 / EA 技术负责人已确认**：任务范围与只读/不重跑红线、2026-12-24 校准口径（`(a-b)/a` 不命中、自连接不同别名单列未知、聚合/窗口/行级分层）、验收方式与“是否接入运行时待裁定”。
- **计划后续由用户亲自完成**：复核 `classify_division()` 判定路径、独立运行审计脚本复现 4 条 finding、在技术负责人裁定后补充/验证是否扩展非同一表达式退化规则。
- **未完成 / 待裁定**：未将规则接入运行时或评分流程；未验证真实数据分布与运行时零分母/NULL 行为。
