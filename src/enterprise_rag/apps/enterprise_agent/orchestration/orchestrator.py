"""Explicit three-node state machine: route -> execute -> review."""

from __future__ import annotations

import json
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, Field

from enterprise_rag.core.citations import RefusalReason

from ..agents.planner import PlannerFailure
from ..contracts import Role
from ..tool_calling.registry import ToolCallRecord, ToolOutcome, ToolRegistry
from .agents import EvidenceSupport, ExecutionAgent, ReviewAgent, ReviewDecision
from .router import INTENT_TOOLS, ROUTER_SYSTEM, Intent, Router
from .trace import FileTraceStore, TraceRecorder, TraceStep, estimate_tokens


class MultiAgentRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1400)


class MultiAgentResponse(BaseModel):
    question: str
    role: Role
    trace_id: str
    intent: Intent | None
    selected_tools: list[str]
    results: list[ToolOutcome]
    audit: list[ToolCallRecord]
    answer_status: Literal["answered", "insufficient_evidence"]
    refusal_reason: RefusalReason | None = None
    answer: str
    support: list[EvidenceSupport]
    model_calls: int
    tool_calls: int
    stop_reason: str
    elapsed_ms: float
    input_tokens: int | None
    output_tokens: int | None
    token_source: Literal["reported", "estimated", "mixed"]
    trace: list[TraceStep]


