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
    assert scale.EXPECTED_CANDIDATE_COUNTS == {
        "small": {"working": 0, "episodic": 17, "semantic": 17},
        "large": {"working": 0, "episodic": 217, "semantic": 217},
    }
    assert "EXPECTED_ORDERS" in scale.BASELINE_SOURCE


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
    assert validation["valid_control"] is True
    assert validation["invalid_controls"] == []
    assert validation["baseline_source"] == scale.BASELINE_SOURCE
    assert validation["tiers"]["small"]["default"]["candidate_counts"] == {
        "working": 0, "episodic": 17, "semantic": 17,
    }
    assert validation["tiers"]["large"]["default"]["candidate_counts"] == {
        "working": 0, "episodic": 217, "semantic": 217,
    }
    for tier in ("small", "large"):
        for preset in ("default", "inventory"):
            row = validation["tiers"][tier][preset]
            assert row["candidate_counts"] == scale.EXPECTED_CANDIDATE_COUNTS[tier]
            assert row["candidate_counts_match"] is True
            assert row["order_matches_expected"] is True
            assert row["control_ok"] is True
            assert row["selected_count"] == len(scale.EXPECTED_ORDERS[preset])
            assert row["status_code"] == 200
            assert row["query_echo_ok"] is True
    assert validation["candidate_growth"] == {
        preset: {"working": 0, "episodic": 200, "semantic": 200}
        for preset in ("default", "inventory")
    }
    assert validation["order_identical_across_tiers"] == {
        "default": True, "inventory": True,
    }
    assert validation["extra_records"]["extra_nonzero_query_scores"] == 0
    for group in GROUPS:
        assert len(records[group]) == 30
        assert all(record["valid"] for record in records[group])
        assert all(record["status_code"] == 200 for record in records[group])
        assert all(record["query_echo_ok"] for record in records[group])
        assert all(record["within_limit_ok"] for record in records[group])
        assert all(record["order_ok"] for record in records[group])
        assert all(record["item_count"] == 8 for record in records[group])
        assert len(warmups[group]) == 1
        assert all(record["valid"] for record in warmups[group])


class _FakeResponse:
    def __init__(self, status_code, payload=None, json_error=None):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, *args, **kwargs):
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _valid_context_payload(preset):
    return {
        "query": scale.PRESET_QUERIES[preset],
        "items": [{"content": content} for content in scale.EXPECTED_ORDERS[preset]],
    }


def _timed_with(spec, response, *, round_no=1, sample_no=1, order_position=1):
    return scale._timed_request(
        spec, _FakeClient([response]), "token", "thread",
        scale.EXPECTED_ORDERS[spec.preset],
        round_no=round_no, sample_no=sample_no, order_position=order_position,
    )


def test_synthetic_wrong_order_and_wrong_query_are_rejected_by_real_judgment():
    spec = scale.GROUP_SPECS["small_default"]

    wrong_order = _valid_context_payload("default")
    wrong_order["items"] = list(reversed(wrong_order["items"]))
    record = _timed_with(spec, _FakeResponse(200, wrong_order))
    assert record["valid"] is False
    assert record["measurement_ok"] is True
    assert record["contract_ok"] is False
    assert record["order_ok"] is False
    assert record["failure_reason"] == "order_mismatch"

    wrong_query = _valid_context_payload("default")
    wrong_query["query"] = scale.PRESET_QUERIES["inventory"]
    record = _timed_with(spec, _FakeResponse(200, wrong_query))
    assert record["valid"] is False
    assert record["query_echo_ok"] is False
    assert record["order_ok"] is True
    assert record["failure_reason"] == "query_echo_mismatch"


