"""Execution and review agents for the 032 multi-agent state machine."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any, Literal
from unicodedata import normalize
from uuid import uuid4

from pydantic import BaseModel, Field

from enterprise_rag.core.citations import RefusalReason, insufficient

from ..contracts import Role
from ..tool_calling.agent import ROLE_TOOLS
from ..tool_calling.registry import ToolCallRecord, ToolOutcome, ToolRegistry
from .router import Intent

SUPPORT_COVERAGE_THRESHOLD = 0.35
SUPPORT_MIN_MATCHED_BIGRAMS = 2
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")
_ASCII_WORD = re.compile(r"[a-z0-9]+")
_SEGMENT_SPLIT = re.compile(r"[？?。；;！!]|另外|以及|同时|还有")


def _bigrams(text: str) -> set[str]:
    normalized = normalize("NFKC", text).lower()
    grams: set[str] = set()
    for run in _CJK_RUN.findall(normalized):
        grams.update(run[index:index + 2] for index in range(len(run) - 1))
    grams.update(token for token in _ASCII_WORD.findall(normalized) if len(token) >= 2)
    return grams


def question_segments(question: str) -> list[str]:
    """Split a possibly multi-part question into sub-questions for evidence checks."""
    parts = [part.strip() for part in _SEGMENT_SPLIT.split(question) if part.strip()]
    return parts or [question]


def knowledge_support_coverage(question: str, hits: list[Any]) -> tuple[float, int, int]:
    """Return (best coverage, matched bigrams, question bigrams) across hits and sub-questions.

    Character bigrams avoid depending on a specific Chinese segmenter and measure whether
    a retrieved passage actually overlaps the question instead of merely being non-empty.
    Mixed questions are checked per sub-question so a data sub-question does not dilute
    the policy sub-question's coverage.
    """
    best: tuple[float, int, int] = (0.0, 0, 0)
    for segment in question_segments(question):
        query = _bigrams(segment)
        if not query:
            continue
        best_matched = 0
        for hit in hits:
            content = hit.get("content", "") if isinstance(hit, dict) else ""
            if isinstance(content, str):
                best_matched = max(best_matched, len(query & _bigrams(content)))
        coverage = round(best_matched / len(query), 4)
        if coverage > best[0]:
            best = (coverage, best_matched, len(query))
    return best


class EvidenceSupport(BaseModel):
    tool: str
    status: Literal["supported", "unsupported", "failed", "rejected"]
    detail: str


class ReviewDecision(BaseModel):
    answer_status: Literal["answered", "insufficient_evidence"]
    refusal_reason: RefusalReason | None = None
    support: list[EvidenceSupport] = Field(default_factory=list)
    answer: str
    summary: str


class ExecutionAgent:
    """Executes the tools dispatched by the router through the 031 registry."""

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def execute(self, question: str, tools: tuple[str, ...], *, role: Role = "analyst",
                ) -> tuple[list[ToolOutcome], list[ToolCallRecord]]:
        allowed = ROLE_TOOLS[role]
        outcomes: list[ToolOutcome] = []
        audit: list[ToolCallRecord] = []
        for tool in tools:
            arguments = {"query": question} if tool == "knowledge_search" else {"question": question}
            outcome = self.registry.execute(None, tool, arguments, allowed_tools=allowed)
            outcomes.append(outcome)
            audit.append(ToolCallRecord(
                call_id=outcome.call_id, tool_name=outcome.tool_name,
                arguments_summary=outcome.arguments_summary, duration_ms=outcome.duration_ms,
                row_count=outcome.row_count, status=outcome.status, error_code=outcome.error_code,
            ))
        return outcomes, audit


class ReviewAgent:
    """Evidence-support gate reusing the repository refusal contract."""

    def __init__(self, *, min_coverage: float = SUPPORT_COVERAGE_THRESHOLD,
                 min_matched: int = SUPPORT_MIN_MATCHED_BIGRAMS):
        self.min_coverage = min_coverage
        self.min_matched = min_matched

    def review(self, question: str, intent: Intent | None, tools: tuple[str, ...],
               outcomes: list[ToolOutcome], *, route_error: str | None = None) -> ReviewDecision:
        if route_error is not None or intent is None:
            return self._refuse("review_unavailable", [], f"router_error={route_error or 'unknown'}")
        if intent == "out_of_scope":
            return self._refuse("no_candidates", [], "intent=out_of_scope")
        if not outcomes:
            return self._refuse("no_candidates", [], "no_tool_results")
        support = [self._assess(question, outcome) for outcome in outcomes]
        unsupported = [item for item in support if item.status != "supported"]
        if not unsupported:
            return ReviewDecision(
                answer_status="answered", refusal_reason=None, support=support,
                answer=self._answer_text(outcomes),
                summary="supported=" + ",".join(item.tool for item in support),
            )
        if len(unsupported) == len(support):
            reason: RefusalReason = "missing_citations" if any(
                item.status in {"failed", "rejected"} for item in unsupported
            ) else "unsupported_claims"
        else:
            reason = "incomplete_answer"
        return self._refuse(reason, support, "unsupported=" + ",".join(item.tool for item in unsupported))

    def _assess(self, question: str, outcome: ToolOutcome) -> EvidenceSupport:
        if outcome.status != "ok":
            status = "failed" if outcome.status == "failed" else "rejected"
            return EvidenceSupport(tool=outcome.tool_name, status=status,
                                   detail=f"status={outcome.status};error={outcome.error_code or 'none'}")
        if outcome.tool_name == "business_sql":
            return self._assess_sql(outcome)
        if outcome.tool_name == "knowledge_search":
            hits = outcome.data if isinstance(outcome.data, list) else []
            coverage, matched, total = knowledge_support_coverage(question, hits)
            ok = coverage >= self.min_coverage and matched >= self.min_matched
            return EvidenceSupport(
                tool="knowledge_search", status="supported" if ok else "unsupported",
                detail=f"coverage={coverage:.2f};matched={matched}/{total};hits={len(hits)}",
            )
        return EvidenceSupport(tool=outcome.tool_name, status="unsupported", detail="unexpected_tool")

    @staticmethod
    def _assess_sql(outcome: ToolOutcome) -> EvidenceSupport:
        data = outcome.data
        if not isinstance(data, Mapping):
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail="shape=invalid;reason=data_not_mapping",
            )
        if "rows" not in data:
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail="shape=invalid;reason=rows_missing",
            )
        rows = data["rows"]
        if not isinstance(rows, list):
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail="shape=invalid;reason=rows_not_list",
            )
        if any(not isinstance(row, Mapping) for row in rows):
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail="shape=invalid;reason=row_not_mapping",
            )
        if not rows:
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail="shape=empty;reason=no_matching_rows;rows=0",
            )
        non_null_values = sum(
            1 for row in rows for value in row.values() if value is not None
        )
        if non_null_values == 0:
            return EvidenceSupport(
                tool="business_sql", status="unsupported",
                detail=f"shape=no_values;reason=all_null;rows={len(rows)}",
            )
        return EvidenceSupport(
            tool="business_sql", status="supported",
            detail=f"shape=values;rows={len(rows)};non_null_values={non_null_values}",
        )

    @staticmethod
    def _answer_text(outcomes: list[ToolOutcome]) -> str:
        parts = []
        for outcome in outcomes:
            if outcome.tool_name == "business_sql":
                parts.append(f"business_sql 返回 {outcome.row_count} 行结果")
            elif outcome.tool_name == "knowledge_search":
                parts.append(f"knowledge_search 返回 {outcome.row_count} 条依据")
        return "；".join(parts)

    @staticmethod
    def _refuse(reason: RefusalReason, support: list[EvidenceSupport], summary: str) -> ReviewDecision:
        refusal = insufficient(uuid4(), reason)
        return ReviewDecision(answer_status=refusal.answer_status, refusal_reason=reason,
                              support=support, answer=refusal.answer, summary=summary)
