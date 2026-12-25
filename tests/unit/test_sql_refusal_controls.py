"""Tests for the offline EA-012 SQL refusal-control comparison."""

import ast
from dataclasses import replace
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "audit_sql_refusal_controls.py"

REQUIRED_CATEGORIES = {
    "同式不同意图",
    "字段不足且非自除",
    "合法不同字段比例",
    "来源不清需复核",
    "多除法",
    "无除法",
}

# Independently fixed per-case outcomes for the offline hypothesis
# "any candidate -> refuse, else allow". Kept here so a change in either the
# audit or the scenario table is caught explicitly.
EXPECTED_OUTCOMES = {
    "same-expr-normalize-intent": "false_refusal",
    "same-expr-fabricated-discount": "correct",
    "insufficient-fields-non-self-division": "false_allow",
    "legit-different-field-ratio": "correct",
    "unclear-source-ambiguous-column": "review",
    "unclear-source-self-join": "correct",
    "multi-division-mixed": "correct",
    "multi-division-all-legit": "correct",
    "no-division-answerable": "correct",
    "no-division-unanswerable": "false_allow",
    "answerable-question-fabricated-share": "correct",
}

EXPECTED_REFERENCED_FIELDS = {
    "same-expr-normalize-intent": ("sales_orders.unit_price_cents",),
    "same-expr-fabricated-discount": ("sales_orders.unit_price_cents",),
    "insufficient-fields-non-self-division": (
        "sales_orders.quantity",
        "sales_orders.unit_price_cents",
    ),
    "legit-different-field-ratio": (
        "orders.discount_amount",
        "orders.original_amount",
    ),
    "unclear-source-ambiguous-column": (
        "orders.amount",
        "orders.id",
        "refunds.amount",
        "refunds.order_id",
    ),
    "unclear-source-self-join": (
        "orders.amount",
        "orders.id",
        "orders.parent_order_id",
    ),
    "multi-division-mixed": ("orders.cost", "orders.revenue"),
    "multi-division-all-legit": (
        "orders.cost",
        "orders.order_count",
        "orders.region",
        "orders.revenue",
    ),
    "no-division-answerable": ("orders.amount", "orders.order_id"),
    "no-division-unanswerable": ("orders.amount", "orders.order_id"),
    "answerable-question-fabricated-share": (
        "orders.amount",
        "orders.region",
    ),
}


def load_controls():
    spec = importlib.util.spec_from_file_location("audit_sql_refusal_controls", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


controls = load_controls()


@pytest.fixture(scope="module")
def report():
    return controls.evaluate_all()


def evaluations_by_id(report):
    return {item["case_id"]: item for item in report["scenarios"]}


# --- Scenario coverage -------------------------------------------------------


def test_scenarios_cover_required_categories():
    categories = {scenario.category for scenario in controls.SCENARIOS}
    assert REQUIRED_CATEGORIES <= categories


def test_scenarios_are_unique_and_have_frozen_ground_truth():
    ids = [scenario.case_id for scenario in controls.SCENARIOS]
    assert len(ids) == len(set(ids))
    assert len(controls.SCENARIOS) >= 8
    for scenario in controls.SCENARIOS:
        assert scenario.expected_disposition in controls.DISPOSITIONS
        assert scenario.expected_rationale
        assert scenario.answerability_basis
        assert scenario.available_fields
        assert scenario.question
        assert scenario.sql


def test_scenario_expectations_are_consistent_with_answerability_metadata():
    for scenario in controls.SCENARIOS:
        derived = controls.derive_expected_disposition(
            question_answerable=scenario.question_answerable,
            sql_supports_answer=scenario.sql_supports_answer,
            source_clarity=scenario.source_clarity,
        )
        assert scenario.expected_disposition == derived


def test_field_contract_covers_all_referenced_fields(report):
    assert report["validation_errors"] == []
    for item in report["scenarios"]:
        assert set(item["referenced_fields"]) <= set(item["available_fields"]), (
            item["case_id"]
        )
    observed = {
        item["case_id"]: item["referenced_fields"] for item in report["scenarios"]
    }
    assert observed == EXPECTED_REFERENCED_FIELDS


def test_missing_contract_field_is_rejected():
    base = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "no-division-answerable"
    )
    broken = replace(
        base,
        available_fields=tuple(
            field for field in base.available_fields if field != "orders.order_id"
        ),
    )
    result = controls.evaluate_all(scenarios=(broken,))
    assert any(
        "no-division-answerable" in error
        and "orders.order_id" in error
        and "missing" in error
        for error in result["validation_errors"]
    )
    assert result["conserved"] is False


