"""Typed contracts for local working, episodic, and semantic memory."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tier = Literal["working", "episodic", "semantic"]
FactKind = Literal["fact", "preference"]


class MemoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant", "system", "tool"]
    content: str = Field(min_length=1, max_length=4000)
    timestamp: datetime | None = None


class FactCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: FactKind = "fact"
    fact_key: str | None = Field(default=None, min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(default=0.8, ge=0, le=1)
    valid_until: datetime | None = None
    source_message_index: int | None = Field(default=None, ge=0)
    source_excerpt: str | None = Field(default=None, max_length=1000)


class ExtractionResult(BaseModel):
    summary: str
    facts: list[FactCandidate]
    turn_count: int = Field(ge=0)


class MemoryItem(BaseModel):
    memory_id: str
    tier: Tier
    content: str
    source: str
    source_session: str | None = None
    thread_id: str | None = None
    run_id: str | None = None
    created_at: datetime
    occurred_at: datetime
    confidence: float | None = None
    fact_key: str | None = None
    kind: FactKind | None = None
    active: bool = True
    supersedes: str | None = None
    superseded_by: str | None = None
    invalidation_reason: str | None = None
    valid_until: datetime | None = None
    score: float | None = None


class MemoryList(BaseModel):
    working: list[MemoryItem] = Field(default_factory=list)
    episodic: list[MemoryItem] = Field(default_factory=list)
    semantic: list[MemoryItem] = Field(default_factory=list)


class MemoryContext(BaseModel):
    query: str
    items: list[MemoryItem] = Field(default_factory=list)
    rendered: str = ""


class SessionEndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    thread_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_-]+$")
    run_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_-]+$")
    messages: list[MemoryMessage] = Field(min_length=1, max_length=100)
    occurred_at: datetime | None = None
    facts: list[FactCandidate] | None = None


class SessionEndResponse(BaseModel):
    episodic: MemoryItem
    semantic: list[MemoryItem] = Field(default_factory=list)
    superseded: list[MemoryItem] = Field(default_factory=list)
