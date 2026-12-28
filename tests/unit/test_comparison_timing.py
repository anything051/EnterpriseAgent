"""EA-054 deterministic checks for comparison rerun timing and summaries."""

from __future__ import annotations

from collections import Counter
import importlib.util
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "comparison_timing.py"
ARCHIVE = ROOT / "docs/evaluation_runs/enterprise/ea-054-comparison-timing-20261228"
LEGACY_RUN_ID = "ea-054-comparison-timing-20261228"


def load_timing():
    spec = importlib.util.spec_from_file_location("comparison_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["comparison_timing"] = module
    spec.loader.exec_module(module)
    return module


timing = load_timing()


class FakeClock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def read(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _summary_record(*, valid: bool, duration_ms: float | None, reason: str | None = None) -> dict:
    return {
        "valid": valid,
        "duration_ms": duration_ms,
        "exclusion_reason": reason,
        "history_records": 3,
        "history_payload_bytes": 100,
        "timed_request_count": 3 if valid else None,
        "expected_result": valid,
        "no_stale_output": valid,
        "history_unchanged": valid,
        "business_side_effect_count": 0 if valid else None,
    }


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_quantile_boundaries_follow_ea042_definition():
    assert timing.percentile_p50([]) is None
    assert timing.percentile_p95([]) is None
    assert timing.percentile_p50([7.0]) == 7.0
    assert timing.percentile_p95([7.0]) == 7.0
    assert timing.percentile_p50([1.0, 3.0]) == 2.0
    assert timing.percentile_p95([1.0, 3.0]) == 3.0
    assert timing.percentile_p50([3.0, 1.0, 2.0]) == 2.0
    assert timing.percentile_p50([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert timing.percentile_p95([float(i) for i in range(1, 21)]) == 19.0
    assert timing.percentile_p95([float(i) for i in range(1, 22)]) == 20.0
    assert timing.percentile_p95([float(i) for i in range(1, 101)]) == 95.0
    assert timing.percentile_p95([float(i) for i in range(1, 102)]) == 96.0
    assert timing.percentile_p95([1.23456]) == 1.23
    assert timing.summarize_values([]) == {
        "n": 0, "p50": None, "p95": None, "min": None, "max": None,
    }
    assert timing.summarize_values([1.0, 2.0, 3.0]) == {
        "n": 3, "p50": 2.0, "p95": 3.0, "min": 1.0, "max": 3.0,
    }


def test_timed_execution_counts_only_the_action_window():
    clock = FakeClock()
    clock.advance(5.0)

    def action():
        clock.advance(0.025)

    result = timing.execute_timed(action, clock.read)
    clock.advance(7.0)

    assert result.duration_ms == pytest.approx(25.0)
    assert result.error is None
    assert timing.valid_duration_ms(0.0) is True
    assert timing.valid_duration_ms(-0.1) is False
    assert timing.valid_duration_ms(math.inf) is False
    assert timing.valid_duration_ms(math.nan) is False
    assert timing.valid_duration_ms(True) is False


def test_timed_execution_records_action_exception_and_still_stops_clock():
    clock = FakeClock()

    def action():
        clock.advance(0.125)
        raise RuntimeError("synthetic failure")

    result = timing.execute_timed(action, clock.read)

    assert result.duration_ms == pytest.approx(125.0)
    assert isinstance(result.error, RuntimeError)
    assert clock.read() == pytest.approx(100.125)


def test_balanced_order_interleaves_groups_and_balances_positions():
    for rounds in (3, 30):
        order = timing.balanced_order(timing.GROUPS, rounds)
        assert len(order) == rounds * len(timing.GROUPS)
        assert Counter(group for _, _, group in order) == {
            group: rounds for group in timing.GROUPS
        }
        for round_index in range(1, rounds + 1):
            in_round = [group for round_no, _, group in order if round_no == round_index]
            assert Counter(in_round) == {group: 1 for group in timing.GROUPS}
        for group in timing.GROUPS:
            positions = Counter(
                position for _, position, current in order if current == group
            )
            assert max(positions.values()) - min(positions.values()) <= 1


def test_history_is_production_valid_unique_and_has_expected_interactions():
    for size in (3, 25):
        history = timing.build_history(size)
        timing.validate_history(history, size)

        assert len(history) == size
        assert len({run["run_id"] for run in history}) == size
        for run in history:
            timing.SessionRun.model_validate(run)
            sql_items = [
                item for item in run["report"]["evidence"]
                if item["source_type"] == "sql"
            ]
            assert len(sql_items) == 1
            data = timing.SalesData.model_validate(sql_items[0]["data"])
            assert sql_items[0]["content_hash"] == timing.content_digest(data)

        success = timing.workbench_ui._sales_comparison(history[0], history[1])
        assert success["status"] == "ready"
        assert success["difference"] == {
            "order_count": -1,
            "units": -8,
            "revenue_cents": -85000,
            "revenue_yuan": "-¥850.00",
        }
        partial = timing.workbench_ui._sales_comparison(history[0], history[2])
        assert partial == {
            "status": "unavailable",
            "reason": f"另一条记录：{timing.PARTIAL_REASON}",
        }


def test_summary_keeps_failures_in_denominator_and_excludes_invalid_samples():
    records = [
        _summary_record(valid=True, duration_ms=1.0),
        _summary_record(valid=True, duration_ms=3.0),
        _summary_record(valid=False, duration_ms=99.0, reason="app_error"),
        _summary_record(valid=False, duration_ms=None, reason="setup_exception:RuntimeError"),
    ]

    summary = timing.summarize_group(records, "h3-success")

    assert summary["attempts"] == 4
    assert summary["n"] == 2
    assert summary["excluded"] == 2
    assert summary["failure_rate"] == 0.5
    assert summary["exclusion_reasons"] == {
        "app_error": 1,
        "setup_exception:RuntimeError": 1,
    }
    assert summary["duration_ms"] == {
        "n": 2, "p50": 2.0, "p95": 3.0, "min": 1.0, "max": 3.0,
    }
    assert summary["expected_result"] == 2
    assert summary["no_stale_output"] == 2
    assert summary["history_unchanged"] == 2
    assert summary["no_business_side_effects"] == 2


def test_empty_summary_has_null_quantiles_and_zero_denominator():
    summary = timing.summarize_group([], "h25-partial")

    assert summary["attempts"] == 0
    assert summary["n"] == 0
    assert summary["excluded"] == 0
    assert summary["failure_rate"] == 0.0
    assert summary["duration_ms"] == {
        "n": 0, "p50": None, "p95": None, "min": None, "max": None,
    }
    assert summary["timed_request_count"] == {"min": None, "max": None, "total": 0}


def test_text_validation_requires_expected_result_and_rejects_stale_opposite_output():
    success_text = f"{timing.SUCCESS_CAPTION}\n{timing.SUCCESS_DIFFERENCE}"
    assert timing.evaluate_text("success", success_text) == (True, False)
    assert timing.evaluate_text("partial", timing.PARTIAL_REFUSAL) == (True, False)
    assert timing.evaluate_text("success", timing.PARTIAL_REFUSAL) == (False, True)
    assert timing.evaluate_text("partial", timing.SUCCESS_DIFFERENCE) == (False, True)
    assert timing.evaluate_text("success", f"{success_text}\n{timing.PARTIAL_REFUSAL}") == (
        False, True,
    )


def test_business_side_effect_detection_rejects_writes_and_reexecution():
    read_only = [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", "/agent/threads/thread-demo/runs"),
    ]
    assert timing.business_side_effects(read_only) == []

    side_effects = [
        ("PUT", "/agent/threads/thread-demo/runs/run-1"),
        ("POST", "/agent/tasks"),
        ("POST", "/agent/threads/thread-demo/runs/run-1/resume"),
        ("GET", "/agent/memories"),
        ("GET", "/agent/sources/source/version/unit"),
    ]
    assert timing.business_side_effects(side_effects) == [
        f"{method} {path}" for method, path in side_effects
    ]


@pytest.mark.parametrize("group", ["h3-success", "h3-partial"])
def test_apptest_single_sample_contract(group):
    with timing.api_endpoint():
        env = timing.prepare_group(group)
        record = timing.measure_group_once(env)

    assert record["valid"], record["exclusion_reason"]
    assert record["history_records"] == 3
    assert record["history_payload_bytes"] == timing.compact_history_bytes(
        timing.build_history(3)
    )
    assert record["expected_result"] is True
    assert record["no_stale_output"] is True
    assert record["timed_request_count"] == 3
    assert record["timed_requests"] == timing.EXPECTED_TIMED_REQUESTS
    assert record["clear_request_count"] == 6
    assert record["business_side_effect_count"] == 0
    assert record["history_unchanged"] is True


def test_archived_full_measurement_matches_metrics_and_denominators():
    config = json.loads((ARCHIVE / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(ARCHIVE / "samples.jsonl")
    warmups = _read_jsonl(ARCHIVE / "warmup.jsonl")

    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["run_id"] == LEGACY_RUN_ID
    assert config["run_id"] != timing.RUN_ID
    assert len(samples) == 120
    assert len(warmups) == 12
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["warmup"]["total"] == 12
    assert [(row["round"], row["order_position"], row["group"]) for row in samples[:4]] == [
        (1, 1, "h3-success"),
        (1, 2, "h3-partial"),
        (1, 3, "h25-success"),
        (1, 4, "h25-partial"),
    ]

    for group in timing.GROUPS:
        group_samples = [row for row in samples if row["group"] == group]
        valid = [row for row in group_samples if row["valid"]]
        summary = metrics["groups"][group]
        assert summary["attempts"] == len(group_samples) == 30
        assert summary["n"] == len(valid) == 30
        assert summary["excluded"] == 0
        assert summary["failure_rate"] == 0.0
        assert summary["duration_ms"] == timing.summarize_values([
            row["duration_ms"] for row in valid
        ])
        assert summary["timed_request_count"] == {"min": 3, "max": 3, "total": 90}
        assert summary["expected_result"] == 30
        assert summary["no_stale_output"] == 30
        assert summary["history_unchanged"] == 30
        assert summary["no_business_side_effects"] == 30
        assert all(row["timed_requests"] == timing.EXPECTED_TIMED_REQUESTS for row in valid)
        assert all(row["clear_request_count"] == 6 for row in valid)
        assert all(row["business_side_effect_count"] == 0 for row in valid)
        assert all(row["history_unchanged"] for row in valid)
        assert all(row["expected_result"] and row["no_stale_output"] for row in valid)


def _empty_records() -> dict[str, list[dict]]:
    return {group: [] for group in timing.GROUPS}


def _write_synthetic_archive(target: Path) -> tuple[dict, dict]:
    config = timing.build_config(
        samples=30,
        warmup=3,
        metadata={},
        output=target,
        command="cmd-placeholder",
    )
    records = _empty_records()
    metrics = timing.build_metrics(config, records, _empty_records())
    timing.write_archive(
        target,
        config=config,
        metrics=metrics,
        records=records,
        warmup_records=_empty_records(),
    )
    return config, metrics


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def test_default_output_and_run_id_are_new_independent_archives():
    assert timing.RUN_ID == "ea-057-comparison-timing-20261228"
    assert timing.RUN_ID != LEGACY_RUN_ID
    assert timing.DEFAULT_OUTPUT == timing.ARCHIVE_ROOT / timing.RUN_ID
    assert timing.DEFAULT_OUTPUT.parent == timing.ARCHIVE_ROOT
    assert timing.DEFAULT_OUTPUT.name not in timing.LEGACY_OUTPUT_NAMES
    assert timing.BASE_SHORT_SHA != "f31f2ac5"
    assert timing.BRANCH == "sol/ea-057-timing-archive"
    assert "ea-042" not in timing.DEFAULT_OUTPUT.name
    assert "ea-054" not in timing.DEFAULT_OUTPUT.name


def test_output_guard_rejects_legacy_archives_and_equivalent_paths(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    legacy = archive_root / "ea-054-comparison-timing-20261228"
    (legacy / "nested").mkdir(parents=True)
    (legacy / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)

    link = tmp_path / "legacy-link"
    link.symlink_to(legacy, target_is_directory=True)
    candidates = [
        legacy,
        legacy / "nested",
        legacy / "nested" / ".." / "nested",
        link,
        link / "nested",
        archive_root,
    ]
    for candidate in candidates:
        with pytest.raises(timing.ArchiveConflictError):
            timing.validate_output_dir(candidate)

    fresh = archive_root / "ea-057-comparison-timing-20261228"
    assert timing.validate_output_dir(fresh) == fresh.resolve()


def test_output_guard_rejects_non_empty_targets_without_touching_files(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")

    populated = tmp_path / "existing-run"
    populated.mkdir()
    (populated / "config.json").write_text("original", encoding="utf-8")
    before = _snapshot(populated)
    with pytest.raises(timing.ArchiveConflictError):
        _write_synthetic_archive(populated)
    assert _snapshot(populated) == before

    file_target = tmp_path / "not-a-dir"
    file_target.write_text("keep", encoding="utf-8")
    with pytest.raises(timing.ArchiveConflictError):
        _write_synthetic_archive(file_target)
    assert file_target.read_text(encoding="utf-8") == "keep"


def test_explicit_new_output_writes_consistent_metadata_without_local_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    target = tmp_path / "explicit-comparison-run"
    config, metrics = _write_synthetic_archive(target)

    written_config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    written_metrics = json.loads((target / "metrics.json").read_text(encoding="utf-8"))
    report = (target / "report.md").read_text(encoding="utf-8")
    samples = _read_jsonl(target / "samples.jsonl")
    warmups = _read_jsonl(target / "warmup.jsonl")

    assert written_config == config
    assert written_metrics == metrics
    assert written_config["run_id"] == written_metrics["run_id"] == timing.RUN_ID
    assert written_config["base_short_sha"] == written_metrics["base_short_sha"] == timing.BASE_SHORT_SHA
    assert written_config["branch"] == written_metrics["branch"] == timing.BRANCH
    assert written_config["output"] == written_metrics["output"] == "<external>/explicit-comparison-run"
    assert written_config["reproduce_command"] == written_metrics["reproduce_command"] == "cmd-placeholder"
    assert written_metrics["schema"] == "ea-057-comparison-timing-v1"
    assert written_config["legacy_archives_read_only"] == list(timing.LEGACY_OUTPUT_NAMES)
    assert timing.RUN_ID in report
    assert written_config["base_short_sha"] in report
    assert written_config["output"] in report
    assert "cmd-placeholder" in report
    assert samples == []
    assert warmups == []

    forbidden = (str(tmp_path), str(Path.home()))
    for path in target.iterdir():
        content = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in content, (path, needle)
        assert path.stat().st_size < 1_000_000

    before = _snapshot(target)
    with pytest.raises(timing.ArchiveConflictError):
        _write_synthetic_archive(target)
    assert _snapshot(target) == before


def test_display_output_path_keeps_repo_relative_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ROOT", tmp_path)
    relative = tmp_path / "docs/evaluation_runs/enterprise/ea-057-comparison-timing-20261228"
    assert timing.display_output_path(relative) == (
        "docs/evaluation_runs/enterprise/ea-057-comparison-timing-20261228"
    )
    external = tmp_path.parent / "outside-root" / "run"
    assert timing.display_output_path(external) == "<external>/run"