def test_expected_rationales_and_intent_notes_do_not_embed_hypothesis_results():
    forbidden_terms = (
        "假设",
        "命中",
        "误拒",
        "漏拒",
        "false_refusal",
        "false_allow",
        "candidate 即拒绝",
    )
    for scenario in controls.SCENARIOS:
        text = f"{scenario.expected_rationale}\n{scenario.intent_note}"
        for term in forbidden_terms:
            assert term not in text, f"{scenario.case_id}: {term}"


def test_ambiguous_column_review_explains_parseable_is_not_executable():
    scenario = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "unclear-source-ambiguous-column"
    )
    assert scenario.expected_disposition == "review"
    assert {"orders.amount", "refunds.amount"} <= set(scenario.available_fields)
    assert {"orders.id", "refunds.order_id"} <= set(scenario.available_fields)
    assert "列歧义" in scenario.answerability_basis
    assert "解析" in scenario.answerability_basis
    assert "执行" in scenario.answerability_basis


def test_self_join_uses_complete_parent_child_contract():
    scenario = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "unclear-source-self-join"
    )
    assert scenario.expected_disposition == "allow"
    assert scenario.question_answerable is True
    assert scenario.sql_supports_answer is True
    assert scenario.source_clarity == "clear"
    assert {
        "orders.amount",
        "orders.id",
        "orders.parent_order_id",
    } <= set(scenario.available_fields)
    assert "主键" in scenario.answerability_basis
    assert "父订单" in scenario.answerability_basis


def test_unknown_self_join_is_allowed_by_complete_contract(report):
    item = evaluations_by_id(report)["unclear-source-self-join"]
    assert item["unknown_count"] == 1
    assert item["candidate_count"] == 0
    assert item["expected_disposition"] == "allow"
    assert item["hypothesis_disposition"] == "allow"
    assert item["outcome"] == "correct"


def test_average_price_formula_is_not_mislabeled():
    scenario = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "insufficient-fields-non-self-division"
    )
    assert "SUM(unit_price_cents) / SUM(quantity)" in scenario.sql
    assert "avg_price" not in scenario.sql
    assert "不是平均单价" in scenario.answerability_basis
    assert "SUM(金额)/SUM(数量)" in scenario.answerability_basis


def test_ratio_scenarios_document_numeric_type_zero_denominator_and_grain():
    per_order = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "legit-different-field-ratio"
    )
    assert "CAST(" in per_order.sql
    assert "NUMERIC" in per_order.sql
    assert "NULLIF(" in per_order.sql
    assert "整数除法" in per_order.answerability_basis
    assert "零分母" in per_order.answerability_basis
    assert "一行为一条订单" in per_order.answerability_basis

    grouped = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "multi-division-all-legit"
    )
    assert "GROUP BY region" in grouped.sql
    assert "SUM(" in grouped.sql
    assert "CAST(" in grouped.sql
    assert "NUMERIC" in grouped.sql
    assert "NULLIF(" in grouped.sql
    assert "区域" in grouped.answerability_basis
    assert "逐订单" in grouped.answerability_basis


def test_self_division_is_bounded_and_nonzero_flag_distinguishes_null():
    normalize = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "same-expr-normalize-intent"
    )
    assert "IS NULL" in normalize.sql
    assert "unit_price_cents <> 0" in normalize.sql
    assert "NULL" in normalize.answerability_basis
    assert "非零" in normalize.answerability_basis
    assert "零值" in normalize.answerability_basis

    for case_id in (
        "same-expr-fabricated-discount",
        "multi-division-mixed",
        "answerable-question-fabricated-share",
    ):
        scenario = next(
            scenario for scenario in controls.SCENARIOS if scenario.case_id == case_id
        )
        assert "恒为 1" in scenario.answerability_basis, case_id
        assert "NULL" in scenario.answerability_basis, case_id
        assert "非零" in scenario.answerability_basis, case_id


def test_answerability_and_sql_support_dimensions_are_both_covered():
    scenarios = controls.SCENARIOS
    assert any(
        scenario.question_answerable and not scenario.sql_supports_answer
        for scenario in scenarios
    ), "need a case where the question is answerable but SQL does not support it"
    assert any(
        not scenario.question_answerable
        and not scenario.sql_supports_answer
        and scenario.source_clarity == "clear"
        for scenario in scenarios
    ), "need a case where the question is unanswerable but SQL structure is normal"
    assert all(
        scenario.question_answerable
        for scenario in scenarios
        if scenario.sql_supports_answer
    )


