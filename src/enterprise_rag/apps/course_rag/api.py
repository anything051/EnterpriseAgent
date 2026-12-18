"""CourseRAG catalog, scoped questions, sessions, and evidence exports."""

from hmac import compare_digest
import json
from pathlib import Path
import re
from typing import Annotated, Iterator
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from enterprise_rag.adapters.pdf_highlight import Highlight, locate_span
from enterprise_rag.api.main import MODEL_ERRORS, IngestResponse, QuestionResponse, bearer, create_app
from enterprise_rag.config import SLUG_RE, TOKEN_RE, Settings
from enterprise_rag.core.documents import DocumentInputError, DocumentNotFound, SourceView
from enterprise_rag.core.embeddings import EmbeddingError
from enterprise_rag.core.generation import GenerationError
from enterprise_rag.core.observability import QueryTrace, TRACE_ID_RE
from enterprise_rag.core.service import RAGService

from .auth import (
    DUMMY_PASSWORD_HASH,
    USERNAME_RE,
    Principal,
    UserRecord,
    decode_token,
    issue_token,
    owner_id,
    verify_password,
)
from .catalog import ChapterInput, CourseCatalog, CourseInput, MaterialInput, PointInput, logical_name
from .evaluations import list_runs, run_files, zip_run
from .preview import render_page
from .sessions import ChatSession, ChatSessionDetail, CourseSessionStore


class CourseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COURSE_RAG_", env_file=".env", extra="ignore",
                                      hide_input_in_errors=True)

    token: SecretStr | None = None
    auth_secret: SecretStr | None = None
    users: dict[str, UserRecord] = Field(default_factory=dict)
    session_ttl_seconds: int = Field(default=8 * 3600, ge=300, le=7 * 24 * 3600)
    app_id: str = Field(default="course-rag-v04", pattern=SLUG_RE)
    database_url: SecretStr | None = None
    evaluation_root: Path = Path("docs/evaluation_runs")

    @field_validator("token", "auth_secret", mode="before")
    @classmethod
    def empty_secret(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator("token")
    @classmethod
    def check_token(cls, token):
        if token is None:
            return token
        value = token.get_secret_value()
        if not re.fullmatch(TOKEN_RE, value) or value.startswith("REPLACE_WITH_"):
            raise ValueError("Set COURSE_RAG_TOKEN to a random bearer token with at least 24 characters.")
        return token

    @field_validator("auth_secret")
    @classmethod
    def check_auth_secret(cls, secret):
        if secret is None:
            return secret
        value = secret.get_secret_value()
        if (len(value) < 32 or len(value) > 256 or any(character.isspace() for character in value)
                or value.startswith("REPLACE_WITH_")):
            raise ValueError("Set COURSE_RAG_AUTH_SECRET to a random 32-256 character signing secret.")
        return secret

    @field_validator("users", mode="before")
    @classmethod
    def empty_users(cls, value):
        return {} if value is None or value == "" else value

    @field_validator("users")
    @classmethod
    def check_users(cls, users: dict[str, UserRecord]) -> dict[str, UserRecord]:
        if any(USERNAME_RE.fullmatch(name) is None for name in users):
            raise ValueError("CourseRAG usernames must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.")
        if len({name.casefold() for name in users}) != len(users):
            raise ValueError("CourseRAG usernames must be unique ignoring case.")
        return users

    @model_validator(mode="after")
    def validate_auth(self):
        if not self.users and self.token is None:
            raise ValueError("Configure COURSE_RAG_USERS with password hashes and COURSE_RAG_AUTH_SECRET, "
                             "or set the legacy COURSE_RAG_TOKEN for local compatibility.")
        if self.users and self.auth_secret is None:
            raise ValueError("Set COURSE_RAG_AUTH_SECRET when COURSE_RAG_USERS is configured.")
        return self


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=10, strict=True)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=64, pattern=USERNAME_RE.pattern)
    password: str = Field(min_length=1, max_length=256)


