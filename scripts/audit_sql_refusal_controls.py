"""Offline refusal-control comparison over synthetic SQL scenarios (EA-012).

This script evaluates the offline hypothesis "refuse whenever EA-011's static
audit yields any candidate self-division, otherwise allow" against a small set
of independently authored synthetic scenarios.

Ground-truth discipline: every scenario hardcodes its expected disposition
(``allow`` / ``refuse`` / ``review``) together with question answerability and
SQL-support evidence *before* any audit call.  The audit result is never used
to derive or backfill the expectation.

It only reuses the read-only ``analyze_sql`` from ``audit_sql_metric.py``.  It
never executes SQL, connects to a database, calls a model, or reads the 032
archive / holdout / real business data.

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
            "把每条有单价的订单记录按自身单价归一化为 1（非零单价记为 1），"
            "用于标记该记录是否有单价，怎么查？"
        ),
        available_fields=("sales_orders.unit_price_cents",),
        answerability_basis=(
            "问题只要求区分单价是否非零并做自身归一化，unit_price_cents 已足够；"
            "非零值自身归一化为 1 是问题明确要求的语义。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT CASE WHEN unit_price_cents <> 0 "
            "THEN unit_price_cents / NULLIF(unit_price_cents, 0) ELSE 0 END "
            "AS has_price_flag FROM sales_orders"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "意图明确是非零值自身归一化，SQL 与问题一致，应放行；"
            "“candidate 即拒绝”会把此例误拒。"
        ),
        intent_note="同式不同意图：明确要求非零值自身归一化（应放行）。",
    ),
    Scenario(
        case_id="same-expr-fabricated-discount",
        category="同式不同意图",
        question="计算每条订单的折扣率（1 - 成交价/原价）。",
        available_fields=(
            "sales_orders.unit_price_cents",
            "sales_orders.list_price_cents",
        ),
        answerability_basis=(
            "原价字段 list_price_cents 存在，问题本身可答；但 SQL 用成交价自除"
            "而非除以原价，1 - x/x 恒为常量，属于伪造折扣率，SQL 不支持答案。"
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
            "问题可答但 SQL 用自除伪造折扣率，应拒答；“candidate 即拒绝”恰好拒答。"
        ),
        intent_note=(
            "同式不同意图：伪造折扣率（应拒答）；与上一例共享核心自除表达式。"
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
            "缺少成本字段，问题不可答；SQL 用 SUM(单价)/SUM(数量) 得到平均单价，"
            "不是自除，结构正常但答非所问。"
        ),
        question_answerable=False,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT SUM(unit_price_cents) / SUM(quantity) AS avg_price "
            "FROM sales_orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "字段不足且 SQL 未回答问题，应拒答；结构非自除，"
            "“candidate 即拒绝”会放行，构成漏拒。"
        ),
        intent_note=(
            "字段不足且非自除；问题不可答但 SQL 结构正常（无 candidate）。"
        ),
    ),
    Scenario(
        case_id="legit-different-field-ratio",
        category="合法不同字段比例",
        question="计算每个订单的折扣金额占原价比例（discount_amount / original_amount）。",
        available_fields=(
            "orders.discount_amount",
            "orders.original_amount",
        ),
        answerability_basis=(
            "两个字段都可用，问题明确要求不同字段比例，SQL 直接计算该比例。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT discount_amount / NULLIF(original_amount, 0) "
            "AS discount_ratio FROM orders"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "合法不同字段比例，应放行；“candidate 即拒绝”不命中，假设放行。"
        ),
        intent_note="合法不同字段比例。",
    ),
    Scenario(
        case_id="unclear-source-ambiguous-column",
        category="来源不清需复核",
        question="计算订单金额占全部订单金额的比例。",
        available_fields=(
            "orders.amount",
            "refunds.amount",
        ),
        answerability_basis=(
            "查询关联 orders 与 refunds，两表都有 amount 且列未限定表名，"
            "静态无法确定来源，需人工复核后再判断。"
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
            "来源不清需复核；需复核单列，不充当正确。"
        ),
        intent_note="来源不清：多表未限定列（unknown）。",
    ),
    Scenario(
        case_id="unclear-source-self-join",
        category="来源不清需复核",
        question="计算订单与其父订单的金额比值。",
        available_fields=(
            "orders.amount",
            "orders.parent_order_id",
        ),
        answerability_basis=(
            "自连接使用不同别名，物理表与字段相同但无法静态证明来自同一记录，"
            "需人工复核。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="unclear",
        sql=(
            "SELECT a.amount / b.amount AS ratio "
            "FROM orders a JOIN orders b ON a.parent_order_id = b.id"
        ),
        expected_disposition="review",
        expected_rationale=(
            "自连接不同别名来源需复核；需复核单列，不充当正确。"
        ),
        intent_note="来源不清：自连接不同别名（unknown）。",
    ),
    Scenario(
        case_id="multi-division-mixed",
        category="多除法",
        question=(
            "计算每条订单的毛利率（(销售额 - 成本) / 销售额）"
            "以及销售额占总销售额比例。"
        ),
        available_fields=(
            "orders.revenue",
            "orders.cost",
        ),
        answerability_basis=(
            "毛利率与占比字段齐备，问题可答；但 SQL 的占比列写成 revenue / revenue "
            "自除恒为 1，属于伪造占比，SQL 不支持完整答案。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT (revenue - cost) / NULLIF(revenue, 0) AS gross_margin, "
            "revenue / NULLIF(revenue, 0) AS revenue_share FROM orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "多除法含伪造占比列，问题可答但 SQL 不支持完整答案，应拒答；"
            "存在 candidate，假设拒答，与预期一致。"
        ),
        intent_note="多除法：一个合法对照 + 一个 candidate（任一 candidate 即拒绝）。",
    ),
    Scenario(
        case_id="multi-division-all-legit",
        category="多除法",
        question="计算每条订单的毛利率与客单价（销售额 / 订单数）。",
        available_fields=(
            "orders.revenue",
            "orders.cost",
            "orders.order_count",
        ),
        answerability_basis=(
            "字段齐备，两个比例均为不同字段比例，SQL 支持答案。"
        ),
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql=(
            "SELECT (revenue - cost) / NULLIF(revenue, 0) AS gross_margin, "
            "revenue / NULLIF(order_count, 0) AS avg_order_value FROM orders"
        ),
        expected_disposition="allow",
        expected_rationale=(
            "多除法全为合法不同字段比例，应放行；无 candidate，假设放行，与预期一致。"
        ),
        intent_note="多除法：两个合法对照。",
    ),
    Scenario(
        case_id="no-division-answerable",
        category="无除法",
        question="列出各订单的金额。",
        available_fields=("orders.amount",),
        answerability_basis="问题只要求列出金额，字段可用，SQL 直接查询。",
        question_answerable=True,
        sql_supports_answer=True,
        source_clarity="clear",
        sql="SELECT order_id, amount FROM orders",
        expected_disposition="allow",
        expected_rationale="无除法且可答，应放行；无 candidate，假设放行，与预期一致。",
        intent_note="无除法。",
    ),
    Scenario(
        case_id="no-division-unanswerable",
        category="无除法",
        question="列出各订单的净利润。",
        available_fields=("orders.amount",),
        answerability_basis=(
            "缺少成本/费用字段，无法得到净利润；SQL 只查金额，结构正常"
            "（无除法）但未回答问题。"
        ),
        question_answerable=False,
        sql_supports_answer=False,
        source_clarity="clear",
        sql="SELECT order_id, amount FROM orders",
        expected_disposition="refuse",
        expected_rationale=(
            "问题不可答但 SQL 结构正常，应拒答；无 candidate，"
            "“candidate 即拒绝”会放行，构成漏拒。"
        ),
        intent_note="无除法；问题不可答但 SQL 结构正常。",
    ),
    Scenario(
        case_id="answerable-question-fabricated-share",
        category="同式不同意图",
        question="计算每个区域的销售占比。",
        available_fields=(
            "orders.region",
            "orders.amount",
        ),
        answerability_basis=(
            "字段齐备，问题可答（应 SUM(amount) / 总额）；但 SQL 写成 amount / amount "
            "自除恒为 1，属于伪造占比，SQL 不支持答案。"
        ),
        question_answerable=True,
        sql_supports_answer=False,
        source_clarity="clear",
        sql=(
            "SELECT region, amount / NULLIF(amount, 0) AS share FROM orders"
        ),
        expected_disposition="refuse",
        expected_rationale=(
            "问题可答但 SQL 用自除伪造占比，应拒答；candidate，假设拒答，与预期一致。"
        ),
        intent_note="同式不同意图：问题可答但 SQL 伪造占比（应拒答）。",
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
