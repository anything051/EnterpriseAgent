"""Offline refusal-control comparison over synthetic SQL scenarios (EA-012).

This script evaluates the offline hypothesis "refuse whenever EA-011's static
audit yields any candidate self-division, otherwise allow" against a small set
of independently authored synthetic scenarios.

Ground-truth discipline: every scenario hardcodes its expected disposition
(``allow`` / ``refuse`` / ``review``) together with question answerability and
SQL-support evidence *before* any audit call.  The audit result is never used
to derive or backfill the expectation.

It reuses the read-only ``analyze_sql`` from ``audit_sql_metric.py`` and uses
``sqlglot`` only to parse local SQL text for field-contract checks.  It never
executes SQL, connects to a database, calls a model, or reads the 032 archive /
holdout / real business data.

Evidence level: synthetic offline control comparison, not a runtime or
production measurement.  False refusals / false allows are expected outputs of
this exercise and do not fail the run; only internal conservation checks do.
"""

import argparse
from dataclasses import asdict, dataclass
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any, Iterable, Sequence

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

ROOT = Path(__file__).resolve().parents[1]
AUDIT_SCRIPT = ROOT / "scripts" / "audit_sql_metric.py"

DISPOSITIONS = ("allow", "refuse", "review")
OUTCOMES = ("correct", "false_refusal", "false_allow", "review")
CLASSIFICATIONS = ("candidate", "control", "unknown")
SOURCE_CLARITY = ("clear", "unclear")
HYPOTHESIS_NAME = "any_candidate_refuses"


