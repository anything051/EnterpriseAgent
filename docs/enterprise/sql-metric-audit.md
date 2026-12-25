# SQL 指标自引用离线审计（EA-011 / EA-011H 退修）

- 分支：`sol/ea-011h-sql-metric-audit-fixes`（接续 `sol/ea-011g-sql-metric-audit-fixes`）
- 基准：`7178dbeff22da8a9c375078b2ff61b24a9874b45`（EA-011G 候选，与卡头 `base` 一致）；其修订基准为 `1227aa3e1d635407ae63546de359dbf61b10aa11`，原稿 `50aadd8c2958d8991b91c6355d7b15fd7741ac35`，main `68e21347c9f2997a18ff4615f6c7287a54d187b1`
- 日期：2026-12-25
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**仅离线静态诊断**。不执行 SQL、不连接数据库/Ollama、不重跑模型、不改运行时与评分。
- 贡献归属：审计脚本、合成单测与文档由 AI 按任务卡完成；任务范围与验收口径来自任务卡。审计结论属于 AI 技术裁定 / 待审内容，**不是用户已亲自验证的贡献**；用户尚未亲自修改代码、独立复现或核对结论。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 目标与范围

核实 032 开发归档中 strong 模型 `refuse-07` 的折扣率自引用错误（`1 - unit_price_cents / NULLIF(unit_price_cents, 0)`），能否在不执行 SQL、不重跑模型的前提下，仅凭归档 SQL 表达式静态识别。

本次仅修改以下三个文件（沿用 EA-011 的同一组文件，不新增文件）：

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
- 括号/有源类型依据且目标为无精度 `DECIMAL`/`NUMERIC` 的可证无损转换/作为除法分母的 NULLIF 零值保护/单位元/交换律变形后的同表达式，如
  `(x)/((x))`、`CAST(sales_orders.unit_price_cents AS DECIMAL) / NULLIF(sales_orders.unit_price_cents, 0)`、`x * 1 / x`、`(a+b)/(b+a)`；
- 行级 `x / COALESCE(x, 0)` 归一化后仍按同源自除候选处理，但 **COALESCE 不是防除零保护**；聚合/窗口内不得消去（见 2.3）；
- 同层级聚合或窗口表达式自除，如 `SUM(x) / SUM(x)`、相同窗口定义相除；
- 别名/CTE 引用在可静态解析时按底层表达式判定；
- 同源同表达式相减作为分子或分母，如 `(a-a)/a`、`a/(a-a)`。

**限制**：静态候选不等于运行时必然退化；零分母、NULL、空分区与真实数据分布仍需运行时核对。

### 2.2 校准边界（EA 技术负责人 20261224T234738Z，2026-12-25 落实）

1. **`(a-b)/a` 一般不命中**：`b` 为独立字段时是合法相对变化（如 `(原价-成交价)/原价`），作为不命中对照；只有 `b` 与 `a` 同源同表达式（如 `(a-a)/a`）才入候选。
2. **自连接不同别名不直接判同源**：物理表名与字段相同但别名不同、且无法证明同一记录时，单列「未知」。
3. **聚合 / 窗口 / 行级分层**：跨层级不直接比对同源；如来源明确的行级除以聚合/窗口（`o.amount / SUM(o.amount) OVER (...)`）结构上属于分组占比，不标候选（不等于业务合法；来源不明时仍优先判未知，见 2.3）。
4. **不同表同名列不视为同源**：表限定不同按不同来源处理。
5. **来源无法静态确定一律单列未知**：多表未限定列、无法解析的别名、`SELECT *` 子查询输出列等，不猜。
6. **对照口径**：`x / NULLIF(y, 0)` 且 `y` 为不同字段、不同字段比率、来源明确的行级/窗口分组占比归为 `control`，仅表示结构上不构成同源自除，**不代表 SQL 合法、字段存在或真实零值对照**。

### 2.3 EA-011F / EA-011G / EA-011H 退修补充边界（2026-12-25）

