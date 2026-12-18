"""Per-step trace models, token estimation, and a file-backed trace store."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from time import perf_counter
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

TraceNode = Literal["route", "execute", "review"]
TokenSource = Literal["reported", "estimated", "mixed"]
TRACE_ID = re.compile(r"[a-zA-Z0-9_-]{1,96}")
_CJK = re.compile(r"[\u3400-\u9fff]")
_ASCII_WORD = re.compile(r"[A-Za-z0-9_]+")


def new_trace_id() -> str:
    return f"032-{uuid4().hex}"


def estimate_tokens(text: str) -> int:
    """Approximate model tokens: one per CJK character plus ASCII words.

    This is a deterministic local heuristic, not a provider tokenizer. Provider-reported
    counts are preferred whenever the adapter exposes them.
    """
    if not text:
        return 0
    return len(_CJK.findall(text)) + len(_ASCII_WORD.findall(text))


class TraceStep(BaseModel):
    trace_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")
    sequence: int = Field(ge=1)
    node: TraceNode
    started_at: str
    duration_ms: float = Field(ge=0)
    input_summary: str
    output_summary: str
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    token_source: Literal["reported", "estimated"] = "estimated"
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraceStore(Protocol):
    def append(self, step: TraceStep) -> None: ...

    def load(self, trace_id: str) -> list[TraceStep]: ...

    def list_traces(self) -> list[str]: ...


class FileTraceStore:
    """Append-only JSONL store: one file per trace, one line per node execution."""

    def __init__(self, directory: str | Path):
        self.directory = Path(directory)

    def _path(self, trace_id: str) -> Path:
        if TRACE_ID.fullmatch(trace_id) is None:
            raise ValueError("Invalid trace id")
        return self.directory / f"{trace_id}.jsonl"

    def append(self, step: TraceStep) -> None:
        path = self._path(step.trace_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(step.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n")

    def load(self, trace_id: str) -> list[TraceStep]:
        path = self._path(trace_id)
        if not path.is_file():
            return []
        return [TraceStep.model_validate_json(line)
                for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def list_traces(self) -> list[str]:
        if not self.directory.is_dir():
            return []
        paths = sorted(self.directory.glob("*.jsonl"), key=lambda item: item.stat().st_mtime, reverse=True)
        return [path.stem for path in paths]


class TraceRecorder:
    """Times each state-machine node and persists one TraceStep per node."""

    def __init__(self, store: TraceStore | None = None, *, trace_id: str | None = None):
        self.store = store
        self.trace_id = trace_id or new_trace_id()
        self.steps: list[TraceStep] = []

    @contextmanager
    def node(self, node: TraceNode, input_summary: str, *, metadata: dict[str, Any] | None = None):
        started = perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        outcome: dict[str, Any] = {
            "output_summary": "",
            "input_tokens": None,
            "output_tokens": None,
            "token_source": "estimated",
            "metadata": dict(metadata or {}),
        }
        try:
            yield outcome
        except Exception as error:
            outcome["output_summary"] = f"error={type(error).__name__}"
            outcome["metadata"]["error"] = type(error).__name__
            raise
        finally:
            step = TraceStep(
                trace_id=self.trace_id,
                sequence=len(self.steps) + 1,
                node=node,
                started_at=started_at,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                input_summary=input_summary,
                output_summary=outcome["output_summary"],
                input_tokens=outcome["input_tokens"],
                output_tokens=outcome["output_tokens"],
                token_source=outcome["token_source"],
                metadata=outcome["metadata"],
            )
            self.steps.append(step)
            if self.store is not None:
                self.store.append(step)
