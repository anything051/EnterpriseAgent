"""EA-077/EA-078 deterministic checks for memory-recall locate timing."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import shutil
import shlex
import statistics
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "memory_locate_timing.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
ARCHIVE_GROUPS = ("working", "episodic")
ARCHIVE_SPECS = (
    {
        "label": "ea-077",
        "directory": "ea-077-memory-locate-timing-20261230-021247-b928bc6f",
        "family_prefix": "ea-077-memory-locate-timing-",
        "protocol_version": "ea-077-memory-locate-timing-v1",
        "branch": "sol/ea-077-memory-locate-timing",
        "base_short_sha": "5da55008",
        "window_requests": 6,
        "window_total": 180,
        "window_phrase": "six read-only GETs total",
    },
    {
        "label": "ea-078",
        "directory": "ea-078-memory-locate-timing-20261230-033950-977ed472",
        "family_prefix": "ea-078-memory-locate-timing-",
        "protocol_version": "ea-078-memory-locate-timing-v1",
        "branch": "sol/ea-078-memory-locate-rerun",
        "base_short_sha": "15f687d7",
        "window_requests": 3,
        "window_total": 90,
        "window_phrase": "three read-only GETs total",
    },
)
ZERO_DELTA_MEANS = {
    "puts": 0.0,
    "thread_posts": 0.0,
    "resumes": 0.0,
    "planner_call": 0.0,
    "tool_call": 0.0,
    "attempt": 0.0,
    "run": 0.0,
}
DELTA_ROW_FIELDS = (
    "puts_delta",
    "thread_posts_delta",
    "resumes_delta",
    "planner_call_delta",
    "tool_call_delta",
    "attempt_delta",
    "run_delta",
)
CHECK_FIELDS = (
    "selected_run_ok",
    "pending_intent_consumed_ok",
    "label_update_ok",
    "target_sections_ok",
    "inventory_success_evidence_ok",
    "first_failure_record_ok",
    "report_contract_ok",
    "ui_target_text_ok",
    "ui_old_sales_absent_ok",
    "read_only_snapshot_ok",
    "no_submit_ok",
    "no_resume_ok",
    "no_tool_model_call_ok",
    "no_memory_write_ok",
    "no_memory_request_ok",
    "no_duplicate_request_ok",
    "window_request_pattern_ok",
)


def load_timing():
    spec = importlib.util.spec_from_file_location(
        "memory_locate_timing", SCRIPT,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["memory_locate_timing"] = module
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
    def __init__(self, clock: FakeClock, *, label: str = "定位来源运行"):
        self.clock = clock
        self.label = label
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


class FakeCard:
    def __init__(self, buttons):
        self.button = list(buttons)


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _archive_dir(spec: dict, *, root: Path | None = None) -> Path:
    archive_root = ARCHIVE_ROOT if root is None else root
    archive = archive_root / spec["directory"]
    assert archive.name == spec["directory"]
    assert archive.is_dir(), (
        f"missing fixed archive directory: {spec['directory']}"
    )
    return archive


def test_archive_specs_lock_fixed_directories_and_window_baselines():
    assert [spec["label"] for spec in ARCHIVE_SPECS] == ["ea-077", "ea-078"]
    assert {
        spec["label"]: spec["window_requests"] for spec in ARCHIVE_SPECS
    } == {"ea-077": 6, "ea-078": 3}
    for spec in ARCHIVE_SPECS:
        assert spec["window_total"] == spec["window_requests"] * 30
        assert spec["directory"].startswith(spec["family_prefix"])
        archive = _archive_dir(spec)
        assert archive.name == spec["directory"]


def test_archive_dir_rejects_missing_and_drifted_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "ARCHIVE_ROOT", tmp_path)
    spec = ARCHIVE_SPECS[0]
    with pytest.raises(AssertionError, match="missing fixed archive directory"):
        _archive_dir(spec)

    drifted = tmp_path / f"{spec['family_prefix']}20991231-000000-deadbeef"
    drifted.mkdir()
    with pytest.raises(AssertionError, match="missing fixed archive directory"):
        _archive_dir(spec)

    exact = tmp_path / spec["directory"]
    exact.mkdir()
    assert _archive_dir(spec) == exact


def _summary_record(
    *,
    group: str = "working",
    valid: bool = True,
    duration_ms: float | None = 1.0,
    reason: str | None = None,
    business_status: str | None = "first_overview",
    measurement_ok: bool | None = None,
    business_contract_ok: bool | None = None,
    timed_request_count: int | None = 3,
    puts_delta: int | None = 0,
    thread_posts_delta: int | None = 0,
    resumes_delta: int | None = 0,
    planner_call_delta: int | None = 0,
    tool_call_delta: int | None = 0,
    attempt_delta: int | None = 0,
    run_delta: int | None = 0,
) -> dict:
    if measurement_ok is None:
        measurement_ok = valid
    if business_contract_ok is None:
        business_contract_ok = valid
    record = {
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
        "timed_request_count": timed_request_count,
        "puts_delta": puts_delta,
        "thread_posts_delta": thread_posts_delta,
        "resumes_delta": resumes_delta,
        "planner_call_delta": planner_call_delta,
        "tool_call_delta": tool_call_delta,
        "attempt_delta": attempt_delta,
        "run_delta": run_delta,
    }
    for name in timing.CHECK_NAMES:
        record[name] = valid
    return record


def _empty_records() -> dict[str, list[dict]]:
    return {group: [] for group in timing.GROUPS}


def _write_synthetic_archive(
    target: Path,
    *,
    run_id: str = "ea-078-memory-locate-timing-20261230-101010-1a2b3c4d",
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


def test_click_locate_button_times_only_click_through_run():
    clock = FakeClock()
    clock.advance(5.0)
    button = FakeButton(clock)
    card = FakeCard([button])

    found = timing._find_card_locate_button(card)
    clock.advance(7.0)
    result = timing.click_locate_button(found, clock.read)
    clock.advance(11.0)

    assert found is button
    assert button.clicked and button.ran
    assert result.duration_ms == pytest.approx(30.0)
    assert result.error is None
    assert clock.reads == 2
    with pytest.raises(AssertionError):
        timing._find_card_locate_button(FakeCard([]))
    with pytest.raises(AssertionError):
        timing._find_card_locate_button(FakeCard([FakeButton(clock), FakeButton(clock)]))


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
        _summary_record(valid=True, duration_ms=100.0),
        _summary_record(valid=True, duration_ms=300.0),
        _summary_record(
            valid=False, duration_ms=50.0, reason="wrong_jump",
            measurement_ok=False, business_contract_ok=True,
            business_status="second_sales", timed_request_count=7,
        ),
        _summary_record(
            valid=False, duration_ms=None,
            reason="setup_exception:RuntimeError",
            measurement_ok=False, business_contract_ok=False,
            business_status=None, timed_request_count=None,
            puts_delta=None, thread_posts_delta=None, resumes_delta=None,
            planner_call_delta=None, tool_call_delta=None,
            attempt_delta=None, run_delta=None,
        ),
    ]

    summary = timing.summarize_group(records, "working")

    assert summary["attempts"] == 4
    assert summary["n"] == 2
    assert summary["valid"] == 2
    assert summary["excluded"] == 2
    assert summary["failure_rate"] == 0.5
    assert summary["exclusion_reasons"] == {
        "wrong_jump": 1,
        "setup_exception:RuntimeError": 1,
    }
    assert summary["duration_ms"] == {
        "n": 2, "p50": 200.0, "p95": 300.0, "min": 100.0, "max": 300.0,
    }
    assert summary["business_status"] == {
        "first_overview": 2, "second_sales": 1,
    }
    assert summary["measurement_ok"] == 2
    assert summary["measurement_failed"] == 2
    assert summary["business_contract_ok"] == 3
    assert summary["business_contract_failed"] == 1
    assert summary["checks"]["selected_run_ok"] == 2
    assert summary["timed_request_count"] == {"min": 3, "max": 3, "total": 6}
    assert summary["delta_means"] == {
        "puts": 0.0,
        "thread_posts": 0.0,
        "resumes": 0.0,
        "planner_call": 0.0,
        "tool_call": 0.0,
        "attempt": 0.0,
        "run": 0.0,
    }


def test_empty_summary_has_null_quantiles_and_zero_denominator():
    summary = timing.summarize_group([], "working")

    assert summary["attempts"] == 0
    assert summary["n"] == 0
    assert summary["excluded"] == 0
    assert summary["failure_rate"] == 0.0
    assert summary["duration_ms"] == {
        "n": 0, "p50": None, "p95": None, "min": None, "max": None,
    }
    assert summary["timed_request_count"] == {"min": None, "max": None, "total": 0}
    assert summary["measurement_failed"] == 0
    assert summary["business_contract_failed"] == 0


def _fake_window_checks() -> dict:
    return {
        "timed_request_count": 3,
        "timed_get_count": 3,
        "timed_write_count": 0,
        "timed_memory_request_count": 0,
        "timed_unexpected_request_count": 0,
        "timed_duplicate_request_count": 0,
        "no_submit_ok": True,
        "no_resume_ok": True,
        "no_memory_write_ok": True,
        "no_memory_request_ok": True,
        "no_duplicate_request_ok": True,
        "window_request_pattern_ok": True,
    }


def _fake_snapshot_checks() -> dict:
    return {
        "puts_delta": 0,
        "thread_posts_delta": 0,
        "resumes_delta": 0,
        "planner_call_delta": 0,
        "tool_call_delta": 0,
        "attempt_delta": 0,
        "run_delta": 0,
        "memory_unchanged": True,
        "read_only_snapshot_ok": True,
    }


class FakeMeasureSession:
    def __init__(self, *, selected: str, button):
        self.group = "working"
        self.first_run_id = "first-run"
        self.second_run_id = "second-run"
        self.before = dict(timing.EXPECTED_BASELINE)
        self.before_http_count = 0
        self.memory_before = {"working": [], "episodic": [], "semantic": []}
        self._button = button
        self.app = type(
            "FakeApp",
            (),
            {
                "exception": [],
                "error": [],
                "session_state": {},
                "selectbox": [type("Box", (), {"label": "会话记录", "value": selected})()],
            },
        )()
        self.harness = type("FakeHarness", (), {"http_log": []})()

    def target_button(self):
        return self._button


def test_wrong_jump_is_measurement_failure_and_sample_is_retained(monkeypatch):
    clock = FakeClock()
    session = FakeMeasureSession(selected="second-run", button=FakeButton(clock))
    monkeypatch.setattr(timing, "_window_checks", lambda *a, **k: _fake_window_checks())
    monkeypatch.setattr(timing, "_snapshot_checks", lambda *a, **k: _fake_snapshot_checks())
    monkeypatch.setattr(
        timing, "_inspect_located_ui",
        lambda *a, **k: {name: True for name in timing.BUSINESS_REASON_BY_CHECK},
    )

    record = timing.measure_session(session, clock.read)

    assert record["valid"] is False
    assert record["measurement_ok"] is False
    assert record["business_contract_ok"] is True
    assert record["business_status"] == "second_sales"
    assert "wrong_jump" in record["measurement_error"]
    assert record["selected_run_ok"] is False
    assert record["duration_ms"] == pytest.approx(30.0)

    summary = timing.summarize_group([record], "working")
    assert summary["attempts"] == 1
    assert summary["valid"] == 0
    assert summary["measurement_failed"] == 1
    assert summary["exclusion_reasons"] == {"wrong_jump": 1}


def test_action_exception_is_measurement_failure_and_sample_is_retained(monkeypatch):
    class RaisingButton(FakeButton):
        def run(self):
            self.ran = True
            self.clock.advance(0.125)
            raise RuntimeError("synthetic click failure")

    clock = FakeClock()
    session = FakeMeasureSession(selected="first-run", button=RaisingButton(clock))
    monkeypatch.setattr(timing, "_window_checks", lambda *a, **k: _fake_window_checks())
    monkeypatch.setattr(timing, "_snapshot_checks", lambda *a, **k: _fake_snapshot_checks())
    monkeypatch.setattr(
        timing, "_inspect_located_ui",
        lambda *a, **k: {name: True for name in timing.BUSINESS_REASON_BY_CHECK},
    )

    record = timing.measure_session(session, clock.read)

    assert record["valid"] is False
    assert record["measurement_ok"] is False
    assert record["business_contract_ok"] is True
    assert "action_exception:RuntimeError" in record["measurement_error"]
    assert record["selected_run_ok"] is True
    assert record["duration_ms"] == pytest.approx(135.0)

    summary = timing.summarize_group([record], "working")
    assert summary["attempts"] == 1
    assert summary["valid"] == 0
    assert summary["measurement_failed"] == 1


def test_real_measurement_uses_clock_only_around_locate_click():
    clock = FakeClock()
    clock.advance(100.0)

    def read():
        clock.reads += 1
        return 100.0 + 0.5 * clock.reads

    records, warmup, metadata = timing.run_measurement(
        samples=1, warmup=0, clock=read,
    )

    assert clock.reads == 4
    assert warmup == {"working": [], "episodic": []}
    assert metadata == {}
    for group in timing.GROUPS:
        record = records[group][0]
        assert record["valid"] is True, record["exclusion_reason"]
        assert record["measurement_ok"] is True
        assert record["business_contract_ok"] is True
        assert record["business_status"] == "first_overview"
        assert record["expected_business_status"] == "first_overview"
        assert record["duration_ms"] == pytest.approx(500.0)
        assert record["exclusion_reason"] is None
        assert record["measurement_error"] is None
        assert record["business_error"] is None
        for name in timing.CHECK_NAMES:
            assert record[name] is True, name
        assert record["timed_request_count"] == 3
        assert record["timed_get_count"] == 3
        assert record["timed_write_count"] == 0
        assert record["timed_memory_request_count"] == 0
        assert record["timed_duplicate_request_count"] == 0
        for field in timing.DELTA_FIELDS.values():
            assert record[field] == 0, field
        assert record["app_exception_count"] == 0
        assert record["app_error_count"] == 0


def _verify_full_measurement(archive: Path, spec: dict) -> None:
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(archive / "samples.jsonl")
    warmups = _read_jsonl(archive / "warmup.jsonl")
    report = (archive / "report.md").read_text(encoding="utf-8")

    expected_requests = {"ea-077": 6, "ea-078": 3}[spec["label"]]
    assert spec["window_requests"] == expected_requests
    assert spec["window_total"] == expected_requests * 30

    assert config["run_id"] == metrics["run_id"] == archive.name
    assert config["protocol_version"] == metrics["protocol_version"] == spec["protocol_version"]
    assert config["branch"] == metrics["branch"] == spec["branch"]
    assert config["base_short_sha"] == metrics["base_short_sha"] == spec["base_short_sha"]
    assert spec["window_phrase"] in config["measurement"]["window_request_expectation"]
    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["measurement"]["no_machine_duration_threshold"] is True
    assert config["measurement"]["no_online_extrapolation"] is True
    assert config["measurement"]["no_model_adoption_claim"] is True
    assert tuple(metrics["groups"]) == ARCHIVE_GROUPS
    assert len(samples) == 60
    assert len(warmups) == 6
    assert metrics["warmup"]["per_group"] == 3
    assert metrics["warmup"]["total"] == 6
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["failures"] == []
    assert metrics["measurement_failures"] == []
    assert metrics["business_contract_failures"] == []
    assert [(row["round"], row["order_position"], row["group"]) for row in samples[:4]] == [
        (1, 1, "working"),
        (1, 2, "episodic"),
        (2, 1, "episodic"),
        (2, 2, "working"),
    ]
    assert spec["protocol_version"] in report
    assert spec["base_short_sha"] in report
    assert spec["window_phrase"] in report
    assert "## 正式实测" in report
    assert "## 预热（不计入有效统计）" in report
    assert "## 业务状态与测量失败" in report
    assert "## 边界与未核实项" in report

    for row in samples + warmups:
        assert row["timed_request_count"] == expected_requests
        assert row["timed_get_count"] == expected_requests
        assert row["timed_write_count"] == 0
        assert row["timed_memory_request_count"] == 0
        assert row["timed_unexpected_request_count"] == 0
        assert row["timed_duplicate_request_count"] == 0
        assert row["app_exception_count"] == 0
        assert row["app_error_count"] == 0
        for field in DELTA_ROW_FIELDS:
            assert row[field] == 0, (row["group"], field)
        assert row["business_status"] == "first_overview"
        assert row["expected_business_status"] == "first_overview"
        for name in CHECK_FIELDS:
            assert row[name] is True, (row["group"], name)

    for group in ARCHIVE_GROUPS:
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
        durations = [row["duration_ms"] for row in valid]
        ordered = sorted(durations)
        assert summary["duration_ms"] == timing.summarize_values(durations)
        assert summary["duration_ms"] == {
            "n": len(durations),
            "p50": round(statistics.median(durations), 2),
            "p95": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2),
            "min": round(ordered[0], 2),
            "max": round(ordered[-1], 2),
        }
        assert summary["business_status"] == {"first_overview": 30}
        assert summary["measurement_failed"] == 0
        assert summary["business_contract_failed"] == 0
        for name in CHECK_FIELDS:
            assert summary["checks"][name] == 30, name
        assert summary["timed_request_count"] == {
            "min": expected_requests,
            "max": expected_requests,
            "total": spec["window_total"],
        }
        assert summary["delta_means"] == ZERO_DELTA_MEANS
        assert all(row["duration_ms"] is not None for row in valid)
        assert all(row["business_status"] == "first_overview" for row in valid)
        warmup_group = [row for row in warmups if row["group"] == group]
        assert len(warmup_group) == 3
        assert all(row["valid"] for row in warmup_group)
        warmup_summary = metrics["warmup"]["groups"][group]
        assert warmup_summary["total"] == 3
        assert warmup_summary["valid"] == 3
        assert warmup_summary["attempts"] == 3
        warmup_durations = [row["duration_ms"] for row in warmup_group]
        warmup_ordered = sorted(warmup_durations)
        assert warmup_summary["duration_ms"] == {
            "n": len(warmup_durations),
            "p50": round(statistics.median(warmup_durations), 2),
            "p95": round(
                warmup_ordered[math.ceil(0.95 * len(warmup_ordered)) - 1], 2,
            ),
            "min": round(warmup_ordered[0], 2),
            "max": round(warmup_ordered[-1], 2),
        }
        assert warmup_summary["timed_request_count"] == {
            "min": expected_requests,
            "max": expected_requests,
            "total": expected_requests * 3,
        }
        assert warmup_summary["delta_means"] == ZERO_DELTA_MEANS


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archived_full_measurement_matches_metrics_and_denominators(spec):
    _verify_full_measurement(_archive_dir(spec), spec)


def _verify_sensitive_patterns(archive: Path) -> None:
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
            assert match is None, (
                path.name, name, match.group(0) if match else None,
            )
        assert timing.ANALYST_TOKEN not in content
        assert "Bearer" not in content
        assert "ev-sales-" not in content
        assert "ev-stock-" not in content
        assert "ev-policy-" not in content
        assert path.stat().st_size < 1_000_000


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archived_files_have_no_identifiers_or_sensitive_patterns(spec):
    _verify_sensitive_patterns(_archive_dir(spec))


def _copy_fixed_archive(root: Path, spec: dict) -> Path:
    target = root / spec["directory"]
    shutil.copytree(ARCHIVE_ROOT / spec["directory"], target)
    return target


def _add_same_prefix_siblings(root: Path, spec: dict, source: Path) -> tuple[Path, Path]:
    older = root / f"{spec['family_prefix']}20200101-000000-deadbeef"
    newer = root / f"{spec['family_prefix']}20991231-235959-deadbeef"
    for sibling in (older, newer):
        shutil.copytree(source, sibling)
        config_path = sibling / "config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["protocol_version"] = "ea-000-memory-locate-timing-v0"
        config_path.write_text(json.dumps(config), encoding="utf-8")
    return older, newer


def _verify_archive_root(archive_root: Path, spec: dict) -> Path:
    archive = _archive_dir(spec, root=archive_root)
    _verify_full_measurement(archive, spec)
    _verify_sensitive_patterns(archive)
    return archive


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_fixed_archive_coexists_with_same_prefix_newer_and_older_directories(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    older, newer = _add_same_prefix_siblings(root, spec, fixed)
    assert older.name < spec["directory"] < newer.name
    archive = _verify_archive_root(root, spec)
    assert archive == fixed


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_fixed_archive_missing_or_renamed_fails_with_same_prefix_siblings(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    _add_same_prefix_siblings(root, spec, fixed)
    shutil.rmtree(fixed)
    with pytest.raises(AssertionError, match="missing fixed archive directory"):
        _verify_archive_root(root, spec)

    renamed = root / f"{spec['family_prefix']}20991231-000000-cafebabe"
    shutil.copytree(ARCHIVE_ROOT / spec["directory"], renamed)
    with pytest.raises(AssertionError, match="missing fixed archive directory"):
        _verify_archive_root(root, spec)


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archive_verification_rejects_wrong_protocol_version(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    _add_same_prefix_siblings(root, spec, fixed)
    config_path = fixed / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["protocol_version"] = f"{spec['protocol_version']}-drifted"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(AssertionError):
        _verify_archive_root(root, spec)


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archive_verification_rejects_single_row_window_request_swap(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    _add_same_prefix_siblings(root, spec, fixed)
    swapped = 3 if spec["window_requests"] == 6 else 6
    samples_path = fixed / "samples.jsonl"
    rows = _read_jsonl(samples_path)
    rows[0]["timed_request_count"] = swapped
    rows[0]["timed_get_count"] = swapped
    samples_path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _verify_archive_root(root, spec)


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archive_verification_recomputes_statistics_and_rejects_drift(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    _add_same_prefix_siblings(root, spec, fixed)
    samples_path = fixed / "samples.jsonl"
    rows = _read_jsonl(samples_path)
    rows[0]["duration_ms"] = float(rows[0]["duration_ms"]) + 100.0
    samples_path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _verify_archive_root(root, spec)


@pytest.mark.parametrize(
    "spec", ARCHIVE_SPECS, ids=[spec["label"] for spec in ARCHIVE_SPECS],
)
def test_archive_verification_rejects_sensitive_patterns(spec, tmp_path):
    root = tmp_path / "enterprise"
    root.mkdir()
    fixed = _copy_fixed_archive(root, spec)
    _add_same_prefix_siblings(root, spec, fixed)
    report_path = fixed / "report.md"
    report_path.write_text(
        report_path.read_text(encoding="utf-8") + "\n" + "ghp_" + "A" * 24 + "\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        _verify_archive_root(root, spec)


def test_new_run_id_and_default_allocation_are_unique_and_protocol_is_fixed(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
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
    assert "ea-078" in first_run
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

    fresh = archive_root / "ea-078-memory-locate-timing-20261230-100000-1a2b3c4d"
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
    target = tmp_path / "alice-private-memory-run"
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
    relative = tmp_path / "docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230"
    assert timing.display_output_path(relative) == (
        "docs/evaluation_runs/enterprise/ea-078-memory-locate-timing-20261230"
    )
    external = tmp_path.parent / "outside-root" / "alice-username"
    rendered = timing.display_output_path(external)
    assert rendered == "<external>"
    assert "alice-username" not in rendered