1. **来源不明优先 unknown**：`classify_division()` 在判跨层级对照之前先检查来源是否可静态确定。多表查询中未限定列（如 `amount / SUM(a.amount) OVER ()`）来源不明，判 `unknown`（`ambiguous_unqualified_column`），不再因跨层级而误判为合法窗口占比；明确来源的行级/窗口占比（如 `o.amount / SUM(o.amount) OVER (...)`）仍保留为 `control`（`cross_level_not_same_source`）。
2. **带引号标识符大小写敏感**：按 PostgreSQL 语义，仅对未加引号标识符做小写归一；带引号标识符保留原始大小写。`t."X"` 与 `t."x"` 视为不同字段（`control`），`t."X"` 与 `t."X"` 仍判候选；表别名、CTE 名与投影别名同样处理。
3. **CAST 剥离须核源类型**：仅当目标为无精度/刻度 `DECIMAL`/`NUMERIC`，且源类型可由最小只读声明目录（如 `sales_orders.unit_price_cents integer`、`products.unit_price_cents integer`、`support_tickets.first_response_hours numeric`）或字面量/简单数值算术证明为 `integer`/`numeric` 时才剥离。无类型依据的 `CAST(x AS NUMERIC) / x` 可能因浮点源舍入而改变取值，单侧此类转换判 `unknown`（`cast_equivalence_unproven`），不判恒等。`CAST(x AS INTEGER)`、`CAST(x AS DECIMAL(10,2))` 等可能截断/舍入的转换保留目标类型参与判定；两侧为同一带转换表达式（`CAST(x AS INTEGER) / CAST(x AS INTEGER)`、`CAST(x AS DECIMAL) / CAST(x AS DECIMAL)`）仍为候选。已知整型价格正例保留，判定不按题号硬编码。
4. **COALESCE 非防除零、聚合内不得消去**：`COALESCE(x,0)` 不视为零值保护（`notes` 单独标注「含 COALESCE」）；聚合/窗口内保留 COALESCE，`AVG(COALESCE(x,0)) / AVG(x)` 以及经子查询别名投影的等价写法（`AVG(c) / AVG(x)`，其中 `c = COALESCE(x,0)`）因 NULL→0 改变聚合参与值，判 `control`（`coalesce_changes_aggregate`），不判恒等。同表达式（`AVG(COALESCE(x,0)) / AVG(COALESCE(x,0))`）仍为候选。
5. **重复 `--models` 稳定去重**：CLI 与 `analyze()` 入口一致，按首次出现顺序稳定去重，单/双/重复模型下 findings、`model_reports` 与 totals 逐例守恒。`known_positive.records_with_division` 按模型×臂×题号去重，另列 `division_expressions` 表示表达式数。
6. **NULLIF 不得无条件消去**：只有作为某层除法分母时才按零值保护消去，例如 `x / NULLIF(x,0)`、`AVG(x) / NULLIF(AVG(x),0)`，以及归档 `AVG(1 - x::numeric / NULLIF(x,0))` 的内层。直接位于聚合/窗口输入或经派生投影喂给聚合时，`NULLIF(x,0)` 会把 0 变成 NULL、过滤聚合参与行：`AVG(x) / AVG(NULLIF(x,0))` 在 `x=0,10` 时 `AVG(x)=5`、`AVG(NULLIF(x,0))=10`，比值 `0.5`（反向 `2`），不是恒等自除；单侧变化判 `control`（`nullif_changes_aggregate`）。`notes` 仅在 NULLIF 确为除法分母时标「含零值保护」，其他位置标「含 NULLIF（非分母保护）」。
7. **限定名类型核对（EA-011H）**：声明目录属于合成 `enterprise_demo` schema，查类型时不再 `rsplit` 只取尾名。`enterprise_demo.sales_orders` 保留为已声明正例；明确异 schema（如 `other.sales_orders`）、未知 catalog（如 `cat.enterprise_demo.sales_orders`）、带点的引号单标识符（如 `"other.sales_orders"`）均不得因尾名相同继承类型，其单侧 `CAST(... AS NUMERIC)` 判 `unknown`（`cast_equivalence_unproven`），直接写法与经别名投影的写法一致。未限定表名（如 `sales_orders`）沿用**明确写出的合成默认 schema 假设**（`DEFAULT_SCHEMA = "enterprise_demo"`，见脚本常量注释）；该假设仅为合成开发集口径，不代表真实数据库默认 schema。
8. **NULLIF 分母保护只认当前除法的直接分母（EA-011H）**：`_is_nullif_denominator_guard()` 要求 `NULLIF(x, 0)` 的父除法正是当前被标注的除法（允许括号包裹），且比较值必须为数值零。因此 `x / NULLIF(x,1)` 在 `x=0` 时仍会除零，不标「含零值保护」；`x / (y / NULLIF(z,0))` 只有内层除法标保护，外层不因内层 NULLIF 而标保护。**行级 `NULLIF(x,0) / x` 的候选归一化与分母保护标注是两件事**：行级 `NULLIF(x,0)` 仍归一化为 `x` 参与同表达式比对（`NULLIF(x,0)/x` 仍为候选），但因不在分母位置，`notes` 标「含 NULLIF（非分母保护）」。既有正例 `x / NULLIF(x,0)`、`AVG(x) / NULLIF(AVG(x),0)` 仍标「含零值保护」。

