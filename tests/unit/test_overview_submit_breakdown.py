"""EA-072 deterministic checks for overview submit breakdown timing."""

from __future__ import annotations

import importlib.util
import json
import math
from datetime import datetime, timezone
from pathlib import Path
import re
import statistics
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "overview_submit_breakdown.py"
ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
ARCHIVE_PREFIX = "ea-072-overview-submit-breakdown-"


def load_breakdown():
    spec = importlib.util.spec_from_file_location(
        "overview_submit_breakdown", SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["overview_submit_breakdown"] = module
    spec.loader.exec_module(module)
    return module


breakdown = load_breakdown()


class FakeClock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def read(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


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
    put_roundtrip_ms: float | None = 0.4,
    retry_sleep_actual_ms: float | None = 0.0,
    retry_sleep_requested_ms: float | None = 0.0,
    residual_click_ms: float | None = 0.6,
    residual_put_ms: float | None = 0.4,
    put_count_in_window: int | None = 1,
    retry_sleep_count: int | None = 0,
    reason: str | None = None,
    business_status: str | None = "completed",
    measurement_ok: bool | None = None,
    business_contract_ok: bool | None = None,
    breakdown_ok: bool | None = None,
) -> dict:
    if measurement_ok is None:
        measurement_ok = valid
    if business_contract_ok is None:
        business_contract_ok = valid
    if breakdown_ok is None:
        breakdown_ok = valid
    return {
        "group": group,
        "duration_ms": duration_ms,
        "put_roundtrip_ms": put_roundtrip_ms,
        "retry_sleep_actual_ms": retry_sleep_actual_ms,
        "retry_sleep_requested_ms": retry_sleep_requested_ms,
        "residual_click_ms": residual_click_ms,
        "residual_put_ms": residual_put_ms,
        "put_count_in_window": put_count_in_window,
        "retry_sleep_count": retry_sleep_count,
        "valid": valid,
        "measurement_ok": measurement_ok,
        "business_contract_ok": business_contract_ok,
        "business_status": business_status,
        "expected_business_status": breakdown.GROUP_SPECS[group]["expected_business_status"],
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
        "ui_sales_ok": valid,
        "ui_policy_ok": valid,
        "ui_old_sales_absent": valid,
        "ui_status_ok": valid,
        "ui_inventory_ok": valid,
        "ui_sections_ok": valid,
        "put_count_ok": breakdown_ok,
        "retry_sleep_count_ok": breakdown_ok,
        "interval_containment_ok": breakdown_ok,
        "retry_sleep_requested_ok": breakdown_ok,
        "retry_sleep_actual_ok": breakdown_ok,
        "add_back_ok": breakdown_ok,
        "breakdown_ok": breakdown_ok,
        "planner_call_delta": 2,
        "tool_call_delta": 3,
        "attempt_delta": 3,
        "run_delta": 1,
        "timed_request_count": 7,
    }


def _event(start: float, end: float, **extra) -> dict:
    payload = {"start": start, "end": end}
    payload.update(extra)
    return payload


# --- wrapper contract -------------------------------------------------------


def test_wrappers_call_original_restore_and_record(monkeypatch):
    clock = FakeClock()

    class FakeSessions:
        def __init__(self):
            self.calls = []

            def sleep(seconds):
                self.calls.append(seconds)
                clock.advance(seconds)

            self.sleep = sleep

    sessions = FakeSessions()
    original_sleep = sessions.sleep
    original_request = object()

    calls = []

    def fake_request(self_client, method, url, *args, **kwargs):
        calls.append((method, url))
        clock.advance(0.01)
        return "response"

    monkeypatch.setattr(breakdown.httpx.Client, "request", fake_request)
    recorder = breakdown.BreakdownRecorder(clock.read)

    with breakdown.breakdown_wrappers(recorder, sessions):
        result = breakdown.httpx.Client.request(None, "PUT", "http://x/agent/runs")
        sleep_result = sessions.sleep(0.15)
        get_result = breakdown.httpx.Client.request(None, "GET", "http://x/agent/runs")

    assert result == "response"
    assert get_result == "response"
    assert sleep_result is None
    assert sessions.calls == [0.15]
    assert calls == [
        ("PUT", "http://x/agent/runs"),
        ("GET", "http://x/agent/runs"),
    ]
    # originals restored after the context exits
    assert breakdown.httpx.Client.request is fake_request
    assert sessions.sleep is original_sleep
    assert len(recorder.put_events) == 1
    assert recorder.put_events[0]["path"] == "/agent/runs"
    assert len(recorder.sleep_events) == 1
    sleep_event = recorder.sleep_events[0]
    assert sleep_event["requested"] == pytest.approx(0.15)
    assert sleep_event["actual"] == pytest.approx(0.15)
    assert original_request is not None


def test_wrappers_restore_even_when_original_raises(monkeypatch):
    clock = FakeClock()

    class FakeSessions:
        def __init__(self):
            self.calls = []

            def sleep(seconds):
                self.calls.append(seconds)
                clock.advance(seconds)
                raise RuntimeError("sleep boom")

            self.sleep = sleep

    sessions = FakeSessions()
    original_sleep = sessions.sleep
    calls = []

    def fake_request(self_client, method, url, *args, **kwargs):
        calls.append(method)
        raise ValueError("request boom")

    monkeypatch.setattr(breakdown.httpx.Client, "request", fake_request)
    recorder = breakdown.BreakdownRecorder(clock.read)

    with pytest.raises(ValueError):
        with breakdown.breakdown_wrappers(recorder, sessions):
            breakdown.httpx.Client.request(None, "PUT", "http://x/agent/runs")

    assert breakdown.httpx.Client.request is fake_request
    assert sessions.sleep is original_sleep
    assert len(recorder.put_events) == 1
    assert recorder.put_events[0]["path"] == "/agent/runs"

    with pytest.raises(RuntimeError):
        with breakdown.breakdown_wrappers(recorder, sessions):
            sessions.sleep(0.15)

    assert breakdown.httpx.Client.request is fake_request
    assert sessions.sleep is original_sleep
    assert sessions.calls == [0.15]
    assert len(recorder.sleep_events) == 1
    assert recorder.sleep_events[0]["requested"] == pytest.approx(0.15)


def test_sleep_wrapper_does_not_skip_the_wait():
    clock = FakeClock()
    recorded = []

    def real_like_sleep(seconds):
        recorded.append(seconds)
        clock.advance(seconds)

    recorder = breakdown.BreakdownRecorder(clock.read)
    wrapped = recorder.wrap_sleep(real_like_sleep)
    wrapped(0.15)
    assert recorded == [0.15]
    assert clock.now == pytest.approx(100.15)
    assert recorder.sleep_events[0]["actual"] == pytest.approx(0.15)


# --- analyze_breakdown ------------------------------------------------------


def test_analyze_breakdown_nests_windows_and_adds_back():
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [_event(10.1, 10.4, path="/agent/runs")]
    recorder.sleep_events = [
        {"requested": 0.15, "start": 10.2, "end": 10.35, "actual": 0.15}
    ]
    result = breakdown.analyze_breakdown(recorder, "failure", 500.0)
    assert result["put_roundtrip_ms"] == pytest.approx(300.0)
    assert result["retry_sleep_actual_ms"] == pytest.approx(150.0)
    assert result["retry_sleep_requested_ms"] == pytest.approx(150.0)
    assert result["residual_click_ms"] == pytest.approx(200.0)
    assert result["residual_put_ms"] == pytest.approx(150.0)
    assert result["put_count_ok"] is True
    assert result["retry_sleep_count_ok"] is True
    assert result["interval_containment_ok"] is True
    assert result["retry_sleep_requested_ok"] is True
    assert result["retry_sleep_actual_ok"] is True
    assert result["add_back_ok"] is True
    assert result["breakdown_ok"] is True
    assert result["breakdown_reasons"] == []
    assert result["residual_click_ms"] + result["put_roundtrip_ms"] == pytest.approx(
        result["put_roundtrip_ms"] + result["residual_click_ms"]
    )


def test_analyze_breakdown_normal_requires_zero_sleeps():
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [_event(10.1, 10.4, path="/agent/runs")]
    result = breakdown.analyze_breakdown(recorder, "normal", 500.0)
    assert result["retry_sleep_count"] == 0
    assert result["retry_sleep_count_ok"] is True
    assert result["breakdown_ok"] is True
    assert result["retry_sleep_actual_ms"] == 0.0
    assert result["retry_sleep_requested_ms"] == 0.0


def test_analyze_breakdown_flags_bad_sleep_count_and_containment():
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [_event(10.1, 10.4, path="/agent/runs")]
    result = breakdown.analyze_breakdown(recorder, "failure", 500.0)
    assert result["retry_sleep_count_ok"] is False
    assert "retry_sleep_count_mismatch" in result["breakdown_reasons"]
    assert result["breakdown_ok"] is False

    # sleep outside the PUT interval
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [_event(10.1, 10.2, path="/agent/runs")]
    recorder.sleep_events = [
        {"requested": 0.15, "start": 10.25, "end": 10.4, "actual": 0.15}
    ]
    result = breakdown.analyze_breakdown(recorder, "failure", 500.0)
    assert result["interval_containment_ok"] is False
    assert "interval_containment_mismatch" in result["breakdown_reasons"]

    # PUT outside the click window
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.1]
    recorder.put_events = [_event(10.1, 10.4, path="/agent/runs")]
    recorder.sleep_events = [
        {"requested": 0.15, "start": 10.2, "end": 10.35, "actual": 0.15}
    ]
    result = breakdown.analyze_breakdown(recorder, "failure", 500.0)
    assert result["interval_containment_ok"] is False


