"""Independent EnterpriseAgent API and server-resolved operator roles."""

from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
import logging
import os
from pathlib import Path
import re
from typing import Annotated, Callable, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis.exceptions import RedisError

from enterprise_rag.adapters.redis_features import enforce_request_limit
from enterprise_rag.api.main import IngestResponse, _error, bearer, create_app
from enterprise_rag.config import SLUG_RE, TOKEN_RE, Settings
from enterprise_rag.core.documents import Scope, SourceView
from enterprise_rag.core.service import RAGService

from .agents.planner import Planner, create_planner
from .agents.state_store import AgentThread, SessionConflict, SessionRun, SessionStore
from .contracts import AgentReport, Role, TaskInput
from .memory import (
    MemoryContext, MemoryItem, MemoryList, MemoryMessage, MemoryService,
    SessionEndRequest, SessionEndResponse, SQLiteMemoryStore,
)
from .memory.store import MemorySourceDeletedError
from .tool_calling.agent import ToolCallingAgent, ToolQueryRequest, ToolQueryResponse
from .tools import BusinessTools, InventoryClient, POLICY_FILENAME, POLICY_PATH, SalesRepository

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Operator:
    role: Role
    owner_id: str


class SessionInfo(BaseModel):
    role: Role
    threads_enabled: bool


class EnterpriseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENTERPRISE_", env_file=".env", extra="ignore",
                                      hide_input_in_errors=True)

    app_id: str = Field(default="enterprise-agent-v05", pattern=SLUG_RE)
    analyst_token: SecretStr
    viewer_token: SecretStr
    reader_url: SecretStr
    rag_database_url: SecretStr | None = None
    inventory_url: str = "http://127.0.0.1:8003"
    memory_db_path: Path | None = None

    @model_validator(mode="after")
    def validate_role_tokens(self):
        values = (self.analyst_token.get_secret_value(), self.viewer_token.get_secret_value())
        if len(set(values)) != 2 or any(
            re.fullmatch(TOKEN_RE, value) is None or value.startswith("REPLACE_WITH_") for value in values
        ):
            raise ValueError("Set distinct random EnterpriseAgent bearer tokens with at least 24 characters")
        return self


def policy_scope(app_id: str) -> Scope:
    return Scope(app_id, "warehouse-policy")