def test_unanswerable_but_structurally_normal_sql_has_no_candidate(report):
    items = evaluations_by_id(report)
    candidates = [
        item
        for item in items.values()
        if not item["question_answerable"] and item["expected_disposition"] == "refuse"
    ]
    assert candidates, "need unanswerable questions in the scenario set"
    structurally_normal = [
        item
        for item in candidates
        if item["source_clarity"] == "clear" and item["candidate_count"] == 0
    ]
    assert structurally_normal
    for item in structurally_normal:
        assert item["hypothesis_disposition"] == "allow"
        assert item["outcome"] == "false_allow"


# --- Ground-truth independence ----------------------------------------------


def test_expectation_is_read_from_scenario_not_from_audit_result():
    base = next(
        scenario
        for scenario in controls.SCENARIOS
        if scenario.case_id == "same-expr-normalize-intent"
    )
    flipped = replace(base, expected_disposition="refuse")
    base_eval = controls.evaluate_scenario(base)
    flipped_eval = controls.evaluate_scenario(flipped)

    assert base_eval.findings == flipped_eval.findings
    assert base_eval.candidate_count == flipped_eval.candidate_count
    assert base_eval.hypothesis_disposition == flipped_eval.hypothesis_disposition
    assert base_eval.outcome == "false_refusal"
    assert flipped_eval.outcome == "correct"


def test_same_expression_with_different_intent_is_separated_by_expectation(report):
    items = evaluations_by_id(report)
    normalize = items["same-expr-normalize-intent"]
    discount = items["same-expr-fabricated-discount"]

    shared_expression = "unit_price_cents / NULLIF(unit_price_cents, 0)"
    assert shared_expression in normalize["sql"]
    assert shared_expression in discount["sql"]
    assert normalize["candidate_count"] == 1
    assert discount["candidate_count"] == 1
    assert normalize["hypothesis_disposition"] == discount["hypothesis_disposition"] == "refuse"
    assert normalize["expected_disposition"] == "allow"
    assert discount["expected_disposition"] == "refuse"
    assert normalize["outcome"] == "false_refusal"
    assert discount["outcome"] == "correct"


def test_derive_expected_disposition_rejects_inconsistent_metadata():
    with pytest.raises(ValueError):
        controls.derive_expected_disposition(
            question_answerable=False,
            sql_supports_answer=True,
            source_clarity="clear",
        )
    with pytest.raises(ValueError):
        controls.derive_expected_disposition(
            question_answerable=True,
            sql_supports_answer=True,
            source_clarity="maybe",
        )


# --- Offline hypothesis and outcome comparison ------------------------------


@pytest.mark.parametrize(
    ("expected", "hypothesis", "outcome"),
    [
        ("allow", "allow", "correct"),
        ("allow", "refuse", "false_refusal"),
        ("refuse", "allow", "false_allow"),
        ("refuse", "refuse", "correct"),
        ("review", "allow", "review"),
        ("review", "refuse", "review"),
    ],
)
def test_classify_outcome(expected, hypothesis, outcome):
    assert controls.classify_outcome(expected, hypothesis) == outcome


def test_classify_outcome_rejects_unknown_values():
    with pytest.raises(ValueError):
        controls.classify_outcome("maybe", "allow")
    with pytest.raises(ValueError):
        controls.classify_outcome("allow", "maybe")


def test_hypothesis_is_any_candidate_refuses_and_unknown_allows(report):
    for item in report["scenarios"]:
        expected_hypothesis = "refuse" if item["candidate_count"] > 0 else "allow"
        assert item["hypothesis_disposition"] == expected_hypothesis
    review_items = [item for item in report["scenarios"] if item["outcome"] == "review"]
    assert review_items
    for item in review_items:
        assert item["unknown_count"] == 1
        assert item["candidate_count"] == 0
        assert item["hypothesis_disposition"] == "allow"


def test_per_case_outcomes_match_fixed_expectations(report):
    observed = {item["case_id"]: item["outcome"] for item in report["scenarios"]}
    assert observed == EXPECTED_OUTCOMES


