"""EA-072 nested breakdown for overview second-round submit timing.

Builds on EA-071's offline AppTest harness and business validation. Within the
same sample, one monotonic clock measures three nested windows:

1. click -> AppTest rerun return (outer, ``duration_ms``);
2. the unique submit PUT in-process round-trip (middle,
   ``put_roundtrip_ms``);
3. the production retry ``sleep`` inside that PUT (inner,
   ``retry_sleep_actual_ms``, with the requested value recorded separately).

The PUT and sleep are observed only by test-side wrappers that always call the
original implementation unchanged, restore in ``finally`` even on exceptions,
and never skip the real wait. Normal-group samples must show 0 retry sleeps and
failure-group samples exactly 1; the sleep interval must lie inside the PUT
interval and the PUT interval inside the click window. Per sample the recorded
components add back to the outer total, and every component is summarized
independently (median and nearest-rank P95) without adding or subtracting
quantiles.

New measurements are archived separately under an EA-072 run id; EA-071 values
are never loaded, spliced, or reused. Offline synthetic only; no real browser,
network, database, model, timeout wait, or holdout.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import platform
import sys
import time
from typing import Callable, Sequence
from urllib.parse import urlparse
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import overview_submit_timing as base  # noqa: E402
from enterprise_rag.apps.enterprise_agent.agents import sessions as sessions_module  # noqa: E402

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-072-overview-submit-breakdown-v1"
RUN_ID_PREFIX = "ea-072-overview-submit-breakdown"
BRANCH = "sol/ea-072-overview-submit-breakdown"
BASE_SHORT_SHA = "2f80e6b5"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
    "ea-063f-failure-timing-20261228-165622-c3fce5e6",
    "ea-071-overview-submit-timing-20261229-035312-7d148db1",
)
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 30
GROUPS = base.GROUPS
GROUP_SPECS = base.GROUP_SPECS
EXPECTED_RETRY_SLEEPS = {"normal": 0, "failure": 1}
RETRY_DELAY = sessions_module.RETRY_DELAY
RETRY_SLEEP_REQUESTED_TOLERANCE_S = 1e-9
RETRY_SLEEP_ACTUAL_TOLERANCE_S = 0.005
ADD_BACK_TOLERANCE_MS = 1e-5

BREAKDOWN_CHECKS = (
    "put_count_ok",
    "retry_sleep_count_ok",
    "interval_containment_ok",
    "retry_sleep_requested_ok",
    "retry_sleep_actual_ok",
    "add_back_ok",
)

COMPONENT_FIELDS = (
    ("click_to_rerun", "duration_ms"),
    ("put_roundtrip", "put_roundtrip_ms"),
    ("retry_sleep_actual", "retry_sleep_actual_ms"),
    ("retry_sleep_requested", "retry_sleep_requested_ms"),
    ("residual_click", "residual_click_ms"),
    ("residual_put", "residual_put_ms"),
)

NESTED_WINDOW_DEFINITION = (
    "outer = click on second-round '生成报告' through AppTest rerun return; "
    "middle = the unique submit PUT in-process round-trip inside that click; "
    "inner = the production retry sleep inside that PUT"
)

BREAKDOWN_DEFINITION = (
    "test-side wrappers observe httpx PUT and sessions.sleep only; they call the "
    "original unchanged, restore in finally on exceptions, and never skip the "
    "wait; normal samples must record 0 retry sleeps and failure samples exactly "
    "1; each sample's residual_click + put_roundtrip = click_to_rerun and "
    "residual_put + retry_sleep_actual = put_roundtrip"
)

QUANTILE_INDEPENDENCE = (
    "each component (click_to_rerun, put_roundtrip, retry_sleep_actual, "
    "retry_sleep_requested, residual_click, residual_put) is summarized with its "
    "own median and nearest-rank P95; quantiles are never added or subtracted "
    "across components"
)


class ArchiveConflictError(ValueError):
    """Raised when an archive target could overwrite history or a populated run."""


def _reject_broken_symlinks(output: Path) -> None:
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


def new_run_id(now: datetime | None = None, token: str | None = None) -> str:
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
        target = base._normalized_path(raw)
    except (OSError, RuntimeError) as error:
        raise ArchiveConflictError(
            f"refusing to use inaccessible output path: {output}"
        ) from error
    for protected in legacy_archive_dirs():
        _reject_broken_symlinks(protected)
        protected_path = base._normalized_path(protected)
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
    _reject_broken_symlinks(ARCHIVE_ROOT)
    root = base._normalized_path(ARCHIVE_ROOT)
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
        or samples < MIN_SAMPLES
    ):
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent "
        "python scripts/overview_submit_breakdown.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = base._normalized_path(Path(output))
    try:
        return resolved.relative_to(base._normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


def valid_duration_ms(value: object) -> bool:
    return base.valid_duration_ms(value)


class BreakdownRecorder:
    """Records one monotonic clock across the nested timing windows."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self.outer_reads: list[float] = []
        self.put_events: list[dict] = []
        self.sleep_events: list[dict] = []

    def outer_clock(self) -> float:
        value = self._clock()
        self.outer_reads.append(value)
        return value

    def stamp(self) -> float:
        return self._clock()

    def wrap_httpx(self, current):
        def wrapped(client_self, method, url, *args, **kwargs):
            if str(method).upper() == "PUT":
                start = self.stamp()
                try:
                    return current(client_self, method, url, *args, **kwargs)
                finally:
                    end = self.stamp()
                    self.put_events.append({
                        "start": start,
                        "end": end,
                        "path": urlparse(str(url)).path,
                    })
            return current(client_self, method, url, *args, **kwargs)

        return wrapped

    def wrap_sleep(self, original_sleep):
        def wrapped(seconds, *args, **kwargs):
            start = self.stamp()
            try:
                return original_sleep(seconds, *args, **kwargs)
            finally:
                end = self.stamp()
                self.sleep_events.append({
                    "requested": float(seconds),
                    "start": start,
                    "end": end,
                    "actual": end - start,
                })

        return wrapped


