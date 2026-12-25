"""EA-026: resume a compiled agent graph from an unfinished checkpoint."""

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import SQLEvidence, SalesData, TaskInput, sales_summary
from enterprise_rag.apps.enterprise_agent.tools import content_digest

OWNER = "owner-a"
ROLE = "analyst"
TOOL = "sales_summary"
CALL_ID = "job-call-s"
EVIDENCE_ID = "job-sale-a"
START = 1700000000.0
WALL_BUDGET = 90.0


@pytest.fixture
def runtime():
    pytest.importorskip("langgraph.graph")
    from langgraph.checkpoint.memory import InMemorySaver
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun, SessionService
    from enterprise_rag.apps.enterprise_agent.agents.state_store import STATE_VERSION

    return SimpleNamespace(
        sessions=sessions, workflow=workflow, CoordinatedRun=CoordinatedRun,
        SessionService=SessionService, STATE_VERSION=STATE_VERSION, InMemorySaver=InMemorySaver,
    )


class FakeClock:
    def __init__(self, now=START):
        self.now = now

    def read(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def clock(monkeypatch, runtime):
    fake = FakeClock()
    monkeypatch.setattr(runtime.sessions, "time", fake.read)
    monkeypatch.setattr(runtime.sessions, "perf_counter", fake.read)
    monkeypatch.setattr(runtime.sessions, "sleep", fake.sleep)
    monkeypatch.setattr(runtime.workflow, "perf_counter", fake.read)
    return fake


class StoreUnavailable(Exception):
    pass


class RecordingStore:
    def __init__(self, saver, state_version):
        self.saver = saver
        self.state_version = state_version
        self.conn = object()
        self.runs = {}
        self.attempt_rows = []
        self.fault_on_finish = False
        self.faults = 0

    def checkpointer(self, conn):
        return self.saver

    @contextmanager
    def lock_run(self, owner, role, thread):
        yield self.conn

    def prepare(self, conn, thread, run, task, retry=True):
        key = (thread, run)
        if key not in self.runs:
            assert task is not None
            self.runs[key] = {
                "run_id": run,
                "task": task.model_dump(mode="json"),
                "started_at": datetime.fromtimestamp(START, tz=timezone.utc),
                "report": None,
                "state_version": self.state_version,
                "retry_enabled": retry,
                "model_calls": 0,
            }
        return dict(self.runs[key])

    def memory(self, conn, thread):
        return []

    def reserve_model(self, conn, thread, run, limit):
        row = self.runs[(thread, run)]
        if row["model_calls"] >= limit:
            return False
        row["model_calls"] += 1
        return True

    def model_count(self, conn, thread, run):
        return self.runs[(thread, run)]["model_calls"]

    def attempts(self, conn, thread, run, key):
        return [dict(row) for row in self.attempt_rows if row["execution_key"] == key]

    def reserve_attempt(self, conn, thread, run, key, attempt, call_id, tool):
        self.attempt_rows.append({
            "execution_key": key, "attempt": attempt, "call_id": call_id, "tool": tool,
            "audit": None, "evidence": None,
        })

    def finish_attempt(self, conn, thread, run, key, entry, evidence):
        if self.fault_on_finish:
            self.fault_on_finish = False
            self.faults += 1
            raise StoreUnavailable("synthetic finish fault")
        for row in self.attempt_rows:
            if row["execution_key"] == key and row["attempt"] == entry.attempt:
                assert row["audit"] is None
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing")

    def save_report(self, conn, thread, run, report):
        row = self.runs[(thread, run)]
        assert row["report"] is None
        row["report"] = report.model_dump(mode="json")


class PlannerDouble:
    def __init__(self, task):
        self.task = task
        self.calls = 0
        self.seen = []

    def __call__(self, messages, tools):
        self.calls += 1
        self.seen.append([tool.__name__ for tool in tools])
        return AIMessage(
            content="",
            tool_calls=[{
                "id": CALL_ID, "name": TOOL,
                "args": {"day": self.task.day, "region": self.task.region},
            }],
            usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
        )


class ReadOnlyToolDouble:
    def __init__(self):
        self.calls = []
        self.params = []

    def execute(self, params):
        self.calls.append(type(params).__name__)
        self.params.append(params.model_dump(mode="json"))
        assert isinstance(params, sales_summary)
        data = SalesData(order_count=2, units=7, revenue_cents=12345)
        return SQLEvidence(
            evidence_id=EVIDENCE_ID, parameters=params, data=data, content_hash=content_digest(data),
        )


def _config(thread, run):
    return {"configurable": {"thread_id": f"{thread}:{run}"}, "recursion_limit": 30}


def _start_faulted(runtime, store, planner, tools, task, *, retry):
    service = runtime.SessionService(store, planner, tools, retry=retry)
    thread, run = uuid4(), uuid4()
    store.fault_on_finish = True
    with pytest.raises(StoreUnavailable):
        service.start(OWNER, ROLE, thread, run, task)
    assert store.faults == 1
    assert store.runs[(thread, run)]["report"] is None
    return service, thread, run


def _assert_unfinished(runtime, store, planner, tools, thread, run, task, *, retry):
    started = store.runs[(thread, run)]["started_at"].timestamp()
    coordinated = runtime.CoordinatedRun(
        store, store.conn, thread, run, ROLE, started, planner, tools, retry,
    )
    snapshot = coordinated.graph.get_state(_config(thread, run))

    assert snapshot.next == ("execute",)
    assert snapshot.values["version"] == runtime.STATE_VERSION
    assert snapshot.values["pending"] == [{
        "id": CALL_ID, "name": TOOL,
        "args": {"day": task.day, "region": task.region}, "invalid": None,
    }]
    assert snapshot.values["audit"] == []
    assert snapshot.values["evidence"] == {}
    assert snapshot.values["report"] is None
    assert snapshot.values["specialist"] == "data_agent"
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert len(store.attempt_rows) == 1
    row = store.attempt_rows[0]
    assert row["attempt"] == 1
    assert row["call_id"] == CALL_ID
    assert row["tool"] == TOOL
    assert row["audit"] is None
    assert row["evidence"] is None
    assert row["execution_key"] == coordinated.execution_key(
        TOOL, {"day": task.day, "region": task.region},
    )
    return coordinated


def _assert_finished(runtime, store, planner, tools, thread, run, *, retry):
    started = store.runs[(thread, run)]["started_at"].timestamp()
    coordinated = runtime.CoordinatedRun(
        store, store.conn, thread, run, ROLE, started, planner, tools, retry,
    )
    snapshot = coordinated.graph.get_state(_config(thread, run))
    assert snapshot.next == ()
    assert snapshot.values["pending"] == []
    assert snapshot.values["report"] is not None
    return snapshot


def test_resume_retries_read_only_tool_after_unfinished_checkpoint(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点续跑")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    service, thread, run = _start_faulted(runtime, store, planner, tools, task, retry=True)
    _assert_unfinished(runtime, store, planner, tools, thread, run, task, retry=True)

    result = service.resume(OWNER, ROLE, thread, run)
    report = result.report

    assert planner.calls == 1
    assert tools.calls == [TOOL, TOOL]
    assert [step.name for step in report.agent_steps] == ["supervisor", "data_agent", "report_agent"]
    assert report.status == "completed"
    assert report.stop_reason == "done"
    assert report.missing_tools == []
    assert report.model_calls == 1
    assert report.input_tokens == 7
    assert report.output_tokens == 3
    assert report.retries == 1
    assert report.reused_results == 0
    assert [
        (entry.attempt, entry.status, entry.code, entry.reused) for entry in report.audit
    ] == [
        (1, "failed", "interrupted", False),
        (2, "ok", "ok", False),
    ]
    assert [item.evidence_id for item in report.evidence] == [EVIDENCE_ID]
    assert [section.evidence_id for section in report.sections] == [EVIDENCE_ID]
    assert report.elapsed_ms == pytest.approx(150.0, abs=1.0)
    assert [
        (row["attempt"], row["audit"]["code"], row["evidence"] is not None)
        for row in store.attempt_rows
    ] == [
        (1, "interrupted", False),
        (2, "ok", True),
    ]
    _assert_finished(runtime, store, planner, tools, thread, run, retry=True)


def test_resume_with_retry_disabled_reports_missing_evidence(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点续跑")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    service, thread, run = _start_faulted(runtime, store, planner, tools, task, retry=False)
    _assert_unfinished(runtime, store, planner, tools, thread, run, task, retry=False)

    result = service.resume(OWNER, ROLE, thread, run)
    report = result.report

    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert report.status == "incomplete"
    assert report.stop_reason == "missing_evidence"
    assert report.missing_tools == [TOOL]
    assert report.evidence == []
    assert report.sections == []
    assert report.retries == 0
    assert report.reused_results == 0
    assert [
        (entry.attempt, entry.status, entry.code) for entry in report.audit
    ] == [
        (1, "failed", "interrupted"),
    ]
    assert len(store.attempt_rows) == 1
    assert store.attempt_rows[0]["audit"]["code"] == "interrupted"
    assert store.attempt_rows[0]["evidence"] is None
    _assert_finished(runtime, store, planner, tools, thread, run, retry=False)


def test_resume_after_time_budget_exhausted_reports_incomplete(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点续跑")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    service, thread, run = _start_faulted(runtime, store, planner, tools, task, retry=True)
    coordinated = _assert_unfinished(runtime, store, planner, tools, thread, run, task, retry=True)

    clock.now = START + WALL_BUDGET + 5.0
    assert coordinated.started == START
    assert coordinated.remaining() <= 0

    result = service.resume(OWNER, ROLE, thread, run)
    report = result.report

    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert report.status == "incomplete"
    assert report.stop_reason == "time_budget"
    assert report.missing_tools == [TOOL]
    assert report.evidence == []
    assert report.sections == []
    assert report.retries == 0
    assert [
        (entry.attempt, entry.status, entry.code) for entry in report.audit
    ] == [
        (1, "failed", "interrupted"),
    ]
    assert report.elapsed_ms == pytest.approx(95000.0, abs=1.0)
    assert len(store.attempt_rows) == 1
    _assert_finished(runtime, store, planner, tools, thread, run, retry=True)
