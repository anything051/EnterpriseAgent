"""EA-063F deterministic checks for workbench failure-scenario switch timing."""

from __future__ import annotations

from collections import Counter
import copy
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "failure_timing.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
ARCHIVE_PREFIX = "ea-063f-failure-timing-"


def load_timing():
    spec = importlib.util.spec_from_file_location("failure_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["failure_timing"] = module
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
        "history_records": 4,
        "history_payload_bytes": 100,
        "timed_request_count": 3 if valid else None,
        "target_selected": valid,
        "expected_result": valid,
        "audit_summary_ok": valid,
        "audit_order_ok": valid,
        "audit_reuse_ok": valid,
        "no_missing_false_positive": valid,
        "inventory_threshold_ok": valid,
        "sales_policy_ok": valid,
        "no_stale_output": valid,
        "history_unchanged": valid,
        "business_side_effect_count": 0 if valid else None,
        "reset_ok": valid,
        "timed_request_contract": valid,
    }


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _archive_dir() -> Path:
    candidates = sorted(
        path for path in ARCHIVE_ROOT.iterdir()
        if path.is_dir() and path.name.startswith(ARCHIVE_PREFIX)
    )
    assert len(candidates) == 1, [path.name for path in candidates]
    return candidates[0]


def _good_text(group: str) -> str:
    spec = timing.GROUP_SPECS[group]
    return "\n".join([
        spec["status_marker"],
        spec["audit_summary"],
        *spec["audit_order"],
        spec["retry_caption"],
        *spec["expected_markers"],
    ])


def _empty_records() -> dict[str, list[dict]]:
    return {group: [] for group in timing.GROUPS}


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def _write_synthetic_archive(
    target: Path,
    *,
    run_id: str = "ea-063f-failure-timing-20261229-101010-1a2b3c4d",
) -> tuple[dict, dict]:
    config = timing.build_config(
        samples=1,
        warmup=0,
        metadata={},
        output=target,
        run_id=run_id,
    )
    metrics = timing.build_metrics(config, _empty_records(), _empty_records())
    timing.write_archive(
        target,
        config=config,
        metrics=metrics,
        records=_empty_records(),
        warmup_records=_empty_records(),
    )
    return config, metrics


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


def test_history_is_fixed_overview_and_contains_expected_failure_scenarios():
    history = timing.build_history()
    timing.validate_history(history)

    assert len(history) == 4
    assert len({run["run_id"] for run in history}) == 4
    assert all(run["task"] == timing.TASK_INPUT for run in history)
    neutral, normal, transient, permanent = history
    assert neutral["report"]["status"] == "incomplete"
    assert neutral["report"]["audit"] == []
    assert neutral["report"]["sections"] == []
    assert neutral["report"]["evidence"] == []
    assert normal["report"]["status"] == "completed"
    assert normal["report"]["missing_tools"] == []
    assert len(normal["report"]["audit"]) == 3
    assert transient["report"]["status"] == "completed"
    assert transient["report"]["missing_tools"] == []
    assert transient["report"]["retries"] == 1
    assert transient["report"]["reused_results"] == 0
    assert len(transient["report"]["audit"]) == 5
    assert permanent["report"]["status"] == "partial"
    assert permanent["report"]["missing_tools"] == ["inventory_status"]
    assert [item["source_type"] for item in permanent["report"]["evidence"]] == [
        "sql", "document",
    ]
    assert [section["title"] for section in permanent["report"]["sections"]] == [
        "销售汇总", "仓库制度原文",
    ]
    for run in history:
        timing.SessionRun.model_validate(run)
    stock = next(
        item for item in normal["report"]["evidence"] if item["source_type"] == "api"
    )
    threshold, reason = timing.workbench_ui._inventory_threshold_result(stock, verified=True)
    assert reason is None
    assert timing.workbench_ui._inventory_threshold_caption(threshold) == (
        timing.INVENTORY_THRESHOLD_CAPTION
    )
    assert timing.workbench_ui._missing_inventory_declared(
        transient["report"]["missing_tools"]
    ) is False
    assert timing.workbench_ui._missing_inventory_declared(
        permanent["report"]["missing_tools"]
    ) is True


