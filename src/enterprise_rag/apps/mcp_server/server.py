"""Read-only MCP tools over stdio for knowledge search, evidence, and refusal status."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
import json
import logging
import sys
from time import perf_counter
from typing import Any, BinaryIO, Literal
from uuid import UUID, uuid4

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from enterprise_rag.adapters.models import create_models
from enterprise_rag.adapters.postgres import PostgresStore
from enterprise_rag.adapters.reranker import OnnxReranker
from enterprise_rag.config import SLUG_RE, Settings
from enterprise_rag.core.citations import Answer, Candidate, verified_candidates
from enterprise_rag.core.documents import DocumentNotFound, Scope, SourceView
from enterprise_rag.core.embeddings import EmbeddingError, IndexProfileConflict
from enterprise_rag.core.generation import GenerationError
from enterprise_rag.core.retrieval import RetrievalError
from enterprise_rag.core.service import RAGService

logger = logging.getLogger(__name__)

SERVER_NAME = "enterprise-rag-mcp"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

SEARCH_DESCRIPTION = (
    "Search the configured knowledge base and return exact evidence spans with document, "
    "version, and source-unit locators plus the retrieval trace. Read-only."
)
READ_DESCRIPTION = (
    "Read an original source unit by document, version, and unit IDs. Optionally return a "
    "validated character span using start and end offsets from a search result. Read-only."
)
ASK_DESCRIPTION = (
    "Answer a question from the configured knowledge base with grounded citations. The result "
    "always includes answer_status and refusal_reason so callers can distinguish answers from refusals."
)

MODEL_ERROR_MESSAGES = {
    "embedding_unavailable": "The embedding provider is unavailable.",
    "embedding_timeout": "The embedding request timed out.",
    "embedding_revision_mismatch": "The configured embedding model revision does not match the provider.",
    "invalid_embedding": "The embedding response did not match the configured vector shape or values.",
    "chat_unavailable": "The chat provider is unavailable.",
    "chat_timeout": "The chat request timed out.",
    "invalid_generation": "The chat response did not match the expected structure.",
}


class MCPConfigurationError(ValueError):
    """Safe configuration error suitable for startup logging."""


class MCPConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_MCP_", env_file=".env", extra="ignore",
                                      hide_input_in_errors=True)

    collection_id: str = Field(pattern=SLUG_RE)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class SearchKnowledgeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=10, strict=True)


class ReadEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    version_id: UUID
    unit_id: UUID
    start: int | None = Field(default=None, ge=0, strict=True)
    end: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def validate_span(self):
        if (self.start is None) != (self.end is None):
            raise ValueError("Provide both start and end, or neither.")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("end must be greater than start.")
        return self


class AskQuestionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=10, strict=True)


TOOL_META: tuple[tuple[str, str, type[BaseModel], bool], ...] = (
    ("search_knowledge", SEARCH_DESCRIPTION, SearchKnowledgeInput, True),
    ("read_evidence", READ_DESCRIPTION, ReadEvidenceInput, True),
    ("ask_question", ASK_DESCRIPTION, AskQuestionInput, False),
)


class InvalidToolArguments(Exception):
    """Schema or dispatch validation failed before tool execution."""

    def __init__(self, errors: list[dict[str, str]]):
        super().__init__("Invalid tool arguments.")
        self.errors = errors


class ToolExecutionError(Exception):
    """A safe, user-visible execution error."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ReadOnlyPostgresStore(PostgresStore):
    """Postgres store whose sessions reject writes at the database layer."""

    @contextmanager
    def _connect(self, *, vectors: bool = False):
        with psycopg.connect(
            self._dsn,
            row_factory=dict_row,
            connect_timeout=5,
            options="-c default_transaction_read_only=on",
        ) as conn:
            if vectors:
                register_vector(conn)
            yield conn


