"""EA-071 deterministic checks for overview second-round submit timing."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import shlex
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "overview_submit_timing.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
ARCHIVE_PREFIX = "ea-071-overview-submit-timing-"


def load_timing():
    spec = importlib.util.spec_from_file_location("overview_submit_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["overview_submit_timing"] = module
    spec.loader.exec_module(module)
    return module


timing = load_timing()


class FakeClock:
    def __init__(self, now: float = 100.0):
        self.now = now
        self.reads = 0

    def read(self) -> float:
        self.reads += 1
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeButton:
    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.label = "生成报告"
        self.clicked = False
        self.ran = False

    def click(self):
        self.clicked = True
        self.clock.advance(0.01)
        return self

    def run(self):
        self.ran = True
        self.clock.advance(0.02)
        return self


class FakeApp:
    def __init__(self, button):
        self.button = [button]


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


def _summary_record(
    *,
    group: str = "normal",
    valid: bool = True,
    duration_ms: float | None = 1.0,
    reason: str | None = None,
    business_status: str | None = "completed",
    measurement_ok: bool | None = None,
    business_contract_ok: bool | None = None,
    planner_call_delta: int | None = 2,
    tool_call_delta: int | None = 3,
    attempt_delta: int | None = 3,
    run_delta: int | None = 1,
) -> dict:
    if measurement_ok is None:
        measurement_ok = valid
    if business_contract_ok is None:
        business_contract_ok = valid
    return {
        "group": group,
        "duration_ms": duration_ms,
        "valid": valid,
        "measurement_ok": measurement_ok,
        "business_contract_ok": business_contract_ok,
        "business_status": business_status,
        "expected_business_status": timing.GROUP_SPECS[group]["expected_business_status"],
        "exclusion_reason": reason,
        "measurement_error": reason if not measurement_ok else None,
        "business_error": reason if not business_contract_ok else None,
        "submit_increment_ok": valid,
        "same_thread_new_run_ok": valid,
        "second_task_ok": valid,
        "sales_480_evidence_ok": valid,
        "policy_evidence_ok": valid,
        "inventory_result_ok": valid,
        "no_stale_inventory_ok": valid,
        "no_inventory_reuse_ok": valid,
        "call_increment_ok": valid,
        "attempt_tools_ok": valid,
        "reuse_absent_ok": valid,
        "planner_call_delta": planner_call_delta,
        "tool_call_delta": tool_call_delta,
        "attempt_delta": attempt_delta,
        "run_delta": run_delta,
        "timed_request_count": 7 if valid else None,
        "timed_get_count": 6 if valid else None,
        "timed_put_count": 1 if valid else None,
        "timed_other_write_count": 0 if valid else None,
        "forbidden_request_count": 0 if valid else None,
        "app_exception_count": 0 if valid else None,
        "app_error_count": 0 if valid else None,
        "ui_sales_ok": valid,
        "ui_policy_ok": valid,
        "ui_old_sales_absent": valid,
        "ui_status_ok": valid,
        "ui_inventory_ok": valid,
        "ui_sections_ok": valid,
    }


def _empty_records() -> dict[str, list[dict]]:
    return {group: [] for group in timing.GROUPS}


def _write_synthetic_archive(
    target: Path,
    *,
    run_id: str = "ea-071-overview-submit-timing-20261229-101010-1a2b3c4d",
) -> tuple[dict, dict]:
    config = timing.build_config(
        samples=30,
        warmup=3,
        metadata={},
        output=target,
        run_id=run_id,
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
    assert clock.reads == 2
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
    assert clock.reads == 2
    assert clock.read() == pytest.approx(100.125)


def test_click_submit_button_times_only_click_through_rerun():
    clock = FakeClock()
    clock.advance(5.0)
    button = FakeButton(clock)
    app = FakeApp(button)

    found = timing._find_submit_button(app)
    clock.advance(7.0)
    result = timing.click_submit_button(found, clock.read)
    clock.advance(11.0)

    assert found is button
    assert button.clicked and button.ran
    assert result.duration_ms == pytest.approx(30.0)
    assert result.error is None
    assert clock.reads == 2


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


def test_summary_keeps_failures_in_denominator_and_separates_measurement():
    records = [
        _summary_record(
            group="failure", valid=True, duration_ms=100.0,
            business_status="partial_missing_inventory",
            tool_call_delta=4, attempt_delta=4,
        ),
        _summary_record(
            group="failure", valid=True, duration_ms=300.0,
            business_status="partial_missing_inventory",
            tool_call_delta=4, attempt_delta=4,
        ),
        _summary_record(
            group="failure", valid=False, duration_ms=50.0,
            reason="submit_count_mismatch", measurement_ok=False,
            business_contract_ok=True,
            business_status="partial_missing_inventory",
            tool_call_delta=4, attempt_delta=4,
        ),
        _summary_record(
            group="failure", valid=False, duration_ms=None,
            reason="setup_exception:RuntimeError", measurement_ok=False,
            business_contract_ok=False, business_status=None,
            planner_call_delta=None, tool_call_delta=None,
            attempt_delta=None, run_delta=None,
        ),
    ]

    summary = timing.summarize_group(records, "failure")

    assert summary["attempts"] == 4
    assert summary["n"] == 2
    assert summary["valid"] == 2
    assert summary["excluded"] == 2
    assert summary["failure_rate"] == 0.5
    assert summary["exclusion_reasons"] == {
        "submit_count_mismatch": 1,
        "setup_exception:RuntimeError": 1,
    }
    assert summary["duration_ms"] == {
        "n": 2, "p50": 200.0, "p95": 300.0, "min": 100.0, "max": 300.0,
    }
    assert summary["business_status"] == {"partial_missing_inventory": 3}
    assert summary["measurement_ok"] == 2
    assert summary["measurement_failed"] == 2
    assert summary["business_contract_ok"] == 3
    assert summary["business_contract_failed"] == 1
    assert summary["checks"]["submit_increment_ok"] == 2
    assert summary["timed_request_count"] == {"min": 7, "max": 7, "total": 14}
    assert summary["delta_means"]["tool_call"] == 4.0


def test_empty_summary_has_null_quantiles_and_zero_denominator():
    summary = timing.summarize_group([], "normal")

    assert summary["attempts"] == 0
    assert summary["n"] == 0
    assert summary["excluded"] == 0
    assert summary["failure_rate"] == 0.0
    assert summary["duration_ms"] == {
        "n": 0, "p50": None, "p95": None, "min": None, "max": None,
    }
    assert summary["timed_request_count"] == {"min": None, "max": None, "total": 0}
    assert summary["business_status"] == {}


def test_failure_group_partial_report_is_a_valid_business_status():
    record = _summary_record(
        group="failure", valid=True, duration_ms=250.0,
        business_status="partial_missing_inventory",
        tool_call_delta=4, attempt_delta=4,
    )
    summary = timing.summarize_group([record], "failure")

    assert summary["valid"] == 1
    assert summary["excluded"] == 0
    assert summary["business_status"] == {"partial_missing_inventory": 1}
    assert summary["measurement_failed"] == 0
    assert summary["business_contract_failed"] == 0
    assert timing._business_status({
        "status": "partial", "missing_tools": ["inventory_status"],
    }) == "partial_missing_inventory"
    assert timing._business_status({"status": "completed"}) == "completed"


def test_real_measurement_uses_clock_only_around_submit_click():
    clock = FakeClock()
    clock.advance(100.0)

    def read():
        clock.reads += 1
        return 100.0 + 0.5 * clock.reads

    records, warmup, metadata = timing.run_measurement(
        samples=1, warmup=0, clock=read,
    )

    assert clock.reads == 4
    assert warmup == {"normal": [], "failure": []}
    assert metadata == {}
    for group, expected_status, expected_tools in (
        ("normal", "completed", 3),
        ("failure", "partial_missing_inventory", 4),
    ):
        record = records[group][0]
        assert record["valid"] is True, record["exclusion_reason"]
        assert record["measurement_ok"] is True
        assert record["business_contract_ok"] is True
        assert record["business_status"] == expected_status
        assert record["expected_business_status"] == expected_status
        assert record["duration_ms"] == pytest.approx(500.0)
        assert record["exclusion_reason"] is None
        assert record["measurement_error"] is None
        assert record["business_error"] is None
        assert record["submit_increment_ok"] is True
        assert record["same_thread_new_run_ok"] is True
        assert record["second_task_ok"] is True
        assert record["sales_480_evidence_ok"] is True
        assert record["policy_evidence_ok"] is True
        assert record["inventory_result_ok"] is True
        assert record["no_stale_inventory_ok"] is True
        assert record["no_inventory_reuse_ok"] is True
        assert record["call_increment_ok"] is True
        assert record["attempt_tools_ok"] is True
        assert record["reuse_absent_ok"] is True
        assert record["planner_call_delta"] == 2
        assert record["tool_call_delta"] == expected_tools
        assert record["attempt_delta"] == expected_tools
        assert record["run_delta"] == 1
        assert record["timed_put_count"] == 1
        assert record["timed_request_count"] == 7
        assert record["forbidden_request_count"] == 0
        assert record["app_exception_count"] == 0
        assert record["app_error_count"] == 0
        assert record["ui_sales_ok"] is True
        assert record["ui_policy_ok"] is True
        assert record["ui_old_sales_absent"] is True
        assert record["ui_status_ok"] is True
        assert record["ui_inventory_ok"] is True
        assert record["ui_sections_ok"] is True


def test_archived_full_measurement_matches_metrics_and_denominators():
    archive = _archive_dir()
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(archive / "samples.jsonl")
    warmups = _read_jsonl(archive / "warmup.jsonl")
    report = (archive / "report.md").read_text(encoding="utf-8")

    assert config["protocol_version"] == timing.PROTOCOL_VERSION
    assert config["branch"] == timing.BRANCH
    assert config["base_short_sha"] == timing.BASE_SHORT_SHA
    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["measurement"]["no_machine_duration_threshold"] is True
    assert config["measurement"]["no_online_extrapolation"] is True
    assert config["measurement"]["no_real_timeout_wait"] is True
    assert len(samples) == 60
    assert len(warmups) == 6
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["warmup"]["total"] == 6
    assert metrics["failures"] == []
    assert metrics["measurement_failures"] == []
    assert metrics["business_contract_failures"] == []
    assert [(row["round"], row["order_position"], row["group"]) for row in samples[:4]] == [
        (1, 1, "normal"),
        (1, 2, "failure"),
        (2, 1, "failure"),
        (2, 2, "normal"),
    ]
    assert "## 正式实测" in report
    assert "## 预热" in report
    assert "## 业务状态与测量失败" in report

    for group in timing.GROUPS:
        group_samples = [row for row in samples if row["group"] == group]
        valid = [row for row in group_samples if row["valid"]]
        summary = metrics["groups"][group]
        assert len(group_samples) == 30
        assert len(valid) == 30
        assert summary["attempts"] == 30
        assert summary["n"] == 30
        assert summary["valid"] == 30
        assert summary["excluded"] == 0
        assert summary["failure_rate"] == 0.0
        assert summary["exclusion_reasons"] == {}
        assert summary["duration_ms"] == timing.summarize_values([
            row["duration_ms"] for row in valid
        ])
        assert summary["business_status"] == {
            timing.GROUP_SPECS[group]["expected_business_status"]: 30,
        }
        assert summary["measurement_failed"] == 0
        assert summary["business_contract_failed"] == 0
        for check in (
            "submit_increment_ok", "same_thread_new_run_ok", "second_task_ok",
            "sales_480_evidence_ok", "policy_evidence_ok", "inventory_result_ok",
            "no_stale_inventory_ok", "no_inventory_reuse_ok", "call_increment_ok",
            "attempt_tools_ok", "reuse_absent_ok", "ui_sales_ok", "ui_policy_ok",
            "ui_old_sales_absent", "ui_status_ok", "ui_inventory_ok",
            "ui_sections_ok",
        ):
            assert summary["checks"][check] == 30, check
        assert summary["timed_request_count"] == {"min": 7, "max": 7, "total": 210}
        assert all(row["duration_ms"] is not None for row in valid)
        assert all(row["business_status"] == timing.GROUP_SPECS[group]["expected_business_status"] for row in valid)
        warmup_group = [row for row in warmups if row["group"] == group]
        assert len(warmup_group) == 3
        assert metrics["warmup"]["groups"][group]["total"] == 3
        assert metrics["warmup"]["groups"][group]["valid"] == 3


def test_archived_files_have_no_identifiers_or_sensitive_patterns():
    archive = _archive_dir()
    patterns = {
        "sk_prefix": re.compile(r"\bsk[-_][A-Za-z0-9]{8,}"),
        "hyphen_slug_16": re.compile(r"-[A-Za-z0-9]{16,}"),
        "ghp": re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        "akia": re.compile(r"AKIA[A-Z0-9]{16,}"),
        "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        "uuid": re.compile(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
        ),
        "long_hex": re.compile(
            r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}(?![0-9a-fA-F])"
        ),
    }
    for path in sorted(archive.iterdir()):
        content = path.read_text(encoding="utf-8")
        for name, pattern in patterns.items():
            match = pattern.search(content)
            assert match is None, (path.name, name, match.group(0) if match else None)
        assert timing.ANALYST_TOKEN not in content
        assert "Bearer" not in content
        assert "ev-sales-" not in content
        assert "ev-stock-" not in content
        assert "ev-policy-" not in content
        assert path.stat().st_size < 1_000_000


def test_new_run_id_and_default_allocation_are_unique_and_protocol_is_fixed(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)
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
    assert "ea-071" in first_run
    with pytest.raises(timing.ArchiveConflictError):
        timing.allocate_default_output(now=fixed, token="1a2b3c4d")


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

    fresh = archive_root / "ea-071-overview-submit-timing-20261229-100000-1a2b3c4d"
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

    def fake_measurement(samples: int, warmup: int):
        return _empty_records(), _empty_records(), {}

    monkeypatch.setattr(timing, "run_measurement", fake_measurement)
    assert timing.main(["--samples", "30", "--warmup", "0"]) == 0
    first_targets = list(archive_root.iterdir())
    assert len(first_targets) == 1
    first_target = first_targets[0]
    first_config = json.loads((first_target / "config.json").read_text(encoding="utf-8"))
    first_snapshot = _snapshot(first_target)
    assert first_config["run_id"] == first_target.name
    assert first_config["protocol_version"] == timing.PROTOCOL_VERSION

    assert timing.main(["--samples", "30", "--warmup", "0"]) == 0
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
    assert timing.main(["--output", str(target), "--samples", "30", "--warmup", "0"]) == 0
    before = _snapshot(target)
    assert calls == [(30, 0)]
    calls.clear()
    capsys.readouterr()

    assert timing.main(["--output", str(target), "--samples", "30", "--warmup", "0"]) == 2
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


def test_explicit_new_output_writes_consistent_metadata_without_local_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    target = tmp_path / "alice-private-overview-run"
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
    assert samples == []
    assert warmups == []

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

    def fake_measurement(samples: int, warmup: int):
        return _empty_records(), _empty_records(), {}

    monkeypatch.setattr(timing, "run_measurement", fake_measurement)
    command = timing.build_reproduce_command(samples=30, warmup=0)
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
    relative = tmp_path / "docs/evaluation_runs/enterprise/ea-071-overview-submit-timing-20261229"
    assert timing.display_output_path(relative) == (
        "docs/evaluation_runs/enterprise/ea-071-overview-submit-timing-20261229"
    )
    external = tmp_path.parent / "outside-root" / "alice-username"
    rendered = timing.display_output_path(external)
    assert rendered == "<external>"
    assert "alice-username" not in rendered
