"""Model-driven tool selection over the bounded enterprise tool registry."""

from collections.abc import Callable
import json
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field

from ..agents.planner import PlannerFailure
from ..contracts import Role
from .registry import ToolCallRecord, ToolOutcome, ToolRegistry

Planner = Callable[[list[BaseMessage], list[type[BaseModel]]], AIMessage]

TOOL_SYSTEM = (
    "你是企业只读查询助手。根据问题自主选择工具，可同时选择多个工具；只提交工具调用，不直接回答。"
    "knowledge_search 用于制度、规则、流程、时限、职责等文档型问题；"
    "business_sql 用于订单、销售、客户、产品、库存、工单等结构化业务数据的统计或明细问题。"
    "如果一个问题同时涉及业务数据和制度依据，请同时调用两个工具。"
    "把用户原问题完整传入 business_sql.question；不要改写业务范围或权限。"
    "一次返回完成问题所需的全部工具调用；已经成功的工具不要重复调用。"
)
ROLE_TOOLS = {
    "analyst": frozenset({"knowledge_search", "business_sql"}),
    "viewer": frozenset({"knowledge_search"}),
}


class ToolQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1400)


class ToolQueryResponse(BaseModel):
    question: str
    role: Role
    selected_tools: list[str]
    results: list[ToolOutcome]
    audit: list[ToolCallRecord]
    model_calls: int
    stop_reason: str


def _sample_rows(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        return data["rows"][:3]
    if isinstance(data, list):
        return data[:2]
    return None


class ToolCallingAgent:
    def __init__(self, registry: ToolRegistry, planner: Planner, *, max_rounds: int = 2,
                 max_calls: int = 4):
        if max_rounds < 1 or max_calls < 1:
            raise ValueError("Tool budgets must be positive")
        self.registry = registry
        self.planner = planner
        self.max_rounds = max_rounds
        self.max_calls = max_calls

    def run(self, question: str, *, role: Role = "analyst") -> ToolQueryResponse:
        messages: list[BaseMessage] = [SystemMessage(content=TOOL_SYSTEM), HumanMessage(content=question)]
        results: list[ToolOutcome] = []
        audit: list[ToolCallRecord] = []
        selected: list[str] = []
        model_calls = 0
        stop_reason = "max_rounds"
        allowed = ROLE_TOOLS[role]

        for _ in range(self.max_rounds):
            try:
                proposed = self.planner(messages, self.registry.schemas())
            except PlannerFailure as error:
                stop_reason = error.code
                break
            except Exception:
                stop_reason = "model_error"
                break
            model_calls += 1
            calls = list(proposed.tool_calls or [])
            if not calls:
                stop_reason = "no_tool_calls"
                break
            messages.append(proposed)
            for call in calls:
                if len(audit) >= self.max_calls:
                    stop_reason = "call_budget"
                    break
                name = str(call.get("name") or "unknown")
                identifier = str(call.get("id") or uuid4().hex)
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                outcome = self.registry.execute(identifier, name, args, allowed_tools=allowed)
                results.append(outcome)
                audit.append(ToolCallRecord(
                    call_id=outcome.call_id, tool_name=outcome.tool_name,
                    arguments_summary=outcome.arguments_summary, duration_ms=outcome.duration_ms,
                    row_count=outcome.row_count, status=outcome.status, error_code=outcome.error_code,
                ))
                if outcome.tool_name not in selected:
                    selected.append(outcome.tool_name)
                sample = _sample_rows(outcome.data)
                content = {
                    "status": outcome.status,
                    "error_code": outcome.error_code,
                    "row_count": outcome.row_count,
                }
                if sample is not None:
                    content["sample"] = sample
                messages.append(ToolMessage(content=json.dumps(content, ensure_ascii=False),
                                            name=name, tool_call_id=identifier))
            if stop_reason == "call_budget":
                break
        else:
            stop_reason = "max_rounds"
        if not audit and stop_reason == "max_rounds":
            stop_reason = "no_tool_calls"
        return ToolQueryResponse(question=question, role=role, selected_tools=selected,
                                 results=results, audit=audit, model_calls=model_calls,
                                 stop_reason=stop_reason)
