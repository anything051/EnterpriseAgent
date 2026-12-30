"""EA-078 offline AppTest timing for memory-recall locate interaction.

Each sample starts from an independent, identical workbench state on the
EA-075F/EA-076F same-thread path: the first overview (2026-06-02, 华南, C300)
has its first inventory attempt time out and its retry succeed; the second
sales run (2026-06-01, 华东) is selected and memory has been explicitly loaded.
The two groups return to the same first-round overview either through the
working-memory card or through the episodic-memory card.

The target card is selected by visible tier, summary and source label, never
by an internal run index. The monotonic clock wraps only the in-card
``定位来源运行`` click through the AppTest click run return. Post-click checks verify
the actual selection, source-label update, three target chapters, inventory
success evidence, first-failure record, unchanged read-only snapshots and the
absence of new submit/resume/tool/model/memory-write/duplicate requests. Wrong
jumps and exceptions are measurement failures and stay in the denominator.

The recorded numbers describe this synthetic, offline AppTest path only and
must not be extrapolated to a real browser, network, database, model, or
production latency. Each run writes an independent archive directory and
refuses to overwrite legacy or populated archives.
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
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from streamlit.testing.v1 import AppTest

from enterprise_rag.apps.enterprise_agent.contracts import (
    InventoryData,
    inventory_status,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest
from enterprise_rag.apps.enterprise_agent.ui import MEMORY_PENDING_RUN_KEY

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/unit"))

from test_workbench_api import (  # noqa: E402
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _click,
)
from test_demo_rehearsal import (  # noqa: E402
    POLICY_PASSAGE,
    SALES_FIRST_TEXT,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_comparison_rehearsal import _submit  # noqa: E402
from test_workbench_scenarios import _block_text, _section_blocks  # noqa: E402
from test_overview_failure_rehearsal import (  # noqa: E402
    OVERVIEW_QUESTION,
    OverviewFailureHarness,
    _assert_sales_binding,
    _runs,
)

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-078-memory-locate-timing-v1"
RUN_ID_PREFIX = "ea-078-memory-locate-timing"
BRANCH = "sol/ea-078-memory-locate-rerun"
BASE_SHORT_SHA = "15f687d7"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
    "ea-063f-failure-timing-20261228-165622-c3fce5e6",
    "ea-071-overview-submit-timing-20261229-035312-7d148db1",
    "ea-072-overview-submit-breakdown-20261229-052741-c34d45a7",
)
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 30
GROUPS = ("working", "episodic")

FIRST_DAY = "2026-06-02"
FIRST_REGION = "华南"
FIRST_SKU = "C300"
SECOND_DAY = "2026-06-01"
SECOND_REGION = "华东"
SECOND_QUESTION = "汇总 2026-06-01 华东销售。"

FIRST_RUN_LABEL_OTHER = (
    "来源报告：业务概览 · 2026-06-02 · 华南 · 已加载窗口第 2 条 · "
    "其他运行；仅可回查，不代表本轮采纳"
)
FIRST_RUN_LABEL_CURRENT = (
    "来源报告：业务概览 · 2026-06-02 · 华南 · 已加载窗口第 2 条 · "
    "当前选中；仅可回查，不代表本轮采纳"
)
SECOND_RUN_LABEL_CURRENT = (
    "来源报告：销售汇总 · 2026-06-01 · 华东 · 已加载窗口第 1 条 · "
    "当前选中；仅可回查，不代表本轮采纳"
)
SECOND_RUN_LABEL_OTHER = (
    "来源报告：销售汇总 · 2026-06-01 · 华东 · 已加载窗口第 1 条 · "
    "其他运行；仅可回查，不代表本轮采纳"
)

EXPECTED_BASELINE = {
    "puts": 2,
    "thread_posts": 1,
    "resumes": 0,
    "planner": 3,
    "tools": 4,
    "attempts": 5,
    "runs": 2,
}

GROUP_SPECS = {
    "working": {
        "label": "工作记忆回查",
        "tier_label": "工作记忆",
        "target_summary": OVERVIEW_QUESTION,
        "other_summary": SECOND_QUESTION,
        "expected_business_status": "first_overview",
    },
    "episodic": {
        "label": "情景记忆回查",
        "tier_label": "情景记忆",
        "target_summary": STOCK_C300_TEXT,
        "other_summary": SALES_FIRST_TEXT,
        "expected_business_status": "first_overview",
    },
}

QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

TIMED_WINDOW_DEFINITION = (
    "monotonic clock reads only immediately before clicking the in-card "
    "'定位来源运行' button on the uniquely visible target memory card through "
    "that AppTest click run return"
)

VALIDITY_DEFINITION = (
    "valid = measurement_ok and business_contract_ok; wrong jump, action/app "
    "exception, changed read-only snapshot, forbidden write or duplicate "
    "request are measurement failures; label/section/evidence/failure-record "
    "mismatches are business-contract failures; invalid samples stay in the "
    "per-group denominator"
)

WINDOW_REQUEST_EXPECTATION = (
    "exactly one render pass from the button's on_click callback: that pass "
    "reads GET /agent/session, GET /agent/threads and "
    "GET /agent/threads/{thread_id}/runs (three read-only GETs total); no "
    "memory GET, no PUT/POST/DELETE, no resume, no task submission and no "
    "unexpected or extra duplicate request"
)

CHECK_NAMES = (
    "selected_run_ok",
    "pending_intent_consumed_ok",
    "label_update_ok",
    "target_sections_ok",
    "inventory_success_evidence_ok",
    "first_failure_record_ok",
    "report_contract_ok",
    "ui_target_text_ok",
    "ui_old_sales_absent_ok",
    "read_only_snapshot_ok",
    "no_submit_ok",
    "no_resume_ok",
    "no_tool_model_call_ok",
    "no_memory_write_ok",
    "no_memory_request_ok",
    "no_duplicate_request_ok",
    "window_request_pattern_ok",
)

DELTA_FIELDS = {
    "puts": "puts_delta",
    "thread_posts": "thread_posts_delta",
    "resumes": "resumes_delta",
    "planner_call": "planner_call_delta",
    "tool_call": "tool_call_delta",
    "attempt": "attempt_delta",
    "run": "run_delta",
}

BUSINESS_REASON_BY_CHECK = {
    "label_update_ok": "label_update_mismatch",
    "target_sections_ok": "target_sections_mismatch",
    "inventory_success_evidence_ok": "inventory_success_evidence_mismatch",
    "first_failure_record_ok": "first_failure_record_mismatch",
    "report_contract_ok": "report_contract_mismatch",
    "ui_target_text_ok": "ui_target_text_mismatch",
    "ui_old_sales_absent_ok": "ui_old_sales_present",
}


class ArchiveConflictError(ValueError):
    """Raised when an archive target could overwrite history or a populated run."""


def _normalized_path(path: Path) -> Path:
    return path.expanduser().resolve(strict=False)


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


def legacy_archive_dirs(exclude: Path | None = None) -> tuple[Path, ...]:
    protected = [ARCHIVE_ROOT / name for name in LEGACY_OUTPUT_NAMES]
    try:
        if ARCHIVE_ROOT.is_dir():
            for path in sorted(ARCHIVE_ROOT.iterdir()):
                if (
                    path.is_dir()
                    and not path.name.startswith(RUN_ID_PREFIX)
                    and path not in protected
                ):
                    if (
                        exclude is not None
                        and _normalized_path(path) == _normalized_path(exclude)
                    ):
                        continue
                    protected.append(path)
    except OSError:
        pass
    return tuple(protected)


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
    raw_is_symlink = Path(os.path.abspath(raw.expanduser())).is_symlink()
    try:
        target = _normalized_path(raw)
    except (OSError, RuntimeError) as error:
        raise ArchiveConflictError(
            f"refusing to use inaccessible output path: {output}"
        ) from error
    exclude = None if raw_is_symlink else target
    for protected in legacy_archive_dirs(exclude=exclude):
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
        or samples < MIN_SAMPLES
    ):
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent "
        "python scripts/memory_locate_timing.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = _normalized_path(Path(output))
    try:
        return resolved.relative_to(_normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


@dataclass(frozen=True)
class TimedCall:
    duration_ms: float
    error: Exception | None = None


def execute_timed(
    action: Callable[[], object],
    clock: Callable[[], float] = time.perf_counter,
) -> TimedCall:
    start = clock()
    error: Exception | None = None
    try:
        action()
    except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
        error = exc
    elapsed = clock() - start
    return TimedCall(duration_ms=elapsed * 1000.0, error=error)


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


class _EnvironmentPatch:
    """Minimal monkeypatch-like object for the harness env setter."""

    def __init__(self) -> None:
        self._saved: dict[str, str | None] = {}

    def setenv(self, key: str, value: str) -> None:
        if key not in self._saved:
            self._saved[key] = os.environ.get(key)
        os.environ[key] = value

    def restore(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._saved.clear()


def _element_count(elements) -> int:
    try:
        return len(elements)
    except TypeError:
        return 1 if elements else 0


def _assert_first_overview_report(report: dict) -> dict:
    assert report["status"] == "completed"
    assert report["stop_reason"] == "done"
    assert report["missing_tools"] == []
    assert report["retries"] == 1
    assert report["reused_results"] == 0
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1, False),
        ("inventory_status", "failed", "inventory_timeout", 1, False),
        ("inventory_status", "ok", "ok", 2, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    assert [item["source_type"] for item in report["evidence"]] == [
        "sql", "api", "document",
    ]
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "库存快照", "仓库制度原文",
    ]
    assert [section["text"] for section in report["sections"]] == [
        SALES_SECOND_TEXT, STOCK_C300_TEXT, POLICY_PASSAGE,
    ]
    sales_id, sales_key = _assert_sales_binding(
        report, day=FIRST_DAY, region=FIRST_REGION,
        expected_text=SALES_SECOND_TEXT,
    )
    sales_evidence = next(
        item for item in report["evidence"] if item["source_type"] == "sql"
    )
    assert sales_evidence["data"] == {
        "order_count": 1, "units": 6, "revenue_cents": 48000,
    }
    inventory = next(
        item for item in report["evidence"] if item["source_type"] == "api"
    )
    assert inventory["endpoint"] == "/inventory/C300"
    assert inventory["data"] == {
        "sku": "C300", "snapshot": SNAPSHOT,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    assert inventory["content_hash"] == content_digest(
        InventoryData.model_validate(inventory["data"])
    )
    inventory_steps = [
        step for step in report["audit"] if step["tool"] == "inventory_status"
    ]
    assert len(inventory_steps) == 2
    failed_step, success_step = inventory_steps
    assert (
        failed_step["status"], failed_step["code"],
        failed_step["attempt"], failed_step["reused"],
    ) == ("failed", "inventory_timeout", 1, False)
    assert failed_step["evidence_id"] is None
    assert (
        success_step["status"], success_step["code"],
        success_step["attempt"], success_step["reused"],
    ) == ("ok", "ok", 2, False)
    assert success_step["evidence_id"] == inventory["evidence_id"]
    assert failed_step["execution_key"] == success_step["execution_key"]
    policy = next(
        item for item in report["evidence"] if item["source_type"] == "document"
    )
    policy_step = next(
        step for step in report["audit"] if step["tool"] == "warehouse_policy"
    )
    assert policy_step["evidence_id"] == policy["evidence_id"]
    return {
        "sales_id": sales_id,
        "sales_key": sales_key,
        "inventory_id": inventory["evidence_id"],
        "inventory_key": success_step["execution_key"],
        "policy_id": policy["evidence_id"],
        "policy_key": policy_step["execution_key"],
    }


def _assert_second_sales_report(report: dict, *, first: dict) -> dict:
    assert report["status"] == "completed"
    assert report["stop_reason"] == "done"
    assert report["missing_tools"] == []
    assert report["retries"] == 0
    assert report["reused_results"] == 0
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [("sales_summary", "ok", "ok", 1, False)]
    assert [item["source_type"] for item in report["evidence"]] == ["sql"]
    assert [section["title"] for section in report["sections"]] == ["销售汇总"]
    assert [section["text"] for section in report["sections"]] == [SALES_FIRST_TEXT]
    sales_id, sales_key = _assert_sales_binding(
        report, day=SECOND_DAY, region=SECOND_REGION,
        expected_text=SALES_FIRST_TEXT,
    )
    assert report["evidence"][0]["data"] == {
        "order_count": 2, "units": 12, "revenue_cents": 145000,
    }
    assert sales_id != first["sales_id"]
    assert sales_key != first["sales_key"]
    assert first["sales_id"] not in {
        item["evidence_id"] for item in report["evidence"]
    }
    assert first["sales_key"] not in {
        step["execution_key"] for step in report["audit"]
    }
    return {"sales_id": sales_id, "sales_key": sales_key}


def _business_status(
    selected_run_id: str | None, first_run_id: str, second_run_id: str,
) -> str:
    if selected_run_id == first_run_id:
        return "first_overview"
    if selected_run_id == second_run_id:
        return "second_sales"
    if not selected_run_id:
        return "no_selection"
    return "other_run"


def _visible_memory_card(
    app: AppTest, *, tier_label: str, summary: str, label: str,
):
    marker = f"**{tier_label} "
    matches = []
    for block in app.container:
        markdowns = [
            str(getattr(markdown, "value", ""))
            for markdown in getattr(block, "markdown", [])
        ]
        text = _block_text(block)
        if (
            any(markdown.startswith(marker) for markdown in markdowns)
            and summary in text
            and label in text
        ):
            matches.append(block)
    assert len(matches) == 1, (
        f"expected one visible {tier_label} card for {summary!r} with label "
        f"{label!r}, got {len(matches)}"
    )
    return matches[0]


def _find_card_locate_button(card):
    buttons = [button for button in card.button if button.label == "定位来源运行"]
    assert len(buttons) == 1, (
        f"expected one locate button in selected card, got {len(buttons)}"
    )
    return buttons[0]


def click_locate_button(button, clock: Callable[[], float] = time.perf_counter) -> TimedCall:
    return execute_timed(lambda: button.click().run(), clock)


def _selected_record(app: AppTest):
    return next(box for box in app.selectbox if box.label == "会话记录").value


def expected_window_requests(thread_id: str) -> Counter:
    return Counter({
        ("GET", "/agent/session"): 1,
        ("GET", "/agent/threads"): 1,
        ("GET", f"/agent/threads/{thread_id}/runs"): 1,
    })


def _window_checks(session: "SampleSession", before_http_count: int) -> dict:
    window_requests = session.harness.http_log[before_http_count:]
    counts = Counter(
        (entry.get("method"), entry.get("path")) for entry in window_requests
    )
    expected = expected_window_requests(session.thread_id)
    timed_get_count = sum(
        1 for entry in window_requests if entry.get("method") == "GET"
    )
    timed_write_count = sum(
        1 for entry in window_requests if entry.get("method") != "GET"
    )
    memory_requests = [
        entry for entry in window_requests
        if str(entry.get("path", "")).startswith("/agent/memories")
    ]
    unexpected_count = sum(
        count for key, count in counts.items() if key not in expected
    )
    duplicate_count = unexpected_count + sum(
        max(0, count - expected[key])
        for key, count in counts.items()
        if key in expected
    )
    no_submit_ok = not any(
        entry.get("method") == "PUT"
        or (entry.get("method") == "POST" and entry.get("path") == "/agent/tasks")
        for entry in window_requests
    )
    no_resume_ok = not any(
        entry.get("method") == "POST"
        and str(entry.get("path", "")).endswith("/resume")
        for entry in window_requests
    )
    no_memory_write_ok = not any(
        entry.get("method") != "GET"
        and str(entry.get("path", "")).startswith("/agent/memories")
        for entry in window_requests
    )
    no_memory_request_ok = not memory_requests
    window_request_pattern_ok = (
        all(entry.get("method") == "GET" for entry in window_requests)
        and counts == expected
    )
    no_duplicate_request_ok = duplicate_count == 0
    return {
        "timed_request_count": len(window_requests),
        "timed_get_count": timed_get_count,
        "timed_write_count": timed_write_count,
        "timed_memory_request_count": len(memory_requests),
        "timed_unexpected_request_count": unexpected_count,
        "timed_duplicate_request_count": duplicate_count,
        "no_submit_ok": no_submit_ok,
        "no_resume_ok": no_resume_ok,
        "no_memory_write_ok": no_memory_write_ok,
        "no_memory_request_ok": no_memory_request_ok,
        "no_duplicate_request_ok": no_duplicate_request_ok,
        "window_request_pattern_ok": window_request_pattern_ok,
    }


def _snapshot_checks(session: "SampleSession", before: dict, memory_before: dict) -> dict:
    after = _work_snapshot(session.harness)
    deltas = {
        key: after.get(key, 0) - before.get(key, 0)
        for key in EXPECTED_BASELINE
    }
    memory_after = _memory_api(session.harness, session.thread_id)
    memory_unchanged = memory_after == memory_before
    read_only_snapshot_ok = after == before and memory_unchanged
    return {
        "puts_delta": deltas["puts"],
        "thread_posts_delta": deltas["thread_posts"],
        "resumes_delta": deltas["resumes"],
        "planner_call_delta": deltas["planner"],
        "tool_call_delta": deltas["tools"],
        "attempt_delta": deltas["attempts"],
        "run_delta": deltas["runs"],
        "memory_unchanged": memory_unchanged,
        "read_only_snapshot_ok": read_only_snapshot_ok,
    }


def _empty_window_checks() -> dict:
    return {
        "timed_request_count": None,
        "timed_get_count": None,
        "timed_write_count": None,
        "timed_memory_request_count": None,
        "timed_unexpected_request_count": None,
        "timed_duplicate_request_count": None,
        "no_submit_ok": False,
        "no_resume_ok": False,
        "no_memory_write_ok": False,
        "no_memory_request_ok": False,
        "no_duplicate_request_ok": False,
        "window_request_pattern_ok": False,
    }


def _empty_snapshot_checks() -> dict:
    return {
        "puts_delta": None,
        "thread_posts_delta": None,
        "resumes_delta": None,
        "planner_call_delta": None,
        "tool_call_delta": None,
        "attempt_delta": None,
        "run_delta": None,
        "memory_unchanged": False,
        "read_only_snapshot_ok": False,
    }


def _empty_business_checks() -> dict:
    return {name: False for name in BUSINESS_REASON_BY_CHECK}


def _inspect_located_ui(session: "SampleSession", selected_run_id) -> dict:
    spec = GROUP_SPECS[session.group]
    checks = _empty_business_checks()
    app = session.app

    try:
        _visible_memory_card(
            app, tier_label=spec["tier_label"],
            summary=spec["target_summary"], label=FIRST_RUN_LABEL_CURRENT,
        )
        _visible_memory_card(
            app, tier_label=spec["tier_label"],
            summary=spec["other_summary"], label=SECOND_RUN_LABEL_OTHER,
        )
        checks["label_update_ok"] = True
    except AssertionError:
        pass

    full_text = _all_text(app)
    sections = _section_blocks(app)
    section_texts = [_block_text(block) for block in sections]
    section_titles: list[str] = []
    for block in sections:
        section_titles.extend(
            str(subheader.value)
            for subheader in getattr(block, "subheader", [])
        )
    section_blob = "\n".join(section_texts)
    checks["target_sections_ok"] = (
        len(sections) == 3
        and section_titles == ["销售汇总", "库存快照", "仓库制度原文"]
        and SALES_SECOND_TEXT in section_texts[0]
        and STOCK_C300_TEXT in section_texts[1]
        and POLICY_PASSAGE in section_texts[2]
        and "关联工具调用：第 3 条 · 库存快照 · 成功" in section_texts[1]
    )
    checks["inventory_success_evidence_ok"] = (
        len(section_texts) == 3
        and STOCK_C300_TEXT in section_texts[1]
        and "关联工具调用：第 3 条 · 库存快照 · 成功" in section_texts[1]
        and "安全库存对比：C300" in section_texts[1]
        and "高于安全库存 1" in section_texts[1]
        and "/inventory/C300" in section_texts[1]
        and "数据快照 qh-2026-06-v1" in section_texts[1]
    )
    checks["first_failure_record_ok"] = (
        "首次失败" in full_text
        and "库存查询超时" in full_text
        and "共 4 条审计记录 · 成功 3 · 拒绝 0 · 失败 1 · 其中已确认复用 0 条" in full_text
        and (
            "重试关联：首次失败（审计序号 2 · 失败 · 库存查询超时）；"
            "后续重试审计序号 3（成功 · 正常）"
        ) in full_text
        and "**2. 库存快照** · 失败" in full_text
        and "**3. 库存快照** · 成功" in full_text
    )
    checks["ui_target_text_ok"] = (
        SALES_SECOND_TEXT in section_blob
        and STOCK_C300_TEXT in section_blob
        and POLICY_PASSAGE in section_blob
        and "业务报告" in full_text
    )
    checks["ui_old_sales_absent_ok"] = (
        SALES_FIRST_TEXT not in section_blob
        and "2026-06-01 华东" not in section_blob
    )

    try:
        runs = _runs(session.harness, session.thread_id)
        by_id = {run["run_id"]: run for run in runs}
        report = by_id[session.first_run_id]["report"]
        binding = _assert_first_overview_report(report)
        checks["report_contract_ok"] = (
            len(runs) == 2
            and set(by_id) == {session.first_run_id, session.second_run_id}
            and binding == session.first_binding
        )
    except (AssertionError, KeyError, TypeError):
        checks["report_contract_ok"] = False

    return checks


class SampleSession:
    """One independent sample environment with an identical initial state."""

    def __init__(self, group: str) -> None:
        if group not in GROUP_SPECS:
            raise ValueError(f"unknown group: {group}")
        self.group = group
        self.patch = _EnvironmentPatch()
        self.harness: OverviewFailureHarness | None = None
        self.client: TestClient | None = None
        self.original_httpx = None
        self.app: AppTest | None = None
        self.thread_id: str | None = None
        self.first_run_id: str | None = None
        self.second_run_id: str | None = None
        self.first_binding: dict | None = None
        self.second_binding: dict | None = None
        self.memory_before: dict | None = None
        self.before: dict | None = None
        self.before_http_count: int | None = None
        self._target_button = None

    def __enter__(self) -> "SampleSession":
        self.harness = OverviewFailureHarness(self.patch)
        api_app = self.harness.build_app()
        self.client = TestClient(api_app)
        self.client.__enter__()
        self.harness.client = self.client
        self.original_httpx = httpx.Client.request
        httpx.Client.request = self.harness.redirect(self.original_httpx)
        try:
            self._setup()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if self.original_httpx is not None:
                httpx.Client.request = self.original_httpx
        finally:
            try:
                if self.harness is not None:
                    self.harness.memory_store.close()
            finally:
                try:
                    if self.client is not None:
                        self.client.__exit__(exc_type, exc, tb)
                finally:
                    self.patch.restore()
        return False

    def _setup(self) -> None:
        assert self.harness is not None
        app = self.harness.open_app()
        if app.exception or app.error:
            raise RuntimeError("initial_app_error")
        app.text_input[0].input(ANALYST_TOKEN).run()
        if app.exception or app.error:
            raise RuntimeError("login_app_error")
        _click(app, "载入演示制度")
        if app.exception or app.error:
            raise RuntimeError("policy_app_error")
        _click(app, "新建会话")
        if app.exception or app.error:
            raise RuntimeError("new_thread_app_error")
        self.thread_id = next(
            box for box in app.selectbox if box.label == "当前会话"
        ).value

        original_execute = self.harness.tools.execute
        failed_once = {"value": False}

        def flaky_execute(params):
            if isinstance(params, inventory_status) and not failed_once["value"]:
                failed_once["value"] = True
                raise ToolFailure("inventory_timeout")
            return original_execute(params)

        self.harness.tools.execute = flaky_execute
        _submit(
            app, kind="overview", day=FIRST_DAY, region=FIRST_REGION,
            question=OVERVIEW_QUESTION, sku=FIRST_SKU,
        )
        if app.exception or app.error:
            raise RuntimeError("first_submit_app_error")
        if not failed_once["value"]:
            raise RuntimeError("first_inventory_failure_not_observed")
        puts = self.harness.requests("PUT")
        if len(puts) != 1:
            raise RuntimeError("first_round_submit_count")
        self.first_run_id = puts[0]["path"].split("/")[5]
        runs = _runs(self.harness, self.thread_id)
        if len(runs) != 1:
            raise RuntimeError("first_round_run_count")
        first_report = runs[0]["report"]
        try:
            self.first_binding = _assert_first_overview_report(first_report)
        except AssertionError as error:
            raise RuntimeError("first_round_report_contract") from error
        first_text = _all_text(app)
        if not (
            SALES_SECOND_TEXT in first_text
            and STOCK_C300_TEXT in first_text
            and POLICY_PASSAGE in first_text
        ):
            raise RuntimeError("first_round_render")
        if len(_section_blocks(app)) != 3:
            raise RuntimeError("first_round_sections")

        _submit(
            app, kind="sales", day=SECOND_DAY, region=SECOND_REGION,
            question=SECOND_QUESTION,
        )
        if app.exception or app.error:
            raise RuntimeError("second_submit_app_error")
        puts = self.harness.requests("PUT")
        if len(puts) != 2:
            raise RuntimeError("second_round_submit_count")
        if {entry["path"].split("/")[3] for entry in puts} != {self.thread_id}:
            raise RuntimeError("second_round_thread_mismatch")
        self.second_run_id = puts[1]["path"].split("/")[5]
        if self.second_run_id == self.first_run_id:
            raise RuntimeError("second_round_run_reused")
        runs = _runs(self.harness, self.thread_id)
        if len(runs) != 2:
            raise RuntimeError("second_round_run_count")
        by_id = {run["run_id"]: run for run in runs}
        second_report = by_id[self.second_run_id]["report"]
        try:
            self.second_binding = _assert_second_sales_report(
                second_report, first=self.first_binding,
            )
        except AssertionError as error:
            raise RuntimeError("second_round_report_contract") from error
        second_text = _all_text(app)
        if not (
            SALES_FIRST_TEXT in second_text
            and STOCK_C300_TEXT not in second_text
        ):
            raise RuntimeError("second_round_render")
        if len(_section_blocks(app)) != 1:
            raise RuntimeError("second_round_sections")
        if _selected_record(app) != self.second_run_id:
            raise RuntimeError("second_round_not_selected")

        _click(app, "加载记忆")
        if app.exception or app.error:
            raise RuntimeError("memory_load_app_error")
        memory_gets = self.harness.requests("GET", "/agent/memories")
        if len(memory_gets) != 1:
            raise RuntimeError("memory_load_request_count")
        if memory_gets[0]["params"] != {
            "include_inactive": "true", "thread_id": self.thread_id,
        }:
            raise RuntimeError("memory_load_request_params")
        if self.harness.requests("GET", "/agent/memories/context"):
            raise RuntimeError("memory_preview_unexpected")
        payload = _memory_api(self.harness, self.thread_id)
        if (
            len(payload.get("working", [])) != 2
            or len(payload.get("episodic", [])) != 2
        ):
            raise RuntimeError("memory_payload_shape")
        working_by_run = {
            item.get("run_id"): item for item in payload["working"]
        }
        episodic_by_run = {
            item.get("run_id"): item for item in payload["episodic"]
        }
        if set(working_by_run) != {self.first_run_id, self.second_run_id}:
            raise RuntimeError("working_memory_runs")
        if set(episodic_by_run) != {self.first_run_id, self.second_run_id}:
            raise RuntimeError("episodic_memory_runs")
        if OVERVIEW_QUESTION not in str(
            working_by_run[self.first_run_id].get("content")
        ):
            raise RuntimeError("working_memory_target_content")
        if STOCK_C300_TEXT not in str(
            episodic_by_run[self.first_run_id].get("content")
        ):
            raise RuntimeError("episodic_memory_target_content")
        if SALES_FIRST_TEXT not in str(
            episodic_by_run[self.second_run_id].get("content")
        ):
            raise RuntimeError("episodic_memory_other_content")
        loaded_text = _all_text(app)
        if (
            "工作记忆 2 条" not in loaded_text
            or "情景记忆 2 条" not in loaded_text
        ):
            raise RuntimeError("memory_summary_render")

        self.before = _work_snapshot(self.harness)
        if self.before != EXPECTED_BASELINE:
            raise RuntimeError("baseline_snapshot_mismatch")
        self.memory_before = payload
        self.before_http_count = len(self.harness.http_log)

        spec = GROUP_SPECS[self.group]
        try:
            target_card = _visible_memory_card(
                app, tier_label=spec["tier_label"],
                summary=spec["target_summary"], label=FIRST_RUN_LABEL_OTHER,
            )
            other_card = _visible_memory_card(
                app, tier_label=spec["tier_label"],
                summary=spec["other_summary"], label=SECOND_RUN_LABEL_CURRENT,
            )
        except AssertionError as error:
            raise RuntimeError("visible_card_selection") from error
        self._target_button = _find_card_locate_button(target_card)
        _find_card_locate_button(other_card)
        if app.exception or app.error:
            raise RuntimeError("memory_load_render_error")
        self.app = app

    def target_button(self):
        assert self._target_button is not None
        return self._target_button


def measure_session(
    session: SampleSession,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    spec = GROUP_SPECS[session.group]
    before = session.before if session.before is not None else {}
    before_http = (
        session.before_http_count
        if session.before_http_count is not None
        else len(session.harness.http_log)
    )
    button = session.target_button()
    timed = click_locate_button(button, clock)
    duration_ms = timed.duration_ms

    measurement_reasons: list[str] = []
    business_reasons: list[str] = []

    if timed.error is not None:
        measurement_reasons.append(
            f"action_exception:{type(timed.error).__name__}"
        )
    app_exception_count = _element_count(session.app.exception)
    app_error_count = _element_count(session.app.error)
    if app_exception_count:
        measurement_reasons.append("app_exception")
    if app_error_count:
        measurement_reasons.append("app_error")
    if not valid_duration_ms(duration_ms):
        measurement_reasons.append("invalid_duration")

    selected_run_id = None
    selected_read_ok = False
    try:
        selected_run_id = _selected_record(session.app)
        selected_read_ok = True
    except Exception as exc:  # noqa: BLE001
        measurement_reasons.append(
            f"selected_read_exception:{type(exc).__name__}"
        )
    selected_run_ok = selected_read_ok and selected_run_id == session.first_run_id
    if not selected_run_ok:
        measurement_reasons.append("wrong_jump")

    pending_intent_consumed_ok = False
    try:
        pending_intent_consumed_ok = (
            MEMORY_PENDING_RUN_KEY not in session.app.session_state
        )
    except Exception as exc:  # noqa: BLE001
        measurement_reasons.append(
            f"pending_state_exception:{type(exc).__name__}"
        )
    if (
        not pending_intent_consumed_ok
        and not any(
            reason.startswith("pending_state_exception")
            for reason in measurement_reasons
        )
    ):
        measurement_reasons.append("pending_intent_not_consumed")

    window_checks = _empty_window_checks()
    try:
        window_checks = _window_checks(session, before_http)
    except Exception as exc:  # noqa: BLE001
        measurement_reasons.append(
            f"window_check_exception:{type(exc).__name__}"
        )

    snapshot_checks = _empty_snapshot_checks()
    try:
        snapshot_checks = _snapshot_checks(
            session, before, session.memory_before or {},
        )
    except Exception as exc:  # noqa: BLE001
        measurement_reasons.append(
            f"snapshot_check_exception:{type(exc).__name__}"
        )

    puts_delta = snapshot_checks["puts_delta"]
    thread_posts_delta = snapshot_checks["thread_posts_delta"]
    resumes_delta = snapshot_checks["resumes_delta"]
    planner_delta = snapshot_checks["planner_call_delta"]
    tools_delta = snapshot_checks["tool_call_delta"]
    attempts_delta = snapshot_checks["attempt_delta"]
    runs_delta = snapshot_checks["run_delta"]
    no_submit_ok = (
        window_checks["no_submit_ok"]
        and puts_delta == 0
        and thread_posts_delta == 0
    )
    no_resume_ok = window_checks["no_resume_ok"] and resumes_delta == 0
    no_tool_model_call_ok = (
        planner_delta == 0
        and tools_delta == 0
        and attempts_delta == 0
        and runs_delta == 0
    )
    no_memory_write_ok = (
        window_checks["no_memory_write_ok"]
        and bool(snapshot_checks["memory_unchanged"])
    )
    no_memory_request_ok = window_checks["no_memory_request_ok"]
    no_duplicate_request_ok = window_checks["no_duplicate_request_ok"]
    window_request_pattern_ok = window_checks["window_request_pattern_ok"]
    read_only_snapshot_ok = bool(snapshot_checks["read_only_snapshot_ok"])

    if not no_submit_ok:
        measurement_reasons.append("new_submit_or_thread_request")
    if not no_resume_ok:
        measurement_reasons.append("resume_request")
    if not no_tool_model_call_ok:
        measurement_reasons.append("tool_model_run_delta")
    if not no_memory_write_ok:
        measurement_reasons.append("memory_write_detected")
    if not no_memory_request_ok:
        measurement_reasons.append("memory_request_detected")
    if not no_duplicate_request_ok:
        measurement_reasons.append("unexpected_or_duplicate_request")
    if not window_request_pattern_ok:
        measurement_reasons.append("window_request_pattern_mismatch")
    if not read_only_snapshot_ok:
        measurement_reasons.append("read_only_snapshot_changed")
    if not snapshot_checks["memory_unchanged"]:
        measurement_reasons.append("memory_snapshot_changed")
    if puts_delta != 0:
        measurement_reasons.append("puts_delta_mismatch")
    if thread_posts_delta != 0:
        measurement_reasons.append("thread_posts_delta_mismatch")
    if resumes_delta != 0:
        measurement_reasons.append("resumes_delta_mismatch")
    if planner_delta != 0:
        measurement_reasons.append("planner_call_delta_mismatch")
    if tools_delta != 0:
        measurement_reasons.append("tool_call_delta_mismatch")
    if attempts_delta != 0:
        measurement_reasons.append("attempt_delta_mismatch")
    if runs_delta != 0:
        measurement_reasons.append("run_delta_mismatch")

    business_checks = _empty_business_checks()
    try:
        business_checks = _inspect_located_ui(session, selected_run_id)
    except Exception as exc:  # noqa: BLE001
        measurement_reasons.append(
            f"verify_exception:{type(exc).__name__}"
        )
        business_reasons.append("verify_exception")
    for check_name, reason in BUSINESS_REASON_BY_CHECK.items():
        if not business_checks.get(check_name):
            business_reasons.append(reason)

    measurement_ok = not measurement_reasons
    business_contract_ok = not business_reasons
    valid = measurement_ok and business_contract_ok
    business_status = _business_status(
        selected_run_id, session.first_run_id, session.second_run_id,
    )
    return {
        "group": session.group,
        "duration_ms": round(duration_ms, 6) if valid_duration_ms(duration_ms) else None,
        "valid": valid,
        "measurement_ok": measurement_ok,
        "business_contract_ok": business_contract_ok,
        "business_status": business_status,
        "expected_business_status": spec["expected_business_status"],
        "exclusion_reason": ";".join(measurement_reasons + business_reasons) or None,
        "measurement_error": ";".join(measurement_reasons) or None,
        "business_error": ";".join(business_reasons) or None,
        "selected_run_ok": selected_run_ok,
        "pending_intent_consumed_ok": pending_intent_consumed_ok,
        "label_update_ok": bool(business_checks.get("label_update_ok")),
        "target_sections_ok": bool(business_checks.get("target_sections_ok")),
        "inventory_success_evidence_ok": bool(
            business_checks.get("inventory_success_evidence_ok")
        ),
        "first_failure_record_ok": bool(
            business_checks.get("first_failure_record_ok")
        ),
        "report_contract_ok": bool(business_checks.get("report_contract_ok")),
        "ui_target_text_ok": bool(business_checks.get("ui_target_text_ok")),
        "ui_old_sales_absent_ok": bool(
            business_checks.get("ui_old_sales_absent_ok")
        ),
        "read_only_snapshot_ok": read_only_snapshot_ok,
        "no_submit_ok": no_submit_ok,
        "no_resume_ok": no_resume_ok,
        "no_tool_model_call_ok": no_tool_model_call_ok,
        "no_memory_write_ok": no_memory_write_ok,
        "no_memory_request_ok": no_memory_request_ok,
        "no_duplicate_request_ok": no_duplicate_request_ok,
        "window_request_pattern_ok": window_request_pattern_ok,
        "timed_request_count": window_checks["timed_request_count"],
        "timed_get_count": window_checks["timed_get_count"],
        "timed_write_count": window_checks["timed_write_count"],
        "timed_memory_request_count": window_checks["timed_memory_request_count"],
        "timed_unexpected_request_count": window_checks["timed_unexpected_request_count"],
        "timed_duplicate_request_count": window_checks["timed_duplicate_request_count"],
        "puts_delta": puts_delta,
        "thread_posts_delta": thread_posts_delta,
        "resumes_delta": resumes_delta,
        "planner_call_delta": planner_delta,
        "tool_call_delta": tools_delta,
        "attempt_delta": attempts_delta,
        "run_delta": runs_delta,
        "app_exception_count": app_exception_count,
        "app_error_count": app_error_count,
    }


def failure_record(group: str, *, phase: str, index: int, reason: str) -> dict:
    spec = GROUP_SPECS[group]
    record = {
        "group": group,
        "phase": phase,
        "sample": index,
        "duration_ms": None,
        "valid": False,
        "measurement_ok": False,
        "business_contract_ok": False,
        "business_status": None,
        "expected_business_status": spec["expected_business_status"],
        "exclusion_reason": reason,
        "measurement_error": reason,
        "business_error": None,
        "selected_run_ok": False,
        "pending_intent_consumed_ok": False,
        "label_update_ok": False,
        "target_sections_ok": False,
        "inventory_success_evidence_ok": False,
        "first_failure_record_ok": False,
        "report_contract_ok": False,
        "ui_target_text_ok": False,
        "ui_old_sales_absent_ok": False,
        "read_only_snapshot_ok": False,
        "no_submit_ok": False,
        "no_resume_ok": False,
        "no_tool_model_call_ok": False,
        "no_memory_write_ok": False,
        "no_memory_request_ok": False,
        "no_duplicate_request_ok": False,
        "window_request_pattern_ok": False,
        "timed_request_count": None,
        "timed_get_count": None,
        "timed_write_count": None,
        "timed_memory_request_count": None,
        "timed_unexpected_request_count": None,
        "timed_duplicate_request_count": None,
        "puts_delta": None,
        "thread_posts_delta": None,
        "resumes_delta": None,
        "planner_call_delta": None,
        "tool_call_delta": None,
        "attempt_delta": None,
        "run_delta": None,
        "app_exception_count": None,
        "app_error_count": None,
    }
    return record


def run_measurement(
    samples: int = DEFAULT_SAMPLES,
    warmup: int = DEFAULT_WARMUP,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[dict[str, list[dict]], dict[str, list[dict]], dict]:
    records = {group: [] for group in GROUPS}
    warmup_records = {group: [] for group in GROUPS}
    metadata: dict = {}
    import enterprise_rag.api.main as main_module

    previous_redis = main_module.Redis
    main_module.Redis = _FakeRedisFactory
    try:
        for phase, total, bucket in (
            ("warmup", warmup, warmup_records),
            ("measure", samples, records),
        ):
            for round_index, position, group in balanced_order(GROUPS, total):
                index = len(bucket[group]) + 1
                try:
                    with SampleSession(group) as session:
                        record = measure_session(session, clock)
                except Exception as exc:  # noqa: BLE001
                    record = failure_record(
                        group, phase=phase, index=index,
                        reason=f"setup_exception:{type(exc).__name__}",
                    )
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


def _mean(values) -> float | None:
    ordered = list(values)
    if not ordered:
        return None
    return round(statistics.fmean(ordered), 2)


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
    business_status = Counter(
        record["business_status"] or "unknown"
        for record in records
        if record.get("business_status")
    )
    timed_counts = [
        record["timed_request_count"] for record in valid
        if isinstance(record.get("timed_request_count"), int)
    ]
    attempts = len(records)
    return {
        "group": group,
        "label": GROUP_SPECS[group]["label"],
        "expected_business_status": GROUP_SPECS[group]["expected_business_status"],
        "attempts": attempts,
        "total": attempts,
        "n": len(valid),
        "valid": len(valid),
        "excluded": attempts - len(valid),
        "failure_rate": round((attempts - len(valid)) / attempts, 6) if attempts else 0.0,
        "exclusion_reasons": dict(sorted(exclusions.items())),
        "duration_ms": summarize_values(durations),
        "business_status": dict(sorted(business_status.items())),
        "measurement_ok": sum(1 for record in records if record.get("measurement_ok")),
        "measurement_failed": sum(
            1 for record in records if record.get("measurement_ok") is False
        ),
        "business_contract_ok": sum(
            1 for record in records if record.get("business_contract_ok")
        ),
        "business_contract_failed": sum(
            1 for record in records if record.get("business_contract_ok") is False
        ),
        "checks": {
            name: sum(1 for record in records if record.get(name))
            for name in CHECK_NAMES
        },
        "timed_request_count": {
            "min": min(timed_counts) if timed_counts else None,
            "max": max(timed_counts) if timed_counts else None,
            "total": sum(timed_counts),
        },
        "delta_means": {
            label: _mean(
                record[field] for record in valid
                if isinstance(record.get(field), int)
            )
            for label, field in DELTA_FIELDS.items()
        },
    }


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
        "memory": "in-memory SQLite memory store",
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
        "scope": (
            "offline AppTest timing of the in-card memory-recall locate click "
            "on the EA-075F/EA-076F same-thread path: first overview "
            "(2026-06-02 华南 C300) with first inventory timeout and retry "
            "success, then second sales (2026-06-01 华东); independent fresh "
            "state per sample; working-memory and episodic-memory groups return "
            "to the same first overview; the workbench locate click is handled "
            "by an on_click callback in a single render pass (three read-only "
            "GETs, no caching and no stale run reuse); no real model, database, network, "
            "browser, or holdout; independent archive that never overwrites "
            "legacy or populated runs"
        ),
        "first_round": {
            "kind": "overview",
            "question": OVERVIEW_QUESTION,
            "day": FIRST_DAY,
            "region": FIRST_REGION,
            "sku": FIRST_SKU,
            "expected_status": "completed",
            "expected_retries": 1,
            "expected_first_inventory_failure": "inventory_timeout",
            "expected_sales_text": SALES_SECOND_TEXT,
            "expected_inventory_text": STOCK_C300_TEXT,
            "timed": False,
        },
        "second_round": {
            "kind": "sales",
            "question": SECOND_QUESTION,
            "day": SECOND_DAY,
            "region": SECOND_REGION,
            "expected_sales_text": SALES_FIRST_TEXT,
            "timed": False,
        },
        "groups": {
            group: {
                "label": GROUP_SPECS[group]["label"],
                "tier_label": GROUP_SPECS[group]["tier_label"],
                "target_summary": GROUP_SPECS[group]["target_summary"],
                "other_summary": GROUP_SPECS[group]["other_summary"],
                "expected_business_status": GROUP_SPECS[group]["expected_business_status"],
                "target_source_label_before": FIRST_RUN_LABEL_OTHER,
                "target_source_label_after": FIRST_RUN_LABEL_CURRENT,
                "other_source_label_before": SECOND_RUN_LABEL_CURRENT,
                "other_source_label_after": SECOND_RUN_LABEL_OTHER,
            }
            for group in GROUPS
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before clicking the in-card '定位来源运行' button on the uniquely visible target memory card",
            "end": "immediately after that AppTest click run returns",
            "timed_window": TIMED_WINDOW_DEFINITION,
            "preparation_excluded": [
                "AppTest startup, token login, demo policy load and new-thread creation",
                "first-round overview (2026-06-02 华南 C300) with first inventory timeout and retry success, plus validation",
                "second-round sales (2026-06-01 华东) and validation",
                "explicit '加载记忆' click, memory payload validation and baseline snapshot",
                "visible target-card selection by tier, summary and source label",
                "post-click validation and archive writing",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "independent_initial_state": (
                "each sample builds a fresh in-process FastAPI app, session store, "
                "memory store, AppTest workbench, analyst login, demo policy and "
                "thread, then reaches the same second-round sales state with memory loaded"
            ),
            "order": "balanced rotation across two groups; each round alternates the starting group",
            "attempt_policy": "fixed attempts per group; invalid samples stay in the failure denominator",
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "validity_definition": VALIDITY_DEFINITION,
            "business_status_definition": (
                "first_overview = selected first-round overview; "
                "second_sales = selected second-round sales; "
                "no_selection = no selected record; other_run = another run"
            ),
            "failure_classification": (
                "measurement failures include wrong jump, action/app exception, "
                "invalid duration, pending-intent residue, changed read-only "
                "snapshot, new submit/resume/tool/model/memory-write request and "
                "unexpected or duplicate requests; business-contract failures "
                "include label update, target chapters, inventory success "
                "evidence, first-failure record, report contract and target UI text"
            ),
            "window_request_expectation": WINDOW_REQUEST_EXPECTATION,
            "no_machine_duration_threshold": True,
            "no_online_extrapolation": True,
            "no_model_adoption_claim": True,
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
        {"group": group, "sample": record.get("sample"), "reason": record.get("measurement_error")}
        for group in GROUPS for record in records[group]
        if record.get("measurement_error")
    ]
    business_contract_failures = [
        {"group": group, "sample": record.get("sample"), "reason": record.get("business_error")}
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
        "quantile_algorithm": QUANTILE_ALGORITHM,
        "validity_definition": VALIDITY_DEFINITION,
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
        f"# {config['run_id']} 记忆回查定位计时（断网合成）",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：将工作台记忆定位点击改为 `on_click` 回调单次渲染（3 次只读 GET），并更新离线计时脚本、专项测试、脱敏归档与交接；未修改执行、权限、存储、API、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "",
        "## 测量口径",
        "",
        f"- 时钟：`{config['measurement']['clock']}`。起点为可见目标记忆卡内 `定位来源运行` 按钮点击之前，终点为该次 AppTest 点击运行返回之后。",
        "- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话；不复用上一采样状态。",
        "- 首轮（不计时）：`2026-06-02` 华南 `C300` 概览，库存首次 `inventory_timeout`、同运行重试成功；次轮（不计时）：`2026-06-01` 华东销售；随后显式点击 `加载记忆`，停在次轮销售并保持记忆已加载。",
        "- 两组分别从工作记忆或情景记忆卡按可见层级、摘要与来源标签唯一选卡，点击卡内 `定位来源运行` 回到同一首轮概览；不按内部 `run_id` 下标选卡。",
        "- 逐样本核验：实际选中首轮、来源标签更新为当前选中/其他运行、目标三章（销售汇总/库存快照/仓库制度原文）、库存成功证据、首次失败记录、只读快照不变，且无新提交/恢复/工具/模型调用/记忆写入/重复请求；错跳或异常计测量失败，样本不丢弃。",
        f"- 窗口请求口径：{WINDOW_REQUEST_EXPECTATION}。",
        "- 统计：P50 为 `statistics.median`；P95 为最近秩 `ceil(0.95 * n) - 1`；仅按有效样本计算；逐条样本保留 6 位小数毫秒，汇总四舍五入到 2 位小数；不设机器耗时门槛。",
        "- 不宣称线上性能、真实浏览器渲染、真实网络/数据库/模型或模型采纳；本归档仅用于合成离线路径复算。",
        "",
        "## 正式实测",
        "",
        "| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 业务状态 | 测量失败 | 业务契约失败 | 实际选中 | 标签更新 | 目标三章 | 库存成功证据 | 首败记录 | 只读快照 | 无新提交/恢复/调用/写入 | 无重复请求 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        row = metrics["groups"][group]
        status = ", ".join(
            f"{name}:{count}" for name, count in row["business_status"].items()
        ) or "—"
        checks = row["checks"]
        lines.append(
            f"| {group} | {row['label']} | {row['valid']}/{row['total']} | "
            f"{row['excluded']} | {_fmt(row['failure_rate'])} | "
            f"{_fmt(row['duration_ms']['p50'])} | {_fmt(row['duration_ms']['p95'])} | "
            f"{status} | {row['measurement_failed']} | {row['business_contract_failed']} | "
            f"{checks['selected_run_ok']}/{row['total']} | "
            f"{checks['label_update_ok']}/{row['total']} | "
            f"{checks['target_sections_ok']}/{row['total']} | "
            f"{checks['inventory_success_evidence_ok']}/{row['total']} | "
            f"{checks['first_failure_record_ok']}/{row['total']} | "
            f"{checks['read_only_snapshot_ok']}/{row['total']} | "
            f"{checks['no_submit_ok']}/{row['total']} | "
            f"{checks['no_duplicate_request_ok']}/{row['total']} |"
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
        "- 业务状态按实际选中记录统计：`first_overview` 为首轮概览；`second_sales` 为仍停在次轮销售；`no_selection` 为未选中；`other_run` 为其他运行。",
        "- 测量失败单列于 `metrics.json` 的 `measurement_failures`：错跳、动作/应用异常、无效时长、待定位意图残留、只读快照变化、新提交/恢复/工具/模型/记忆写入请求、窗口请求模式不符或重复请求等。",
        "- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：来源标签未更新、目标三章、库存成功证据、首败记录、报告契约或目标界面文本不符。",
        "- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中；不丢样、不调参续命。",
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，Streamlit {config['environment']['streamlit']}，httpx {config['environment']['httpx']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；使用进程内 FastAPI `TestClient`、合成 `DemoPlanner`、合成业务工具、固定演示快照与内存 SQLite 记忆存储。",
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
        "- 仅验证 Streamlit AppTest 中记忆卡内 `定位来源运行` 点击到本次点击运行返回的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务、真实模型或生产环境延迟。",
        "- 计时窗口包含 `on_click` 回调后单次进程内渲染与只读查询，均为合成替身；不外推为线上交互耗时，也不涉及真实模型采纳或真实超时等待。",
        "- 首轮库存首次超时与重试由离线合成工具注入，重试路径包含生产固定退避；它不是真实网络超时等待。",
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
    print(f"wrote {display_output_path(output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
