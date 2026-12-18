"""Structured, redacted query traces with a small file-backed store."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .citations import Coverage, RefusalReason, Support
from .ranking import RetrievalTrace

TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
TOKEN_ESTIMATION_METHOD = "cjk_char_plus_ceil_non_cjk_chars_div_4_v1"
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def estimate_tokens(*texts: str) -> int:
    """Estimate model tokens without depending on a provider tokenizer.

    This is intentionally a stable heuristic: one token per CJK character and
    one token per four non-CJK characters. It is useful for comparing traces,
    not for billing or context-window guarantees.
    """
    text = "\n".join(value for value in texts if value)
    cjk = len(_CJK.findall(text))
    non_cjk = len(_CJK.sub("", text))
    return cjk + math.ceil(non_cjk / 4)


def safe_trace_id(*candidates: str | None) -> str:
    for candidate in candidates:
        if candidate and TRACE_ID_RE.fullmatch(candidate):
            return candidate
    return uuid4().hex


class TraceTimings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_ms: float = 0.0
    retrieval_ms: float = 0.0
    embedding_ms: float = 0.0
    vector_search_ms: float = 0.0
    lexical_search_ms: float = 0.0
    fusion_ms: float = 0.0
    rerank_ms: float = 0.0
    generation_ms: float = 0.0
    validation_ms: float = 0.0


class TraceGeneration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempted: bool = False
    status: Literal["not_run", "succeeded", "failed"] = "not_run"
    elapsed_ms: float = 0.0
    error_code: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_input_tokens: int = 0
    estimated_output_tokens: int = 0


class TraceValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempted: bool = False
    mode: Literal["off", "annotate", "gate"] = "off"
    elapsed_ms: float = 0.0
    validator_version: str | None = None
    coverage: Coverage | None = None
    review_error: str | None = None
    claim_statuses: list[Support] = Field(default_factory=list)
    conflict_count: int = 0
    expired_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_input_tokens: int = 0
    estimated_output_tokens: int = 0


class TraceTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_input_tokens: int | None = None
    provider_output_tokens: int | None = None
    estimated_input_tokens: int = 0
    estimated_output_tokens: int = 0
    estimation_method: str = TOKEN_ESTIMATION_METHOD


class QueryTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    request_id: str | None = None
    recorded_at: datetime
    app_id: str
    collection_id: str
    k: int
    question_sha256: str
    question_chars: int
    answer_id: UUID | None = None
    answer_status: Literal["answered", "insufficient_evidence", "error"]
    refusal_reason: RefusalReason | None = None
    retrieval: RetrievalTrace | None = None
    retrieval_hit_count: int = 0
    verified_candidate_count: int = 0
    cited_count: int = 0
    generation: TraceGeneration = Field(default_factory=TraceGeneration)
    validation: TraceValidation = Field(default_factory=TraceValidation)
    timings: TraceTimings = Field(default_factory=TraceTimings)
    tokens: TraceTokens = Field(default_factory=TraceTokens)
    error_code: str | None = None


class TraceStore(Protocol):
    def write(self, trace: QueryTrace) -> None: ...
    def get(self, trace_id: str) -> QueryTrace | None: ...


class FileTraceStore:
    """Write one JSON document per trace using atomic rename."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, trace_id: str) -> Path:
        if not TRACE_ID_RE.fullmatch(trace_id):
            raise ValueError("invalid trace id")
        return self.root / f"{trace_id}.json"

    def write(self, trace: QueryTrace) -> None:
        path = self._path(trace.trace_id)
        self.root.mkdir(parents=True, exist_ok=True)
        payload = trace.model_dump_json(indent=2)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.root,
                prefix=f".{trace.trace_id}.", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink(missing_ok=True)

    def get(self, trace_id: str) -> QueryTrace | None:
        try:
            path = self._path(trace_id)
        except ValueError:
            return None
        try:
            return QueryTrace.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, json.JSONDecodeError):
            return None