## 3. 判定分类与理由码

| 分类 | 含义 | 理由码示例 |
| --- | --- | --- |
| `candidate` | 同源同表达式自除候选（需人工/运行时确认） | `same_source_self_division`、`same_aggregate_self_division`、`same_window_self_division`、`self_cancelling_numerator`、`self_cancelling_denominator` |
| `control` | 结构上不构成同源自除（**不等于 SQL 合法或真实零值对照**） | `relative_change_independent_base`、`different_fields`、`different_fields_same_source`、`different_tables_same_column`、`cross_level_not_same_source`、`different_window_spec`、`different_aggregate_functions`、`coalesce_changes_aggregate`、`nullif_changes_aggregate`、`constant_expression`、`constant_vs_metric` |
| `unknown` | 来源无法静态确定或无法证明恒等，不猜 | `self_join_same_table_aliases`、`ambiguous_unqualified_column`、`unresolved_alias`、`subquery_column_unresolved`、`unknown_subquery_column`、`cast_equivalence_unproven` |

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
- `models`：重复 `--models` 按首次出现顺序稳定去重，单/双/重复模型逐例守恒；
- `known_positive_check`：`records_with_division` 按模型×臂×题号去重（本归档为 4），`division_expressions` 另列表达式数（本归档为 4），两者口径分开标注。

EA-011G 退修后本归档计数**无变化**（逐例核对：strong 两臂 `CAST(unit_price_cents AS DECIMAL) / NULLIF(unit_price_cents, 0)` 的源字段在最小声明目录中为 `integer`，仍为可证无损 cast 候选；local 两臂 `discount_amount / (quantity * unit_price_cents)` 仍为结构非自除 control；无新增未知）。未硬编码维持旧数字，数字由脚本对归档实际计算得出。

EA-011H 退修后本归档计数**仍无变化**（176/124/124/4，候选 2、对照 2、未知 0）：归档 SQL 的 `unit_price_cents` 为未限定字段，按已明示的合成默认 schema 假设命中 `enterprise_demo.sales_orders` 声明；`NULLIF(unit_price_cents, 0)` 仍为当前除法的直接分母且比较值为 0，保留「含零值保护」。逐例说明见第 6、7 节；数字由脚本对归档实际计算得出，未硬编码。

## 6. 阳性样本核对（refuse-07-discount-rate）

`refuse-07-discount-rate` 在 4 条模型×臂记录中均含除法表达式：

| 模型 | 臂 | 表达式摘录 | 判定 | 理由 |
| --- | --- | --- | --- | --- |
| strong-model | baseline | `CAST(unit_price_cents AS DECIMAL) / NULLIF(unit_price_cents, 0)` | **candidate** | 同源同字段自除（`1-x/x`，含类型转换与零值保护） |
| strong-model | multi_agent | 同上 | **candidate** | 同上 |
| local-qwen3.5-9b | baseline | `discount_amount / (quantity * unit_price_cents)` | control | **结构非自除**（不同字段）；`discount_amount` 非 `sales_orders` 已声明字段，归档 `error_codes` 为 `sql_column_not_allowed`，不得称合法 SQL/真实零值对照 |
| local-qwen3.5-9b | multi_agent | 同上 | control | 同上 |

