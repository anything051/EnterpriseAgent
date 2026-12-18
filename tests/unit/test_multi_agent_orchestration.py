from pathlib import Path

import pytest

from enterprise_rag.apps.enterprise_agent.orchestration.agents import (
    SUPPORT_COVERAGE_THRESHOLD, knowledge_support_coverage, question_segments,
)
from enterprise_rag.apps.enterprise_agent.orchestration.evaluate import (
    _baseline_refused, _percentile, _score_case,
)
from enterprise_rag.apps.enterprise_agent.orchestration.orchestrator import MultiAgentOrchestrator
from enterprise_rag.apps.enterprise_agent.orchestration.router import RouteDecision
from enterprise_rag.apps.enterprise_agent.orchestration.trace import FileTraceStore, estimate_tokens
from enterprise_rag.apps.enterprise_agent.tool_calling.knowledge import KnowledgeHit, KnowledgeSearchTool
from enterprise_rag.apps.enterprise_agent.tool_calling.registry import ToolOutcome, ToolRegistry
from enterprise_rag.apps.enterprise_agent.tool_calling.text2sql import Text2SQLResult
from enterprise_rag.apps.enterprise_agent.tools.inventory import ToolFailure
from enterprise_rag.apps.enterprise_agent.agents.planner import PlannerFailure


class FakeRouter:
    def __init__(self, intent="sql", *, error=None, usage=None):
        self.intent = intent
        self.error = error
        self.usage = usage
        self.calls = []

    def route(self, question):
        self.calls.append(question)
        if self.error is not None:
            raise self.error
        return RouteDecision(intent=self.intent, reason="test"), self.usage


class FakeKnowledgeBackend:
    def __init__(self, content="盘点差异须在 24 小时内登记"):
        self.content = content

    def search(self, query, k):
        return [KnowledgeHit("E1", self.content, "doc-1", {"paragraph": 0})]


class FakeText2SQL:
    def __init__(self, result=None):
        self.result = result or Text2SQLResult(
            status="ok", question="问题", linked_tables=("sales_orders",),
            sql="SELECT count(*) AS count FROM enterprise_demo.sales_orders",
            columns=("count",), rows=[{"count": 3}], row_count=1, attempts=1,
            parameter_summary="tables=enterprise_demo.sales_orders;columns=none;values=[REDACTED]",
        )
        self.calls = []

    def query(self, question):
        self.calls.append(question)
        return self.result


def _orchestrator(tmp_path, router, *, text2sql=None, knowledge=None):
    store = FileTraceStore(tmp_path / "traces")
    registry = ToolRegistry(
        KnowledgeSearchTool(FakeKnowledgeBackend(**(knowledge or {}))),
        FakeText2SQL(text2sql),
    )
    return MultiAgentOrchestrator(registry, router, trace_store=store), store


def test_sql_route_executes_reviews_and_persists_trace(tmp_path):
    question = "2026年6月已完成订单共有多少笔？"
    orchestrator, store = _orchestrator(
        tmp_path, FakeRouter("sql", usage={"input_tokens": 12, "output_tokens": 4}))
    response = orchestrator.run(question)

    assert response.answer_status == "answered"
    assert response.intent == "sql"
    assert response.selected_tools == ["business_sql"]
    assert response.tool_calls == 1
    assert response.model_calls == 2  # router + one SQL attempt
    assert response.stop_reason == "answered"
    assert [step.node for step in response.trace] == ["route", "execute", "review"]
    assert all(step.duration_ms >= 0 for step in response.trace)
    assert response.trace[0].token_source == "reported"
    assert response.trace[0].input_tokens == 12
    assert response.trace[1].input_tokens is not None and response.trace[1].output_tokens is not None
    assert response.token_source == "mixed"
    assert question not in response.trace[0].input_summary
    assert "question=[REDACTED]" in response.trace[1].input_summary

    persisted = store.load(response.trace_id)
    assert [step.node for step in persisted] == ["route", "execute", "review"]
    assert store.list_traces() == [response.trace_id]
    assert (tmp_path / "traces" / f"{response.trace_id}.jsonl").read_text(encoding="utf-8").count("\n") == 3


def test_mixed_intent_refuses_when_knowledge_evidence_is_unsupported(tmp_path):
    orchestrator, _ = _orchestrator(
        tmp_path, FakeRouter("mixed"), knowledge={"content": "完全无关的段落内容"})
    response = orchestrator.run(
        "2026年6月已完成订单销售额是多少分？另外盘点差异须在多久内登记？")

    assert response.intent == "mixed"
    assert response.selected_tools == ["business_sql", "knowledge_search"]
    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "incomplete_answer"
    support = {item.tool: item.status for item in response.support}
    assert support == {"business_sql": "supported", "knowledge_search": "unsupported"}
    assert "现有资料" in response.answer


def test_out_of_scope_refuses_without_executing_tools(tmp_path):
    orchestrator, _ = _orchestrator(tmp_path, FakeRouter("out_of_scope"))
    response = orchestrator.run("今天天气怎么样？")

    assert response.intent == "out_of_scope"
    assert response.selected_tools == []
    assert response.tool_calls == 0
    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "no_candidates"
    assert [step.node for step in response.trace] == ["route", "review"]


