"""Offline regression checks for SQL scoring record provenance in 032 evaluation."""

from __future__ import annotations

from enterprise_rag.apps.enterprise_agent.orchestration.evaluate import _score_case, _summarize_system
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome


def _case(*, expected_rows=None, expected_tools=("business_sql",), answerable=True,
          knowledge_terms=()):
    return {
        "answerable": answerable,
        "expected_tools": list(expected_tools),
        "expected_rows": expected_rows,
        "knowledge_terms": list(knowledge_terms),
    }


def _outcome(tool: str, *, status: str = "ok", data=None, error: str | None = None,
             call_id: str = "call-1") -> ToolOutcome:
    rows = data.get("rows") if isinstance(data, dict) else None
    return ToolOutcome(
        call_id=call_id,
        tool_name=tool,
        status=status,
        error_code=error,
        duration_ms=1.0,
        row_count=len(rows) if status == "ok" and isinstance(rows, list) else 0,
        arguments_summary="args=[REDACTED]",
        data=data,
    )


def _sql_outcome(sql, rows, *, status: str = "ok", attempts: int = 1,
                 error: str | None = None, call_id: str = "call-1",
                 include_sql: bool = True, include_rows: bool = True) -> ToolOutcome:
    data = {"attempts": attempts}
    if include_sql:
        data["sql"] = sql
    if include_rows:
        data["rows"] = rows
    return _outcome("business_sql", status=status, data=data, error=error, call_id=call_id)


def _score(outcomes, case, *, selected_tools=("business_sql",), refused: bool = False):
    return _score_case(
        case,
        selected_tools=list(selected_tools),
        outcomes=list(outcomes),
        refused=refused,
        refusal_reason=None,
        duration_ms=1.0,
        model_calls=1,
        tool_calls=len(outcomes),
    )


