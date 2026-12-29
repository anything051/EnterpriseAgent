"""EA-071 offline AppTest timing for second-round overview submission.

Each sample starts from an independent, identical workbench state: a fresh
in-process FastAPI app, session store, memory store, analyst login, demo policy
and thread. The first overview (2026-06-01, 华南, C300) runs untimed and must
succeed. The second overview (2026-06-02, 华南, C300) then runs either with the
inventory tool healthy or with it persistently failing.

The monotonic clock wraps only the second-round ``生成报告`` form submission
click through the AppTest rerun return. First-round execution, form-field
preparation, environment setup, validation and archive writing are outside the
timed window. Failure-group partial reports that satisfy the report contract
are valid business samples; measurement failures are recorded separately and
stay in the denominator.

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

from enterprise_rag.apps.enterprise_agent.contracts import InventoryData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/unit"))

from test_workbench_api import (  # noqa: E402
    ANALYST_TOKEN,
    APP,
    ENDPOINT,
    _FakeRedisFactory,
    _all_text,
    _click,
    _select,
    _set_question,
)
from test_demo_rehearsal import (  # noqa: E402
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _select_option,
)
from test_comparison_rehearsal import (  # noqa: E402
    SOUTH_FIRST_TEXT,
    THRESHOLD_CAPTION,
    _submit,
)
from test_workbench_scenarios import _block_text, _section_blocks  # noqa: E402
from test_overview_failure_rehearsal import (  # noqa: E402
    EARLIER_OVERVIEW_QUESTION,
    MISSING_INVENTORY_CAPTION,
    OVERVIEW_QUESTION,
    PARTIAL_STATUS,
    OverviewFailureHarness,
    _assert_first_report,
    _assert_second_report,
    _assert_sales_binding,
    _runs,
)

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-071-overview-submit-timing-v1"
RUN_ID_PREFIX = "ea-071-overview-submit-timing"
BRANCH = "sol/ea-071-overview-submit-timing"
BASE_SHORT_SHA = "2f785577"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
    "ea-063f-failure-timing-20261228-165622-c3fce5e6",
)
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 30
GROUPS = ("normal", "failure")

FIRST_DAY = "2026-06-01"
SECOND_DAY = "2026-06-02"
REGION = "华南"
SKU = "C300"

GROUP_SPECS = {
    "normal": {
        "label": "次轮库存正常",
        "expected_business_status": "completed",
        "expected_tools": (
            "sales_summary", "inventory_status", "warehouse_policy",
        ),
        "expected_tool_call_delta": 3,
        "expected_attempt_delta": 3,
        "expected_planner_call_delta": 2,
        "expected_run_delta": 1,
        "expect_inventory": True,
        "expect_partial": False,
    },
    "failure": {
        "label": "次轮库存持续失败",
        "expected_business_status": "partial_missing_inventory",
        "expected_tools": (
            "sales_summary", "inventory_status", "inventory_status",
            "warehouse_policy",
        ),
        "expected_tool_call_delta": 4,
        "expected_attempt_delta": 4,
        "expected_planner_call_delta": 2,
        "expected_run_delta": 1,
        "expect_inventory": False,
        "expect_partial": True,
    },
}

QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

TIMED_WINDOW_DEFINITION = (
    "monotonic clock reads only immediately before the second-round "
    "form submit button '生成报告' click through the AppTest rerun return"
)

VALIDITY_DEFINITION = (
    "valid = measurement_ok and business_contract_ok; a contract-compliant "
    "partial missing-inventory report counts as a valid failure-group sample; "
    "invalid samples stay in the per-group denominator"
)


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
        "python scripts/overview_submit_timing.py "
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


def _assert_normal_second_report(report: dict, *, first: dict) -> dict:
    assert report["status"] == "completed"
    assert report["stop_reason"] == "done"
    assert report["missing_tools"] == []
    assert [item["source_type"] for item in report["evidence"]] == [
        "sql", "api", "document",
    ]
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "库存快照", "仓库制度原文",
    ]
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1, False),
        ("inventory_status", "ok", "ok", 1, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    assert report["retries"] == 0
    assert report["reused_results"] == 0
    sales_id, sales_key = _assert_sales_binding(
        report, day=SECOND_DAY, region=REGION, expected_text=SALES_SECOND_TEXT,
    )
    assert sales_id != first["sales_id"]
    assert sales_key != first["sales_key"]
    assert first["sales_id"] not in {
        item["evidence_id"] for item in report["evidence"]
    }
    assert first["sales_key"] not in {
        step["execution_key"] for step in report["audit"]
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
    inventory_step = next(
        step for step in report["audit"] if step["tool"] == "inventory_status"
    )
    assert inventory_step["evidence_id"] == inventory["evidence_id"]
    assert inventory["evidence_id"] != first["inventory_id"]
    assert inventory_step["execution_key"] != first["inventory_key"]
    assert first["inventory_id"] not in {
        item["evidence_id"] for item in report["evidence"]
    }
    assert first["inventory_key"] not in {
        step["execution_key"] for step in report["audit"]
    }
    return {
        "sales_id": sales_id,
        "sales_key": sales_key,
        "inventory_id": inventory["evidence_id"],
        "inventory_key": inventory_step["execution_key"],
    }


def _business_status(report: dict | None) -> str:
    if not report:
        return "missing_report"
    status = report.get("status")
    if status == "completed":
        return "completed"
    if status == "partial":
        if report.get("missing_tools") == ["inventory_status"]:
            return "partial_missing_inventory"
        return "partial_other"
    return f"other:{status}"


def _report_evidence_summary(report: dict) -> tuple[bool, bool, bool]:
    sql_items = [
        item for item in report.get("evidence", []) if item["source_type"] == "sql"
    ]
    sales_ok = (
        len(sql_items) == 1
        and sql_items[0]["parameters"] == {"day": SECOND_DAY, "region": REGION}
        and sql_items[0]["data"] == {
            "order_count": 1, "units": 6, "revenue_cents": 48000,
        }
    )
    policy_ok = any(
        item["source_type"] == "document" for item in report.get("evidence", [])
    )
    api_items = [
        item for item in report.get("evidence", []) if item["source_type"] == "api"
    ]
    inventory_ok = len(api_items) == 1 and api_items[0]["data"] == {
        "sku": "C300", "snapshot": SNAPSHOT,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    return sales_ok, policy_ok, inventory_ok


def _evaluate_ui(group: str, text: str, sections: Sequence[str]) -> dict:
    sales_ok = SALES_SECOND_TEXT in text
    policy_ok = POLICY_PASSAGE in text
    old_sales_absent = SOUTH_FIRST_TEXT not in text
    if group == "normal":
        status_ok = "缺少依据：" not in text and "已取得部分结果" not in text
        inventory_ok = STOCK_C300_TEXT in text and THRESHOLD_CAPTION in text
        no_stale_inventory = "缺少依据：库存快照" not in text
        sections_ok = (
            len(sections) == 3 and any("库存快照" in section for section in sections)
        )
    else:
        status_ok = (
            PARTIAL_STATUS in text
            and "缺少依据：库存快照" in text
            and "缺失依据关联：库存快照" in text
            and "审计序号 2 · 失败 · 库存服务不可用" in text
            and "审计序号 3 · 失败 · 库存服务不可用" in text
            and "说明：全局停止原因仅描述任务整体，不等同于某个具体工具失败。" in text
            and MISSING_INVENTORY_CAPTION in text
            and "共 4 条审计记录 · 成功 2 · 拒绝 0 · 失败 2 · 其中已确认复用 0 条" in text
            and text.count("结果摘要：库存服务暂不可用，未取得有效结果") == 2
        )
        inventory_ok = status_ok
        no_stale_inventory = (
            STOCK_C300_TEXT not in text
            and THRESHOLD_CAPTION not in text
            and "高于安全库存" not in text
        )
        sections_ok = (
            len(sections) == 2
            and not any("库存快照" in section for section in sections)
            and any("销售汇总" in section and SALES_SECOND_TEXT in section for section in sections)
            and any("仓库制度" in section and POLICY_PASSAGE in section for section in sections)
        )
    return {
        "sales_ok": sales_ok,
        "policy_ok": policy_ok,
        "old_sales_absent": old_sales_absent,
        "status_ok": status_ok,
        "inventory_ok": inventory_ok,
        "no_stale_inventory": no_stale_inventory,
        "sections_ok": sections_ok,
    }


def _snapshot(session: "SampleSession") -> dict:
    return {
        "http_count": len(session.harness.http_log),
        "puts": len(session.harness.requests("PUT")),
        "runs": len(session.harness.store.runs),
        "planner": len(session.harness.planner.calls),
        "tools": len(session.harness.tools.calls),
        "attempts": len(session.harness.store.attempt_rows),
    }


def _find_submit_button(app: AppTest):
    return next(button for button in app.button if button.label == "生成报告")


def click_submit_button(button, clock: Callable[[], float] = time.perf_counter) -> TimedCall:
    return execute_timed(lambda: button.click().run(), clock)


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
        self.first_binding: dict | None = None
        self.before: dict | None = None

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

        _submit(
            app, kind="overview", day=FIRST_DAY, region=REGION,
            question=EARLIER_OVERVIEW_QUESTION, sku=SKU,
        )
        if app.exception or app.error:
            raise RuntimeError("first_submit_app_error")
        puts = self.harness.requests("PUT")
        if len(puts) != 1:
            raise RuntimeError("first_round_submit_count")
        self.first_run_id = puts[0]["path"].split("/")[5]
        runs = _runs(self.harness, self.thread_id)
        if len(runs) != 1:
            raise RuntimeError("first_round_run_count")
        first_report = runs[0]["report"]
        self.first_binding = _assert_first_report(
            first_report, day=FIRST_DAY, region=REGION,
            expected_text=SOUTH_FIRST_TEXT,
        )
        first_text = _all_text(app)
        if (
            SOUTH_FIRST_TEXT not in first_text
            or STOCK_C300_TEXT not in first_text
            or POLICY_PASSAGE not in first_text
            or THRESHOLD_CAPTION not in first_text
            or "缺少依据：" in first_text
        ):
            raise RuntimeError("first_round_render")
        if len(_section_blocks(app)) != 3:
            raise RuntimeError("first_round_sections")

        self.harness.tools.fail_inventory = self.group == "failure"
        _select(app, "任务类型", "overview")
        _select_option(app, "销售日期", SECOND_DAY)
        _select_option(app, "区域", REGION)
        _select_option(app, "商品", SKU)
        _set_question(app, OVERVIEW_QUESTION)
        if app.exception or app.error:
            raise RuntimeError("second_round_prepare_app_error")
        if (
            next(box for box in app.selectbox if box.label == "任务类型").value != "overview"
            or next(box for box in app.selectbox if box.label == "销售日期").value != SECOND_DAY
            or next(box for box in app.selectbox if box.label == "区域").value != REGION
            or next(box for box in app.selectbox if box.label == "商品").value != SKU
            or next(area for area in app.text_area if area.label == "问题").value != OVERVIEW_QUESTION
        ):
            raise RuntimeError("second_round_form_state")
        before_text = _all_text(app)
        if (
            SOUTH_FIRST_TEXT not in before_text
            or STOCK_C300_TEXT not in before_text
            or SALES_SECOND_TEXT in before_text
        ):
            raise RuntimeError("second_round_before_render")
        self.app = app
        self.before = _snapshot(self)

    def submit_button(self):
        assert self.app is not None
        return _find_submit_button(self.app)


def measure_session(
    session: SampleSession,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    spec = GROUP_SPECS[session.group]
    before = session.before if session.before is not None else _snapshot(session)
    button = session.submit_button()
    timed = click_submit_button(button, clock)
    duration_ms = timed.duration_ms

    measurement_reasons: list[str] = []
    business_reasons: list[str] = []

    if timed.error is not None:
        measurement_reasons.append(f"action_exception:{type(timed.error).__name__}")
    app_exception_count = _element_count(session.app.exception)
    app_error_count = _element_count(session.app.error)
    if app_exception_count:
        measurement_reasons.append("app_exception")
    if app_error_count:
        measurement_reasons.append("app_error")
    if not valid_duration_ms(duration_ms):
        measurement_reasons.append("invalid_duration")

    window_requests = session.harness.http_log[before["http_count"]:]
    window_puts = [entry for entry in window_requests if entry["method"] == "PUT"]
    timed_get_count = sum(1 for entry in window_requests if entry["method"] == "GET")
    timed_put_count = len(window_puts)
    timed_other_write_count = sum(
        1 for entry in window_requests if entry["method"] not in {"GET", "PUT"}
    )
    forbidden = [
        entry for entry in window_requests
        if (
            entry["method"] == "POST"
            and (
                entry["path"].endswith("/resume")
                or entry["path"] == "/agent/tasks"
            )
        )
        or (
            entry["method"] == "GET"
            and entry["path"].startswith("/agent/memories")
        )
    ]
    submit_count_ok = timed_put_count == 1
    if not submit_count_ok:
        measurement_reasons.append("submit_count_mismatch")
    if forbidden:
        measurement_reasons.append("forbidden_request_in_window")

    new_run_id: str | None = None
    same_thread_ok = False
    if timed_put_count == 1:
        entry = window_puts[0]
        parts = entry["path"].split("/")
        if (
            entry.get("status") == 200
            and len(parts) == 6
            and parts[1:3] == ["agent", "threads"]
            and parts[3] == session.thread_id
            and parts[4] == "runs"
            and parts[5]
            and parts[5] != session.first_run_id
        ):
            new_run_id = parts[5]
            same_thread_ok = True
        if not same_thread_ok:
            measurement_reasons.append("submit_target_mismatch")

    runs_after: list[dict] = []
    runs_ok = False
    task_ok = False
    if new_run_id is not None:
        try:
            runs_after = _runs(session.harness, session.thread_id)
            runs_by_id = {row["run_id"]: row for row in runs_after}
            runs_ok = (
                len(runs_after) == 2
                and set(runs_by_id) == {session.first_run_id, new_run_id}
            )
            if new_run_id in runs_by_id:
                task_ok = runs_by_id[new_run_id]["task"] == {
                    "kind": "overview", "question": OVERVIEW_QUESTION,
                    "day": SECOND_DAY, "region": REGION, "sku": SKU,
                }
        except Exception as exc:  # noqa: BLE001
            measurement_reasons.append(f"runs_fetch_exception:{type(exc).__name__}")
    else:
        runs_by_id = {}
    if new_run_id is not None and not runs_ok:
        measurement_reasons.append("same_thread_new_run_mismatch")
    if new_run_id is not None and not task_ok:
        measurement_reasons.append("second_task_mismatch")

    planner_delta = len(session.harness.planner.calls) - before["planner"]
    tools_delta = len(session.harness.tools.calls) - before["tools"]
    attempts_delta = len(session.harness.store.attempt_rows) - before["attempts"]
    runs_delta = len(session.harness.store.runs) - before["runs"]
    call_increment_ok = (
        planner_delta == spec["expected_planner_call_delta"]
        and tools_delta == spec["expected_tool_call_delta"]
        and attempts_delta == spec["expected_attempt_delta"]
        and runs_delta == spec["expected_run_delta"]
    )
    if planner_delta != spec["expected_planner_call_delta"]:
        measurement_reasons.append("planner_call_delta_mismatch")
    if tools_delta != spec["expected_tool_call_delta"]:
        measurement_reasons.append("tool_call_delta_mismatch")
    if attempts_delta != spec["expected_attempt_delta"]:
        measurement_reasons.append("attempt_delta_mismatch")
    if runs_delta != spec["expected_run_delta"]:
        measurement_reasons.append("run_delta_mismatch")

    new_attempts = [
        row for row in session.harness.store.attempt_rows
        if new_run_id is not None and str(row["run"]) == new_run_id
    ]
    attempt_tools_ok = [row["tool"] for row in new_attempts] == list(spec["expected_tools"])
    if new_run_id is not None and not attempt_tools_ok:
        measurement_reasons.append("attempt_tool_sequence_mismatch")

    second_report = None
    if new_run_id is not None and new_run_id in runs_by_id:
        second_report = runs_by_id[new_run_id].get("report")
    business_status = _business_status(second_report)
    report_contract_ok = False
    sales_evidence_ok = False
    policy_evidence_ok = False
    inventory_result_ok = False
    no_inventory_reuse_ok = False
    reuse_absent_ok = False

    if second_report is None:
        business_reasons.append("second_report_missing")
    else:
        sales_evidence_ok, policy_evidence_ok, inventory_evidence_ok = (
            _report_evidence_summary(second_report)
        )
        try:
            if session.group == "normal":
                _assert_normal_second_report(
                    second_report, first=session.first_binding,
                )
            else:
                _assert_second_report(
                    second_report, day=SECOND_DAY, region=REGION,
                    expected_text=SALES_SECOND_TEXT, first=session.first_binding,
                )
            report_contract_ok = True
        except AssertionError:
            business_reasons.append("report_contract_mismatch")
        first_ids = {
            item["evidence_id"] for item in second_report.get("evidence", [])
        } | {step.get("evidence_id") for step in second_report.get("audit", [])}
        first_keys = {
            step.get("execution_key") for step in second_report.get("audit", [])
        }
        no_inventory_reuse_ok = (
            session.first_binding["inventory_id"] not in first_ids
            and session.first_binding["inventory_key"] not in first_keys
        )
        reuse_absent_ok = (
            second_report.get("reused_results") == 0
            and all(not step.get("reused") for step in second_report.get("audit", []))
        )
        if not reuse_absent_ok:
            measurement_reasons.append("reused_result_detected")
        if session.group == "normal":
            inventory_result_ok = inventory_evidence_ok and report_contract_ok
        else:
            inventory_steps = [
                step for step in second_report.get("audit", [])
                if step.get("tool") == "inventory_status"
            ]
            inventory_result_ok = (
                len(inventory_steps) == 2
                and all(step.get("status") == "failed" for step in inventory_steps)
                and all(step.get("code") == "inventory_unavailable" for step in inventory_steps)
                and [step.get("attempt") for step in inventory_steps] == [1, 2]
                and not inventory_evidence_ok
                and all(
                    row.get("evidence") is None
                    for row in new_attempts
                    if row.get("tool") == "inventory_status"
                )
            )
        if not no_inventory_reuse_ok:
            measurement_reasons.append("inventory_reuse_detected")
        if not inventory_result_ok:
            business_reasons.append("inventory_result_mismatch")
        if not sales_evidence_ok:
            business_reasons.append("sales_480_evidence_mismatch")
        if not policy_evidence_ok:
            business_reasons.append("policy_evidence_mismatch")

    try:
        ui_text = _all_text(session.app)
        sections = [_block_text(block) for block in _section_blocks(session.app)]
    except Exception as exc:  # noqa: BLE001
        ui_text = ""
        sections = []
        business_reasons.append(f"render_exception:{type(exc).__name__}")
    ui = _evaluate_ui(session.group, ui_text, sections)
    if not ui["sales_ok"]:
        business_reasons.append("ui_sales_mismatch")
    if not ui["policy_ok"]:
        business_reasons.append("ui_policy_mismatch")
    if not ui["old_sales_absent"]:
        business_reasons.append("ui_stale_sales")
    if not ui["status_ok"]:
        business_reasons.append("ui_status_mismatch")
    if not ui["inventory_ok"]:
        business_reasons.append("ui_inventory_mismatch")
    if not ui["no_stale_inventory"]:
        business_reasons.append("ui_stale_inventory")
    if not ui["sections_ok"]:
        business_reasons.append("ui_sections_mismatch")

    measurement_ok = not measurement_reasons
    business_contract_ok = not business_reasons
    valid = measurement_ok and business_contract_ok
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
        "submit_increment_ok": submit_count_ok,
        "same_thread_new_run_ok": same_thread_ok and runs_ok and task_ok,
        "second_task_ok": task_ok,
        "sales_480_evidence_ok": sales_evidence_ok,
        "policy_evidence_ok": policy_evidence_ok,
        "inventory_result_ok": inventory_result_ok,
        "no_stale_inventory_ok": ui["no_stale_inventory"],
        "no_inventory_reuse_ok": no_inventory_reuse_ok,
        "call_increment_ok": call_increment_ok,
        "attempt_tools_ok": attempt_tools_ok,
        "reuse_absent_ok": reuse_absent_ok,
        "planner_call_delta": planner_delta,
        "tool_call_delta": tools_delta,
        "attempt_delta": attempts_delta,
        "run_delta": runs_delta,
        "timed_request_count": len(window_requests),
        "timed_get_count": timed_get_count,
        "timed_put_count": timed_put_count,
        "timed_other_write_count": timed_other_write_count,
        "forbidden_request_count": len(forbidden),
        "app_exception_count": app_exception_count,
        "app_error_count": app_error_count,
        "ui_sales_ok": ui["sales_ok"],
        "ui_policy_ok": ui["policy_ok"],
        "ui_old_sales_absent": ui["old_sales_absent"],
        "ui_status_ok": ui["status_ok"],
        "ui_inventory_ok": ui["inventory_ok"],
        "ui_sections_ok": ui["sections_ok"],
    }


def failure_record(group: str, *, phase: str, index: int, reason: str) -> dict:
    spec = GROUP_SPECS[group]
    return {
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
        "submit_increment_ok": False,
        "same_thread_new_run_ok": False,
        "second_task_ok": False,
        "sales_480_evidence_ok": False,
        "policy_evidence_ok": False,
        "inventory_result_ok": False,
        "no_stale_inventory_ok": False,
        "no_inventory_reuse_ok": False,
        "call_increment_ok": False,
        "attempt_tools_ok": False,
        "reuse_absent_ok": False,
        "planner_call_delta": None,
        "tool_call_delta": None,
        "attempt_delta": None,
        "run_delta": None,
        "timed_request_count": None,
        "timed_get_count": None,
        "timed_put_count": None,
        "timed_other_write_count": None,
        "forbidden_request_count": None,
        "app_exception_count": None,
        "app_error_count": None,
        "ui_sales_ok": False,
        "ui_policy_ok": False,
        "ui_old_sales_absent": False,
        "ui_status_ok": False,
        "ui_inventory_ok": False,
        "ui_sections_ok": False,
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
    metadata: dict[str, dict] = {}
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
        if isinstance(record["timed_request_count"], int)
    ]
    attempts = len(records)
    checks = (
        "submit_increment_ok",
        "same_thread_new_run_ok",
        "second_task_ok",
        "sales_480_evidence_ok",
        "policy_evidence_ok",
        "inventory_result_ok",
        "no_stale_inventory_ok",
        "no_inventory_reuse_ok",
        "call_increment_ok",
        "attempt_tools_ok",
        "reuse_absent_ok",
        "ui_sales_ok",
        "ui_policy_ok",
        "ui_old_sales_absent",
        "ui_status_ok",
        "ui_inventory_ok",
        "ui_sections_ok",
    )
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
            for name in checks
        },
        "timed_request_count": {
            "min": min(timed_counts) if timed_counts else None,
            "max": max(timed_counts) if timed_counts else None,
            "total": sum(timed_counts),
        },
        "delta_means": {
            "planner_call": _mean(
                record["planner_call_delta"] for record in valid
                if isinstance(record.get("planner_call_delta"), int)
            ),
            "tool_call": _mean(
                record["tool_call_delta"] for record in valid
                if isinstance(record.get("tool_call_delta"), int)
            ),
            "attempt": _mean(
                record["attempt_delta"] for record in valid
                if isinstance(record.get("attempt_delta"), int)
            ),
            "run": _mean(
                record["run_delta"] for record in valid
                if isinstance(record.get("run_delta"), int)
            ),
        },
    }


def _mean(values) -> float | None:
    ordered = list(values)
    if not ordered:
        return None
    return round(statistics.fmean(ordered), 2)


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
        "legacy_archives_read_only": list(LEGACY_OUTPUT_NAMES),
        "scope": (
            "offline AppTest timing of the second-round overview form submission "
            "on the EA-070F cross-day path (2026-06-01 华南 C300 success, then "
            "2026-06-02 华南 C300 with normal inventory or persistent inventory "
            "failure); independent fresh state per sample; no real model, database, "
            "network, browser, or holdout; independent archive that never overwrites "
            "legacy EA-042/EA-054/EA-063F runs"
        ),
        "first_round": {
            "kind": "overview",
            "question": EARLIER_OVERVIEW_QUESTION,
            "day": FIRST_DAY,
            "region": REGION,
            "sku": SKU,
            "expected_status": "completed",
            "expected_sales_text": SOUTH_FIRST_TEXT,
            "timed": False,
        },
        "second_round": {
            "kind": "overview",
            "question": OVERVIEW_QUESTION,
            "day": SECOND_DAY,
            "region": REGION,
            "sku": SKU,
            "expected_sales_text": SALES_SECOND_TEXT,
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
            }
            for group in GROUPS
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before clicking the second-round form submit button '生成报告'",
            "end": "immediately after that AppTest rerun returns",
            "timed_window": TIMED_WINDOW_DEFINITION,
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
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "validity_definition": VALIDITY_DEFINITION,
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
        f"# {config['run_id']} 概览次轮提交计时（断网合成）",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：新增离线概览提交计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "",
        "## 测量口径",
        "",
        f"- 时钟：`{config['measurement']['clock']}`。起点为次轮表单提交按钮 `生成报告` 点击之前，终点为该次 AppTest 重跑返回之后。",
        "- 每样本独立同等初态：全新进程内 FastAPI 应用、会话存储、记忆存储、AppTest 工作台、分析员登录、演示制度与会话；不复用上一采样状态。",
        "- 首轮（不计时）：`2026-06-01` 华南 `C300` 概览成功；次轮（计时）：`2026-06-02` 华南 `C300`，分库存正常与库存持续失败两组。",
        "- 两组：`normal`（库存正常，完成报告）与 `failure`（库存两次失败，符合契约的部分报告，`missing_tools=['inventory_status']`）。",
        "- 计时窗口之外：首轮提交与校验、故障开关、次轮字段选择与问题输入、报告/证据/审计/旧值/请求校验、归档写入。",
        "- 故障组部分结果符合契约即计为有效业务样本；业务状态（`completed` / `partial_missing_inventory`）与测量失败分列。",
        "- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮两组各一次，并交替起始组。",
        "- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。",
        "- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。",
        "- 不设任何机器相关耗时阈值；不宣称线上性能或真实超时等待；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。",
        "",
        "## 正式实测",
        "",
        "| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 业务状态 | 测量失败 | 业务契约失败 | 新增提交 | 同线程新运行 | 480 元销售 | 制度 | 库存结果 | 无旧库存 | 调用增量 | 无复用 |",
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
            f"{checks['submit_increment_ok']}/{row['total']} | "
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
        "- 测量失败单列于 `metrics.json` 的 `measurement_failures`：动作/应用异常、无效时长、新增提交或同线程新运行不符、禁用请求、调用增量不符、库存/销售/制度证据被复用等。",
        "- 业务契约失败单列于 `metrics.json` 的 `business_contract_failures`：报告契约、480 元销售证据、制度证据、库存结果、无旧库存或界面文本不符。",
        "- 失败与排除逐条保留在 `samples.jsonl`、`metrics.json` 的 `failures` 与各组分母中。",
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，Streamlit {config['environment']['streamlit']}，httpx {config['environment']['httpx']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；使用进程内 FastAPI `TestClient`、合成 `DemoPlanner`、合成业务工具与固定演示快照。",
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
        "- 计时窗口包含进程内 LangGraph 执行与 AppTest 重绘，但均为合成替身；不外推为线上提交耗时，也不涉及真实超时等待。",
        "- 故障组计时窗口包含生产重试路径中 0.15 秒的固定重试间隔（`sessions.RETRY_DELAY`）；它是本地固定退避，不是真实网络超时等待，也不外推线上超时。",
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