def test_analyze_breakdown_flags_wrong_request_and_short_sleep():
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [_event(10.1, 10.4, path="/agent/runs")]
    recorder.sleep_events = [
        {"requested": 0.2, "start": 10.2, "end": 10.35, "actual": 0.001}
    ]
    result = breakdown.analyze_breakdown(recorder, "failure", 500.0)
    assert result["retry_sleep_requested_ok"] is False
    assert result["retry_sleep_actual_ok"] is False
    assert "retry_sleep_requested_mismatch" in result["breakdown_reasons"]
    assert "retry_sleep_actual_too_short" in result["breakdown_reasons"]
    assert result["breakdown_ok"] is False


def test_analyze_breakdown_flags_non_unique_put():
    recorder = breakdown.BreakdownRecorder()
    recorder.outer_reads = [10.0, 10.5]
    recorder.put_events = [
        _event(10.1, 10.2, path="/agent/runs"),
        _event(10.2, 10.3, path="/agent/runs"),
    ]
    result = breakdown.analyze_breakdown(recorder, "normal", 500.0)
    assert result["put_count_ok"] is False
    assert result["put_roundtrip_ms"] is None
    assert result["add_back_ok"] is False
    assert "put_count_mismatch" in result["breakdown_reasons"]


def test_merge_breakdown_preserves_failure_denominator_and_reasons():
    base_record = _summary_record(valid=True, breakdown_ok=True)
    base_record["measurement_ok"] = True
    base_record["business_contract_ok"] = True
    base_record["measurement_error"] = None
    base_record["business_error"] = None
    base_record["exclusion_reason"] = None
    base_record["valid"] = True
    analysis = {
        "put_roundtrip_ms": 0.4,
        "retry_sleep_actual_ms": 0.0,
        "retry_sleep_requested_ms": 0.0,
        "residual_click_ms": 0.6,
        "residual_put_ms": 0.4,
        "put_count_in_window": 1,
        "retry_sleep_count": 0,
        "put_count_ok": False,
        "retry_sleep_count_ok": True,
        "interval_containment_ok": True,
        "retry_sleep_requested_ok": True,
        "retry_sleep_actual_ok": True,
        "add_back_ok": True,
        "breakdown_ok": False,
        "breakdown_reasons": ["put_count_mismatch"],
    }
    merged = breakdown.merge_breakdown(base_record, analysis)
    assert merged["valid"] is False
    assert merged["measurement_ok"] is False
    assert merged["business_contract_ok"] is True
    assert "put_count_mismatch" in merged["measurement_error"]
    assert merged["exclusion_reason"] == "put_count_mismatch"


