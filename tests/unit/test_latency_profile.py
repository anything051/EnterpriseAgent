"""EA-034: latency profile statistics and remaining wall-budget semantics."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from enterprise_rag.apps.enterprise_agent import evaluate
from enterprise_rag.apps.enterprise_agent.contracts import (
    SQLEvidence,
    SalesData,
    ToolAudit,
    sales_summary,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "docs/evaluation_runs/enterprise"
START = 1_700_000_000.0


def _report(elapsed_ms: float, *, status: str = "completed", stop_reason: str = "done", denied: bool = False) -> dict:
    audit = []
    if denied:
        audit = [ToolAudit(
            call_id="denied", tool="authorize_task", status="rejected",
            code="permission_denied", elapsed_ms=0.0,
        ).model_dump(mode="json")]
    return {
        "task_id": str(uuid4()),
        "status": status,
        "stop_reason": stop_reason,
        "sections": [],
        "evidence": [],
        "missing_tools": [],
        "audit": audit,
        "model_calls": 0,
        "dropped_calls": 0,
        "elapsed_ms": elapsed_ms,
        "input_tokens": None,
        "output_tokens": None,
    }


def _dev_row(group: str, case_id: str, elapsed_ms: float, *, status: str = "completed", denied: bool = False) -> dict:
    stop_reason = "permission_denied" if denied else "done" if status == "completed" else "capability_missing"
    case = {"id": case_id, "role": "viewer" if denied else "analyst", "expected": {}}
    if denied:
        case["denied"] = True
    return {
        "group": group,
        "case": case,
        "http_status": 200,
        "report": _report(elapsed_ms, status="denied" if denied else status, stop_reason=stop_reason, denied=denied),
        "checked_sources": {},
    }


def _rel_row(
    group: str,
    case_id: str,
    response_ms: float,
    *,
    elapsed_ms: float = 10.0,
    status: str = "completed",
    denied: bool = False,
    fault: str | None = None,
    injections: int = 0,
    inventory_attempts: int = 0,
) -> dict:
    case = {"id": case_id, "role": "viewer" if denied else "analyst", "expected": {}}
    if denied:
        case["denied"] = True
    if fault is not None:
        case["fault"] = fault
    report = _report(
        elapsed_ms,
        status="denied" if denied else status,
        stop_reason="permission_denied" if denied else "done" if status == "completed" else "missing_evidence",
        denied=denied,
    )
    if fault == "inventory_timeout_once":
        report["retries"] = 1
    return {
        "group": group,
        "case": case,
        "report": report,
        "http_status": 200,
        "inventory_attempts": inventory_attempts,
        "injections": injections,
        "response_ms": response_ms,
        "checked_sources": {},
    }


def _write_run(directory: Path, config: dict, rows: list[dict]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    (directory / "samples.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    return directory


def _copy_archive(run_id: str, tmp_path: Path) -> Path:
    source = ARCHIVE / run_id
    destination = tmp_path / run_id
    destination.mkdir()
    for name in ("config.json", "samples.jsonl"):
        (destination / name).write_bytes((source / name).read_bytes())
    return destination


def _read_samples(run_id: str) -> list[dict]:
    path = ARCHIVE / run_id / "samples.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_dev_summarize_uses_median_p50_and_nearest_rank_p95(tmp_path):
    config = {
        "run_id": "synthetic-latency-profile",
        "dataset_version": "synthetic",
        "git_sha": "0" * 40,
        "case_ids": ["a", "b", "c", "d", "denied"],
    }
    rows = []
    for group in ("E0", "E1"):
        rows.extend([
            _dev_row(group, "a", 100.0),
            _dev_row(group, "b", 200.0, status="partial"),
            _dev_row(group, "c", 300.0, status="incomplete"),
            _dev_row(group, "d", 400.0),
            _dev_row(group, "denied", 5.0, status="denied", denied=True),
        ])
    metrics = evaluate.summarize(_write_run(tmp_path / "dev", config, rows))

    for group in ("E0", "E1"):
        assert metrics[group]["task_success"]["samples"] == 4
        assert metrics[group]["access_control"]["samples"] == 1
        assert metrics[group]["p50_ms"] == 250.0
        assert metrics[group]["p95_ms"] == 400.0


def test_reliability_summarize_uses_response_ms_and_includes_faults(tmp_path):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent import evaluate_reliability

    config = {
        "run_id": "synthetic-reliability-profile",
        "git_sha": "0" * 40,
        "case_ids": {
            "E1": ["a", "b", "fault", "denied"],
            "E2": ["a", "b", "fault", "denied"],
            "E2-no-retry": ["fault"],
        },
        "budgets": {"model_calls": 3, "tool_calls": 6, "wall_seconds": 90},
    }
    rows = [
        _rel_row("E1", "a", 100.0),
        _rel_row("E1", "b", 300.0, status="partial"),
        _rel_row("E1", "fault", 200.0, fault="inventory_timeout_once", injections=1, inventory_attempts=2),
        _rel_row("E1", "denied", 5.0, status="denied", denied=True),
        _rel_row("E2", "a", 400.0),
        _rel_row("E2", "b", 500.0, status="partial"),
        _rel_row("E2", "fault", 600.0, fault="inventory_timeout_once", injections=1, inventory_attempts=2),
        _rel_row("E2", "denied", 1.0, status="denied", denied=True),
        _rel_row("E2-no-retry", "fault", 700.0, status="partial", fault="inventory_timeout_once",
                 injections=1, inventory_attempts=1),
    ]
    metrics = evaluate_reliability.summarize(_write_run(tmp_path / "reliability", config, rows))

    assert (metrics["E1"]["p50_ms"], metrics["E1"]["p95_ms"]) == (200.0, 300.0)
    assert (metrics["E2"]["p50_ms"], metrics["E2"]["p95_ms"]) == (500.0, 600.0)
    assert (metrics["E2-no-retry"]["p50_ms"], metrics["E2-no-retry"]["p95_ms"]) == (700.0, 700.0)
    assert metrics["E1"]["task_success"]["samples"] == 3
    assert metrics["E1"]["access_control"]["samples"] == 1
    assert "200.0 / 300.0" in (tmp_path / "reliability" / "report.md").read_text(encoding="utf-8")


def test_archived_enterprise_dev_metrics_reproduce(tmp_path):
    expected = json.loads((ARCHIVE / "enterprise-dev-20261120" / "metrics.json").read_text(encoding="utf-8"))
    actual = evaluate.summarize(_copy_archive("enterprise-dev-20261120", tmp_path))
    assert actual == expected


def test_archived_enterprise_reliability_metrics_reproduce(tmp_path):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent import evaluate_reliability

    expected = json.loads(
        (ARCHIVE / "enterprise-reliability-20261120" / "metrics.json").read_text(encoding="utf-8")
    )
    actual = evaluate_reliability.summarize(_copy_archive("enterprise-reliability-20261120", tmp_path))
    assert actual == expected


def test_archived_samples_have_no_duplicate_successful_read_only_calls():
    rows = [*_read_samples("enterprise-dev-20261120"), *_read_samples("enterprise-reliability-20261120")]
    for row in rows:
        successful = [
            entry["tool"]
            for entry in (row.get("report") or {}).get("audit", [])
            if entry.get("status") == "ok"
        ]
        assert len(successful) == len(set(successful)), (row["group"], row["case"]["id"], successful)

    transient = next(
        row for row in rows
        if row["group"] == "E2" and row["case"]["id"] == "inventory-transient"
    )
    inventory = [entry for entry in transient["report"]["audit"] if entry["tool"] == "inventory_status"]
    assert [(entry["attempt"], entry["status"], entry["code"]) for entry in inventory] == [
        (1, "failed", "inventory_timeout"),
        (2, "ok", "ok"),
    ]
    assert sum((row.get("report") or {}).get("retries", 0) for row in rows) == 1
    assert sum((row.get("report") or {}).get("reused_results", 0) for row in rows) == 0


class _FakeClock:
    def __init__(self, now: float = START):
        self.now = now
        self.sleeps: list[float] = []

    def read(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow

    fake = _FakeClock()
    monkeypatch.setattr(sessions, "time", fake.read)
    monkeypatch.setattr(sessions, "perf_counter", fake.read)
    monkeypatch.setattr(sessions, "sleep", fake.sleep)
    monkeypatch.setattr(workflow, "perf_counter", fake.read)
    return SimpleNamespace(clock=fake, sessions=sessions, workflow=workflow)


class _Store:
    def __init__(self, rows: list[dict] | None = None):
        self.rows = list(rows or [])
        self.reserved: list[dict] = []
        self.finished: list[dict] = []

    def attempts(self, conn, thread, run, key):
        return list(self.rows)

    def reserve_attempt(self, conn, thread, run, key, step, call_id, name):
        self.reserved.append({"key": key, "step": step, "call_id": call_id, "tool": name})

    def finish_attempt(self, conn, thread, run, key, record, evidence):
        self.finished.append({"key": key, "record": record, "evidence": evidence})


class _Tools:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[object] = []

    def execute(self, params):
        self.calls.append(params)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _Params:
    def model_dump(self, mode: str = "json") -> dict:
        return {"day": "2026-06-01", "region": "华东"}


def _evidence(evidence_id: str = "ev-1") -> SQLEvidence:
    return SQLEvidence(
        evidence_id=evidence_id,
        parameters=sales_summary(day="2026-06-01", region="华东"),
        data=SalesData(order_count=2, units=12, revenue_cents=145000),
        content_hash="a" * 64,
    )


def _fake_run(clock, store: _Store, tools: _Tools, *, retry: bool = True) -> SimpleNamespace:
    workflow = clock.workflow
    run = SimpleNamespace(
        store=store,
        conn=object(),
        thread=UUID(int=1),
        run=UUID(int=2),
        retry=retry,
        tools=tools,
        started=START,
    )
    run.remaining = lambda: min(
        workflow.WALL_BUDGET_SECONDS,
        run.started + workflow.WALL_BUDGET_SECONDS - clock.clock.read(),
    )

    def bounded(operation, *args):
        started = clock.clock.read() - (workflow.WALL_BUDGET_SECONDS - run.remaining())
        return workflow._within_budget(started, operation, *args)

    run.bounded = bounded
    run.execution_key = lambda tool, args: clock.sessions.CoordinatedRun.execution_key(run, tool, args)
    return run


def test_remaining_wall_budget_uses_synthetic_clock(clock):
    run = object.__new__(clock.sessions.CoordinatedRun)
    run.started = START

    assert run.remaining() == 90.0
    clock.clock.now = START + 30.0
    assert run.remaining() == 60.0
    clock.clock.now = START + 90.0
    assert run.remaining() == 0.0
    clock.clock.now = START + 95.0
    assert run.remaining() == -5.0
    clock.clock.now = START - 10.0
    assert run.remaining() == 90.0


def test_bounded_rejects_operation_after_wall_budget_is_exhausted(clock):
    run = object.__new__(clock.sessions.CoordinatedRun)
    run.started = START
    calls: list[float] = []

    def operation():
        calls.append(clock.clock.read())
        return "ok"

    assert run.bounded(operation) == "ok"
    assert calls == [START]

    clock.clock.now = START + 90.0
    with pytest.raises(ToolFailure) as error:
        run.bounded(operation)
    assert error.value.code == "time_budget"
    assert calls == [START]


def test_journal_reuses_successful_evidence_without_reexecuting_tool(clock):
    evidence = _evidence()
    record = ToolAudit(
        call_id="call-1", tool="sales_summary", status="ok", code="ok",
        elapsed_ms=1.0, execution_key="key", attempt=1,
    )
    store = _Store([{
        "attempt": 1,
        "call_id": "call-1",
        "tool": "sales_summary",
        "audit": record.model_dump(mode="json"),
        "evidence": evidence.model_dump(mode="json"),
    }])
    tools = _Tools([RuntimeError("tool must not execute")])
    run = _fake_run(clock, store, tools)

    attempts, reused = clock.sessions.CoordinatedRun._journaled(
        run, {"audit": []}, {"name": "sales_summary", "id": "call-1"}, _Params(),
    )

    assert reused == evidence.model_dump(mode="json")
    assert attempts[-1].reused is True
    assert tools.calls == []
    assert store.reserved == []


def test_journal_does_not_reuse_failed_attempt_and_retries_once(clock):
    evidence = _evidence("ev-2")
    failed = ToolAudit(
        call_id="call-1", tool="sales_summary", status="failed", code="inventory_timeout",
        elapsed_ms=0.5, execution_key="key", attempt=1,
    )
    store = _Store([{
        "attempt": 1,
        "call_id": "call-1",
        "tool": "sales_summary",
        "audit": failed.model_dump(mode="json"),
        "evidence": None,
    }])
    tools = _Tools([evidence])
    run = _fake_run(clock, store, tools, retry=True)

    attempts, result = clock.sessions.CoordinatedRun._journaled(
        run, {"audit": []}, {"name": "sales_summary", "id": "call-1"}, _Params(),
    )

    assert [(entry.attempt, entry.status) for entry in attempts] == [(1, "failed"), (2, "ok")]
    assert result == evidence.model_dump(mode="json")
    assert len(tools.calls) == 1
    assert clock.clock.sleeps == [clock.sessions.RETRY_DELAY]


def test_journal_retry_sleep_is_capped_by_remaining_budget(clock):
    clock.clock.now = START + 90.0 - 0.05
    store = _Store()
    tools = _Tools([ToolFailure("inventory_timeout"), _evidence("ev-3")])
    run = _fake_run(clock, store, tools, retry=True)

    attempts, result = clock.sessions.CoordinatedRun._journaled(
        run, {"audit": []}, {"name": "sales_summary", "id": "call-1"}, _Params(),
    )

    assert result is None
    assert [entry.code for entry in attempts] == ["inventory_timeout"]
    assert len(tools.calls) == 1
    assert len(clock.clock.sleeps) == 1
    assert clock.clock.sleeps[0] == pytest.approx(0.05)


def test_execution_key_binds_thread_run_snapshot_tool_and_arguments(clock, monkeypatch):
    base = _fake_run(clock, _Store(), _Tools([]))
    args = {"day": "2026-06-01", "region": "华东"}
    key = base.execution_key("sales_summary", args)

    assert base.execution_key("sales_summary", {"region": "华东", "day": "2026-06-01"}) == key
    assert base.execution_key("sales_summary", {"day": "2026-06-02", "region": "华东"}) != key
    assert base.execution_key("inventory_status", args) != key

    other_thread = _fake_run(clock, _Store(), _Tools([]))
    other_thread.thread = UUID(int=3)
    assert other_thread.execution_key("sales_summary", args) != key

    other_run = _fake_run(clock, _Store(), _Tools([]))
    other_run.run = UUID(int=4)
    assert other_run.execution_key("sales_summary", args) != key

    monkeypatch.setattr(clock.sessions, "SNAPSHOT", "snapshot-a")
    snapshot_a = base.execution_key("sales_summary", args)
    monkeypatch.setattr(clock.sessions, "SNAPSHOT", "snapshot-b")
    assert base.execution_key("sales_summary", args) != snapshot_a
