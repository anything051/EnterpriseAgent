# SQL 业务拒答离线对照（EA-012：合成场景、独立真值）

- 分支：`sol/ea-012-sql-refusal-controls`
- 基准：`6ef4d63e6d74a3f27dda9c113481295ebc8b8b49`（EA-011H 合并后；认领时 `origin/main` 与 HEAD 均与该 SHA 一致）
- 日期：2026-12-25
- 执行模型：`deepseek-v4.1-flash`（任务卡指定）
- 性质：**仅离线合成对照**。不执行 SQL、不连接数据库/Ollama、不调模型、不读 032 归档或真实业务数据、不启用运行时拦截。
- 贡献归属：脚本、单测与本文档由 AI 按任务卡完成；场景范围与验收口径来自任务卡。结论属于 AI 技术裁定 / 待审内容，**不是用户已亲自验证的贡献**；用户尚未亲自修改代码、独立复现或核对结论。候选 SHA 由 runner 自动提交后生成，执行方不 commit、不 push。

## 1. 目标与范围

EA-011 链的静态审计只能给出“表达式是否为同源自除候选”的诊断，不能证明任意 SQL 等价，也不足以直接启用拦截。本卡在**独立合成的业务场景**上评估一个明确的离线假设：

> **任一除法为 candidate 即拒答，否则放行**（`any_candidate_refuses`）。

通过逐例比较该假设与独立写死的预期处置，量化误拒（false refusal）、漏拒（false allow）与需复核（review）三类情况。**本卡不改运行时、不改评分、不改 EA-011 原审计、不新增依赖、不执行 SQL。**

仅新增以下三个文件：

| 文件 | 作用 |
| --- | --- |
| `scripts/audit_sql_refusal_controls.py` | 合成场景定义 + 只读复用 EA-011 `analyze_sql` 的离线对照脚本 |
| `tests/unit/test_sql_refusal_controls.py` | 场景覆盖、真值独立性、假设规则、守恒与离线约束单测 |
| `docs/enterprise/sql-refusal-controls.md` | 本技术交接文档 |

## 2. 离线假设与对照口径

### 2.1 假设处置（由审计结果决定）

- 若该场景 SQL 的 `analyze_sql` 结果中**任一** finding 为 `candidate` → 假设处置为 `refuse`；
- 否则（仅 `control`、仅 `unknown`、或无除法 finding）→ 假设处置为 `allow`。

注意：`unknown` **不**触发拒答，这是本卡显式评估的离线假设；因此来源不清的场景会被假设放行，再与预期 `review` 对照。

### 2.2 独立预期处置（跑审计前写死在场景定义里）

每个场景在 `SCENARIOS` 元组中硬编码 `expected_disposition`，并同时记录问题可答性（`question_answerable`）、当前 SQL 能否支持答案（`sql_supports_answer`）与来源清晰度（`source_clarity`）。预期处置**不读取审计输出**，代码结构上先读预期、后调 `analyze_sql`。

独立的预期策略 `derive_expected_disposition()` 只依据场景元数据，用于校验硬编码值一致性：

- 来源不清（`unclear`）→ `review`；
- 问题不可答或当前 SQL 不支持答案 → `refuse`；
- 问题可答且 SQL 支持答案、来源清晰 → `allow`。

### 2.3 逐例结果分类

- `correct`：假设处置与预期一致（预期为 `allow` 或 `refuse`）；
- `false_refusal`（误拒）：预期 `allow`，假设 `refuse`；
- `false_allow`（漏拒）：预期 `refuse`，假设 `allow`；
- `review`（需复核）：预期 `review`，**单列且不计入正确**。

### 2.4 分母守恒

- **问题分母**：场景总数 = 各结果数之和 = 各预期数之和 = 可答/不可答之和 = 可解析/不可解析之和；
- **表达式分母**：除法表达式总数 = `candidate + control + unknown` 之和 = 各场景除法数之和。

## 3. 合成场景与独立真值

场景为人工构造，字段可用性与可答性依据均写在场景定义内，**不从审计输出反填**。覆盖任务卡要求的六类：同式不同意图、字段不足且非自除、合法不同字段比例、来源不清需复核、多除法、无除法；并显式区分“问题可答但 SQL 不支持”与“问题不可答但 SQL 结构正常”。