def test_first_wrong_then_right_records_matching_outcome():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-a"),
        _sql_outcome("SELECT right", [{"count": 3}], attempts=2, call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["evidence_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 3
    assert score["error_codes"] == []


def test_first_failed_then_right_records_matching_outcome_and_keeps_failure_diagnostics():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome(
            "SELECT broken", None, status="failed", attempts=2, error="sql_failed", call_id="call-a",
        ),
        _sql_outcome("SELECT right", [{"count": 3}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 3
    assert score["error_codes"] == ["sql_failed"]


def test_first_right_then_wrong_keeps_first_matching_outcome():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT right", [{"count": 3}], call_id="call-a"),
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]


def test_all_wrong_keeps_first_business_diagnostics():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT wrong-one", [{"count": 1}], attempts=2, call_id="call-a"),
        _sql_outcome("SELECT wrong-two", [{"count": 2}], attempts=3, call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is False
    assert score["evidence_correct"] is False
    assert score["end_to_end_correct"] is False
    assert score["sql"] == "SELECT wrong-one"
    assert score["actual_rows"] == [{"count": 1}]
    assert score["sql_attempts"] == 5


def test_single_outcome_judgement_and_provenance_agree():
    case = _case(expected_rows=[{"count": 3}])
    outcome = _sql_outcome("SELECT right", [{"count": 3}], attempts=2)

    score = _score([outcome], case)

    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 2


def test_multiple_matching_outcomes_use_the_first_match():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT wrong", [{"count": 1}], call_id="call-a"),
        _sql_outcome("SELECT first-match", [{"total": 3}], attempts=2, call_id="call-b"),
        _sql_outcome("SELECT second-match", [{"count": 3}], attempts=4, call_id="call-c"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT first-match"
    assert score["actual_rows"] == [{"total": 3}]
    assert score["sql_attempts"] == 7


def test_matching_outcome_missing_sql_does_not_stitch_later_fields():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome(None, [{"count": 3}], attempts=1, include_sql=False, call_id="call-a"),
        _sql_outcome("SELECT later", [{"count": 3}], attempts=2, call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["sql"] is None
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 3


def test_empty_expected_rows_uses_first_ok_outcome_without_field_stitching():
    case = _case(expected_rows=[])
    outcomes = [
        _sql_outcome("SELECT empty", None, include_rows=False, call_id="call-a"),
        _sql_outcome("SELECT later", [], attempts=2, call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT empty"
    assert score["actual_rows"] is None
    assert score["sql_attempts"] == 3


def test_failed_outcome_never_matches_even_when_rows_equal_expected():
    case = _case(expected_rows=[{"count": 3}])
    outcome = _sql_outcome(
        "SELECT failed", [{"count": 3}], status="failed", attempts=2, error="sql_failed",
    )

    score = _score([outcome], case)

    assert score["sql_execution_correct"] is False
    assert score["sql"] == "SELECT failed"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 2
    assert score["error_codes"] == ["sql_failed"]


def test_no_match_falls_back_to_first_business_diagnostics():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome(
            "SELECT broken", None, status="failed", attempts=2, error="sql_failed", call_id="call-a",
        ),
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is False
    assert score["sql"] == "SELECT broken"
    assert score["actual_rows"] is None
    assert score["sql_attempts"] == 3
    assert score["error_codes"] == ["sql_failed"]


def test_no_expected_rows_uses_first_business_diagnostics_without_matching():
    case = _case(expected_rows=None)
    outcomes = [
        _sql_outcome(
            "SELECT first", None, status="failed", attempts=2, error="sql_failed", call_id="call-a",
        ),
        _sql_outcome("SELECT later", [{"count": 3}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is None
    assert score["evidence_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT first"
    assert score["actual_rows"] is None
    assert score["sql_attempts"] == 3
    assert score["error_codes"] == ["sql_failed"]


def test_non_dict_business_data_is_skipped_for_matching_and_safe_for_fallback():
    case = _case(expected_rows=[{"count": 3}])
    matched = _score([
        _outcome("business_sql", data="not-a-dict", call_id="call-a"),
        _sql_outcome("SELECT right", [{"count": 3}], call_id="call-b"),
    ], case)

    assert matched["sql_execution_correct"] is True
    assert matched["sql"] == "SELECT right"
    assert matched["actual_rows"] == [{"count": 3}]

    unmatched = _score([
        _outcome("business_sql", data=["not", "a", "dict"], call_id="call-a"),
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-b"),
    ], case)

    assert unmatched["sql_execution_correct"] is False
    assert unmatched["sql"] is None
    assert unmatched["actual_rows"] is None


def test_mixed_tools_record_matching_business_sql_without_altering_other_checks():
    case = _case(
        expected_rows=[{"count": 3}],
        expected_tools=("knowledge_search", "business_sql"),
        knowledge_terms=("24 小时",),
    )
    outcomes = [
        _outcome("knowledge_search", data=[{"content": "盘点差异须在 24 小时内登记"}]),
        _sql_outcome(
            "SELECT broken", None, status="failed", attempts=2, error="sql_failed", call_id="call-b",
        ),
        _sql_outcome("SELECT right", [{"count": 3}], call_id="call-c"),
    ]

    score = _score(outcomes, case, selected_tools=("knowledge_search", "business_sql"))

    assert score["tool_selection_correct"] is True
    assert score["knowledge_hit_correct"] is True
    assert score["sql_execution_correct"] is True
    assert score["evidence_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 3
    assert score["error_codes"] == ["sql_failed"]
    assert score["tool_calls"] == 3


def test_no_business_sql_keeps_empty_diagnostics():
    knowledge = _outcome("knowledge_search", data=[{"content": "盘点差异须在 24 小时内登记"}])
    no_sql_case = _case(
        expected_rows=None,
        expected_tools=("knowledge_search",),
        knowledge_terms=("24 小时",),
    )

    score = _score([knowledge], no_sql_case, selected_tools=("knowledge_search",))

    assert score["sql_execution_correct"] is None
    assert score["knowledge_hit_correct"] is True
    assert score["evidence_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] is None
    assert score["actual_rows"] is None

    missing = _score([knowledge], _case(expected_rows=[{"count": 3}]))
    assert missing["sql_execution_correct"] is False
    assert missing["end_to_end_correct"] is False
    assert missing["sql"] is None
    assert missing["actual_rows"] is None


def test_aggregation_remains_unchanged_for_failed_and_recovered_attempts():
    recovered = _score([
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-a"),
        _sql_outcome("SELECT right", [{"count": 3}], attempts=2, call_id="call-b"),
    ], _case(expected_rows=[{"count": 3}]))
    failed = _score([
        _sql_outcome(
            "SELECT broken", None, status="failed", attempts=2, error="sql_failed", call_id="call-c",
        ),
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-d"),
    ], _case(expected_rows=[{"count": 3}]))

    summary = _summarize_system([
        {"id": "recovered", "answerable": True, **recovered},
        {"id": "failed", "answerable": True, **failed},
    ])

    assert recovered["sql_attempts"] == 3
    assert failed["sql_attempts"] == 3
    assert summary["overall_accuracy"] == 0.5
    assert summary["answerable_accuracy"] == 0.5
    assert summary["sql_execution_accuracy"] == 0.5
    assert summary["tool_calls_total"] == 4
    assert summary["model_calls_total"] == 2
    assert summary["refusal_count"] == 0