class MCPTools:
    """Validate and execute the three read-only MCP tools."""

    def __init__(self, service: RAGService, scope: Scope):
        self.service = service
        self.scope = scope
        self._tools = {
            name: {
                "description": description,
                "model": model,
                "idempotent": idempotent,
            }
            for name, description, model, idempotent in TOOL_META
        }

    def definitions(self) -> list[dict[str, Any]]:
        definitions = []
        for name, description, model, idempotent in TOOL_META:
            definitions.append({
                "name": name,
                "description": description,
                "inputSchema": model.model_json_schema(),
                "annotations": {
                    "readOnlyHint": True,
                    "destructiveHint": False,
                    "idempotentHint": idempotent,
                    "openWorldHint": False,
                },
            })
        return definitions

    def call(self, name: str, arguments: Mapping[str, Any], request_id: str) -> dict[str, Any]:
        started = perf_counter()
        tool_name = name if isinstance(name, str) and name in self._tools else "<unknown>"
        logger.info("mcp_tool_call_start request_id=%s tool=%s", request_id, tool_name)
        try:
            if not isinstance(name, str) or name not in self._tools:
                raise InvalidToolArguments([
                    {"location": "name", "type": "unknown_tool", "message": "Unknown tool."},
                ])
            if not isinstance(arguments, Mapping):
                raise InvalidToolArguments([
                    {"location": "arguments", "type": "invalid_type", "message": "Arguments must be an object."},
                ])
            spec = self._tools[name]
            model = spec["model"]
            try:
                params = model.model_validate(dict(arguments))
            except ValidationError as error:
                raise InvalidToolArguments(_safe_validation_errors(error)) from error

            if name == "search_knowledge":
                payload, fields = self._search(params)
            elif name == "read_evidence":
                payload, fields = self._read(params)
            else:
                payload, fields = self._ask(params, request_id)
        except InvalidToolArguments:
            logger.warning(
                "mcp_tool_call_end request_id=%s tool=%s status=invalid_params elapsed_ms=%.1f",
                request_id, tool_name, (perf_counter() - started) * 1000,
            )
            raise
        except Exception as error:
            code, message = _map_execution_error(error)
            logger.warning(
                "mcp_tool_call_end request_id=%s tool=%s status=error error_code=%s elapsed_ms=%.1f error_type=%s",
                request_id, tool_name, code, (perf_counter() - started) * 1000, type(error).__name__,
            )
            return _tool_error(code, message)

        logger.info(
            "mcp_tool_call_end request_id=%s tool=%s status=ok elapsed_ms=%.1f result_count=%s "
            "strategy=%s has_span=%s answer_status=%s refusal_reason=%s",
            request_id,
            tool_name,
            (perf_counter() - started) * 1000,
            fields.get("result_count", "-"),
            fields.get("strategy", "-"),
            fields.get("has_span", "-"),
            fields.get("answer_status", "-"),
            fields.get("refusal_reason", "-"),
        )
        return _tool_success(payload)

    def _search(self, params: SearchKnowledgeInput) -> tuple[dict[str, Any], dict[str, Any]]:
        result = self.service.retriever.retrieve(self.scope, params.query, params.k)
        candidates = list(verified_candidates(result.candidates, self.scope.id).values())
        payload = {
            "scope": self.scope.id,
            "count": len(candidates),
            "results": [_candidate_payload(item) for item in candidates],
            "retrieval": result.trace.model_dump(mode="json"),
        }
        return payload, {"result_count": len(candidates), "strategy": result.trace.strategy}

    def _read(self, params: ReadEvidenceInput) -> tuple[dict[str, Any], dict[str, Any]]:
        source = self.service.store.source(
            self.scope, params.document_id, params.version_id, params.unit_id,
        )
        excerpt = None
        if params.start is not None and params.end is not None:
            if params.end > len(source.source_text) or params.start >= params.end:
                raise ToolExecutionError("invalid_span", "The requested span is outside the source unit.")
            excerpt = {
                "start": params.start,
                "end": params.end,
                "text": source.source_text[params.start:params.end],
            }
        payload = source.model_dump(mode="json")
        payload["excerpt"] = excerpt
        return payload, {"has_span": excerpt is not None}

    def _ask(self, params: AskQuestionInput, request_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        answer: Answer = self.service.ask(self.scope, params.question, params.k, request_id)
        payload = answer.model_dump(mode="json")
        payload["request_id"] = request_id
        return payload, {
            "answer_status": answer.answer_status,
            "refusal_reason": answer.refusal_reason or "none",
        }


def _candidate_payload(item: Candidate) -> dict[str, Any]:
    locator = item.locator
    return {
        "evidence_id": item.evidence_id,
        "content": item.content,
        "document_id": str(item.source_id),
        "locator": {
            "version_id": str(locator.version_id),
            "parser_profile_id": locator.parser_profile_id,
            "unit_id": str(locator.unit_id),
            "page": locator.page,
            "page_label": locator.page_label,
            "heading_path": locator.heading_path,
            "start_line": locator.start_line,
            "end_line": locator.end_line,
            "paragraph_id": locator.paragraph_id,
            "start": locator.start,
            "end": locator.end,
            "chunk_id": str(locator.chunk_id),
        },
    }


def _safe_validation_errors(error: ValidationError) -> list[dict[str, str]]:
    return [
        {
            "location": ".".join(str(part) for part in item.get("loc", ())) or "arguments",
            "type": str(item.get("type", "invalid")),
            "message": str(item.get("msg", "Invalid value.")),
        }
        for item in error.errors()
    ]


def _map_execution_error(error: Exception) -> tuple[str, str]:
    if isinstance(error, ToolExecutionError):
        return error.code, error.message
    if isinstance(error, DocumentNotFound):
        return "not_found", "The requested evidence was not found."
    if isinstance(error, EmbeddingError):
        code = error.code if error.code in MODEL_ERROR_MESSAGES else "embedding_unavailable"
        return code, MODEL_ERROR_MESSAGES[code]
    if isinstance(error, GenerationError):
        code = error.code if error.code in MODEL_ERROR_MESSAGES else "chat_unavailable"
        return code, MODEL_ERROR_MESSAGES[code]
    if isinstance(error, RetrievalError):
        return error.code, "Knowledge retrieval could not be completed."
    if isinstance(error, IndexProfileConflict):
        return "index_profile_conflict", "The collection uses another index profile."
    if isinstance(error, psycopg.Error):
        return "database_unavailable", "The knowledge base is unavailable."
    return "internal_error", "The tool call could not be completed."


def _tool_success(payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": False,
    }


def _tool_error(code: str, message: str) -> dict[str, Any]:
    payload = {"error": {"code": code, "message": message}}
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": True,
    }


class JsonRpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _rpc_error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


class MCPServer:
    """Minimal MCP JSON-RPC server exposing only the read-only RAG tools."""

    def __init__(self, tools: MCPTools):
        self.tools = tools
        self._initialized = False

    def handle_message(self, message: Mapping[str, Any]) -> dict[str, Any] | None:
        request_id = message.get("id")
        has_id = "id" in message
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _rpc_error(request_id if has_id else None, -32600, "Invalid Request.")

        method = message["method"]
        params = message.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            return _rpc_error(request_id if has_id else None, -32602, "Invalid params.")

        try:
            result = self._dispatch(method, params)
        except JsonRpcError as error:
            if not has_id:
                return None
            return _rpc_error(request_id, error.code, error.message, error.data)
        except Exception as error:
            logger.error("mcp_internal_error error_type=%s", type(error).__name__)
            if not has_id:
                return None
            return _rpc_error(request_id, -32603, "Internal error.")

        if not has_id:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _dispatch(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Read-only access to the configured EnterpriseRAG knowledge base. "
                    "Use search_knowledge, read_evidence, and ask_question; collection scope is fixed by the server."
                ),
            }
        if method == "notifications/initialized":
            self._initialized = True
            return {}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.tools.definitions()}
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(arguments, Mapping):
                raise JsonRpcError(-32602, "Invalid params.")
            call_id = uuid4().hex
            try:
                return self.tools.call(name, arguments, call_id)
            except InvalidToolArguments as error:
                raise JsonRpcError(-32602, "Invalid params.", {"details": error.errors}) from error
        if method.startswith("notifications/"):
            return {}
        raise JsonRpcError(-32601, "Method not found.")


