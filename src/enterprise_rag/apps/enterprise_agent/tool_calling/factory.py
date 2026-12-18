"""Composition helper for wiring the tool-calling layer into an enterprise app."""

from .agent import ToolCallingAgent
from .knowledge import KnowledgeBackend, KnowledgeSearchTool
from .model import ModelConfig, ModelSQLGenerator, create_planner
from .registry import ToolRegistry
from .schema import DEFAULT_CATALOG, SchemaLinker
from .sql import SQLExecutor
from .text2sql import Text2SQLService


def build_tool_calling_agent(*, reader_dsn: str, knowledge: KnowledgeBackend,
                             model: ModelConfig, max_rounds: int = 2,
                             max_calls: int = 4, max_rows: int = 100,
                             timeout_ms: int = 2500) -> ToolCallingAgent:
    """Build a bounded registry-backed agent without changing the legacy workflow."""
    text2sql = Text2SQLService(
        DEFAULT_CATALOG, SchemaLinker(DEFAULT_CATALOG), ModelSQLGenerator(model),
        SQLExecutor(reader_dsn, DEFAULT_CATALOG, max_rows=max_rows, timeout_ms=timeout_ms),
    )
    registry = ToolRegistry(KnowledgeSearchTool(knowledge), text2sql)
    return ToolCallingAgent(registry, create_planner(model), max_rounds=max_rounds, max_calls=max_calls)