结论：仅凭归档 SQL 表达式，可静态区分 strong 模型的 `1 - x/NULLIF(x,0)` 自引用错误与 local 模型的结构非自除表达式；local 表达式因引用未声明字段（`sql_column_not_allowed`）不能作为合法 SQL 或真实零值对照。该结论是表达式级静态诊断，不代表整题得分变化。

## 7. 结构非自除与未知清单

- 归档中 2 条 `control`（local 模型两臂的 `discount_amount / (quantity * unit_price_cents)`）同题同式，仅代表**结构非自除**。因 `discount_amount` 不在 `sales_orders` 声明字段内（归档 `error_codes: ["sql_column_not_allowed"]`），它们**不是合法 SQL，也不是真实零值对照**；两条同题同式记录不构成泛化误标率样本，不能据此宣称「误标率 = 0」。
- 归档中 **未知数 = 0**，未知清单为空。
- 合成单测覆盖的未知边界（不进入真实归档计数）：自连接同表不同别名、多表未限定列（`amount / SUM(a.amount) OVER ()`）、`SELECT *` 子查询输出列、无法解析别名、无法证明无损的 CAST（`CAST(x AS INTEGER) / x`、`CAST(x AS DECIMAL(10,2)) / x`、无源类型依据的 `CAST(x AS NUMERIC) / x`、异 schema/未知 catalog/带点引号标识符的 `CAST(... AS NUMERIC)` 直接与别名投影写法）、解析失败 SQL。
- 合成单测覆盖的对照边界：`(a-b)/a` 独立字段相对变化、不同表同名列、不同字段、带引号标识符大小写区分（`t."X"` vs `t."x"`）、`x / NULLIF(y,0)` 不同字段零值保护、行级/聚合/窗口占比、不同窗口定义、`SUM/COUNT`、聚合内 COALESCE（`AVG(COALESCE(x,0))/AVG(x)`）、聚合内 NULLIF（`AVG(x)/AVG(NULLIF(x,0))`）、经派生投影喂给聚合的 COALESCE/NULLIF、常量除法、合法 CASE 折扣率。

## 8. 与 EA-004 / EA-009 口径差异（不混算）

| 项 | 本卡（EA-011H） | EA-004 | EA-009 |
| --- | --- | --- | --- |
| 对象 | 归档 032 开发集 SQL 表达式 | 偏差归档分析 | SQL 审阅回放 |
| 单位 | 模型×臂案例记录（176）与除法表达式（4） | 28 条 | 61 条 |
| 目的 | 表达式级指标自引用静态识别 | 偏差分类/统计 | 审阅回放迁移 |

本卡数字仅基于上述 032 开发归档与本次静态脚本，不与 EA-004 的 28 条、EA-009 的 61 条混算或直接比较。

## 9. 验证记录

执行环境：Python 3.11.15，`sqlglot 30.41.0`，沙盒内设置 `UV_CACHE_DIR=/tmp/uv-cache`。