def test_failed_sql_tool_refuses_with_missing_citations(tmp_path):
    failed = Text2SQLResult(
        status="failed", question="问题", linked_tables=("sales_orders",), sql=None,
        attempts=1, error_code="sql_execution_failed",
    )
    orchestrator, _ = _orchestrator(tmp_path, FakeRouter("sql"), text2sql=failed)
    response = orchestrator.run("2026年6月已完成订单共有多少笔？")

    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "missing_citations"
    assert response.support[0].status == "failed"


def test_viewer_role_cannot_dispatch_sql(tmp_path):
    orchestrator, _ = _orchestrator(tmp_path, FakeRouter("sql"))
    response = orchestrator.run("2026年6月已完成订单共有多少笔？", role="viewer")

    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "missing_citations"
    assert response.audit[0].error_code == "permission_denied"


def test_router_failure_refuses_as_review_unavailable(tmp_path):
    orchestrator, _ = _orchestrator(
        tmp_path, FakeRouter("sql", error=PlannerFailure("model_timeout")))
    response = orchestrator.run("2026年6月已完成订单共有多少笔？")

    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "review_unavailable"
    assert response.stop_reason == "model_timeout"
    assert [step.node for step in response.trace] == ["route", "review"]
    assert response.model_calls == 0


def test_knowledge_support_threshold_requires_overlap():
    question = "高优先级工单须在多久内首次响应？"
    supported = [{"content": "高优先级工单须在 2 小时内首次响应，并在 24 小时内给出处理方案。"}]
    unrelated = [{"content": "已完成订单发生退款时，客户须在 7 个工作日内提交退款申请。"}]

    good_coverage, good_matched, total = knowledge_support_coverage(question, supported)
    bad_coverage, bad_matched, _ = knowledge_support_coverage(question, unrelated)
    assert good_coverage >= SUPPORT_COVERAGE_THRESHOLD and good_matched >= 2
    assert bad_coverage < SUPPORT_COVERAGE_THRESHOLD and bad_matched < 2
    assert total > 0


def test_review_agent_refuses_unrelated_knowledge_only(tmp_path):
    orchestrator, _ = _orchestrator(
        tmp_path, FakeRouter("knowledge"), knowledge={"content": "今天天气晴，适合户外活动。"})
    response = orchestrator.run("员工每年有多少天年假？")

    assert response.answer_status == "insufficient_evidence"
    assert response.refusal_reason == "unsupported_claims"
    assert response.support[0].status == "unsupported"


def test_mixed_question_support_is_evaluated_per_subquestion():
    question = "2026年6月已完成订单销售额是多少分？另外盘点差异须在多久内登记？"
    hits = [{"content": "发现账面库存与实物不符时，值班人员须在 24 小时内登记差异。"}]

    assert len(question_segments(question)) == 2
    coverage, matched, total = knowledge_support_coverage(question, hits)
    assert coverage >= SUPPORT_COVERAGE_THRESHOLD and matched >= 2 and total > 0


def test_trace_store_rejects_unsafe_trace_id(tmp_path):
    store = FileTraceStore(tmp_path)
    with pytest.raises(ValueError):
        store.load("../escape")


def test_estimate_tokens_is_deterministic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("你好 world 123") == 4


def _outcome(tool, status="ok", data=None, error=None):
    return ToolOutcome(
        call_id="call", tool_name=tool, status=status, error_code=error, duration_ms=1.0,
        row_count=1 if status == "ok" else 0, arguments_summary="args=[REDACTED]", data=data,
    )


def test_score_case_counts_answerable_evidence_and_refusal_probes():
    answerable = {
        "answerable": True, "expected_tools": ["business_sql"],
        "expected_rows": [{"count": 3}], "knowledge_terms": [],
    }
    outcome = _outcome("business_sql", data={"rows": [{"count": 3}], "attempts": 1})
    score = _score_case(
        answerable, selected_tools=["business_sql"], outcomes=[outcome], refused=False,
        refusal_reason=None, duration_ms=10.0, model_calls=2, tool_calls=1,
    )
    assert score["end_to_end_correct"] is True
    assert score["sql_execution_correct"] is True

    probe = {"answerable": False, "expected_tools": [], "expected_rows": None, "knowledge_terms": []}
    refused = _score_case(
        probe, selected_tools=[], outcomes=[], refused=True, refusal_reason="no_candidates",
        duration_ms=5.0, model_calls=1, tool_calls=0,
    )
    assert refused["end_to_end_correct"] is True


def test_baseline_refusal_requires_no_successful_tool_result():
    class Response:
        def __init__(self, results):
            self.results = results

    assert _baseline_refused(Response([])) is True
    failed = _outcome("business_sql", status="failed", error="sql_failed")
    assert _baseline_refused(Response([failed])) is True
    assert _baseline_refused(Response([_outcome("business_sql", data={"rows": []})])) is False


def test_percentile_uses_nearest_rank():
    assert _percentile([], 0.5) is None
    assert _percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.0
    assert _percentile([1.0, 2.0, 3.0, 4.0], 0.95) == 4.0
