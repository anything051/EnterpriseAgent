"""Offline checks for EA-042 same-run E2 staged timing and archived samples."""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import re
import shlex
import sys
import threading
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "e2_timing.py"
ARCHIVE = ROOT / "docs/evaluation_runs/enterprise/ea-042-e2-timing-20261227"
LEGACY_RUN_ID = "ea-042-e2-timing-20261227"
HANDOFF = ROOT / "docs/handoff/042-e2-timing.md"
NEW_HANDOFF = ROOT / "docs/handoff/EA-057-timing-archive.md"
FOLLOWUP_HANDOFF = ROOT / "docs/handoff/EA-057F-timing-archive.md"


def load_timing():
    spec = importlib.util.spec_from_file_location("e2_timing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["e2_timing"] = module
    spec.loader.exec_module(module)
    return module


timing = load_timing()


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def read(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def wall(self) -> datetime:
        return datetime.fromtimestamp(self.now, tz=timezone.utc)


@pytest.fixture
def virtual_clock(monkeypatch):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow

    clock = FakeClock()
    monkeypatch.setattr(sessions, "time", clock.read)
    monkeypatch.setattr(sessions, "perf_counter", clock.read)
    monkeypatch.setattr(workflow, "perf_counter", clock.read)
    return clock


def _expected_evidence(group: str):
    if group == "permanent":
        return [
            SimpleNamespace(evidence_id="ev-sales-a", source_type="sql"),
            SimpleNamespace(evidence_id="ev-policy-a", source_type="document"),
        ]
    return [
        SimpleNamespace(evidence_id="ev-sales-a", source_type="sql"),
        SimpleNamespace(evidence_id="ev-stock-a", source_type="api"),
        SimpleNamespace(evidence_id="ev-policy-a", source_type="document"),
    ]


def _expected_sections(group: str):
    sales = SimpleNamespace(title="销售汇总", text=timing.SALES_TEXT, evidence_id="ev-sales-a")
    stock = SimpleNamespace(title="库存快照", text=timing.STOCK_TEXT, evidence_id="ev-stock-a")
    policy = SimpleNamespace(title="仓库制度原文", text=timing.POLICY_TEXT, evidence_id="ev-policy-a")
    return [sales, policy] if group == "permanent" else [sales, stock, policy]


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _normal_timing_observation(
    *,
    group: str = "normal",
    report_elapsed_ms: float = 16.0,
    total_ms: float = 16.0,
    started: float | None = 0.0,
    ended: float | None = 0.016,
    run_started: float | None = 0.0,
    report_at: float | None = 0.016,
) -> timing.Observation:
    spans = [
        timing.Span("plan", 0.000, 0.010),
        timing.Span("planner", 0.000, 0.010),
        timing.Span("execute", 0.010, 0.016),
        timing.Span("tool", 0.010, 0.016),
        timing.Span("report", 0.016, 0.016),
    ]
    report = SimpleNamespace(
        status="completed",
        stop_reason="done",
        sections=_expected_sections("normal"),
        evidence=_expected_evidence("normal"),
        missing_tools=[],
        audit=[],
        retries=0,
        reused_results=0,
        model_calls=2,
        elapsed_ms=report_elapsed_ms,
    )
    return timing.Observation(
        group=group,
        total_ms=total_ms,
        spans=spans,
        sleep_requests=[],
        started=started,
        ended=ended,
        report=report,
        tool_calls=3,
        tool_calls_total=3,
        planner_calls=2,
        setup_tool_calls=[],
        setup_planner_calls=0,
        run_started=run_started,
        report_at=report_at,
    )


def _boundary_observation(
    *,
    group: str = "normal",
    run_started: float,
    started: float,
    ended: float,
    report_at: float,
    total_ms: float | None = None,
    report_elapsed_ms: float | None = None,
) -> timing.Observation:
    spec = timing.GROUP_SPECS[group]
    if total_ms is None:
        total_ms = (ended - started) * 1000.0
    if report_elapsed_ms is None:
        report_elapsed_ms = (report_at - run_started) * 1000.0
    midpoint = started + (ended - started) / 2.0
    spans = [
        timing.Span("plan", started, midpoint),
        timing.Span("planner", started, midpoint),
        timing.Span("execute", midpoint, ended),
        timing.Span("tool", midpoint, ended),
        timing.Span("report", ended, ended),
    ]
    report = SimpleNamespace(
        status=spec["expected_status"],
        stop_reason=spec["expected_stop_reason"],
        sections=_expected_sections(group),
        evidence=_expected_evidence(group),
        missing_tools=list(spec["expected_missing"]),
        audit=[],
        retries=spec["expected_retries"],
        reused_results=spec["expected_reused"],
        model_calls=spec["expected_model_calls"],
        elapsed_ms=report_elapsed_ms,
    )
    return timing.Observation(
        group=group,
        total_ms=total_ms,
        spans=spans,
        sleep_requests=[],
        started=started,
        ended=ended,
        report=report,
        tool_calls=spec["expected_tool_calls"],
        tool_calls_total=spec["expected_tool_calls_total"],
        planner_calls=spec["expected_planner_calls"],
        setup_tool_calls=[],
        setup_planner_calls=0,
        run_started=run_started,
        report_at=report_at,
    )


def test_quantile_boundaries_follow_e2_reliability_definition():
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
    assert timing.summarize_values([]) == {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    assert timing.summarize_values([1.0, 2.0, 3.0]) == {
        "n": 3, "p50": 2.0, "p95": 3.0, "min": 1.0, "max": 3.0,
    }


def test_interval_union_handles_overlap_and_nesting_without_double_counting():
    spans = [
        timing.Span("plan", 0.000, 0.010),
        timing.Span("planner", 0.001, 0.004),
        timing.Span("plan", 0.002, 0.006),
        timing.Span("execute", 0.010, 0.020),
        timing.Span("tool", 0.011, 0.013),
        timing.Span("retry_wait", 0.014, 0.018),
        timing.Span("report", 0.020, 0.021),
        timing.Span("report", 0.021, 0.021),
    ]
    result = timing.attribute(
        spans,
        total_ms=25.0,
        required=("plan", "execute", "report", "planner", "tool", "retry_wait"),
    )

    assert result.stage_ms["plan"] == pytest.approx(10.0)
    assert result.stage_ms["planner"] == pytest.approx(3.0)
    assert result.plan_other_ms == pytest.approx(7.0)
    assert result.stage_ms["execute"] == pytest.approx(10.0)
    assert result.tool_ms == pytest.approx(2.0)
    assert result.retry_wait_ms == pytest.approx(4.0)
    assert result.execute_other_ms == pytest.approx(4.0)
    assert result.stage_ms["report"] == pytest.approx(1.0)
    assert result.known_union_ms == pytest.approx(21.0)
    assert result.remainder_ms == pytest.approx(4.0)
    assert result.nested_overlap_ms == pytest.approx(9.0)
    assert result.reconciliation_error_ms == pytest.approx(0.0)
    assert result.reconciled is True
    assert result.missing_stages == ()


@pytest.mark.parametrize(
    "spans,total",
    [
        ([timing.Span("plan", 2.0, 1.0)], 5.0),
        ([timing.Span("plan", 0.0, math.nan)], 5.0),
        ([timing.Span("plan", 0.0, math.inf)], 5.0),
        ([timing.Span("unknown", 0.0, 1.0)], 5.0),
        ([timing.Span("plan", 0.0, 10.0)], 5.0),
        ([timing.Span("plan", 0.0, 1.0), timing.Span("planner", 2.0, 3.0)], 5.0),
    ],
)
def test_timing_anomalies_are_rejected(spans, total):
    with pytest.raises(timing.TimingAnomaly):
        timing.attribute(spans, total, required=("plan", "execute", "report"))


def test_span_outside_run_boundary_is_rejected():
    spans = [timing.Span("plan", -0.002, 0.001)]
    with pytest.raises(timing.TimingAnomaly):
        timing.attribute(spans, 5.0, required=("plan",), started=0.0, ended=0.005)


def test_missing_required_stage_is_none_and_not_fabricated():
    spans = [timing.Span("plan", 0.0, 0.010), timing.Span("execute", 0.010, 0.020)]
    result = timing.attribute(
        spans,
        total_ms=25.0,
        required=("plan", "execute", "report"),
        optional_zero=("retry_wait",),
    )

    assert result.stage_ms["report"] is None
    assert result.missing_stages == ("report",)
    assert result.stage_ms["retry_wait"] == 0.0
    assert result.known_union_ms == pytest.approx(20.0)
    assert result.remainder_ms == pytest.approx(5.0)


def test_missing_stage_excludes_sample_without_fabricating_zero():
    report = SimpleNamespace(
        status="completed",
        stop_reason="done",
        sections=_expected_sections("normal"),
        evidence=_expected_evidence("normal"),
        missing_tools=[],
        audit=[],
        retries=0,
        reused_results=0,
        model_calls=2,
        elapsed_ms=5.0,
    )
    observation = timing.Observation(
        group="normal",
        total_ms=5.0,
        spans=[timing.Span("plan", 0.0, 0.001), timing.Span("execute", 0.001, 0.002)],
        sleep_requests=[],
        started=0.0,
        ended=0.005,
        report=report,
        tool_calls=3,
        tool_calls_total=3,
        planner_calls=2,
        setup_tool_calls=[],
        setup_planner_calls=0,
    )

    record = timing.evaluate_observation(1, observation)

    assert record["valid"] is False
    assert "missing_stage:report" in record["exclusion_reason"]
    assert record["report_ms"] is None


def test_duplicate_success_and_fabricated_missing_evidence_are_flagged():
    normal_sections = _expected_sections("normal")
    normal_evidence = _expected_evidence("normal")
    normal_audit = [
        SimpleNamespace(tool="sales_summary", status="ok", attempt=1, reused=False),
        SimpleNamespace(tool="sales_summary", status="ok", attempt=1, reused=False),
        SimpleNamespace(tool="inventory_status", status="ok", attempt=1, reused=False),
        SimpleNamespace(tool="warehouse_policy", status="ok", attempt=1, reused=False),
    ]
    duplicate_report = SimpleNamespace(
        status="completed",
        stop_reason="done",
        sections=normal_sections,
        evidence=normal_evidence,
        missing_tools=[],
        audit=normal_audit,
        retries=0,
        reused_results=0,
        model_calls=2,
        elapsed_ms=16.0,
    )
    spans = [
        timing.Span("plan", 0.000, 0.010),
        timing.Span("planner", 0.000, 0.010),
        timing.Span("execute", 0.010, 0.016),
        timing.Span("tool", 0.010, 0.016),
        timing.Span("report", 0.016, 0.016),
    ]
    duplicate = timing.Observation(
        group="normal",
        total_ms=16.0,
        spans=spans,
        sleep_requests=[],
        started=0.0,
        ended=0.016,
        report=duplicate_report,
        tool_calls=3,
        tool_calls_total=3,
        planner_calls=2,
        setup_tool_calls=[],
        setup_planner_calls=0,
    )

    record = timing.evaluate_observation(1, duplicate)

    assert record["valid"] is False
    assert record["duplicate_success_calls"] == 1
    assert "duplicate_success" in record["exclusion_reason"]

    fabricated_report = SimpleNamespace(
        status="partial",
        stop_reason="missing_evidence",
        sections=_expected_sections("normal"),
        evidence=_expected_evidence("normal"),
        missing_tools=["inventory_status"],
        audit=[
            SimpleNamespace(tool="sales_summary", status="ok", attempt=1, reused=False),
            SimpleNamespace(tool="inventory_status", status="ok", attempt=1, reused=False),
            SimpleNamespace(tool="warehouse_policy", status="ok", attempt=1, reused=False),
        ],
        retries=0,
        reused_results=0,
        model_calls=2,
        elapsed_ms=16.0,
    )
    fabricated = timing.Observation(
        group="permanent",
        total_ms=16.0,
        spans=spans,
        sleep_requests=[],
        started=0.0,
        ended=0.016,
        report=fabricated_report,
        tool_calls=3,
        tool_calls_total=3,
        planner_calls=2,
        setup_tool_calls=[],
        setup_planner_calls=0,
    )

    fabricated_record = timing.evaluate_observation(1, fabricated)

    assert fabricated_record["valid"] is False
    assert fabricated_record["evidence_consistent"] is False
    assert "evidence_consistency" in fabricated_record["exclusion_reason"]


def test_virtual_clock_validates_wrapper_algorithm_not_performance(monkeypatch, virtual_clock):
    original_planner_call = timing.SyntheticPlanner.__call__
    original_tool_execute = timing.SyntheticTools.execute

    def planner_call(self, messages, tools):
        virtual_clock.advance(0.005)
        return original_planner_call(self, messages, tools)

    def tool_execute(self, params):
        virtual_clock.advance(0.002)
        return original_tool_execute(self, params)

    monkeypatch.setattr(timing.SyntheticPlanner, "__call__", planner_call)
    monkeypatch.setattr(timing.SyntheticTools, "execute", tool_execute)

    normal = timing.run_observation(
        "normal",
        clock=virtual_clock.read,
        sleep_fn=virtual_clock.sleep,
        wall_clock=virtual_clock.wall,
    )
    normal_record = timing.evaluate_observation(1, normal)
    assert normal_record["valid"] is True, normal_record["exclusion_reason"]
    assert normal_record["total_ms"] == pytest.approx(16.0, abs=0.01)
    assert normal_record["plan_ms"] == pytest.approx(10.0, abs=0.01)
    assert normal_record["planner_ms"] == pytest.approx(10.0, abs=0.01)
    assert normal_record["plan_other_ms"] == pytest.approx(0.0, abs=0.01)
    assert normal_record["execute_ms"] == pytest.approx(6.0, abs=0.01)
    assert normal_record["tool_ms"] == pytest.approx(6.0, abs=0.01)
    assert normal_record["retry_wait_ms"] == pytest.approx(0.0, abs=0.01)
    assert normal_record["report_ms"] == pytest.approx(0.0, abs=0.01)
    assert normal_record["remainder_ms"] == pytest.approx(0.0, abs=0.01)

    transient = timing.run_observation(
        "transient",
        clock=virtual_clock.read,
        sleep_fn=virtual_clock.sleep,
        wall_clock=virtual_clock.wall,
    )
    transient_record = timing.evaluate_observation(1, transient)
    assert transient_record["valid"] is True, transient_record["exclusion_reason"]
    assert transient_record["total_ms"] == pytest.approx(168.0, abs=0.01)
    assert transient_record["execute_ms"] == pytest.approx(158.0, abs=0.01)
    assert transient_record["tool_ms"] == pytest.approx(8.0, abs=0.01)
    assert transient_record["retry_wait_ms"] == pytest.approx(150.0, abs=0.01)
    assert transient_record["sleep_requested_ms"] == pytest.approx(150.0, abs=0.01)
    assert transient_record["retries"] == 1
    assert transient_record["reused_results"] == 0

    permanent = timing.run_observation(
        "permanent",
        clock=virtual_clock.read,
        sleep_fn=virtual_clock.sleep,
        wall_clock=virtual_clock.wall,
    )
    permanent_record = timing.evaluate_observation(1, permanent)
    assert permanent_record["valid"] is True, permanent_record["exclusion_reason"]
    assert permanent_record["status"] == "partial"
    assert permanent_record["missing_tools"] == ["inventory_status"]
    assert permanent_record["sections"] == 2
    assert permanent_record["retry_wait_ms"] == pytest.approx(0.0, abs=0.01)


def test_resume_pre_call_gap_over_100ms_reconciles_on_full_run_boundary(
    monkeypatch, virtual_clock,
):
    original_planner_call = timing.SyntheticPlanner.__call__
    original_tool_execute = timing.SyntheticTools.execute
    original_begin = timing.Recorder.begin

    def planner_call(self, messages, tools):
        virtual_clock.advance(0.005)
        return original_planner_call(self, messages, tools)

    def tool_execute(self, params):
        virtual_clock.advance(0.002)
        return original_tool_execute(self, params)

    def begin_after_gap(self):
        virtual_clock.advance(0.150)
        return original_begin(self)

    monkeypatch.setattr(timing.SyntheticPlanner, "__call__", planner_call)
    monkeypatch.setattr(timing.SyntheticTools, "execute", tool_execute)
    monkeypatch.setattr(timing.Recorder, "begin", begin_after_gap)

    observation = timing.run_observation(
        "resume",
        clock=virtual_clock.read,
        sleep_fn=virtual_clock.sleep,
        wall_clock=virtual_clock.wall,
    )
    record = timing.evaluate_observation(1, observation)

    assert record["valid"] is True, record["exclusion_reason"]
    assert record["pre_resume_ms"] == pytest.approx(157.0, abs=0.01)
    assert record["resume_call_ms"] == pytest.approx(9.0, abs=0.01)
    assert record["total_ms"] == pytest.approx(record["resume_call_ms"], abs=0.01)
    assert record["full_run_ms"] == pytest.approx(166.0, abs=0.01)
    assert record["post_report_ms"] == pytest.approx(0.0, abs=0.01)
    assert record["report_window_ms"] == pytest.approx(166.0, abs=0.01)
    assert record["report_elapsed_ms"] == pytest.approx(166.0, abs=0.01)
    assert record["wall_clock_delta_ms"] == pytest.approx(0.0, abs=0.01)
    assert record["wall_clock_reconciled"] is True


def test_same_boundary_wall_clock_tolerance_is_still_100ms():
    assert timing.WALL_CLOCK_TOLERANCE_MS == 100.0

    at_boundary = timing.evaluate_observation(
        1, _normal_timing_observation(report_elapsed_ms=116.0),
    )
    assert at_boundary["valid"] is True, at_boundary["exclusion_reason"]
    assert at_boundary["report_window_ms"] == pytest.approx(16.0, abs=0.001)
    assert at_boundary["wall_clock_delta_ms"] == pytest.approx(100.0, abs=0.001)

    over_boundary = timing.evaluate_observation(
        1, _normal_timing_observation(report_elapsed_ms=116.1),
    )
    assert over_boundary["valid"] is False
    assert over_boundary["wall_clock_delta_ms"] == pytest.approx(100.1, abs=0.001)
    assert "wall_clock_delta_exceeded" in over_boundary["exclusion_reason"]


@pytest.mark.parametrize(
    "changes, expected_reason",
    [
        ({"run_started": None}, "missing timing: run_started"),
        ({"report_at": None}, "missing timing: report_at"),
        ({"report_at": 0.017}, "report follows the call end"),
        ({"report_elapsed_ms": math.nan}, "report elapsed_ms must be finite"),
        ({"total_ms": 17.1}, "total_ms disagrees with recorder boundaries"),
        (
            {"group": "resume", "run_started": 0.002, "started": 0.0},
            "resume call precedes the original run start",
        ),
    ],
)
def test_missing_or_anomalous_wall_clock_timing_is_rejected(changes, expected_reason):
    observation = _normal_timing_observation(**changes)

    record = timing.evaluate_observation(1, observation)

    assert record["valid"] is False
    assert expected_reason in record["exclusion_reason"]
    assert record["wall_clock_reconciled"] is False
    assert record["wall_clock_delta_ms"] is None


@pytest.mark.parametrize(
    "group,run_started,started,ended,report_at",
    [
        ("resume", 0.0, 0.0, 0.0, 0.0),
        ("resume", 0.0, 0.0, 0.009, 0.009),
        ("resume", 0.0, 0.009, 0.009, 0.009),
        ("resume", 0.0, 0.005, 0.010, 0.010),
        ("normal", 0.0, 0.0, 0.0, 0.0),
        ("normal", 0.0, 0.0, 0.016, 0.016),
        ("normal", 0.005, 0.0, 0.016, 0.005),
        ("transient", 0.0, 0.0, 0.016, 0.016),
        ("permanent", 0.0, 0.0, 0.016, 0.016),
    ],
)
def test_wall_clock_accepts_legal_event_order_equality_boundaries(
    group, run_started, started, ended, report_at,
):
    observation = _boundary_observation(
        group=group,
        run_started=run_started,
        started=started,
        ended=ended,
        report_at=report_at,
    )

    result = timing.reconcile_wall_clock(observation)

    assert result.reconciled is True
    assert result.report_window_ms == pytest.approx((report_at - run_started) * 1000.0)
    assert result.post_report_ms == pytest.approx((ended - report_at) * 1000.0)


@pytest.mark.parametrize(
    "group,run_started,started,ended,report_at,expected_reason",
    [
        (
            "resume", 0.0, 0.157, 0.166, 0.156,
            "report precedes the resume call",
        ),
        (
            "resume", 0.002, 0.0, 0.016, 0.016,
            "resume call precedes the original run start",
        ),
        (
            "normal", 0.0, 0.010, 0.026, 0.026,
            "original run start precedes the call start",
        ),
        (
            "transient", 0.0, 0.010, 0.026, 0.026,
            "original run start precedes the call start",
        ),
        (
            "permanent", 0.0, 0.010, 0.026, 0.026,
            "original run start precedes the call start",
        ),
        (
            "normal", 0.010, 0.0, 0.016, 0.005,
            "report precedes the original run start",
        ),
    ],
)
def test_wall_clock_rejects_reverse_event_order(
    group, run_started, started, ended, report_at, expected_reason,
):
    observation = _boundary_observation(
        group=group,
        run_started=run_started,
        started=started,
        ended=ended,
        report_at=report_at,
    )

    with pytest.raises(timing.TimingAnomaly, match=re.escape(expected_reason)):
        timing.reconcile_wall_clock(observation)


def test_static_reverse_counterexample_is_rejected_despite_small_delta():
    observation = _boundary_observation(
        group="resume",
        run_started=0.0,
        started=0.157,
        ended=0.166,
        report_at=0.156,
        total_ms=9.0,
        report_elapsed_ms=166.0,
    )
    raw_delta_ms = observation.report.elapsed_ms - (
        observation.report_at - observation.run_started
    ) * 1000.0
    assert raw_delta_ms == pytest.approx(10.0)
    assert abs(raw_delta_ms) <= timing.WALL_CLOCK_TOLERANCE_MS

    with pytest.raises(timing.TimingAnomaly, match="report precedes the resume call"):
        timing.reconcile_wall_clock(observation)


def test_reverse_event_order_is_excluded_and_summary_keeps_failure_denominator():
    cases = (
        (
            "normal",
            dict(run_started=0.0, started=0.0, ended=0.016, report_at=0.016),
            dict(run_started=0.0, started=0.010, ended=0.026, report_at=0.026),
            "wall_clock_anomaly:original run start precedes the call start",
        ),
        (
            "resume",
            dict(run_started=0.0, started=0.0, ended=0.016, report_at=0.016),
            dict(
                run_started=0.0, started=0.157, ended=0.166, report_at=0.156,
                total_ms=9.0, report_elapsed_ms=166.0,
            ),
            "wall_clock_anomaly:report precedes the resume call",
        ),
    )
    for group, valid_kwargs, reverse_kwargs, expected_reason in cases:
        valid_record = timing.evaluate_observation(
            1, _boundary_observation(group=group, **valid_kwargs),
        )
        reverse_record = timing.evaluate_observation(
            2, _boundary_observation(group=group, **reverse_kwargs),
        )

        assert valid_record["valid"] is True, valid_record["exclusion_reason"]
        assert reverse_record["valid"] is False
        assert expected_reason in reverse_record["exclusion_reason"]
        assert reverse_record["wall_clock_reconciled"] is False
        assert reverse_record["wall_clock_delta_ms"] is None

        summary = timing.summarize_group([valid_record, reverse_record], group)
        assert summary["attempted"] == 2
        assert summary["n"] == 1
        assert summary["excluded"] == 1
        assert summary["measurement_failure_rate"] == 0.5
        assert summary["quality"] == {"passed": 1, "total": 1}


def test_real_monotonic_path_covers_groups_and_reconciles():
    pytest.importorskip("langgraph.graph")
    for group in timing.GROUPS:
        observation = timing.run_observation(group)
        record = timing.evaluate_observation(1, observation)
        assert record["valid"] is True, (group, record["exclusion_reason"])
        assert record["total_ms"] > 0
        assert record["reconciliation_error_ms"] == pytest.approx(0.0, abs=0.01)
        assert record["known_union_ms"] + record["remainder_ms"] == pytest.approx(
            record["total_ms"], abs=0.01,
        )
        assert record["reconciled"] is True
        assert record["evidence_consistent"] is True
        assert record["duplicate_success_calls"] == 0
        assert record["full_run_ms"] is not None and record["full_run_ms"] > 0
        assert record["report_window_ms"] == pytest.approx(
            record["full_run_ms"] - record["post_report_ms"], abs=0.01,
        )
        assert record["wall_clock_reconciled"] is True

    transient = timing.evaluate_observation(1, timing.run_observation("transient"))
    assert transient["retries"] == 1
    assert transient["reused_results"] == 0
    assert transient["retry_wait_ms"] > 0
    assert transient["sleep_requested_ms"] == pytest.approx(150.0, abs=0.01)
    assert transient["tool_calls"] == 4

    permanent = timing.evaluate_observation(1, timing.run_observation("permanent"))
    assert permanent["status"] == "partial"
    assert permanent["missing_tools"] == ["inventory_status"]
    assert permanent["sections"] == 2
    assert permanent["retries"] == 0

    resume = timing.evaluate_observation(1, timing.run_observation("resume"))
    assert resume["status"] == "completed"
    assert resume["reused_results"] == 1
    assert resume["retries"] == 0
    assert resume["tool_calls"] == 2
    assert resume["tool_calls_total"] == 3
    assert resume["planner_calls"] == 1
    assert resume["sections"] == 3
    assert resume["pre_resume_ms"] is not None and resume["pre_resume_ms"] > 0
    assert resume["resume_call_ms"] == pytest.approx(resume["total_ms"], abs=0.01)
    assert resume["full_run_ms"] == pytest.approx(
        resume["pre_resume_ms"] + resume["resume_call_ms"], abs=0.01,
    )


def test_archived_measurement_has_thirty_valid_samples_and_consistent_metrics():
    config = json.loads((ARCHIVE / "config.json").read_text(encoding="utf-8"))
    samples = _read_jsonl(ARCHIVE / "samples.jsonl")
    warmup = _read_jsonl(ARCHIVE / "warmup.jsonl")
    metrics = json.loads((ARCHIVE / "metrics.json").read_text(encoding="utf-8"))

    assert config["run_id"] == LEGACY_RUN_ID
    assert config["run_id"] != timing.PROTOCOL_VERSION
    assert config["measurement"]["samples_per_group"] >= 30
    assert config["measurement"]["warmup_per_group"] >= 1
    assert config["measurement"]["warmup_included_in_stats"] is False
    assert len(warmup) == len(timing.GROUPS) * config["measurement"]["warmup_per_group"]
    assert all(record.get("warmup") is not None for record in warmup)
    assert len(samples) == sum(len([r for r in samples if r["group"] == g]) for g in timing.GROUPS)
    assert metrics["warmup"]["included_in_stats"] is False
    assert metrics["warmup"]["total"] == len(warmup)
    assert metrics["failures"] == [
        {"group": record["group"], "sample": record["sample"], "reason": record["exclusion_reason"]}
        for group in timing.GROUPS for record in samples
        if record["group"] == group and not record["valid"]
    ]

    for group in timing.GROUPS:
        group_samples = [record for record in samples if record["group"] == group]
        valid = [record for record in group_samples if record["valid"]]
        assert len(valid) >= 30, group
        assert all(record["quality_ok"] for record in valid)
        assert all(record["evidence_consistent"] for record in valid)
        assert all(record["duplicate_success_calls"] == 0 for record in valid)
        assert all(abs(record["reconciliation_error_ms"]) <= config["measurement"]["tolerance_ms"]
                   for record in valid)
        assert timing.summarize_group(group_samples, group) == metrics["groups"][group]
        for key in ("total_ms", "plan_ms", "tool_ms", "report_ms", "remainder_ms"):
            assert metrics["groups"][group]["timings"][key]["n"] == len(valid)
            assert metrics["groups"][group]["timings"][key]["p50"] is not None
            assert metrics["groups"][group]["timings"][key]["p95"] is not None

    assert metrics["groups"]["normal"]["retries"]["total"] == 0
    assert metrics["groups"]["transient"]["retries"]["total"] == 30
    assert metrics["groups"]["transient"]["retry_rate"] == 1.0
    assert metrics["groups"]["permanent"]["status_counts"] == {"partial": 30}
    assert metrics["groups"]["resume"]["reused_results"]["total"] == 30
    assert metrics["groups"]["resume"]["reused_results"]["samples_with_reuse"] == 30

    for path in ARCHIVE.iterdir():
        if path.is_file():
            assert path.stat().st_size < 1_000_000, path


def test_archived_report_documents_scope_algorithm_and_034_separation():
    text = (ARCHIVE / "report.md").read_text(encoding="utf-8")

    assert "statistics.median" in text
    assert "ceil(0.95 * n)" in text
    assert "EA-034" in text
    assert "不可直接比较" in text
    assert "transient" in text and "resume" in text
    assert "remainder" in text
    assert "单调时钟" in text
    assert "未覆盖" in text


def _synthetic_record(group: str, index: int) -> dict:
    record = {
        "group": group,
        "sample": index,
        "valid": True,
        "exclusion_reason": None,
        "status": "completed",
        "retries": 0,
        "reused_results": 0,
        "quality_ok": True,
        "duplicate_success_calls": 0,
        "evidence_consistent": True,
        "missing_tools": [],
        "total_ms": 1.0,
        "plan_ms": 0.1,
        "planner_ms": 0.1,
        "plan_other_ms": 0.0,
        "execute_ms": 0.2,
        "tool_ms": 0.2,
        "retry_wait_ms": 0.0,
        "execute_other_ms": 0.0,
        "report_ms": 0.1,
        "known_union_ms": 0.4,
        "remainder_ms": 0.6,
        "nested_overlap_ms": 0.0,
        "reconciliation_error_ms": 0.0,
        "report_elapsed_ms": 1.0,
        "wall_clock_delta_ms": 0.0,
        "sleep_requested_ms": None,
        "full_run_ms": 1.0,
        "resume_call_ms": None,
        "pre_resume_ms": None,
        "post_report_ms": None,
        "report_window_ms": 1.0,
    }
    if group == "transient":
        record["retries"] = 1
        record["retry_wait_ms"] = 150.0
        record["sleep_requested_ms"] = 150.0
    if group == "permanent":
        record["status"] = "partial"
        record["missing_tools"] = ["inventory_status"]
    if group == "resume":
        record["reused_results"] = 1
        record["resume_call_ms"] = 1.0
        record["pre_resume_ms"] = 0.5
        record["post_report_ms"] = 0.5
        record["full_run_ms"] = 1.5
    return record


def _fake_measure_group(
    group: str,
    *,
    samples: int = timing.DEFAULT_SAMPLES,
    warmup: int = timing.DEFAULT_WARMUP,
    max_attempts: int | None = None,
):
    records = [_synthetic_record(group, index) for index in range(1, samples + 1)]
    warmups = []
    for index in range(1, warmup + 1):
        item = _synthetic_record(group, index)
        item["warmup"] = index
        warmups.append(item)
    return records, warmups


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def test_new_run_id_and_default_allocation_are_unique_and_protocol_is_fixed(tmp_path, monkeypatch):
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

    fresh = archive_root / "ea-057f-e2-timing-20261228-100000-1a2b3c4d"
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
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)

    populated = tmp_path / "existing-run"
    populated.mkdir()
    (populated / "config.json").write_text("original", encoding="utf-8")
    before = _snapshot(populated)
    with pytest.raises(timing.ArchiveConflictError):
        timing.write_outputs(populated, samples=1, warmup=0)
    assert _snapshot(populated) == before

    file_target = tmp_path / "not-a-dir"
    file_target.write_text("keep", encoding="utf-8")
    with pytest.raises(timing.ArchiveConflictError):
        timing.write_outputs(file_target, samples=1, warmup=0)
    assert file_target.read_text(encoding="utf-8") == "keep"

    empty = tmp_path / "empty-run"
    empty.mkdir()
    timing.write_outputs(empty, samples=1, warmup=0)
    assert (empty / "config.json").exists()


def test_default_runs_allocate_distinct_directories_and_run_ids(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)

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


def test_explicit_same_output_path_is_refused_without_touching_files(tmp_path, monkeypatch, capsys):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)
    target = archive_root / "explicit-same-run"

    assert timing.main(["--output", str(target), "--samples", "1", "--warmup", "0"]) == 0
    before = _snapshot(target)
    capsys.readouterr()
    assert timing.main(["--output", str(target), "--samples", "1", "--warmup", "0"]) == 2
    assert _snapshot(target) == before
    assert "refusing to overwrite non-empty output" in capsys.readouterr().err


def test_concurrent_writers_to_same_empty_output_cannot_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)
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
            timing.write_outputs(target, samples=1, warmup=0)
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
    config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    assert config["run_id"].startswith(timing.RUN_ID_PREFIX)
    assert config["run_id"] != timing.PROTOCOL_VERSION


