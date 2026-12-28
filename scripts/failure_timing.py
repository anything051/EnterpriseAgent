"""Offline AppTest timing for workbench history switching on failure scenarios.

The measurement reuses the EA-054 AppTest selection pattern with a fixed
overview task input. It preconstructs one neutral history record and three
target reports: normal, inventory timeout retried successfully, and permanent
inventory failure with a partial report. The monotonic clock wraps only the
workbench history selection ``select(target).run()`` call; fault injection,
service execution, login, preparation, reset, validation, and archive writing
all stay outside that window.

It does not use a browser, network, database, model, or holdout data. The
recorded numbers only describe this synthetic in-process AppTest environment
and must not be used to claim an online bottleneck, speedup, or optimization
benefit. Each run writes to an independent archive directory and refuses to
overwrite legacy EA-042/EA-054/EA-063 archives or any populated target.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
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
from enterprise_rag.apps.enterprise_agent.contracts import (
    SNAPSHOT,
    InventoryData,
    SalesData,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest
from enterprise_rag.core.citations import DocumentLocator, Evidence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/unit"))

from test_workbench_evidence import (  # noqa: E402
    ANALYST_TOKEN,
    APP,
    ENDPOINT,
    FakeWorkbenchAPI,
    _rendered_text,
)

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-063f-failure-timing-v1"
RUN_ID_PREFIX = "ea-063f-failure-timing"
BRANCH = "sol/ea-063f-failure-timing"
BASE_SHORT_SHA = "1be3936f"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
    "ea-063-failure-timing-20261228-154150-3dff5541",
)
THREAD_ID = "thread-demo"
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 1
GROUPS = ("normal", "transient", "permanent")
NEUTRAL = "neutral"

TASK_INPUT = {
    "kind": "overview",
    "question": "汇总指定日期和区域的销售，查询指定商品库存，并引用盘点差异登记时限。",
    "day": "2026-06-01",
    "region": "华东",
    "sku": "A100",
}

SALES_TEXT = "2026-06-01 华东：4 笔订单，共 11 件，销售额 ¥2,380.00。"
STOCK_TEXT = "A100 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。"
POLICY_TEXT = "盘点差异须在 24 小时内登记。"
INVENTORY_THRESHOLD_CAPTION = (
    "安全库存对比：A100 · 可用量 17 · 安全库存 10 · 高于安全库存 7 · "
    "固定快照 qh-2026-06-v1"
)

SALES_ID = "ev-sales-a"
STOCK_ID = "ev-stock-a"
POLICY_ID = "ev-policy-a"

NEUTRAL_MARKERS = (
    "未取得有效结果。已达到模型调用预算。",
    "已达到模型调用预算",
    "本次报告没有业务章节",
    "本次任务没有工具调用记录",
)

ALL_TARGET_MARKERS = (
    "已完成",
    "已取得部分结果",
    "缺少依据",
    "安全库存对比：",
    SALES_TEXT,
    STOCK_TEXT,
    POLICY_TEXT,
)

QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

HISTORY_PAYLOAD_DEFINITION = (
    "byte length of the fake GET /agent/threads/thread-demo/runs response body: "
    "compact UTF-8 JSON (json.dumps(..., ensure_ascii=False, separators=(',', ':'))), "
    "including the neutral record and all three target reports"
)

TIMED_REQUESTS_DEFINITION = (
    "requests made from immediately before the workbench history selectbox "
    "select(target).run() through that AppTest rerun return; preparation, reset, "
    "validation, and archive writing are excluded"
)

EXPECTED_TIMED_REQUESTS = [
    "GET /agent/session",
    "GET /agent/threads",
    "GET /agent/threads/thread-demo/runs",
]

GROUP_SPECS = {
    "normal": {
        "label": "正常完成",
        "target_index": 1,
        "status_marker": "已完成",
        "audit_summary": "共 3 条审计记录 · 成功 3 · 拒绝 0 · 失败 0 · 其中已确认复用 0 条",
        "audit_order": [
            "**1. 销售汇总**",
            "**2. 库存快照**",
            "**3. 仓库制度**",
        ],
        "retry_caption": "重试 0 次 · 恢复时复用结果 0 条",
        "expected_markers": [
            SALES_TEXT,
            STOCK_TEXT,
            POLICY_TEXT,
            INVENTORY_THRESHOLD_CAPTION,
        ],
        "stale_markers": [
            "缺少依据",
            "缺失依据关联",
            "库存依据缺失",
            "重试 1 次",
            "库存服务超时",
            "库存结果无效",
            "已取得部分结果",
        ],
        "expect_missing": False,
        "expect_inventory_threshold": True,
        "expect_sales": True,
        "expect_policy": True,
        "expect_retry": False,
    },
    "transient": {
        "label": "库存超时重试成功",
        "target_index": 2,
        "status_marker": "已完成",
        "audit_summary": "共 5 条审计记录 · 成功 3 · 拒绝 1 · 失败 1 · 其中已确认复用 0 条",
        "audit_order": [
            "**1. 销售汇总**",
            "**2. 库存快照**",
            "**3. 库存快照**",
            "**4. 销售汇总**",
            "**5. 仓库制度**",
        ],
        "retry_caption": "重试 1 次 · 恢复时复用结果 0 条",
        "expected_markers": [
            SALES_TEXT,
            STOCK_TEXT,
            POLICY_TEXT,
            INVENTORY_THRESHOLD_CAPTION,
            "库存服务超时，未取得有效结果",
            "该依据已取得，未重复运行",
        ],
        "stale_markers": [
            "缺少依据",
            "缺失依据关联",
            "库存依据缺失",
            "重试 0 次",
            "库存结果无效",
            "已取得部分结果",
            "需核对",
        ],
        "expect_missing": False,
        "expect_inventory_threshold": True,
        "expect_sales": True,
        "expect_policy": True,
        "expect_retry": True,
    },
    "permanent": {
        "label": "库存永久失败部分报告",
        "target_index": 3,
        "status_marker": "已取得部分结果",
        "audit_summary": "共 3 条审计记录 · 成功 2 · 拒绝 0 · 失败 1 · 其中已确认复用 0 条",
        "audit_order": [
            "**1. 销售汇总**",
            "**2. 库存快照**",
            "**3. 仓库制度**",
        ],
        "retry_caption": "重试 0 次 · 恢复时复用结果 0 条",
        "expected_markers": [
            SALES_TEXT,
            POLICY_TEXT,
            "缺少依据：库存快照",
            "缺失依据关联：库存快照",
            "审计序号 2 · 失败 · 库存结果无效",
            "库存依据缺失：无法判断是否低于安全库存，不给出补货结论",
        ],
        "stale_markers": [
            STOCK_TEXT,
            "可用 17 件",
            "安全库存对比：",
            "高于安全库存",
            "重试 1 次",
            "库存服务超时",
            "已完成",
        ],
        "expect_missing": True,
        "expect_inventory_threshold": False,
        "expect_sales": True,
        "expect_policy": True,
        "expect_retry": False,
    },
}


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
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync "
        "python scripts/failure_timing.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = _normalized_path(Path(output))
    try:
        return resolved.relative_to(_normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


def execute_timed(
    action: Callable[[], object],
    clock: Callable[[], float] = time.perf_counter,
) -> "TimedCall":
    started = clock()
    error: Exception | None = None
    try:
        action()
    except Exception as exc:
        error = exc
    finally:
        ended = clock()
    return TimedCall((ended - started) * 1000.0, error)


@dataclass(frozen=True)
class TimedCall:
    duration_ms: float
    error: Exception | None = None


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


def _run_id(label: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"https://ea-063f.invalid/{label}"))


def _sales_evidence() -> dict:
    data = SalesData(order_count=4, units=11, revenue_cents=238000)
    return {
        "source_type": "sql",
        "evidence_id": SALES_ID,
        "snapshot": SNAPSHOT,
        "query_id": "daily_sales_v1",
        "parameters": {"day": "2026-06-01", "region": "华东"},
        "data": data.model_dump(mode="json"),
        "content_hash": content_digest(data),
    }


def _stock_evidence() -> dict:
    data = InventoryData(
        sku="A100", snapshot=SNAPSHOT, on_hand=24, reserved=7, safety_stock=10,
    )
    return {
        "source_type": "api",
        "evidence_id": STOCK_ID,
        "snapshot": SNAPSHOT,
        "endpoint": "/inventory/A100",
        "data": data.model_dump(mode="json"),
        "content_hash": content_digest(data),
    }


def _policy_evidence() -> dict:
    locator = DocumentLocator(
        version_id=uuid5(NAMESPACE_URL, "https://ea-063f.invalid/policy-version"),
        parser_profile_id="parser-ea063f",
        unit_id=uuid5(NAMESPACE_URL, "https://ea-063f.invalid/policy-unit"),
        start_line=1,
        end_line=2,
        paragraph_id="para-ea063f",
        start=0,
        end=len(POLICY_TEXT),
        chunk_id=uuid5(NAMESPACE_URL, "https://ea-063f.invalid/policy-chunk"),
        heading_path=["盘点差异"],
    )
    document = Evidence(
        evidence_id=POLICY_ID,
        scope_id="scope-ea063f",
        source_id=uuid5(NAMESPACE_URL, "https://ea-063f.invalid/policy-source"),
        locator=locator,
        content=POLICY_TEXT,
        content_hash=sha256(POLICY_TEXT.encode("utf-8")).hexdigest(),
    )
    return {
        "source_type": "document",
        "evidence_id": POLICY_ID,
        "document": document.model_dump(mode="json"),
    }


def _sections(*, include_stock: bool) -> list[dict]:
    sections = [
        {"title": "销售汇总", "text": SALES_TEXT, "evidence_id": SALES_ID},
    ]
    if include_stock:
        sections.append(
            {"title": "库存快照", "text": STOCK_TEXT, "evidence_id": STOCK_ID}
        )
    sections.append(
        {"title": "仓库制度原文", "text": POLICY_TEXT, "evidence_id": POLICY_ID}
    )
    return sections


def _audit_step(
    *,
    call_id: str,
    tool: str,
    status: str,
    code: str,
    elapsed_ms: float,
    attempt: int,
    evidence_id: str | None = None,
    reused: bool = False,
) -> dict:
    return {
        "call_id": call_id,
        "tool": tool,
        "status": status,
        "code": code,
        "elapsed_ms": elapsed_ms,
        "attempt": attempt,
        "evidence_id": evidence_id,
        "reused": reused,
    }


def _report(
    run_id: str,
    *,
    status: str,
    stop_reason: str,
    sections: list[dict],
    evidence: list[dict],
    missing_tools: list[str],
    audit: list[dict],
    model_calls: int,
    retries: int = 0,
    reused_results: int = 0,
) -> dict:
    id_key = "task" + "_id"
    return {
        id_key: run_id,
        "status": status,
        "stop_reason": stop_reason,
        "sections": sections,
        "evidence": evidence,
        "missing_tools": missing_tools,
        "audit": audit,
        "model_calls": model_calls,
        "dropped_calls": 0,
        "elapsed_ms": 1500.0,
        "input_tokens": 10,
        "output_tokens": 20,
        "agent_steps": [],
        "retries": retries,
        "reused_results": reused_results,
    }


def build_history() -> list[dict]:
    neutral_id = _run_id("neutral")
    normal_id = _run_id("normal")
    transient_id = _run_id("transient")
    permanent_id = _run_id("permanent")
    neutral_report = _report(
        neutral_id,
        status="incomplete",
        stop_reason="model_budget",
        sections=[],
        evidence=[],
        missing_tools=[],
        audit=[],
        model_calls=1,
    )
    normal_report = _report(
        normal_id,
        status="completed",
        stop_reason="done",
        sections=_sections(include_stock=True),
        evidence=[_sales_evidence(), _stock_evidence(), _policy_evidence()],
        missing_tools=[],
        audit=[
            _audit_step(
                call_id="call-normal-sales", tool="sales_summary", status="ok",
                code="ok", elapsed_ms=12.5, attempt=1, evidence_id=SALES_ID,
            ),
            _audit_step(
                call_id="call-normal-stock", tool="inventory_status", status="ok",
                code="ok", elapsed_ms=15.0, attempt=1, evidence_id=STOCK_ID,
            ),
            _audit_step(
                call_id="call-normal-policy", tool="warehouse_policy", status="ok",
                code="ok", elapsed_ms=8.0, attempt=1, evidence_id=POLICY_ID,
            ),
        ],
        model_calls=2,
    )
    transient_report = _report(
        transient_id,
        status="completed",
        stop_reason="done",
        sections=_sections(include_stock=True),
        evidence=[_sales_evidence(), _stock_evidence(), _policy_evidence()],
        missing_tools=[],
        audit=[
            _audit_step(
                call_id="call-transient-sales", tool="sales_summary", status="ok",
                code="ok", elapsed_ms=12.5, attempt=1, evidence_id=SALES_ID,
            ),
            _audit_step(
                call_id="call-transient-stock-first", tool="inventory_status",
                status="failed", code="inventory_timeout", elapsed_ms=300.0, attempt=1,
            ),
            _audit_step(
                call_id="call-transient-stock-retry", tool="inventory_status",
                status="ok", code="ok", elapsed_ms=15.0, attempt=2,
                evidence_id=STOCK_ID,
            ),
            _audit_step(
                call_id="call-transient-sales-duplicate", tool="sales_summary",
                status="rejected", code="already_obtained", elapsed_ms=0.0, attempt=1,
            ),
            _audit_step(
                call_id="call-transient-policy", tool="warehouse_policy", status="ok",
                code="ok", elapsed_ms=8.0, attempt=1, evidence_id=POLICY_ID,
            ),
        ],
        model_calls=2,
        retries=1,
    )
    permanent_report = _report(
        permanent_id,
        status="partial",
        stop_reason="missing_evidence",
        sections=_sections(include_stock=False),
        evidence=[_sales_evidence(), _policy_evidence()],
        missing_tools=["inventory_status"],
        audit=[
            _audit_step(
                call_id="call-permanent-sales", tool="sales_summary", status="ok",
                code="ok", elapsed_ms=12.5, attempt=1, evidence_id=SALES_ID,
            ),
            _audit_step(
                call_id="call-permanent-stock", tool="inventory_status",
                status="failed", code="inventory_invalid", elapsed_ms=25.0, attempt=1,
            ),
            _audit_step(
                call_id="call-permanent-policy", tool="warehouse_policy", status="ok",
                code="ok", elapsed_ms=8.0, attempt=1, evidence_id=POLICY_ID,
            ),
        ],
        model_calls=2,
    )
    return [
        {
            "run_id": neutral_id,
            "task": dict(TASK_INPUT),
            "started_at": "2026-06-01T12:04:00+00:00",
            "report": neutral_report,
        },
        {
            "run_id": normal_id,
            "task": dict(TASK_INPUT),
            "started_at": "2026-06-01T12:03:00+00:00",
            "report": normal_report,
        },
        {
            "run_id": transient_id,
            "task": dict(TASK_INPUT),
            "started_at": "2026-06-01T12:02:00+00:00",
            "report": transient_report,
        },
        {
            "run_id": permanent_id,
            "task": dict(TASK_INPUT),
            "started_at": "2026-06-01T12:01:00+00:00",
            "report": permanent_report,
        },
    ]


def _evidence_digest_errors(history: Sequence[dict]) -> list[str]:
    errors: list[str] = []
    for index, run in enumerate(history):
        for item in run["report"]["evidence"]:
            kind = item.get("source_type")
            if kind == "sql":
                data = SalesData.model_validate(item["data"])
                if item.get("content_hash") != content_digest(data):
                    errors.append(f"record {index} sql digest mismatch")
            elif kind == "api":
                data = InventoryData.model_validate(item["data"])
                if item.get("content_hash") != content_digest(data):
                    errors.append(f"record {index} api digest mismatch")
                if item.get("endpoint") != f"/inventory/{data.sku}":
                    errors.append(f"record {index} inventory endpoint mismatch")
            elif kind == "document":
                document = item.get("document") or {}
                content = document.get("content")
                if not isinstance(content, str) or document.get("content_hash") != sha256(
                    content.encode("utf-8")
                ).hexdigest():
                    errors.append(f"record {index} policy digest mismatch")
            else:
                errors.append(f"record {index} unknown evidence source")
    return errors


def validate_history(history: Sequence[dict]) -> None:
    if len(history) != len(GROUPS) + 1:
        raise AssertionError(
            f"expected {len(GROUPS) + 1} history records, got {len(history)}"
        )
    identifiers = [run["run_id"] for run in history]
    if len(set(identifiers)) != len(history):
        raise AssertionError("history run identifiers are not unique")
    for run in history:
        SessionRun.model_validate(run)
        if run["task"] != TASK_INPUT:
            raise AssertionError("history task inputs are not fixed to the same overview input")
    digest_errors = _evidence_digest_errors(history)
    if digest_errors:
        raise AssertionError("; ".join(digest_errors))

    neutral, normal, transient, permanent = history
    if neutral["report"]["status"] != "incomplete":
        raise AssertionError("neutral record must be an incomplete report")
    if neutral["report"]["audit"] or neutral["report"]["sections"] or neutral["report"]["evidence"]:
        raise AssertionError("neutral record must not carry target report content")

    for label, run in (("normal", normal), ("transient", transient)):
        report = run["report"]
        if report["status"] != "completed" or report["missing_tools"]:
            raise AssertionError(f"{label} target must be a completed report without missing tools")
        if [section["title"] for section in report["sections"]] != [
            "销售汇总", "库存快照", "仓库制度原文",
        ]:
            raise AssertionError(f"{label} target sections are not complete")
        stock_item = next(
            item for item in report["evidence"] if item["source_type"] == "api"
        )
        threshold, reason = workbench_ui._inventory_threshold_result(stock_item, verified=True)
        if threshold is None or reason is not None:
            raise AssertionError(f"{label} target did not derive the fixed inventory threshold")
        if workbench_ui._inventory_threshold_caption(threshold) != INVENTORY_THRESHOLD_CAPTION:
            raise AssertionError(f"{label} target inventory threshold caption mismatch")
        if workbench_ui._missing_inventory_declared(report["missing_tools"]):
            raise AssertionError(f"{label} target falsely declares missing inventory")

    transient_report = transient["report"]
    if transient_report["retries"] != 1 or transient_report["reused_results"] != 0:
        raise AssertionError("transient target retry/reuse counters are invalid")
    if [
        (entry["tool"], entry["status"], entry["code"], entry["attempt"])
        for entry in transient_report["audit"]
    ] != [
        ("sales_summary", "ok", "ok", 1),
        ("inventory_status", "failed", "inventory_timeout", 1),
        ("inventory_status", "ok", "ok", 2),
        ("sales_summary", "rejected", "already_obtained", 1),
        ("warehouse_policy", "ok", "ok", 1),
    ]:
        raise AssertionError("transient target audit order does not match the retry contract")

    permanent_report = permanent["report"]
    if permanent_report["status"] != "partial" or permanent_report["stop_reason"] != "missing_evidence":
        raise AssertionError("permanent target must be a partial missing-evidence report")
    if permanent_report["missing_tools"] != ["inventory_status"]:
        raise AssertionError("permanent target must declare only missing inventory_status")
    if [section["title"] for section in permanent_report["sections"]] != [
        "销售汇总", "仓库制度原文",
    ]:
        raise AssertionError("permanent target must keep sales and policy sections")
    if [item["source_type"] for item in permanent_report["evidence"]] != ["sql", "document"]:
        raise AssertionError("permanent target must keep sales and policy evidence without inventory")
    if any(item["source_type"] == "api" for item in permanent_report["evidence"]):
        raise AssertionError("permanent target must not include inventory evidence")
    if not workbench_ui._missing_inventory_declared(permanent_report["missing_tools"]):
        raise AssertionError("permanent target did not declare missing inventory")


def compact_history_bytes(history: Sequence[dict]) -> int:
    return len(json.dumps(history, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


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


def audit_order_ok(text: str, expected_lines: Sequence[str]) -> bool:
    positions: list[int] = []
    cursor = 0
    for line in expected_lines:
        index = text.find(line, cursor)
        if index < 0:
            return False
        positions.append(index)
        cursor = index + len(line)
    return positions == sorted(positions) and len(positions) == len(expected_lines)


def evaluate_text(group: str, text: str) -> dict:
    spec = GROUP_SPECS[group]
    expected_markers = all(marker in text for marker in spec["expected_markers"])
    status_marker = spec["status_marker"] in text
    audit_summary = spec["audit_summary"] in text
    audit_order = audit_order_ok(text, spec["audit_order"])
    reuse_ok = "其中已确认复用 0 条" in text and "已复用" not in text
    retry_caption = spec["retry_caption"] in text
    stale_absent = all(marker not in text for marker in spec["stale_markers"])
    neutral_absent = all(marker not in text for marker in NEUTRAL_MARKERS)
    if spec["expect_missing"]:
        missing_ok = "缺少依据：库存快照" in text
    else:
        missing_ok = all(
            marker not in text
            for marker in ("缺少依据", "缺失依据关联", "库存依据缺失", "需核对")
        )
    if spec["expect_inventory_threshold"]:
        threshold_ok = INVENTORY_THRESHOLD_CAPTION in text and STOCK_TEXT in text
    else:
        threshold_ok = all(
            marker not in text
            for marker in ("安全库存对比：", STOCK_TEXT, "可用 17 件", "高于安全库存")
        )
    sales_ok = (SALES_TEXT in text) if spec["expect_sales"] else (SALES_TEXT not in text)
    policy_ok = (POLICY_TEXT in text) if spec["expect_policy"] else (POLICY_TEXT not in text)
    return {
        "expected_markers": expected_markers,
        "status_marker": status_marker,
        "audit_summary": audit_summary,
        "audit_order_ok": audit_order,
        "audit_reuse_ok": reuse_ok,
        "retry_caption": retry_caption,
        "stale_absent": stale_absent,
        "neutral_absent": neutral_absent,
        "no_missing_false_positive": missing_ok,
        "inventory_threshold_ok": threshold_ok,
        "sales_ok": sales_ok,
        "policy_ok": policy_ok,
    }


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
def fake_transport(fake: "RecordingFakeWorkbenchAPI"):
    original = httpx.Client.request
    httpx.Client.request = fake
    try:
        yield
    finally:
        httpx.Client.request = original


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


@dataclass
class GroupEnvironment:
    group: str
    history_records: int
    history_payload_bytes: int
    neutral_id: str
    target_id: str
    fake: RecordingFakeWorkbenchAPI
    app: AppTest
    setup_request_count: int


def _run_box(app: AppTest):
    return next(box for box in app.selectbox if box.label == "会话记录")


def _select_run_box(box, run_id: str) -> None:
    box.select(run_id).run()


def _select_run(app: AppTest, run_id: str) -> None:
    _select_run_box(_run_box(app), run_id)


def _neutral_text_ok(text: str) -> bool:
    return (
        all(marker in text for marker in NEUTRAL_MARKERS)
        and all(marker not in text for marker in ALL_TARGET_MARKERS)
    )


def _open_analyst_app(fake: RecordingFakeWorkbenchAPI) -> AppTest:
    with fake_transport(fake):
        app = AppTest.from_file(str(APP)).run()
        app.text_input[0].input(ANALYST_TOKEN).run()
    if app.exception or app.error:
        raise AssertionError("initial AppTest run reported an exception or error")
    return app


def prepare_group(group: str) -> GroupEnvironment:
    history = build_history()
    validate_history(history)
    fake = RecordingFakeWorkbenchAPI(threads_enabled=True, runs={THREAD_ID: history})
    app = _open_analyst_app(fake)
    neutral_id = history[0]["run_id"]
    target_id = history[GROUP_SPECS[group]["target_index"]]["run_id"]
    if _run_box(app).value != neutral_id:
        raise AssertionError("fixed neutral record was not selected after setup")
    if not _neutral_text_ok(_rendered_text(app)):
        raise AssertionError("neutral baseline did not render cleanly after setup")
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
        history_records=len(history),
        history_payload_bytes=actual_bytes,
        neutral_id=neutral_id,
        target_id=target_id,
        fake=fake,
        app=app,
        setup_request_count=len(fake.requests),
    )


def app_is_ready(env: GroupEnvironment) -> bool:
    try:
        if env.app.exception or env.app.error:
            return False
        if _run_box(env.app).value != env.neutral_id:
            return False
        return _neutral_text_ok(_rendered_text(env.app))
    except Exception:
        return False


def _element_count(elements) -> int:
    try:
        return len(elements)
    except TypeError:
        return 1 if elements else 0


def _reset_to_neutral(env: GroupEnvironment) -> tuple[str | None, int]:
    before = len(env.fake.requests)
    try:
        _select_run(env.app, env.neutral_id)
        if env.app.exception or env.app.error:
            return "reset_app_error", len(env.fake.requests) - before
        if _run_box(env.app).value != env.neutral_id:
            return "reset_selection_failed", len(env.fake.requests) - before
        if not _neutral_text_ok(_rendered_text(env.app)):
            return "reset_stale_output", len(env.fake.requests) - before
    except Exception as exc:
        return f"reset_exception:{type(exc).__name__}", len(env.fake.requests) - before
    return None, len(env.fake.requests) - before


def _history_snapshot(env: GroupEnvironment) -> str:
    return json.dumps(
        env.fake.runs[THREAD_ID], ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )


def measure_group_once(
    env: GroupEnvironment,
    clock: Callable[[], float] = time.perf_counter,
) -> dict:
    with fake_transport(env.fake):
        before_text = _rendered_text(env.app)
        before_neutral = _neutral_text_ok(before_text)
        neutral_selected_before = _run_box(env.app).value == env.neutral_id
        history_before = _history_snapshot(env)
        run_count_before = len(env.fake.runs[THREAD_ID])
        requests_before = len(env.fake.requests)
        target_box = _run_box(env.app)
        timed = execute_timed(
            lambda: _select_run_box(target_box, env.target_id),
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
            target_selected = _run_box(env.app).value == env.target_id
        except Exception:
            target_selected = False
        try:
            after_text = _rendered_text(env.app)
        except Exception as exc:
            after_text = ""
            reasons.append(f"render_exception:{type(exc).__name__}")
        checks = evaluate_text(env.group, after_text)
        no_stale_output = before_neutral and checks["stale_absent"] and checks["neutral_absent"]
        if not neutral_selected_before:
            reasons.append("neutral_not_fixed_before")
        if not before_neutral:
            reasons.append("neutral_output_before")
        if not target_selected:
            reasons.append("selection_not_applied")
        if not checks["status_marker"]:
            reasons.append("unexpected_status")
        if not checks["expected_markers"]:
            reasons.append("unexpected_result")
        if not checks["audit_summary"]:
            reasons.append("audit_summary_mismatch")
        if not checks["audit_order_ok"]:
            reasons.append("audit_order_mismatch")
        if not checks["audit_reuse_ok"]:
            reasons.append("audit_reuse_mismatch")
        if not checks["retry_caption"]:
            reasons.append("retry_caption_mismatch")
        if not checks["no_missing_false_positive"]:
            reasons.append("missing_evidence_mismatch")
        if not checks["inventory_threshold_ok"]:
            reasons.append("inventory_threshold_mismatch")
        if not checks["sales_ok"] or not checks["policy_ok"]:
            reasons.append("section_retention_mismatch")
        if not no_stale_output:
            reasons.append("stale_output_after")
        duration_ms = timed.duration_ms
        if not valid_duration_ms(duration_ms):
            reasons.append("invalid_duration")
        timed_side_effects = business_side_effects(timed_requests)
        if timed_side_effects:
            reasons.append("business_write_or_reexecution")
        history_after = _history_snapshot(env)
        history_unchanged = history_after == history_before
        if not history_unchanged:
            reasons.append("history_changed")
        reset_error, reset_request_count = _reset_to_neutral(env)
        if reset_error is not None:
            reasons.append(reset_error)
        all_side_effects = business_side_effects(env.fake.requests)
        if all_side_effects and "business_write_or_reexecution" not in reasons:
            reasons.append("business_write_or_reexecution")
        run_count_after = len(env.fake.runs[THREAD_ID])
        record = {
            "group": env.group,
            "history_records": env.history_records,
            "history_payload_bytes": env.history_payload_bytes,
            "duration_ms": round(duration_ms, 6) if valid_duration_ms(duration_ms) else None,
            "valid": not reasons,
            "exclusion_reason": ";".join(reasons) if reasons else None,
            "neutral_selected_before": neutral_selected_before,
            "before_neutral": before_neutral,
            "target_selected": target_selected,
            "status_marker": checks["status_marker"],
            "expected_result": checks["expected_markers"],
            "audit_summary_ok": checks["audit_summary"],
            "audit_order_ok": checks["audit_order_ok"],
            "audit_reuse_ok": checks["audit_reuse_ok"],
            "retry_caption_ok": checks["retry_caption"],
            "no_missing_false_positive": checks["no_missing_false_positive"],
            "inventory_threshold_ok": checks["inventory_threshold_ok"],
            "sales_policy_ok": checks["sales_ok"] and checks["policy_ok"],
            "no_stale_output": no_stale_output,
            "app_exception_count": _element_count(env.app.exception),
            "app_error_count": _element_count(env.app.error),
            "timed_request_count": len(timed_requests),
            "timed_requests": [f"{method} {path}" for method, path in timed_requests],
            "timed_request_contract": [
                f"{method} {path}" for method, path in timed_requests
            ] == EXPECTED_TIMED_REQUESTS,
            "reset_request_count": reset_request_count,
            "reset_ok": reset_error is None,
            "business_side_effect_count": len(all_side_effects),
            "run_count_before": run_count_before,
            "run_count_after": run_count_after,
            "history_unchanged": history_unchanged,
        }
    return record


def failure_record(group: str, *, phase: str, index: int, reason: str) -> dict:
    return {
        "phase": phase,
        "group": group,
        "sample": index,
        "history_records": len(GROUPS) + 1,
        "history_payload_bytes": None,
        "duration_ms": None,
        "valid": False,
        "exclusion_reason": reason,
        "neutral_selected_before": False,
        "before_neutral": False,
        "target_selected": False,
        "status_marker": False,
        "expected_result": False,
        "audit_summary_ok": False,
        "audit_order_ok": False,
        "audit_reuse_ok": False,
        "retry_caption_ok": False,
        "no_missing_false_positive": False,
        "inventory_threshold_ok": False,
        "sales_policy_ok": False,
        "no_stale_output": False,
        "app_exception_count": None,
        "app_error_count": None,
        "timed_request_count": None,
        "timed_requests": [],
        "timed_request_contract": False,
        "reset_request_count": None,
        "reset_ok": False,
        "business_side_effect_count": None,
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
                    "history_records": len(GROUPS) + 1,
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
        len(GROUPS) + 1,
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
        "label": GROUP_SPECS[group]["label"],
        "history_records": history_records,
        "history_payload_bytes": history_payload_bytes,
        "total": attempts,
        "valid": len(valid),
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
        "target_selected": sum(1 for record in valid if record.get("target_selected")),
        "expected_result": sum(1 for record in valid if record.get("expected_result")),
        "audit_summary_ok": sum(1 for record in valid if record.get("audit_summary_ok")),
        "audit_order_ok": sum(1 for record in valid if record.get("audit_order_ok")),
        "audit_reuse_ok": sum(1 for record in valid if record.get("audit_reuse_ok")),
        "no_missing_false_positive": sum(
            1 for record in valid if record.get("no_missing_false_positive")
        ),
        "inventory_threshold_ok": sum(
            1 for record in valid if record.get("inventory_threshold_ok")
        ),
        "sales_policy_ok": sum(1 for record in valid if record.get("sales_policy_ok")),
        "no_stale_output": sum(1 for record in valid if record.get("no_stale_output")),
        "history_unchanged": sum(1 for record in valid if record.get("history_unchanged")),
        "no_business_side_effects": sum(
            1 for record in valid if record.get("business_side_effect_count") == 0
        ),
        "reset_ok": sum(1 for record in valid if record.get("reset_ok")),
        "timed_request_contract": sum(
            1 for record in valid if record.get("timed_request_contract")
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
        "install": "UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent",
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
        "scope": (
            "offline AppTest timing of workbench history selection from one fixed "
            "neutral record to preconstructed normal, inventory retry success, and "
            "permanent inventory failure partial reports; no real model, database, "
            "network, browser, or holdout; independent archive that never overwrites "
            "legacy EA-042/EA-054/EA-063 runs"
        ),
        "task": dict(TASK_INPUT),
        "neutral_record": {
            "position": 0,
            "status": "incomplete",
            "stop_reason": "model_budget",
            "shared_across_groups": True,
            "description": "same neutral incomplete overview record selected before every timed switch",
        },
        "groups": {
            group: {
                "label": GROUP_SPECS[group]["label"],
                "target_index": GROUP_SPECS[group]["target_index"],
                "history_records": metadata.get(group, {}).get(
                    "history_records", len(GROUPS) + 1
                ),
                "history_payload_bytes": metadata.get(group, {}).get("history_payload_bytes"),
                "setup_request_count": metadata.get(group, {}).get("setup_request_count"),
                "expected_status_marker": GROUP_SPECS[group]["status_marker"],
                "expected_audit_summary": GROUP_SPECS[group]["audit_summary"],
                "expected_audit_order": list(GROUP_SPECS[group]["audit_order"]),
                "expected_retry_caption": GROUP_SPECS[group]["retry_caption"],
                "expect_missing_inventory": GROUP_SPECS[group]["expect_missing"],
                "expect_inventory_threshold": GROUP_SPECS[group]["expect_inventory_threshold"],
            }
            for group in GROUPS
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before workbench history selectbox.select(target).run()",
            "end": "immediately after that AppTest rerun returns",
            "preparation_excluded": [
                "fault injection and preconstructed report construction",
                "service execution",
                "AppTest startup and token login",
                "environment preparation and history loading",
                "reset to the neutral record after each sample",
                "target, audit, missing-evidence, threshold, stale-output, and request validation",
                "archive writing",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "order": "balanced rotation across three groups; each round rotates the starting group",
            "attempt_policy": "fixed attempts per group; invalid samples stay in the failure denominator",
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "no_machine_duration_threshold": True,
            "no_optimization_claim": True,
            "history_payload_bytes_definition": HISTORY_PAYLOAD_DEFINITION,
            "timed_requests_definition": TIMED_REQUESTS_DEFINITION,
            "expected_timed_requests": EXPECTED_TIMED_REQUESTS,
            "timed_request_contract": (
                "read-only GETs only; no task submission, resume, memory write, "
                "source fetch, or history mutation"
            ),
            "reset": "outside timed window: select the neutral record through the same history selectbox",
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
        f"# {config['run_id']} 工作台失败场景切换计时（断网合成）",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：新增离线工作台切换计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "",
        "## 测量口径",
        "",
        f"- 时钟：`{config['measurement']['clock']}`。起点为工作台历史选择 `select(target).run()` 之前，终点为该次 AppTest 重跑返回之后。",
        "- 固定同一 `overview` 任务输入；每次从同一条中性 `incomplete` 历史记录切到目标报告，计时后切回中性记录。",
        "- 三组：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`）、`permanent`（库存永久失败，部分报告，`missing_tools=['inventory_status']`）。",
        "- 故障注入、报告预构造、服务执行、登录、准备、复位、校验与归档写入全部在计时窗口之外；不将服务执行耗时或旧样本重标为切换耗时。",
        "- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮三组各一次，并轮换起始组。",
        "- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。",
        "- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 6 位小数。",
        "- 不设任何机器相关耗时阈值；不宣称优化收益；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。",
        "",
        "## 有效样本汇总",
        "",
        "| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 目标状态 | 审计顺序 | 复用数 | 无缺失误报 | 库存阈值 | 无残留 | 无写入 | 复位 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        row = metrics["groups"][group]
        lines.append(
            f"| {group} | {row['label']} | {row['valid']}/{row['total']} | "
            f"{row['excluded']} | {_fmt(row['failure_rate'])} | "
            f"{_fmt(row['duration_ms']['p50'])} | {_fmt(row['duration_ms']['p95'])} | "
            f"{row['target_selected']}/{row['valid']} | {row['audit_order_ok']}/{row['valid']} | "
            f"{row['audit_reuse_ok']}/{row['valid']} | {row['no_missing_false_positive']}/{row['valid']} | "
            f"{row['inventory_threshold_ok']}/{row['valid']} | {row['no_stale_output']}/{row['valid']} | "
            f"{row['no_business_side_effects']}/{row['valid']} | {row['reset_ok']}/{row['valid']} |"
        )
    lines.extend([
        "",
        "## 请求与校验",
        "",
        "- 计时窗口内请求：只读 GET `/agent/session`、`/agent/threads`、`/agent/threads/thread-demo/runs`；无任务提交、恢复、记忆写入、原文读取或历史修改。",
        "- 逐次样本记录请求数、耗时、有效性、排除原因、目标状态、审计顺序与复用数、缺失依据、库存阈值、残留、复位与写入检查；字段见 `samples.jsonl`。",
        "- 失败分母保留在 `metrics.json` 的 `groups.*.total`、`valid`、`excluded`、`failure_rate` 与 `failures` 中。",
        "",
        "## 环境与复现",
        "",
        f"- Python {config['environment']['python']}，Streamlit {config['environment']['streamlit']}，httpx {config['environment']['httpx']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用进程内 `FakeWorkbenchAPI` 与固定合成报告。",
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
        "- 仅验证 Streamlit AppTest 中工作台历史选择的合成路径；不代表真实浏览器渲染、真实网络、真实 PostgreSQL/Redis/库存服务或生产环境延迟。",
        "- 报告为预构造的合成 `SessionRun`；故障注入与服务执行不在本计时窗口内，不能外推为服务性能或线上切换收益。",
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
