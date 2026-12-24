import pytest

from enterprise_rag.apps.enterprise_agent.orchestration.agents import ReviewAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome


def _sql_outcome(data, *, row_count=3):
    return ToolOutcome(
        call_id="sql-call",
        tool_name="business_sql",
        status="ok",
        duration_ms=1.0,
        row_count=row_count,
        arguments_summary="question=[REDACTED]",
        data=data,
    )


def _knowledge_outcome(content="盘点差异须在 24 小时内登记。"):
    return ToolOutcome(
        call_id="knowledge-call",
        tool_name="knowledge_search",
        status="ok",
        duration_ms=1.0,
        row_count=1,
        arguments_summary="query=[REDACTED]",
        data=[{"content": content}],
    )


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"columns": ["count"]},
        {"rows": None},
        {"rows": {"count": 3}},
        {"rows": ["not-a-row"]},
        {"rows": [None]},
        {"rows": [["count", 3]]},
    ],
)
def test_sql_missing_or_malformed_rows_are_not_supported(data):
    decision = ReviewAgent().review(
        "2026年6月已完成订单共有多少笔？",
        "sql",
        ("business_sql",),
        [_sql_outcome(data)],
    )

    assert decision.answer_status == "insufficient_evidence"
    assert decision.refusal_reason == "unsupported_claims"
    assert decision.support[0].status == "unsupported"
    assert "shape=invalid" in decision.support[0].detail


@pytest.mark.parametrize(
    "rows",
    [
        [{"count": None}],
        [{"count": None, "label": None}],
        [{"count": None}, {"count": None}],
        [{}],
    ],
)
def test_sql_all_null_rows_are_not_supported(rows):
    decision = ReviewAgent().review(
        "2026年6月已完成订单共有多少笔？",
        "sql",
        ("business_sql",),
        [_sql_outcome({"rows": rows}, row_count=len(rows))],
    )

    assert decision.answer_status == "insufficient_evidence"
    assert decision.refusal_reason == "unsupported_claims"
    assert decision.support[0].status == "unsupported"
    assert "reason=all_null" in decision.support[0].detail


def test_sql_legal_empty_rows_are_unsupported_but_not_malformed():
    decision = ReviewAgent().review(
        "2026年6月已完成订单共有多少笔？",
        "sql",
        ("business_sql",),
        [_sql_outcome({"rows": []}, row_count=0)],
    )

    assert decision.answer_status == "insufficient_evidence"
    assert decision.refusal_reason == "unsupported_claims"
    assert decision.support[0].status == "unsupported"
    assert "shape=empty" in decision.support[0].detail
    assert "reason=no_matching_rows" in decision.support[0].detail
    assert "shape=invalid" not in decision.support[0].detail


@pytest.mark.parametrize(
    "rows",
    [
        [{"count": 0}],
        [{"flag": False}],
        [{"count": None, "label": "有效值"}],
        [{"count": None}, {"count": 0}],
    ],
)
def test_sql_non_null_values_remain_supported(rows):
    decision = ReviewAgent().review(
        "2026年6月已完成订单共有多少笔？",
        "sql",
        ("business_sql",),
        [_sql_outcome({"rows": rows}, row_count=len(rows))],
    )

    assert decision.answer_status == "answered"
    assert decision.refusal_reason is None
    assert decision.support[0].status == "supported"


@pytest.mark.parametrize(
    "sql_data",
    [
        {"rows": []},
        {"rows": [{"count": None}]},
        {"rows": "not-a-list"},
        {"columns": ["count"]},
    ],
)
def test_mixed_review_marks_sql_gap_incomplete_without_rejecting_knowledge(sql_data):
    question = "2026年6月已完成订单销售额是多少分？另外盘点差异须在多久内登记？"
    decision = ReviewAgent().review(
        question,
        "mixed",
        ("business_sql", "knowledge_search"),
        [_sql_outcome(sql_data), _knowledge_outcome()],
    )

    assert decision.answer_status == "insufficient_evidence"
    assert decision.refusal_reason == "incomplete_answer"
    support = {item.tool: item.status for item in decision.support}
    assert support == {"business_sql": "unsupported", "knowledge_search": "supported"}