def _write_message(stream: BinaryIO, payload: Any) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    stream.write(encoded)
    stream.flush()


def serve_stdio(server: MCPServer, input_stream: BinaryIO | None = None,
                output_stream: BinaryIO | None = None) -> None:
    source = input_stream if input_stream is not None else sys.stdin.buffer
    sink = output_stream if output_stream is not None else sys.stdout.buffer

    for raw_line in source:
        if not raw_line.strip():
            continue
        try:
            message = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _write_message(sink, _rpc_error(None, -32700, "Parse error."))
            continue

        if isinstance(message, list):
            if not message:
                _write_message(sink, _rpc_error(None, -32600, "Invalid Request."))
                continue
            responses = []
            for item in message:
                response = server.handle_message(item) if isinstance(item, dict) else _rpc_error(
                    None, -32600, "Invalid Request.",
                )
                if response is not None:
                    responses.append(response)
            if responses:
                _write_message(sink, responses)
        elif isinstance(message, dict):
            response = server.handle_message(message)
            if response is not None:
                _write_message(sink, response)
        else:
            _write_message(sink, _rpc_error(None, -32600, "Invalid Request."))


def build_tools(settings: Settings | None = None,
                config: MCPConfig | None = None) -> tuple[MCPTools, OnnxReranker | None]:
    settings = settings if settings is not None else Settings()
    config = config if config is not None else MCPConfig()
    if config.collection_id not in settings.collection_tokens:
        raise MCPConfigurationError(
            "RAG_MCP_COLLECTION_ID must name a collection configured in RAG_COLLECTION_TOKENS.",
        )

    embedding, chat = create_models(settings)
    reranker = None
    if settings.retrieval_mode == "hybrid" and settings.reranker_dir is not None:
        reranker = OnnxReranker(settings.reranker_dir, settings.reranker_timeout)
    store = ReadOnlyPostgresStore(settings.database_url.get_secret_value())
    service = RAGService(
        store,
        embedding,
        chat,
        settings.index_profile(),
        retrieval_mode=settings.retrieval_mode,
        reranker=reranker,
        validation_mode=settings.validation_mode,
        judge=chat,
    )
    return MCPTools(service, Scope(settings.app_id, config.collection_id)), reranker


def _validation_fields(error: ValidationError) -> str:
    fields = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ()))
        if location:
            fields.append(location)
    return ",".join(dict.fromkeys(fields)) or "settings"


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    reranker = None
    try:
        config = MCPConfig()
        logging.getLogger().setLevel(config.log_level)
        settings = Settings()
        tools, reranker = build_tools(settings, config)
        logger.info(
            "mcp_server_start app_id=%s collection_id=%s transport=stdio",
            settings.app_id,
            config.collection_id,
        )
        serve_stdio(MCPServer(tools))
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    except ValidationError as error:
        logger.error("mcp_server_configuration_invalid fields=%s", _validation_fields(error))
        raise SystemExit(2) from None
    except MCPConfigurationError as error:
        logger.error("mcp_server_configuration_invalid message=%s", str(error))
        raise SystemExit(2) from None
    except Exception as error:
        logger.error("mcp_server_start_failed error_type=%s", type(error).__name__)
        raise SystemExit(1) from None
    finally:
        if reranker is not None:
            reranker.close()


if __name__ == "__main__":
    main()