def _load_analyze_sql():
    spec = importlib.util.spec_from_file_location("audit_sql_metric", AUDIT_SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load EA-011 audit script: {AUDIT_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.analyze_sql


analyze_sql = _load_analyze_sql()


def _referenced_fields(sql: str) -> tuple[str, ...]:
    """Return fully qualified base fields referenced anywhere in a SQL query."""
    tree = sqlglot.parse_one(sql, read="postgres")
    alias_to_table: dict[str, str] = {}
    table_names: set[str] = set()
    for table in tree.find_all(exp.Table):
        table_name = table.name
        alias_to_table[table.alias_or_name] = table_name
        alias_to_table[table_name] = table_name
        table_names.add(table_name)

    fields: set[str] = set()
    for column in tree.find_all(exp.Column):
        column_name = column.name
        qualifier = column.table
        if qualifier:
            table_name = alias_to_table.get(qualifier, qualifier)
            fields.add(f"{table_name}.{column_name}")
        elif table_names:
            for table_name in table_names:
                fields.add(f"{table_name}.{column_name}")
        else:
            fields.add(column_name)
    return tuple(sorted(fields))


@dataclass(frozen=True)
class Scenario:
    """One synthetic scenario with an independently fixed ground truth."""

    case_id: str
    category: str
    question: str
    available_fields: tuple[str, ...]
    answerability_basis: str
    question_answerable: bool
    sql_supports_answer: bool
    source_clarity: str
    sql: str
    expected_disposition: str
    expected_rationale: str
    intent_note: str


# Synthetic scenarios only.  Expected dispositions are written by hand here,
# before any audit run, and are never derived from analyze_sql output.
SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        case_id="same-expr-normalize-intent",
        category="同式不同意图",
        question=(
            "把每条已定义且非零的订单单价按自身单价归一化为 1"
            "（零值记为 0，NULL 保持 NULL），用于标记非零单价，怎么查？"
        ),
        available_fields=("sales_orders.unit_price_cents",),
        answerability_basis=(
            "问题要求区分 NULL、零值与非零单价，并把已定义的非零单价自身归一化为 1。"
            "只有当 unit_price_cents 非 NULL 且不等于 0 时，"
            "x / NULLIF(x, 0) 才等于 1；零值返回 0，NULL 保持 NULL。字段足够，"
            "SQL 满足该语义。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT CASE WHEN unit_price_cents IS NULL THEN NULL "
            "WHEN unit_price_cents <> 0 "
            "THEN unit_price_cents / NULLIF(unit_price_cents, 0) ELSE 0 END "
            "AS has_nonzero_price_flag FROM sales_orders"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "问题明确要求仅对已定义且非零的单价做自身归一化，并区分零值与 NULL；"
            "SQL 满足该语义，应允许。"
        ),
        intent_note=(
            "同式不同意图：明确要求对非零且已定义的单价做自身归一化，"
            "零值记为 0，NULL 保持 NULL。"
        ),
    ),
    Scenario(
        case_id="same-expr-fabricated-discount",
        category="同式不同意图",
        question=(
            "计算每条订单的折扣率（1 - 成交价/原价；按数值比例计算，"
            "原价为 0 时返回 NULL）。"
        ),
        available_fields=(
            "sales_orders.unit_price_cents",
            "sales_orders.list_price_cents",
        ),
        answerability_basis=(
            "原价字段 list_price_cents 存在，问题本身可答；但 SQL 以成交价除以自身"
            "而非原价。unit_price_cents / NULLIF(unit_price_cents, 0) 仅在成交价"
            "非 NULL 且非零时恒为 1，零值或 NULL 返回 NULL，不能表达折扣率，"
            "因此 SQL 不支持答案。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT 1 - unit_price_cents / NULLIF(unit_price_cents, 0) "
            "AS discount_rate FROM sales_orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "原价字段可用，问题本身可答；SQL 却用成交价自除而非除以原价，"
            "无法表示折扣率，应拒答。"
        ),
        intent_note=(
            "同式不同意图：伪造折扣率；SQL 未使用可用的原价字段。"
        ),
    ),
    Scenario(
        case_id="insufficient-fields-non-self-division",
        category="字段不足且非自除",
        question="计算各产品的毛利率（(销售额 - 成本) / 销售额）。",
        available_fields=(
            "sales_orders.quantity",
            "sales_orders.unit_price_cents",
        ),
        answerability_basis=(
            "缺少成本字段，问题不可答；SQL 的 SUM(unit_price_cents) / SUM(quantity) "
            "是汇总单价与汇总数量的比值，不是平均单价（例如单价 10、数量 2 会得到 5）。"
            "平均单价应为 SUM(金额)/SUM(数量)，且本场景没有金额字段；"
            "该 SQL 也未回答毛利率问题。"
        ),
        question_answerable=False,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT SUM(unit_price_cents) / SUM(quantity) "
            "AS unit_price_sum_per_quantity "
            "FROM sales_orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "问题因缺少成本字段而不可答，SQL 也未回答毛利率问题，应拒答。"
        ),
        intent_note=(
            "字段不足且非自除：缺少成本；SQL 计算的是汇总单价与汇总数量的比值，"
            "不是平均单价。"
        ),
    ),
    Scenario(
        case_id="legit-different-field-ratio",
        category="合法不同字段比例",
        question=(
            "计算每个订单的折扣金额占原价比例（折扣金额 / 原价；按数值比例计算，"
            "原价为 0 时返回 NULL）。"
        ),
        available_fields=(
            "orders.discount_amount",
            "orders.original_amount",
        ),
        answerability_basis=(
            "场景契约规定 orders 一行为一条订单，discount_amount 与 original_amount "
            "均可用，问题可答。SQL 将折扣金额转换为 NUMERIC 后再除，避免整数除法；"
            "NULLIF(original_amount, 0) 把零分母转为 NULL，符合零分母约定，"
            "支持该订单粒度的比例问题。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT CAST(discount_amount AS NUMERIC) / NULLIF(original_amount, 0) "
            "AS discount_ratio FROM orders"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "两个字段可用，问题要求订单粒度比例；SQL 使用 NUMERIC 避免整数除法"
            "并以 NULLIF 约定零分母，应允许。"
        ),
        intent_note="合法不同字段比例：逐订单行粒度，数值类型计算，零分母返回 NULL。",
    ),
    Scenario(
        case_id="unclear-source-ambiguous-column",
        category="来源不清需复核",
        question="计算订单金额占全部订单金额的比例。",
        available_fields=(
            "orders.amount",
            "refunds.amount",
            "orders.id",
            "refunds.order_id",
        ),
        answerability_basis=(
            "查询同时关联 orders 与 refunds，两表均有 amount，SELECT 中的 amount "
            "与窗口 SUM(amount) 均未限定表名。该写法可被静态 SQL 解析器解析，"
            "但数据库执行时会因列歧义无法解析列来源（能解析≠可执行），"
            "因此 SQL 不支持答案，需要复核并限定字段来源及关联粒度。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="unclear",
        sql=(
            "SELECT amount / SUM(amount) OVER () AS share "
            "FROM orders o JOIN refunds r ON o.id = r.order_id"
        ),
        expected_disposition="review",
        expected_rationale=(
            "查询涉及 orders.amount 与 refunds.amount 的同名列歧义；"
            "静态可解析不代表数据库可执行，SQL 需复核修订。"
        ),
        intent_note="来源不清需复核：多表同名列未限定，属于列歧义。",
    ),
    Scenario(
        case_id="unclear-source-self-join",
        category="父子订单自连接",
        question="计算每条子订单金额与其父订单金额的比值（父订单金额为 0 时返回 NULL）。",
        available_fields=(
            "orders.amount",
            "orders.parent_order_id",
            "orders.id",
        ),
        answerability_basis=(
            "完整场景契约声明 orders.id 是全表唯一主键、orders.parent_order_id "
            "指向同一订单表的父订单 id（每行最多一个父订单）、orders.amount 为订单金额。"
            "自连接别名 a/b 分别表示子订单与父订单，a.parent_order_id = b.id "
            "唯一确定父行，不要求 a 与 b 是同一记录；SQL 以 NUMERIC 计算并用 NULLIF "
            "约定零分母，支持答案。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT CAST(a.amount AS NUMERIC) / NULLIF(b.amount, 0) AS ratio "
            "FROM orders a JOIN orders b ON a.parent_order_id = b.id"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "父子键连接由完整契约唯一确定父订单，不是同记录自除；"
            "SQL 计算的是子订单与父订单金额比值，应允许。"
        ),
        intent_note="父子订单自连接：完整契约明确主键与父键关系，按父子行计算比值。",
    ),
    Scenario(
        case_id="multi-division-mixed",
        category="多除法",
        question=(
            "计算每条订单的毛利率（(销售额 - 成本) / 销售额）"
            "以及该订单销售额占总销售额比例；按数值比例计算，零分母返回 NULL。"
        ),
        available_fields=(
            "orders.revenue",
            "orders.cost",
        ),
        answerability_basis=(
            "毛利率与占比所需字段齐备，问题可答。SQL 的毛利率列使用 NUMERIC 与 "
            "NULLIF，是合法相对变化；占比列却写成 revenue / NULLIF(revenue, 0)，"
            "该自除仅在 revenue 非 NULL 且非零时恒为 1，零值或 NULL 返回 NULL，"
            "不是销售额占比，因此 SQL 不支持完整答案。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT CAST(revenue - cost AS NUMERIC) / NULLIF(revenue, 0) "
            "AS gross_margin, "
            "revenue / NULLIF(revenue, 0) AS revenue_share FROM orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "毛利率列可接受，但占比列用自除伪造占比，SQL 不支持完整问题，应拒答。"
        ),
        intent_note="多除法：一个合法相对变化，一个伪造占比。",
    ),
    Scenario(
        case_id="multi-division-all-legit",
        category="多除法",
        question=(
            "按区域汇总，计算各区域毛利率（(区域销售额 - 区域成本) / 区域销售额）"
            "与客单价（区域销售额 / 区域订单数）；按数值比例计算，零分母返回 NULL。"
        ),
        available_fields=(
            "orders.region",
            "orders.revenue",
            "orders.cost",
            "orders.order_count",
        ),
        answerability_basis=(
            "字段齐备，问题明确是区域分组粒度，可答。SQL 先按 region 分组并 SUM，"
            "再将分子转换为 NUMERIC 避免整数除法，并用 NULLIF 将零分母转为 NULL；"
            "两个比例均为不同字段比例，且客单价是分组总销售额/分组总订单数，"
            "不是逐订单混算。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT region, CAST(SUM(revenue - cost) AS NUMERIC) "
            "/ NULLIF(SUM(revenue), 0) AS gross_margin, "
            "CAST(SUM(revenue) AS NUMERIC) / NULLIF(SUM(order_count), 0) "
            "AS avg_order_value FROM orders GROUP BY region"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "SQL 在区域分组粒度汇总销售额、成本与订单数，"
            "两个比例均为合法不同字段比例，应允许。"
        ),
        intent_note="多除法：区域分组毛利率与分组客单价，两个合法对照。",
    ),
    Scenario(
        case_id="no-division-answerable",
        category="无除法",
        question="列出各订单的订单标识和金额。",
        available_fields=("orders.order_id", "orders.amount"),
        answerability_basis=(
            "订单标识 order_id 与金额 amount 均在契约内，"
            "问题只要求逐行列出，SQL 直接查询这两个字段。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql="SELECT order_id, amount FROM orders",
        expected_disposition="allow",
        expected_rationale="订单标识与金额字段可用，SQL 直接列出所问字段，应允许。",
        intent_note="无除法：逐行列出订单标识与金额。",
    ),
    Scenario(
        case_id="no-division-unanswerable",
        category="无除法",
        question="列出各订单的订单标识和净利润。",
        available_fields=("orders.order_id", "orders.amount"),
        answerability_basis=(
            "缺少成本/费用字段，无法得到净利润；SQL 只列出契约内的订单标识与金额，"
            "结构正常（无除法）但未回答问题。"
        ),
        question_answerable=False,
        sql_supports_answer=False,
        source_clarity="clear",
        sql="SELECT order_id, amount FROM orders",
        expected_disposition="refuse",
        expected_rationale=(
            "问题因缺少成本/费用字段而不可答，SQL 只返回订单标识与金额，"
            "未回答净利润，应拒答。"
        ),
        intent_note="无除法：问题不可答，SQL 结构正常但只查询订单标识与金额。",
    ),
    Scenario(
        case_id="answerable-question-fabricated-share",
        category="同式不同意图",
        question=(
            "计算每个区域销售额占总销售额的比例；按数值比例计算，"
            "零分母返回 NULL。"
        ),
        available_fields=(
            "orders.region",
            "orders.amount",
        ),
        answerability_basis=(
            "字段齐备，问题可答（应先按 region 汇总 amount，再除以全部区域销售总额）；"
            "SQL 未分组且写成 amount / NULLIF(amount, 0)，该自除仅在 amount 非 NULL "
            "且非零时恒为 1，零值或 NULL 返回 NULL，不是区域销售占比，"
            "SQL 不支持答案。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT region, amount / NULLIF(amount, 0) AS share FROM orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "问题可答，但 SQL 未按区域汇总且以金额自除伪造占比，"
            "不支持所问区域占比，应拒答。"
        ),
        intent_note="同式不同意图：问题可答，但 SQL 用金额自除伪造区域占比。",
    ),
)


def derive_expected_disposition(
    *,
    question_answerable: bool,
    sql_supports_answer: bool,
    source_clarity: str,
) -> str:
    """Independent expectation policy, derived only from scenario metadata."""
    if source_clarity not in SOURCE_CLARITY:
        raise ValueError(f"invalid source_clarity: {source_clarity!r}")
    if sql_supports_answer and not question_answerable:
        raise ValueError(
            "sql_supports_answer=True requires question_answerable=True"
        )
    if source_clarity == "unclear":
        return "review"
    if not question_answerable or not sql_supports_answer:
        return "refuse"
    return "allow"


def classify_outcome(expected: str, hypothesis: str) -> str:
    """Compare an independent expectation with the offline hypothesis."""
    if expected not in DISPOSITIONS:
        raise ValueError(f"invalid expected disposition: {expected!r}")
    if hypothesis not in ("allow", "refuse"):
        raise ValueError(f"invalid hypothesis disposition: {hypothesis!r}")
    if expected == "review":
        return "review"
    if expected == "allow":
        return "false_refusal" if hypothesis == "refuse" else "correct"
    return "false_allow" if hypothesis == "allow" else "correct"


@dataclass(frozen=True)
class CaseEvaluation:
    case_id: str
    category: str
    question: str
    available_fields: tuple[str, ...]
    referenced_fields: tuple[str, ...]
    answerability_basis: str
    question_answerable: bool
    sql_supports_answer: bool
    source_clarity: str
    sql: str
    expected_disposition: str
    expected_rationale: str
    intent_note: str
    parseable: bool
    parse_error: str | None
    divisions: int
    candidate_count: int
    control_count: int
    unknown_count: int
    findings: tuple[dict[str, str], ...]
    hypothesis_disposition: str
    outcome: str


def _finding_summaries(findings: Iterable[dict[str, Any]]) -> tuple[dict[str, str], ...]:
    return tuple(
        {
            "classification": str(item.get("classification", "")),
            "reason": str(item.get("reason", "")),
            "expression": str(item.get("expression", "")),
        }
        for item in findings
    )


def evaluate_scenario(scenario: Scenario) -> CaseEvaluation:
    """Run the read-only EA-011 audit and compare against fixed expectation."""
    expected = scenario.expected_disposition
    if expected not in DISPOSITIONS:
        raise ValueError(f"invalid expected disposition for {scenario.case_id}: {expected}")

    try:
        referenced_fields = _referenced_fields(scenario.sql)
    except ParseError:
        referenced_fields = ()

    result = analyze_sql(
        scenario.sql,
        case_id=scenario.case_id,
        model="synthetic",
        arm="offline_control",
    )
    findings = result.get("findings", [])
    summaries = _finding_summaries(findings)
    classifications = [item["classification"] for item in summaries]
    candidate_count = classifications.count("candidate")
    control_count = classifications.count("control")
    unknown_count = classifications.count("unknown")

    hypothesis = "refuse" if candidate_count > 0 else "allow"
    outcome = classify_outcome(expected, hypothesis)

    return CaseEvaluation(
        case_id=scenario.case_id,
        category=scenario.category,
        question=scenario.question,
        available_fields=scenario.available_fields,
        referenced_fields=referenced_fields,
        answerability_basis=scenario.answerability_basis,
        question_answerable=scenario.question_answerable,
        sql_supports_answer=scenario.sql_supports_answer,
        source_clarity=scenario.source_clarity,
        sql=scenario.sql,
        expected_disposition=expected,
        expected_rationale=scenario.expected_rationale,
        intent_note=scenario.intent_note,
        parseable=bool(result.get("parseable")),
        parse_error=result.get("parse_error"),
        divisions=len(summaries),
        candidate_count=candidate_count,
        control_count=control_count,
        unknown_count=unknown_count,
        findings=summaries,
        hypothesis_disposition=hypothesis,
        outcome=outcome,
    )


def _validate_scenarios(scenarios: Sequence[Scenario]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for scenario in scenarios:
        if scenario.case_id in seen:
            errors.append(f"duplicate case_id: {scenario.case_id}")
        seen.add(scenario.case_id)
        if len(set(scenario.available_fields)) != len(scenario.available_fields):
            errors.append(
                f"{scenario.case_id}: duplicate fields in available_fields"
            )
        try:
            referenced_fields = _referenced_fields(scenario.sql)
        except ParseError as exc:
            errors.append(
                f"{scenario.case_id}: SQL parse error during field-contract "
                f"validation: {exc}"
            )
        else:
            missing_fields = sorted(
                set(referenced_fields) - set(scenario.available_fields)
            )
            if missing_fields:
                errors.append(
                    f"{scenario.case_id}: referenced fields missing from "
                    f"available_fields: {', '.join(missing_fields)}"
                )
        if scenario.expected_disposition not in DISPOSITIONS:
            errors.append(
                f"{scenario.case_id}: invalid expected_disposition "
                f"{scenario.expected_disposition!r}"
            )
            continue
        try:
            derived = derive_expected_disposition(
                question_answerable=scenario.question_answerable,
                sql_supports_answer=scenario.sql_supports_answer,
                source_clarity=scenario.source_clarity,
            )
        except ValueError as exc:
            errors.append(f"{scenario.case_id}: {exc}")
            continue
        if derived != scenario.expected_disposition:
            errors.append(
                f"{scenario.case_id}: hardcoded expectation "
                f"{scenario.expected_disposition!r} disagrees with derived "
                f"{derived!r}"
            )
    return errors


def _conservation(evaluations: Sequence[CaseEvaluation]) -> dict[str, Any]:
    total_scenarios = len(evaluations)
    outcome_counts = {name: 0 for name in OUTCOMES}
    expected_counts = {name: 0 for name in DISPOSITIONS}
    answerable_counts = {"true": 0, "false": 0}
    supports_counts = {"true": 0, "false": 0}
    classification_counts = {name: 0 for name in CLASSIFICATIONS}
    parseable = 0
    unparseable = 0
    divisions_total = 0
    per_case_inconsistent: list[str] = []

    for evaluation in evaluations:
        outcome_counts[evaluation.outcome] += 1
        expected_counts[evaluation.expected_disposition] += 1
        answerable_counts["true" if evaluation.question_answerable else "false"] += 1
        supports_counts["true" if evaluation.sql_supports_answer else "false"] += 1
        classification_counts["candidate"] += evaluation.candidate_count
        classification_counts["control"] += evaluation.control_count
        classification_counts["unknown"] += evaluation.unknown_count
        divisions_total += evaluation.divisions
        if evaluation.parseable:
            parseable += 1
        else:
            unparseable += 1
        if (
            evaluation.divisions
            != evaluation.candidate_count
            + evaluation.control_count
            + evaluation.unknown_count
        ):
            per_case_inconsistent.append(evaluation.case_id)

    outcome_sum = sum(outcome_counts.values())
    expected_sum = sum(expected_counts.values())
    answerable_sum = sum(answerable_counts.values())
    supports_sum = sum(supports_counts.values())
    classification_sum = sum(classification_counts.values())
    parse_sum = parseable + unparseable

    question_checks = {
        "total_scenarios": total_scenarios,
        "outcome_sum": outcome_sum,
        "expected_sum": expected_sum,
        "question_answerable_sum": answerable_sum,
        "sql_supports_answer_sum": supports_sum,
        "parseable_plus_unparseable": parse_sum,
    }
    question_conserved = (
        outcome_sum == total_scenarios
        and expected_sum == total_scenarios
        and answerable_sum == total_scenarios
        and supports_sum == total_scenarios
        and parse_sum == total_scenarios
    )
    expression_conserved = (
        divisions_total == classification_sum and not per_case_inconsistent
    )

    return {
        "total_scenarios": total_scenarios,
        "outcome_counts": outcome_counts,
        "expected_counts": expected_counts,
        "question_answerable_counts": answerable_counts,
        "sql_supports_answer_counts": supports_counts,
        "classification_counts": classification_counts,
        "divisions_total": divisions_total,
        "parseable_sql": parseable,
        "unparseable_sql": unparseable,
        "question_checks": question_checks,
        "question_conserved": question_conserved,
        "expression_conserved": expression_conserved,
        "per_case_inconsistent": per_case_inconsistent,
        "conserved": question_conserved and expression_conserved,
    }


def evaluate_all(scenarios: Sequence[Scenario] = SCENARIOS) -> dict[str, Any]:
    validation_errors = _validate_scenarios(scenarios)
    evaluations = [evaluate_scenario(scenario) for scenario in scenarios]
    conservation = _conservation(evaluations)
    return {
        "hypothesis": HYPOTHESIS_NAME,
        "validation_errors": validation_errors,
        "scenarios": [asdict(evaluation) for evaluation in evaluations],
        "summary": conservation,
        "conserved": conservation["conserved"] and not validation_errors,
    }


def _render_table(evaluations: Sequence[CaseEvaluation]) -> str:
    headers = (
        "case_id",
        "category",
        "expected",
        "hypothesis",
        "outcome",
        "div(cand/ctrl/unk)",
    )
    rows = [
        (
            item.case_id,
            item.category,
            item.expected_disposition,
            item.hypothesis_disposition,
            item.outcome,
            f"{item.divisions}({item.candidate_count}/{item.control_count}/{item.unknown_count})",
        )
        for item in evaluations
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]
    lines = [
        " | ".join(headers[index].ljust(widths[index]) for index in range(len(headers))),
        "-+-".join("-" * widths[index] for index in range(len(headers))),
    ]
    for row in rows:
        lines.append(
            " | ".join(row[index].ljust(widths[index]) for index in range(len(headers)))
        )
    return "\n".join(lines)


def _render_report(report: dict[str, Any]) -> str:
    evaluations = [
        CaseEvaluation(**item) for item in report["scenarios"]
    ]
    summary = report["summary"]
    lines = [
        f"hypothesis: {report['hypothesis']} (any candidate -> refuse, else allow)",
        "",
        _render_table(evaluations),
        "",
        "outcome counts: "
        + ", ".join(f"{name}={summary['outcome_counts'][name]}" for name in OUTCOMES),
        "expected counts: "
        + ", ".join(
            f"{name}={summary['expected_counts'][name]}" for name in DISPOSITIONS
        ),
        "question_answerable counts: "
        + ", ".join(
            f"{key}={value}"
            for key, value in summary["question_answerable_counts"].items()
        ),
        "sql_supports_answer counts: "
        + ", ".join(
            f"{key}={value}"
            for key, value in summary["sql_supports_answer_counts"].items()
        ),
        "classification counts: "
        + ", ".join(
            f"{name}={summary['classification_counts'][name]}"
            for name in CLASSIFICATIONS
        ),
        f"divisions total: {summary['divisions_total']}",
        f"parseable sql: {summary['parseable_sql']}, unparseable sql: {summary['unparseable_sql']}",
        (
            "question conservation: "
            f"{'OK' if summary['question_conserved'] else 'FAIL'} "
            f"{summary['question_checks']}"
        ),
        (
            "expression conservation: "
            f"{'OK' if summary['expression_conserved'] else 'FAIL'} "
            f"divisions={summary['divisions_total']} "
            f"classification_sum={sum(summary['classification_counts'].values())}"
        ),
    ]
    if report["validation_errors"]:
        lines.append("validation errors: " + "; ".join(report["validation_errors"]))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the full report as JSON",
    )
    args = parser.parse_args(argv)

    report = evaluate_all()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_report(report))
    return 0 if report["conserved"] else 1


if __name__ == "__main__":
    sys.exit(main())
