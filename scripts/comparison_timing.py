"""Offline AppTest timing for sales comparison reruns.

The measurement reuses EA-052/EA-053 synthetic report data through the real
Streamlit workbench and an in-process fake HTTP transport. It does not use a
browser, network, database, model, or holdout data. The recorded numbers only
describe this synthetic AppTest environment and must not be used as a
production bottleneck claim. Each run writes to an independent archive
directory and refuses to overwrite legacy EA-042/EA-054 archives or any
populated target.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import time
from typing import Callable, Sequence
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx
from streamlit.testing.v1 import AppTest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.agents.state_store import SessionRun
from enterprise_rag.apps.enterprise_agent.contracts import SalesData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/unit"))

from test_sales_comparison import (  # noqa: E402
    _comparison_box,
    _sales_run,
    _select_comparison,
    _select_current_run,
)
from test_workbench_evidence import (  # noqa: E402
    ANALYST_TOKEN,
    APP,
    ENDPOINT,
    FakeWorkbenchAPI,
    _rendered_text,
)

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-057f-comparison-timing-v1"
RUN_ID_PREFIX = "ea-057f-comparison-timing"
BRANCH = "sol/ea-057f-timing-archive"
BASE_SHORT_SHA = "0e02e0a7"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
)
THREAD_ID = "thread-demo"
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
GROUPS = ("h3-success", "h3-partial", "h25-success", "h25-partial")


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
    if (
        isinstance(samples, bool)
        or not isinstance(samples, int)
        or samples < DEFAULT_SAMPLES
    ):
        raise ValueError(f"samples must be at least {DEFAULT_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache2 uv run --offline --no-sync "
        "python scripts/comparison_timing.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = _normalized_path(Path(output))
    try:
        return resolved.relative_to(_normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


SUCCESS_CAPTION = "比较口径：同地区 华东 · 2026-06-01 → 2026-06-02（后日减前日）。"
SUCCESS_DIFFERENCE = "差额（后日−前日）：订单笔数 -1 笔 · 件数 -8 件 · 金额 -¥850.00"
PARTIAL_REFUSAL = (
    "销售报告比较：不出差额（另一条记录：已取得部分结果（缺少依据：库存快照））。"
)
PARTIAL_REASON = "已取得部分结果（缺少依据：库存快照）"

GROUP_SPECS = {
    "h3-success": {
        "history_records": 3,
        "interaction": "success",
        "target_index": 1,
    },
    "h3-partial": {
        "history_records": 3,
        "interaction": "partial",
        "target_index": 2,
    },
    "h25-success": {
        "history_records": 25,
        "interaction": "success",
        "target_index": 1,
    },
    "h25-partial": {
        "history_records": 25,
        "interaction": "partial",
        "target_index": 2,
    },
}

QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

HISTORY_PAYLOAD_DEFINITION = (
    "byte length of the fake GET /agent/threads/thread-demo/runs response body: "
    "compact UTF-8 JSON (json.dumps(..., ensure_ascii=False, separators=(',', ':'))), "
    "including the complete 3- or 25-record history list"
)

TIMED_REQUESTS_DEFINITION = (
    "requests made from immediately before selectbox.select(target).run() through the "
    "AppTest rerun return; validation, selection clearing, and setup are excluded"
)

EXPECTED_TIMED_REQUESTS = [
    "GET /agent/session",
    "GET /agent/threads",
    "GET /agent/threads/thread-demo/runs",
]


@dataclass(frozen=True)
class TimedCall:
    duration_ms: float
    error: Exception | None = None


@dataclass
class GroupEnvironment:
    group: str
    history_records: int
    history_payload_bytes: int
    current_id: str
    target_id: str
    interaction: str
    fake: "RecordingFakeWorkbenchAPI"
    app: AppTest
    setup_request_count: int


class RecordingFakeWorkbenchAPI(FakeWorkbenchAPI):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.history_response_bytes: list[int] = []

    def __call__(self, method, url, **kwargs):
        response = super().__call__(method, url, **kwargs)
        path = str(url).removeprefix(ENDPOINT)
        if method == "GET" and path.endswith("/runs"):
            self.history_response_bytes.append(len(response.content))
        return response


def execute_timed(
    action: Callable[[], object],
    clock: Callable[[], float] = time.perf_counter,
) -> TimedCall:
    started = clock()
    error: Exception | None = None
    try:
        action()
    except Exception as exc:
        error = exc
    finally:
        ended = clock()
    return TimedCall((ended - started) * 1000.0, error)


def valid_duration_ms(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def percentile_p50(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(statistics.median(values), 2)


def percentile_p95(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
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


def balanced_order(groups: Sequence[str], rounds: int) -> list[tuple[int, int, str]]:
    if rounds < 0:
        raise ValueError("rounds must be non-negative")
    if not groups:
        return []
    ordered: list[tuple[int, int, str]] = []
    for round_index in range(rounds):
        shift = round_index % len(groups)
        for offset in range(len(groups)):
            ordered.append((
                round_index + 1,
                offset + 1,
                groups[(shift + offset) % len(groups)],
            ))
    return ordered


def business_side_effects(requests: Sequence[tuple[str, str]]) -> list[str]:
    return [
        f"{method} {path}"
        for method, path in requests
        if method != "GET"
        or path.startswith("/agent/tasks")
        or path.endswith("/resume")
        or path == "/agent/memories"
        or path.startswith("/agent/sources/")
    ]


def unselected_clean(text: str) -> bool:
    return "差额（后日−前日）" not in text and "销售报告比较：不出差额" not in text


def evaluate_text(interaction: str, text: str) -> tuple[bool, bool]:
    if interaction == "success":
        expected = (
            SUCCESS_CAPTION in text
            and SUCCESS_DIFFERENCE in text
            and "销售报告比较：不出差额" not in text
        )
        stale = "销售报告比较：不出差额" in text
        return expected, stale
    if interaction == "partial":
        expected = PARTIAL_REFUSAL in text and "差额（后日−前日）" not in text
        stale = "差额（后日−前日）" in text
        return expected, stale
    raise ValueError(f"unknown interaction: {interaction}")


def _run_id(label: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"https://ea-057.invalid/{label}"))


def _production_run(
    label: str,
    *,
    index: int,
    day: str,
    region: str,
    order_count: int,
    units: int,
    revenue_cents: int,
    status: str = "completed",
    missing_tools: Sequence[str] = (),
) -> dict:
    run_id = _run_id(label)
    evidence_id = f"ev-sales-{index:02d}"
    run = _sales_run(
        run_id,
        day=day,
        region=region,
        order_count=order_count,
        units=units,
        revenue_cents=revenue_cents,
        evidence_id=evidence_id,
    )
    run["started_at"] = (
        datetime(2026, 6, 2, 12, 0, tzinfo=timezone.utc) - timedelta(minutes=index)
    ).isoformat()
    report = run["report"]
    report["status"] = status
    report["stop_reason"] = "done" if status == "completed" else "missing_evidence"
    report["missing_tools"] = list(missing_tools)
    report["audit"] = [{
        "call_id": f"call-{index:02d}",
        "tool": "sales_summary",
        "status": "ok",
        "code": "ok",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
        "attempt": 1,
        "reused": False,
    }]
    SessionRun.model_validate(run)
    return run


def build_history(size: int) -> list[dict]:
    if size not in {3, 25}:
        raise ValueError("history size must be 3 or 25")
    specs = [
        ("current", "2026-06-01", "华东", 2, 12, 145000, "completed", ()),
        ("success", "2026-06-02", "华东", 1, 4, 60000, "completed", ()),
        ("partial", "2026-06-02", "华东", 1, 4, 60000, "partial", ("inventory_status",)),
    ]
    history: list[dict] = []
    for index, (name, day, region, orders, units, revenue, status, missing) in enumerate(specs):
        history.append(_production_run(
            f"h{size}-{name}",
            index=index,
            day=day,
            region=region,
            order_count=orders,
            units=units,
            revenue_cents=revenue,
            status=status,
            missing_tools=missing,
        ))
    for filler_index in range(size - len(history)):
        index = len(history)
        units = 2 + (filler_index % 7)
        history.append(_production_run(
            f"h{size}-filler-{filler_index:02d}",
            index=index,
            day="2026-06-01" if filler_index % 2 == 0 else "2026-06-02",
            region="华南" if filler_index % 3 == 0 else "华东",
            order_count=1 + (filler_index % 3),
            units=units,
            revenue_cents=units * (10000 + (filler_index % 5) * 500),
        ))
    return history


def validate_history(history: Sequence[dict], size: int) -> None:
    if len(history) != size:
        raise AssertionError(f"expected {size} history records, got {len(history)}")
    identifiers = [run["run_id"] for run in history]
    if len(set(identifiers)) != size:
        raise AssertionError("history run identifiers are not unique")
    if list(history) != sorted(history, key=lambda row: row["started_at"], reverse=True):
        raise AssertionError("history is not in production descending order")
    for index, run in enumerate(history):
        SessionRun.model_validate(run)
        sql_items = [
            item for item in run["report"]["evidence"]
            if item.get("source_type") == "sql"
        ]
        if len(sql_items) != 1:
            raise AssertionError(f"history record {index} lacks one sales evidence item")
        data = SalesData.model_validate(sql_items[0]["data"])
        if sql_items[0]["content_hash"] != content_digest(data):
            raise AssertionError(f"history record {index} has an invalid evidence digest")
        record, reason = workbench_ui._sales_record_from_run(run)
        if index == 2:
            if record is not None or reason != PARTIAL_REASON:
                raise AssertionError("partial target did not preserve the expected refusal")
        elif record is None:
            raise AssertionError(f"completed history record {index} is invalid: {reason}")
    success = workbench_ui._sales_comparison(history[0], history[1])
    if success.get("status") != "ready" or success.get("difference") != {
        "order_count": -1,
        "units": -8,
        "revenue_cents": -85000,
        "revenue_yuan": "-¥850.00",
    }:
        raise AssertionError("same-region success target did not produce the expected difference")
    partial = workbench_ui._sales_comparison(history[0], history[2])
    if partial != {"status": "unavailable", "reason": f"另一条记录：{PARTIAL_REASON}"}:
        raise AssertionError("partial target did not produce the expected refusal")


def compact_history_bytes(history: Sequence[dict]) -> int:
    return len(json.dumps(history, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


@contextmanager
def api_endpoint():
    previous = os.environ.get("ENTERPRISE_AGENT_API_URL")
    os.environ["ENTERPRISE_AGENT_API_URL"] = ENDPOINT
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("ENTERPRISE_AGENT_API_URL", None)
        else:
            os.environ["ENTERPRISE_AGENT_API_URL"] = previous


@contextmanager
def fake_transport(fake: RecordingFakeWorkbenchAPI):
    original = httpx.Client.request
    httpx.Client.request = fake
    try:
        yield
    finally:
        httpx.Client.request = original


def _open_analyst_app(fake: RecordingFakeWorkbenchAPI) -> AppTest:
    with fake_transport(fake):
        app = AppTest.from_file(str(APP)).run()
        app.text_input[0].input(ANALYST_TOKEN).run()
    if app.exception or app.error:
        raise AssertionError("initial AppTest run reported an exception or error")
    return app


def _current_run_box(app: AppTest):
    return next(box for box in app.selectbox if box.label == "会话记录")


def prepare_group(group: str) -> GroupEnvironment:
    spec = GROUP_SPECS[group]
    history = build_history(spec["history_records"])
    validate_history(history, spec["history_records"])
    fake = RecordingFakeWorkbenchAPI(threads_enabled=True, runs={THREAD_ID: history})
    app = _open_analyst_app(fake)
    current_id = history[0]["run_id"]
    target_id = history[spec["target_index"]]["run_id"]
    if _current_run_box(app).value != current_id:
        raise AssertionError("fixed current report was not selected after setup")
    if _comparison_box(app).value is not None:
        raise AssertionError("comparison selection was not empty after setup")
    if not unselected_clean(_rendered_text(app)):
        raise AssertionError("unselected comparison rendered stale output")
    if not fake.history_response_bytes:
        raise AssertionError("history response was not observed during setup")
    actual_bytes = fake.history_response_bytes[-1]
    expected_bytes = compact_history_bytes(history)
    if actual_bytes != expected_bytes:
        raise AssertionError(
            f"history payload byte mismatch: response={actual_bytes}, compact={expected_bytes}"
        )
    return GroupEnvironment(
        group=group,
        history_records=spec["history_records"],
        history_payload_bytes=actual_bytes,
        current_id=current_id,
        target_id=target_id,
        interaction=spec["interaction"],
        fake=fake,
        app=app,
        setup_request_count=len(fake.requests),
    )


def app_is_ready(env: GroupEnvironment) -> bool:
    try:
        if env.app.exception or env.app.error:
            return False
        if _current_run_box(env.app).value != env.current_id:
            return False
        if _comparison_box(env.app).value is not None:
            return False
        return unselected_clean(_rendered_text(env.app))
    except Exception:
        return False


def _element_count(elements) -> int:
    try:
        return len(elements)
    except TypeError:
        return 1 if elements else 0


def _clear_selection(env: GroupEnvironment) -> tuple[str | None, int]:
    before = len(env.fake.requests)
    try:
        _select_current_run(env.app, env.target_id)
        _select_current_run(env.app, env.current_id)
        if env.app.exception or env.app.error:
            return "clear_app_error", len(env.fake.requests) - before
        if _comparison_box(env.app).value is not None:
            return "clear_selection_failed", len(env.fake.requests) - before
        if not unselected_clean(_rendered_text(env.app)):
            return "clear_stale_output", len(env.fake.requests) - before
    except Exception as exc:
        return f"clear_exception:{type(exc).__name__}", len(env.fake.requests) - before
    return None, len(env.fake.requests) - before


def measure_group_once(
    env: GroupEnvironment,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    with fake_transport(env.fake):
        before_text = _rendered_text(env.app)
        before_unselected = _comparison_box(env.app).value is None
        before_clean = unselected_clean(before_text)
        current_before = _current_run_box(env.app).value == env.current_id
        history_before = tuple(row["run_id"] for row in env.fake.runs[THREAD_ID])
        requests_before = len(env.fake.requests)
        timed = execute_timed(
            lambda: _select_comparison(env.app, env.target_id),
            clock,
        )
        requests_after_timed = len(env.fake.requests)
        timed_requests = env.fake.requests[requests_before:requests_after_timed]
        reasons: list[str] = []
        if timed.error is not None:
            reasons.append(f"action_exception:{type(timed.error).__name__}")
        if env.app.exception:
            reasons.append("app_exception")
        if env.app.error:
            reasons.append("app_error")
        try:
            selected_target = _comparison_box(env.app).value == env.target_id
        except Exception:
            selected_target = False
        try:
            current_after = _current_run_box(env.app).value == env.current_id
        except Exception:
            current_after = False
        try:
            after_text = _rendered_text(env.app)
        except Exception as exc:
            after_text = ""
            reasons.append(f"render_exception:{type(exc).__name__}")
        expected_result, stale_after = evaluate_text(env.interaction, after_text)
        no_stale_output = before_clean and not stale_after
        if not before_unselected:
            reasons.append("not_unselected_before")
        if not before_clean:
            reasons.append("stale_output_before")
        if not current_before:
            reasons.append("current_run_not_fixed_before")
        if not selected_target:
            reasons.append("selection_not_applied")
        if not current_after:
            reasons.append("current_run_changed")
        if not expected_result:
            reasons.append("unexpected_result")
        if stale_after:
            reasons.append("stale_output_after")
        duration_ms = timed.duration_ms
        if not valid_duration_ms(duration_ms):
            reasons.append("invalid_duration")
        business_before_clear = business_side_effects(env.fake.requests)
        if business_before_clear:
            reasons.append("business_write_or_reexecution")
        history_after = tuple(row["run_id"] for row in env.fake.runs[THREAD_ID])
        history_unchanged = history_after == history_before
        if not history_unchanged:
            reasons.append("history_changed")
        clear_error, clear_request_count = _clear_selection(env)
        if clear_error is not None:
            reasons.append(clear_error)
        business_after_clear = business_side_effects(env.fake.requests)
        if business_after_clear and "business_write_or_reexecution" not in reasons:
            reasons.append("business_write_or_reexecution")
        record = {
            "group": env.group,
            "history_records": env.history_records,
            "history_payload_bytes": env.history_payload_bytes,
            "duration_ms": round(duration_ms, 6) if valid_duration_ms(duration_ms) else None,
            "valid": not reasons,
            "exclusion_reason": ";".join(reasons) if reasons else None,
            "before_unselected": before_unselected,
            "before_clean": before_clean,
            "current_fixed_before": current_before,
            "selected_target": selected_target,
            "current_fixed_after": current_after,
            "expected_result": expected_result,
            "no_stale_output": no_stale_output,
            "app_exception_count": _element_count(env.app.exception),
            "app_error_count": _element_count(env.app.error),
            "business_side_effect_count": len(business_after_clear),
            "timed_request_count": len(timed_requests),
            "timed_requests": [f"{method} {path}" for method, path in timed_requests],
            "clear_request_count": clear_request_count,
            "run_count_before": len(history_before),
            "run_count_after": len(history_after),
            "history_unchanged": history_unchanged,
        }
    return record


def failure_record(group: str, *, phase: str, index: int, reason: str) -> dict:
    spec = GROUP_SPECS[group]
    return {
        "phase": phase,
        "group": group,
        "sample": index,
        "history_records": spec["history_records"],
        "history_payload_bytes": None,
        "duration_ms": None,
        "valid": False,
        "exclusion_reason": reason,
        "before_unselected": False,
        "before_clean": False,
        "current_fixed_before": False,
        "selected_target": False,
        "current_fixed_after": False,
        "expected_result": False,
        "no_stale_output": False,
        "app_exception_count": None,
        "app_error_count": None,
        "business_side_effect_count": None,
        "timed_request_count": None,
        "timed_requests": [],
        "clear_request_count": None,
        "run_count_before": None,
        "run_count_after": None,
        "history_unchanged": False,
    }


def run_measurement(
    samples: int = DEFAULT_SAMPLES,
    warmup: int = DEFAULT_WARMUP,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[dict[str, list[dict]], dict[str, list[dict]], dict[str, dict]]:
    if samples < 0 or warmup < 0:
        raise ValueError("samples and warmup must be non-negative")
    records = {group: [] for group in GROUPS}
    warmup_records = {group: [] for group in GROUPS}
    environments: dict[str, GroupEnvironment] = {}
    metadata: dict[str, dict] = {}
    with api_endpoint():
        for group in GROUPS:
            try:
                env = prepare_group(group)
            except Exception as exc:
                metadata[group] = {
                    "history_records": GROUP_SPECS[group]["history_records"],
                    "history_payload_bytes": None,
                    "setup_request_count": None,
                }
                continue
            environments[group] = env
            metadata[group] = {
                "history_records": env.history_records,
                "history_payload_bytes": env.history_payload_bytes,
                "setup_request_count": env.setup_request_count,
            }
        for round_index, position, group in balanced_order(GROUPS, warmup):
            index = len(warmup_records[group]) + 1
            env = environments.get(group)
            if env is None or not app_is_ready(env):
                try:
                    env = prepare_group(group)
                except Exception as exc:
                    record = failure_record(
                        group, phase="warmup", index=index,
                        reason=f"setup_exception:{type(exc).__name__}",
                    )
                    record.update({"warmup": round_index, "order_position": position})
                    warmup_records[group].append(record)
                    continue
                environments[group] = env
                metadata[group] = {
                    "history_records": env.history_records,
                    "history_payload_bytes": env.history_payload_bytes,
                    "setup_request_count": env.setup_request_count,
                }
            record = measure_group_once(env, clock)
            record.update({
                "phase": "warmup",
                "warmup": round_index,
                "sample": index,
                "order_position": position,
            })
            warmup_records[group].append(record)
            if not app_is_ready(env):
                try:
                    environments[group] = prepare_group(group)
                except Exception:
                    environments.pop(group, None)
        for round_index, position, group in balanced_order(GROUPS, samples):
            index = len(records[group]) + 1
            env = environments.get(group)
            if env is None or not app_is_ready(env):
                try:
                    env = prepare_group(group)
                except Exception as exc:
                    record = failure_record(
                        group, phase="measure", index=index,
                        reason=f"setup_exception:{type(exc).__name__}",
                    )
                    record.update({"round": round_index, "order_position": position})
                    records[group].append(record)
                    continue
                environments[group] = env
                metadata[group] = {
                    "history_records": env.history_records,
                    "history_payload_bytes": env.history_payload_bytes,
                    "setup_request_count": env.setup_request_count,
                }
            record = measure_group_once(env, clock)
            record.update({
                "phase": "measure",
                "round": round_index,
                "sample": index,
                "order_position": position,
            })
            records[group].append(record)
            if not app_is_ready(env):
                try:
                    environments[group] = prepare_group(group)
                except Exception:
                    environments.pop(group, None)
    return records, warmup_records, metadata


def summarize_group(records: Sequence[dict], group: str) -> dict:
    valid = [record for record in records if record["valid"]]
    durations = [
        record["duration_ms"] for record in valid
        if valid_duration_ms(record["duration_ms"])
    ]
    exclusions = Counter(
        record["exclusion_reason"] or "unknown"
        for record in records
        if not record["valid"]
    )
    timed_counts = [
        record["timed_request_count"] for record in valid
        if isinstance(record["timed_request_count"], int)
    ]
    history_records = next(
        (
            record.get("history_records") for record in records
            if record.get("history_records") is not None
        ),
        GROUP_SPECS[group]["history_records"],
    )
    history_payload_bytes = next(
        (
            record.get("history_payload_bytes") for record in records
            if record.get("history_payload_bytes") is not None
        ),
        None,
    )
    attempts = len(records)
    return {
        "group": group,
        "history_records": history_records,
        "history_payload_bytes": history_payload_bytes,
        "interaction": GROUP_SPECS[group]["interaction"],
        "attempts": attempts,
        "n": len(valid),
        "excluded": attempts - len(valid),
        "failure_rate": round((attempts - len(valid)) / attempts, 6) if attempts else 0.0,
        "exclusion_reasons": dict(sorted(exclusions.items())),
        "duration_ms": summarize_values(durations),
        "timed_request_count": {
            "min": min(timed_counts) if timed_counts else None,
            "max": max(timed_counts) if timed_counts else None,
            "total": sum(timed_counts),
        },
        "expected_result": sum(1 for record in valid if record.get("expected_result")),
        "no_stale_output": sum(1 for record in valid if record.get("no_stale_output")),
        "history_unchanged": sum(1 for record in valid if record.get("history_unchanged")),
        "no_business_side_effects": sum(
            1 for record in valid if record.get("business_side_effect_count") == 0
        ),
    }


def _package_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return None


def environment_info() -> dict:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "streamlit": _package_version("streamlit"),
        "httpx": _package_version("httpx"),
        "pytest": _package_version("pytest"),
        "install": "UV_CACHE_DIR=/tmp/uv-cache2 uv sync --locked --offline --extra agent",
        "network": False,
        "browser": "none (Streamlit AppTest)",
        "database": "none (in-memory FakeWorkbenchAPI)",
        "base_short_sha": BASE_SHORT_SHA,
    }


def build_config(
    *,
    samples: int,
    warmup: int,
    metadata: dict[str, dict],
    output: Path,
    run_id: str,
) -> dict:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "base_short_sha": BASE_SHORT_SHA,
        "branch": BRANCH,
        "legacy_archives_read_only": list(LEGACY_OUTPUT_NAMES),
        "groups": {
            group: {
                "history_records": metadata.get(group, {}).get(
                    "history_records", GROUP_SPECS[group]["history_records"]
                ),
                "history_payload_bytes": metadata.get(group, {}).get("history_payload_bytes"),
                "setup_request_count": metadata.get(group, {}).get("setup_request_count"),
                "interaction": GROUP_SPECS[group]["interaction"],
                "target": "same-region later completed report" if GROUP_SPECS[group]["interaction"] == "success" else "same-region partial report",
            }
            for group in GROUPS
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before comparison selectbox.select(target).run()",
            "end": "immediately after that AppTest rerun returns",
            "preparation_excluded": [
                "AppTest startup and token login",
                "history load and fixed current-report selection",
                "selection clearing by switching current run away and back",
                "validation and result inspection",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "order": "balanced rotation across four groups; each round rotates the starting group",
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "no_machine_duration_threshold": True,
            "history_payload_bytes_definition": HISTORY_PAYLOAD_DEFINITION,
            "timed_requests_definition": TIMED_REQUESTS_DEFINITION,
            "expected_timed_requests": EXPECTED_TIMED_REQUESTS,
            "timed_request_contract": "read-only GETs; no task submission, resume, memory write, or source fetch",
        },
        "environment": environment_info(),
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": build_reproduce_command(
            samples=samples,
            warmup=warmup,
        ),
        "output": display_output_path(output),
    }


def build_metrics(
    config: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
) -> dict:
    groups = {group: summarize_group(records[group], group) for group in GROUPS}
    warmup_groups = {
        group: summarize_group(warmup_records[group], group) for group in GROUPS
    }
    failures = [
        {"group": group, "sample": record.get("sample"), "reason": record["exclusion_reason"]}
        for group in GROUPS for record in records[group] if not record["valid"]
    ]
    warmup_failures = [
        {"group": group, "sample": record.get("sample"), "reason": record["exclusion_reason"]}
        for group in GROUPS for record in warmup_records[group] if not record["valid"]
    ]
    return {
        "schema": PROTOCOL_VERSION,
        "protocol_version": config["protocol_version"],
        "run_id": config["run_id"],
        "created_at": config["created_at"],
        "base_short_sha": config["base_short_sha"],
        "branch": config["branch"],
        "output": config["output"],
        "groups": groups,
        "warmup": {
            "per_group": config["measurement"]["warmup_per_group"],
            "total": sum(len(warmup_records[group]) for group in GROUPS),
            "included_in_stats": False,
            "groups": warmup_groups,
            "failures": warmup_failures,
        },
        "failures": failures,
        "quantile_algorithm": QUANTILE_ALGORITHM,
        "history_payload_bytes_definition": HISTORY_PAYLOAD_DEFINITION,
        "timed_requests_definition": TIMED_REQUESTS_DEFINITION,
        "environment": config["environment"],
        "reproduce_parameters": config["reproduce_parameters"],
        "reproduce_command": config["reproduce_command"],
    }


def _fmt(value: object) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def build_report_md(config: dict, metrics: dict) -> str:
    created = datetime.fromisoformat(config["created_at"]).astimezone(
        timezone(timedelta(hours=8))
    )
    lines = [
        f"# {config['run_id']} 比较界面重跑计时验证",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：更新离线测量脚本的默认输出与防覆盖校验，新增独立脱敏归档与交接；未修改产品代码、依赖、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "",
        "## 测量口径",
        "",
        f"- 时钟：`{config['measurement']['clock']}`。起点为显式 `selectbox.select(target).run()` 之前，终点为该次 AppTest 重跑返回之后。",
        "- 计时外：AppTest 启动、令牌登录、历史加载、固定当前报告、结果校验，以及通过切换当前记录再切回固定记录来清空比较选择。",
        "- 四组均从未选择开始；每组固定当前报告为 `2026-06-01 华东` 已完成报告。成功组目标为同地区 `2026-06-02 华东` 已完成报告；拒算组目标为同地区 `2026-06-02 华东` 部分报告（缺少库存快照依据，但销售证据摘要有效）。",
        "- 历史记录使用独立运行标识并通过 `SessionRun` 结构校验；销售证据 `content_hash` 与严格 `SalesData` 摘要一致；3 条与 25 条均按生产结构补齐。",
        f"- 历史载荷字节口径：{HISTORY_PAYLOAD_DEFINITION}。",
        f"- 请求口径：{TIMED_REQUESTS_DEFINITION}。当前预期为 `{', '.join(EXPECTED_TIMED_REQUESTS)}`，共 3 次只读 GET；同时核对无新增业务写入或重执。",
        "- 预热单独记录且不计入统计；有效样本按平衡轮转顺序交错执行。失败与排除均保留在逐次样本和汇总中，不静默剔除。",
        "- 不设置任何机器相关耗时门槛；本归档不用于推断真实浏览器、网络、数据库或线上瓶颈。",
        "",
        "## 有效样本汇总",
        "",
        "| 组别 | 历史条数 | 载荷字节 | 交互 | 尝试 | n（有效） | 排除 | 失败率 | P50 ms | P95 ms | 计时请求 min/max | 结果正确 | 无旧值 | 历史未变 | 无业务写入 |",
        "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        row = metrics["groups"][group]
        request_count = row["timed_request_count"]
        lines.append(
            f"| {group} | {row['history_records']} | {_fmt(row['history_payload_bytes'])} | "
            f"{row['interaction']} | {row['attempts']} | {row['n']} | {row['excluded']} | "
            f"{_fmt(row['failure_rate'])} | {_fmt(row['duration_ms']['p50'])} | "
            f"{_fmt(row['duration_ms']['p95'])} | {_fmt(request_count['min'])}/{_fmt(request_count['max'])} | "
            f"{row['expected_result']}/{row['n']} | {row['no_stale_output']}/{row['n']} | "
            f"{row['history_unchanged']}/{row['n']} | {row['no_business_side_effects']}/{row['n']} |"
        )
    lines.extend([
        "",
        "P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。",
        "",
        "## 预热（不计入有效统计）",
        "",
        "| 组别 | 尝试 | n（有效） | 排除 | 失败原因 |",
        "| --- | ---: | ---: | ---: | --- |",
    ])
    for group in GROUPS:
        row = metrics["warmup"]["groups"][group]
        reasons = "; ".join(f"{key}:{value}" for key, value in row["exclusion_reasons"].items()) or "—"
        lines.append(f"| {group} | {row['attempts']} | {row['n']} | {row['excluded']} | {reasons} |")
    lines.extend([
        "",
        "## 失败与排除",
        "",
    ])
    if metrics["failures"]:
        for failure in metrics["failures"]:
            lines.append(
                f"- 有效测量失败：`{failure['group']}` 第 {failure['sample']} 次：`{failure['reason']}`"
            )
    else:
        lines.append("- 有效测量阶段失败/排除：0 条。")
    if metrics["warmup"]["failures"]:
        for failure in metrics["warmup"]["failures"]:
            lines.append(
                f"- 预热失败：`{failure['group']}` 第 {failure['sample']} 次：`{failure['reason']}`"
            )
    else:
        lines.append("- 预热阶段失败/排除：0 条。")
    lines.extend([
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，Streamlit {config['environment']['streamlit']}，httpx {config['environment']['httpx']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用 in-process `FakeWorkbenchAPI` 与固定合成报告。",
        "",
        "```sh",
        config["environment"]["install"],
        config["reproduce_command"],
        "```",
        "",
        "逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。",
        "",
        "## 边界与未核实项",
        "",
        "- 仅验证 Streamlit AppTest 中从显式选择到本次重跑返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis 或生产环境延迟。",
        "- 历史载荷为 3 条与 25 条合成 `SessionRun` JSON；请求数为当前 UI 的只读 GET 计数，不代表线上流量。",
        "- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。",
    ])
    return "\n".join(lines) + "\n"


def write_archive(
    output: Path,
    *,
    config: dict,
    metrics: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
) -> None:
    with _exclusive_output_dir(output) as target:
        (target / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (target / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        samples = sorted(
            (record for group in GROUPS for record in records[group]),
            key=lambda record: (record.get("round", 0), record.get("order_position", 0)),
        )
        warmups = sorted(
            (record for group in GROUPS for record in warmup_records[group]),
            key=lambda record: (record.get("warmup", 0), record.get("order_position", 0)),
        )
        (target / "samples.jsonl").write_text(
            "".join(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                for record in samples
            ),
            encoding="utf-8",
        )
        (target / "warmup.jsonl").write_text(
            "".join(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                for record in warmups
            ),
            encoding="utf-8",
        )
        (target / "report.md").write_text(
            build_report_md(config, metrics), encoding="utf-8"
        )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    args = parser.parse_args(argv)
    if args.samples < DEFAULT_SAMPLES:
        parser.error("--samples must be at least 30")
    if args.warmup < 0:
        parser.error("--warmup must be non-negative")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    allocated_default = args.output is None
    if allocated_default:
        run_id, output = allocate_default_output()
    else:
        output = args.output if args.output.is_absolute() else ROOT / args.output
        try:
            validate_output_dir(output)
        except ArchiveConflictError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        run_id = new_run_id()
    try:
        records, warmup_records, metadata = run_measurement(args.samples, args.warmup)
        config = build_config(
            samples=args.samples,
            warmup=args.warmup,
            metadata=metadata,
            output=output,
            run_id=run_id,
        )
        metrics = build_metrics(config, records, warmup_records)
        write_archive(
            output,
            config=config,
            metrics=metrics,
            records=records,
            warmup_records=warmup_records,
        )
    except ArchiveConflictError as error:
        if allocated_default:
            try:
                output.rmdir()
            except OSError:
                pass
        print(f"error: {error}", file=sys.stderr)
        return 2
    except Exception:
        if allocated_default:
            try:
                output.rmdir()
            except OSError:
                pass
        raise
    print(json.dumps(metrics["groups"], ensure_ascii=False, indent=2))
    return 0 if not metrics["failures"] and not metrics["warmup"]["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
