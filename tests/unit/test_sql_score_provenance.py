"""Offline checks for SQL scoring judgement versus recorded provenance in 032 evaluation."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.orchestration.agents import ExecutionAgent
from enterprise_rag.apps.enterprise_agent.orchestration.evaluate import _score_case
from enterprise_rag.apps.enterprise_agent.orchestration.router import INTENT_TOOLS
from enterprise_rag.apps.enterprise_agent.tool_calling.agent import ToolCallingAgent
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import KnowledgeSearchTool
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome, ToolRegistry
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import Text2SQLResult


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
    return ToolOutcome(
        call_id=call_id,
        tool_name=tool,
        status=status,
        error_code=error,
        duration_ms=1.0,
        row_count=len(data.get("rows") or []) if isinstance(data, dict) and status == "ok" else 0,
        arguments_summary="args=[REDACTED]",
        data=data,
    )


def _sql_outcome(sql: str, rows, *, status: str = "ok", attempts: int = 1,
                 error: str | None = None, call_id: str = "call-1") -> ToolOutcome:
    return _outcome(
        "business_sql",
        status=status,
        error=error,
        call_id=call_id,
        data={"sql": sql, "rows": rows, "attempts": attempts},
    )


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


class _EmptyKnowledge:
    def search(self, query: str, k: int):
        return []


class _QueueText2SQL:
    def __init__(self, results: list[Text2SQLResult]):
        self._results = list(results)
        self.calls: list[str] = []

    def query(self, question: str) -> Text2SQLResult:
        self.calls.append(question)
        return self._results[min(len(self.calls) - 1, len(self._results) - 1)]


def _result(sql: str, rows, *, attempts: int = 1, repair_count: int = 0) -> Text2SQLResult:
    return Text2SQLResult(
        status="ok",
        question="q",
        linked_tables=("sales_orders",),
        sql=sql,
        columns=("count",),
        rows=rows,
        row_count=len(rows or []),
        attempts=attempts,
        repair_count=repair_count,
        parameter_summary="tables=enterprise_demo.sales_orders;columns=count;values=[REDACTED]",
    )


def test_first_wrong_then_right_scores_correct_and_records_matching_outcome():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT wrong", [{"count": 2}], call_id="call-a"),
        _sql_outcome("SELECT right", [{"count": 3}], attempts=2, call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 3


def test_first_failed_then_right_scores_correct_and_records_matching_outcome():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT broken", None, status="failed", error="sql_failed", call_id="call-a"),
        _sql_outcome("SELECT right", [{"count": 3}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is True
    assert score["end_to_end_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["error_codes"] == ["sql_failed"]


def test_first_right_then_wrong_keeps_correct_judgement_and_first_provenance():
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


def test_all_wrong_scores_false_and_records_first_outcome():
    case = _case(expected_rows=[{"count": 3}])
    outcomes = [
        _sql_outcome("SELECT wrong-one", [{"count": 1}], call_id="call-a"),
        _sql_outcome("SELECT wrong-two", [{"count": 2}], call_id="call-b"),
    ]

    score = _score(outcomes, case)

    assert score["sql_execution_correct"] is False
    assert score["evidence_correct"] is False
    assert score["end_to_end_correct"] is False
    assert score["sql"] == "SELECT wrong-one"
    assert score["actual_rows"] == [{"count": 1}]


def test_single_outcome_judgement_and_provenance_agree():
    case = _case(expected_rows=[{"count": 3}])
    outcome = _sql_outcome("SELECT right", [{"count": 3}])

    score = _score([outcome], case)

    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]


def test_no_sql_outcome_is_none_without_expected_rows_and_false_with_expected_rows():
    knowledge = _outcome(
        "knowledge_search", data=[{"content": "盘点差异须在 24 小时内登记"}],
    )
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

    expected_sql_case = _case(expected_rows=[{"count": 3}])
    missing = _score([knowledge], expected_sql_case, selected_tools=("business_sql",))
    assert missing["sql_execution_correct"] is False
    assert missing["end_to_end_correct"] is False
    assert missing["sql"] is None
    assert missing["actual_rows"] is None


def test_internal_repair_stays_in_one_outcome():
    registry = ToolRegistry(
        KnowledgeSearchTool(_EmptyKnowledge()),
        _QueueText2SQL([_result("SELECT repaired", [{"count": 3}], attempts=2, repair_count=1)]),
    )

    outcome = registry.execute("call-1", "business_sql", {"question": "q"})

    assert outcome.status == "ok"
    assert outcome.data["attempts"] == 2
    assert outcome.data["repair_count"] == 1
    assert outcome.data["sql"] == "SELECT repaired"
    score = _score([outcome], _case(expected_rows=[{"count": 3}]))
    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT repaired"
    assert score["actual_rows"] == [{"count": 3}]
    assert score["sql_attempts"] == 2


def test_baseline_agent_can_produce_multiple_business_sql_outcomes_and_records_match():
    registry = ToolRegistry(
        KnowledgeSearchTool(_EmptyKnowledge()),
        _QueueText2SQL([
            _result("SELECT wrong", [{"count": 2}]),
            _result("SELECT right", [{"count": 3}]),
        ]),
    )

    def planner(messages, tools):
        return AIMessage(content="", tool_calls=[
            {"id": "call-a", "name": "business_sql", "args": {"question": "q"}},
            {"id": "call-b", "name": "business_sql", "args": {"question": "q"}},
        ])

    response = ToolCallingAgent(registry, planner, max_rounds=1, max_calls=4).run("q")
    business = [item for item in response.results if item.tool_name == "business_sql"]

    assert len(business) == 2
    assert response.selected_tools == ["business_sql"]
    score = _score(response.results, _case(expected_rows=[{"count": 3}]))
    assert score["sql_execution_correct"] is True
    assert score["sql"] == "SELECT right"
    assert score["actual_rows"] == [{"count": 3}]


def test_multi_agent_execution_path_emits_at_most_one_business_sql_outcome():
    for tools in INTENT_TOOLS.values():
        assert len(tools) == len(set(tools))
        assert tools.count("business_sql") <= 1

    class _CountingRegistry:
        def __init__(self):
            self.calls: list[str] = []

        def execute(self, call_id, name, args, *, allowed_tools=None):
            self.calls.append(name)
            return _outcome(
                name,
                data={"sql": "SELECT right", "rows": [{"count": 3}], "attempts": 1},
            )

    registry = _CountingRegistry()
    outcomes, audit = ExecutionAgent(registry).execute(
        "q", ("business_sql", "knowledge_search"), role="analyst",
    )

    assert registry.calls == ["business_sql", "knowledge_search"]
    assert sum(item.tool_name == "business_sql" for item in outcomes) == 1
    assert len(audit) == 2
