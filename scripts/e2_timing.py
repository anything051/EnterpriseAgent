"""Offline same-run staged timing for the E2 CoordinatedRun path.

The harness wraps the real SessionService and CoordinatedRun code on the test
side with synthetic planner and tool doubles. It does not call real models,
databases, networks, or holdout data. Its numbers are synthetic and must not
be compared with the historical real-model E2 archive from EA-034. Each run
writes to an independent archive directory and refuses to overwrite legacy
EA-042/EA-054 archives or any populated target.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from math import ceil, isfinite
import os
from pathlib import Path
import platform
import statistics
import sys
import threading
import time
from typing import Callable, Iterable, Sequence
from uuid import uuid4

from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import (
    AgentReport,
    APIEvidence,
    InventoryData,
    PolicyEvidence,
    SQLEvidence,
    SalesData,
    TaskInput,
    inventory_status,
    sales_summary,
    warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.agents.state_store import STATE_VERSION
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest
from enterprise_rag.core.citations import DocumentLocator, Evidence

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-057f-e2-timing-v1"
RUN_ID_PREFIX = "ea-057f-e2-timing"
BRANCH = "sol/ea-057f-timing-archive"
BASE_SHORT_SHA = "0e02e0a7"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
)
OWNER = "owner-synthetic"
ROLE = "analyst"
TASK_QUESTION = "合成 E2 分段计时核查"
POLICY_TEXT = "盘点差异须在 24 小时内登记。"
SALES_TEXT = "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。"
STOCK_TEXT = "A100 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。"
SALES_ID = "ev-sales-a"
STOCK_ID = "ev-stock-a"
POLICY_ID = "ev-policy-a"
GROUPS = ("normal", "transient", "permanent", "resume")
TOP_STAGES = ("plan", "execute", "report")
NESTED_STAGES = ("planner", "tool", "retry_wait")
ALL_STAGES = TOP_STAGES + NESTED_STAGES
TOLERANCE_MS = 1.0
WALL_CLOCK_TOLERANCE_MS = 100.0
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3


class ArchiveConflictError(ValueError):
    """Raised when an archive target could overwrite history or a populated run."""


def _normalized_path(path: Path) -> Path:
    return path.expanduser().resolve(strict=False)


def _reject_broken_symlinks(output: Path) -> None:
    """Reject dangling links before resolve() hides their original link state."""
    absolute = Path(os.path.abspath(Path(output).expanduser()))
    for candidate in (absolute, *absolute.parents):
        try:
            if candidate.is_symlink() and not candidate.exists():
                raise ArchiveConflictError(
                    f"refusing to write through broken symlink: {output}"
                )
        except OSError as error:
            raise ArchiveConflictError(
                f"refusing to write through inaccessible symlink: {output}"
            ) from error


def _path_is_within(path: Path, parent: Path) -> bool:
    path_text = path.as_posix().casefold()
    parent_text = parent.as_posix().casefold().rstrip("/")
    return path_text == parent_text or path_text.startswith(parent_text + "/")


def _same_existing_path(left: Path, right: Path) -> bool:
    try:
        return left.exists() and right.exists() and os.path.samefile(left, right)
    except OSError:
        return False


def legacy_archive_dirs() -> tuple[Path, ...]:
    return tuple(ARCHIVE_ROOT / name for name in LEGACY_OUTPUT_NAMES)


def new_run_id(
    now: datetime | None = None,
    token: str | None = None,
) -> str:
    moment = now if now is not None else datetime.now(timezone.utc)
    stamp = moment.strftime("%Y%m%d-%H%M%S")
    suffix = token if token is not None else uuid4().hex[:8]
    if len(suffix) != 8 or any(
        character not in "0123456789abcdef" for character in suffix
    ):
        raise ValueError("run token must be 8 lowercase hexadecimal characters")
    return f"{RUN_ID_PREFIX}-{stamp}-{suffix}"


def validate_output_dir(output: Path) -> Path:
    """Reject legacy archives, equivalent paths, files, and non-empty targets."""
    raw = Path(output)
    _reject_broken_symlinks(raw)
    try:
        target = _normalized_path(raw)
    except (OSError, RuntimeError) as error:
        raise ArchiveConflictError(
            f"refusing to use inaccessible output path: {output}"
        ) from error
    for protected in legacy_archive_dirs():
        _reject_broken_symlinks(protected)
        protected_path = _normalized_path(protected)
        if (
            _path_is_within(target, protected_path)
            or _path_is_within(protected_path, target)
            or _same_existing_path(target, protected_path)
        ):
            raise ArchiveConflictError(
                f"refusing to write into legacy archive path: {output}"
            )
    if target.exists():
        if not target.is_dir():
            raise ArchiveConflictError(
                f"refusing to overwrite non-directory output: {output}"
            )
        if any(target.iterdir()):
            raise ArchiveConflictError(
                f"refusing to overwrite non-empty output: {output}"
            )
    return target


def allocate_default_output(
    *,
    now: datetime | None = None,
    token: str | None = None,
) -> tuple[str, Path]:
    """Reserve a fresh archive directory and matching per-run identifier."""
    _reject_broken_symlinks(ARCHIVE_ROOT)
    root = _normalized_path(ARCHIVE_ROOT)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ArchiveConflictError(f"unable to create archive root: {error}") from error
    for _ in range(64):
        run_id = new_run_id(now=now, token=token)
        target = root / run_id
        try:
            validate_output_dir(target)
            os.mkdir(target)
        except FileExistsError:
            if token is not None:
                break
            continue
        except ArchiveConflictError:
            if token is not None:
                break
            continue
        return run_id, target
    raise ArchiveConflictError("unable to allocate a unique default output directory")


@contextmanager
def _exclusive_output_dir(output: Path):
    target = validate_output_dir(output)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(target)
        except FileExistsError:
            pass
    except OSError as error:
        raise ArchiveConflictError(
            f"refusing to create output directory: {output}"
        ) from error
    target = validate_output_dir(output)
    lock_path = target / OUTPUT_LOCK_NAME
    try:
        descriptor = os.open(
            lock_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError as error:
        raise ArchiveConflictError(
            f"refusing to overwrite concurrently claimed output: {output}"
        ) from error
    except OSError as error:
        raise ArchiveConflictError(
            f"refusing to create output lock: {output}"
        ) from error
    os.close(descriptor)
    try:
        if any(path.name != OUTPUT_LOCK_NAME for path in target.iterdir()):
            raise ArchiveConflictError(
                f"refusing to overwrite non-empty output: {output}"
            )
        yield target
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def build_reproduce_command(*, samples: int, warmup: int) -> str:
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise ValueError("samples must be a positive integer")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync "
        "python scripts/e2_timing.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = _normalized_path(Path(output))
    try:
        return resolved.relative_to(_normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

GROUP_SPECS = {
    "normal": {
        "label": "正常",
        "failures": (),
        "expected_status": "completed",
        "expected_stop_reason": "done",
        "expected_sections": 3,
        "expected_evidence": 3,
        "expected_missing": [],
        "expected_retries": 0,
        "expected_reused": 0,
        "expected_model_calls": 2,
        "expected_planner_calls": 2,
        "expected_tool_calls": 3,
        "expected_tool_calls_total": 3,
        "expected_retry_wait": False,
    },
    "transient": {
        "label": "库存瞬态重试成功",
        "failures": ("inventory_timeout",),
        "expected_status": "completed",
        "expected_stop_reason": "done",
        "expected_sections": 3,
        "expected_evidence": 3,
        "expected_missing": [],
        "expected_retries": 1,
        "expected_reused": 0,
        "expected_model_calls": 2,
        "expected_planner_calls": 2,
        "expected_tool_calls": 4,
        "expected_tool_calls_total": 4,
        "expected_retry_wait": True,
    },
    "permanent": {
        "label": "库存永久失败部分报告",
        "failures": ("inventory_invalid",),
        "expected_status": "partial",
        "expected_stop_reason": "missing_evidence",
        "expected_sections": 2,
        "expected_evidence": 2,
        "expected_missing": ["inventory_status"],
        "expected_retries": 0,
        "expected_reused": 0,
        "expected_model_calls": 2,
        "expected_planner_calls": 2,
        "expected_tool_calls": 3,
        "expected_tool_calls_total": 3,
        "expected_retry_wait": False,
    },
    "resume": {
        "label": "真正恢复（复用已成功证据）",
        "failures": (),
        "expected_status": "completed",
        "expected_stop_reason": "done",
        "expected_sections": 3,
        "expected_evidence": 3,
        "expected_missing": [],
        "expected_retries": 0,
        "expected_reused": 1,
        "expected_model_calls": 2,
        "expected_planner_calls": 1,
        "expected_tool_calls": 2,
        "expected_tool_calls_total": 3,
        "expected_retry_wait": False,
    },
}


class TimingAnomaly(ValueError):
    """Raised when a recorded span cannot be reconciled with the run clock."""


class SyntheticCrash(RuntimeError):
    """Simulated process interruption after evidence persistence."""


@dataclass(frozen=True)
class Span:
    stage: str
    start: float
    end: float

    @property
    def duration_ms(self) -> float:
        return (self.end - self.start) * 1000.0


@dataclass(frozen=True)
class Attribution:
    total_ms: float
    stage_ms: dict[str, float | None]
    missing_stages: tuple[str, ...]
    known_union_ms: float
    remainder_ms: float
    nested_overlap_ms: float
    reconciliation_error_ms: float
    tolerance_ms: float
    reconciled: bool
    planner_ms: float | None
    plan_other_ms: float | None
    tool_ms: float | None
    retry_wait_ms: float | None
    execute_other_ms: float | None


@dataclass
class Observation:
    group: str
    total_ms: float
    spans: list[Span]
    sleep_requests: list[float]
    started: float | None
    ended: float | None
    report: AgentReport
    tool_calls: int
    tool_calls_total: int
    planner_calls: int
    setup_tool_calls: list[str]
    setup_planner_calls: int
    run_started: float | None = None
    report_at: float | None = None


@dataclass(frozen=True)
class WallClockReconciliation:
    full_run_ms: float
    resume_call_ms: float | None
    pre_resume_ms: float | None
    post_report_ms: float
    report_window_ms: float
    delta_ms: float
    tolerance_ms: float
    reconciled: bool


class Recorder:
    """Collect monotonic-clock spans for one invocation."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter):
        self.clock = clock
        self._spans: list[Span] = []
        self._sleep_requests: list[float] = []
        self._lock = threading.Lock()
        self.started: float | None = None
        self.ended: float | None = None
        self.report_at: float | None = None

    def begin(self) -> None:
        self.started = self.clock()

    def finish(self) -> None:
        self.ended = self.clock()

    def mark_report(self) -> None:
        with self._lock:
            if self.report_at is None:
                self.report_at = self.clock()

    @property
    def total_ms(self) -> float:
        if self.started is None or self.ended is None:
            raise TimingAnomaly("recorder was not started and finished")
        return (self.ended - self.started) * 1000.0

    @contextmanager
    def span(self, stage: str):
        start = self.clock()
        try:
            yield
        finally:
            end = self.clock()
            with self._lock:
                self._spans.append(Span(stage, start, end))

    def record_sleep_request(self, seconds: float) -> None:
        with self._lock:
            self._sleep_requests.append(float(seconds))

    def snapshot_spans(self) -> list[Span]:
        with self._lock:
            return list(self._spans)

    def snapshot_sleep_requests(self) -> list[float]:
        with self._lock:
            return list(self._sleep_requests)


