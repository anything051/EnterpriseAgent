"""Typed tool registry, execution outcomes, and redacted call logging."""

from dataclasses import dataclass
import logging
from time import perf_counter
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..tools.inventory import ToolFailure
from .knowledge import KnowledgeHit, KnowledgeSearchTool
from .text2sql import Text2SQLService

LOGGER = logging.getLogger(__name__)
TOOL_NAMES = frozenset({"knowledge_search", "business_sql"})


class knowledge_search(BaseModel):
    """Search the approved enterprise knowledge base for policies, rules, and procedures."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=1000)


class business_sql(BaseModel):
    """Answer a structured business-data question through the read-only Text2SQL pipeline."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)


class ToolCallRecord(BaseModel):
    call_id: str
    tool_name: str
    arguments_summary: str
    duration_ms: float
    row_count: int
    status: Literal["ok", "rejected", "failed"]
    error_code: str | None = None


class ToolOutcome(BaseModel):
    call_id: str
    tool_name: str
    status: Literal["ok", "rejected", "failed"]
    error_code: str | None = None
    duration_ms: float
    row_count: int = 0
    arguments_summary: str
    data: Any | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    schema: type[BaseModel]
    redacted_summary: str


class ToolRegistry:
    """A small explicit registry: only the two declared tools can ever execute."""

    def __init__(self, knowledge: KnowledgeSearchTool, text2sql: Text2SQLService, *,
                 log_sink=None):
        self.knowledge = knowledge
        self.text2sql = text2sql
        self._specs = {
            "knowledge_search": ToolSpec("knowledge_search", knowledge_search, "query=[REDACTED]"),
            "business_sql": ToolSpec("business_sql", business_sql, "question=[REDACTED]"),
        }
        self._log_sink = log_sink

    def schemas(self) -> list[type[BaseModel]]:
        return [self._specs[name].schema for name in ("knowledge_search", "business_sql")]

    def names(self) -> frozenset[str]:
        return frozenset(self._specs)

    def _emit(self, record: ToolCallRecord) -> None:
        LOGGER.info(
            "tool_call call_id=%s tool=%s arguments=%s duration_ms=%.2f row_count=%d status=%s error=%s",
            record.call_id, record.tool_name, record.arguments_summary, record.duration_ms,
            record.row_count, record.status, record.error_code or "none",
        )
        if self._log_sink is not None:
            self._log_sink(record)

    def _finish(self, call_id: str, tool_name: str, status: Literal["ok", "rejected", "failed"],
                started: float, *, summary: str, row_count: int = 0, error_code: str | None = None,
                data: Any | None = None) -> ToolOutcome:
        duration_ms = round((perf_counter() - started) * 1000, 2)
        record = ToolCallRecord(call_id=call_id, tool_name=tool_name, arguments_summary=summary,
                                duration_ms=duration_ms, row_count=row_count, status=status,
                                error_code=error_code)
        self._emit(record)
        return ToolOutcome(call_id=call_id, tool_name=tool_name, status=status, error_code=error_code,
                           duration_ms=duration_ms, row_count=row_count, arguments_summary=summary,
                           data=data)

    def execute(self, call_id: str | None, name: str, args: dict[str, Any], *,
                allowed_tools: frozenset[str] | None = None) -> ToolOutcome:
        started = perf_counter()
        identifier = call_id or uuid4().hex
        safe_name = name if name in TOOL_NAMES else "unknown"
        if safe_name == "unknown":
            return self._finish(identifier, safe_name, "rejected", started,
                                summary="args=[REDACTED]", error_code="tool_unavailable")
        if allowed_tools is not None and safe_name not in allowed_tools:
            return self._finish(identifier, safe_name, "rejected", started,
                                summary=self._specs[safe_name].redacted_summary,
                                error_code="permission_denied")
        try:
            params = self._specs[safe_name].schema.model_validate(args)
        except ValidationError:
            return self._finish(identifier, safe_name, "rejected", started,
                                summary=self._specs[safe_name].redacted_summary,
                                error_code="invalid_arguments")

        if safe_name == "knowledge_search":
            summary = f"query=[REDACTED];chars={len(params.query)}"
            try:
                hits: list[KnowledgeHit] = self.knowledge(params.query)
            except ToolFailure as error:
                return self._finish(identifier, safe_name, "failed", started, summary=summary,
                                    error_code=error.code)
            return self._finish(identifier, safe_name, "ok", started, summary=summary,
                                row_count=len(hits), data=[hit.as_dict() for hit in hits])

        try:
            result = self.text2sql.query(params.question)
        except Exception:
            return self._finish(identifier, safe_name, "failed", started,
                                summary="statement=[REDACTED]", error_code="sql_internal_error")
        summary = result.parameter_summary
        data = result.as_dict()
        if result.status == "ok":
            return self._finish(identifier, safe_name, "ok", started, summary=summary,
                                row_count=result.row_count, data=data)
        return self._finish(identifier, safe_name, "failed", started, summary=summary,
                            error_code=result.error_code or "sql_failed", data=data)