@pytest.mark.parametrize("group", timing.GROUPS)
def test_text_validation_requires_group_contract_and_rejects_stale_markers(group):
    good = timing.evaluate_text(group, _good_text(group))
    assert all(good.values()), good

    spec = timing.GROUP_SPECS[group]
    stale_marker = spec["stale_markers"][0]
    stale = timing.evaluate_text(group, _good_text(group) + "\n" + stale_marker)
    assert stale["stale_absent"] is False
    if not spec["expect_missing"]:
        assert stale["no_missing_false_positive"] is False
    if not spec["expect_inventory_threshold"]:
        assert stale["inventory_threshold_ok"] is False

    reversed_order = list(reversed(spec["audit_order"]))
    bad_order_text = "\n".join([
        spec["status_marker"],
        spec["audit_summary"],
        *reversed_order,
        spec["retry_caption"],
        *spec["expected_markers"],
    ])
    assert timing.audit_order_ok(bad_order_text, spec["audit_order"]) is False
    assert timing.audit_order_ok(_good_text(group), spec["audit_order"]) is True


def test_summary_keeps_failures_in_denominator_and_excludes_invalid_samples():
    records = [
        _summary_record(valid=True, duration_ms=1.0),
        _summary_record(valid=True, duration_ms=3.0),
        _summary_record(valid=False, duration_ms=99.0, reason="app_error"),
        _summary_record(valid=False, duration_ms=None, reason="setup_exception:RuntimeError"),
    ]

    summary = timing.summarize_group(records, "normal")

    assert summary["total"] == 4
    assert summary["valid"] == 2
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
    assert summary["audit_order_ok"] == 2
    assert summary["no_stale_output"] == 2
    assert summary["history_unchanged"] == 2
    assert summary["no_business_side_effects"] == 2


def test_empty_summary_has_null_quantiles_and_zero_denominator():
    summary = timing.summarize_group([], "permanent")

    assert summary["total"] == 0
    assert summary["valid"] == 0
    assert summary["excluded"] == 0
    assert summary["failure_rate"] == 0.0
    assert summary["duration_ms"] == {
        "n": 0, "p50": None, "p95": None, "min": None, "max": None,
    }
    assert summary["timed_request_count"] == {"min": None, "max": None, "total": 0}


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


@pytest.mark.parametrize("group", timing.GROUPS)
def test_apptest_single_sample_contract(group):
    with timing.api_endpoint():
        env = timing.prepare_group(group)
        record = timing.measure_group_once(env)

    assert record["valid"], record["exclusion_reason"]
    assert record["history_records"] == 4
    assert record["history_payload_bytes"] == timing.compact_history_bytes(
        timing.build_history()
    )
    assert record["neutral_selected_before"] is True
    assert record["before_neutral"] is True
    assert record["target_selected"] is True
    assert record["status_marker"] is True
    assert record["expected_result"] is True
    assert record["audit_summary_ok"] is True
    assert record["audit_order_ok"] is True
    assert record["audit_reuse_ok"] is True
    assert record["retry_caption_ok"] is True
    assert record["no_missing_false_positive"] is True
    assert record["inventory_threshold_ok"] is True
    assert record["sales_policy_ok"] is True
    assert record["no_stale_output"] is True
    assert record["timed_request_count"] == 3
    assert record["timed_requests"] == timing.EXPECTED_TIMED_REQUESTS
    assert record["timed_request_contract"] is True
    assert record["reset_request_count"] == 3
    assert record["reset_ok"] is True
    assert record["business_side_effect_count"] == 0
    assert record["history_unchanged"] is True


