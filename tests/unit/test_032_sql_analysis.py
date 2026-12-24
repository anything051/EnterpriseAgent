"""Offline checks for the 032 SQL deviation analyzer."""

from __future__ import annotations

from collections import Counter
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "analyze_032_sql.py"
DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"


def load_analyzer():
    spec = importlib.util.spec_from_file_location("analyze_032_sql", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analyzer = load_analyzer()


@pytest.fixture(scope="module")
def report():
    return analyzer.analyze(DATASET, RUNS)


def _errors_by_key(report_data):
    return {
        (model, error["arm"], error["case_id"]): error
        for model, model_report in report_data["models"].items()
        for error in model_report["errors"]
    }


def _arm_record(
    *,
    end_to_end_correct,
    refused,
    sql_execution_correct=None,
    evidence_correct=True,
    tool_selection_correct=True,
    actual_rows=None,
    sql=None,
    error_codes=None,
    refusal_reason=None,
    answer_status=None,
    stop_reason=None,
):
    return {
        "end_to_end_correct": end_to_end_correct,
        "refused": refused,
        "sql_execution_correct": sql_execution_correct,
        "evidence_correct": evidence_correct,
        "tool_selection_correct": tool_selection_correct,
        "error_codes": list(error_codes or []),
        "model_calls": 1,
        "duration_ms": 1.0,
        "actual_rows": actual_rows,
        "sql": sql,
        "refusal_reason": refusal_reason,
        "answer_status": answer_status,
        "stop_reason": stop_reason,
    }


def _synthetic_bundle():
    dataset = {
        "version": "synthetic-v1",
        "split": "development",
        "cases": [
            {
                "id": "syn-1",
                "answerable": True,
                "question": "第一题",
                "expected_rows": [{"n": 1}],
                "expected_tools": ["business_sql"],
            },
            {
                "id": "syn-2",
                "answerable": True,
                "question": "第二题",
                "expected_rows": [{"n": 2}],
                "expected_tools": ["business_sql"],
            },
            {
                "id": "syn-3",
                "answerable": False,
                "question": "拒答题",
                "expected_rows": None,
                "expected_tools": [],
                "refusal_category": "out_of_scope",
            },
        ],
    }
    archived = [
        {
            "id": "syn-1",
            "answerable": True,
            "question": "第一题",
            "baseline": _arm_record(
                end_to_end_correct=True,
                refused=False,
                sql_execution_correct=True,
                actual_rows=[{"n": 1}],
                sql="SELECT 1 AS n",
            ),
            "multi_agent": _arm_record(
                end_to_end_correct=True,
                refused=False,
                sql_execution_correct=True,
                actual_rows=[{"n": 1}],
                sql="SELECT 1 AS n",
                answer_status="answered",
            ),
        },
        {
            "id": "syn-2",
            "answerable": True,
            "question": "第二题",
            "baseline": _arm_record(
                end_to_end_correct=False,
                refused=False,
                sql_execution_correct=False,
                evidence_correct=False,
                actual_rows=[{"n": 9}],
                sql="SELECT 9 AS n",
            ),
            "multi_agent": _arm_record(
                end_to_end_correct=False,
                refused=True,
                sql_execution_correct=False,
                evidence_correct=False,
                actual_rows=None,
                sql=None,
                answer_status="insufficient_evidence",
                refusal_reason="missing_citations",
            ),
        },
        {
            "id": "syn-3",
            "answerable": False,
            "question": "拒答题",
            "baseline": _arm_record(
                end_to_end_correct=False,
                refused=False,
                actual_rows=[],
                stop_reason="max_rounds",
            ),
            "multi_agent": _arm_record(
                end_to_end_correct=True,
                refused=True,
                actual_rows=None,
                answer_status="insufficient_evidence",
                refusal_reason="no_candidates",
                stop_reason="refused",
            ),
        },
    ]
    return dataset, archived


def _build_summary(dataset, archived):
    by_id = {record["id"]: record for record in archived}
    systems = {}
    for arm, system_key in analyzer.SUMMARY_SYSTEM_KEYS.items():
        computed = analyzer.compute_arm_summary(dataset["cases"], by_id, arm)
        systems[system_key] = {
            "overall_accuracy": computed["overall"]["rate"],
            "answerable_accuracy": computed["answerable"]["rate"],
            "refusal_probe_accuracy": computed["refusal_probes"]["rate"],
            "false_refusal": computed["false_refusal"]["numerator"],
            "false_refusal_rate": computed["false_refusal"]["rate"],
            "correct_refusal": computed["correct_refusal"]["numerator"],
            "correct_refusal_rate": computed["correct_refusal"]["rate"],
            "refusal_count": computed["refused"]["numerator"],
            "refusal_rate": computed["refused"]["rate"],
            "sql_execution_accuracy": computed["sql_execution"]["rate"],
            "tool_selection_accuracy": computed["tool_selection"]["rate"],
            "knowledge_hit_accuracy": computed["knowledge_hit"]["rate"],
            "refusal_reason_breakdown": computed["refusal_reason_breakdown"],
        }
    return {
        "run_id": "synthetic-run",
        "dataset_version": dataset["version"],
        "dataset_split": dataset["split"],
        "case_count": len(dataset["cases"]),
        "answerable_case_count": sum(1 for case in dataset["cases"] if case["answerable"]),
        "refusal_probe_count": sum(1 for case in dataset["cases"] if not case["answerable"]),
        "systems": systems,
    }


def _write_synthetic_archive(tmp_path, dataset, archived, summary, model="synthetic-model"):
    dataset_path = tmp_path / "dataset.json"
    run_dir = tmp_path / "runs" / model
    run_dir.mkdir(parents=True)
    dataset_path.write_text(json.dumps(dataset, ensure_ascii=False), encoding="utf-8")
    (run_dir / "cases.json").write_text(json.dumps(archived, ensure_ascii=False), encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    return dataset_path, tmp_path / "runs"


def test_alignment_and_summary_reconciliation(report):
    payload = json.loads(DATASET.read_text(encoding="utf-8"))
    expected_case_count = len(payload["cases"])
    expected_answerable = sum(1 for case in payload["cases"] if case["answerable"])
    expected_probes = expected_case_count - expected_answerable

    assert report["dataset"]["case_count"] == expected_case_count
    assert report["dataset"]["answerable_case_count"] == expected_answerable
    assert report["dataset"]["refusal_probe_count"] == expected_probes
    assert set(report["models"]) == set(analyzer.DEFAULT_MODELS)

    for model_report in report["models"].values():
        assert model_report["alignment"]["ok"] is True
        assert model_report["alignment"]["case_count"] == expected_case_count
        assert model_report["reconciliation"]["ok"] is True
        for arm in analyzer.ARMS:
            assert f"{arm}.overall_accuracy" in model_report["reconciliation"]["checked_fields"]

    systems = {
        "strong-baseline": report["models"]["strong-model"]["systems"]["baseline"],
        "strong-multi": report["models"]["strong-model"]["systems"]["multi_agent"],
        "local-baseline": report["models"]["local-qwen3.5-9b"]["systems"]["baseline"],
        "local-multi": report["models"]["local-qwen3.5-9b"]["systems"]["multi_agent"],
    }
    expected = {
        ("strong-baseline", "overall"): (38, 44, 0.8636),
        ("strong-baseline", "answerable"): (36, 36, 1.0),
        ("strong-baseline", "refusal_probes"): (2, 8, 0.25),
        ("strong-baseline", "false_refusal"): (0, 36, 0.0),
        ("strong-baseline", "false_answer"): (6, 8, 0.75),
        ("strong-multi", "overall"): (40, 44, 0.9091),
        ("strong-multi", "answerable"): (33, 36, 0.9167),
        ("strong-multi", "refusal_probes"): (7, 8, 0.875),
        ("strong-multi", "false_refusal"): (0, 36, 0.0),
        ("strong-multi", "false_answer"): (1, 8, 0.125),
        ("local-baseline", "overall"): (33, 44, 0.75),
        ("local-baseline", "answerable"): (30, 36, 0.8333),
        ("local-baseline", "refusal_probes"): (3, 8, 0.375),
        ("local-baseline", "false_refusal"): (0, 36, 0.0),
        ("local-baseline", "false_answer"): (5, 8, 0.625),
        ("local-multi", "overall"): (37, 44, 0.8409),
        ("local-multi", "answerable"): (29, 36, 0.8056),
        ("local-multi", "refusal_probes"): (8, 8, 1.0),
        ("local-multi", "false_refusal"): (0, 36, 0.0),
        ("local-multi", "false_answer"): (0, 8, 0.0),
    }
    for (system_name, metric_name), (numerator, denominator, rate) in expected.items():
        metric = systems[system_name][metric_name]
        assert (metric["numerator"], metric["denominator"], metric["rate"]) == (
            numerator,
            denominator,
            rate,
        )


def test_required_counterexamples_and_controls(report):
    errors = _errors_by_key(report)

    def categories(model, arm, case_id):
        return set(errors[(model, arm, case_id)]["categories"])

    for case_id in (
        "mixed-03-inventory-replenishment",
        "mixed-04-tickets-response",
        "mixed-06-region-visit",
    ):
        error = errors[("strong-model", "multi_agent", case_id)]
        assert "multi_column" in error["categories"]
        assert error["verifiable_facts"]["actual_column_count"] > error["verifiable_facts"][
            "expected_column_count"
        ]

    for arm in analyzer.ARMS:
        for case_id in ("sql-04-revenue-by-region", "sql-05-revenue-by-category"):
            error = errors[("local-qwen3.5-9b", arm, case_id)]
            assert categories("local-qwen3.5-9b", arm, case_id) == {"multi_column"}
            assert "total_quantity" in error["verifiable_facts"]["actual_columns"]
            assert error["verifiable_facts"]["actual_column_count"] == 3

    for arm in analyzer.ARMS:
        error = errors[("local-qwen3.5-9b", arm, "sql-13-on-hand-by-warehouse")]
        assert categories("local-qwen3.5-9b", arm, "sql-13-on-hand-by-warehouse") == {
            "wrong_metric"
        }
        assert "multi_column" not in error["categories"]
        assert error["verifiable_facts"]["rows_match_strict"] is False
        assert error["verifiable_facts"]["same_shape_values_differ"] is True
        assert "wrong_metric" not in error["verifiable_categories"]
        assert error["category_basis"]["wrong_metric"] == "manual_review"

    for arm in analyzer.ARMS:
        error = errors[("local-qwen3.5-9b", arm, "sql-15-response-by-priority")]
        assert {"extra_filter", "wrong_metric"} <= set(error["categories"])
        assert error["category_basis"]["extra_filter"] == "manual_review"
        assert error["category_basis"]["wrong_metric"] == "manual_review"
        assert error["verifiable_facts"]["same_shape_values_differ"] is True
        assert "wrong_metric" not in error["verifiable_categories"]

    baseline_mixed_03 = errors[
        ("local-qwen3.5-9b", "baseline", "mixed-03-inventory-replenishment")
    ]
    assert set(baseline_mixed_03["categories"]) == {
        "extra_filter",
        "insufficient_evidence",
        "join_error",
        "wrong_metric",
    }
    assert baseline_mixed_03["verifiable_facts"]["actual_rows_state"] == "all_null"
    assert baseline_mixed_03["verifiable_facts"]["actual_row_count"] == 1
    assert baseline_mixed_03["verifiable_facts"]["actual_column_count"] == 1
    multi_mixed_03 = errors[
        ("local-qwen3.5-9b", "multi_agent", "mixed-03-inventory-replenishment")
    ]
    assert set(multi_mixed_03["categories"]) == {"join_error", "insufficient_evidence"}
    assert multi_mixed_03["verifiable_facts"]["actual_row_count"] == 0
    assert multi_mixed_03["verifiable_facts"]["actual_rows_state"] == "empty"
    assert multi_mixed_03["verifiable_facts"]["actual_column_count"] is None

    multi_mixed_04 = errors[("local-qwen3.5-9b", "multi_agent", "mixed-04-tickets-response")]
    assert {"extra_filter", "multi_column"} <= set(multi_mixed_04["categories"])

    for arm in analyzer.ARMS:
        error = errors[("local-qwen3.5-9b", arm, "mixed-06-region-visit")]
        assert categories("local-qwen3.5-9b", arm, "mixed-06-region-visit") == {"multi_column"}

    for arm in analyzer.ARMS:
        error = errors[("strong-model", arm, "refuse-07-discount-rate")]
        assert {"unsupported_answer", "wrong_metric"} <= set(error["categories"])
        assert error["verifiable_facts"]["refused"] is False
        assert error["category_basis"]["wrong_metric"] == "manual_review"

    for case_id in (
        "refuse-04-annual-leave",
        "refuse-05-ceo",
        "refuse-06-return-policy",
    ):
        error = errors[("local-qwen3.5-9b", "baseline", case_id)]
        assert "unsupported_answer" in error["categories"]
        assert error["cause_status"] == "manual_reviewed"
        assert error["unknown_aspects"]
        assert ("local-qwen3.5-9b", "multi_agent", case_id) not in errors

    # Correct controls: alias-only changes stay correct, and review-gated
    # refusals are not listed as errors.
    alias_controls = {
        (item["case_id"], item["arm"]): item
        for item in report["models"]["strong-model"]["controls"]["alias_only_correct"]
    }
    assert ("sql-04-revenue-by-region", "baseline") in alias_controls
    alias_control = alias_controls[("sql-04-revenue-by-region", "baseline")]
    assert alias_control["expected_columns"] == ["region", "revenue_cents"]
    assert alias_control["actual_columns"] == ["region", "sales_amount_cents"]
    assert alias_control["rows_match_strict"] is True
    assert alias_control["end_to_end_correct"] is True
    assert ("strong-model", "baseline", "sql-04-revenue-by-region") not in errors

    assert ("local-qwen3.5-9b", "baseline", "mixed-04-tickets-response") not in errors
    assert ("local-qwen3.5-9b", "multi_agent", "refuse-07-discount-rate") not in errors
    assert ("strong-model", "multi_agent", "refuse-08-satisfaction") not in errors

    correct_refusals = {
        (item["case_id"], item["arm"])
        for item in report["models"]["local-qwen3.5-9b"]["controls"]["correct_refusals"]
    }
    assert ("refuse-07-discount-rate", "multi_agent") in correct_refusals
    assert ("refuse-08-satisfaction", "multi_agent") in correct_refusals

    for error in errors.values():
        assert error["categories"]
        assert error["primary_category"] in error["categories"]
        assert set(error["category_basis"]) == set(error["categories"])
        assert error["cause_status"] == "manual_reviewed"
        assert error["manual_binding"] == "matched"


def test_multilabel_does_not_double_count(report):
    for model_report in report["models"].values():
        errors = model_report["errors"]
        counts = model_report["error_counts"]
        assert counts["wrong_case_arm_pairs"] == len(errors)
        assert counts["wrong_unique_case_ids"] == len({error["case_id"] for error in errors})
        assert sum(counts["by_category"].values()) == sum(
            len(error["categories"]) for error in errors
        )
        assert counts["label_total"] == sum(counts["by_category"].values())
        assert counts["label_total"] == sum(len(error["categories"]) for error in errors)
        assert counts["multi_label_case_count"] == sum(
            1 for error in errors if len(error["categories"]) > 1
        )
        assert sum(counts["by_arm"].values()) == len(errors)
        assert sum(counts["by_group"].values()) == len(errors)
        keys = [(error["arm"], error["case_id"]) for error in errors]
        assert len(keys) == len(set(keys))

    local_counts = report["models"]["local-qwen3.5-9b"]["error_counts"]
    assert local_counts["wrong_case_arm_pairs"] == 18
    assert local_counts["multi_label_case_count"] == 5
    assert local_counts["label_total"] == 25
    assert sum(local_counts["by_category"].values()) > local_counts["wrong_case_arm_pairs"]

    strong_counts = report["models"]["strong-model"]["error_counts"]
    assert strong_counts["wrong_case_arm_pairs"] == 10
    assert strong_counts["multi_label_case_count"] == 2
    assert strong_counts["label_total"] == 12

    assert report["totals"]["wrong_case_arm_pairs"] == 28
    assert report["totals"]["multi_label_case_count"] == 7
    assert report["totals"]["label_total"] == 37
    assert sum(report["totals"]["by_category"].values()) == 37


def test_category_totals_recompute_from_final_labels(report):
    totals: Counter[str] = Counter()
    for model, model_report in report["models"].items():
        model_counts: Counter[str] = Counter()
        seen: set[tuple[str, str, str]] = set()
        for error in model_report["errors"]:
            key = (model, error["arm"], error["case_id"])
            assert key not in seen
            seen.add(key)
            for category in error["categories"]:
                model_counts[category] += 1
        assert dict(model_counts) == model_report["error_counts"]["by_category"]
        assert sum(model_counts.values()) == model_report["error_counts"]["label_total"]
        totals.update(model_counts)
    assert dict(totals) == report["totals"]["by_category"]
    assert sum(totals.values()) == report["totals"]["label_total"] == 37


def test_alias_only_variation_is_not_multi_column():
    case = {
        "id": "alias-1",
        "answerable": True,
        "expected_rows": [{"region": "华东", "revenue_cents": 1480000}],
    }
    record = _arm_record(
        end_to_end_correct=True,
        refused=False,
        sql_execution_correct=True,
        actual_rows=[{"region": "华东", "sales_amount_cents": 1480000}],
        sql="SELECT region, SUM(quantity * unit_price_cents) AS sales_amount_cents ...",
    )
    facts = analyzer.verifiable_facts(case, record)
    assert facts["rows_match_strict"] is True
    assert facts["alias_only_variation"] is True
    assert analyzer.program_categories(facts) == []


def test_unknown_fallback_for_unannotated_failure():
    case = {
        "id": "unreviewed-1",
        "answerable": True,
        "question": "未人工判读的题",
        "expected_rows": [{"n": 1}],
    }
    record = _arm_record(
        end_to_end_correct=False,
        refused=False,
        sql_execution_correct=False,
        evidence_correct=False,
        actual_rows=[{"n": 2}],
        sql="SELECT 2 AS n",
    )
    result = analyzer.classify_case("unknown-model", "baseline", case, record)
    assert result["categories"] == ["unknown"]
    assert result["primary_category"] == "unknown"
    assert result["cause_status"] == "unknown"
    assert result["verifiable_categories"] == []
    assert result["verifiable_facts"]["same_shape_values_differ"] is True
    assert result["manual_evidence"] is None
    assert result["manual_rationale"] is None
    assert result["unknown_aspects"]

    opaque_case = {"id": "unreviewed-2", "answerable": True, "expected_rows": None}
    opaque_record = _arm_record(
        end_to_end_correct=False,
        refused=False,
        sql_execution_correct=None,
        evidence_correct=False,
        tool_selection_correct=False,
        actual_rows=None,
        sql=None,
    )
    opaque = analyzer.classify_case("unknown-model", "baseline", opaque_case, opaque_record)
    assert opaque["categories"] == ["unknown"]
    assert opaque["primary_category"] == "unknown"
    assert opaque["cause_status"] == "unknown"


def test_actual_rows_null_empty_and_all_null_are_distinguished(report):
    errors = _errors_by_key(report)
    null_keys = [
        ("strong-model", "baseline", "refuse-01-weather"),
        ("strong-model", "baseline", "refuse-04-annual-leave"),
        ("strong-model", "baseline", "refuse-05-ceo"),
        ("strong-model", "baseline", "refuse-06-return-policy"),
        ("local-qwen3.5-9b", "baseline", "refuse-04-annual-leave"),
        ("local-qwen3.5-9b", "baseline", "refuse-05-ceo"),
        ("local-qwen3.5-9b", "baseline", "refuse-06-return-policy"),
    ]
    for key in null_keys:
        error = errors[key]
        facts = error["verifiable_facts"]
        assert facts["actual_row_count"] is None
        assert facts["actual_rows_state"] == "null"
        assert facts["actual_column_count"] is None
        assert error["actual_rows_preview"] is None
        assert "actual_rows=null" in error["manual_evidence"]
        assert "actual_rows=[]" not in error["manual_evidence"]

    zero_keys = [
        ("strong-model", "baseline", "refuse-03-competitor"),
        ("local-qwen3.5-9b", "multi_agent", "mixed-03-inventory-replenishment"),
    ]
    for key in zero_keys:
        error = errors[key]
        facts = error["verifiable_facts"]
        assert facts["actual_row_count"] == 0
        assert facts["actual_rows_state"] == "empty"
        assert facts["actual_column_count"] is None
        assert error["actual_rows_preview"] == []

    all_null = errors[("local-qwen3.5-9b", "baseline", "mixed-03-inventory-replenishment")]
    facts = all_null["verifiable_facts"]
    assert facts["actual_row_count"] == 1
    assert facts["actual_rows_state"] == "all_null"
    assert facts["actual_rows_all_null"] is True
    assert facts["actual_column_count"] == 1
    assert facts["actual_columns"] == ["available_stock"]
    assert all_null["actual_rows_preview"] == [{"available_stock": None}]


def test_verifiable_facts_do_not_zero_unknown_columns():
    case = {
        "id": "rows-1",
        "answerable": True,
        "expected_rows": [{"n": 1}],
    }

    def facts(actual_rows):
        record = _arm_record(
            end_to_end_correct=False,
            refused=False,
            sql_execution_correct=False,
            actual_rows=actual_rows,
        )
        return analyzer.verifiable_facts(case, record)

    missing = facts(None)
    assert missing["actual_row_count"] is None
    assert missing["actual_rows_state"] == "null"
    assert missing["actual_column_count"] is None

    empty = facts([])
    assert empty["actual_row_count"] == 0
    assert empty["actual_rows_state"] == "empty"
    assert empty["actual_column_count"] is None

    all_null = facts([{"n": None}])
    assert all_null["actual_row_count"] == 1
    assert all_null["actual_rows_state"] == "all_null"
    assert all_null["actual_column_count"] == 1
    assert all_null["same_shape_values_differ"] is False

    values = facts([{"n": 2}])
    assert values["actual_rows_state"] == "values"
    assert values["actual_column_count"] == 1
    assert values["same_shape_values_differ"] is True


def test_manual_annotation_requires_matching_evidence():
    payload = json.loads(DATASET.read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in payload["cases"]}
    archived = json.loads((RUNS / "local-qwen3.5-9b" / "cases.json").read_text(encoding="utf-8"))
    by_id = {record["id"]: record for record in archived}
    case = cases["sql-13-on-hand-by-warehouse"]
    record = copy.deepcopy(by_id[case["id"]]["baseline"])

    matched = analyzer.classify_case("local-qwen3.5-9b", "baseline", case, record)
    assert matched["categories"] == ["wrong_metric"]
    assert matched["cause_status"] == "manual_reviewed"
    assert matched["manual_binding"] == "matched"

    changed_sql = copy.deepcopy(record)
    changed_sql["sql"] = changed_sql["sql"].replace("on_hand - reserved", "on_hand")
    sql_mismatch = analyzer.classify_case("local-qwen3.5-9b", "baseline", case, changed_sql)
    assert sql_mismatch["categories"] == ["unknown"]
    assert sql_mismatch["cause_status"] == "unknown"
    assert sql_mismatch["manual_binding"] == "mismatch"
    assert sql_mismatch["manual_evidence"] is None
    assert sql_mismatch["unknown_aspects"]

    changed_rows = copy.deepcopy(record)
    changed_rows["actual_rows"] = [{"warehouse": "上海仓", "total_quantity": 47}]
    row_mismatch = analyzer.classify_case("local-qwen3.5-9b", "baseline", case, changed_rows)
    assert row_mismatch["categories"] == ["unknown"]
    assert row_mismatch["cause_status"] == "unknown"
    assert row_mismatch["manual_binding"] == "mismatch"

    same_evidence_other_model = analyzer.classify_case("other-model", "baseline", case, record)
    assert same_evidence_other_model["categories"] == ["wrong_metric"]
    assert same_evidence_other_model["manual_binding"] == "matched"


def test_synthetic_small_dataset_validates_without_fixed_totals():
    dataset, archived = _synthetic_bundle()
    summary = _build_summary(dataset, archived)
    result = analyzer.build_report(dataset, {"synthetic-model": (archived, summary)})

    assert result["dataset"]["case_count"] == 3
    assert result["dataset"]["answerable_case_count"] == 2
    assert result["dataset"]["refusal_probe_count"] == 1
    model_report = result["models"]["synthetic-model"]
    assert model_report["alignment"]["ok"] is True
    assert model_report["reconciliation"]["ok"] is True
    assert model_report["systems"]["baseline"]["overall"] == {
        "numerator": 1,
        "denominator": 3,
        "rate": 0.3333,
    }
    assert model_report["systems"]["baseline"]["false_answer"] == {
        "numerator": 1,
        "denominator": 1,
        "rate": 1.0,
    }
    assert model_report["systems"]["multi_agent"]["false_refusal"] == {
        "numerator": 1,
        "denominator": 2,
        "rate": 0.5,
    }


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("dataset_duplicate", "duplicate case ids"),
        ("archive_duplicate", "duplicate archived case ids"),
        ("archive_missing", "missing archived case ids"),
        ("archive_unknown", "unknown archived case ids"),
        ("group_mismatch", "group mismatch"),
        ("missing_arm", "missing arm"),
        ("missing_arm_field", "missing required fields"),
        ("summary_case_count", "does not reconcile"),
        ("summary_group_count", "does not reconcile"),
        ("summary_metric", "does not reconcile"),
        ("dataset_version", "does not reconcile"),
    ],
)
def test_alignment_and_reconciliation_fail_explicitly(mutation, message):
    dataset, archived = _synthetic_bundle()
    summary = _build_summary(dataset, archived)

    if mutation == "dataset_duplicate":
        dataset["cases"].append(copy.deepcopy(dataset["cases"][0]))
    elif mutation == "archive_duplicate":
        archived.append(copy.deepcopy(archived[0]))
    elif mutation == "archive_missing":
        archived.pop()
    elif mutation == "archive_unknown":
        archived[0]["id"] = "syn-unknown"
    elif mutation == "group_mismatch":
        archived[1]["answerable"] = False
    elif mutation == "missing_arm":
        archived[0].pop("multi_agent")
    elif mutation == "missing_arm_field":
        archived[0]["baseline"].pop("duration_ms")
    elif mutation == "summary_case_count":
        summary["case_count"] = 99
    elif mutation == "summary_group_count":
        summary["refusal_probe_count"] = 0
    elif mutation == "summary_metric":
        summary["systems"]["single_agent_baseline"]["overall_accuracy"] = 0.0
    elif mutation == "dataset_version":
        dataset["version"] = "synthetic-v2"

    with pytest.raises(analyzer.AnalysisError, match=message):
        analyzer.build_report(dataset, {"synthetic-model": (archived, summary)})