def test_explicit_new_output_writes_consistent_metadata_without_local_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", tmp_path / "archive-root")
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)
    target = tmp_path / "alice-private-run"
    run_id = "ea-057f-e2-timing-20261228-101010-1a2b3c4d"
    metrics = timing.write_outputs(target, samples=2, warmup=1, run_id=run_id)

    config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    report = (target / "report.md").read_text(encoding="utf-8")
    samples = _read_jsonl(target / "samples.jsonl")
    warmup = _read_jsonl(target / "warmup.jsonl")
    expected_command = timing.build_reproduce_command(samples=2, warmup=1)

    assert config["run_id"] == metrics["run_id"] == run_id
    assert config["run_id"] != target.name
    assert config["protocol_version"] == metrics["protocol_version"] == timing.PROTOCOL_VERSION
    assert config["base_short_sha"] == metrics["base_short_sha"] == timing.BASE_SHORT_SHA
    assert config["branch"] == metrics["branch"] == timing.BRANCH
    assert config["output"] == metrics["output"] == "<external>"
    assert config["reproduce_parameters"] == {"samples": 2, "warmup": 1}
    assert config["reproduce_command"] == metrics["reproduce_command"] == expected_command
    assert "--output" not in expected_command
    assert "cmd-placeholder" not in json.dumps(config)
    assert config["legacy_archives_read_only"] == list(timing.LEGACY_OUTPUT_NAMES)
    assert run_id in report
    assert timing.PROTOCOL_VERSION in report
    assert config["base_short_sha"] in report
    assert config["output"] in report
    assert len(samples) == 2 * len(timing.GROUPS)
    assert len(warmup) == len(timing.GROUPS)

    tokens = shlex.split(expected_command)
    cli_args = tokens[tokens.index("--samples"):]
    parsed = timing.parse_args(cli_args)
    assert parsed.samples == 2 and parsed.warmup == 1 and parsed.output is None

    forbidden = (str(tmp_path), str(Path.home()), target.name)
    for path in target.iterdir():
        content = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in content, (path, needle)
        assert path.stat().st_size < 1_000_000