def test_timed_window_excludes_reset_and_validation(monkeypatch):
    clock = FakeClock()
    original_select = timing._select_run_box
    calls: list[str] = []

    def wrapped_select(box, run_id):
        calls.append(run_id)
        clock.advance(0.5)
        original_select(box, run_id)
        clock.advance(0.5)

    monkeypatch.setattr(timing, "_select_run_box", wrapped_select)
    with timing.api_endpoint():
        env = timing.prepare_group("normal")
        record = timing.measure_group_once(env, clock.read)

    assert calls == [env.target_id, env.neutral_id]
    assert record["valid"], record["exclusion_reason"]
    assert record["duration_ms"] == pytest.approx(1000.0)


def test_archived_full_measurement_matches_metrics_and_denominators():
    archive = _archive_dir()
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(archive / "samples.jsonl")
    warmups = _read_jsonl(archive / "warmup.jsonl")

    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["run_id"] == archive.name
    assert config["run_id"] != config["protocol_version"]
    assert len(samples) == 90
    assert len(warmups) == 9
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["warmup"]["total"] == 9
    assert [(row["round"], row["order_position"], row["group"]) for row in samples[:3]] == [
        (1, 1, "normal"),
        (1, 2, "transient"),
        (1, 3, "permanent"),
    ]

    records = {
        group: [row for row in samples if row["group"] == group]
        for group in timing.GROUPS
    }
    warmup_records = {
        group: [row for row in warmups if row["group"] == group]
        for group in timing.GROUPS
    }
    recomputed = timing.build_metrics(config, records, warmup_records)
    assert recomputed["groups"] == metrics["groups"]
    assert recomputed["failures"] == metrics["failures"]
    assert recomputed["warmup"]["groups"] == metrics["warmup"]["groups"]
    assert recomputed["warmup"]["failures"] == metrics["warmup"]["failures"]

    for group in timing.GROUPS:
        group_samples = records[group]
        valid = [row for row in group_samples if row["valid"]]
        summary = metrics["groups"][group]
        assert summary["total"] == len(group_samples) == 30
        assert summary["valid"] == len(valid) == 30
        assert summary["excluded"] == 0
        assert summary["failure_rate"] == 0.0
        assert summary["duration_ms"] == timing.summarize_values([
            row["duration_ms"] for row in valid
        ])
        assert summary["timed_request_count"] == {"min": 3, "max": 3, "total": 90}
        assert summary["timed_request_contract"] == 30
        assert summary["target_selected"] == 30
        assert summary["audit_order_ok"] == 30
        assert summary["audit_reuse_ok"] == 30
        assert summary["no_missing_false_positive"] == 30
        assert summary["inventory_threshold_ok"] == 30
        assert summary["no_stale_output"] == 30
        assert summary["history_unchanged"] == 30
        assert summary["no_business_side_effects"] == 30
        assert summary["reset_ok"] == 30
        assert all(row["timed_requests"] == timing.EXPECTED_TIMED_REQUESTS for row in valid)
        assert all(row["reset_request_count"] == 3 for row in valid)
        assert all(row["business_side_effect_count"] == 0 for row in valid)
        assert all(row["history_unchanged"] for row in valid)
        assert len(warmup_records[group]) == 3
        positions = Counter(row["order_position"] for row in group_samples)
        assert max(positions.values()) - min(positions.values()) <= 1


def test_archive_recomputation_preserves_failure_denominator():
    archive = _archive_dir()
    samples = _read_jsonl(archive / "samples.jsonl")
    group_samples = copy.deepcopy([row for row in samples if row["group"] == "transient"])
    assert len(group_samples) == 30
    group_samples[0]["valid"] = False
    group_samples[0]["exclusion_reason"] = "synthetic_invalid"

    summary = timing.summarize_group(group_samples, "transient")
    assert summary["total"] == 30
    assert summary["valid"] == 29
    assert summary["excluded"] == 1
    assert summary["failure_rate"] == round(1 / 30, 6)
    assert summary["exclusion_reasons"] == {"synthetic_invalid": 1}
    remaining = [
        row["duration_ms"] for row in group_samples[1:] if row["valid"]
    ]
    assert summary["duration_ms"] == timing.summarize_values(remaining)