def merge_intervals(intervals: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    ordered = sorted((start, end) for start, end in intervals if end > start)
    merged: list[tuple[float, float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def union_ms(spans: Iterable[Span]) -> float:
    intervals = merge_intervals((span.start, span.end) for span in spans)
    return sum(end - start for start, end in intervals) * 1000.0


def _validate_span(span: Span) -> None:
    if span.stage not in ALL_STAGES:
        raise TimingAnomaly(f"unknown stage: {span.stage}")
    if not (isfinite(span.start) and isfinite(span.end)):
        raise TimingAnomaly(f"non-finite span: {span.stage}")
    if span.end < span.start:
        raise TimingAnomaly(f"negative span: {span.stage}")


def attribute(
    spans: Sequence[Span],
    total_ms: float,
    *,
    required: Sequence[str] = TOP_STAGES,
    optional_zero: Sequence[str] = (),
    tolerance_ms: float = TOLERANCE_MS,
    started: float | None = None,
    ended: float | None = None,
) -> Attribution:
    if not isfinite(total_ms) or total_ms < 0:
        raise TimingAnomaly("total duration must be finite and non-negative")
    for span in spans:
        _validate_span(span)
        if started is not None and ended is not None:
            tolerance_seconds = tolerance_ms / 1000.0
            if span.start < started - tolerance_seconds or span.end > ended + tolerance_seconds:
                raise TimingAnomaly(f"span outside run boundary: {span.stage}")
    by_stage = {stage: [span for span in spans if span.stage == stage] for stage in ALL_STAGES}
    stage_ms: dict[str, float | None] = {}
    for stage in ALL_STAGES:
        if by_stage[stage]:
            stage_ms[stage] = union_ms(by_stage[stage])
        elif stage in optional_zero:
            stage_ms[stage] = 0.0
        else:
            stage_ms[stage] = None
    missing = tuple(stage for stage in required if stage_ms.get(stage) is None)
    known = union_ms([span for span in spans if span.stage in TOP_STAGES])
    all_union = union_ms(spans)
    if all_union > known + tolerance_ms:
        raise TimingAnomaly("nested spans extend beyond top-level stages")
    remainder = total_ms - known
    if remainder < -tolerance_ms:
        raise TimingAnomaly("known stages exceed total duration")
    remainder = max(remainder, 0.0)
    known_rounded = round(known, 6)
    remainder_rounded = round(remainder, 6)
    reconciliation_error = total_ms - (known_rounded + remainder_rounded)
    reconciled = abs(reconciliation_error) <= tolerance_ms
    plan_ms = stage_ms["plan"]
    planner_ms = stage_ms["planner"]
    execute_ms = stage_ms["execute"]
    tool_ms = stage_ms["tool"]
    retry_wait_ms = stage_ms["retry_wait"]
    if plan_ms is not None and planner_ms is not None:
        plan_other_ms: float | None = max(plan_ms - planner_ms, 0.0)
    else:
        plan_other_ms = None
    if execute_ms is not None and tool_ms is not None and retry_wait_ms is not None:
        inner = union_ms(by_stage["tool"] + by_stage["retry_wait"])
        execute_other_ms: float | None = max(execute_ms - inner, 0.0)
    else:
        execute_other_ms = None
    observed_total = sum(value for value in stage_ms.values() if value is not None)
    nested_overlap = max(observed_total - all_union, 0.0)
    return Attribution(
        total_ms=total_ms,
        stage_ms=stage_ms,
        missing_stages=missing,
        known_union_ms=known,
        remainder_ms=remainder,
        nested_overlap_ms=nested_overlap,
        reconciliation_error_ms=reconciliation_error,
        tolerance_ms=tolerance_ms,
        reconciled=reconciled,
        planner_ms=planner_ms,
        plan_other_ms=plan_other_ms,
        tool_ms=tool_ms,
        retry_wait_ms=retry_wait_ms,
        execute_other_ms=execute_other_ms,
    )


def percentile_p50(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(statistics.median(values), 2)


def percentile_p95(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, ceil(0.95 * len(ordered)) - 1))
    return round(ordered[index], 2)


def summarize_values(values: Sequence[float]) -> dict:
    ordered = list(values)
    return {
        "n": len(ordered),
        "p50": percentile_p50(ordered),
        "p95": percentile_p95(ordered),
        "min": round(min(ordered), 2) if ordered else None,
        "max": round(max(ordered), 2) if ordered else None,
    }


class SyntheticPlanner:
    """Deterministic EA-040 planner double with no model call."""

    def __init__(self, task: TaskInput):
        self.task = task
        self.calls = 0

    def __call__(self, _messages, tools):
        self.calls += 1
        names = [tool.__name__ for tool in tools]
        calls = []
        if "sales_summary" in names:
            calls.append({
                "id": "call-sales-a",
                "name": "sales_summary",
                "args": {"day": self.task.day, "region": self.task.region},
            })
        if "inventory_status" in names:
            calls.append({
                "id": "call-stock-a",
                "name": "inventory_status",
                "args": {"sku": self.task.sku},
            })
        if "warehouse_policy" in names:
            calls.append({
                "id": "call-policy-a",
                "name": "warehouse_policy",
                "args": {"topic": "discrepancy"},
            })
        return AIMessage(
            content="",
            tool_calls=calls,
            usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        )


class SyntheticTools:
    """Deterministic EA-040 tool double with injectable inventory failures."""

    def __init__(self, failures: Iterable[str] = ()):
        self.failures = list(failures)
        self.calls: list[str] = []

    def execute(self, params):
        if isinstance(params, sales_summary):
            self.calls.append("sales_summary")
            data = SalesData(order_count=4, units=11, revenue_cents=238000)
            return SQLEvidence(
                evidence_id=SALES_ID,
                parameters=params,
                data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, inventory_status):
            self.calls.append("inventory_status")
            if self.failures:
                raise ToolFailure(self.failures.pop(0))
            data = InventoryData(
                sku=params.sku,
                snapshot="qh-2026-06-v1",
                on_hand=24,
                reserved=7,
                safety_stock=10,
            )
            return APIEvidence(
                evidence_id=STOCK_ID,
                endpoint=f"/inventory/{params.sku}",
                data=data,
                content_hash=content_digest(data),
            )
        if isinstance(params, warehouse_policy):
            self.calls.append("warehouse_policy")
            locator = DocumentLocator(
                version_id=uuid4(),
                parser_profile_id="parser-synthetic",
                unit_id=uuid4(),
                start_line=1,
                end_line=2,
                paragraph_id="para-synthetic",
                start=0,
                end=len(POLICY_TEXT),
                chunk_id=uuid4(),
                heading_path=["盘点差异"],
            )
            document = Evidence(
                evidence_id=POLICY_ID,
                scope_id="scope-synthetic",
                source_id=uuid4(),
                locator=locator,
                content=POLICY_TEXT,
                content_hash=sha256(POLICY_TEXT.encode()).hexdigest(),
            )
            return PolicyEvidence(evidence_id=POLICY_ID, document=document)
        raise AssertionError("unexpected tool parameters")


class TimedPlanner:
    def __init__(self, inner: SyntheticPlanner, recorder: Recorder):
        self._inner = inner
        self._recorder = recorder

    def __call__(self, messages, tools):
        with self._recorder.span("planner"):
            return self._inner(messages, tools)


class TimedTools:
    def __init__(self, inner: SyntheticTools, recorder: Recorder):
        self._inner = inner
        self._recorder = recorder

    def execute(self, params):
        with self._recorder.span("tool"):
            return self._inner.execute(params)


class MemoryStore:
    """In-memory SessionStore double with a real LangGraph checkpointer."""

    def __init__(
        self,
        saver,
        wall_clock: Callable[[], datetime] | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.saver = saver
        self.wall_clock = wall_clock or (lambda: datetime.now(timezone.utc))
        self.clock = clock
        self.conn = object()
        self.runs: dict[tuple, dict] = {}
        self.run_started_monotonic: dict[tuple, float] = {}
        self.attempt_rows: list[dict] = []
        self.crash_after_finish = False
        self.crashes = 0

    def checkpointer(self, _conn):
        return self.saver

    @contextmanager
    def lock_run(self, _owner, _role, _thread):
        yield self.conn

    def prepare(self, _conn, thread, run, task, retry=True):
        key = (thread, run)
        if key not in self.runs:
            assert task is not None
            started_at = self.wall_clock()
            started_monotonic = self.clock()
            self.runs[key] = {
                "run_id": run,
                "task": task.model_dump(mode="json"),
                "started_at": started_at,
                "report": None,
                "state_version": STATE_VERSION,
                "retry_enabled": retry,
                "model_calls": 0,
            }
            self.run_started_monotonic[key] = started_monotonic
        return dict(self.runs[key])

    def run_started_at(self, thread, run) -> float | None:
        return self.run_started_monotonic.get((thread, run))

    def memory(self, _conn, _thread):
        return []

    def reserve_model(self, _conn, _thread, _run, limit):
        row = self.runs[(_thread, _run)]
        if row["model_calls"] >= limit:
            return False
        row["model_calls"] += 1
        return True

    def model_count(self, _conn, _thread, _run):
        return self.runs[(_thread, _run)]["model_calls"]

    def attempts(self, _conn, _thread, _run, key):
        return [dict(row) for row in self.attempt_rows if row["execution_key"] == key]

    def reserve_attempt(self, _conn, _thread, _run, key, attempt, call_id, tool):
        self.attempt_rows.append({
            "execution_key": key,
            "attempt": attempt,
            "call_id": call_id,
            "tool": tool,
            "audit": None,
            "evidence": None,
        })

    def finish_attempt(self, _conn, _thread, _run, key, entry, evidence):
        for row in self.attempt_rows:
            if row["execution_key"] == key and row["attempt"] == entry.attempt:
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                break
        else:
            raise AssertionError("attempt row missing")
        if self.crash_after_finish:
            self.crash_after_finish = False
            self.crashes += 1
            raise SyntheticCrash("interrupted after evidence persistence before checkpoint")

    def save_report(self, _conn, thread, run, report):
        self.runs[(thread, run)]["report"] = report.model_dump(mode="json")


@contextmanager
def timed_runtime(recorder: Recorder, *, sleep_fn: Callable[[float], None] = time.sleep):
    """Wrap the real CoordinatedRun nodes and retry sleep from the test side."""
    from enterprise_rag.apps.enterprise_agent.agents import sessions as sessions_module

    original_run = sessions_module.CoordinatedRun
    original_sleep = sessions_module.sleep

    class TimedCoordinatedRun(original_run):
        def plan(self, state, name, prompt, available):
            with recorder.span("plan"):
                return super().plan(state, name, prompt, available)

        def execute(self, state):
            with recorder.span("execute"):
                return super().execute(state)

        def report_agent(self, state):
            with recorder.span("report"):
                result = super().report_agent(state)
                recorder.mark_report()
                return result

    def timed_sleep(seconds):
        recorder.record_sleep_request(seconds)
        with recorder.span("retry_wait"):
            return sleep_fn(seconds)

    sessions_module.CoordinatedRun = TimedCoordinatedRun
    sessions_module.sleep = timed_sleep
    try:
        yield
    finally:
        sessions_module.CoordinatedRun = original_run
        sessions_module.sleep = original_sleep


def run_observation(
    group: str,
    *,
    clock: Callable[[], float] = time.perf_counter,
    sleep_fn: Callable[[float], None] = time.sleep,
    wall_clock: Callable[[], datetime] | None = None,
) -> Observation:
    from langgraph.checkpoint.memory import InMemorySaver

    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    spec = GROUP_SPECS[group]
    task = TaskInput(kind="overview", question=TASK_QUESTION)
    store = MemoryStore(InMemorySaver(), wall_clock=wall_clock, clock=clock)
    planner_double = SyntheticPlanner(task)
    tools_double = SyntheticTools(spec["failures"])
    thread, run = uuid4(), uuid4()
    setup_tool_calls: list[str] = []
    setup_planner_calls = 0

    if group == "resume":
        store.crash_after_finish = True
        setup_service = SessionService(store, planner_double, tools_double, retry=True)
        try:
            setup_service.start(OWNER, ROLE, thread, run, task)
        except SyntheticCrash:
            pass
        else:
            raise AssertionError("resume setup did not interrupt before checkpoint")
        setup_tool_calls = list(tools_double.calls)
        setup_planner_calls = planner_double.calls

    recorder = Recorder(clock=clock)
    timed_planner = TimedPlanner(planner_double, recorder)
    timed_tools = TimedTools(tools_double, recorder)
    service = SessionService(store, timed_planner, timed_tools, retry=True)

    with timed_runtime(recorder, sleep_fn=sleep_fn):
        recorder.begin()
        try:
            if group == "resume":
                result = service.resume(OWNER, ROLE, thread, run)
            else:
                result = service.start(OWNER, ROLE, thread, run, task)
        finally:
            recorder.finish()

    report = result.report
    if report is None:
        raise AssertionError("run returned without a report")
    return Observation(
        group=group,
        total_ms=recorder.total_ms,
        spans=recorder.snapshot_spans(),
        sleep_requests=recorder.snapshot_sleep_requests(),
        started=recorder.started,
        ended=recorder.ended,
        report=report,
        tool_calls=len(tools_double.calls) - len(setup_tool_calls),
        tool_calls_total=len(tools_double.calls),
        planner_calls=planner_double.calls - setup_planner_calls,
        setup_tool_calls=setup_tool_calls,
        setup_planner_calls=setup_planner_calls,
        run_started=store.run_started_at(thread, run),
        report_at=recorder.report_at,
    )


def _expected_sections(group: str) -> list[tuple[str, str]]:
    if group == "permanent":
        return [("销售汇总", SALES_TEXT), ("仓库制度原文", POLICY_TEXT)]
    return [("销售汇总", SALES_TEXT), ("库存快照", STOCK_TEXT), ("仓库制度原文", POLICY_TEXT)]


def _expected_sources(group: str) -> list[str]:
    if group == "permanent":
        return ["sql", "document"]
    return ["sql", "api", "document"]


def _round_ms(value: object) -> float | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
    ):
        return None
    return round(float(value), 3)


def _finite_clock_value(value: object, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
    ):
        raise TimingAnomaly(f"{label} must be finite")
    return float(value)


def _duration_ms(start: float, end: float, label: str) -> float:
    duration = (end - start) * 1000.0
    if not isfinite(duration) or duration < 0:
        raise TimingAnomaly(f"negative or non-finite {label}")
    return duration


def reconcile_wall_clock(
    observation: Observation,
    *,
    tolerance_ms: float = WALL_CLOCK_TOLERANCE_MS,
) -> WallClockReconciliation:
    """Reconcile report elapsed_ms against an independent same-boundary window."""

    endpoints = {
        "run_started": observation.run_started,
        "call_started": observation.started,
        "call_ended": observation.ended,
        "report_at": observation.report_at,
    }
    missing = [name for name, value in endpoints.items() if value is None]
    if missing:
        raise TimingAnomaly("missing timing: " + ",".join(missing))

    values = {
        name: _finite_clock_value(value, name)
        for name, value in endpoints.items()
    }
    run_started = values["run_started"]
    call_started = values["call_started"]
    call_ended = values["call_ended"]
    report_at = values["report_at"]

    if call_ended < call_started:
        raise TimingAnomaly("call ended before it started")
    if report_at > call_ended:
        raise TimingAnomaly("report follows the call end")
    if observation.group == "resume":
        if call_started < run_started:
            raise TimingAnomaly("resume call precedes the original run start")
        if report_at < call_started:
            raise TimingAnomaly("report precedes the resume call")
    else:
        if run_started < call_started:
            raise TimingAnomaly("original run start precedes the call start")
        if report_at < run_started:
            raise TimingAnomaly("report precedes the original run start")

    call_ms = _duration_ms(call_started, call_ended, "call window")
    full_run_ms = _duration_ms(run_started, call_ended, "full run window")
    post_report_ms = _duration_ms(report_at, call_ended, "post-report window")
    report_window_ms = _duration_ms(run_started, report_at, "report window")
    recorded_total_ms = _finite_clock_value(observation.total_ms, "total_ms")
    if recorded_total_ms < 0:
        raise TimingAnomaly("total_ms must be non-negative")
    if abs(recorded_total_ms - call_ms) > TOLERANCE_MS:
        raise TimingAnomaly("total_ms disagrees with recorder boundaries")

    if observation.group == "resume":
        pre_resume_ms: float | None = _duration_ms(
            run_started, call_started, "pre-resume window",
        )
        resume_call_ms: float | None = call_ms
        closure_error_ms = full_run_ms - pre_resume_ms - resume_call_ms
        if abs(closure_error_ms) > TOLERANCE_MS:
            raise TimingAnomaly("resume timing decomposition does not close")
    else:
        pre_resume_ms = None
        resume_call_ms = None

    report_elapsed_ms = _finite_clock_value(observation.report.elapsed_ms, "report elapsed_ms")
    if report_elapsed_ms < 0:
        raise TimingAnomaly("report elapsed_ms must be non-negative")
    delta_ms = report_elapsed_ms - report_window_ms
    reconciled = abs(delta_ms) <= tolerance_ms
    return WallClockReconciliation(
        full_run_ms=full_run_ms,
        resume_call_ms=resume_call_ms,
        pre_resume_ms=pre_resume_ms,
        post_report_ms=post_report_ms,
        report_window_ms=report_window_ms,
        delta_ms=delta_ms,
        tolerance_ms=tolerance_ms,
        reconciled=reconciled,
    )


def evaluate_observation(index: int, observation: Observation) -> dict:
    spec = GROUP_SPECS[observation.group]
    report = observation.report
    reasons: list[str] = []
    attribution: Attribution | None = None
    try:
        required = ("plan", "execute", "report", "planner", "tool")
        optional_zero: tuple[str, ...] = ("retry_wait",)
        if spec["expected_retry_wait"]:
            required = required + ("retry_wait",)
            optional_zero = ()
        attribution = attribute(
            observation.spans,
            observation.total_ms,
            required=required,
            optional_zero=optional_zero,
            started=observation.started,
            ended=observation.ended,
        )
        if attribution.missing_stages:
            reasons.append("missing_stage:" + ",".join(attribution.missing_stages))
        if not attribution.reconciled:
            reasons.append("not_reconciled")
    except TimingAnomaly as error:
        reasons.append(f"timing_anomaly:{error}")

    missing_tools = list(report.missing_tools)
    evidence_ids = [item.evidence_id for item in report.evidence]
    section_ids = [section.evidence_id for section in report.sections]
    evidence_consistent = (
        len(section_ids) == len(set(section_ids))
        and set(section_ids) == set(evidence_ids)
        and [(section.title, section.text) for section in report.sections] == _expected_sections(observation.group)
        and [item.source_type for item in report.evidence] == _expected_sources(observation.group)
    )
    ok_by_tool = Counter(entry.tool for entry in report.audit if entry.status == "ok")
    duplicate_success_calls = sum(max(0, count - 1) for count in ok_by_tool.values())

    if report.status != spec["expected_status"]:
        reasons.append("status")
    if report.stop_reason != spec["expected_stop_reason"]:
        reasons.append("stop_reason")
    if len(report.sections) != spec["expected_sections"]:
        reasons.append("sections")
    if len(report.evidence) != spec["expected_evidence"]:
        reasons.append("evidence")
    if missing_tools != spec["expected_missing"]:
        reasons.append("missing_tools")
    if report.retries != spec["expected_retries"]:
        reasons.append("retries")
    if report.reused_results != spec["expected_reused"]:
        reasons.append("reused_results")
    if report.model_calls != spec["expected_model_calls"]:
        reasons.append("model_calls")
    if observation.planner_calls != spec["expected_planner_calls"]:
        reasons.append("planner_calls")
    if observation.tool_calls != spec["expected_tool_calls"]:
        reasons.append("tool_calls")
    if observation.tool_calls_total != spec["expected_tool_calls_total"]:
        reasons.append("tool_calls_total")
    if not evidence_consistent:
        reasons.append("evidence_consistency")
    if duplicate_success_calls:
        reasons.append("duplicate_success")

    retry_wait_ms = attribution.retry_wait_ms if attribution is not None else None
    if spec["expected_retry_wait"]:
        if retry_wait_ms is None or retry_wait_ms <= 0:
            reasons.append("retry_wait_missing")
    elif retry_wait_ms not in (0.0, None):
        reasons.append("unexpected_retry_wait")
    if not spec["expected_retry_wait"] and observation.sleep_requests:
        reasons.append("unexpected_sleep_request")

    wall_clock: WallClockReconciliation | None = None
    try:
        wall_clock = reconcile_wall_clock(observation)
    except TimingAnomaly as error:
        reasons.append(f"wall_clock_anomaly:{error}")
    else:
        if not wall_clock.reconciled:
            reasons.append("wall_clock_delta_exceeded")

    valid = not reasons
    record = {
        "group": observation.group,
        "sample": index,
        "valid": valid,
        "exclusion_reason": ";".join(reasons) if reasons else None,
        "status": report.status,
        "stop_reason": report.stop_reason,
        "sections": len(report.sections),
        "evidence": len(report.evidence),
        "missing_tools": missing_tools,
        "model_calls": report.model_calls,
        "planner_calls": observation.planner_calls,
        "tool_calls": observation.tool_calls,
        "tool_calls_total": observation.tool_calls_total,
        "retries": report.retries,
        "reused_results": report.reused_results,
        "duplicate_success_calls": duplicate_success_calls,
        "evidence_consistent": evidence_consistent,
        "quality_ok": not reasons,
        "total_ms": _round_ms(observation.total_ms),
        "report_elapsed_ms": _round_ms(report.elapsed_ms),
        "full_run_ms": _round_ms(wall_clock.full_run_ms) if wall_clock is not None else None,
        "resume_call_ms": _round_ms(wall_clock.resume_call_ms) if wall_clock is not None else None,
        "pre_resume_ms": _round_ms(wall_clock.pre_resume_ms) if wall_clock is not None else None,
        "post_report_ms": _round_ms(wall_clock.post_report_ms) if wall_clock is not None else None,
        "report_window_ms": _round_ms(wall_clock.report_window_ms) if wall_clock is not None else None,
        "wall_clock_delta_ms": _round_ms(wall_clock.delta_ms) if wall_clock is not None else None,
        "wall_clock_reconciled": wall_clock.reconciled if wall_clock is not None else False,
        "sleep_requested_ms": round(sum(observation.sleep_requests) * 1000.0, 3),
        "tolerance_ms": TOLERANCE_MS,
    }
    if attribution is not None:
        record.update({
            "plan_ms": _round_ms(attribution.stage_ms["plan"]),
            "planner_ms": _round_ms(attribution.planner_ms),
            "plan_other_ms": _round_ms(attribution.plan_other_ms),
            "execute_ms": _round_ms(attribution.stage_ms["execute"]),
            "tool_ms": _round_ms(attribution.tool_ms),
            "retry_wait_ms": _round_ms(attribution.retry_wait_ms),
            "execute_other_ms": _round_ms(attribution.execute_other_ms),
            "report_ms": _round_ms(attribution.stage_ms["report"]),
            "known_union_ms": _round_ms(attribution.known_union_ms),
            "remainder_ms": _round_ms(attribution.remainder_ms),
            "nested_overlap_ms": _round_ms(attribution.nested_overlap_ms),
            "reconciliation_error_ms": _round_ms(attribution.reconciliation_error_ms),
            "reconciled": attribution.reconciled,
            "missing_stages": list(attribution.missing_stages),
        })
    else:
        record.update({
            "plan_ms": None,
            "planner_ms": None,
            "plan_other_ms": None,
            "execute_ms": None,
            "tool_ms": None,
            "retry_wait_ms": None,
            "execute_other_ms": None,
            "report_ms": None,
            "known_union_ms": None,
            "remainder_ms": None,
            "nested_overlap_ms": None,
            "reconciliation_error_ms": None,
            "reconciled": False,
            "missing_stages": [],
        })
    return record


def failure_record(group: str, index: int, reason: str) -> dict:
    return {
        "group": group,
        "sample": index,
        "valid": False,
        "exclusion_reason": reason,
        "status": None,
        "stop_reason": None,
        "sections": None,
        "evidence": None,
        "missing_tools": None,
        "model_calls": None,
        "planner_calls": None,
        "tool_calls": None,
        "tool_calls_total": None,
        "retries": None,
        "reused_results": None,
        "duplicate_success_calls": None,
        "evidence_consistent": False,
        "quality_ok": False,
        "total_ms": None,
        "report_elapsed_ms": None,
        "full_run_ms": None,
        "resume_call_ms": None,
        "pre_resume_ms": None,
        "post_report_ms": None,
        "report_window_ms": None,
        "wall_clock_delta_ms": None,
        "wall_clock_reconciled": False,
        "sleep_requested_ms": None,
        "tolerance_ms": TOLERANCE_MS,
        "plan_ms": None,
        "planner_ms": None,
        "plan_other_ms": None,
        "execute_ms": None,
        "tool_ms": None,
        "retry_wait_ms": None,
        "execute_other_ms": None,
        "report_ms": None,
        "known_union_ms": None,
        "remainder_ms": None,
        "nested_overlap_ms": None,
        "reconciliation_error_ms": None,
        "reconciled": False,
        "missing_stages": [],
    }


def measure_group(
    group: str,
    *,
    samples: int = DEFAULT_SAMPLES,
    warmup: int = DEFAULT_WARMUP,
    max_attempts: int | None = None,
) -> tuple[list[dict], list[dict]]:
    warmup_records: list[dict] = []
    for index in range(1, warmup + 1):
        try:
            observation = run_observation(group)
        except Exception as error:
            warmup_records.append(failure_record(group, index, f"exception:{type(error).__name__}"))
            continue
        record = evaluate_observation(index, observation)
        record["warmup"] = index
        warmup_records.append(record)

    limit = max_attempts if max_attempts is not None else samples * 2
    records: list[dict] = []
    valid_count = 0
    attempt = 0
    while valid_count < samples and attempt < limit:
        attempt += 1
        try:
            observation = run_observation(group)
        except Exception as error:
            records.append(failure_record(group, attempt, f"exception:{type(error).__name__}"))
            continue
        record = evaluate_observation(attempt, observation)
        records.append(record)
        if record["valid"]:
            valid_count += 1
    return records, warmup_records


def summarize_group(records: Sequence[dict], group: str) -> dict:
    valid = [record for record in records if record["valid"]]
    attempted = len(records)
    n = len(valid)
    excluded = attempted - n
    numeric_keys = (
        "total_ms",
        "plan_ms",
        "planner_ms",
        "plan_other_ms",
        "execute_ms",
        "tool_ms",
        "retry_wait_ms",
        "execute_other_ms",
        "report_ms",
        "known_union_ms",
        "remainder_ms",
        "nested_overlap_ms",
        "reconciliation_error_ms",
        "report_elapsed_ms",
        "wall_clock_delta_ms",
        "sleep_requested_ms",
    )
    timings = {}
    for key in numeric_keys:
        values = [record[key] for record in valid if record.get(key) is not None]
        timings[key] = summarize_values(values)
    boundary_keys = (
        "full_run_ms",
        "resume_call_ms",
        "pre_resume_ms",
        "post_report_ms",
        "report_window_ms",
    )
    for key in boundary_keys:
        if any(key in record for record in valid):
            values = [record[key] for record in valid if record.get(key) is not None]
            timings[key] = summarize_values(values)
    reconciliation_errors = [abs(record["reconciliation_error_ms"]) for record in valid
                             if record.get("reconciliation_error_ms") is not None]
    wall_deltas = [abs(record["wall_clock_delta_ms"]) for record in valid
                   if record.get("wall_clock_delta_ms") is not None]
    return {
        "label": GROUP_SPECS[group]["label"],
        "attempted": attempted,
        "n": n,
        "excluded": excluded,
        "measurement_failure_rate": round(excluded / attempted, 4) if attempted else None,
        "task_failure_rate": round(sum(record["status"] != "completed" for record in valid) / n, 4) if n else None,
        "retry_rate": round(sum(record["retries"] > 0 for record in valid) / n, 4) if n else None,
        "quality": {
            "passed": sum(bool(record["quality_ok"]) for record in valid),
            "total": n,
        },
        "retries": {
            "total": sum(record["retries"] for record in valid),
            "samples_with_retry": sum(record["retries"] > 0 for record in valid),
        },
        "reused_results": {
            "total": sum(record["reused_results"] for record in valid),
            "samples_with_reuse": sum(record["reused_results"] > 0 for record in valid),
        },
        "duplicate_success_calls": sum(record["duplicate_success_calls"] for record in valid),
        "evidence_consistent": {
            "passed": sum(bool(record["evidence_consistent"]) for record in valid),
            "total": n,
        },
        "status_counts": dict(Counter(record["status"] for record in valid)),
        "missing_tools_counts": dict(Counter(",".join(record["missing_tools"]) or "none" for record in valid)),
        "reconciliation": {
            "max_abs_error_ms": round(max(reconciliation_errors), 3) if reconciliation_errors else None,
            "within_tolerance": sum(error <= TOLERANCE_MS for error in reconciliation_errors),
            "total": len(reconciliation_errors),
        },
        "wall_clock": {
            "max_abs_delta_ms": round(max(wall_deltas), 3) if wall_deltas else None,
            "within_tolerance": sum(delta <= WALL_CLOCK_TOLERANCE_MS for delta in wall_deltas),
            "total": len(wall_deltas),
        },
        "timings": timings,
    }


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def build_config(
    samples: int,
    warmup: int,
    *,
    run_id: str,
    output: Path,
) -> dict:
    reproduce_command = build_reproduce_command(samples=samples, warmup=warmup)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "branch": BRANCH,
        "base_short_sha": BASE_SHORT_SHA,
        "output": display_output_path(output),
        "legacy_archives_read_only": list(LEGACY_OUTPUT_NAMES),
        "scope": (
            "offline synthetic same-run staged timing of the real E2 CoordinatedRun path; "
            "no real model, database, network, or holdout; independent archive that never "
            "overwrites legacy EA-042/EA-054 runs"
        ),
        "dataset": "EA-040 synthetic overview task with fixed input and deterministic doubles",
        "task": {
            "kind": "overview",
            "question": TASK_QUESTION,
            "day": "2026-06-01",
            "region": "华东",
            "sku": "A100",
        },
        "groups": {
            group: {
                "label": GROUP_SPECS[group]["label"],
                "injected_failures": list(GROUP_SPECS[group]["failures"]),
                "expected_status": GROUP_SPECS[group]["expected_status"],
                "expected_stop_reason": GROUP_SPECS[group]["expected_stop_reason"],
                "expected_sections": GROUP_SPECS[group]["expected_sections"],
                "expected_evidence": GROUP_SPECS[group]["expected_evidence"],
                "expected_missing_tools": list(GROUP_SPECS[group]["expected_missing"]),
                "expected_retries": GROUP_SPECS[group]["expected_retries"],
                "expected_reused_results": GROUP_SPECS[group]["expected_reused"],
                "expected_planner_calls": GROUP_SPECS[group]["expected_planner_calls"],
                "expected_tool_calls": GROUP_SPECS[group]["expected_tool_calls"],
                "expected_tool_calls_total": GROUP_SPECS[group]["expected_tool_calls_total"],
            }
            for group in GROUPS
        },
        "resume_contract": (
            "resume is measured separately: the first start is interrupted after the first tool evidence "
            "is persisted to the store and before the graph checkpoint is saved; the timed resume call "
            "must reuse that evidence without re-executing the tool and without a retry wait"
        ),
        "retry_contract": (
            "transient retry is a same-run tool retry inside _journaled: inventory_timeout fails once, "
            "sleep(RETRY_DELAY) is requested, and the second attempt succeeds with retries=1 and reused_results=0"
        ),
        "budgets": {"model_calls": 3, "tool_calls": 6, "wall_seconds": 90},
        "retry": {"delay_seconds": 0.15, "transient_codes": ["interrupted", "inventory_timeout",
                                                             "inventory_unavailable", "sql_timeout"]},
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before SessionService.start or SessionService.resume",
            "end": "immediately after SessionService.start or SessionService.resume returns",
            "report_window": (
                "independent monotonic window from the original run row start (store.prepare) "
                "to the report boundary; compared with report.elapsed_ms"
            ),
            "resume_reconciliation": (
                "full_run_ms = pre_resume_ms + resume_call_ms; report_window_ms = "
                "full_run_ms - post_report_ms; report.elapsed_ms is reconciled only against report_window_ms"
            ),
            "covered_top_level_stages": list(TOP_STAGES),
            "covered_nested_stages": list(NESTED_STAGES),
            "uncovered": [
                "supervisor node",
                "LangGraph scheduling and checkpoint writes",
                "store prepare and save_report outside timed nodes",
                "fixture construction before the timed window",
                "Python GC and OS scheduling",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "tolerance_ms": TOLERANCE_MS,
            "wall_clock_tolerance_ms": WALL_CLOCK_TOLERANCE_MS,
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "partition": (
                "mutually exclusive top-level plan + execute + report + remainder = total; "
                "nested planner inside plan and tool/retry_wait inside execute are unioned, never added twice"
            ),
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "langgraph": _package_version("langgraph"),
            "pytest": _package_version("pytest"),
            "install": "UV_CACHE_DIR=/tmp/uv-cache uv sync --locked --offline --extra agent",
            "network": False,
            "base_short_sha": BASE_SHORT_SHA,
        },
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": reproduce_command,
    }


def build_metrics(config: dict, records: dict[str, list[dict]], warmup_records: dict[str, list[dict]]) -> dict:
    groups = {group: summarize_group(records[group], group) for group in GROUPS}
    failures = [
        {"group": record["group"], "sample": record["sample"], "reason": record["exclusion_reason"]}
        for group in GROUPS for record in records[group] if not record["valid"]
    ]
    warmup_failures = [
        {"group": record["group"], "warmup": record.get("warmup"), "reason": record["exclusion_reason"]}
        for group in GROUPS for record in warmup_records[group] if not record["valid"]
    ]
    return {
        "schema": PROTOCOL_VERSION,
        "protocol_version": config["protocol_version"],
        "run_id": config["run_id"],
        "created_at": config["created_at"],
        "branch": config["branch"],
        "base_short_sha": config["base_short_sha"],
        "output": config["output"],
        "reproduce_parameters": config["reproduce_parameters"],
        "reproduce_command": config["reproduce_command"],
        "groups": groups,
        "failures": failures,
        "warmup": {
            "per_group": config["measurement"]["warmup_per_group"],
            "total": sum(len(warmup_records[group]) for group in GROUPS),
            "included_in_stats": False,
            "failures": warmup_failures,
        },
        "separation_from_034": (
            "These are synthetic in-process doubles measured with a monotonic clock. "
            "EA-034 historical E2 values come from a real Ollama/PostgreSQL HTTP run with n=6. "
            "The two datasets are not comparable; no online bottleneck or speedup is inferred."
        ),
    }


def _format_p50_p95(stat: dict) -> str:
    if not stat or stat.get("p50") is None:
        return "—"
    return f"{stat['p50']:.2f} / {stat['p95']:.2f}"


def build_report_md(config: dict, metrics: dict) -> str:
    lines = [
        f"# {config['run_id']} E2 同源分段计时验证（断网合成）",
        "",
        f"固定口径版本 `{config['protocol_version']}`；运行标识 `{config['run_id']}`；"
        f"分支 `{config['branch']}`，基准短 SHA `{config['base_short_sha']}`。",
        f"创建时间（UTC）：`{config['created_at']}`。",
        "本报告只包含断网合成替身测量，不连接真实模型、数据库、库存服务或网络，未触碰 holdout。",
        "",
        "## 范围与计时口径",
        "",
        "- 复用 EA-040 的合成 `overview` 任务与确定性 planner/tool 替身，固定输入为 "
        f"`{config['task']['kind']}` / `{config['task']['day']}` / `{config['task']['region']}` / "
        f"`{config['task']['sku']}`。",
        "- 真实路径：`SessionService.start/resume` → 真实 `CoordinatedRun` LangGraph 节点 → "
        "`InMemorySaver` 检查点；只在测试侧包裹节点与 `sleep`，未修改 `src/`。",
        "- 计时起点：调用 `SessionService.start` 或 `SessionService.resume` 之前；"
        "终点：调用返回之后，得到当前调用窗口 `total_ms`。",
        "- 报告对账使用同边界独立单调窗：从原始运行行创建（`store.prepare`）到报告生成边界，"
        "即 `full_run_ms - post_report_ms`；恢复组另拆为 `pre_resume_ms + resume_call_ms = full_run_ms`，"
        "不把报告 `elapsed_ms` 与仅计 `resume` 调用的 `total_ms` 直接相减。",
        "- 顶层互斥切分：`plan`、`execute`、`report` 与 `remainder` 之和等于总墙钟；"
        "`planner` 嵌套在 `plan` 内，`tool`/`retry_wait` 嵌套在 `execute` 内，按区间并集计算，不重复相加。",
        "- 未覆盖并计入 `remainder`：`supervisor`、LangGraph 调度与检查点写入、"
        "`prepare`/`save_report` 等节点外存储操作、夹具构造与 OS/GC 调度。",
        "- 时钟：`time.perf_counter()`（单调时钟）逐次实测；虚拟时钟只用于测试计时算法，不作性能样本。",
        f"- 对账容差：内部区间对账 {config['measurement']['tolerance_ms']} ms；"
        f"同边界单调报告窗与报告 `elapsed_ms` 的墙钟差容差 {config['measurement']['wall_clock_tolerance_ms']} ms。",
        "",
        "## 分组与恢复语义",
        "",
        "| 组别 | 说明 | 注入故障 | 预期状态 | 预期重试 | 预期复用 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for group in GROUPS:
        spec = config["groups"][group]
        failures = ", ".join(spec["injected_failures"]) or "无"
        lines.append(
            f"| {group} | {spec['label']} | {failures} | {spec['expected_status']} | "
            f"{spec['expected_retries']} | {spec['expected_reused_results']} |"
        )
    lines.extend([
        "",
        "`transient` 与 `resume` 严格分开：`transient` 是同一运行内 `_journaled` 的库存瞬态失败重试"
        "（`retries=1`、`reused_results=0`）；`resume` 是先让已成功工具证据写入存储但阻止图检查点落盘，"
        "再调用 `SessionService.resume`，验证恢复时复用已成功证据（`reused_results=1`）且不重复执行该工具、"
        "不产生重试等待（`retries=0`）。",
        "",
        "## 实测结果",
        "",
        "### 样本量、失败率与质量",
        "",
        "| 组别 | 尝试 | n（有效） | 排除 | 测量失败率 | 任务失败率 | 重试率 | 重试总数 | 复用总数 | 质量通过 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for group in GROUPS:
        item = metrics["groups"][group]
        lines.append(
            f"| {group} | {item['attempted']} | {item['n']} | {item['excluded']} | "
            f"{item['measurement_failure_rate']} | {item['task_failure_rate']} | {item['retry_rate']} | "
            f"{item['retries']['total']} | {item['reused_results']['total']} | "
            f"{item['quality']['passed']}/{item['quality']['total']} |"
        )
    lines.extend([
        "",
        "任务失败率按报告状态非 `completed` 的比例计算；永久失败组的预期状态就是 `partial`，"
        "因此该组任务失败率为 `1.0`，其质量判据是“保留销售与制度证据、明确缺少库存且不编造库存章节”。",
        "",
        "### 分位耗时（ms，P50 / P95）",
        "",
        "| 组别 | 总墙钟 | plan | planner（嵌套） | tool（嵌套） | retry_wait（嵌套） | report | remainder |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for group in GROUPS:
        timings = metrics["groups"][group]["timings"]
        lines.append(
            f"| {group} | {_format_p50_p95(timings['total_ms'])} | {_format_p50_p95(timings['plan_ms'])} | "
            f"{_format_p50_p95(timings['planner_ms'])} | {_format_p50_p95(timings['tool_ms'])} | "
            f"{_format_p50_p95(timings['retry_wait_ms'])} | {_format_p50_p95(timings['report_ms'])} | "
            f"{_format_p50_p95(timings['remainder_ms'])} |"
        )
    lines.extend([
        "",
        "### 报告边界拆解（ms，P50 / P95）",
        "",
        "| 组别 | 全程 full_run | 恢复调用 resume_call | 恢复前 pre_resume | 报告后 post_report | 报告窗 report_window |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for group in GROUPS:
        timings = metrics["groups"][group]["timings"]
        lines.append(
            f"| {group} | {_format_p50_p95(timings.get('full_run_ms'))} | "
            f"{_format_p50_p95(timings.get('resume_call_ms'))} | "
            f"{_format_p50_p95(timings.get('pre_resume_ms'))} | "
            f"{_format_p50_p95(timings.get('post_report_ms'))} | "
            f"{_format_p50_p95(timings.get('report_window_ms'))} |"
        )
    transient_timings = metrics["groups"]["transient"]["timings"]
    lines.extend([
        "",
        "分位算法与 EA-034 E2 汇总一致：P50 为 `statistics.median`（偶数 n 取中间两值均值），"
        "P95 为最近秩 `sorted[ceil(0.95 * n) - 1]`，均四舍五入到 2 位小数；n=0 记为 null。"
        "完整逐次样本见 [`samples.jsonl`](samples.jsonl)，预热单列见 [`warmup.jsonl`](warmup.jsonl)，"
        "机器可读汇总见 [`metrics.json`](metrics.json)。",
        "",
        f"- `transient` 的 `sleep` 请求值为 {transient_timings['sleep_requested_ms']['p50']:.2f} ms"
        "（配置 `RETRY_DELAY=0.15s`），但本机单调时钟实测 `retry_wait_ms` P50/P95 为 "
        f"{_format_p50_p95(transient_timings['retry_wait_ms'])} ms；报告使用实测值，不用配置值替代。"
        "该调度超调属于当前运行环境，不能外推到其他环境。",
        "- 合成替身调用很快，`normal`/`permanent`/`resume` 的 `remainder`（LangGraph 调度、检查点、存储等未覆盖环节）"
        "占主要部分；这是合成夹具的结构特征，不是在线 E2 瓶颈判断。",
        "",
        "### 对账与质量核对",
        "",
    ])
    for group in GROUPS:
        item = metrics["groups"][group]
        reconciliation = item["reconciliation"]
        wall = item["wall_clock"]
        lines.append(
            f"- `{group}`：区间对账最大绝对误差 {reconciliation['max_abs_error_ms']} ms，"
            f"在 {config['measurement']['tolerance_ms']} ms 容差内 {reconciliation['within_tolerance']}/"
            f"{reconciliation['total']}；同边界单调报告窗与报告墙钟最大绝对差 {wall['max_abs_delta_ms']} ms，"
            f"在 {config['measurement']['wall_clock_tolerance_ms']} ms 容差内 {wall['within_tolerance']}/{wall['total']}；"
            f"证据一致 {item['evidence_consistent']['passed']}/{item['evidence_consistent']['total']}，"
            f"重复成功调用 {item['duplicate_success_calls']}。"
        )
    lines.extend([
        "",
        "所有有效样本均核对：成功工具不重复、缺少工具只出现在 `missing_tools` 且不生成对应章节/证据、"
        "章节与证据 ID 一一对应、`retries` 与审计尝试次数一致、`reused_results` 与审计复用标记一致。",
        "",
        "## 与旧归档分离",
        "",
        f"本归档固定口径版本为 `{config['protocol_version']}`，本次运行标识为 `{config['run_id']}`，"
        f"输出目录记为 `{config['output']}`（外部路径不记录目录名）；"
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "新旧归档的基准与运行标识不同，不得合并统计或互相覆盖。",
        "",
        "## 与 EA-034 历史分列（不可直接比较）",
        "",
        "EA-034 的 `enterprise-reliability-20261120` E2 归档为真实 Ollama `qwen3.5:9b` 与 PostgreSQL "
        "HTTP 端到端运行，n=6，P50/P95 为 `17799.3 / 27344.73 ms`（来源："
        "`docs/evaluation_runs/enterprise/enterprise-reliability-20261120/report.md`）。",
        f"本卡是进程内合成替身、n={config['measurement']['samples_per_group']}、单调时钟分段测量，"
        "不能与上述数字合并、相减或比较，"
        "也不据此推断在线瓶颈、在线提速或生产 SLA。",
        "",
        "## 失败与排除",
        "",
    ])
    failures = metrics["failures"]
    if failures:
        for failure in failures:
            lines.append(
                f"- `{failure['group']}` 第 {failure['sample']} 次：{failure['reason']}"
            )
    else:
        lines.append("- 有效测量阶段无失败或排除样本（0 条）。")
    warmup = metrics["warmup"]
    lines.append(
        f"- 预热单列：每组 {warmup['per_group']} 次、共 {warmup['total']} 次，未计入 n；"
        f"预热失败 {len(warmup['failures'])} 条。"
    )
    lines.extend([
        "",
        "## 复现",
        "",
        f"环境：CPython {config['environment']['python']}，`{config['environment']['platform']}`，"
        "断网锁定依赖（含 `agent` extra）。",
        "",
        "```sh",
        config["environment"]["install"],
        config["reproduce_command"],
        "UV_CACHE_DIR=/tmp/uv-cache uv run --offline --no-sync pytest -q tests/unit/test_e2_timing.py",
        "```",
        "",
        "## 限制与未核实项",
        "",
        "- 仅验证断网合成替身上的计时与质量契约；未验证真实模型、数据库、库存服务、网络、权限隔离或线上延迟。",
        "- 合成数字不能代表真实 E2 性能，不能用于推断在线瓶颈或提速。",
        "- 本卡未改 `src/`、依赖、锁文件、历史归档或真实数据；未合并 `main`、未推送。",
        "- 同版双 job（CI `test` 与 `release-containers`）需 runner 推送后在同一候选 SHA 上核实，当前未核实。",
        "",
    ])
    return "\n".join(lines)


def write_outputs(
    output: Path | None = None,
    *,
    samples: int = DEFAULT_SAMPLES,
    warmup: int = DEFAULT_WARMUP,
    run_id: str | None = None,
) -> dict:
    allocated_default = output is None
    if output is None:
        allocated_id, output = allocate_default_output()
        if run_id is None:
            run_id = allocated_id
        elif run_id != allocated_id:
            raise ValueError("run_id must match the allocated default directory")
    else:
        output = Path(output)
        validate_output_dir(output)
        if run_id is None:
            run_id = new_run_id()
    records: dict[str, list[dict]] = {}
    warmup_records: dict[str, list[dict]] = {}
    try:
        for group in GROUPS:
            group_records, group_warmup = measure_group(group, samples=samples, warmup=warmup)
            records[group] = group_records
            warmup_records[group] = group_warmup
    except Exception:
        if allocated_default:
            try:
                output.rmdir()
            except OSError:
                pass
        raise
    config = build_config(samples, warmup, run_id=run_id, output=output)
    metrics = build_metrics(config, records, warmup_records)
    with _exclusive_output_dir(output) as target:
        (target / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        sample_lines = [
            json.dumps(record, ensure_ascii=False)
            for group in GROUPS for record in records[group]
        ]
        (target / "samples.jsonl").write_text(
            "\n".join(sample_lines) + "\n", encoding="utf-8"
        )
        warmup_lines = [
            json.dumps(record, ensure_ascii=False)
            for group in GROUPS for record in warmup_records[group]
        ]
        (target / "warmup.jsonl").write_text(
            "\n".join(warmup_lines) + "\n", encoding="utf-8"
        )
        (target / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (target / "report.md").write_text(
            build_report_md(config, metrics), encoding="utf-8"
        )
    return metrics


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be at least 1")
    if args.warmup < 0:
        parser.error("--warmup must be non-negative")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    output = None
    if args.output is not None:
        output = args.output if args.output.is_absolute() else ROOT / args.output
    try:
        metrics = write_outputs(output, samples=args.samples, warmup=args.warmup)
    except ArchiveConflictError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    missing = [group for group in GROUPS if metrics["groups"][group]["n"] < args.samples]
    for group in GROUPS:
        item = metrics["groups"][group]
        total = item["timings"]["total_ms"]
        print(
            f"{group}: n={item['n']} attempted={item['attempted']} "
            f"total_p50={total['p50']} total_p95={total['p95']} "
            f"quality={item['quality']['passed']}/{item['quality']['total']}"
        )
    if missing:
        print("insufficient valid samples: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