class UserInfo(BaseModel):
    username: str
    role: str


class LoginResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserInfo


class AuthConfig(BaseModel):
    login_required: bool
    legacy_token_enabled: bool


class SessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    course_id: UUID
    title: str = Field(default="新会话", min_length=1, max_length=120)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _chunks(text: str, size: int = 12) -> Iterator[str]:
    for start in range(0, len(text), size):
        yield text[start:start + size]


def _auth_required() -> HTTPException:
    return HTTPException(401, "CourseRAG authentication is required.", headers={"WWW-Authenticate": "Bearer"})


def _model_error(error: EmbeddingError | GenerationError) -> dict[str, str]:
    code = error.code
    _, message = MODEL_ERRORS.get(code, (502, "The model request could not be completed."))
    return {"code": code, "message": message}


def create_course_app(
    settings: Settings | None = None,
    service: RAGService | None = None,
    *,
    catalog: CourseCatalog | None = None,
    token: str | None = None,
    auth_secret: str | None = None,
    users: dict[str, UserRecord] | None = None,
    evaluation_root: Path | None = None,
    session_store: CourseSessionStore | None = None,
) -> FastAPI:
    explicit_auth = token is not None or auth_secret is not None or users is not None
    if explicit_auth:
        course = CourseSettings(_env_file=None, token=token, auth_secret=auth_secret,
                                users=users if users is not None else {})
    else:
        course = CourseSettings()
    if settings is None:
        if course.token is not None:
            collection_token = course.token.get_secret_value()
        else:
            collection_token = course.auth_secret.get_secret_value()
        core_overrides = {"app_id": course.app_id, "collection_tokens": {"operator": collection_token}}
        if course.database_url is not None:
            core_overrides["database_url"] = course.database_url.get_secret_value()
        settings = Settings(**core_overrides)
    if catalog is None:
        catalog = CourseCatalog(settings.database_url.get_secret_value(), settings.app_id)
    if session_store is None:
        session_store = CourseSessionStore(settings.database_url.get_secret_value(), settings.app_id)
    root = evaluation_root if evaluation_root is not None else course.evaluation_root
    legacy_token = course.token.get_secret_value() if course.token is not None else None
    secret = course.auth_secret.get_secret_value() if course.auth_secret is not None else None
    user_records = course.users

    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Principal:
        if credentials is None:
            raise _auth_required()
        supplied = credentials.credentials
        if legacy_token is not None and compare_digest(supplied.encode("utf-8"), legacy_token.encode("utf-8")):
            return Principal("operator", "admin", owner_id("operator"), legacy=True)
        if secret is not None and user_records:
            try:
                username, role = decode_token(supplied, secret)
            except ValueError:
                raise _auth_required() from None
            record = user_records.get(username)
            if record is None or record.role != role:
                raise _auth_required()
            return Principal(username, role, owner_id(username))
        raise _auth_required()

    def catalog_owner(principal: Principal) -> str | None:
        return None if principal.role == "admin" else principal.owner_id

    def access_scope(principal: Principal, course_id: UUID):
        owner = catalog_owner(principal)
        return catalog.scope(course_id) if owner is None else catalog.scope(course_id, owner_id=owner)

    def call_with_owner(method, *args, owner: str | None):
        return method(*args) if owner is None else method(*args, owner_id=owner)

    def require_admin(principal: Principal) -> None:
        if principal.role != "admin":
            raise HTTPException(403, "Administrator access is required.")

    def register(app: FastAPI, rag: RAGService) -> None:
        def stream_answer(scope, data: Question, request_id: str, on_complete=None,
                          done_extra: dict | None = None) -> StreamingResponse:
            def events() -> Iterator[str]:
                yield _sse("status", {"stage": "retrieving", "message": "正在检索并核对课程证据…"})
                try:
                    answer = rag.ask(scope, data.question, data.k, request_id)
                except (EmbeddingError, GenerationError) as error:
                    yield _sse("error", {"request_id": request_id, **_model_error(error)})
                    return
                payload = QuestionResponse(**answer.model_dump(), request_id=request_id)
                content = answer.answer or "现有资料中没有足够的可引用证据回答这个问题。"
                if on_complete is not None:
                    on_complete(payload, content)
                for chunk in _chunks(content):
                    yield _sse("delta", {"text": chunk})
                if answer.answer_status != "answered":
                    yield _sse("refusal", {"answer_status": answer.answer_status,
                                           "refusal_reason": answer.refusal_reason,
                                           "message": content})
                yield _sse("answer", payload.model_dump(mode="json"))
                yield _sse("done", {"request_id": request_id, **(done_extra or {})})

            return StreamingResponse(events(), media_type="text/event-stream",
                                     headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"})

        @app.get("/auth/config")
        def auth_config() -> AuthConfig:
            return AuthConfig(login_required=bool(user_records), legacy_token_enabled=legacy_token is not None)

        @app.post("/auth/login", max_body_size=8 * 1024)
        def login(data: LoginRequest) -> LoginResponse:
            if not user_records or secret is None:
                raise HTTPException(404, "Password login is not configured.")
            record = user_records.get(data.username)
            encoded = record.password_hash if record is not None else DUMMY_PASSWORD_HASH
            valid = verify_password(data.password, encoded)
            if record is None or not valid:
                raise HTTPException(401, "Invalid username or password.", headers={"WWW-Authenticate": "Bearer"})
            signed = issue_token(data.username, record.role, secret, course.session_ttl_seconds)
            return LoginResponse(token=signed, expires_in=course.session_ttl_seconds,
                                 user=UserInfo(username=data.username, role=record.role))

        @app.get("/auth/me")
        def me(principal: Annotated[Principal, Depends(authenticate)]) -> UserInfo:
            return UserInfo(username=principal.username, role=principal.role)

        router = APIRouter()

        @router.get("/courses")
        def courses(principal: Annotated[Principal, Depends(authenticate)]):
            owner = catalog_owner(principal)
            return catalog.list_courses() if owner is None else catalog.list_courses(owner_id=owner)

        @router.post("/courses", status_code=201, max_body_size=16 * 1024)
        def create_course(data: CourseInput, principal: Annotated[Principal, Depends(authenticate)]):
            owner = None if principal.legacy else principal.owner_id
            return call_with_owner(catalog.create_course, data, owner=owner)

        @router.get("/courses/{course_id}")
        def detail(course_id: UUID, principal: Annotated[Principal, Depends(authenticate)]):
            return call_with_owner(catalog.snapshot, course_id, owner=catalog_owner(principal))

        @router.post("/courses/{course_id}/chapters", status_code=201, max_body_size=16 * 1024)
        def chapter(course_id: UUID, data: ChapterInput,
                    principal: Annotated[Principal, Depends(authenticate)]):
            return call_with_owner(catalog.create_chapter, course_id, data, owner=catalog_owner(principal))

        @router.post("/courses/{course_id}/points", status_code=201, max_body_size=16 * 1024)
        def point(course_id: UUID, data: PointInput,
                  principal: Annotated[Principal, Depends(authenticate)]):
            return call_with_owner(catalog.create_point, course_id, data, owner=catalog_owner(principal))

        @router.post("/courses/{course_id}/materials", status_code=201, max_body_size=16 * 1024)
        def material(course_id: UUID, data: MaterialInput,
                     principal: Annotated[Principal, Depends(authenticate)]):
            return call_with_owner(catalog.create_material, course_id, data, owner=catalog_owner(principal))

        @router.get("/courses/{course_id}/materials/{material_id}/revisions")
        def revisions(course_id: UUID, material_id: UUID,
                      principal: Annotated[Principal, Depends(authenticate)]):
            return call_with_owner(catalog.revisions, course_id, material_id, owner=catalog_owner(principal))

        @router.post("/courses/{course_id}/materials/{material_id}/revisions", status_code=201,
                     max_body_size=settings.max_upload_bytes + 64 * 1024,
                     form_limits={"max_files": 1, "max_fields": 0, "max_part_size": 4096})
        def publish(course_id: UUID, material_id: UUID, response: Response,
                    file: Annotated[UploadFile, File()],
                    principal: Annotated[Principal, Depends(authenticate)]) -> IngestResponse:
            owner = catalog_owner(principal)
            entry = call_with_owner(catalog.material, course_id, material_id, owner=owner)
            suffix = Path(file.filename or "").suffix.lower()
            allowed = {".pdf"} if entry["format"] == "pdf" else {".md", ".markdown"}
            if suffix not in allowed:
                raise DocumentInputError("unsupported_document", "The file extension must match the material type.")
            raw = file.file.read(settings.max_upload_bytes + 1)
            if len(raw) > settings.max_upload_bytes:
                raise DocumentInputError("document_too_large", "The upload exceeds the file size limit.")
            result = rag.ingest(access_scope(principal, course_id), logical_name(material_id, entry["format"]), raw)
            if not result.created:
                response.status_code = 200
            return IngestResponse(document_id=result.document_id, version_id=result.version_id,
                                  index_id=result.index_id, chunk_count=result.chunk_count,
                                  skipped_pages=list(result.skipped_pages))

        @router.post("/courses/{course_id}/questions", max_body_size=16 * 1024)
        def ask(request: Request, course_id: UUID, data: Question,
                principal: Annotated[Principal, Depends(authenticate)]) -> QuestionResponse:
            answer = rag.ask(access_scope(principal, course_id), data.question, data.k, request.state.request_id)
            payload = answer.model_dump()
            payload["trace_id"] = answer.trace_id or request.state.trace_id
            return QuestionResponse(**payload, request_id=request.state.request_id)

        @router.post("/courses/{course_id}/questions/stream", max_body_size=16 * 1024)
        def ask_stream(request: Request, course_id: UUID, data: Question,
                       principal: Annotated[Principal, Depends(authenticate)]) -> StreamingResponse:
            return stream_answer(access_scope(principal, course_id), data, request.state.request_id)

        @router.get("/traces/{trace_id}", response_model=QueryTrace)
        def trace(trace_id: str, principal: Annotated[Principal, Depends(authenticate)]) -> QueryTrace:
            if not TRACE_ID_RE.fullmatch(trace_id):
                raise DocumentNotFound()
            store = getattr(rag, "trace_store", None)
            record = store.get(trace_id) if store is not None else None
            if record is None or record.app_id != settings.app_id:
                raise DocumentNotFound()
            return record

        @router.get("/courses/{course_id}/sources/{document_id}/{version_id}/{unit_id}")
        def source(course_id: UUID, document_id: UUID, version_id: UUID, unit_id: UUID,
                   principal: Annotated[Principal, Depends(authenticate)]) -> SourceView:
            return rag.store.source(access_scope(principal, course_id), document_id, version_id, unit_id)

        @router.get("/courses/{course_id}/sources/{document_id}/{version_id}/{unit_id}/highlight")
        def highlight(course_id: UUID, document_id: UUID, version_id: UUID, unit_id: UUID,
                      start: Annotated[int, Query(ge=0)], end: Annotated[int, Query(gt=0)],
                      principal: Annotated[Principal, Depends(authenticate)]) -> Highlight:
            page, text, raw = rag.store.highlight_source(
                access_scope(principal, course_id), document_id, version_id, unit_id
            )
            return locate_span(raw, page, text, start, end)

        @router.get("/courses/{course_id}/sources/{document_id}/{version_id}/{unit_id}/preview")
        def preview(course_id: UUID, document_id: UUID, version_id: UUID, unit_id: UUID,
                    principal: Annotated[Principal, Depends(authenticate)],
                    start: Annotated[int | None, Query(ge=0)] = None,
                    end: Annotated[int | None, Query(gt=0)] = None):
            if (start is None) != (end is None):
                raise DocumentInputError("invalid_span", "Provide both highlight offsets or neither.")
            page, text, raw = rag.store.highlight_source(
                access_scope(principal, course_id), document_id, version_id, unit_id
            )
            if page is None or raw is None:
                raise DocumentNotFound()
            span = locate_span(raw, page, text, start, end) if start is not None and end is not None else None
            png, mode = render_page(raw, page, span)
            return Response(png, media_type="image/png",
                            headers={"Cache-Control": "private, no-store", "X-Preview-Mode": mode})

        @router.get("/evaluations")
        def evaluations(principal: Annotated[Principal, Depends(authenticate)]):
            require_admin(principal)
            return list_runs(root)

        @router.get("/evaluations/{run_id}")
        def evaluation(run_id: str, principal: Annotated[Principal, Depends(authenticate)]):
            require_admin(principal)
            return json.loads(run_files(root, run_id)["metrics.json"])

        @router.get("/evaluations/{run_id}/export")
        def export(run_id: str, principal: Annotated[Principal, Depends(authenticate)]):
            require_admin(principal)
            return Response(zip_run(root, run_id), media_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{run_id}.zip"',
                                     "Cache-Control": "private, no-store"})

        @router.get("/sessions")
        def sessions_list(principal: Annotated[Principal, Depends(authenticate)],
                          course_id: Annotated[UUID | None, Query()] = None) -> list[ChatSession]:
            if course_id is not None:
                access_scope(principal, course_id)
            return session_store.list(principal.owner_id, course_id)

        @router.post("/sessions", status_code=201, max_body_size=8 * 1024)
        def sessions_create(data: SessionInput,
                            principal: Annotated[Principal, Depends(authenticate)]) -> ChatSession:
            access_scope(principal, data.course_id)
            return session_store.create(principal.owner_id, data.course_id, data.title)

        @router.get("/sessions/{session_id}")
        def sessions_get(session_id: UUID,
                         principal: Annotated[Principal, Depends(authenticate)]) -> ChatSessionDetail:
            return session_store.get(principal.owner_id, session_id)

        @router.post("/sessions/{session_id}/questions", max_body_size=16 * 1024)
        def session_question(request: Request, session_id: UUID, data: Question,
                             principal: Annotated[Principal, Depends(authenticate)]) -> QuestionResponse:
            detail = session_store.get(principal.owner_id, session_id)
            course_id = detail.course_id if hasattr(detail, "course_id") else detail["course_id"]
            scope = access_scope(principal, course_id)
            session_store.append(principal.owner_id, session_id, "user", data.question)
            answer = rag.ask(scope, data.question, data.k, request.state.request_id)
            payload = QuestionResponse(**answer.model_dump(), request_id=request.state.request_id)
            content = answer.answer or "现有资料中没有足够的可引用证据回答这个问题。"
            session_store.append(principal.owner_id, session_id, "assistant", content,
                                 payload.model_dump(mode="json"))
            return payload

        @router.post("/sessions/{session_id}/questions/stream", max_body_size=16 * 1024)
        def session_question_stream(request: Request, session_id: UUID, data: Question,
                                    principal: Annotated[Principal, Depends(authenticate)]) -> StreamingResponse:
            detail = session_store.get(principal.owner_id, session_id)
            course_id = detail.course_id if hasattr(detail, "course_id") else detail["course_id"]
            scope = access_scope(principal, course_id)
            session_store.append(principal.owner_id, session_id, "user", data.question)
            return stream_answer(
                scope, data, request.state.request_id,
                lambda payload, content: session_store.append(
                    principal.owner_id, session_id, "assistant", content, payload.model_dump(mode="json")
                ),
                {"session_id": str(session_id)},
            )

        app.include_router(router)

    return create_app(settings, service, expose_core=False, register=register, title="CourseRAG",
                      ready_relations=(("course_rag", "courses"), ("course_rag", "materials"),
                                       ("course_rag", "sessions"), ("course_rag", "messages")))