def test_archived_files_are_desensitized():
    archive = _archive_dir()
    files = sorted(path for path in archive.iterdir() if path.is_file())
    assert [path.name for path in files] == [
        "config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl",
    ]
    history_ids = [run["run_id"] for run in timing.build_history()]
    patterns = [
        "s" + "k-",
        "s" + "k_",
        r"-[A-Za-z0-9]{16,}",
        "g" + r"hp_[A-Za-z0-9]{20,}",
        "A" + r"KIA[0-9A-Z]{16}",
        "PRIVATE " + "KEY",
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        r"[0-9a-fA-F]{32,}",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert timing.ANALYST_TOKEN not in text
        for identifier in history_ids:
            assert identifier not in text
        for pattern in patterns:
            assert re.search(pattern, text) is None, (path.name, pattern)


def test_new_run_id_and_default_allocation_are_unique_and_protocol_is_fixed(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)
    first_id = timing.new_run_id(now=fixed, token="1a2b3c4d")
    second_id = timing.new_run_id(now=fixed, token="1a2b3c4e")
    assert first_id != second_id
    assert first_id.startswith(timing.RUN_ID_PREFIX)
    assert timing.PROTOCOL_VERSION != first_id
    assert timing.PROTOCOL_VERSION == "ea-063f-failure-timing-v1"

    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    allocated_id, allocated_path = timing.allocate_default_output(now=fixed, token="1a2b3c4d")
    assert allocated_id == first_id
    assert allocated_path.name == first_id
    assert allocated_path.is_dir()
    with pytest.raises(timing.ArchiveConflictError):
        timing.allocate_default_output(now=fixed, token="1a2b3c4d")


def test_legacy_archives_and_subpaths_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    for name in timing.LEGACY_OUTPUT_NAMES:
        with pytest.raises(timing.ArchiveConflictError, match="legacy archive"):
            timing.validate_output_dir(timing.ARCHIVE_ROOT / name)
        with pytest.raises(timing.ArchiveConflictError, match="legacy archive"):
            timing.validate_output_dir(timing.ARCHIVE_ROOT / name / "nested")
        with pytest.raises(timing.ArchiveConflictError, match="legacy archive"):
            timing.validate_output_dir(timing.ARCHIVE_ROOT)


def test_dangling_symlink_is_rejected_before_resolve(tmp_path):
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

    def fake_measurement(samples: int, warmup: int):
        return _empty_records(), _empty_records(), {}

    monkeypatch.setattr(timing, "run_measurement", fake_measurement)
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
        "config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl",
    ]


def test_explicit_same_output_path_is_refused_before_measurement(tmp_path, monkeypatch, capsys):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    calls: list[tuple[int, int]] = []

    def fake_measurement(samples: int, warmup: int):
        calls.append((samples, warmup))
        return _empty_records(), _empty_records(), {}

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
        "config.json", "metrics.json", "report.md", "samples.jsonl", "warmup.jsonl",
    ]


def test_display_output_path_redacts_external_paths(tmp_path):
    assert timing.display_output_path(tmp_path / "secret-user-dir") == "<external>"
    repo_relative = timing.ROOT / "docs/evaluation_runs/enterprise/example-run"
    assert timing.display_output_path(repo_relative) == (
        "docs/evaluation_runs/enterprise/example-run"
    )


def test_build_reproduce_command_has_no_output_and_validates_parameters():
    command = timing.build_reproduce_command(samples=30, warmup=3)
    assert "--output" not in command
    assert "--samples 30" in command
    assert "--warmup 3" in command
    with pytest.raises(ValueError):
        timing.build_reproduce_command(samples=0, warmup=3)
    with pytest.raises(ValueError):
        timing.build_reproduce_command(samples=30, warmup=-1)