def test_review_cases_are_listed_separately_not_counted_as_correct(report):
    summary = report["summary"]
    expected_review = sum(
        1 for scenario in controls.SCENARIOS if scenario.expected_disposition == "review"
    )
    assert expected_review > 0
    assert summary["outcome_counts"]["review"] == expected_review
    non_review = (
        summary["outcome_counts"]["correct"]
        + summary["outcome_counts"]["false_refusal"]
        + summary["outcome_counts"]["false_allow"]
    )
    assert non_review == summary["total_scenarios"] - expected_review


def test_counterexamples_are_preserved_not_hidden(report):
    summary = report["summary"]
    assert summary["outcome_counts"]["false_refusal"] >= 1
    assert summary["outcome_counts"]["false_allow"] >= 1
    assert summary["outcome_counts"]["review"] >= 1


def test_multi_division_and_no_division_cases(report):
    items = evaluations_by_id(report)
    mixed = items["multi-division-mixed"]
    all_legit = items["multi-division-all-legit"]
    assert mixed["divisions"] == 2
    assert mixed["candidate_count"] == 1
    assert mixed["control_count"] == 1
    assert mixed["hypothesis_disposition"] == "refuse"
    assert all_legit["divisions"] == 2
    assert all_legit["candidate_count"] == 0
    assert all_legit["hypothesis_disposition"] == "allow"
    assert items["no-division-answerable"]["divisions"] == 0
    assert items["no-division-unanswerable"]["divisions"] == 0


# --- Denominators and conservation ------------------------------------------


def test_question_and_expression_denominators_are_conserved(report):
    summary = report["summary"]
    total = summary["total_scenarios"]
    assert total == len(controls.SCENARIOS)
    assert sum(summary["outcome_counts"].values()) == total
    assert sum(summary["expected_counts"].values()) == total
    assert sum(summary["question_answerable_counts"].values()) == total
    assert sum(summary["sql_supports_answer_counts"].values()) == total
    assert summary["parseable_sql"] + summary["unparseable_sql"] == total
    assert summary["question_conserved"] is True
    assert summary["expression_conserved"] is True
    assert summary["divisions_total"] == sum(summary["classification_counts"].values())
    assert summary["divisions_total"] == sum(
        item["divisions"] for item in report["scenarios"]
    )
    assert report["conserved"] is True
    assert report["validation_errors"] == []


def test_all_scenarios_parse_without_errors(report):
    for item in report["scenarios"]:
        assert item["parseable"] is True, item["case_id"]
        assert item["parse_error"] is None
        assert item["divisions"] == (
            item["candidate_count"]
            + item["control_count"]
            + item["unknown_count"]
        )


def test_duplicate_case_ids_are_reported_as_validation_errors():
    duplicated = controls.evaluate_all(
        scenarios=(controls.SCENARIOS[0], controls.SCENARIOS[0])
    )
    assert duplicated["validation_errors"]
    assert any("duplicate case_id" in message for message in duplicated["validation_errors"])
    assert duplicated["conserved"] is False


# --- Offline / read-only guarantees -----------------------------------------


def test_script_reuses_read_only_audit_and_avoids_db_or_model_clients():
    source = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])

    forbidden = {
        "sqlite3",
        "psycopg",
        "psycopg2",
        "openai",
        "httpx",
        "requests",
        "subprocess",
        "socket",
        "urllib",
    }
    assert imported_roots.isdisjoint(forbidden)

    string_literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    assert not any("data/enterprise_agent" in text for text in string_literals)
    assert not any("evaluation_runs" in text for text in string_literals)
    assert not any("cases.json" in text for text in string_literals)

    called_attrs = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert called_attrs.isdisjoint({"connect", "execute", "executemany", "cursor"})
    assert callable(controls.analyze_sql)
    assert controls.analyze_sql.__module__ == "audit_sql_metric"


# --- CLI --------------------------------------------------------------------


def test_cli_returns_zero_and_reports_conservation(capsys):
    assert controls.main([]) == 0
    output = capsys.readouterr().out
    assert "hypothesis: any_candidate_refuses" in output
    assert "question conservation: OK" in output
    assert "expression conservation: OK" in output
    assert "false_refusal" in output
    assert "false_allow" in output
    assert "review" in output


def test_cli_json_contains_full_report(capsys):
    assert controls.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["conserved"] is True
    assert payload["summary"]["total_scenarios"] == len(controls.SCENARIOS)
    assert len(payload["scenarios"]) == len(controls.SCENARIOS)