@pytest.mark.parametrize(
    ("response", "expected_reason"),
    [
        (
            _FakeResponse(
                200,
                {"query": scale.PRESET_QUERIES["default"], "items": [None]},
            ),
            "malformed_payload",
        ),
        (
            _FakeResponse(
                200,
                {
                    "query": scale.PRESET_QUERIES["default"],
                    "items": [{"title": "LEAK_MARKER"}],
                },
            ),
            "missing_content",
        ),
        (
            _FakeResponse(
                200,
                {"query": scale.PRESET_QUERIES["default"], "items": "not-a-list"},
            ),
            "malformed_payload",
        ),
        (_FakeResponse(200, ["not", "an", "object"]), "invalid_json"),
        (_FakeResponse(200, json_error=ValueError("LEAK_MARKER")), "invalid_json"),
        (_FakeResponse(500, {"detail": "LEAK_MARKER"}), "non_200_status"),
        (RuntimeError("LEAK_MARKER"), "exception"),
    ],
)
def test_synthetic_malformed_non200_and_exception_are_safe_and_desensitized(
    response, expected_reason,
):
    spec = scale.GROUP_SPECS["small_default"]
    record = _timed_with(spec, response)
    assert record["valid"] is False
    assert record["failure_reason"] == expected_reason
    serialized = json.dumps(record, ensure_ascii=False)
    assert "LEAK_MARKER" not in serialized
    assert "content" not in record
    if expected_reason == "exception":
        assert record["exception_type"] == "RuntimeError"
        assert record["status_code"] is None
        assert record["measurement_ok"] is False
    if expected_reason == "non_200_status":
        assert record["status_code"] == 500
        assert record["measurement_ok"] is False
    if expected_reason in {"malformed_payload", "missing_content"}:
        assert record["order_ok"] is False
        assert record["within_limit_ok"] is False
        assert record["contract_ok"] is False


def test_synthetic_failures_stay_in_denominator_and_recovery_is_scored():
    spec = scale.GROUP_SPECS["small_default"]
    good = _valid_context_payload("default")
    wrong_order = _valid_context_payload("default")
    wrong_order["items"] = list(reversed(wrong_order["items"]))
    missing = {
        "query": scale.PRESET_QUERIES["default"],
        "items": [{"title": "LEAK_MARKER"}],
    }
    malformed = {"query": scale.PRESET_QUERIES["default"], "items": [None]}
    responses = [
        _FakeResponse(200, wrong_order),
        _FakeResponse(200, malformed),
        _FakeResponse(200, missing),
        _FakeResponse(500, {"detail": "LEAK_MARKER"}),
        RuntimeError("LEAK_MARKER"),
        _FakeResponse(200, good),
    ]
    client = _FakeClient(responses)
    records = [
        scale._timed_request(
            spec, client, "token", "thread", scale.EXPECTED_ORDERS["default"],
            round_no=index + 1, sample_no=index + 1, order_position=1,
        )
        for index in range(len(responses))
    ]
    assert [record["valid"] for record in records] == [
        False, False, False, False, False, True,
    ]
    assert [record["failure_reason"] for record in records] == [
        "order_mismatch", "malformed_payload", "missing_content",
        "non_200_status", "exception", None,
    ]
    summary = scale.summarize_group(spec, records)
    assert summary["attempts"] == 6
    assert summary["total"] == 6
    assert summary["valid"] == 1
    assert summary["n"] == 1
    assert summary["excluded"] == 5
    assert summary["failure_rate"] == round(5 / 6, 4)
    assert summary["exclusion_reasons"] == {
        "order_mismatch": 1,
        "malformed_payload": 1,
        "missing_content": 1,
        "non_200_status": 1,
        "exception": 1,
    }
    assert summary["duration_ms"]["n"] == 1
    assert summary["duration_ms"]["p50"] == round(records[-1]["duration_ms"], 2)
    assert summary["duration_ms"]["p95"] == round(records[-1]["duration_ms"], 2)
    assert "LEAK_MARKER" not in json.dumps(summary, ensure_ascii=False)
    assert "LEAK_MARKER" not in json.dumps(records, ensure_ascii=False)


def test_build_metrics_aggregates_synthetic_failures_without_content_leak():
    records = {}
    for group in GROUPS:
        spec = scale.GROUP_SPECS[group]
        records[group] = [
            _timed_with(spec, _FakeResponse(200, _valid_context_payload(spec.preset))),
        ]
    spec = scale.GROUP_SPECS["small_default"]
    records["small_default"].insert(
        0,
        _timed_with(
            spec,
            _FakeResponse(
                200,
                {"query": scale.PRESET_QUERIES["default"], "items": [None]},
            ),
            round_no=1,
        ),
    )
    config = {
        "run_id": "synthetic-run",
        "created_at": "2026-12-31T00:00:00+00:00",
        "output": "<external>",
    }
    validation = {
        "tiers": {
            tier: {preset: {} for preset in scale.PRESETS} for tier in scale.TIERS
        },
        "candidate_growth": {
            preset: {"working": 0, "episodic": 0, "semantic": 0}
            for preset in scale.PRESETS
        },
        "order_identical_across_tiers": {
            preset: True for preset in scale.PRESETS
        },
    }
    metrics = scale.build_metrics(
        config, records, {group: [] for group in GROUPS}, validation,
    )
    assert metrics["failure_count"] == 1
    assert metrics["failures"][0]["failure_reason"] == "malformed_payload"
    assert metrics["groups"]["small_default"]["attempts"] == 2
    assert metrics["groups"]["small_default"]["valid"] == 1
    assert metrics["groups"]["small_default"]["excluded"] == 1
    assert metrics["groups"]["small_default"]["failure_rate"] == 0.5
    assert "LEAK_MARKER" not in json.dumps(metrics, ensure_ascii=False)