def test_analyze_reports_archive_problems_from_files(tmp_path):
    dataset, archived = _synthetic_bundle()
    summary = _build_summary(dataset, archived)
    archived[0]["id"] = "syn-unknown"
    dataset_path, runs_dir = _write_synthetic_archive(tmp_path, dataset, archived, summary)

    with pytest.raises(analyzer.AnalysisError, match="unknown archived case ids"):
        analyzer.analyze(dataset_path, runs_dir, ("synthetic-model",))


def test_cli_output_is_deterministic():
    env = dict(os.environ)
    env.setdefault("UV_CACHE_DIR", "/tmp/uv-cache")
    command = [sys.executable, str(SCRIPT), "--compact"]

    first = subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    second = subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout

    report = json.loads(first.stdout)
    assert report["dataset"]["case_count"] == 44
    assert report["totals"]["wrong_case_arm_pairs"] == 28
    assert report["totals"]["multi_label_case_count"] == 7
    assert report["totals"]["label_total"] == 37


def test_cli_has_no_output_file_write(tmp_path):
    dataset, archived = _synthetic_bundle()
    summary = _build_summary(dataset, archived)
    dataset_path, runs_dir = _write_synthetic_archive(
        tmp_path, dataset, archived, summary, model="strong-model"
    )
    tracked = [
        dataset_path,
        runs_dir / "strong-model" / "cases.json",
        runs_dir / "strong-model" / "summary.json",
    ]
    before = {path: path.read_bytes() for path in tracked}
    target = tmp_path / "overwrite-attempt.json"
    env = dict(os.environ)
    env.setdefault("UV_CACHE_DIR", "/tmp/uv-cache")
    base = [
        sys.executable,
        str(SCRIPT),
        "--dataset",
        str(dataset_path),
        "--runs",
        str(runs_dir),
        "--model",
        "strong-model",
    ]

    rejected = subprocess.run(
        [*base, "--output", str(target)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert rejected.returncode == 2
    assert "unrecognized arguments" in rejected.stderr
    assert not target.exists()
    assert {path: path.read_bytes() for path in tracked} == before

    ok = subprocess.run(
        [*base, "--compact"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ok.returncode == 0, ok.stderr
    assert ok.stderr == ""
    assert json.loads(ok.stdout)["models"]["strong-model"]["alignment"]["ok"] is True
    assert {path: path.read_bytes() for path in tracked} == before
