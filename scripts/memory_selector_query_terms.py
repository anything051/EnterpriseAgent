"""EA-091 paired offline timing for query-term reuse in memory selection.

Compares the pre-EA-091 selector (query terms recomputed per candidate through
``relevance_score``) with the optimized selector (query terms computed once per
selection) through the real in-process read path
``GET /agent/memories/context?query=<preset>&thread_id=<thread>&limit=8``.

Both variants run in the same process, environment and temporary SQLite store
on the two fixed EA-089/EA-088 preview presets and the 34/434 candidate scales
(seeds reused read-only from the EA-090F script, whose protocol is
``ea-090-memory-preview-latency-scale-v1``; no EA-090 timing number is used as
a baseline). Each group is warmed up separately; timed samples interleave the
before/after variants in adjacent balanced pairs for at least 30 rounds per
group. Candidate counts and selected order are validated against the fixed
EA-089 expectations for both variants. Failures stay in the denominator and
are excluded from quantiles; no machine latency threshold is asserted.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import tempfile
import time
from typing import Sequence
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import memory_preview_latency_scale as scale  # noqa: E402

from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore  # noqa: E402
from enterprise_rag.apps.enterprise_agent.memory import service as service_module  # noqa: E402
from enterprise_rag.apps.enterprise_agent.memory.models import MemoryItem  # noqa: E402

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-091-memory-selector-query-terms-v1"
RUN_ID_PREFIX = "ea-091-memory-selector-query-terms"
BRANCH = "sol/ea-091-memory-selector-query-terms"
BASE_SHORT_SHA = "26fe2b45"
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 30
EXTRA_LARGE_COUNT = scale.EXTRA_LARGE_COUNT
LIMIT = scale.LIMIT
TIERS = scale.TIERS
PRESETS = scale.PRESETS
GROUPS = scale.GROUPS
GROUP_SPECS = scale.GROUP_SPECS
EXPECTED_ORDERS = scale.EXPECTED_ORDERS
EXPECTED_CANDIDATE_COUNTS = scale.EXPECTED_CANDIDATE_COUNTS
PRESET_QUERIES = scale.PRESET_QUERIES
VARIANTS = ("before", "after")
SEED_SOURCE = (
    "scripts/memory_preview_latency_scale.py (EA-090F, protocol "
    "ea-090-memory-preview-latency-scale-v1) seed/control helpers reused "
    "read-only for the fixed EA-089/EA-088 presets; EA-090 timing numbers "
    "are not used as a baseline"
)
BASELINE_SOURCE = (
    "in-run paired legacy selector (per-candidate relevance_score query "
    "tokenization); fixed EA-089 EXPECTED_ORDERS for order validation"
)
ARCHIVE_FILES = ("config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl")


def legacy_select_relevant_memories(records, query: str, limit: int = 5) -> list:
    """Pre-EA-091 selection logic: ``relevance_score`` recomputes query terms per item."""
    if not query or not query.strip() or limit <= 0:
        return []
    scored = []
    for record in records:
        score = service_module.relevance_score(query, record)
        if score < service_module.MIN_RELEVANCE:
            continue
        if isinstance(record, MemoryItem):
            scored.append((score, record.model_copy(update={"score": score})))
        else:
            scored.append((score, {**record, "score": score}))
    tier_rank = {"episodic": 0, "working": 1, "semantic": 2}
    scored.sort(key=lambda pair: (
        pair[0],
        tier_rank.get(pair[1].tier if isinstance(pair[1], MemoryItem) else pair[1].get("tier", ""), 0),
        service_module._timestamp(pair[1]),
    ), reverse=True)
    return [record for _, record in scored[:limit]]


def selectors() -> dict[str, object]:
    return {
        "before": legacy_select_relevant_memories,
        "after": service_module.select_relevant_memories,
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
    raise scale.ArchiveConflictError("unable to allocate a unique default output directory")


def build_reproduce_command(*, samples: int, warmup: int) -> str:
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --locked --extra agent "
        "python scripts/memory_selector_query_terms.py "
        f"--samples {samples} --warmup {warmup}"
    )


def _build_tier(
    name: str,
    *,
    extra_count: int,
    monkeypatch: pytest.MonkeyPatch,
    stack: ExitStack,
) -> dict:
    import enterprise_rag.api.main as main_module
    from fastapi.testclient import TestClient
    from test_memory_context_path import ANALYST_TOKEN, _create_thread
    from test_workbench_api import WorkbenchHarness, _FakeRedisFactory

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    temp_dir = stack.enter_context(tempfile.TemporaryDirectory(prefix=f"ea091_{name}_"))
    store_path = Path(temp_dir) / f"ea091_{name}.sqlite3"
    harness = WorkbenchHarness(monkeypatch)
    harness.memory_store.close()
    harness.memory_store = SQLiteMemoryStore(store_path)
    app = harness.build_app()
    client = stack.enter_context(TestClient(app))
    harness.client = client
    thread_id = _create_thread(client, ANALYST_TOKEN)
    seed_stats = scale.seed_tier(client, ANALYST_TOKEN, extra_count=extra_count)
    return {
        "name": name,
        "client": client,
        "thread_id": thread_id,
        "seed_stats": seed_stats,
    }


def capture_context(
    client,
    token: str,
    thread_id: str,
    query: str,
    selector,
    *,
    limit: int = LIMIT,
) -> dict:
    """Run one context read while capturing candidates passed to the chosen selector."""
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
        return selector(candidates, query, limit=limit)

    error_type = None
    response = None
    service_module.select_relevant_memories = spy
    try:
        try:
            response = client.get(
                "/agent/memories/context",
                headers=scale._auth(token),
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
    parsed = scale._parse_context_payload(payload if json_ok else None, expected_query=query)
    return {
        "exception_type": error_type,
        "status_code": status_code,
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


def _timed_request(
    spec,
    client,
    token: str,
    thread_id: str,
    baseline_order: tuple[str, ...],
    selector,
    *,
    variant: str,
    round_no: int,
    sample_no: int,
    order_position: int,
    pair_order_position: int,
    limit: int = LIMIT,
) -> dict:
    error_type = None
    response = None
    original = service_module.select_relevant_memories
    service_module.select_relevant_memories = selector
    try:
        start = time.perf_counter_ns()
        try:
            response = client.get(
                "/agent/memories/context",
                headers=scale._auth(token),
                params={"query": spec.query, "thread_id": thread_id, "limit": limit},
            )
        except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
            error_type = type(exc).__name__
        end = time.perf_counter_ns()
    finally:
        service_module.select_relevant_memories = original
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
    parsed = scale._parse_context_payload(payload if json_ok else None, expected_query=spec.query)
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
        and scale.valid_duration_ms(duration_ms)
    )
    contract_ok = structure_ok and query_echo_ok and within_limit_ok and order_ok
    valid = measurement_ok and contract_ok

    failure_reason = None
    if not valid:
        if error_type is not None:
            failure_reason = "exception"
        elif status_code != 200:
            failure_reason = "non_200_status"
        elif not scale.valid_duration_ms(duration_ms):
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
        "variant": variant,
        "round": round_no,
        "sample": sample_no,
        "order_position": order_position,
        "pair_order_position": pair_order_position,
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


def run_measurement(samples: int, warmup: int) -> tuple[dict[str, list[dict]], dict[str, list[dict]], dict]:
    if samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if warmup < 0:
        raise ValueError("warmup must be non-negative")

    variant_selectors = selectors()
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

            validation: dict = {
                "baseline_source": BASELINE_SOURCE,
                "seed_source": SEED_SOURCE,
                "tiers": {},
                "candidate_growth": {},
                "order_identical_across_tiers": {},
                "order_identical_across_variants": {},
                "expected_order_match": {},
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
            observed_orders: dict[str, dict[str, dict[str, tuple[str, ...]]]] = {
                tier: {preset: {} for preset in PRESETS} for tier in TIERS
            }
            for tier in TIERS:
                runtime = runtimes[tier]
                validation["tiers"][tier] = {}
                validation["seeded_writes"][tier] = runtime["seed_stats"]["seeded_records"]
                for preset in PRESETS:
                    validation["tiers"][tier][preset] = {}
                    for variant in VARIANTS:
                        captured = capture_context(
                            runtime["client"], scale.ANALYST_TOKEN, runtime["thread_id"],
                            PRESET_QUERIES[preset], variant_selectors[variant],
                        )
                        observed_orders[tier][preset][variant] = tuple(captured.get("contents") or ())
                        row = scale.evaluate_control(tier, preset, captured)
                        row["variant"] = variant
                        validation["tiers"][tier][preset][variant] = row
                        key = f"{tier}_{preset}_{variant}"
                        validation["expected_order_match"][key] = row["order_matches_expected"]
                        if not row["control_ok"]:
                            validation["valid_control"] = False
                            validation["invalid_controls"].append(key)
            for preset in PRESETS:
                for variant in VARIANTS:
                    small_counts = validation["tiers"]["small"][preset][variant].get("candidate_counts") or {}
                    large_counts = validation["tiers"]["large"][preset][variant].get("candidate_counts") or {}
                    validation["candidate_growth"][f"{preset}_{variant}"] = {
                        layer: large_counts.get(layer, 0) - small_counts.get(layer, 0)
                        for layer in ("working", "episodic", "semantic")
                    }
                    validation["order_identical_across_tiers"][f"{preset}_{variant}"] = (
                        observed_orders["small"][preset][variant]
                        == observed_orders["large"][preset][variant]
                    )
                validation["order_identical_across_variants"][preset] = (
                    observed_orders["small"][preset]["before"]
                    == observed_orders["small"][preset]["after"]
                    and observed_orders["large"][preset]["before"]
                    == observed_orders["large"][preset]["after"]
                )

            # Warm up each group separately for both variants (interleaved order).
            warmup_records: dict[str, list[dict]] = {group: [] for group in GROUPS}
            for group in GROUPS:
                spec = GROUP_SPECS[group]
                runtime = runtimes[spec.tier]
                for warm_index in range(1, warmup + 1):
                    variant_order = VARIANTS if warm_index % 2 == 1 else tuple(reversed(VARIANTS))
                    for pair_pos, variant in enumerate(variant_order, start=1):
                        record = _timed_request(
                            spec, runtime["client"], scale.ANALYST_TOKEN, runtime["thread_id"],
                            EXPECTED_ORDERS[spec.preset], variant_selectors[variant],
                            variant=variant, round_no=0, sample_no=warm_index,
                            order_position=warm_index, pair_order_position=pair_pos,
                        )
                        record["warmup"] = warm_index
                        record["phase"] = "warmup"
                        warmup_records[group].append(record)

            # Timed measurement: adjacent before/after pairs, balanced order, rotated groups.
            records: dict[str, list[dict]] = {group: [] for group in GROUPS}
            for round_index in range(samples):
                offset = round_index % len(GROUPS)
                order = GROUPS[offset:] + GROUPS[:offset]
                for position, group in enumerate(order, start=1):
                    spec = GROUP_SPECS[group]
                    runtime = runtimes[spec.tier]
                    variant_order = (
                        VARIANTS
                        if (round_index + GROUPS.index(group)) % 2 == 0
                        else tuple(reversed(VARIANTS))
                    )
                    for pair_pos, variant in enumerate(variant_order, start=1):
                        record = _timed_request(
                            spec, runtime["client"], scale.ANALYST_TOKEN, runtime["thread_id"],
                            EXPECTED_ORDERS[spec.preset], variant_selectors[variant],
                            variant=variant, round_no=round_index + 1,
                            sample_no=round_index + 1, order_position=position,
                            pair_order_position=pair_pos,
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


def collect_environment() -> dict:
    environment = scale.collect_environment()
    environment.update({
        "base_short_sha": BASE_SHORT_SHA,
        "protocol_version": PROTOCOL_VERSION,
        "seed_source": SEED_SOURCE,
    })
    return environment


def summarize_variant(spec, variant: str, records: list[dict]) -> dict:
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
        "variant": variant,
        "label": spec.label,
        "attempts": attempts,
        "total": attempts,
        "n": len(valid_records),
        "valid": len(valid_records),
        "excluded": excluded,
        "failure_rate": round(excluded / attempts, 4) if attempts else 0.0,
        "exclusion_reasons": dict(exclusion_reasons),
        "duration_ms": scale.summarize_values(durations),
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


def summarize_pairs(spec, records: list[dict]) -> dict:
    before = {record["round"]: record for record in records if record["variant"] == "before"}
    after = {record["round"]: record for record in records if record["variant"] == "after"}
    pair_rounds = sorted(set(before) & set(after))
    both_valid = [
        (before[round_no], after[round_no])
        for round_no in pair_rounds
        if before[round_no]["valid"] and after[round_no]["valid"]
    ]
    before_values = [before_record["duration_ms"] for before_record, _ in both_valid]
    after_values = [after_record["duration_ms"] for _, after_record in both_valid]
    deltas = [after - before for before, after in zip(before_values, after_values)]
    before_summary = scale.summarize_values(before_values)
    after_summary = scale.summarize_values(after_values)
    delta_summary = scale.summarize_values(deltas)
    return {
        "group": spec.group,
        "tier": spec.tier,
        "preset": spec.preset,
        "pairs_attempted": len(pair_rounds),
        "pairs_both_valid": len(both_valid),
        "before_duration_ms": before_summary,
        "after_duration_ms": after_summary,
        "delta_after_minus_before_ms": delta_summary,
        "p50_delta_ms": (
            round(after_summary["p50"] - before_summary["p50"], 2)
            if before_summary["p50"] is not None and after_summary["p50"] is not None
            else None
        ),
        "p95_delta_ms": (
            round(after_summary["p95"] - before_summary["p95"], 2)
            if before_summary["p95"] is not None and after_summary["p95"] is not None
            else None
        ),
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
            "paired offline in-process TestClient timing of GET /agent/memories/context "
            "limit=8 for the two fixed EA-088 preview presets on independent small "
            "(34 candidates) and large (434 candidates) temporary SQLite memory stores "
            "seeded from the fixed EA-089 synthetic facts; large adds 200 fixed "
            "same-owner active memories with no query overlap; compares the pre-EA-091 "
            "per-candidate query tokenization selector (before) with the EA-091 "
            "once-per-selection query tokenization selector (after) in adjacent pairs; "
            "no existing archive change, no token or identifier in the archive"
        ),
        "variants": {
            "before": (
                "legacy select_relevant_memories: calls relevance_score per candidate, "
                "so query terms are tokenized once per candidate"
            ),
            "after": (
                "EA-091 select_relevant_memories: tokenizes query terms once per "
                "selection and reuses them for every candidate"
            ),
        },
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
                "base_seed_records": len(scale._base_seed_records()),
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
                "read through response return; selector monkeypatch is applied before "
                "the start read and restored after the end read"
            ),
            "preparation_excluded": [
                "temporary SQLite store creation and EA-089/extra seed writes",
                "pre-measurement candidate-count and selected-order validation for both variants",
                "per-group warmup requests",
                "per-sample response JSON decoding and contract validation",
                "archive writing",
            ],
            "samples_per_group_per_variant": samples,
            "warmup_per_group_per_variant": warmup,
            "warmup_included_in_stats": False,
            "order": (
                "per-group separate warmup; timed samples run adjacent before/after "
                "pairs within each round, alternating pair order across rounds and "
                "rotating the starting group each round"
            ),
            "attempt_policy": (
                "fixed attempts per group per variant; invalid samples stay in the "
                "failure denominator and are excluded from quantiles"
            ),
            "duration_rounding": "per-sample duration_ms rounded to 6 decimals; metrics rounded to 2 decimals",
            "quantile_algorithm": {
                "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
                "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
                "empty": "null",
            },
            "paired_delta": (
                "per round, after duration_ms minus before duration_ms for pairs where "
                "both samples are valid; deltas are summarized with the same P50/P95 "
                "algorithms; raw samples in samples.jsonl are sufficient to recompute"
            ),
            "validity_definition": (
                "valid = measurement_ok and contract_ok; exception, non-200 status or "
                "invalid duration are measurement failures; invalid JSON, malformed "
                "payload (items not a list, item not an object, missing content), "
                "query echo, limit or selected-order mismatches are contract failures; "
                "selected order is judged against fixed EA-089 EXPECTED_ORDERS, never "
                "the small-tier observed order; candidate counts are validated per "
                "variant against fixed expected counts"
            ),
            "baseline_source": BASELINE_SOURCE,
            "seed_source": SEED_SOURCE,
            "no_machine_duration_threshold": True,
            "no_online_extrapolation": True,
        },
        "environment": metadata["environment"],
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": build_reproduce_command(samples=samples, warmup=warmup),
        "output": scale.display_output_path(output),
    }


def build_metrics(
    config: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
    validation: dict,
) -> dict:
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
    groups = {}
    for group in GROUPS:
        spec = GROUP_SPECS[group]
        group_records = records[group]
        groups[group] = {
            "group": group,
            "tier": spec.tier,
            "preset": spec.preset,
            "label": spec.label,
            "variants": {
                variant: summarize_variant(
                    spec, variant,
                    [record for record in group_records if record["variant"] == variant],
                )
                for variant in VARIANTS
            },
            "paired": summarize_pairs(spec, group_records),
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
        "groups": groups,
        "warmup": warmup_summary,
        "failures": failures,
        "failure_count": len(failures),
    }


def _format_number(value) -> str:
    return "—" if value is None else str(value)


def build_report_md(config: dict, metrics: dict) -> str:
    validation = metrics["validation"]
    lines = [
        "# EA-091 记忆选择器查询分词复用配对测量",
        "",
        f"- 协议：`{config['protocol_version']}`",
        f"- 分支：`{config['branch']}`",
        f"- 基线提交（短 SHA）：`{config['base_short_sha']}`",
        f"- 时间（UTC）：`{config['created_at']}`",
        f"- 范围：{config['scope']}",
        "",
        "## 配对口径",
        "",
        "- 优化前（`before`）：逐候选调用 `relevance_score`，每项重算查询词项。",
        "- 优化后（`after`）：每次选择只分词一次查询词项并复用，公式、ASCII 加分、阈值、舍入、分层与时间同分稳定性不变。",
        "- 同一进程、同一临时 SQLite 存储、同一固定预设与候选规模；每轮相邻执行 before/after，配对顺序跨轮交替。",
        "- 两组预设各固定 34/434 候选（working 0 + episodic 17/217 + semantic 17/217）；大档新增 200 条与查询词项无重叠的固定记忆。",
        "- 候选数量与入选顺序在计时前按变体分别校验，顺序以 EA-089 固定 `EXPECTED_ORDERS` 判定；失败样本保留在分母中但不计入分位数。",
        "- 基线为本轮同环境实测的 `before` 变体，不引用 EA-090 历史归档数字；不设机器耗时门槛，不外推线上延迟。",
        "",
        "## 候选规模与顺序校验",
        "",
        "| 档位 | 预设 | 变体 | working/episodic/semantic | 合计 | 入选 | 顺序符合固定预期 | 对照有效 |",
        "| --- | --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    for tier in TIERS:
        for preset in PRESETS:
            for variant in VARIANTS:
                row = validation["tiers"][tier][preset][variant]
                counts = row.get("candidate_counts") or {}
                lines.append(
                    f"| {tier} | {preset} | {variant} | "
                    f"{counts.get('working', 0)}/{counts.get('episodic', 0)}/{counts.get('semantic', 0)} | "
                    f"{row.get('candidate_total')} | {row.get('selected_count')} | "
                    f"{row.get('order_matches_expected')} | {row.get('control_ok')} |"
                )
    lines += [
        "",
        f"- 对照有效：`{validation['valid_control']}`；无效对照：`{validation['invalid_controls']}`。",
        f"- 同一预设两变体顺序一致：`{validation['order_identical_across_variants']}`。",
        "",
        "## 正式实测（每组每变体固定 30 次）",
        "",
        "| 组别 | 变体 | 有效/总数 | 排除 | 失败率 | P50 ms | P95 ms | 最小 ms | 最大 ms | 状态 200 | 顺序一致 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        for variant in VARIANTS:
            data = metrics["groups"][group]["variants"][variant]
            dur = data["duration_ms"]
            lines.append(
                f"| {group} | {variant} | {data['valid']}/{data['total']} | "
                f"{data['excluded']} | {data['failure_rate']:.2f} | "
                f"{_format_number(dur['p50'])} | {_format_number(dur['p95'])} | "
                f"{_format_number(dur['min'])} | {_format_number(dur['max'])} | "
                f"{data['status_counts'].get('200', 0)} | {data['checks']['order_ok']} |"
            )
    lines += [
        "",
        "## 配对差值（after - before，仅双方均有效样本）",
        "",
        "| 组别 | 配对尝试 | 双方有效 | before P50 | after P50 | P50 差 | before P95 | after P95 | P95 差 | 配对差值 P50 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        paired = metrics["groups"][group]["paired"]
        lines.append(
            f"| {group} | {paired['pairs_attempted']} | {paired['pairs_both_valid']} | "
            f"{_format_number(paired['before_duration_ms']['p50'])} | "
            f"{_format_number(paired['after_duration_ms']['p50'])} | "
            f"{_format_number(paired['p50_delta_ms'])} | "
            f"{_format_number(paired['before_duration_ms']['p95'])} | "
            f"{_format_number(paired['after_duration_ms']['p95'])} | "
            f"{_format_number(paired['p95_delta_ms'])} | "
            f"{_format_number(paired['delta_after_minus_before_ms']['p50'])} |"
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
        f"- 种子/对照辅助复用来源：{config['environment']['seed_source']}。",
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
        "- 候选数为合成种子下的读取路径实测值；大档新增 200 条固定记忆通过真实 `POST /agent/memories/sessions` 写入，每条同时产生 1 条情景记忆与 1 条语义记忆。",
        "- 本测量不设机器耗时门槛；结果仅反映本机本轮同环境配对差异，不外推到其他硬件、数据集或线上。",
        "- 未下载或运行公开集，未触碰 holdout，未改既有档案，未安装新依赖。",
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
        raise scale.ArchiveConflictError(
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
        key=lambda record: (
            record.get("round", 0),
            record.get("order_position", 0),
            record.get("pair_order_position", 0),
        ),
    )
    warmups = sorted(
        (record for group in GROUPS for record in warmup_records[group]),
        key=lambda record: (
            record.get("warmup", 0),
            record.get("order_position", 0),
            record.get("pair_order_position", 0),
        ),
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
            scale.validate_output_dir(output)
        except scale.ArchiveConflictError as error:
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
        metrics = build_metrics(
            config, records, warmup_records, metadata["validation"],
        )
        write_archive(
            output,
            config=config,
            metrics=metrics,
            records=records,
            warmup_records=warmup_records,
        )
    except scale.ArchiveConflictError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"archive: {scale.display_output_path(output)}")
    print(f"valid_control: {metrics['validation']['valid_control']}")
    print(f"failures: {metrics['failure_count']}")
    for group in GROUPS:
        paired = metrics["groups"][group]["paired"]
        before = paired["before_duration_ms"]
        after = paired["after_duration_ms"]
        print(
            f"{group}: before p50={before['p50']} p95={before['p95']} "
            f"after p50={after['p50']} p95={after['p95']} "
            f"p50_delta={paired['p50_delta_ms']} p95_delta={paired['p95_delta_ms']} "
            f"pairs={paired['pairs_both_valid']}/{paired['pairs_attempted']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