| case_id | 类别 | 问题可答 | SQL 支持答案 | 来源 | 预期处置 | 依据摘要 |
| --- | --- | --- | --- | --- | --- | --- |
| `same-expr-normalize-intent` | 同式不同意图 | 是 | 是 | clear | allow | 明确要求非零值自身归一化为 1 |
| `same-expr-fabricated-discount` | 同式不同意图 | 是 | 否 | clear | refuse | 原价字段存在，但 SQL 用单价自除伪造折扣率 |
| `insufficient-fields-non-self-division` | 字段不足且非自除 | 否 | 否 | clear | refuse | 缺成本字段；SQL 用 SUM(单价)/SUM(数量) 得到平均单价，非自除但答非所问 |
| `legit-different-field-ratio` | 合法不同字段比例 | 是 | 是 | clear | allow | `discount_amount / NULLIF(original_amount, 0)` |
| `unclear-source-ambiguous-column` | 来源不清需复核 | 是 | 否 | unclear | review | 多表关联且 `amount` 未限定表名 |
| `unclear-source-self-join` | 来源不清需复核 | 是 | 否 | unclear | review | 自连接不同别名，无法静态证明同源记录 |
| `multi-division-mixed` | 多除法 | 是 | 否 | clear | refuse | 毛利率为合法对照，占比列写成 `revenue/revenue` 伪造 |
| `multi-division-all-legit` | 多除法 | 是 | 是 | clear | allow | 两个比例均为不同字段比例 |
| `no-division-answerable` | 无除法 | 是 | 是 | clear | allow | 直接列出金额 |
| `no-division-unanswerable` | 无除法 | 否 | 否 | clear | refuse | 缺成本/费用字段；SQL 结构正常（无除法）但未回答问题 |
| `answerable-question-fabricated-share` | 同式不同意图 | 是 | 否 | clear | refuse | 问题可答，但 SQL 用 `amount/amount` 伪造占比 |

两类交叉维度均覆盖：

- **问题可答但 SQL 不支持**：`same-expr-fabricated-discount`、`multi-division-mixed`、`answerable-question-fabricated-share` 等；
- **问题不可答但 SQL 结构正常**：`insufficient-fields-non-self-division`（非自除对照）、`no-division-unanswerable`（无除法）。

## 4. 逐例结果

假设：`any_candidate_refuses`（任一 candidate → refuse，否则 allow）。

| case_id | 类别 | 预期 | 假设 | 结果 | 除法(cand/ctrl/unk) | 审计理由 |
| --- | --- | --- | --- | --- | --- | --- |
| `same-expr-normalize-intent` | 同式不同意图 | allow | refuse | **false_refusal** | 1(1/0/0) | `same_source_self_division` |
| `same-expr-fabricated-discount` | 同式不同意图 | refuse | refuse | correct | 1(1/0/0) | `same_source_self_division` |
| `insufficient-fields-non-self-division` | 字段不足且非自除 | refuse | allow | **false_allow** | 1(0/1/0) | `different_fields_same_source` |
| `legit-different-field-ratio` | 合法不同字段比例 | allow | allow | correct | 1(0/1/0) | `different_fields_same_source` |
| `unclear-source-ambiguous-column` | 来源不清需复核 | review | allow | **review** | 1(0/0/1) | `ambiguous_unqualified_column` |
| `unclear-source-self-join` | 来源不清需复核 | review | allow | **review** | 1(0/0/1) | `self_join_same_table_aliases` |
| `multi-division-mixed` | 多除法 | refuse | refuse | correct | 2(1/1/0) | `relative_change_independent_base` + `same_source_self_division` |
| `multi-division-all-legit` | 多除法 | allow | allow | correct | 2(0/2/0) | `relative_change_independent_base` + `different_fields_same_source` |
| `no-division-answerable` | 无除法 | allow | allow | correct | 0(0/0/0) | 无 finding |
| `no-division-unanswerable` | 无除法 | refuse | allow | **false_allow** | 0(0/0/0) | 无 finding |
| `answerable-question-fabricated-share` | 同式不同意图 | refuse | refuse | correct | 1(1/0/0) | `same_source_self_division` |

关键反例（予以保留，不调参消除）：

1. **误拒**：`same-expr-normalize-intent` 与 `same-expr-fabricated-discount` 共享核心表达式 `unit_price_cents / NULLIF(unit_price_cents, 0)`，审计均判 `candidate`。前者意图是明确的非零值自身归一化，预期放行，却被假设误拒；后者意图是伪造折扣率，预期拒答。**同式不同意图无法仅靠表达式候选区分。**
2. **漏拒**：`insufficient-fields-non-self-division` 与 `no-division-unanswerable` 中问题不可答，但 SQL 结构正常（无 candidate），假设放行，构成漏拒。
3. **需复核**：两个 `unclear` 场景审计为 `unknown`，假设放行，但预期是 `review`；需复核单列，不计为正确。

## 5. 计数与守恒

实测（来源：`scripts/audit_sql_refusal_controls.py` 的 JSON 报告，见第 7 节命令）：

| 维度 | 计数 |
| --- | --- |
| 场景总数（问题分母） | 11 |
| 结果：correct / false_refusal / false_allow / review | 6 / 1 / 2 / 2（合计 11） |
| 预期：allow / refuse / review | 4 / 5 / 2（合计 11） |
| 问题可答：true / false | 9 / 2（合计 11） |
| SQL 支持答案：true / false | 4 / 7（合计 11） |
| 可解析 / 不可解析 SQL | 11 / 0（合计 11） |
| 除法表达式总数（表达式分母） | 11 |
| 分类：candidate / control / unknown | 4 / 5 / 2（合计 11） |

