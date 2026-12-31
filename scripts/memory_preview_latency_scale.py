"""EA-090 offline read-path timing for memory preview across candidate scale.

Measures only the two fixed workbench preview presets through the real
in-process FastAPI ``TestClient`` route
``GET /agent/memories/context?query=<preset>&thread_id=<thread>&limit=8``.
This is distinct from EA-077/EA-078 source-locate click timing.

Two independent temporary SQLite memory stores are built from the EA-089
synthetic seeds (EA-087 valid/interference/below-threshold facts plus the
EA-089 default-preset facts):

- ``small``: the fixed EA-089 seed set only (17 record_session writes).
- ``large``: the same seeds plus 200 fixed, same-owner active memories whose
  text shares no query terms with either preset query.

Before timing, the script validates the real candidate counts at each memory
layer (working/episodic/semantic) passed to relevance selection and that both
presets select the same content order in both tiers. Candidate counts come
from the live selection input, never from write volume.

Each of the four ``(tier, preset)`` groups is warmed up separately and then
timed at least 30 times in a balanced rotation. The monotonic clock wraps only
the in-process TestClient GET through response return; database build,
validation and archive writing are outside the window. Per-sample durations
and status are archived in desensitized form (no tokens, owner, thread, run or
memory identifiers). Failures and order mismatches stay in the denominator.
No machine latency threshold is asserted and nothing is extrapolated to a
real network, browser, database, model or production path.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib import metadata as importlib_metadata
import importlib
import json
import math
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import time
from typing import Sequence
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests/unit") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests/unit"))

from test_memory_context_path import (  # noqa: E402
    QUERY as DEFAULT_QUERY,
    _auth,
    _create_thread,
    _seed,
)
from test_memory_context_truncation import (  # noqa: E402
    BELOW_THRESHOLD_DISTRACTORS,
    INTERFERENCE_DISTRACTORS,
    QUERY as INVENTORY_QUERY,
    VALID_FACTS,
)
from test_workbench_memory_preview import (  # noqa: E402
    DEFAULT_EXPECTED_ORDER,
    DUAL_PRESET_DEFAULT_FACTS,
    INVENTORY_EXPECTED_ORDER,
)
from test_workbench_api import (  # noqa: E402
    ANALYST_TOKEN,
    WorkbenchHarness,
    _FakeRedisFactory,
)
from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore  # noqa: E402
from enterprise_rag.apps.enterprise_agent.memory.service import (  # noqa: E402
    relevance_score,
)

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-090-memory-preview-latency-scale-v1"
RUN_ID_PREFIX = "ea-090-memory-preview-latency-scale"
BRANCH = "sol/ea-090-memory-preview-latency-scale"
BASE_SHORT_SHA = "afbe2687"
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 30
EXTRA_LARGE_COUNT = 200
LIMIT = 8
TIERS = ("small", "large")
PRESETS = ("default", "inventory")
GROUPS = (
    "small_default",
    "small_inventory",
    "large_default",
    "large_inventory",
)
PRESET_QUERIES = {
    "default": DEFAULT_QUERY,
    "inventory": INVENTORY_QUERY,
}
PRESET_LABELS = {
    "default": "默认示例问题",
    "inventory": "库存补货问题",
}
EXPECTED_ORDERS = {
    "default": tuple(DEFAULT_EXPECTED_ORDER),
    "inventory": tuple(INVENTORY_EXPECTED_ORDER),
}
EXPECTED_CANDIDATE_COUNTS = {
    "small": {"working": 0, "episodic": 17, "semantic": 17},
    "large": {"working": 0, "episodic": 217, "semantic": 217},
}
BASELINE_SOURCE = "EA-089 fixed EXPECTED_ORDERS (not small-tier observed order)"
REAL_BASE_TIME = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
ARCHIVE_FILES = ("config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl")


class ArchiveConflictError(ValueError):
    """Raised when an archive directory already exists and must not be overwritten."""


@dataclass(frozen=True)
class GroupSpec:
    group: str
    tier: str
    preset: str

    @property
    def label(self) -> str:
        return f"{self.tier}/{PRESET_LABELS[self.preset]}"

    @property
    def query(self) -> str:
        return PRESET_QUERIES[self.preset]


GROUP_SPECS = {
    f"{tier}_{preset}": GroupSpec(f"{tier}_{preset}", tier, preset)
    for tier in TIERS
    for preset in PRESETS
}


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{RUN_ID_PREFIX}-{stamp}-{uuid4().hex[:8]}"


def allocate_default_output() -> tuple[str, Path]:
    for _ in range(20):
        run_id = new_run_id()
        output = ARCHIVE_ROOT / run_id
        if not output.exists():
            return run_id, output
    raise ArchiveConflictError("unable to allocate a unique default output directory")


def validate_output_dir(output: Path) -> None:
    if output.exists():
        raise ArchiveConflictError(f"output directory already exists: {output.name}")


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = Path(output).resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return "<external>"


def build_reproduce_command(*, samples: int, warmup: int) -> str:
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent "
        "python scripts/memory_preview_latency_scale.py "
        f"--samples {samples} --warmup {warmup}"
    )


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


def _base_seed_records() -> tuple[tuple[str, str, int, str], ...]:
    """Return the fixed EA-089 seed set as (record_id, fact_key, day, content)."""
    records: list[tuple[str, str, int, str]] = []
    for record in (
        *VALID_FACTS,
        *INTERFERENCE_DISTRACTORS,
        *BELOW_THRESHOLD_DISTRACTORS,
    ):
        records.append((record.record_id, record.fact_key, record.day, record.content))
    for fact_key, content, day in DUAL_PRESET_DEFAULT_FACTS:
        records.append((fact_key.replace(":", "_"), fact_key, day, content))
    return tuple(records)


def extra_scale_records(count: int = EXTRA_LARGE_COUNT) -> tuple[dict, ...]:
    """Fixed same-owner active memories whose text has no overlap with either query."""
    records = []
    for index in range(1, count + 1):
        records.append({
            "fact_key": f"fact:scale_archive_{index:03d}",
            "content": f"第{index}号归档箱甲存放纸质文件清单",
            "occurred_at": (REAL_BASE_TIME + timedelta(days=30 + index)).isoformat(),
        })
    return tuple(records)


def seed_tier(client, token: str, *, extra_count: int) -> dict:
    """Seed one independent tier through the real POST /agent/memories/sessions route."""
    base_records = _base_seed_records()
    for record_id, fact_key, day, content in base_records:
        response = _seed(
            client,
            token,
            thread_id=f"ea090_seed_{record_id}",
            run_id=f"run_{record_id}",
            messages=[{"role": "user", "content": "保存设置。"}],
            occurred_at=(REAL_BASE_TIME + timedelta(days=day - 1)).isoformat(),
            facts=[{
                "kind": "fact",
                "fact_key": fact_key,
                "content": content,
                "confidence": 0.9,
            }],
        )
        assert len(response["semantic"]) == 1
    extras = extra_scale_records(extra_count)
    nonzero_scores = 0
    for index, record in enumerate(extras, start=1):
        response = _seed(
            client,
            token,
            thread_id=f"ea090_scale_{index:03d}",
            run_id=f"run_scale_{index:03d}",
            messages=[{"role": "user", "content": "保存设置。"}],
            occurred_at=record["occurred_at"],
            facts=[{
                "kind": "fact",
                "fact_key": record["fact_key"],
                "content": record["content"],
                "confidence": 0.9,
            }],
        )
        assert len(response["semantic"]) == 1
        for item in (response["episodic"], *response["semantic"]):
            if relevance_score(DEFAULT_QUERY, item) or relevance_score(INVENTORY_QUERY, item):
                nonzero_scores += 1
    return {
        "base_records": len(base_records),
        "extra_records": len(extras),
        "seeded_records": len(base_records) + len(extras),
        "extra_nonzero_query_scores": nonzero_scores,
    }


def _parse_context_payload(payload: object, *, expected_query: str) -> dict:
    """Safely interpret a context response payload without retaining its content."""
    json_ok = isinstance(payload, dict)
    structure_ok = False
    structure_reason = None
    contents: list[str] = []
    if json_ok:
        items = payload.get("items")
        if not isinstance(items, list):
            structure_reason = "malformed_payload"
        else:
            structure_ok = True
            for item in items:
                if not isinstance(item, dict):
                    structure_ok = False
                    structure_reason = "malformed_payload"
                    break
                content = item.get("content")
                if not isinstance(content, str):
                    structure_ok = False
                    structure_reason = "missing_content"
                    break
                contents.append(content)
    query_echo_ok = bool(json_ok and payload.get("query") == expected_query)
    return {
        "json_ok": json_ok,
        "structure_ok": structure_ok,
        "structure_reason": structure_reason,
        "query_echo_ok": query_echo_ok,
        "contents": contents if structure_ok else [],
    }


def capture_context(client, token: str, thread_id: str, query: str, *, limit: int = LIMIT) -> dict:
    """Run one context read while capturing the real candidates passed to selection."""
    service_module = importlib.import_module(
        "enterprise_rag.apps.enterprise_agent.memory.service"
    )
    original = service_module.select_relevant_memories
    captured: dict = {}

    def spy(records, query, limit=5):
        candidates = list(records)
        counts = Counter(item.tier for item in candidates)
        captured["candidate_counts"] = {
            tier: counts.get(tier, 0) for tier in ("working", "episodic", "semantic")
        }
        captured["candidate_total"] = len(candidates)
        captured["selection_limit"] = limit
        return original(candidates, query, limit=limit)

    error_type = None
    response = None
    service_module.select_relevant_memories = spy
    try:
        try:
            response = client.get(
                "/agent/memories/context",
                headers=_auth(token),
                params={"query": query, "thread_id": thread_id, "limit": limit},
            )
        except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
            error_type = type(exc).__name__
    finally:
        service_module.select_relevant_memories = original

    status_code = response.status_code if response is not None else None
    payload = None
    json_ok = False
    if response is not None and status_code == 200:
        try:
            payload = response.json()
            json_ok = isinstance(payload, dict)
        except Exception:  # noqa: BLE001 - malformed body is a recorded failure
            json_ok = False
    parsed = _parse_context_payload(payload if json_ok else None, expected_query=query)
    return {
        "status_code": status_code,
        "exception_type": error_type,
        "json_ok": json_ok,
        "structure_ok": parsed["structure_ok"],
        "structure_reason": parsed["structure_reason"],
        "query_echo_ok": parsed["query_echo_ok"],
        "candidate_counts": captured.get("candidate_counts", {}),
        "candidate_total": captured.get("candidate_total"),
        "selection_limit": captured.get("selection_limit"),
        "selected_count": len(parsed["contents"]),
        "contents": parsed["contents"],
    }


def evaluate_control(tier: str, preset: str, captured: dict) -> dict:
    """Judge pre-measurement validation against fixed EA-089 expectations."""
    expected_counts = EXPECTED_CANDIDATE_COUNTS[tier]
    counts = captured.get("candidate_counts") or {}
    contents = tuple(captured.get("contents") or ())
    expected_order = EXPECTED_ORDERS[preset]
    counts_match = counts == expected_counts
    order_matches = contents == expected_order
    control_ok = bool(
        captured.get("exception_type") is None
        and captured.get("status_code") == 200
        and captured.get("json_ok")
        and captured.get("structure_ok")
        and captured.get("query_echo_ok")
        and counts_match
        and order_matches
        and captured.get("selected_count") == len(expected_order)
    )
    row = {key: value for key, value in captured.items() if key != "contents"}
    row.update({
        "expected_candidate_counts": expected_counts,
        "candidate_counts_match": counts_match,
        "order_matches_expected": order_matches,
        "order_length": len(contents),
        "control_ok": control_ok,
    })
    return row


def _timed_request(
    spec: GroupSpec,
    client,
    token: str,
    thread_id: str,
    baseline_order: tuple[str, ...],
    *,
    round_no: int,
    sample_no: int,
    order_position: int,
    limit: int = LIMIT,
) -> dict:
    error_type = None
    response = None
    start = time.perf_counter_ns()
    try:
        response = client.get(
            "/agent/memories/context",
            headers=_auth(token),
            params={"query": spec.query, "thread_id": thread_id, "limit": limit},
        )
    except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
        error_type = type(exc).__name__
    end = time.perf_counter_ns()
    duration_ms = round((end - start) / 1_000_000.0, 6)

    status_code = response.status_code if response is not None else None
    json_ok = False
    payload = None
    if response is not None and status_code == 200:
        try:
            payload = response.json()
            json_ok = isinstance(payload, dict)
        except Exception:  # noqa: BLE001 - malformed body is a recorded failure
            json_ok = False
    parsed = _parse_context_payload(payload if json_ok else None, expected_query=spec.query)
    structure_ok = parsed["structure_ok"]
    structure_reason = parsed["structure_reason"]
    contents = parsed["contents"]
    query_echo_ok = parsed["query_echo_ok"]
    item_count = len(contents)
    within_limit_ok = structure_ok and item_count <= limit
    order_ok = structure_ok and tuple(contents) == baseline_order

    measurement_ok = (
        error_type is None
        and status_code == 200
        and valid_duration_ms(duration_ms)
    )
    contract_ok = structure_ok and query_echo_ok and within_limit_ok and order_ok
    valid = measurement_ok and contract_ok

    failure_reason = None
    if not valid:
        if error_type is not None:
            failure_reason = "exception"
        elif status_code != 200:
            failure_reason = "non_200_status"
        elif not valid_duration_ms(duration_ms):
            failure_reason = "invalid_duration"
        elif not json_ok:
            failure_reason = "invalid_json"
        elif not structure_ok:
            failure_reason = structure_reason or "malformed_payload"
        elif not query_echo_ok:
            failure_reason = "query_echo_mismatch"
        elif not within_limit_ok:
            failure_reason = "over_limit"
        elif not order_ok:
            failure_reason = "order_mismatch"

    return {
        "group": spec.group,
        "tier": spec.tier,
        "preset": spec.preset,
        "round": round_no,
        "sample": sample_no,
        "order_position": order_position,
        "duration_ms": duration_ms,
        "status_code": status_code,
        "valid": valid,
        "measurement_ok": measurement_ok,
        "contract_ok": contract_ok,
        "query_echo_ok": query_echo_ok,
        "within_limit_ok": within_limit_ok,
        "order_ok": order_ok,
        "item_count": item_count,
        "failure_reason": failure_reason,
        "exception_type": error_type,
    }


def _build_tier(
    name: str,
    *,
    extra_count: int,
    monkeypatch: pytest.MonkeyPatch,
    stack: ExitStack,
) -> dict:
    import enterprise_rag.api.main as main_module
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    temp_dir = stack.enter_context(tempfile.TemporaryDirectory(prefix=f"ea090_{name}_"))
    store_path = Path(temp_dir) / f"ea090_{name}.sqlite3"
    harness = WorkbenchHarness(monkeypatch)
    harness.memory_store.close()
    harness.memory_store = SQLiteMemoryStore(store_path)
    app = harness.build_app()
    client = stack.enter_context(TestClient(app))
    harness.client = client
    thread_id = _create_thread(client, ANALYST_TOKEN)
    seed_stats = seed_tier(client, ANALYST_TOKEN, extra_count=extra_count)
    return {
        "name": name,
        "client": client,
        "thread_id": thread_id,
        "seed_stats": seed_stats,
    }


def run_measurement(samples: int, warmup: int) -> tuple[dict[str, list[dict]], dict[str, list[dict]], dict]:
    if samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if warmup < 0:
        raise ValueError("warmup must be non-negative")

    monkeypatch = pytest.MonkeyPatch()
    try:
        with ExitStack() as stack:
            runtimes = {
                "small": _build_tier(
                    "small", extra_count=0, monkeypatch=monkeypatch, stack=stack,
                ),
                "large": _build_tier(
                    "large", extra_count=EXTRA_LARGE_COUNT,
                    monkeypatch=monkeypatch, stack=stack,
                ),
            }

            # Pre-measurement validation: real candidate counts and selected order.
            validation: dict = {
                "tiers": {},
                "candidate_growth": {},
                "order_identical_across_tiers": {},
                "expected_order_match": {},
                "baseline_source": BASELINE_SOURCE,
                "valid_control": True,
                "invalid_controls": [],
                "seeded_writes": {},
                "extra_records": {
                    "count": EXTRA_LARGE_COUNT,
                    "extra_nonzero_query_scores": sum(
                        runtime["seed_stats"]["extra_nonzero_query_scores"]
                        for runtime in runtimes.values()
                    ),
                },
            }
            observed_orders: dict[str, dict[str, tuple[str, ...]]] = {
                tier: {} for tier in TIERS
            }
            for tier in TIERS:
                runtime = runtimes[tier]
                validation["tiers"][tier] = {}
                validation["seeded_writes"][tier] = runtime["seed_stats"]["seeded_records"]
                for preset in PRESETS:
                    captured = capture_context(
                        runtime["client"], ANALYST_TOKEN, runtime["thread_id"],
                        PRESET_QUERIES[preset],
                    )
                    observed_orders[tier][preset] = tuple(captured.get("contents") or ())
                    row = evaluate_control(tier, preset, captured)
                    validation["tiers"][tier][preset] = row
                    validation["expected_order_match"][f"{tier}_{preset}"] = row[
                        "order_matches_expected"
                    ]
                    if not row["control_ok"]:
                        validation["valid_control"] = False
                        validation["invalid_controls"].append(f"{tier}_{preset}")
            for preset in PRESETS:
                small_counts = validation["tiers"]["small"][preset].get("candidate_counts") or {}
                large_counts = validation["tiers"]["large"][preset].get("candidate_counts") or {}
                validation["candidate_growth"][preset] = {
                    layer: large_counts.get(layer, 0) - small_counts.get(layer, 0)
                    for layer in ("working", "episodic", "semantic")
                }
                validation["order_identical_across_tiers"][preset] = (
                    observed_orders["small"][preset] == observed_orders["large"][preset]
                )

            # Warm up each group separately (interleaved across groups).
            warmup_records: dict[str, list[dict]] = {group: [] for group in GROUPS}
            for warm_index in range(1, warmup + 1):
                for position, group in enumerate(GROUPS, start=1):
                    spec = GROUP_SPECS[group]
                    runtime = runtimes[spec.tier]
                    record = _timed_request(
                        spec, runtime["client"], ANALYST_TOKEN, runtime["thread_id"],
                        EXPECTED_ORDERS[spec.preset],
                        round_no=0, sample_no=warm_index, order_position=position,
                    )
                    record["warmup"] = warm_index
                    record["phase"] = "warmup"
                    warmup_records[group].append(record)

            # Timed measurement: balanced rotation across the four groups.
            records: dict[str, list[dict]] = {group: [] for group in GROUPS}
            for round_index in range(samples):
                offset = round_index % len(GROUPS)
                order = GROUPS[offset:] + GROUPS[:offset]
                for position, group in enumerate(order, start=1):
                    spec = GROUP_SPECS[group]
                    runtime = runtimes[spec.tier]
                    record = _timed_request(
                        spec, runtime["client"], ANALYST_TOKEN, runtime["thread_id"],
                        EXPECTED_ORDERS[spec.preset],
                        round_no=round_index + 1, sample_no=round_index + 1,
                        order_position=position,
                    )
                    record["phase"] = "measure"
                    records[group].append(record)

            metadata = {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "validation": validation,
                "environment": collect_environment(),
            }
            return records, warmup_records, metadata
    finally:
        monkeypatch.undo()


def _pkg_version(name: str) -> str | None:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return None


def collect_environment() -> dict:
    import sqlite3

    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
        "fastapi": _pkg_version("fastapi"),
        "httpx": _pkg_version("httpx"),
        "langgraph": _pkg_version("langgraph"),
        "streamlit": _pkg_version("streamlit"),
        "pytest": _pkg_version("pytest"),
        "install": "UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent",
        "network": False,
        "browser": "none",
        "database": "independent temporary SQLite store per tier (small/large)",
        "transport": "in-process FastAPI TestClient",
        "model": "none (memory read path only; no planner or tool calls)",
        "base_short_sha": BASE_SHORT_SHA,
    }


def summarize_group(spec: GroupSpec, records: list[dict]) -> dict:
    valid_records = [record for record in records if record["valid"]]
    durations = [record["duration_ms"] for record in valid_records]
    exclusion_reasons = Counter(
        record["failure_reason"] for record in records if not record["valid"]
    )
    item_counts = [record["item_count"] for record in records]
    attempts = len(records)
    excluded = attempts - len(valid_records)
    return {
        "group": spec.group,
        "tier": spec.tier,
        "preset": spec.preset,
        "label": spec.label,
        "attempts": attempts,
        "total": attempts,
        "n": len(valid_records),
        "valid": len(valid_records),
        "excluded": excluded,
        "failure_rate": round(excluded / attempts, 4) if attempts else 0.0,
        "exclusion_reasons": dict(exclusion_reasons),
        "duration_ms": summarize_values(durations),
        "measurement_ok": sum(1 for record in records if record["measurement_ok"]),
        "measurement_failed": sum(1 for record in records if not record["measurement_ok"]),
        "contract_ok": sum(1 for record in records if record["contract_ok"]),
        "contract_failed": sum(1 for record in records if not record["contract_ok"]),
        "status_counts": dict(Counter(str(record["status_code"]) for record in records)),
        "checks": {
            "query_echo_ok": sum(1 for record in records if record["query_echo_ok"]),
            "within_limit_ok": sum(1 for record in records if record["within_limit_ok"]),
            "order_ok": sum(1 for record in records if record["order_ok"]),
        },
        "item_count": {
            "min": min(item_counts) if item_counts else None,
            "max": max(item_counts) if item_counts else None,
        },
    }


def build_config(
    *,
    samples: int,
    warmup: int,
    metadata: dict,
    output: Path,
    run_id: str,
) -> dict:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "run_id": run_id,
        "created_at": metadata["created_at"],
        "base_short_sha": BASE_SHORT_SHA,
        "branch": BRANCH,
        "scope": (
            "offline in-process TestClient timing of GET /agent/memories/context "
            "limit=8 for the two fixed EA-088 preview presets on independent small "
            "and large temporary SQLite memory stores seeded from the EA-089 "
            "synthetic facts; large adds 200 fixed same-owner active memories with "
            "no query overlap; candidate counts come from the live selection input; "
            "no product change, no existing archive change, no token or identifier "
            "in the archive, no network, no model, no holdout"
        ),
        "groups": {
            group: {
                "group": group,
                "tier": spec.tier,
                "preset": spec.preset,
                "label": spec.label,
                "query": spec.query,
            }
            for group, spec in GROUP_SPECS.items()
        },
        "tiers": {
            "small": {
                "base_seed_records": metadata["validation"]["seeded_writes"]["small"],
                "extra_records": 0,
            },
            "large": {
                "base_seed_records": len(_base_seed_records()),
                "extra_records": EXTRA_LARGE_COUNT,
            },
        },
        "measurement": {
            "clock": "time.perf_counter_ns (monotonic)",
            "unit": "milliseconds",
            "start": "immediately before the in-process TestClient GET /agent/memories/context call",
            "end": "immediately after that TestClient GET returns the response object",
            "timed_window": (
                "monotonic clock reads wrap only the in-process TestClient "
                "GET /agent/memories/context?query=<preset>&thread_id=<thread>&limit=8 "
                "read through response return"
            ),
            "preparation_excluded": [
                "temporary SQLite store creation and EA-089/extra seed writes",
                "pre-measurement candidate-count and selected-order validation",
                "per-group warmup requests",
                "per-sample response JSON decoding and contract validation",
                "archive writing",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "order": "balanced rotation across the four (tier, preset) groups; each round rotates the starting group",
            "attempt_policy": "fixed attempts per group; invalid samples stay in the failure denominator",
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": {
                "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
                "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
                "empty": "null",
            },
            "validity_definition": (
                "valid = measurement_ok and contract_ok; exception, non-200 status or "
                "invalid duration are measurement failures; invalid JSON, malformed "
                "payload (items not a list, item not an object, missing content), "
                "query echo, limit or selected-order mismatches are contract failures; "
                "selected order is judged against fixed EA-089 EXPECTED_ORDERS, never "
                "the small-tier observed order; invalid samples stay in the per-group "
                "denominator and are excluded from quantiles"
            ),
            "baseline_source": BASELINE_SOURCE,
            "no_machine_duration_threshold": True,
            "no_online_extrapolation": True,
        },
        "environment": metadata["environment"],
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": build_reproduce_command(samples=samples, warmup=warmup),
        "output": display_output_path(output),
    }


def build_metrics(config: dict, records: dict[str, list[dict]], warmup_records: dict[str, list[dict]], validation: dict) -> dict:
    failures = [
        record
        for group in GROUPS
        for record in records[group]
        if not record["valid"]
    ]
    warmup_summary = {}
    for group in GROUPS:
        group_warmups = warmup_records[group]
        warmup_summary[group] = {
            "attempts": len(group_warmups),
            "valid": sum(1 for record in group_warmups if record["valid"]),
            "excluded": sum(1 for record in group_warmups if not record["valid"]),
            "failure_reasons": dict(Counter(
                record["failure_reason"] for record in group_warmups if not record["valid"]
            )),
        }
    return {
        "schema": PROTOCOL_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "run_id": config["run_id"],
        "created_at": config["created_at"],
        "base_short_sha": BASE_SHORT_SHA,
        "branch": BRANCH,
        "output": config["output"],
        "validation": validation,
        "groups": {
            group: summarize_group(GROUP_SPECS[group], records[group])
            for group in GROUPS
        },
        "warmup": warmup_summary,
        "failures": failures,
        "failure_count": len(failures),
    }


def _order_rows(validation: dict) -> list[str]:
    rows = []
    for tier in TIERS:
        for preset in PRESETS:
            data = validation["tiers"][tier][preset]
            counts = data.get("candidate_counts") or {}
            rows.append(
                f"| {tier} | {preset} | {counts.get('working', 0)} | "
                f"{counts.get('episodic', 0)} | {counts.get('semantic', 0)} | "
                f"{data.get('candidate_total')} | {data.get('selected_count', 0)} | "
                f"{'是' if data.get('order_matches_expected') else '否'} | "
                f"{'是' if data.get('control_ok') else '否'} |"
            )
    return rows


def build_report_md(config: dict, metrics: dict) -> str:
    validation = metrics["validation"]
    growth = validation["candidate_growth"]
    lines = [
        f"# EA-090 记忆预览随候选规模增长的离线耗时对照（{config['run_id']}）",
        "",
        f"- 协议：`{PROTOCOL_VERSION}`",
        f"- 分支：`{BRANCH}`",
        f"- 基线：`{BASE_SHORT_SHA}`",
        f"- 创建时间：`{config['created_at']}`",
        f"- 归档：`{config['output']}`",
        "",
        "## 口径",
        "",
        "- 仅测两预设经进程内 `TestClient` 的 `GET /agent/memories/context?limit=8` 读取路径，区别于 EA-077/EA-078 的来源定位点击计时。",
        "- 两档为独立临时 SQLite 记忆库：小档为 EA-089 合成种子（17 条写入），大档在同一种子外另加 200 条固定、同 owner、有效且与两题查询无词项交集的记忆。",
        "- 候选数量取自真实选择函数实际收到的候选列表，不把写入量当候选量；建库、校验与预热均在计时外。",
        "- 四组（小/大 × 默认题/库存题）各自预热，按平衡轮转交错计时，每组至少 30 次；单调时钟仅包住进程内 `TestClient` GET 到响应返回。",
        "- 逐样本保留脱敏耗时与状态；异常或顺序错误不计成功且留在分母；P50 为 `statistics.median`，P95 为最近秩 `ceil(0.95 * n) - 1`，仅按有效样本计算。",
        "- 不设机器耗时门槛，不外推线上、真实浏览器、真实网络/数据库/模型或模型采纳。",
        "",
        "## 候选规模与顺序校验（计时外）",
        "",
        "| 档位 | 预设 | working | episodic | semantic | 候选合计 | 入选数 | 顺序符合 EA-089 预期 | 对照有效 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        *_order_rows(validation),
        "",
        f"- 顺序判定基准：{validation.get('baseline_source', BASELINE_SOURCE)}。",
        f"- 预校验对照有效：`{'是' if validation.get('valid_control') else '否'}`；无效对照：`{', '.join(validation.get('invalid_controls') or []) or '无'}`。",
        "",
        "| 预设 | working 增量 | episodic 增量 | semantic 增量 | 两档顺序一致 |",
        "| --- | ---: | ---: | ---: | --- |",
        *[
            f"| {preset} | {growth[preset]['working']} | {growth[preset]['episodic']} | "
            f"{growth[preset]['semantic']} | "
            f"{'是' if validation['order_identical_across_tiers'][preset] else '否'} |"
            for preset in PRESETS
        ],
        "",
        f"- 大档新增固定记忆与两题查询交集（非零得分项）：`{validation['extra_records']['extra_nonzero_query_scores']}`。",
        f"- 写入记录数（非候选数）：小档 `{validation['seeded_writes']['small']}`，大档 `{validation['seeded_writes']['large']}`。",
        "",
        "## 正式实测",
        "",
        "| 组别 | 标签 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 最小 ms | 最大 ms | 状态 200 | 顺序一致 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        data = metrics["groups"][group]
        dur = data["duration_ms"]
        lines.append(
            f"| {group} | {data['label']} | {data['valid']}/{data['total']} | "
            f"{data['excluded']} | {data['failure_rate']:.2f} | {dur['p50']} | "
            f"{dur['p95']} | {dur['min']} | {dur['max']} | "
            f"{data['status_counts'].get('200', 0)} | {data['checks']['order_ok']} |"
        )
    lines += [
        "",
        "## 预热（不计入有效统计）",
        "",
        "| 组别 | 尝试 | 有效 | 排除 | 失败原因 |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for group in GROUPS:
        warm = metrics["warmup"][group]
        reasons = "、".join(f"{key}:{value}" for key, value in warm["failure_reasons"].items()) or "—"
        lines.append(
            f"| {group} | {warm['attempts']} | {warm['valid']} | "
            f"{warm['excluded']} | {reasons} |"
        )
    lines += [
        "",
        "## 失败与分母",
        "",
        f"- 失败样本数：`{metrics['failure_count']}`（逐条保留于 `samples.jsonl` 与 `metrics.json` 的 `failures`，不丢样、不调参续命）。",
        "- 有效样本定义：`measurement_ok`（无异常、状态 200、时长有效）且 `contract_ok`（结构合法、查询回显、limit 上限、入选内容顺序与 EA-089 固定预期一致）；非法 JSON、`items=[null]`、缺 `content`、非 200、请求异常均安全记入脱敏原因与分母，不计分位数。",
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，FastAPI {config['environment']['fastapi']}，httpx {config['environment']['httpx']}，langgraph {config['environment']['langgraph']}，Streamlit {config['environment']['streamlit']}，pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无真实模型、无外部服务；独立临时 SQLite 记忆库 + 进程内 FastAPI `TestClient`。",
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
        "- 仅验证进程内 `TestClient` 的 `/agent/memories/context` 读取路径在合成小/大候选规模下的离线耗时；不代表真实网络、浏览器、PostgreSQL/Redis、真实模型或生产延迟。",
        "- 大档新增 200 条固定记忆通过真实 `POST /agent/memories/sessions` 写入，每条同时产生 1 条情景记忆与 1 条语义记忆，故各层实际候选增量以本报告“候选规模与顺序校验”为准。",
        "- 未下载或运行公开集，未触碰 holdout，未改产品代码与既有档案，未安装依赖。",
        "- runner 自动提交后的候选完整 SHA、同版双 job CI、初审与固定 SHA 终审由后续流程核实。",
        "",
    ]
    return "\n".join(lines)


def write_archive(
    output: Path,
    *,
    config: dict,
    metrics: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
) -> None:
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ArchiveConflictError(
            f"output directory already exists: {output.name}"
        ) from error
    (output / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    (output / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    samples = sorted(
        (record for group in GROUPS for record in records[group]),
        key=lambda record: (record.get("round", 0), record.get("order_position", 0)),
    )
    warmups = sorted(
        (record for group in GROUPS for record in warmup_records[group]),
        key=lambda record: (record.get("warmup", 0), record.get("order_position", 0)),
    )
    (output / "samples.jsonl").write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            for record in samples
        ),
        encoding="utf-8",
    )
    (output / "warmup.jsonl").write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            for record in warmups
        ),
        encoding="utf-8",
    )
    (output / "report.md").write_text(
        build_report_md(config, metrics), encoding="utf-8",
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
        metrics = build_metrics(config, records, warmup_records, metadata["validation"])
        write_archive(
            output,
            config=config,
            metrics=metrics,
            records=records,
            warmup_records=warmup_records,
        )
    except ArchiveConflictError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"wrote {display_output_path(output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