# --- summarize_group --------------------------------------------------------


def test_summary_keeps_failures_in_denominator_and_quantiles_valid_only():
    records = [
        _summary_record(duration_ms=10.0, put_roundtrip_ms=4.0,
                        residual_click_ms=6.0, residual_put_ms=4.0),
        _summary_record(duration_ms=20.0, put_roundtrip_ms=8.0,
                        residual_click_ms=12.0, residual_put_ms=8.0),
        _summary_record(duration_ms=30.0, put_roundtrip_ms=12.0,
                        residual_click_ms=18.0, residual_put_ms=12.0),
        _summary_record(valid=False, duration_ms=None, put_roundtrip_ms=None,
                        retry_sleep_actual_ms=None, retry_sleep_requested_ms=None,
                        residual_click_ms=None, residual_put_ms=None,
                        put_count_in_window=None, retry_sleep_count=None,
                        reason="setup_exception:RuntimeError",
                        measurement_ok=False, business_contract_ok=False,
                        breakdown_ok=False),
    ]
    summary = breakdown.summarize_group(records, "normal")
    assert summary["attempts"] == 4
    assert summary["total"] == 4
    assert summary["valid"] == 3
    assert summary["n"] == 3
    assert summary["excluded"] == 1
    assert summary["failure_rate"] == pytest.approx(0.25)
    assert summary["exclusion_reasons"] == {"setup_exception:RuntimeError": 1}
    assert summary["measurement_failed"] == 1
    assert summary["business_contract_failed"] == 1
    assert summary["components_ms"]["click_to_rerun"]["n"] == 3
    assert summary["components_ms"]["click_to_rerun"]["p50"] == pytest.approx(20.0)
    assert summary["components_ms"]["click_to_rerun"]["p95"] == pytest.approx(30.0)
    assert summary["components_ms"]["put_roundtrip"]["p50"] == pytest.approx(8.0)
    assert summary["components_ms"]["residual_click"]["p50"] == pytest.approx(12.0)
    # Each component is summarized from its own values (median + nearest-rank P95),
    # never derived by adding or subtracting another component's quantiles.
    assert summary["components_ms"]["click_to_rerun"]["p50"] == statistics.median(
        [10.0, 20.0, 30.0]
    )
    assert summary["components_ms"]["put_roundtrip"]["p50"] == statistics.median(
        [4.0, 8.0, 12.0]
    )
    assert summary["components_ms"]["residual_click"]["p50"] == statistics.median(
        [6.0, 12.0, 18.0]
    )
    assert summary["components_ms"]["click_to_rerun"]["p95"] == 30.0
    assert summary["components_ms"]["put_roundtrip"]["p95"] == 12.0
    assert summary["components_ms"]["residual_click"]["p95"] == 18.0