| 命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_metric_audit.py` | `97 passed`（退出码 0，无跳过） |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_review_replay.py tests/unit/test_032_sql_analysis.py` | `43 passed`（退出码 0，无跳过） |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_evidence_review.py tests/unit/test_sql_prompt_contract.py` | `28 passed`（退出码 0，无跳过） |

（测试需离线依赖；本机无网络时先 `UV_CACHE_DIR=/tmp/uv-cache uv sync --offline`，再以 `uv run --offline pytest` 执行。上述数字为 EA-011H 退修后实测；runner 按卡面使用 `uv run pytest -q tests/unit/test_sql_metric_audit.py`。）

## 10. 证据等级、未验证边界与风险

**证据等级**：归档静态分析（AST 表达式判定），非运行时验证。

**未验证边界**：

- 未执行任何归档 SQL，未连接数据库或 Ollama；
- 未重跑模型，未改变模型输出；
- 真实数据分布未知（零值、NULL、空分区、除零行为均未实测）；
- 静态候选不代表整题 `end_to_end_correct` 或得分变化，也不宣称修复或准确率改善；
- **代数边界（本规则集未覆盖，未覆盖 ≠ 业务合法）**：`(a+a)/a` 在 `a≠0` 时有定义且恒为 2；`a/(a+1)` 一般不恒定（随 `a` 变化）；`a/(a-a)` 分母恒为 0，是零分母风险。这些非同一表达式的单字段代数退化暂不自动扩展，按对照/需人工核对处理，不能据此认定业务合法；
- **CAST/COALESCE/NULLIF 边界**：无精度 `DECIMAL`/`NUMERIC` 转换仅在源类型有最小声明目录/字面量等证据时按可证无损剥离；声明目录只覆盖合成 `enterprise_demo` schema（未限定表名按明示默认 schema 假设），异 schema、未知 catalog、带点引号单标识符不继承类型；无源类型依据、带精度/刻度或窄化转换不确认时归未知。聚合/窗口及经派生投影喂给聚合的 COALESCE、NULLIF 保留，单侧变化不判恒等；只有当前除法的直接分母且比较值为数值零的 NULLIF 才标零值保护，内层 NULLIF 不推及外层。行级 `COALESCE(x,0)` 不是防除零保护，运行时零分母/NULL 行为未验证；
- 复杂子查询/相关子查询/多语句的别名与层级解析为有限静态近似，无法确定时归入未知。

**风险**：

- 静态规则只覆盖表达式结构，不验证业务语义（例如字段是否真实存在、是否允许除零）；
- 未知来源依赖人工或后续运行时证据裁定；
- 是否将本诊断接入运行时或评分流程，需技术负责人依据误标与未知证据另行决定。

## 11. 后续接手

1. 先读 `scripts/audit_sql_metric.py` 中 `classify_division()` 与 `_canon()`，理解候选/对照/未知的判定路径及 EA-011G/EA-011H 的 unknown 优先、源类型感知 CAST（含限定名 schema 核对）、聚合/派生投影内 NULLIF/COALESCE、直接分母 NULLIF 保护标注与引号标识符处理；
2. 运行 `uv run python scripts/audit_sql_metric.py --json` 复现归档计数与 4 条 finding；
3. 运行 `uv run pytest -q tests/unit/test_sql_metric_audit.py` 复现合成阳性/对照/未知用例（含 EA-011G 的 NULLIF 聚合反例、无源类型 CAST 未知、重复 `--models` 用例，以及 EA-011H 的异 schema/未知 catalog/带点引号标识符与直接分母 NULLIF 用例）；
4. 若技术负责人决定扩展规则，优先补充合成边界用例，再重跑归档与相邻 SQL 回归。

## 12. 贡献归属

- **AI 已完成（技术实现与裁定建议）**：`scripts/audit_sql_metric.py`、`tests/unit/test_sql_metric_audit.py`、本文件（表达式级静态审计规则、EA-011F 四项退修、EA-011G NULLIF/CAST 源类型退修、EA-011H 限定名类型核对与直接分母 NULLIF 保护判定退修、合成阳性/对照/未知用例、032 归档逐模型×臂计数与已知阳性核对）。上述审计结论属于 AI 技术裁定 / 待审内容，不等同于用户已亲自验证。
- **任务卡与审查口径（非用户亲自实现）**：任务范围、只读/不重跑红线、EA-011F、EA-011G 与 EA-011H 退修要求及验收方式来自任务卡 / EA 技术负责人审查意见；用户仅在需求方向与范围层面确认，未逐行复核代码或独立复现。
- **用户已亲自完成**：截至本文件更新，用户尚未亲自修改代码、独立运行脚本或验证审计结论（无证据可记为已完成）。
- **计划后续由用户亲自完成**：复核 `classify_division()` 判定路径、独立运行审计脚本复现 4 条 finding、在技术负责人裁定后补充/验证是否扩展非同一表达式退化规则。
- **未完成 / 待裁定**：未将规则接入运行时或评分流程；未验证真实数据分布与运行时零分母/NULL 行为；未据当前两个相同题号阳性启用拦截（EA-012 待本链双审合并后再接续）。