@contextmanager
def breakdown_wrappers(recorder: BreakdownRecorder, sessions=sessions_module):
    """Install test-side PUT and sleep wrappers; always restore the originals."""
    original_httpx_request = httpx.Client.request
    original_sleep = sessions.sleep
    httpx.Client.request = recorder.wrap_httpx(original_httpx_request)
    sessions.sleep = recorder.wrap_sleep(original_sleep)
    try:
        yield recorder
    finally:
        httpx.Client.request = original_httpx_request
        sessions.sleep = original_sleep


def _blank_breakdown() -> dict:
    return {
        "put_roundtrip_ms": None,
        "retry_sleep_actual_ms": None,
        "retry_sleep_requested_ms": None,
        "residual_click_ms": None,
        "residual_put_ms": None,
        "put_count_in_window": None,
        "retry_sleep_count": None,
        "put_count_ok": False,
        "retry_sleep_count_ok": False,
        "interval_containment_ok": False,
        "retry_sleep_requested_ok": False,
        "retry_sleep_actual_ok": False,
        "add_back_ok": False,
        "breakdown_ok": False,
    }


def _events_within_window(
    events: Sequence[dict],
    click_start: float | None,
    click_end: float | None,
    epsilon: float = 1e-9,
) -> bool:
    if click_start is None or click_end is None:
        return False
    return all(
        event["start"] >= click_start - epsilon
        and event["end"] <= click_end + epsilon
        for event in events
    )