class MultiAgentOrchestrator:
    """Routes a question, executes the dispatched tools, and gates on evidence support."""

    NODES = ("route", "execute", "review")

    def __init__(self, registry: ToolRegistry, router: Router, *, reviewer: ReviewAgent | None = None,
                 trace_store: FileTraceStore | None = None):
        self.registry = registry
        self.router = router
        self.executor = ExecutionAgent(registry)
        self.reviewer = reviewer or ReviewAgent()
        self.trace_store = trace_store

    def run(self, question: str, *, role: Role = "analyst") -> MultiAgentResponse:
        started = perf_counter()
        recorder = TraceRecorder(self.trace_store)
        state: dict[str, Any] = {
            "question": question, "role": role, "intent": None, "tools": (),
            "outcomes": [], "audit": [], "review": None, "route_error": None,
            "model_calls": 0,
        }
        node = "route"
        while node != "end":
            if node == "route":
                node = self._route(state, recorder)
            elif node == "execute":
                node = self._execute(state, recorder)
            elif node == "review":
                node = self._review(state, recorder)
            else:
                raise RuntimeError(f"Unknown state-machine node: {node}")
        return self._response(state, recorder, started)

    def _route(self, state: dict[str, Any], recorder: TraceRecorder) -> str:
        question = state["question"]
        with recorder.node("route", f"question=[REDACTED];chars={len(question)}") as trace:
            try:
                decision, usage = self.router.route(question)
            except PlannerFailure as error:
                state["route_error"] = error.code
                trace["output_summary"] = f"intent=error;error={error.code}"
                trace["metadata"]["error_code"] = error.code
                trace["input_tokens"] = estimate_tokens(ROUTER_SYSTEM + question)
                trace["output_tokens"] = 0
                return "review"
            except Exception as error:
                state["route_error"] = "router_failed"
                trace["output_summary"] = f"intent=error;error={type(error).__name__}"
                trace["input_tokens"] = estimate_tokens(ROUTER_SYSTEM + question)
                trace["output_tokens"] = 0
                return "review"
            tools = INTENT_TOOLS[decision.intent]
            state["intent"] = decision.intent
            state["tools"] = tools
            state["model_calls"] += 1
            trace["output_summary"] = f"intent={decision.intent};tools={','.join(tools) or 'none'}"
            trace["metadata"].update({"intent": decision.intent, "tools": list(tools)})
            reported_in = usage.get("input_tokens") if usage else None
            reported_out = usage.get("output_tokens") if usage else None
            if reported_in is not None and reported_out is not None:
                trace["input_tokens"] = reported_in
                trace["output_tokens"] = reported_out
                trace["token_source"] = "reported"
            else:
                trace["input_tokens"] = estimate_tokens(ROUTER_SYSTEM + question)
                trace["output_tokens"] = estimate_tokens(decision.model_dump_json())
                trace["token_source"] = "estimated"
            return "execute" if tools else "review"

    def _execute(self, state: dict[str, Any], recorder: TraceRecorder) -> str:
        question = state["question"]
        tools = state["tools"]
        with recorder.node("execute", f"tools={','.join(tools)};question=[REDACTED];chars={len(question)}") as trace:
            outcomes, audit = self.executor.execute(question, tools, role=state["role"])
            state["outcomes"] = outcomes
            state["audit"] = audit
            attempts = sum(
                int(outcome.data.get("attempts") or 0)
                for outcome in outcomes
                if outcome.tool_name == "business_sql" and isinstance(outcome.data, dict)
            )
            state["model_calls"] += attempts
            trace["output_summary"] = "outcomes=" + ";".join(
                f"{item.tool_name}:{item.status}:rows={item.row_count}" for item in outcomes
            )
            trace["metadata"] = {
                "tool_calls": len(outcomes),
                "sql_attempts": attempts,
                "outcomes": [{
                    "tool": item.tool_name, "status": item.status, "rows": item.row_count,
                    "error_code": item.error_code, "duration_ms": item.duration_ms,
                } for item in outcomes],
            }
            trace["input_tokens"] = estimate_tokens(question) + estimate_tokens(" ".join(tools))
            trace["output_tokens"] = sum(
                estimate_tokens(json.dumps({
                    "tool": item.tool_name, "status": item.status, "rows": item.row_count,
                    "sql": item.data.get("sql") if isinstance(item.data, dict) else None,
                }, ensure_ascii=False))
                for item in outcomes
            )
            trace["token_source"] = "estimated"
        return "review"

    def _review(self, state: dict[str, Any], recorder: TraceRecorder) -> str:
        question = state["question"]
        tools = state["tools"]
        input_summary = (f"intent={state['intent']};tools={','.join(tools) or 'none'};"
                         f"outcomes={len(state['outcomes'])};question=[REDACTED];chars={len(question)}")
        with recorder.node("review", input_summary) as trace:
            decision = self.reviewer.review(
                question, state["intent"], tools, state["outcomes"], route_error=state["route_error"],
            )
            state["review"] = decision
            trace["output_summary"] = (f"answer_status={decision.answer_status};"
                                       f"refusal_reason={decision.refusal_reason or 'none'};{decision.summary}")
            trace["metadata"] = {
                "answer_status": decision.answer_status,
                "refusal_reason": decision.refusal_reason,
                "support": [item.model_dump() for item in decision.support],
            }
            trace["input_tokens"] = estimate_tokens(input_summary)
            trace["output_tokens"] = estimate_tokens(decision.summary + decision.answer)
            trace["token_source"] = "estimated"
        return "end"

    def _response(self, state: dict[str, Any], recorder: TraceRecorder,
                  started: float) -> MultiAgentResponse:
        review: ReviewDecision = state["review"]
        steps = recorder.steps
        sources = {step.token_source for step in steps}
        token_source = "mixed" if len(sources) > 1 else next(iter(sources), "estimated")
        if state["route_error"]:
            stop_reason = state["route_error"]
        elif review.answer_status == "insufficient_evidence":
            stop_reason = "refused"
        else:
            stop_reason = "answered"
        return MultiAgentResponse(
            question=state["question"], role=state["role"], trace_id=recorder.trace_id,
            intent=state["intent"], selected_tools=[item.tool_name for item in state["outcomes"]],
            results=state["outcomes"], audit=state["audit"],
            answer_status=review.answer_status, refusal_reason=review.refusal_reason,
            answer=review.answer, support=review.support,
            model_calls=state["model_calls"], tool_calls=len(state["outcomes"]),
            stop_reason=stop_reason, elapsed_ms=round((perf_counter() - started) * 1000, 2),
            input_tokens=sum(step.input_tokens or 0 for step in steps),
            output_tokens=sum(step.output_tokens or 0 for step in steps),
            token_source=token_source, trace=steps,
        )
