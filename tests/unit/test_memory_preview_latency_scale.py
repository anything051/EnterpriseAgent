"""EA-090 contract checks for the offline memory-preview latency scale measurement."""

from __future__ import annotations

from collections import Counter
import importlib.util
import json
import math
from pathlib import Path
import re
import shlex
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "memory_preview_latency_scale.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
ARCHIVE_SPEC = {
    "directory": "ea-090-memory-preview-latency-scale-20261230-234139-6c2d8e84",
    "protocol_version": "ea-090-memory-preview-latency-scale-v1",
    "branch": "sol/ea-090-memory-preview-latency-scale",
    "base_short_sha": "afbe2687",
}
ARCHIVE_FILES = (
    "config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl",
)
GROUPS = (
    "small_default", "small_inventory", "large_default", "large_inventory",
)
SAMPLE_FIELDS = (
    "group", "tier", "preset", "round", "sample", "order_position",
    "duration_ms", "status_code", "valid", "measurement_ok", "contract_ok",
    "query_echo_ok", "within_limit_ok", "order_ok", "item_count",
    "failure_reason", "exception_type",
)
FORBIDDEN_SAMPLE_FIELDS = (
    "memory_id", "thread_id", "owner_id", "source", "source_session",
    "run_id", "fact_key", "token",
)