def create_enterprise_app(
    settings: Settings | None = None,
    service: RAGService | None = None,
    *,
    tools: BusinessTools | None = None,
    planner: Planner | None = None,
    analyst_token: str | None = None,
    viewer_token: str | None = None,
    include_policy: bool = True,
    session_store: SessionStore | None = None,
    enable_sessions: bool = True,
    session_retry: bool = True,
    inventory_client: InventoryClient | None = None,
    memory_store: SQLiteMemoryStore | None = None,
    memory_db_path: str | Path | None = None,
    enable_memory: bool = True,
    tool_calling: ToolCallingAgent | None = None,
) -> FastAPI:
    config = None
    if settings is None or tools is None or analyst_token is None or viewer_token is None:
        overrides = {}
        if analyst_token is not None:
            overrides["analyst_token"] = analyst_token
        if viewer_token is not None:
            overrides["viewer_token"] = viewer_token
        config = EnterpriseSettings(**overrides)
        analyst_token = config.analyst_token.get_secret_value()
        viewer_token = config.viewer_token.get_secret_value()
        if settings is None:
            database = {"database_url": config.rag_database_url} if config.rag_database_url else {}
            settings = Settings(app_id=config.app_id, collection_tokens={"operator": analyst_token}, **database)

    if compare_digest(analyst_token.encode(), viewer_token.encode()):
        raise ValueError("EnterpriseAgent role tokens must differ")
    settings = settings.model_copy(update={"embedding_timeout": min(settings.embedding_timeout, 8)})
    roles = [("analyst", analyst_token.encode()), ("viewer", viewer_token.encode())]
    shutdown_hooks: list[Callable[[], None]] = []

    def operator(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Operator:
        if credentials:
            raw = credentials.credentials.encode()
            role = next((name for name, token in roles if compare_digest(raw, token)), None)
            if role is not None:
                owner = sha256(b"enterprise-thread-v1\0" + role.encode() + b"\0" + raw).hexdigest()
                return Operator(role, owner)
        raise HTTPException(401, "EnterpriseAgent credentials are required.", headers={"WWW-Authenticate": "Bearer"})

    def authenticate(identity: Annotated[Operator, Depends(operator)]) -> Role:
        return identity.role

    def register(app: FastAPI, rag: RAGService) -> None:
        scope = policy_scope(settings.app_id)
        business = tools
        if business is None:
            business = BusinessTools(SalesRepository(config.reader_url.get_secret_value()),
                                     inventory_client or InventoryClient.from_url(config.inventory_url), rag, scope)
        plan = planner or create_planner(settings)
        router = APIRouter(prefix="/agent")
        store = session_store if include_policy and enable_sessions else None
        if store is None and include_policy and enable_sessions and service is None:
            store = SessionStore(settings.database_url.get_secret_value(), settings.app_id)

        def check_agent_rate_limit(request: Request, role: Role):
            client_ip = request.client.host if request.client is not None else "unknown"
            principal = sha256(f"enterprise:{role}:{request.headers.get('authorization', '')}".encode()).hexdigest()
            try:
                allowed, retry_after = enforce_request_limit(request.app.state.rate_limiter, principal, client_ip)
            except RedisError as error:
                LOGGER.warning("rate_limit_unavailable request_id=%s type=%s",
                               request.state.request_id, type(error).__name__)
                return None
            if not allowed:
                return _error(request, 429, "rate_limit_exceeded", "Too many questions. Try again later.",
                              {"Retry-After": str(retry_after)})
            return None

        memory = None
        owned_memory_store = None
        if enable_memory:
            resolved_store = memory_store
            if resolved_store is None:
                configured = memory_db_path or os.environ.get("ENTERPRISE_MEMORY_DB_PATH")
                if configured is None and config is not None and config.memory_db_path is not None:
                    configured = config.memory_db_path
                if configured is None:
                    configured = Path("runs/enterprise-memory") / f"{settings.app_id}.sqlite3"
                resolved_store = SQLiteMemoryStore(configured)
                owned_memory_store = resolved_store
            if owned_memory_store is not None:
                shutdown_hooks.append(owned_memory_store.close)

            def working_loader(owner_id: str, thread_id: str) -> list[dict]:
                if store is None:
                    return []
                try:
                    thread = UUID(thread_id)
                except ValueError:
                    return []
                return store.working_memory(owner_id, thread)

            memory = MemoryService(resolved_store, working_loader=working_loader)

        @router.get("/session")
        def session(role: Annotated[Role, Depends(authenticate)]) -> SessionInfo:
            return SessionInfo(role=role, threads_enabled=store is not None)

        @router.post("/tasks", max_body_size=16 * 1024)
        def task(request: Request, data: TaskInput,
                 identity: Annotated[Operator, Depends(operator)]) -> AgentReport:
            limited = check_agent_rate_limit(request, identity.role)
            if limited is not None:
                return limited
            from .agents.workflow import AgentWorkflow

            agent_workflow = AgentWorkflow(plan, business, include_policy=include_policy)
            memory_context = []
            if memory is not None:
                memory_context = [
                    item.model_dump(mode="json")
                    for item in memory.context(identity.owner_id, data.question, limit=8).items
                ]
            result = agent_workflow.run(data, identity.role, memory_context=memory_context)
            if memory is not None and result.status in {"completed", "partial"}:
                messages = [MemoryMessage(role="user", content=data.question)]
                sections = "；".join(section.text for section in result.sections)
                if sections:
                    messages.append(MemoryMessage(role="assistant", content=sections[:4000]))
                try:
                    memory.record_session(
                        identity.owner_id, f"task:{result.task_id}", str(result.task_id), messages,
                    )
                except MemorySourceDeletedError:
                    pass
            LOGGER.info("agent_task request_id=%s task_id=%s role=%s status=%s model_calls=%d tool_calls=%d reason=%s",
                        request.state.request_id, result.task_id, identity.role, result.status, result.model_calls,
                        len(result.audit), result.stop_reason)
            return result

        if tool_calling is not None:
            @router.post("/tool-query", max_body_size=16 * 1024)
            def tool_query(request: Request, data: ToolQueryRequest,
                           role: Annotated[Role, Depends(authenticate)]) -> ToolQueryResponse:
                limited = check_agent_rate_limit(request, role)
                if limited is not None:
                    return limited
                result = tool_calling.run(data.question, role=role)
                LOGGER.info("agent_tool_query request_id=%s role=%s selected=%s model_calls=%d audit=%d reason=%s",
                            request.state.request_id, role, result.selected_tools, result.model_calls,
                            len(result.audit), result.stop_reason)
                return result

        @router.post("/demo/policy", status_code=201, max_body_size=1024)
        def seed(response: Response, role: Annotated[Role, Depends(authenticate)]) -> IngestResponse:
            if role != "analyst":
                raise HTTPException(403, "This role cannot seed the demo policy.")
            result = rag.ingest(scope, POLICY_FILENAME, POLICY_PATH.read_bytes())
            if not result.created:
                response.status_code = 200
            return IngestResponse(document_id=result.document_id, version_id=result.version_id,
                                  index_id=result.index_id, chunk_count=result.chunk_count,
                                  skipped_pages=list(result.skipped_pages))

        @router.get("/sources/{document_id}/{version_id}/{unit_id}")
        def source(document_id: UUID, version_id: UUID, unit_id: UUID,
                   _role: Annotated[Role, Depends(authenticate)]) -> SourceView:
            return business.policy_source(document_id, version_id, unit_id)

        if store is not None:
            from .agents.sessions import SessionService

            sessions = SessionService(store, plan, business, retry=session_retry, memory_service=memory)

            @app.exception_handler(SessionConflict)
            async def thread_conflict(request: Request, error: SessionConflict):
                return _error(request, 409, "thread_conflict", str(error))

            @router.post("/threads", status_code=201, max_body_size=1024)
            def create_thread(identity: Annotated[Operator, Depends(operator)]) -> AgentThread:
                return store.create_thread(identity.owner_id, identity.role)

            @router.get("/threads")
            def list_threads(identity: Annotated[Operator, Depends(operator)]) -> list[AgentThread]:
                return store.list_threads(identity.owner_id)

            @router.get("/threads/{thread_id}/runs")
            def runs(thread_id: UUID, identity: Annotated[Operator, Depends(operator)]) -> list[SessionRun]:
                return store.history(identity.owner_id, thread_id)

            @router.put("/threads/{thread_id}/runs/{run_id}", max_body_size=16 * 1024)
            def start(thread_id: UUID, run_id: UUID, task: TaskInput,
                      identity: Annotated[Operator, Depends(operator)]) -> SessionRun:
                return sessions.start(identity.owner_id, identity.role, thread_id, run_id, task)

            @router.post("/threads/{thread_id}/runs/{run_id}/resume", max_body_size=1024)
            def resume(thread_id: UUID, run_id: UUID,
                       identity: Annotated[Operator, Depends(operator)]) -> SessionRun:
                return sessions.resume(identity.owner_id, identity.role, thread_id, run_id)

        if memory is not None:
            @app.exception_handler(MemorySourceDeletedError)
            async def memory_source_deleted(request: Request, error: MemorySourceDeletedError):
                return _error(
                    request, 409, "memory_source_deleted",
                    "Memories for this thread and run were deleted. Submit new memories with a new run ID.",
                )

            @router.get("/memories")
            def list_memories(
                identity: Annotated[Operator, Depends(operator)],
                thread_id: str | None = Query(default=None, max_length=128),
                tier: Literal["working", "episodic", "semantic"] | None = Query(default=None),
                query: str | None = Query(default=None, max_length=500),
                include_inactive: bool = Query(default=False),
                limit: int = Query(default=50, ge=1, le=200),
            ) -> MemoryList:
                return memory.list_memories(
                    identity.owner_id, thread_id=thread_id, tier=tier, query=query,
                    include_inactive=include_inactive, limit=limit,
                )

            @router.get("/memories/context")
            def get_memory_context(
                identity: Annotated[Operator, Depends(operator)],
                query: str = Query(min_length=1, max_length=1000),
                thread_id: str | None = Query(default=None, max_length=128),
                limit: int = Query(default=8, ge=1, le=20),
            ) -> MemoryContext:
                return memory.context(identity.owner_id, query, thread_id=thread_id, limit=limit)

            @router.post("/memories/sessions", status_code=201, max_body_size=64 * 1024)
            def record_session(
                data: SessionEndRequest,
                identity: Annotated[Operator, Depends(operator)],
            ) -> SessionEndResponse:
                return memory.record_session(
                    identity.owner_id, data.thread_id, data.run_id, data.messages,
                    occurred_at=data.occurred_at, explicit_facts=data.facts,
                )

            @router.get("/memories/{memory_id}")
            def get_memory(memory_id: str,
                           identity: Annotated[Operator, Depends(operator)]) -> MemoryItem:
                item = memory.get(identity.owner_id, memory_id)
                if item is None:
                    raise HTTPException(404, "Memory not found.")
                return item

            @router.delete("/memories/{memory_id}", status_code=204)
            def delete_memory(memory_id: str,
                              identity: Annotated[Operator, Depends(operator)]) -> Response:
                if not memory.delete(identity.owner_id, memory_id):
                    raise HTTPException(404, "Memory not found.")
                return Response(status_code=204)

        app.include_router(router)

    state_ready = enable_sessions and include_policy and (session_store is not None or service is None)
    relations = (("enterprise_agent", "runs"), ("enterprise_agent", "checkpoints")) if state_ready else ()
    return create_app(settings, service, expose_core=False, register=register, title="EnterpriseAgent",
                      ready_relations=relations, shutdown_hooks=shutdown_hooks)