def analyze_breakdown(
    recorder: BreakdownRecorder,
    group: str,
    duration_ms: float | None,
    *,
    expected_retry_sleeps: int | None = None,
) -> dict:
    """Turn recorded events into nested durations, checks, and failure reasons."""
    if expected_retry_sleeps is None:
        expected_retry_sleeps = EXPECTED_RETRY_SLEEPS[group]
    click_start = recorder.outer_reads[0] if len(recorder.outer_reads) >= 2 else None
    click_end = recorder.outer_reads[-1] if len(recorder.outer_reads) >= 2 else None
    puts = list(recorder.put_events)
    sleeps = list(recorder.sleep_events)

    reasons: list[str] = []
    put_count = len(puts)
    sleep_count = len(sleeps)

    put_count_ok = put_count == 1
    if not put_count_ok:
        reasons.append("put_count_mismatch")

    retry_sleep_count_ok = sleep_count == expected_retry_sleeps
    if not retry_sleep_count_ok:
        reasons.append("retry_sleep_count_mismatch")

    click_ok = (
        click_start is not None
        and click_end is not None
        and click_end >= click_start
    )
    puts_in_click = _events_within_window(puts, click_start, click_end)
    sleeps_in_click = _events_within_window(sleeps, click_start, click_end)
    sleeps_in_put = all(
        any(
            put["start"] - 1e-9 <= sleep["start"]
            and sleep["end"] <= put["end"] + 1e-9
            for put in puts
        )
        for sleep in sleeps
    )
    interval_containment_ok = (
        click_ok and puts_in_click and sleeps_in_click and sleeps_in_put
    )
    if not interval_containment_ok:
        reasons.append("interval_containment_mismatch")

    retry_sleep_requested_ok = all(
        abs(sleep["requested"] - RETRY_DELAY) <= RETRY_SLEEP_REQUESTED_TOLERANCE_S
        for sleep in sleeps
    )
    if not retry_sleep_requested_ok:
        reasons.append("retry_sleep_requested_mismatch")

    retry_sleep_actual_ok = all(
        sleep["actual"] >= sleep["requested"] - RETRY_SLEEP_ACTUAL_TOLERANCE_S
        for sleep in sleeps
    )
    if not retry_sleep_actual_ok:
        reasons.append("retry_sleep_actual_too_short")

    retry_sleep_actual_ms = round(
        sum(sleep["actual"] for sleep in sleeps) * 1000.0, 6
    )
    retry_sleep_requested_ms = round(
        sum(sleep["requested"] for sleep in sleeps) * 1000.0, 6
    )

    if put_count == 1 and valid_duration_ms(duration_ms):
        put_roundtrip_ms = round(
            (puts[0]["end"] - puts[0]["start"]) * 1000.0, 6
        )
        residual_click_ms = round(duration_ms - put_roundtrip_ms, 6)
        residual_put_ms = round(put_roundtrip_ms - retry_sleep_actual_ms, 6)
        add_back_ok = (
            residual_click_ms >= -ADD_BACK_TOLERANCE_MS
            and residual_put_ms >= -ADD_BACK_TOLERANCE_MS
            and abs(
                residual_click_ms + put_roundtrip_ms - duration_ms
            ) <= ADD_BACK_TOLERANCE_MS
            and abs(
                residual_put_ms + retry_sleep_actual_ms - put_roundtrip_ms
            ) <= ADD_BACK_TOLERANCE_MS
        )
    else:
        put_roundtrip_ms = None
        residual_click_ms = None
        residual_put_ms = None
        add_back_ok = False
    if not add_back_ok:
        reasons.append("breakdown_add_back_mismatch")

    breakdown_ok = (
        put_count_ok
        and retry_sleep_count_ok
        and interval_containment_ok
        and retry_sleep_requested_ok
        and retry_sleep_actual_ok
        and add_back_ok
    )
    return {
        "put_roundtrip_ms": put_roundtrip_ms,
        "retry_sleep_actual_ms": retry_sleep_actual_ms,
        "retry_sleep_requested_ms": retry_sleep_requested_ms,
        "residual_click_ms": residual_click_ms,
        "residual_put_ms": residual_put_ms,
        "put_count_in_window": put_count,
        "retry_sleep_count": sleep_count,
        "put_count_ok": put_count_ok,
        "retry_sleep_count_ok": retry_sleep_count_ok,
        "interval_containment_ok": interval_containment_ok,
        "retry_sleep_requested_ok": retry_sleep_requested_ok,
        "retry_sleep_actual_ok": retry_sleep_actual_ok,
        "add_back_ok": add_back_ok,
        "breakdown_ok": breakdown_ok,
        "breakdown_reasons": reasons,
    }