def test_evaluate_control_flags_exception_and_scale_mismatch():
    good = {
        "status_code": 200,
        "exception_type": None,
        "json_ok": True,
        "structure_ok": True,
        "structure_reason": None,
        "query_echo_ok": True,
        "candidate_counts": {"working": 0, "episodic": 17, "semantic": 17},
        "candidate_total": 34,
        "selection_limit": 8,
        "selected_count": len(scale.EXPECTED_ORDERS["default"]),
        "contents": list(scale.EXPECTED_ORDERS["default"]),
    }
    row = scale.evaluate_control("small", "default", good)
    assert row["control_ok"] is True
    assert row["candidate_counts_match"] is True
    assert row["order_matches_expected"] is True
    assert "contents" not in row

    mismatch = {
        **good,
        "candidate_counts": {"working": 0, "episodic": 16, "semantic": 17},
    }
    row = scale.evaluate_control("small", "default", mismatch)
    assert row["control_ok"] is False
    assert row["candidate_counts_match"] is False

    exception = {
        **good,
        "exception_type": "RuntimeError",
        "status_code": None,
        "json_ok": False,
        "structure_ok": False,
        "query_echo_ok": False,
        "candidate_counts": {},
        "candidate_total": None,
        "selected_count": 0,
        "contents": [],
    }
    row = scale.evaluate_control("small", "default", exception)
    assert row["control_ok"] is False
    assert row["exception_type"] == "RuntimeError"


def test_capture_context_handles_exception_and_malformed_payloads():
    malformed = _FakeResponse(
        200, {"query": scale.PRESET_QUERIES["default"], "items": [None]},
    )
    captured = scale.capture_context(
        _FakeClient([malformed]), "token", "thread",
        scale.PRESET_QUERIES["default"],
    )
    assert captured["exception_type"] is None
    assert captured["structure_ok"] is False
    assert captured["structure_reason"] == "malformed_payload"
    assert captured["contents"] == []
    assert scale.evaluate_control("small", "default", captured)["control_ok"] is False

    captured = scale.capture_context(
        _FakeClient([RuntimeError("LEAK_MARKER")]), "token", "thread",
        scale.PRESET_QUERIES["default"],
    )
    assert captured["exception_type"] == "RuntimeError"
    assert captured["status_code"] is None
    assert captured["contents"] == []
    assert "LEAK_MARKER" not in json.dumps(captured, ensure_ascii=False)
    assert scale.evaluate_control("small", "default", captured)["control_ok"] is False


def test_measurement_baseline_is_fixed_expected_order_not_small_observed(monkeypatch):
    pytest.importorskip("langgraph.graph")
    seen_baselines = []
    real_timed = scale._timed_request

    def spy_timed(spec, client, token, thread_id, baseline_order, **kwargs):
        seen_baselines.append((spec.preset, tuple(baseline_order)))
        return real_timed(spec, client, token, thread_id, baseline_order, **kwargs)

    monkeypatch.setattr(scale, "_timed_request", spy_timed)

    real_capture = scale.capture_context

    def fake_capture(client, token, thread_id, query, *, limit=scale.LIMIT):
        result = real_capture(client, token, thread_id, query, limit=limit)
        if query == scale.PRESET_QUERIES["default"]:
            result["contents"] = list(reversed(result["contents"]))
        return result

    monkeypatch.setattr(scale, "capture_context", fake_capture)
    records, _, metadata = scale.run_measurement(samples=30, warmup=0)
    validation = metadata["validation"]
    assert validation["valid_control"] is False
    assert set(validation["invalid_controls"]) == {"small_default", "large_default"}
    assert validation["baseline_source"] == scale.BASELINE_SOURCE
    assert seen_baselines
    for preset, baseline in seen_baselines:
        assert baseline == scale.EXPECTED_ORDERS[preset]
    assert all(record["valid"] for group in GROUPS for record in records[group])
