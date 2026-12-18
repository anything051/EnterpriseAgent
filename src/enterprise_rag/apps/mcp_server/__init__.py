"""Read-only MCP stdio adapter for the shared RAG service."""

from .server import (
    MCPConfig,
    MCPServer,
    MCPTools,
    ReadOnlyPostgresStore,
    build_tools,
    main,
    serve_stdio,
)

__all__ = [
    "MCPConfig",
    "MCPServer",
    "MCPTools",
    "ReadOnlyPostgresStore",
    "build_tools",
    "main",
    "serve_stdio",
]