def test_reproduce_command_is_directly_runnable_and_allocates_fresh_archive(tmp_path, monkeypatch):
    archive_root = tmp_path / "docs/evaluation_runs/enterprise"
    monkeypatch.setattr(timing, "ARCHIVE_ROOT", archive_root)
    monkeypatch.setattr(timing, "measure_group", _fake_measure_group)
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
    relative = tmp_path / "docs/evaluation_runs/enterprise/ea-057f-e2-timing-20261228"
    assert timing.display_output_path(relative) == (
        "docs/evaluation_runs/enterprise/ea-057f-e2-timing-20261228"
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
    files = [
        SCRIPT,
        ROOT / "scripts" / "comparison_timing.py",
        Path(__file__),
        ROOT / "tests/unit/test_comparison_timing.py",
        ARCHIVE / "config.json",
        ARCHIVE / "samples.jsonl",
        ARCHIVE / "warmup.jsonl",
        ARCHIVE / "metrics.json",
        ARCHIVE / "report.md",
        HANDOFF,
        NEW_HANDOFF,
        FOLLOWUP_HANDOFF,
    ]
    for path in files:
        assert path.exists(), path
        content = path.read_text(encoding="utf-8")
        for pattern in patterns:
            assert pattern.search(content) is None, (path, pattern.pattern)