def test_summary_empty_group_has_null_quantiles():
    summary = breakdown.summarize_group([], "failure")
    assert summary["attempts"] == 0
    assert summary["valid"] == 0
    assert summary["failure_rate"] == 0.0
    for component in summary["components_ms"].values():
        assert component == {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    assert summary["add_back"]["samples_checked"] == 0
    assert summary["add_back"]["all_add_back_ok"] is None


def test_summary_reports_sleep_and_put_counts():
    records = [
        _summary_record(group="failure", retry_sleep_count=1, put_count_in_window=1,
                        retry_sleep_actual_ms=0.15, retry_sleep_requested_ms=0.15,
                        duration_ms=1.0, put_roundtrip_ms=0.4, residual_click_ms=0.6,
                        residual_put_ms=0.25),
    ]
    summary = breakdown.summarize_group(records, "failure")
    assert summary["retry_sleep_count"] == {"min": 1, "max": 1, "total": 1}
    assert summary["put_count"] == {"min": 1, "max": 1, "total": 1}


# --- real measurement (small) ----------------------------------------------


def test_real_measurement_records_nested_breakdown():
    records, warmup, metadata = breakdown.run_measurement(samples=1, warmup=0)
    assert warmup == {"normal": [], "failure": []}
    assert metadata == {}
    for group, expected_sleeps, expected_status in (
        ("normal", 0, "completed"),
        ("failure", 1, "partial_missing_inventory"),
    ):
        record = records[group][0]
        assert record["valid"] is True, record["exclusion_reason"]
        assert record["measurement_ok"] is True
        assert record["business_contract_ok"] is True
        assert record["business_status"] == expected_status
        assert record["put_count_in_window"] == 1
        assert record["put_count_ok"] is True
        assert record["retry_sleep_count"] == expected_sleeps
        assert record["retry_sleep_count_ok"] is True
        assert record["interval_containment_ok"] is True
        assert record["retry_sleep_requested_ok"] is True
        assert record["retry_sleep_actual_ok"] is True
        assert record["add_back_ok"] is True
        assert record["breakdown_ok"] is True
        assert record["retry_sleep_requested_ms"] == pytest.approx(
            breakdown.RETRY_DELAY * 1000.0
        ) if expected_sleeps else record["retry_sleep_requested_ms"] == 0.0
        if expected_sleeps:
            assert record["retry_sleep_actual_ms"] >= (
                breakdown.RETRY_DELAY * 1000.0
                - breakdown.RETRY_SLEEP_ACTUAL_TOLERANCE_S * 1000.0
            )
        assert record["residual_click_ms"] + record["put_roundtrip_ms"] == pytest.approx(
            record["duration_ms"], abs=1e-5
        )
        assert record["residual_put_ms"] + record["retry_sleep_actual_ms"] == pytest.approx(
            record["put_roundtrip_ms"], abs=1e-5
        )


# --- archived full measurement ---------------------------------------------


def test_archived_full_measurement_matches_metrics_and_recomputes_quantiles():
    archive = _archive_dir()
    config = json.loads((archive / "config.json").read_text(encoding="utf-8"))
    metrics = json.loads((archive / "metrics.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(archive / "samples.jsonl")
    warmups = _read_jsonl(archive / "warmup.jsonl")
    report = (archive / "report.md").read_text(encoding="utf-8")

    assert config["protocol_version"] == breakdown.PROTOCOL_VERSION
    assert config["branch"] == breakdown.BRANCH
    assert config["base_short_sha"] == breakdown.BASE_SHORT_SHA
    assert config["new_measurement_only"] is True
    assert config["ea071_values_reused"] is False
    assert metrics["new_measurement_only"] is True
    assert metrics["ea071_values_reused"] is False
    assert config["measurement"]["samples_per_group"] == 30
    assert config["measurement"]["warmup_per_group"] == 3
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert config["measurement"]["quantiles_are_independent"] is True
    assert config["measurement"]["no_quantile_arithmetic"] is True
    assert config["measurement"]["expected_retry_sleeps"] == {"normal": 0, "failure": 1}
    assert config["measurement"]["retry_delay_seconds"] == pytest.approx(0.15)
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
    assert "## 正式实测（分项各自汇总）" in report
    assert "## 分项校验与可加回" in report
    assert "## 预热" in report
    assert "不读取、不拼接 EA-071 的旧值" in report

    for group in breakdown.GROUPS:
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
        assert summary["measurement_failed"] == 0
        assert summary["business_contract_failed"] == 0

        # Recompute median and nearest-rank P95 for every component independently.
        for name, field in breakdown.COMPONENT_FIELDS:
            values = [row[field] for row in valid if row[field] is not None]
            assert len(values) == 30
            expected_p50 = round(statistics.median(values), 2)
            ordered = sorted(values)
            expected_p95 = round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2)
            component = summary["components_ms"][name]
            assert component["n"] == 30
            assert component["p50"] == expected_p50, (group, name)
            assert component["p95"] == expected_p95, (group, name)
            assert component["min"] == round(min(values), 2)
            assert component["max"] == round(max(values), 2)

        assert summary["retry_sleep_count"] == {
            "min": breakdown.EXPECTED_RETRY_SLEEPS[group],
            "max": breakdown.EXPECTED_RETRY_SLEEPS[group],
            "total": 30 * breakdown.EXPECTED_RETRY_SLEEPS[group],
        }
        assert summary["put_count"] == {"min": 1, "max": 1, "total": 30}
        for check in breakdown.BREAKDOWN_CHECKS:
            assert summary["checks"][check] == 30, (group, check)
        for check in (
            "submit_increment_ok", "same_thread_new_run_ok", "second_task_ok",
            "sales_480_evidence_ok", "policy_evidence_ok", "inventory_result_ok",
            "no_stale_inventory_ok", "no_inventory_reuse_ok", "call_increment_ok",
            "attempt_tools_ok", "reuse_absent_ok", "ui_sales_ok", "ui_policy_ok",
            "ui_old_sales_absent", "ui_status_ok", "ui_inventory_ok",
            "ui_sections_ok",
        ):
            assert summary["checks"][check] == 30, (group, check)
        assert summary["add_back"]["samples_checked"] == 30
        assert summary["add_back"]["all_add_back_ok"] is True
        assert summary["add_back"]["max_click_error_ms"] <= breakdown.ADD_BACK_TOLERANCE_MS
        assert summary["add_back"]["max_put_error_ms"] <= breakdown.ADD_BACK_TOLERANCE_MS

        # Per-sample add-back and sleep invariants.
        for row in valid:
            assert row["breakdown_ok"] is True
            assert row["put_count_ok"] is True
            assert row["retry_sleep_count_ok"] is True
            assert row["interval_containment_ok"] is True
            assert row["add_back_ok"] is True
            assert row["residual_click_ms"] + row["put_roundtrip_ms"] == pytest.approx(
                row["duration_ms"], abs=breakdown.ADD_BACK_TOLERANCE_MS
            )
            assert row["residual_put_ms"] + row["retry_sleep_actual_ms"] == pytest.approx(
                row["put_roundtrip_ms"], abs=breakdown.ADD_BACK_TOLERANCE_MS
            )
            assert row["retry_sleep_count"] == breakdown.EXPECTED_RETRY_SLEEPS[group]
            if group == "failure":
                assert row["retry_sleep_requested_ms"] == pytest.approx(
                    breakdown.RETRY_DELAY * 1000.0
                )
            else:
                assert row["retry_sleep_requested_ms"] == 0.0
                assert row["retry_sleep_actual_ms"] == 0.0

        warmup_group = [row for row in warmups if row["group"] == group]
        assert len(warmup_group) == 3
        assert all(row["valid"] for row in warmup_group)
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
        assert breakdown.base.ANALYST_TOKEN not in content
        assert "Bearer" not in content
        assert "ev-sales-" not in content
        assert "ev-stock-" not in content
        assert "ev-policy-" not in content
        assert path.stat().st_size < 1_000_000


# --- archive guard and run ids ---------------------------------------------


def test_new_run_id_and_default_allocation_are_unique(tmp_path, monkeypatch):
    fixed = datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)
    first_id = breakdown.new_run_id(now=fixed, token="1a2b3c4d")
    second_id = breakdown.new_run_id(now=fixed, token="1a2b3c4e")
    assert first_id != second_id
    assert first_id.startswith(breakdown.RUN_ID_PREFIX)
    assert breakdown.PROTOCOL_VERSION != first_id
    assert all(len(part) < 16 for part in first_id.split("-"))

    archive_root = tmp_path / "archive-root"
    monkeypatch.setattr(breakdown, "ARCHIVE_ROOT", archive_root)
    first_run, first_path = breakdown.allocate_default_output(
        now=fixed, token="1a2b3c4d"
    )
    second_run, second_path = breakdown.allocate_default_output(
        now=fixed, token="1a2b3c4e"
    )
    assert first_run == first_path.name
    assert second_run == second_path.name
    assert first_path != second_path
    assert first_path.parent == archive_root.resolve()
    assert "ea-072" in first_run
    with pytest.raises(breakdown.ArchiveConflictError):
        breakdown.allocate_default_output(now=fixed, token="1a2b3c4d")


def test_output_guard_rejects_legacy_archives_including_ea071(tmp_path):
    for name in breakdown.LEGACY_OUTPUT_NAMES:
        legacy = breakdown.ARCHIVE_ROOT / name
        with pytest.raises(breakdown.ArchiveConflictError):
            breakdown.validate_output_dir(legacy)
        with pytest.raises(breakdown.ArchiveConflictError):
            breakdown.validate_output_dir(legacy / "nested")
    assert "ea-071-overview-submit-timing-20261229-035312-7d148db1" in breakdown.LEGACY_OUTPUT_NAMES

    populated = tmp_path / "populated"
    populated.mkdir()
    (populated / "file.txt").write_text("x", encoding="utf-8")
    with pytest.raises(breakdown.ArchiveConflictError):
        breakdown.validate_output_dir(populated)