def merge_breakdown(record: dict, breakdown: dict) -> dict:
    """Attach breakdown results and recompute validity/denominators."""
    breakdown_reasons = list(breakdown.get("breakdown_reasons", []))
    fields = {key: value for key, value in breakdown.items() if key != "breakdown_reasons"}
    record.update(fields)
    measurement_reasons = [
        reason for reason in (record.get("measurement_error") or "").split(";")
        if reason
    ]
    for reason in breakdown_reasons:
        if reason not in measurement_reasons:
            measurement_reasons.append(reason)
    business_reasons = [
        reason for reason in (record.get("business_error") or "").split(";")
        if reason
    ]
    measurement_ok = not measurement_reasons
    business_contract_ok = record.get("business_contract_ok", not business_reasons)
    record["measurement_ok"] = measurement_ok
    record["measurement_error"] = ";".join(measurement_reasons) or None
    record["business_contract_ok"] = business_contract_ok
    record["valid"] = measurement_ok and business_contract_ok
    record["exclusion_reason"] = (
        ";".join(measurement_reasons + business_reasons) or None
    )
    return record


def measure_breakdown_session(
    group: str,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    recorder = BreakdownRecorder(clock)
    with base.SampleSession(group) as session:
        with breakdown_wrappers(recorder):
            record = base.measure_session(session, clock=recorder.outer_clock)
    breakdown = analyze_breakdown(recorder, group, record.get("duration_ms"))
    return merge_breakdown(record, breakdown)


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
    metadata: dict[str, dict] = {}
    import enterprise_rag.api.main as main_module

    previous_redis = main_module.Redis
    main_module.Redis = base._FakeRedisFactory
    try:
        for phase, total, bucket in (
            ("warmup", warmup, warmup_records),
            ("measure", samples, records),
        ):
            for round_index, position, group in base.balanced_order(GROUPS, total):
                index = len(bucket[group]) + 1
                try:
                    record = measure_breakdown_session(group, clock=clock)
                except Exception as exc:  # noqa: BLE001
                    record = base.failure_record(
                        group, phase=phase, index=index,
                        reason=f"setup_exception:{type(exc).__name__}",
                    )
                    record.update(_blank_breakdown())
                if phase == "warmup":
                    record.update({
                        "phase": "warmup",
                        "warmup": round_index,
                        "sample": index,
                        "order_position": position,
                    })
                else:
                    record.update({
                        "phase": "measure",
                        "round": round_index,
                        "sample": index,
                        "order_position": position,
                    })
                bucket[group].append(record)
    finally:
        main_module.Redis = previous_redis
    return records, warmup_records, metadata


def summarize_group(records: Sequence[dict], group: str) -> dict:
    summary = base.summarize_group(records, group)
    valid = [record for record in records if record["valid"]]
    components = {}
    for name, field in COMPONENT_FIELDS:
        values = [
            record[field] for record in valid
            if valid_duration_ms(record.get(field))
        ]
        components[name] = base.summarize_values(values)
    summary["components_ms"] = components
    summary["checks"] = dict(summary["checks"])
    summary["checks"].update({
        name: sum(1 for record in records if record.get(name))
        for name in BREAKDOWN_CHECKS
    })
    sleep_counts = [
        record["retry_sleep_count"] for record in valid
        if isinstance(record.get("retry_sleep_count"), int)
    ]
    put_counts = [
        record["put_count_in_window"] for record in valid
        if isinstance(record.get("put_count_in_window"), int)
    ]
    summary["retry_sleep_count"] = {
        "min": min(sleep_counts) if sleep_counts else None,
        "max": max(sleep_counts) if sleep_counts else None,
        "total": sum(sleep_counts),
    }
    summary["put_count"] = {
        "min": min(put_counts) if put_counts else None,
        "max": max(put_counts) if put_counts else None,
        "total": sum(put_counts),
    }
    add_back_click_errors = [
        abs(
            record["residual_click_ms"]
            + record["put_roundtrip_ms"]
            - record["duration_ms"]
        )
        for record in valid
        if valid_duration_ms(record.get("residual_click_ms"))
        and valid_duration_ms(record.get("put_roundtrip_ms"))
        and valid_duration_ms(record.get("duration_ms"))
    ]
    add_back_put_errors = [
        abs(
            record["residual_put_ms"]
            + record["retry_sleep_actual_ms"]
            - record["put_roundtrip_ms"]
        )
        for record in valid
        if valid_duration_ms(record.get("residual_put_ms"))
        and valid_duration_ms(record.get("retry_sleep_actual_ms"))
        and valid_duration_ms(record.get("put_roundtrip_ms"))
    ]
    summary["add_back"] = {
        "samples_checked": len(valid),
        "all_add_back_ok": all(record.get("add_back_ok") for record in valid)
        if valid else None,
        "max_click_error_ms": round(max(add_back_click_errors), 9)
        if add_back_click_errors else None,
        "max_put_error_ms": round(max(add_back_put_errors), 9)
        if add_back_put_errors else None,
    }
    return summary


def _package_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:  # noqa: BLE001
        return None


def environment_info() -> dict:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "streamlit": _package_version("streamlit"),
        "httpx": _package_version("httpx"),
        "pytest": _package_version("pytest"),
        "install": "UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent",
        "network": False,
        "browser": "none (Streamlit AppTest)",
        "database": "none (in-memory session/memory stores, in-process FastAPI TestClient)",
        "model": "synthetic DemoPlanner",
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
        "new_measurement_only": True,
        "ea071_values_reused": False,
        "legacy_archives_read_only": list(LEGACY_OUTPUT_NAMES),
        "scope": (
            "offline AppTest nested timing of the second-round overview submit on "
            "the EA-070F/EA-071 cross-day path (2026-06-01 华南 C300 success, then "
            "2026-06-02 华南 C300 with normal inventory or persistent inventory "
            "failure); independent fresh state per sample; nested click->rerun, "
            "unique submit PUT in-process round-trip, and retry sleep actual vs "
            "requested; reuses EA-071 business validation; new independent archive "
            "that never overwrites legacy runs and never splices EA-071 values"
        ),
        "first_round": {
            "kind": "overview",
            "question": base.EARLIER_OVERVIEW_QUESTION,
            "day": base.FIRST_DAY,
            "region": base.REGION,
            "sku": base.SKU,
            "expected_status": "completed",
            "expected_sales_text": base.SOUTH_FIRST_TEXT,
            "timed": False,
        },
        "second_round": {
            "kind": "overview",
            "question": base.OVERVIEW_QUESTION,
            "day": base.SECOND_DAY,
            "region": base.REGION,
            "sku": base.SKU,
            "expected_sales_text": base.SALES_SECOND_TEXT,
            "timed": True,
        },
        "groups": {
            group: {
                "label": GROUP_SPECS[group]["label"],
                "expected_business_status": GROUP_SPECS[group]["expected_business_status"],
                "expected_tool_sequence": list(GROUP_SPECS[group]["expected_tools"]),
                "expected_planner_call_delta": GROUP_SPECS[group]["expected_planner_call_delta"],
                "expected_tool_call_delta": GROUP_SPECS[group]["expected_tool_call_delta"],
                "expected_attempt_delta": GROUP_SPECS[group]["expected_attempt_delta"],
                "expected_run_delta": GROUP_SPECS[group]["expected_run_delta"],
                "expect_inventory": GROUP_SPECS[group]["expect_inventory"],
                "expect_partial": GROUP_SPECS[group]["expect_partial"],
                "expected_retry_sleeps": EXPECTED_RETRY_SLEEPS[group],
            }
            for group in GROUPS
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic), one clock for all nested windows",
            "start": "immediately before clicking the second-round form submit button '生成报告'",
            "end": "immediately after that AppTest rerun returns",
            "timed_window": base.TIMED_WINDOW_DEFINITION,
            "nested_windows": NESTED_WINDOW_DEFINITION,
            "breakdown": BREAKDOWN_DEFINITION,
            "quantile_independence": QUANTILE_INDEPENDENCE,
            "quantiles_are_independent": True,
            "no_quantile_arithmetic": True,
            "wrapping": (
                "test-side only: httpx.Client.request PUT wrapper and "
                "sessions.sleep wrapper call the original unchanged, restore in "
                "finally even on exceptions, and never skip the real wait"
            ),
            "put_window": (
                "the unique submit PUT in-process round-trip inside the click "
                "window; normal and failure groups must both record exactly 1 PUT"
            ),
            "retry_sleep_window": (
                "sessions.sleep calls inside the submit PUT; requested value and "
                "actual monotonic elapsed are recorded separately; normal must "
                "record 0 sleeps and failure exactly 1"
            ),
            "expected_retry_sleeps": dict(EXPECTED_RETRY_SLEEPS),
            "retry_delay_seconds": RETRY_DELAY,
            "retry_sleep_requested_tolerance_seconds": RETRY_SLEEP_REQUESTED_TOLERANCE_S,
            "retry_sleep_actual_tolerance_seconds": RETRY_SLEEP_ACTUAL_TOLERANCE_S,
            "add_back_tolerance_ms": ADD_BACK_TOLERANCE_MS,
            "preparation_excluded": [
                "AppTest startup, token login, demo policy load and new-thread creation",
                "first-round overview submission (2026-06-01 华南 C300) and its validation",
                "fault injection switch for the second round",
                "second-round form field selection and question input",
                "report, evidence, audit, stale-output and request validation",
                "archive writing",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "independent_initial_state": (
                "each sample builds a fresh in-process FastAPI app, session store, "
                "memory store, AppTest workbench, analyst login, demo policy and thread"
            ),
            "order": "balanced rotation across two groups; each round alternates the starting group",
            "attempt_policy": "fixed attempts per group; invalid samples stay in the failure denominator",
            "duration_rounding": "per-sample durations rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": base.QUANTILE_ALGORITHM,
            "validity_definition": base.VALIDITY_DEFINITION,
            "business_status_definition": (
                "completed = second round completed with inventory; "
                "partial_missing_inventory = contract-compliant partial report with two failed inventory attempts; "
                "business status is reported separately from measurement failures"
            ),
            "no_machine_duration_threshold": True,
            "no_online_extrapolation": True,
            "no_real_timeout_wait": True,
            "retry_delay_note": (
                "the failure group's timed window includes the production retry "
                "path's fixed 0.15 s retry interval (sessions.RETRY_DELAY) between "
                "the two synthetic inventory attempts; this is a local fixed "
                "backoff, not a real network timeout wait, and must not be "
                "extrapolated to online latency"
            ),
        },
        "environment": environment_info(),
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": build_reproduce_command(samples=samples, warmup=warmup),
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
        {
            "group": group,
            "sample": record.get("sample"),
            "reason": record["exclusion_reason"],
            "measurement_error": record.get("measurement_error"),
            "business_error": record.get("business_error"),
        }
        for group in GROUPS for record in records[group] if not record["valid"]
    ]
    warmup_failures = [
        {"group": group, "sample": record.get("sample"), "reason": record["exclusion_reason"]}
        for group in GROUPS for record in warmup_records[group] if not record["valid"]
    ]
    measurement_failures = [
        {"group": group, "sample": record.get("sample"), "reason": record["measurement_error"]}
        for group in GROUPS for record in records[group]
        if record.get("measurement_error")
    ]
    business_contract_failures = [
        {"group": group, "sample": record.get("sample"), "reason": record["business_error"]}
        for group in GROUPS for record in records[group]
        if record.get("business_error")
    ]
    return {
        "schema": PROTOCOL_VERSION,
        "protocol_version": config["protocol_version"],
        "run_id": config["run_id"],
        "created_at": config["created_at"],
        "base_short_sha": config["base_short_sha"],
        "branch": config["branch"],
        "output": config["output"],
        "new_measurement_only": True,
        "ea071_values_reused": False,
        "groups": groups,
        "business_status": {
            group: groups[group]["business_status"] for group in GROUPS
        },
        "measurement_failures": measurement_failures,
        "business_contract_failures": business_contract_failures,
        "warmup": {
            "per_group": config["measurement"]["warmup_per_group"],
            "total": sum(len(warmup_records[group]) for group in GROUPS),
            "included_in_stats": False,
            "groups": warmup_groups,
            "failures": warmup_failures,
        },
        "failures": failures,
        "quantile_algorithm": base.QUANTILE_ALGORITHM,
        "quantile_independence": QUANTILE_INDEPENDENCE,
        "validity_definition": base.VALIDITY_DEFINITION,
        "measurement": config["measurement"],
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
        f"# {config['run_id']} 概览提交分项计时（断网合成）",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：新增离线分项计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "新测单列：本归档只包含 EA-072 新采集的分项样本，不读取、不拼接 EA-071 的旧值。",
        "",
        "## 测量口径",
        "",
        "- 时钟：`time.perf_counter`（单调），三个嵌套窗口共用同一时钟。",
        "- 外层：次轮表单提交按钮 `生成报告` 点击之前到该次 AppTest 重跑返回之后（`duration_ms`，即点击→重绘）。",
        "- 中层：该点击窗口内唯一提交 `PUT` 的进程内往返（`put_roundtrip_ms`）。",
        "- 内层：该 `PUT` 内生产重试路径实际调用的 `sleep`（`retry_sleep_actual_ms` 实耗；`retry_sleep_requested_ms` 请求值）。",
        "- 包裹方式：仅测试侧包裹 `httpx.Client.request` 与 `sessions.sleep`，原样调用原实现、异常时 `finally` 恢复、不跳过等待。",
        "- 正常组必须 0 次重试 `sleep`，持续失败组必须 1 次；`sleep` 区间必须落在 `PUT` 区间内，`PUT` 区间必须落在点击窗口内。",
        "- 逐条可加回：`residual_click + put_roundtrip = click_to_rerun`，`residual_put + retry_sleep_actual = put_roundtrip`。",
        "- 分项各自汇总：六个分项各自计算中位数与最近秩 P95，不对分位数做加减运算。",
        "- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话。",
        "- 首轮（不计时）：`2026-06-01` 华南 `C300` 概览成功；次轮（计时）：`2026-06-02` 华南 `C300`，分库存正常与库存持续失败两组。",
        "- 沿用 EA-071 业务校验；故障组符合契约的部分报告计为有效业务样本；测量失败与业务契约失败分列。",
        "- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮两组各一次，并交替起始组；失败与排除保留在分母中。",
        "- P50 使用 `statistics.median`；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。",
        "- 不设机器耗时阈值；不外推线上性能或真实超时等待；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。",
        "",
        "## 正式实测（分项各自汇总）",
        "",
        "| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | 点击→重绘 P50/P95 | PUT 往返 P50/P95 | sleep 实耗 P50/P95 | sleep 请求 P50/P95 | 点击残差 P50/P95 | PUT 残差 P50/P95 | 业务状态 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for group in GROUPS:
        row = metrics["groups"][group]
        comp = row["components_ms"]
        status = ", ".join(
            f"{name}:{count}" for name, count in row["business_status"].items()
        ) or "—"
        lines.append(
            f"| {group} | {row['label']} | {row['valid']}/{row['total']} | "
            f"{row['excluded']} | {_fmt(row['failure_rate'])} | "
            f"{_fmt(comp['click_to_rerun']['p50'])}/{_fmt(comp['click_to_rerun']['p95'])} | "
            f"{_fmt(comp['put_roundtrip']['p50'])}/{_fmt(comp['put_roundtrip']['p95'])} | "
            f"{_fmt(comp['retry_sleep_actual']['p50'])}/{_fmt(comp['retry_sleep_actual']['p95'])} | "
            f"{_fmt(comp['retry_sleep_requested']['p50'])}/{_fmt(comp['retry_sleep_requested']['p95'])} | "
            f"{_fmt(comp['residual_click']['p50'])}/{_fmt(comp['residual_click']['p95'])} | "
            f"{_fmt(comp['residual_put']['p50'])}/{_fmt(comp['residual_put']['p95'])} | "
            f"{status} |"
        )
    lines.extend([
        "",
        "## 分项校验与可加回",
        "",
        "| 组别 | PUT 唯一 | sleep 次数符合 | 区间包含 | sleep 请求值 | sleep 实耗 | 分项可加回 | 最大点击加回误差 ms | 最大 PUT 加回误差 ms | 测量失败 | 业务契约失败 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for group in GROUPS:
        row = metrics["groups"][group]
        checks = row["checks"]
        add_back = row["add_back"]
        lines.append(
            f"| {group} | {checks['put_count_ok']}/{row['total']} | "
            f"{checks['retry_sleep_count_ok']}/{row['total']} | "
            f"{checks['interval_containment_ok']}/{row['total']} | "
            f"{checks['retry_sleep_requested_ok']}/{row['total']} | "
            f"{checks['retry_sleep_actual_ok']}/{row['total']} | "
            f"{checks['add_back_ok']}/{row['total']} | "
            f"{_fmt(add_back['max_click_error_ms'])} | "
            f"{_fmt(add_back['max_put_error_ms'])} | "
            f"{row['measurement_failed']} | {row['business_contract_failed']} |"
        )
    lines.extend([
        "",
        "## EA-071 业务校验沿用",
        "",
        "| 组别 | 新增提交 | 同线程新运行 | 480 元销售 | 制度 | 库存结果 | 无旧库存 | 调用增量 | 无复用 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for group in GROUPS:
        row = metrics["groups"][group]
        checks = row["checks"]
        lines.append(
            f"| {group} | {checks['submit_increment_ok']}/{row['total']} | "
            f"{checks['same_thread_new_run_ok']}/{row['total']} | "
            f"{checks['sales_480_evidence_ok']}/{row['total']} | "
            f"{checks['policy_evidence_ok']}/{row['total']} | "
            f"{checks['inventory_result_ok']}/{row['total']} | "
            f"{checks['no_stale_inventory_ok']}/{row['total']} | "
            f"{checks['call_increment_ok']}/{row['total']} | "
            f"{checks['reuse_absent_ok']}/{row['total']} |"
        )
    lines.extend([
        "",
        "## 预热（不计入有效统计）",
        "",
        "| 组别 | 尝试 | 有效 | 排除 | 失败原因 |",
        "| --- | ---: | ---: | ---: | --- |",
    ])
    for group in GROUPS:
        row = metrics["warmup"]["groups"][group]
        reasons = ", ".join(
            f"{name}:{count}" for name, count in row["exclusion_reasons"].items()
        ) or "—"
        lines.append(
            f"| {group} | {row['total']} | {row['valid']} | {row['excluded']} | {reasons} |"
        )
    lines.extend([
        "",
        "## 业务状态与测量失败",
        "",
        "- 业务状态按实际报告统计：`completed` 为库存正常完成；`partial_missing_inventory` 为两次库存失败且符合契约的部分报告。故障组的部分结果不算测量失败。",
        "- 测量失败单列于 `metrics.json` 的 `measurement_failures`：动作/应用异常、无效时长、PUT 数量不符、重试 sleep 次数/请求值/实耗不符、区间不包含、分项加回失败，以及 EA-071 的提交/运行/证据/调用/复用等校验失败。",
        "- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：报告契约、480 元销售证据、制度证据、库存结果、无旧库存或界面文本不符。",
        "- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中。",
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，Streamlit {config['environment']['streamlit']}，httpx {config['environment']['httpx']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；合成 `DemoPlanner`、合成业务工具与固定演示快照。",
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
        "- 仅验证 Streamlit AppTest 中次轮 `生成报告` 点击到本次重跑返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或生产环境延迟。",
        "- 分项计时中的 PUT 往返为进程内 TestClient 路径；重试 sleep 为本地固定 0.15 秒退避，不是真实网络超时等待，也不外推线上超时。",
        "- 分项汇总只描述本次合成样本；分位数各自独立计算，不能跨分项相加或相减。",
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
    if args.samples < MIN_SAMPLES:
        parser.error(f"--samples must be at least {MIN_SAMPLES}")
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
