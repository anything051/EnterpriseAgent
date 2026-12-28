"""EA-063 deterministic checks for interleaved failure-scenario timing."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re
import shlex
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "failure_timing.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
HANDOFF = ROOT / "docs/handoff" / "EA-063-failure-timing.md"


def load_timing():
    spec = importlib.util.spec_from_file_location("failure_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["failure_timing"] = module
    spec.loader.exec_module(module)
    return module


timing = load_timing()


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _archive() -> Path:
    matches = sorted(
        path
        for path in ARCHIVE_ROOT.iterdir()
        if path.is_dir() and path.name.startswith(timing.RUN_ID_PREFIX + "-")
    )
    assert len(matches) == 1, matches
    return matches[0]


def _empty_records() -> dict[str, list[dict]]:
    return {group: [] for group in timing.GROUPS}


def _valid_record(
    group: str,
    sample: int,
    total_ms: float,
    *,
    retries: int | None = None,
) -> dict:
    spec = timing.e2_timing.GROUP_SPECS[group]
    record = timing.e2_timing.failure_record(group, sample, "unused")
    record.update({
        "valid": True,
        "exclusion_reason": None,
        "status": spec["expected_status"],
        "stop_reason": spec["expected_stop_reason"],
        "sections": spec["expected_sections"],
        "evidence": spec["expected_evidence"],
        "missing_tools": list(spec["expected_missing"]),
        "model_calls": spec["expected_model_calls"],
        "planner_calls": spec["expected_planner_calls"],
        "tool_calls": spec["expected_tool_calls"],
        "tool_calls_total": spec["expected_tool_calls_total"],
        "retries": spec["expected_retries"] if retries is None else retries,
        "reused_results": spec["expected_reused"],
        "duplicate_success_calls": 0,
        "evidence_consistent": True,
        "quality_ok": True,
        "total_ms": total_ms,
        "report_elapsed_ms": total_ms,
        "full_run_ms": total_ms,
        "post_report_ms": 0.0,
        "report_window_ms": total_ms,
        "wall_clock_delta_ms": 0.0,
        "wall_clock_reconciled": True,
        "sleep_requested_ms": 150.0 if group == "transient" else 0.0,
        "plan_ms": 0.1,
        "planner_ms": 0.05,
        "plan_other_ms": 0.05,
        "execute_ms": 0.1,
        "tool_ms": 0.05,
        "retry_wait_ms": 150.0 if group == "transient" else 0.0,
        "execute_other_ms": 0.05,
        "report_ms": 0.05,
        "known_union_ms": 0.25,
        "remainder_ms": max(total_ms - 0.25, 0.0),
        "nested_overlap_ms": 0.1,
        "reconciliation_error_ms": 0.0,
        "reconciled": True,
        "missing_stages": [],
    })
    return record


def _fake_measurement(samples: int, warmup: int, **kwargs):
    records = _empty_records()
    warmup_records = _empty_records()
    for round_index, position, group in timing.balanced_order(timing.GROUPS, warmup):
        record = _valid_record(group, len(warmup_records[group]) + 1, 10.0 + round_index)
        record.update({
            "phase": "warmup",
            "warmup": round_index,
            "order_position": position,
        })
        warmup_records[group].append(record)
    for round_index, position, group in timing.balanced_order(timing.GROUPS, samples):
        record = _valid_record(group, len(records[group]) + 1, 10.0 + round_index)
        record.update({
            "phase": "measure",
            "round": round_index,
            "order_position": position,
        })
        records[group].append(record)
    return records, warmup_records


def _config(*, samples: int = 30, warmup: int = 3, output: Path | None = None) -> dict:
    return timing.build_config(
        samples=samples,
        warmup=warmup,
        run_id="ea-063-failure-timing-20261228-000000-1a2b3c4d",
        output=output if output is not None else Path("/tmp/external-archive"),
    )


def _write_synthetic_archive(target: Path) -> tuple[dict, dict]:
    config = _config()
    records, warmup_records = _fake_measurement(30, 3)
    metrics = timing.build_metrics(config, records, warmup_records)
    timing.write_archive(
        target,
        config=config,
        metrics=metrics,
        records=records,
        warmup_records=warmup_records,
    )
    return config, metrics


def _snapshot(target: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(target.iterdir())
        if path.is_file()
    }


def test_groups_are_exactly_the_three_failure_scenarios():
    assert timing.GROUPS == ("normal", "transient", "permanent")
    assert "resume" not in timing.GROUPS
    assert timing.DEFAULT_SAMPLES == 30
    assert timing.DEFAULT_WARMUP == 3
    assert timing.MIN_SAMPLES == 1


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


def test_balanced_order_interleaves_groups_and_balances_positions():
    assert timing.balanced_order(timing.GROUPS, 0) == []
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
            assert set(positions) == {1, 2, 3}
            assert max(positions.values()) - min(positions.values()) <= 1
        if rounds == 30:
            for group in timing.GROUPS:
                positions = Counter(
                    position for _, position, current in order if current == group
                )
                assert positions == {1: 10, 2: 10, 3: 10}


def test_run_measurement_uses_fixed_balanced_rounds_and_rotates_start_group(monkeypatch):
    calls: list[tuple[str, int]] = []

    def fake_measure_once(group, *, index, **kwargs):
        calls.append((group, index))
        return _valid_record(group, index, 10.0 + index)

    monkeypatch.setattr(timing, "measure_once", fake_measure_once)
    records, warmup_records = timing.run_measurement(samples=2, warmup=1)

    assert calls == [
        ("normal", 1), ("transient", 1), ("permanent", 1),
        ("normal", 1), ("transient", 1), ("permanent", 1),
        ("transient", 2), ("permanent", 2), ("normal", 2),
    ]
    for group in timing.GROUPS:
        assert [record["warmup"] for record in warmup_records[group]] == [1]
        assert [record["sample"] for record in records[group]] == [1, 2]
        assert all(record["valid"] for record in records[group])


def test_warmup_is_excluded_and_failures_keep_denominator():
    records = {
        group: [_valid_record(group, 1, 10.0), _valid_record(group, 2, 20.0)]
        for group in timing.GROUPS
    }
    records["normal"].append(
        timing.e2_timing.failure_record("normal", 3, "timing_anomaly:test")
    )
    warmup_records = {
        group: [_valid_record(group, 1, 100.0)] for group in timing.GROUPS
    }
    metrics = timing.build_metrics(_config(samples=2, warmup=1), records, warmup_records)

    normal = metrics["groups"]["normal"]
    assert normal["attempted"] == 3
    assert normal["n"] == 2
    assert normal["excluded"] == 1
    assert normal["measurement_failure_rate"] == 0.3333
    assert normal["timings"]["total_ms"] == {
        "n": 2, "p50": 15.0, "p95": 20.0, "min": 10.0, "max": 20.0,
    }
    assert metrics["failures"] == [
        {"group": "normal", "sample": 3, "reason": "timing_anomaly:test"}
    ]
    assert metrics["warmup"]["total"] == 3
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["warmup"]["groups"]["normal"]["n"] == 1
    assert metrics["warmup"]["failures"] == []


def test_no_machine_threshold_and_no_optimization_claim():
    config = _config()
    metrics = timing.build_metrics(config, _empty_records(), _empty_records())
    report = timing.build_report_md(config, metrics)

    assert config["measurement"]["no_machine_duration_threshold"] is True
    assert config["measurement"]["no_optimization_claim"] is True
    assert "不设任何机器相关耗时阈值" in report
    assert "不宣称优化收益" in report
    assert "statistics.median" in report
    assert "ceil(0.95 * n)" in report
    assert "不可直接比较" in report
    assert "EA-042" in report and "EA-034" in report


def test_ci_small_sample_contract_runs_real_path():
    pytest.importorskip("langgraph.graph")
    records, warmup_records = timing.run_measurement(samples=1, warmup=1)

    assert sum(len(items) for items in records.values()) == 3
    assert sum(len(items) for items in warmup_records.values()) == 3
    for group in timing.GROUPS:
        assert len(records[group]) == 1
        record = records[group][0]
        assert record["valid"] is True, (group, record["exclusion_reason"])
        assert record["quality_ok"] is True
        assert record["total_ms"] > 0
        assert record["evidence_consistent"] is True

    assert records["normal"][0]["status"] == "completed"
    assert records["normal"][0]["retries"] == 0
    assert records["transient"][0]["status"] == "completed"
    assert records["transient"][0]["retries"] == 1
    assert records["transient"][0]["retry_wait_ms"] > 0
    assert records["permanent"][0]["status"] == "partial"
    assert records["permanent"][0]["missing_tools"] == ["inventory_status"]
    assert records["permanent"][0]["retries"] == 0

    config = _config(samples=1, warmup=1)
    metrics = timing.build_metrics(config, records, warmup_records)
    assert metrics["warmup"]["total"] == 3
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["failures"] == []
    assert metrics["warmup"]["failures"] == []
    for group in timing.GROUPS:
        assert metrics["groups"][group]["n"] == 1
        assert metrics["groups"][group]["timings"]["total_ms"]["p50"] is not None
        assert metrics["groups"][group]["timings"]["total_ms"]["p95"] is not None


def test_cli_small_sample_contract_allocates_fresh_archive(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "run_measurement", _fake_measurement)

    command = timing.build_reproduce_command(samples=1, warmup=0)
    tokens = shlex.split(command)
    cli_args = tokens[tokens.index("--samples"):]
    parsed = timing.parse_args(cli_args)
    assert parsed.samples == 1 and parsed.warmup == 0 and parsed.output is None

    assert timing.main(cli_args) == 0
    targets = list(archive_root.iterdir())
    assert len(targets) == 1
    target = targets[0]
    config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    assert config["reproduce_command"] == command
    assert config["run_id"] == target.name
    assert config["protocol_version"] == timing.PROTOCOL_VERSION
    assert sorted(path.name for path in target.iterdir()) == [
        "config.json",
        "metrics.json",
        "report.md",
        "samples.jsonl",
        "warmup.jsonl",
    ]
    assert len(_read_jsonl(target / "samples.jsonl")) == 3


def test_archived_measurement_has_thirty_valid_samples_per_group():
    archive = _archive()
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(archive / "samples.jsonl")
    warmup = _read_jsonl(archive / "warmup.jsonl")

    assert config["run_id"] == metrics["run_id"] == archive.name
    assert config["protocol_version"] == metrics["protocol_version"] == timing.PROTOCOL_VERSION
    assert config["branch"] == metrics["branch"] == timing.BRANCH
    assert config["base_short_sha"] == metrics["base_short_sha"] == timing.BASE_SHORT_SHA
    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["measurement"]["no_machine_duration_threshold"] is True
    assert config["measurement"]["no_optimization_claim"] is True
    assert len(samples) == 90
    assert len(warmup) == 9
    assert metrics["failures"] == []
    assert metrics["warmup"]["failures"] == []
    assert metrics["warmup"]["total"] == 9
    assert metrics["warmup"]["included_in_stats"] is False

    for group in timing.GROUPS:
        group_samples = [record for record in samples if record["group"] == group]
        assert len(group_samples) == 30
        assert all(record["valid"] for record in group_samples)
        assert all(record["quality_ok"] for record in group_samples)
        assert all(record["evidence_consistent"] for record in group_samples)
        assert timing.e2_timing.summarize_group(group_samples, group) == metrics["groups"][group]
        total = metrics["groups"][group]["timings"]["total_ms"]
        assert total["n"] == 30
        assert total["p50"] is not None and total["p95"] is not None
        assert total["p50"] <= total["p95"]

    assert metrics["groups"]["normal"]["status_counts"] == {"completed": 30}
    assert metrics["groups"]["normal"]["retries"]["total"] == 0
    assert metrics["groups"]["transient"]["status_counts"] == {"completed": 30}
    assert metrics["groups"]["transient"]["retries"]["total"] == 30
    assert metrics["groups"]["transient"]["retry_rate"] == 1.0
    assert metrics["groups"]["permanent"]["status_counts"] == {"partial": 30}
    assert metrics["groups"]["permanent"]["missing_tools_counts"] == {
        "inventory_status": 30
    }
    assert "resume" not in metrics["groups"]

    rounds: dict[int, list[dict]] = {}
    for record in samples:
        rounds.setdefault(record["round"], []).append(record)
    assert len(rounds) == 30
    for rows in rounds.values():
        assert sorted(record["group"] for record in rows) == sorted(timing.GROUPS)
        assert [record["order_position"] for record in rows] == [1, 2, 3]
    for group in timing.GROUPS:
        positions = Counter(
            record["order_position"] for record in samples if record["group"] == group
        )
        assert positions == {1: 10, 2: 10, 3: 10}

    forbidden = (str(Path.home()), str(ROOT), "/Users/")
    for path in archive.iterdir():
        assert path.is_file()
        assert path.stat().st_size < 1_000_000
        content = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in content, (path, needle)


def test_archived_report_documents_methodology_and_limitations():
    archive = _archive()
    text = (archive / "report.md").read_text(encoding="utf-8")

    for needle in (
        "statistics.median",
        "ceil(0.95 * n)",
        "不设任何机器相关耗时阈值",
        "不宣称优化收益",
        "不可直接比较",
        "EA-042",
        "EA-034",
        "预热",
        "transient",
        "permanent",
        "normal",
        "完整 40 位 SHA 见最终回执",
    ):
        assert needle in text, needle


def test_new_run_ids_are_unique_short_and_not_legacy(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)
    first_id = timing.new_run_id(now=fixed, token="1a2b3c4d")
    second_id = timing.new_run_id(now=fixed, token="1a2b3c4e")
    assert first_id != second_id
    assert first_id.startswith(timing.RUN_ID_PREFIX)
    assert timing.PROTOCOL_VERSION != first_id
    assert all(len(part) < 16 for part in first_id.split("-"))

    archive_root = tmp_path / "archive-root"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    first_run, first_path = timing.allocate_default_output(now=fixed, token="1a2b3c4d")
    second_run, second_path = timing.allocate_default_output(now=fixed, token="1a2b3c4e")
    assert first_run == first_path.name
    assert second_run == second_path.name
    assert first_path != second_path
    assert first_path.parent == archive_root.resolve()
    assert first_run not in timing.LEGACY_OUTPUT_NAMES
    assert second_run not in timing.LEGACY_OUTPUT_NAMES
    assert "ea-042" not in first_run and "ea-054" not in first_run
    with pytest.raises(timing.ArchiveConflictError):
        timing.allocate_default_output(now=fixed, token="1a2b3c4d")


def test_output_guard_rejects_legacy_archives_and_equivalent_paths(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    legacy = archive_root / "ea-042-e2-timing-20261227"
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

    fresh = archive_root / "ea-063-failure-timing-20261228-100000-1a2b3c4d"
    assert timing.validate_output_dir(fresh) == fresh.resolve()


def test_output_guard_rejects_broken_symlinks_before_resolve(tmp_path):
    dangling = tmp_path / "dangling-link"
    dangling.symlink_to(tmp_path / "missing-target")
    with pytest.raises(timing.ArchiveConflictError, match="broken symlink"):
        timing.validate_output_dir(dangling)
    with pytest.raises(timing.ArchiveConflictError, match="broken symlink"):
        timing.validate_output_dir(dangling / "nested")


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


def test_default_main_allocates_distinct_directories_and_run_ids(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "run_measurement", _fake_measurement)

    assert timing.main(["--samples", "1", "--warmup", "0"]) == 0
    first_targets = list(archive_root.iterdir())
    assert len(first_targets) == 1
    first_target = first_targets[0]
    first_config = json.loads((first_target / "config.json").read_text(encoding="utf-8"))
    first_snapshot = _snapshot(first_target)
    assert first_config["run_id"] == first_target.name
    assert first_config["protocol_version"] == timing.PROTOCOL_VERSION

    assert timing.main(["--samples", "1", "--warmup", "0"]) == 0
    second_targets = [path for path in archive_root.iterdir() if path != first_target]
    assert len(second_targets) == 1
    second_target = second_targets[0]
    second_config = json.loads((second_target / "config.json").read_text(encoding="utf-8"))
    assert second_config["run_id"] == second_target.name
    assert second_config["run_id"] != first_config["run_id"]
    assert second_config["protocol_version"] == timing.PROTOCOL_VERSION
    assert _snapshot(first_target) == first_snapshot
    assert sorted(path.name for path in second_target.iterdir()) == [
        "config.json",
        "metrics.json",
        "report.md",
        "samples.jsonl",
        "warmup.jsonl",
    ]


def test_explicit_same_output_path_is_refused_before_measurement(tmp_path, monkeypatch, capsys):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    calls: list[tuple[int, int]] = []

    def fake_measurement(samples: int, warmup: int):
        calls.append((samples, warmup))
        return _fake_measurement(samples, warmup)

    monkeypatch.setattr(timing, "run_measurement", fake_measurement)
    target = archive_root / "explicit-same-run"
    assert timing.main(["--output", str(target), "--samples", "1", "--warmup", "0"]) == 0
    before = _snapshot(target)
    assert calls == [(1, 0)]
    calls.clear()
    capsys.readouterr()

    assert timing.main(["--output", str(target), "--samples", "1", "--warmup", "0"]) == 2
    assert calls == []
    assert _snapshot(target) == before
    assert "refusing to overwrite non-empty output" in capsys.readouterr().err


def test_concurrent_writers_to_same_empty_output_cannot_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    target = tmp_path / "race-run"
    target.mkdir()
    original_validate = timing.validate_output_dir
    barrier = threading.Barrier(2)
    local = threading.local()

    def gated_validate(path):
        result = original_validate(path)
        if not getattr(local, "waited", False):
            local.waited = True
            barrier.wait(timeout=5)
        return result

    monkeypatch.setattr(timing, "validate_output_dir", gated_validate)
    outcomes: list[str] = []
    errors: list[str] = []

    def writer() -> None:
        try:
            _write_synthetic_archive(target)
            outcomes.append("written")
        except timing.ArchiveConflictError as error:
            errors.append(str(error))

    threads = [threading.Thread(target=writer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert outcomes == ["written"]
    assert len(errors) == 1
    assert sorted(path.name for path in target.iterdir()) == [
        "config.json",
        "metrics.json",
        "report.md",
        "samples.jsonl",
        "warmup.jsonl",
    ]


def test_explicit_new_output_writes_consistent_metadata_without_local_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    target = tmp_path / "alice-private-failure-run"
    config, metrics = _write_synthetic_archive(target)

    written_config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    written_metrics = json.loads((target / "metrics.json").read_text(encoding="utf-8"))
    report = (target / "report.md").read_text(encoding="utf-8")
    samples = _read_jsonl(target / "samples.jsonl")
    warmups = _read_jsonl(target / "warmup.jsonl")

    assert written_config == config
    assert written_metrics == metrics
    assert written_config["run_id"] == written_metrics["run_id"]
    assert written_config["run_id"] != target.name
    assert written_config["protocol_version"] == written_metrics["protocol_version"] == timing.PROTOCOL_VERSION
    assert written_config["base_short_sha"] == written_metrics["base_short_sha"] == timing.BASE_SHORT_SHA
    assert written_config["branch"] == written_metrics["branch"] == timing.BRANCH
    assert written_config["output"] == written_metrics["output"] == "<external>"
    expected_command = timing.build_reproduce_command(samples=30, warmup=3)
    assert written_config["reproduce_command"] == written_metrics["reproduce_command"] == expected_command
    assert written_config["reproduce_parameters"] == {"samples": 30, "warmup": 3}
    assert "--output" not in expected_command
    assert written_metrics["schema"] == timing.PROTOCOL_VERSION
    assert written_config["legacy_archives_read_only"] == list(timing.LEGACY_OUTPUT_NAMES)
    assert written_config["run_id"] in report
    assert timing.PROTOCOL_VERSION in report
    assert written_config["base_short_sha"] in report
    assert written_config["output"] in report
    assert expected_command in report
    assert len(samples) == 90
    assert len(warmups) == 9

    tokens = shlex.split(expected_command)
    cli_args = tokens[tokens.index("--samples"):]
    parsed = timing.parse_args(cli_args)
    assert parsed.samples == 30 and parsed.warmup == 3 and parsed.output is None

    forbidden = (str(tmp_path), str(Path.home()), target.name)
    for path in target.iterdir():
        content = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in content, (path, needle)
        assert path.stat().st_size < 1_000_000

    before = _snapshot(target)
    with pytest.raises(timing.ArchiveConflictError):
        _write_synthetic_archive(target)
    assert _snapshot(target) == before


def test_reproduce_command_is_directly_runnable_and_allocates_fresh_archive(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "run_measurement", _fake_measurement)
    command = timing.build_reproduce_command(samples=1, warmup=0)
    tokens = shlex.split(command)
    cli_args = tokens[tokens.index("--samples"):]
    parsed = timing.parse_args(cli_args)
    assert parsed.output is None

    assert timing.main(cli_args) == 0
    targets = list(archive_root.iterdir())
    assert len(targets) == 1
    config = json.loads((targets[0] / "config.json").read_text(encoding="utf-8"))
    assert config["reproduce_command"] == command
    assert config["run_id"] == targets[0].name
    assert config["protocol_version"] == timing.PROTOCOL_VERSION


def test_display_output_path_keeps_repo_relative_paths_and_hides_external_leaf(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ROOT", tmp_path)
    relative = tmp_path / "docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228"
    assert timing.display_output_path(relative) == (
        "docs/evaluation_runs/enterprise/ea-063-failure-timing-20261228"
    )
    external = tmp_path.parent / "outside-root" / "alice-username"
    rendered = timing.display_output_path(external)
    assert rendered == "<external>"
    assert "alice-username" not in rendered


def test_new_deliverables_have_no_sensitive_literal_patterns():
    patterns = [
        re.compile("s" + "k-[A-Za-z0-9_-]{20,}"),
        re.compile(r"-[A-Za-z0-9]{16,}"),
        re.compile("g" + "hp_[A-Za-z0-9]{20,}"),
        re.compile("A" + "KIA[A-Z0-9]{16}"),
        re.compile("-----BEGIN [A-Z ]*" + "PRIVATE" + " KEY-----"),
        re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I),
        re.compile(r"[0-9a-fA-F]{32,}"),
    ]
    archive = _archive()
    files = [
        SCRIPT,
        Path(__file__),
        HANDOFF,
        archive / "config.json",
        archive / "samples.jsonl",
        archive / "warmup.jsonl",
        archive / "metrics.json",
        archive / "report.md",
    ]
    for path in files:
        assert path.exists(), path
        content = path.read_text(encoding="utf-8")
        for pattern in patterns:
            assert pattern.search(content) is None, (path, pattern.pattern)
