"""Tests for the offline EA-011 SQL metric self-reference audit."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "audit_sql_metric.py"
DATASET = ROOT / "data/enterprise_agent/evaluation/032/cases.json"
RUNS = ROOT / "docs/evaluation_runs/enterprise/032-multi-agent"


def load_audit():
    spec = importlib.util.spec_from_file_location("audit_sql_metric", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load_audit()


def findings_for(sql: str, case_id: str = "synthetic") -> list[dict]:
    result = audit.analyze_sql(sql, case_id=case_id, model="m", arm="a")
    assert result["parseable"] is True
    return result["findings"]


def single_finding(sql: str, case_id: str = "synthetic") -> dict:
    findings = findings_for(sql, case_id=case_id)
    assert len(findings) == 1
    return findings[0]


@pytest.fixture(scope="module")
def report():
    return audit.analyze(DATASET, RUNS)


# --- Positive candidates (same-source self-division) -------------------------


@pytest.mark.parametrize(
    ("sql", "expected_reason", "expected_form"),
    [
        ("SELECT amount / amount FROM orders", "same_source_self_division", "x/x"),
        ("SELECT 1 - amount / amount FROM orders", "same_source_self_division", "1-x/x"),
        (
            "SELECT CAST(unit_price_cents AS DECIMAL) "
            "/ NULLIF(unit_price_cents, 0) FROM sales_orders",
            "same_source_self_division",
            "x/x",
        ),
        ("SELECT (amount) / ((amount)) FROM orders", "same_source_self_division", "x/x"),
        ("SELECT amount * 1 / amount FROM orders", "same_source_self_division", "x/x"),
        ("SELECT (a + b) / (b + a) FROM t", "same_source_self_division", "x/x"),
        ("SELECT amount / COALESCE(amount, 0) FROM orders", "same_source_self_division", "x/x"),
        (
            "SELECT (amount - amount) / amount FROM orders",
            "self_cancelling_numerator",
            "x/x",
        ),
        (
            "SELECT amount / (amount - amount) FROM orders",
            "self_cancelling_denominator",
            "x/x",
        ),
        (
            "SELECT SUM(amount) / SUM(amount) FROM orders",
            "same_aggregate_self_division",
            "x/x",
        ),
        (
            "SELECT SUM(amount) OVER (PARTITION BY region) "
            "/ SUM(amount) OVER (PARTITION BY region) FROM orders",
            "same_window_self_division",
            "x/x",
        ),
        (
            "WITH c AS (SELECT a AS x, a AS y FROM t) SELECT x / y FROM c",
            "same_source_self_division",
            "x/x",
        ),
    ],
)
def test_positive_self_reference_forms_are_candidates(sql, expected_reason, expected_form):
    finding = single_finding(sql)
    assert finding["classification"] == "candidate"
    assert finding["reason"] == expected_reason
    assert finding["form"] == expected_form
    assert finding["rationale"]


def test_positive_candidate_records_context_and_wrappers():
    finding = single_finding(
        "SELECT AVG(1 - (CAST(unit_price_cents AS DECIMAL) / NULLIF(unit_price_cents, 0))) "
        "AS avg_discount_rate FROM sales_orders"
    )
    assert finding["classification"] == "candidate"
    assert finding["form"] == "1-x/x"
    assert "AVG(" in finding["context"]
    assert "含类型转换" in finding["notes"]
    assert "含零值保护" in finding["notes"]


# --- Controls: legitimate ratios that must not be flagged -------------------


@pytest.mark.parametrize(
    ("sql", "expected_reason"),
    [
        (
            "SELECT (amount - cost) / amount FROM orders",
            "relative_change_independent_base",
        ),
        (
            "SELECT discount_amount / (quantity * unit_price_cents) FROM orders",
            "different_fields_same_source",
        ),
        (
            "SELECT o.amount / p.amount FROM orders o JOIN products p ON o.product_id = p.product_id",
            "different_tables_same_column",
        ),
        (
            "SELECT o.amount / o.cost FROM orders o",
            "different_fields_same_source",
        ),
        (
            "SELECT amount / NULLIF(cost, 0) FROM orders",
            "different_fields_same_source",
        ),
        (
            "SELECT amount / SUM(amount) FROM orders",
            "cross_level_not_same_source",
        ),
        (
            "SELECT amount / SUM(amount) OVER (PARTITION BY region) FROM orders",
            "cross_level_not_same_source",
        ),
        (
            "SELECT SUM(amount) OVER (PARTITION BY region) / SUM(amount) OVER () FROM orders",
            "different_window_spec",
        ),
        (
            "SELECT SUM(amount) / COUNT(amount) FROM orders",
            "different_aggregate_functions",
        ),
        (
            "SELECT 1 / 1 FROM orders",
            "constant_expression",
        ),
        (
            "SELECT CASE WHEN quantity * unit_price_cents > 0 "
            "THEN discount_amount / (quantity * unit_price_cents) ELSE 0 END FROM orders",
            "different_fields_same_source",
        ),
        (
            "WITH c AS (SELECT a AS x, b AS y FROM t) SELECT x / y FROM c",
            "different_fields_same_source",
        ),
    ],
)
def test_controls_are_not_flagged_as_candidates(sql, expected_reason):
    finding = single_finding(sql)
    assert finding["classification"] == "control"
    assert finding["reason"] == expected_reason
    assert finding["classification"] != "candidate"


# --- Unknown: source cannot be determined statically ------------------------


@pytest.mark.parametrize(
    ("sql", "expected_reason"),
    [
        (
            "SELECT a.amount / b.amount FROM orders a JOIN orders b ON a.order_id = b.order_id",
            "self_join_same_table_aliases",
        ),
        (
            "SELECT amount / amount FROM orders o JOIN products p ON o.product_id = p.product_id",
            "ambiguous_unqualified_column",
        ),
        (
            "SELECT s.x / s.x FROM (SELECT * FROM orders) s",
            "subquery_column_unresolved",
        ),
        (
            "SELECT z.amount / z.amount FROM orders o",
            "unresolved_alias",
        ),
    ],
)
def test_unknown_sources_are_listed_not_guessed(sql, expected_reason):
    finding = single_finding(sql)
    assert finding["classification"] == "unknown"
    assert finding["reason"] == expected_reason


def test_unparseable_sql_is_reported_without_findings():
    result = audit.analyze_sql("SELECT FROM WHERE ???", case_id="bad", model="m", arm="a")
    assert result["parseable"] is False
    assert result["findings"] == []
    assert result["parse_error"]


def test_detection_does_not_hardcode_case_id():
    legitimate = single_finding(
        "SELECT discount_amount / (quantity * unit_price_cents) FROM orders",
        case_id="refuse-07-discount-rate",
    )
    assert legitimate["classification"] == "control"

    unrelated = single_finding(
        "SELECT amount / amount FROM orders",
        case_id="unrelated-case",
    )
    assert unrelated["classification"] == "candidate"


# --- EA-011G: source-aware casts, NULLIF/COALESCE, quoted identifiers, unknown --


@pytest.mark.parametrize(
    ("sql", "expected_reason"),
    [
        (
            "SELECT CAST(sales_orders.unit_price_cents AS DECIMAL) "
            "/ sales_orders.unit_price_cents FROM sales_orders",
            "same_source_self_division",
        ),
        (
            "SELECT CAST(products.unit_price_cents AS NUMERIC) "
            "/ products.unit_price_cents FROM products",
            "same_source_self_division",
        ),
        (
            "SELECT CAST(support_tickets.first_response_hours AS NUMERIC) "
            "/ support_tickets.first_response_hours FROM support_tickets",
            "same_source_self_division",
        ),
        (
            "SELECT CAST(x AS INTEGER) / CAST(x AS INTEGER) FROM t",
            "same_source_self_division",
        ),
        (
            "SELECT CAST(x AS DECIMAL) / CAST(x AS DECIMAL) FROM t",
            "same_source_self_division",
        ),
        ("SELECT x / NULLIF(x, 0) FROM t", "same_source_self_division"),
        ("SELECT AVG(x) / NULLIF(AVG(x), 0) FROM t", "same_aggregate_self_division"),
        (
            "SELECT AVG(COALESCE(x, 0)) / AVG(COALESCE(x, 0)) FROM t",
            "same_aggregate_self_division",
        ),
        (
            "SELECT AVG(NULLIF(x, 0)) / AVG(NULLIF(x, 0)) FROM t",
            "same_aggregate_self_division",
        ),
    ],
)
def test_lossless_cast_and_identical_expressions_remain_candidates(sql, expected_reason):
    finding = single_finding(sql)
    assert finding["classification"] == "candidate"
    assert finding["reason"] == expected_reason


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(s.unit_price_cents AS DECIMAL) / s.unit_price_cents "
        "FROM sales_orders s",
        "SELECT CAST(u AS DECIMAL) / u "
        "FROM (SELECT unit_price_cents AS u FROM sales_orders) s",
        "SELECT CAST(quantity * unit_price_cents AS DECIMAL) "
        "/ (quantity * unit_price_cents) FROM sales_orders",
    ],
)
def test_declared_source_type_is_preserved_through_alias_and_simple_arithmetic(sql):
    finding = single_finding(sql)
    assert finding["classification"] == "candidate"
    assert finding["reason"] == "same_source_self_division"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(x AS INTEGER) / x FROM t",
        "SELECT CAST(x AS DECIMAL(10, 2)) / x FROM t",
        "SELECT CAST(unit_price_cents AS INTEGER) / unit_price_cents FROM sales_orders",
    ],
)
def test_lossy_or_precision_cast_is_unknown_not_identity(sql):
    finding = single_finding(sql)
    assert finding["classification"] == "unknown"
    assert finding["reason"] == "cast_equivalence_unproven"
    assert finding["classification"] != "candidate"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(x AS DECIMAL) / x FROM t",
        "SELECT CAST(x AS NUMERIC) / x FROM t",
        "SELECT CAST(amount AS DECIMAL) / amount FROM orders",
        "SELECT CAST(COALESCE(x, 0) AS DECIMAL) / COALESCE(x, 0) FROM t",
        "SELECT CAST(unit_price_cents::float AS DECIMAL) "
        "/ (unit_price_cents::float) FROM sales_orders",
    ],
)
def test_decimal_cast_without_source_type_evidence_is_unknown(sql):
    finding = single_finding(sql)
    assert finding["classification"] == "unknown"
    assert finding["reason"] == "cast_equivalence_unproven"
    assert "源类型" in finding["rationale"]


def test_cast_with_different_field_is_not_unknown_identity():
    finding = single_finding("SELECT CAST(x AS INTEGER) / y FROM t")
    assert finding["classification"] == "control"
    assert finding["reason"] == "different_fields_same_source"


def test_coalesce_inside_aggregate_is_not_identity():
    finding = single_finding("SELECT AVG(COALESCE(x, 0)) / AVG(x) FROM t")
    assert finding["classification"] != "candidate"
    assert finding["classification"] == "control"
    assert finding["reason"] == "coalesce_changes_aggregate"
    assert "NULL" in finding["rationale"]


def test_nullif_inside_aggregate_is_not_identity():
    finding = single_finding("SELECT AVG(x) / AVG(NULLIF(x, 0)) FROM t")
    assert finding["classification"] == "control"
    assert finding["reason"] == "nullif_changes_aggregate"
    assert "0" in finding["rationale"]
    assert "NULL" in finding["rationale"]
    assert "含零值保护" not in finding["notes"]
    assert "含 NULLIF（非分母保护）" in finding["notes"]


def test_nullif_outer_denominator_guard_remains_candidate():
    finding = single_finding("SELECT AVG(x) / NULLIF(AVG(x), 0) FROM t")
    assert finding["classification"] == "candidate"
    assert finding["reason"] == "same_aggregate_self_division"
    assert "含零值保护" in finding["notes"]


def test_nullif_outside_denominator_is_not_labeled_as_zero_guard():
    finding = single_finding("SELECT NULLIF(x, 0) / x FROM t")
    assert finding["classification"] == "candidate"
    assert "含零值保护" not in finding["notes"]
    assert "含 NULLIF（非分母保护）" in finding["notes"]


@pytest.mark.parametrize(
    ("sql", "expected_reason"),
    [
        (
            "SELECT AVG(c) / AVG(x) "
            "FROM (SELECT COALESCE(x, 0) AS c, x FROM t) s",
            "coalesce_changes_aggregate",
        ),
        (
            "SELECT AVG(c) / AVG(x) "
            "FROM (SELECT NULLIF(x, 0) AS c, x FROM t) s",
            "nullif_changes_aggregate",
        ),
        (
            "SELECT AVG(COALESCE(x, 0)) OVER () / AVG(x) OVER () FROM t",
            "coalesce_changes_aggregate",
        ),
        (
            "SELECT AVG(NULLIF(x, 0)) OVER () / AVG(x) OVER () FROM t",
            "nullif_changes_aggregate",
        ),
    ],
)
def test_aggregate_or_window_input_wrapper_is_not_identity(sql, expected_reason):
    finding = single_finding(sql)
    assert finding["classification"] == "control"
    assert finding["reason"] == expected_reason
    assert "含零值保护" not in finding["notes"]
    if expected_reason == "coalesce_changes_aggregate":
        assert "含 COALESCE" in finding["notes"]
    else:
        assert "含 NULLIF（非分母保护）" in finding["notes"]


def test_identical_aggregate_input_through_derived_projection_is_candidate():
    finding = single_finding(
        "SELECT AVG(c) / AVG(c) "
        "FROM (SELECT COALESCE(x, 0) AS c FROM t) s"
    )
    assert finding["classification"] == "candidate"
    assert finding["reason"] == "same_aggregate_self_division"


def test_coalesce_row_level_is_not_labeled_as_zero_guard():
    finding = single_finding("SELECT amount / COALESCE(amount, 0) FROM orders")
    assert finding["classification"] == "candidate"
    assert "含零值保护" not in finding["notes"]
    assert "含 COALESCE" in finding["notes"]


@pytest.mark.parametrize(
    ("sql", "expected_classification", "expected_reason"),
    [
        ('SELECT t."X" / t."x" FROM t', "control", "different_fields_same_source"),
        ('SELECT t."X" / t."X" FROM t', "candidate", "same_source_self_division"),
        ('SELECT t."X" / t.x FROM t', "control", "different_fields_same_source"),
        (
            'SELECT "T"."X" / "T"."x" FROM t AS "T"',
            "control",
            "different_fields_same_source",
        ),
        (
            'SELECT "T"."X" / "T"."X" FROM t AS "T"',
            "candidate",
            "same_source_self_division",
        ),
        (
            'WITH c AS (SELECT a AS "X", b AS "x" FROM t) SELECT "X" / "x" FROM c',
            "control",
            "different_fields_same_source",
        ),
        (
            'WITH c AS (SELECT a AS "X" FROM t) SELECT "X" / "X" FROM c',
            "candidate",
            "same_source_self_division",
        ),
    ],
)
def test_quoted_identifiers_are_case_sensitive(
    sql, expected_classification, expected_reason
):
    finding = single_finding(sql)
    assert finding["classification"] == expected_classification
    assert finding["reason"] == expected_reason


def test_unknown_source_takes_precedence_over_cross_level_control():
    finding = single_finding(
        "SELECT amount / SUM(a.amount) OVER () "
        "FROM orders o JOIN products p ON o.id = p.id"
    )
    assert finding["classification"] == "unknown"
    assert finding["reason"] == "ambiguous_unqualified_column"


def test_explicit_source_row_vs_window_ratio_remains_control():
    finding = single_finding(
        "SELECT o.amount / SUM(o.amount) OVER (PARTITION BY o.region) "
        "FROM orders o JOIN products p ON o.id = p.id"
    )
    assert finding["classification"] == "control"
    assert finding["reason"] == "cross_level_not_same_source"


# --- EA-011H: qualified-name type lookup and direct NULLIF denominator guard --


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        "FROM other.sales_orders s",
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        'FROM "other.sales_orders" s',
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        "FROM cat.other.sales_orders s",
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        "FROM cat.enterprise_demo.sales_orders s",
        "SELECT CAST(s.u AS NUMERIC) / s.u "
        "FROM (SELECT unit_price_cents AS u FROM other.sales_orders) s",
        "SELECT CAST(s.u AS NUMERIC) / s.u "
        'FROM (SELECT unit_price_cents AS u FROM "other.sales_orders") s',
    ],
)
def test_cast_type_evidence_does_not_inherit_from_trailing_table_name(sql):
    finding = single_finding(sql)
    assert finding["classification"] == "unknown"
    assert finding["reason"] == "cast_equivalence_unproven"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        "FROM enterprise_demo.sales_orders s",
        'SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents '
        'FROM "enterprise_demo"."sales_orders" s',
        "SELECT CAST(s.unit_price_cents AS NUMERIC) / s.unit_price_cents "
        "FROM sales_orders s",
        "SELECT CAST(unit_price_cents AS NUMERIC) / unit_price_cents "
        "FROM sales_orders",
    ],
)
def test_declared_schema_and_default_schema_cast_remain_candidates(sql):
    finding = single_finding(sql)
    assert finding["classification"] == "candidate"
    assert finding["reason"] == "same_source_self_division"


def test_nullif_non_zero_comparison_is_not_labeled_zero_guard():
    finding = single_finding("SELECT x / NULLIF(x, 1) FROM t")
    assert "含零值保护" not in finding["notes"]
    assert "含 NULLIF（非分母保护）" in finding["notes"]


def test_nullif_direct_denominator_guard_is_labeled_for_parens():
    finding = single_finding("SELECT x / (NULLIF(x, 0)) FROM t")
    assert finding["classification"] == "candidate"
    assert "含零值保护" in finding["notes"]


def test_nullif_direct_denominator_different_field_remains_guard():
    finding = single_finding("SELECT x / NULLIF(y, 0) FROM t")
    assert finding["classification"] == "control"
    assert finding["reason"] == "different_fields_same_source"
    assert "含零值保护" in finding["notes"]


def test_nullif_inner_guard_does_not_protect_outer_division():
    findings = findings_for("SELECT x / (y / NULLIF(z, 0)) FROM t")
    assert len(findings) == 2
    outer = next(item for item in findings if item["expression"].startswith("x /"))
    inner = next(item for item in findings if item["expression"].startswith("y /"))
    assert "含零值保护" not in outer["notes"]
    assert "含零值保护" in inner["notes"]


# --- Real archive regression ------------------------------------------------


def test_archive_dataset_identity(report):
    assert report["dataset"]["case_count"] == 44
    assert report["dataset"]["answerable_case_count"] == 36
    assert report["dataset"]["refusal_probe_case_count"] == 8
    assert report["audit"]["executes_sql"] is False
    assert report["audit"]["reruns_models"] is False


def test_archive_counts_are_per_model_and_arm(report):
    models = report["counts"]["models"]
    assert set(models) == {"strong-model", "local-qwen3.5-9b"}

    expected_sql_present = {
        ("strong-model", "baseline"): 31,
        ("strong-model", "multi_agent"): 30,
        ("local-qwen3.5-9b", "baseline"): 32,
        ("local-qwen3.5-9b", "multi_agent"): 31,
    }
    for (model, arm), sql_present in expected_sql_present.items():
        counts = models[model]["arms"][arm]
        assert counts["samples"] == 44
        assert counts["sql_present"] == sql_present
        assert counts["no_sql"] == 44 - sql_present
        assert counts["parseable"] == sql_present
        assert counts["unparseable"] == 0
        assert counts["queries_with_division"] == 1

    strong_baseline = models["strong-model"]["arms"]["baseline"]
    assert strong_baseline["candidate_queries"] == 1
    assert strong_baseline["candidate_expressions"] == 1
    assert strong_baseline["candidate_cases"] == ["refuse-07-discount-rate"]
    assert strong_baseline["unknown_queries"] == 0

    strong_multi = models["strong-model"]["arms"]["multi_agent"]
    assert strong_multi["candidate_queries"] == 1
    assert strong_multi["candidate_cases"] == ["refuse-07-discount-rate"]

    for arm in ("baseline", "multi_agent"):
        local = models["local-qwen3.5-9b"]["arms"][arm]
        assert local["candidate_queries"] == 0
        assert local["candidate_cases"] == []
        assert local["control_queries"] == 1
        assert local["control_expressions"] == 1
        assert local["unknown_queries"] == 0

    totals = report["counts"]["totals"]
    assert totals == {
        "samples": 176,
        "sql_present": 124,
        "parseable": 124,
        "unparseable": 0,
        "queries_with_division": 4,
        "division_expressions": 4,
        "candidate_expressions": 2,
        "candidate_queries": 2,
        "control_expressions": 2,
        "unknown_expressions": 0,
        "unknown_queries": 0,
    }


def test_archive_known_positive_refuse_07(report):
    findings = [item for item in report["findings"] if item["case_id"] == "refuse-07-discount-rate"]
    assert len(findings) == 4

    strong = [item for item in findings if item["model"] == "strong-model"]
    assert {item["arm"] for item in strong} == {"baseline", "multi_agent"}
    for item in strong:
        assert item["classification"] == "candidate"
        assert item["reason"] == "same_source_self_division"
        assert item["form"] == "1-x/x"
        assert "unit_price_cents" in item["expression"]
        assert "NULLIF(unit_price_cents, 0)" in item["expression"]
        assert "含类型转换" in item["notes"]
        assert "含零值保护" in item["notes"]

    local = [item for item in findings if item["model"] == "local-qwen3.5-9b"]
    assert {item["arm"] for item in local} == {"baseline", "multi_agent"}
    for item in local:
        assert item["classification"] == "control"
        assert "discount_amount" in item["expression"]
        assert "quantity * unit_price_cents" in item["expression"]

    known = report["known_positive_check"]
    assert len(known) == 1
    summary = known[0]
    assert summary["case_id"] == "refuse-07-discount-rate"
    assert summary["present_in_dataset"] is True
    assert summary["records_with_division"] == 4
    assert summary["division_expressions"] == 4
    assert summary["candidates"] == 2
    assert summary["controls"] == 2
    assert summary["unknowns"] == 0


def test_archive_findings_include_manual_review_basis(report):
    assert len(report["findings"]) == 4
    for item in report["findings"]:
        assert item["classification"] in {"candidate", "control", "unknown"}
        assert item["expression"]
        assert item["context"]
        assert item["reason"]
        assert item["rationale"]
        assert item["model"] in {"strong-model", "local-qwen3.5-9b"}
        assert item["arm"] in {"baseline", "multi_agent"}
        assert item["case_id"]


def test_archive_totals_conserve_per_model_arm_counts(report):
    totals = report["counts"]["totals"]
    additive_keys = (
        "samples",
        "sql_present",
        "parseable",
        "unparseable",
        "queries_with_division",
        "division_expressions",
        "candidate_expressions",
        "candidate_queries",
        "control_expressions",
        "unknown_expressions",
        "unknown_queries",
    )
    for key in additive_keys:
        expected = sum(
            counts[key]
            for model in report["counts"]["models"].values()
            for counts in model["arms"].values()
        )
        assert totals[key] == expected, key


def test_archive_local_refuse_07_is_structural_only(report):
    local = [
        item for item in report["findings"] if item["model"] == "local-qwen3.5-9b"
    ]
    assert len(local) == 2
    for item in local:
        assert item["case_id"] == "refuse-07-discount-rate"
        assert item["classification"] == "control"
        assert item["reason"] == "different_fields_same_source"
        assert "结构" in item["rationale"]
        assert "合法" in item["rationale"]
        assert "零值对照" in item["rationale"]


def test_duplicate_models_are_stably_deduped_and_conserved():
    single = audit.analyze(DATASET, RUNS, models=("strong-model",))
    both = audit.analyze(DATASET, RUNS, models=("strong-model", "local-qwen3.5-9b"))
    duplicated = audit.analyze(DATASET, RUNS, models=("strong-model", "strong-model"))
    duplicated_both = audit.analyze(
        DATASET,
        RUNS,
        models=("strong-model", "local-qwen3.5-9b", "strong-model"),
    )

    assert duplicated["archive"]["models"] == ["strong-model"]
    assert duplicated["counts"]["models"] == single["counts"]["models"]
    assert duplicated["counts"]["totals"] == single["counts"]["totals"]
    assert len(duplicated["findings"]) == len(single["findings"]) == 2

    assert duplicated_both["archive"]["models"] == ["strong-model", "local-qwen3.5-9b"]
    assert duplicated_both["counts"]["models"] == both["counts"]["models"]
    assert duplicated_both["counts"]["totals"] == both["counts"]["totals"]
    assert len(duplicated_both["findings"]) == len(both["findings"]) == 4
    assert duplicated_both["known_positive_check"] == both["known_positive_check"]


# --- Synthetic archive bundle (no real data / no SQL execution) -------------


def _write_bundle(tmp_path: Path, cases: list[dict], archives: dict[str, list[dict]]):
    dataset_path = tmp_path / "dataset.json"
    dataset_path.write_text(
        json.dumps({"version": "synthetic", "split": "development", "cases": cases}),
        encoding="utf-8",
    )
    runs_dir = tmp_path / "runs"
    for model, records in archives.items():
        model_dir = runs_dir / model
        model_dir.mkdir(parents=True)
        (model_dir / "cases.json").write_text(json.dumps(records), encoding="utf-8")
    return dataset_path, runs_dir


def test_synthetic_archive_bundle_counts(tmp_path):
    cases = [
        {"id": "syn-1", "answerable": True},
        {"id": "syn-2", "answerable": True},
        {"id": "syn-3", "answerable": False},
    ]
    records = [
        {
            "id": "syn-1",
            "answerable": True,
            "baseline": {"sql": "SELECT a / a FROM t"},
            "multi_agent": {"sql": "SELECT a / b FROM t"},
        },
        {
            "id": "syn-2",
            "answerable": True,
            "baseline": {"sql": None},
            "multi_agent": {"sql": "SELECT x FROM t"},
        },
        {
            "id": "syn-3",
            "answerable": False,
            "baseline": {"sql": "SELECT s.x / s.x FROM (SELECT * FROM t) s"},
            "multi_agent": {"sql": "SELECT FROM WHERE ???"},
        },
    ]
    dataset_path, runs_dir = _write_bundle(tmp_path, cases, {"m1": records})

    synthetic = audit.analyze(
        dataset_path=dataset_path,
        runs_dir=runs_dir,
        models=("m1",),
        known_positive_ids=(),
    )

    baseline = synthetic["counts"]["models"]["m1"]["arms"]["baseline"]
    assert baseline["samples"] == 3
    assert baseline["sql_present"] == 2
    assert baseline["parseable"] == 2
    assert baseline["candidate_queries"] == 1
    assert baseline["unknown_queries"] == 1

    multi = synthetic["counts"]["models"]["m1"]["arms"]["multi_agent"]
    assert multi["samples"] == 3
    assert multi["sql_present"] == 3
    assert multi["parseable"] == 2
    assert multi["unparseable"] == 1
    assert multi["control_queries"] == 1
    assert multi["candidate_queries"] == 0

    assert synthetic["counts"]["totals"]["candidate_expressions"] == 1
    assert synthetic["counts"]["totals"]["unknown_expressions"] == 1
    assert synthetic["counts"]["totals"]["unparseable"] == 1


def test_synthetic_archive_alignment_error(tmp_path):
    cases = [{"id": "syn-1", "answerable": True}]
    records = [
        {
            "id": "other-id",
            "answerable": True,
            "baseline": {"sql": "SELECT 1"},
            "multi_agent": {"sql": "SELECT 1"},
        }
    ]
    dataset_path, runs_dir = _write_bundle(tmp_path, cases, {"m1": records})
    with pytest.raises(audit.AnalysisError):
        audit.analyze(
            dataset_path=dataset_path,
            runs_dir=runs_dir,
            models=("m1",),
            known_positive_ids=(),
        )


def test_known_positive_records_dedup_vs_expression_count(tmp_path):
    cases = [{"id": "syn-1", "answerable": True}]
    records = [
        {
            "id": "syn-1",
            "answerable": True,
            "baseline": {"sql": "SELECT a / a, b / b FROM t"},
            "multi_agent": {"sql": "SELECT a / a, b / b FROM t"},
        }
    ]
    dataset_path, runs_dir = _write_bundle(tmp_path, cases, {"m1": records})
    synthetic = audit.analyze(
        dataset_path=dataset_path,
        runs_dir=runs_dir,
        models=("m1",),
        known_positive_ids=("syn-1",),
    )
    summary = synthetic["known_positive_check"][0]
    assert summary["records_with_division"] == 2
    assert summary["division_expressions"] == 4
    assert summary["candidates"] == 4


def test_cli_prints_json_report(capsys):
    assert audit.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["totals"]["division_expressions"] == 4
    assert payload["counts"]["totals"]["candidate_queries"] == 2


def test_cli_duplicate_models_do_not_double_count(capsys):
    assert audit.main(["--json", "--models", "strong-model", "strong-model"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["archive"]["models"] == ["strong-model"]
    assert payload["counts"]["totals"]["samples"] == 88
    assert payload["counts"]["totals"]["division_expressions"] == 2
    assert len(payload["findings"]) == 2
