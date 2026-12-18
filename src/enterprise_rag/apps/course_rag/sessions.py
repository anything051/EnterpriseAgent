"""Owner-scoped CourseRAG chat sessions and messages."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from enterprise_rag.core.documents import DocumentNotFound


class ChatMessage(BaseModel):
    message_id: UUID
    role: Literal["user", "assistant"]
    content: str
    answer: dict[str, Any] | None = None
    created_at: datetime


class ChatSession(BaseModel):
    session_id: UUID
    course_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatSessionDetail(ChatSession):
    messages: list[ChatMessage]


class CourseSessionStore:
    def __init__(self, dsn: str, app_id: str):
        self.dsn = dsn
        self.app_id = app_id

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=5, row_factory=dict_row, options=(
            "-c statement_timeout=5000 -c lock_timeout=2000"
        ))

    def create(self, owner: str, course_id: UUID, title: str) -> ChatSession:
        with self.connect() as conn:
            row = conn.execute(
                "INSERT INTO course_rag.sessions (session_id, app_id, course_id, owner_id, title) "
                "VALUES (%s, %s, %s, %s, %s) "
                "RETURNING session_id, course_id, title, created_at, updated_at",
                (uuid4(), self.app_id, course_id, owner, title.strip() or "新会话"),
            ).fetchone()
        return ChatSession.model_validate(row)

    def list(self, owner: str, course_id: UUID | None = None) -> list[ChatSession]:
        query = (
            "SELECT session_id, course_id, title, created_at, updated_at "
            "FROM course_rag.sessions WHERE app_id=%s AND owner_id=%s"
        )
        parameters: list[Any] = [self.app_id, owner]
        if course_id is not None:
            query += " AND course_id=%s"
            parameters.append(course_id)
        query += " ORDER BY updated_at DESC, session_id DESC LIMIT 50"
        with self.connect() as conn:
            rows = conn.execute(query, parameters).fetchall()
        return [ChatSession.model_validate(row) for row in rows]

    def get(self, owner: str, session_id: UUID) -> ChatSessionDetail:
        with self.connect() as conn:
            session = conn.execute(
                "SELECT session_id, course_id, title, created_at, updated_at "
                "FROM course_rag.sessions WHERE app_id=%s AND owner_id=%s AND session_id=%s",
                (self.app_id, owner, session_id),
            ).fetchone()
            if session is None:
                raise DocumentNotFound()
            messages = conn.execute(
                "SELECT message_id, role, content, answer, created_at "
                "FROM course_rag.messages WHERE session_id=%s ORDER BY created_at, message_id",
                (session_id,),
            ).fetchall()
        return ChatSessionDetail.model_validate({**session, "messages": messages})

    def append(self, owner: str, session_id: UUID, role: Literal["user", "assistant"],
               content: str, answer: dict[str, Any] | None = None) -> ChatMessage:
        with self.connect() as conn:
            owned = conn.execute(
                "SELECT 1 FROM course_rag.sessions "
                "WHERE app_id=%s AND owner_id=%s AND session_id=%s FOR UPDATE",
                (self.app_id, owner, session_id),
            ).fetchone()
            if owned is None:
                raise DocumentNotFound()
            row = conn.execute(
                "INSERT INTO course_rag.messages (message_id, session_id, role, content, answer) "
                "VALUES (%s, %s, %s, %s, %s) "
                "RETURNING message_id, role, content, answer, created_at",
                (uuid4(), session_id, role, content, Jsonb(answer) if answer is not None else None),
            ).fetchone()
            conn.execute(
                "UPDATE course_rag.sessions SET updated_at=clock_timestamp() WHERE session_id=%s",
                (session_id,),
            )
        return ChatMessage.model_validate(row)