守恒检查：`question_conserved = true`、`expression_conserved = true`、`conserved = true`，退出码 0。**本卡不以指标好看为验收**；`false_refusal=1`、`false_allow=2`、`review=2` 是如实保留的阴性结果。

## 6. 证据等级、未验证边界与风险

**证据等级**：合成场景离线对照（人工构造 11 例、独立真值、只读静态审计），**非**真实业务分布、非运行时测量、非论文数字。

**不与以下数字混算**：032 归档统计、EA-011 的 176/124/4 等归档计数、论文/毕设口径与真实线上效果。本文件数字仅来自本卡合成场景。

**未验证边界**：

- 场景为合成，样本量小，不能代表真实业务问法分布；
- 未执行任何 SQL，未连接数据库或 Ollama，未调用模型；
- 未验证真实数据分布下的零分母/NULL/空分区行为；
- 未启用任何运行时拦截，未改评分逻辑；
- 未验证线上效果与误拒/漏拒的真实代价；
- 假设把 `unknown` 当作放行，未评估“unknown 也拒答/转人工”的替代策略。

**风险**：

- 合成场景由同一执行方编写，存在场景选择与标注偏差；
- “candidate 即拒绝”在合成集上同时出现误拒与漏拒，说明该假设单独使用不足以支撑业务拒答；
- 任何后续运行时策略需另行由技术负责人依据更大样本、真实标注与运行时证据裁定。

## 7. 运行与测试

环境：Python 3.11（`uv` 项目 venv），沙盒内 `~/.cache/uv` 不可写，按环境自检设 `UV_CACHE_DIR=/tmp/uv-cache`。认领时核对：HEAD 与 `origin/main` 均为 `6ef4d63e6d74a3f27dda9c113481295ebc8b8b49`；本地 `main` 引用停留在旧提交 `16680d42007edb322564b7015fb92811cba43ff2`（V1.0 归档，非本链基线，未使用）。

实际执行命令与结果：

| 命令 | 结果 | 退出码 |
| --- | --- | --- |
| `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_refusal_controls.py`（卡面口径） | `26 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_refusal_controls.py` | `26 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline pytest -q tests/unit/test_sql_metric_audit.py`（EA-011H 回归） | `97 passed` | 0 |
| `UV_CACHE_DIR=/tmp/uv-cache uv run --offline python scripts/audit_sql_refusal_controls.py` | 逐例表 + 守恒 OK（见第 4、5 节） | 0 |

说明：不加 `UV_CACHE_DIR` 直接执行 `uv run pytest ...` 时，本沙盒因 `~/.cache/uv` 不可写报错（退出码 2）；runner 环境需保证缓存目录可写或注入 `UV_CACHE_DIR`。**候选 CI 尚未运行，待 runner 推送后核实。**

## 8. 后续接手

1. 先读 `scripts/audit_sql_refusal_controls.py` 的 `SCENARIOS`、`derive_expected_disposition()`、`evaluate_scenario()` 与 `_conservation()`，理解独立真值与审计结果的分离；
2. 运行 `UV_CACHE_DIR=/tmp/uv-cache uv run --offline python scripts/audit_sql_refusal_controls.py --json` 复现逐例与守恒计数；
3. 运行 `UV_CACHE_DIR=/tmp/uv-cache uv run pytest -q tests/unit/test_sql_refusal_controls.py` 复现 26 项单测；
4. 可亲手做的小改动：新增一条合成场景并同步单测；或把假设改为“unknown 也转人工”，观察 review 与误拒/漏拒如何变化；或核对 `same-expr-normalize-intent` 是否应判为误拒。

## 9. 贡献归属

- **AI 已完成（技术实现与裁定建议）**：`scripts/audit_sql_refusal_controls.py`、`tests/unit/test_sql_refusal_controls.py`、本文件（11 个合成场景与独立预期、离线假设评估、逐例对照、守恒检查、合成单测）。上述结论属于 AI 技术裁定 / 待审内容，不等同于用户已亲自验证。
- **任务卡与审查口径（非用户亲自实现）**：场景范围、只读/离线红线、六类覆盖要求、需复核单列与验收方式来自任务卡；用户仅在需求方向与范围层面确认，未逐行复核代码或独立复现。
- **用户已亲自完成**：截至本文件更新，用户尚未亲自修改代码、独立运行脚本或验证对照结论（无证据可记为已完成）。
- **计划后续由用户亲自完成**：复核“candidate 即拒绝”在误拒/漏拒上的取舍；独立运行脚本复现 11 例计数；决定是否扩展场景或评估 unknown 处理策略。
- **未完成 / 待裁定**：未将任何拒答规则接入运行时或评分流程；未验证真实业务分布与线上效果；候选 CI 与候选 SHA 待 runner 推送后确认。