def load_scale():
    spec = importlib.util.spec_from_file_location(
        "memory_preview_latency_scale", SCRIPT,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["memory_preview_latency_scale"] = module
    spec.loader.exec_module(module)
    return module


scale = load_scale()


def _archive_dir() -> Path:
    archive = ARCHIVE_ROOT / ARCHIVE_SPEC["directory"]
    assert archive.is_dir(), f"missing fixed archive directory: {ARCHIVE_SPEC['directory']}"
    return archive


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_protocol_constants_lock_scope_and_groups():
    assert scale.PROTOCOL_VERSION == ARCHIVE_SPEC["protocol_version"]
    assert scale.BRANCH == ARCHIVE_SPEC["branch"]
    assert scale.BASE_SHORT_SHA == ARCHIVE_SPEC["base_short_sha"]
    assert scale.LIMIT == 8
    assert scale.MIN_SAMPLES == 30
    assert scale.EXTRA_LARGE_COUNT == 200
    assert scale.GROUPS == GROUPS
    assert scale.TIERS == ("small", "large")
    assert scale.PRESETS == ("default", "inventory")
    assert scale.DEFAULT_QUERY != scale.INVENTORY_QUERY
    assert scale.ARCHIVE_FILES == ARCHIVE_FILES


def test_seed_reuses_ea089_facts_and_large_extras_have_no_query_overlap():
    from test_workbench_memory_preview import (
        DEFAULT_EXPECTED_ORDER,
        DUAL_PRESET_DEFAULT_FACTS,
        INVENTORY_EXPECTED_ORDER,
    )
    from test_memory_context_truncation import (
        BELOW_THRESHOLD_DISTRACTORS,
        INTERFERENCE_DISTRACTORS,
        VALID_FACTS,
    )

    base = scale._base_seed_records()
    assert len(base) == 17
    expected_ids = (
        [record.record_id for record in VALID_FACTS]
        + [record.record_id for record in INTERFERENCE_DISTRACTORS]
        + [record.record_id for record in BELOW_THRESHOLD_DISTRACTORS]
        + [key.replace(":", "_") for key, _, _ in DUAL_PRESET_DEFAULT_FACTS]
    )
    assert [row[0] for row in base] == expected_ids
    assert tuple(scale.EXPECTED_ORDERS["default"]) == tuple(DEFAULT_EXPECTED_ORDER)
    assert tuple(scale.EXPECTED_ORDERS["inventory"]) == tuple(INVENTORY_EXPECTED_ORDER)

    extras = scale.extra_scale_records(scale.EXTRA_LARGE_COUNT)
    assert len(extras) == 200
    assert len({record["fact_key"] for record in extras}) == 200
    assert len({record["content"] for record in extras}) == 200
    for record in extras:
        semantic = {
            "fact_key": record["fact_key"],
            "content": record["content"],
            "tier": "semantic",
        }
        episodic = {"content": "1条消息；用户：保存设置。", "tier": "episodic"}
        for query in (scale.DEFAULT_QUERY, scale.INVENTORY_QUERY):
            assert scale.relevance_score(query, semantic) == 0.0
            assert scale.relevance_score(query, episodic) == 0.0


def test_percentiles_use_median_and_nearest_rank():
    assert scale.percentile_p50([]) is None
    assert scale.percentile_p95([]) is None
    assert scale.percentile_p50([1.0, 2.0, 3.0]) == 2.0
    assert scale.percentile_p50([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert scale.percentile_p95(list(range(1, 21))) == 19.0
    assert scale.percentile_p95([10.0]) == 10.0
    assert scale.percentile_p95([1.0, 2.0, 3.0, 4.0]) == 4.0
    for n in (30, 31, 40):
        values = [float(index) for index in range(1, n + 1)]
        expected = values[math.ceil(0.95 * n) - 1]
        assert scale.percentile_p95(values) == expected


def test_failures_and_order_mismatches_stay_in_denominator():
    spec = scale.GROUP_SPECS["small_default"]
    records = [
        {
            "group": spec.group, "tier": spec.tier, "preset": spec.preset,
            "duration_ms": 1.0, "status_code": 200, "valid": True,
            "measurement_ok": True, "contract_ok": True, "query_echo_ok": True,
            "within_limit_ok": True, "order_ok": True, "item_count": 8,
            "failure_reason": None, "exception_type": None,
        },
        {
            "group": spec.group, "tier": spec.tier, "preset": spec.preset,
            "duration_ms": 3.0, "status_code": 200, "valid": False,
            "measurement_ok": True, "contract_ok": False, "query_echo_ok": True,
            "within_limit_ok": True, "order_ok": False, "item_count": 8,
            "failure_reason": "order_mismatch", "exception_type": None,
        },
        {
            "group": spec.group, "tier": spec.tier, "preset": spec.preset,
            "duration_ms": 2.0, "status_code": 500, "valid": False,
            "measurement_ok": False, "contract_ok": False, "query_echo_ok": False,
            "within_limit_ok": False, "order_ok": False, "item_count": 0,
            "failure_reason": "non_200_status", "exception_type": None,
        },
    ]
    summary = scale.summarize_group(spec, records)
    assert summary["attempts"] == 3
    assert summary["valid"] == 1
    assert summary["excluded"] == 2
    assert summary["failure_rate"] == round(2 / 3, 4)
    assert summary["exclusion_reasons"] == {
        "order_mismatch": 1, "non_200_status": 1,
    }
    assert summary["duration_ms"] == {
        "n": 1, "p50": 1.0, "p95": 1.0, "min": 1.0, "max": 1.0,
    }
    assert summary["checks"]["order_ok"] == 1
    assert summary["measurement_failed"] == 1
    assert summary["contract_failed"] == 2


def test_archive_locks_measurement_protocol_and_candidate_growth():
    archive = _archive_dir()
    assert sorted(path.name for path in archive.iterdir()) == sorted(ARCHIVE_FILES)
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    assert config["protocol_version"] == ARCHIVE_SPEC["protocol_version"]
    assert metrics["protocol_version"] == ARCHIVE_SPEC["protocol_version"]
    assert config["run_id"] == metrics["run_id"] == ARCHIVE_SPEC["directory"]
    assert config["branch"] == metrics["branch"] == ARCHIVE_SPEC["branch"]
    assert config["base_short_sha"] == metrics["base_short_sha"] == ARCHIVE_SPEC["base_short_sha"]
    assert config["output"] == metrics["output"] == (
        f"docs/evaluation_runs/enterprise/{ARCHIVE_SPEC['directory']}"
    )
    assert config["reproduce_parameters"] == {"samples": 30, "warmup": 3}
    assert "--samples 30 --warmup 3" in config["reproduce_command"]
    assert "memory_preview_latency_scale.py" in config["reproduce_command"]
    tokens = shlex.split(config["reproduce_command"])
    parsed = scale.parse_args(tokens[tokens.index("--samples"):])
    assert parsed.samples == 30 and parsed.warmup == 3 and parsed.output is None

    measurement = config["measurement"]
    assert measurement["clock"].startswith("time.perf_counter_ns")
    assert measurement["unit"] == "milliseconds"
    assert measurement["samples_per_group"] == 30
    assert measurement["warmup_per_group"] == 3
    assert measurement["warmup_included_in_stats"] is False
    assert measurement["no_machine_duration_threshold"] is True
    assert measurement["no_online_extrapolation"] is True
    assert "statistics.median" in measurement["quantile_algorithm"]["p50"]
    assert "nearest-rank" in measurement["quantile_algorithm"]["p95"]

    validation = metrics["validation"]
    small = validation["tiers"]["small"]["default"]
    large = validation["tiers"]["large"]["default"]
    assert small["candidate_counts"] == {"working": 0, "episodic": 17, "semantic": 17}
    assert large["candidate_counts"] == {"working": 0, "episodic": 217, "semantic": 217}
    assert small["candidate_total"] == 34 and large["candidate_total"] == 434
    assert validation["candidate_growth"]["default"] == {
        "working": 0, "episodic": 200, "semantic": 200,
    }
    assert validation["candidate_growth"]["inventory"] == {
        "working": 0, "episodic": 200, "semantic": 200,
    }
    assert validation["order_identical_across_tiers"] == {
        "default": True, "inventory": True,
    }
    assert all(validation["expected_order_match"].values())
    assert validation["extra_records"] == {
        "count": 200, "extra_nonzero_query_scores": 0,
    }
    assert validation["seeded_writes"] == {"small": 17, "large": 217}
    for tier in ("small", "large"):
        for preset in ("default", "inventory"):
            row = validation["tiers"][tier][preset]
            assert row["status_code"] == 200
            assert row["query_echo_ok"] is True
            assert row["selected_count"] == 8
            assert row["order_matches_expected"] is True


def test_archived_samples_are_interleaved_and_keep_failure_denominators():
    archive = _archive_dir()
    samples = _read_jsonl(archive / "samples.jsonl")
    warmups = _read_jsonl(archive / "warmup.jsonl")
    assert len(samples) == 30 * len(GROUPS)
    assert len(warmups) == 3 * len(GROUPS)
    assert Counter(sample["group"] for sample in samples) == {
        group: 30 for group in GROUPS
    }
    assert Counter(sample["group"] for sample in warmups) == {
        group: 3 for group in GROUPS
    }
    for record in samples + warmups:
        assert set(SAMPLE_FIELDS) <= set(record)
        assert not set(FORBIDDEN_SAMPLE_FIELDS) & set(record)
        assert scale.valid_duration_ms(record["duration_ms"])
        assert record["status_code"] == 200
        assert record["valid"] is True
        assert record["order_ok"] is True
        assert record["item_count"] == 8

    by_round: dict[int, list[dict]] = {}
    for sample in samples:
        by_round.setdefault(sample["round"], []).append(sample)
    assert sorted(by_round) == list(range(1, 31))
    for round_samples in by_round.values():
        assert sorted(sample["group"] for sample in round_samples) == sorted(GROUPS)
        assert sorted(sample["order_position"] for sample in round_samples) == [1, 2, 3, 4]
    starting_groups = [
        next(sample["group"] for sample in round_samples if sample["order_position"] == 1)
        for _, round_samples in sorted(by_round.items())
    ]
    assert set(starting_groups) == set(GROUPS)
    assert Counter(starting_groups) == {
        "small_default": 8, "small_inventory": 8, "large_default": 7, "large_inventory": 7,
    }

    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["failure_count"] == 0
    assert metrics["failures"] == []
    for group in GROUPS:
        summary = metrics["groups"][group]
        assert summary["attempts"] == 30
        assert summary["total"] == 30
        assert summary["valid"] == 30
        assert summary["n"] == 30
        assert summary["excluded"] == 0
        assert summary["failure_rate"] == 0.0
        durations = [
            sample["duration_ms"] for sample in samples if sample["group"] == group
        ]
        assert summary["duration_ms"]["p50"] == scale.percentile_p50(durations)
        assert summary["duration_ms"]["p95"] == scale.percentile_p95(durations)
        assert summary["duration_ms"]["n"] == 30
        assert summary["checks"] == {
            "query_echo_ok": 30, "within_limit_ok": 30, "order_ok": 30,
        }
        warm = metrics["warmup"][group]
        assert warm == {
            "attempts": 3, "valid": 3, "excluded": 0, "failure_reasons": {},
        }


def test_archive_is_desensitized_and_small():
    archive = _archive_dir()
    from test_workbench_api import ANALYST_TOKEN

    forbidden_values = (
        ANALYST_TOKEN,
        "ea090_seed_",
        "ea090_scale_",
        "sem-",
        "run_fact",
        "run_scale",
    )
    uuid_re = re.compile(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    )
    long_hex_re = re.compile(r"\b[0-9a-fA-F]{32,}\b")
    for name in ARCHIVE_FILES:
        path = archive / name
        assert path.stat().st_size < 1_000_000
        text = path.read_text(encoding="utf-8")
        for needle in forbidden_values:
            assert needle not in text, (name, needle)
        assert not uuid_re.search(text), name
        assert not long_hex_re.search(text), name
    for sample in _read_jsonl(archive / "samples.jsonl"):
        assert "ea090" not in json.dumps(sample, ensure_ascii=False)


def test_archive_writer_refuses_overwrite_and_guards_parameters(tmp_path, monkeypatch):
    monkeypatch.setattr(scale, "ARCHIVE_ROOT", tmp_path)
    monkeypatch.setattr(scale, "build_report_md", lambda config, metrics: "synthetic report\n")
    assert scale.parse_args(["--samples", "30", "--warmup", "3"]).samples == 30
    with pytest.raises(SystemExit):
        scale.parse_args(["--samples", "29"])
    with pytest.raises(SystemExit):
        scale.parse_args(["--warmup", "-1"])
    with pytest.raises(ValueError):
        scale.build_reproduce_command(samples=29, warmup=0)
    with pytest.raises(ValueError):
        scale.build_reproduce_command(samples=30, warmup=-1)
    with pytest.raises(ValueError):
        scale.run_measurement(samples=29, warmup=0)

    target = tmp_path / "external-leaf"
    assert scale.display_output_path(target) == "<external>"
    config = {"run_id": "synthetic-run", "output": "<external>", "created_at": "x",
              "environment": {"python": "3.11", "fastapi": "0", "httpx": "0",
                              "langgraph": "0", "streamlit": "0", "pytest": "0",
                              "platform": "synthetic", "install": "none"},
              "reproduce_command": "none"}
    metrics = {"run_id": "synthetic-run", "protocol_version": scale.PROTOCOL_VERSION,
               "base_short_sha": scale.BASE_SHORT_SHA, "branch": scale.BRANCH,
               "output": "<external>", "validation": {"tiers": {}, "candidate_growth": {}},
               "groups": {}, "warmup": {}, "failure_count": 0, "failures": []}
    scale.write_archive(
        target, config=config, metrics=metrics,
        records={group: [] for group in GROUPS},
        warmup_records={group: [] for group in GROUPS},
    )
    assert sorted(path.name for path in target.iterdir()) == sorted(ARCHIVE_FILES)
    with pytest.raises(scale.ArchiveConflictError):
        scale.write_archive(
            target, config=config, metrics=metrics,
            records={group: [] for group in GROUPS},
            warmup_records={group: [] for group in GROUPS},
        )
    with pytest.raises(scale.ArchiveConflictError):
        scale.validate_output_dir(target)


def test_live_measurement_reproduces_candidate_counts_and_order_contract():
    pytest.importorskip("langgraph.graph")
    records, warmups, metadata = scale.run_measurement(samples=30, warmup=1)
    assert set(records) == set(GROUPS)
    assert set(warmups) == set(GROUPS)
    validation = metadata["validation"]
    assert validation["tiers"]["small"]["default"]["candidate_counts"] == {
        "working": 0, "episodic": 17, "semantic": 17,
    }
    assert validation["tiers"]["large"]["default"]["candidate_counts"] == {
        "working": 0, "episodic": 217, "semantic": 217,
    }
    assert validation["order_identical_across_tiers"] == {
        "default": True, "inventory": True,
    }
    assert validation["extra_records"]["extra_nonzero_query_scores"] == 0
    for group in GROUPS:
        assert len(records[group]) == 30
        assert all(record["valid"] for record in records[group])
        assert all(record["status_code"] == 200 for record in records[group])
        assert all(record["order_ok"] for record in records[group])
        assert len(warmups[group]) == 1
        assert all(record["valid"] for record in warmups[group])
