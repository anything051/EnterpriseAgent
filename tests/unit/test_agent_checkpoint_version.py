"""EA-028: reject unsupported checkpoint versions before resuming a run."""

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import (
    SQLEvidence, SalesData, TaskInput, sales_summary,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest

OWNER = "owner-a"
ROLE = "analyst"
TOOL = "sales_summary"
CALL_ID = "job-call-s"
EVIDENCE_ID = "job-sale-a"
START = 1700000000.0


@pytest.fixture
def runtime():
    pytest.importorskip("langgraph.graph")
    from langgraph.checkpoint.memory import InMemorySaver
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun, SessionService
    from enterprise_rag.apps.enterprise_agent.agents.state_store import (
        STATE_VERSION, SessionConflict,
    )

    return SimpleNamespace(
        sessions=sessions, workflow=workflow, CoordinatedRun=CoordinatedRun,
        SessionService=SessionService, STATE_VERSION=STATE_VERSION,
        SessionConflict=SessionConflict, InMemorySaver=InMemorySaver,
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


class StoreFault(RuntimeError):
    pass


class RecordingStore:
    def __init__(self, saver, state_version):
        self.saver = saver
        self.state_version = state_version
        self.conn = object()
        self.runs = {}
        self.attempt_rows = []
        self.save_calls = 0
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
            raise StoreFault("synthetic finish fault")
        for row in self.attempt_rows:
            if row["execution_key"] == key and row["attempt"] == entry.attempt:
                assert row["audit"] is None
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing")

    def save_report(self, conn, thread, run, report):
        self.save_calls += 1
        row = self.runs[(thread, run)]
        assert row["report"] is None
        row["report"] = report.model_dump(mode="json")


class MemoryRecorder:
    """Recording memory double: counts session writes without persistence."""

    def __init__(self):
        self.store = self
        self.writes = []
        self.record_calls = 0
        self.has_calls = 0

    def has_episodic(self, owner, thread, run):
        self.has_calls += 1
        return any(entry[:3] == (owner, thread, run) for entry in self.writes)

    def context(self, owner, query, *, thread_id=None, limit=8, working=None):
        return SimpleNamespace(items=[])

    def record_session(self, owner, thread, run, messages, **kwargs):
        self.record_calls += 1
        self.writes.append((owner, thread, run, messages))
        return SimpleNamespace(episodic=None, semantic=[], superseded=[])


class PlannerDouble:
    def __init__(self, task):
        self.task = task
        self.calls = 0

    def __call__(self, messages, tools):
        self.calls += 1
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

    def execute(self, params):
        self.calls.append(type(params).__name__)
        assert isinstance(params, sales_summary)
        data = SalesData(order_count=2, units=7, revenue_cents=12345)
        return SQLEvidence(
            evidence_id=EVIDENCE_ID, parameters=params, data=data, content_hash=content_digest(data),
        )


def _config(thread, run):
    return {"configurable": {"thread_id": f"{thread}:{run}"}, "recursion_limit": 30}


def _snapshot(runtime, store, planner, tools, thread, run):
    started = store.runs[(thread, run)]["started_at"].timestamp()
    coordinated = runtime.CoordinatedRun(
        store, store.conn, thread, run, ROLE, started, planner, tools, True,
    )
    return coordinated.graph.get_state(_config(thread, run))


def _start_faulted(runtime, store, planner, tools, task, *, memory_service=None):
    service = runtime.SessionService(
        store, planner, tools, retry=True, memory_service=memory_service,
    )
    thread, run = uuid4(), uuid4()
    store.fault_on_finish = True
    with pytest.raises(StoreFault):
        service.start(OWNER, ROLE, thread, run, task)
    assert store.faults == 1
    assert store.runs[(thread, run)]["report"] is None
    return service, thread, run


def _set_checkpoint_version(saver, config, value, expected):
    thread_id = config["configurable"]["thread_id"]
    namespace = config["configurable"].get("checkpoint_ns", "")
    checkpoint_id = max(saver.storage[thread_id][namespace])
    stored, _, _ = saver.storage[thread_id][namespace][checkpoint_id]
    checkpoint = saver.serde.loads_typed(stored)
    slot = (thread_id, namespace, "version", checkpoint["channel_versions"]["version"])
    current = saver.serde.loads_typed(saver.blobs[slot])
    assert current == expected
    saver.blobs[slot] = saver.serde.dumps_typed(value)


def _assert_no_progress(runtime, store, planner, tools, memory, thread, run, expected):
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert len(store.attempt_rows) == 1
    assert store.attempt_rows[0]["audit"] is None
    assert store.attempt_rows[0]["evidence"] is None
    assert store.save_calls == 0
    assert store.runs[(thread, run)]["report"] is None
    assert store.runs[(thread, run)]["model_calls"] == 1
    assert memory.record_calls == 0
    assert memory.has_calls == 0
    assert memory.writes == []
    after = _snapshot(runtime, store, planner, tools, thread, run)
    assert after.next == expected.next
    assert after.values == expected.values


def test_row_version_mismatch_blocks_resume_without_side_effects(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点版本核查")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    memory = MemoryRecorder()
    service, thread, run = _start_faulted(
        runtime, store, planner, tools, task, memory_service=memory,
    )
    before = _snapshot(runtime, store, planner, tools, thread, run)
    assert before.next == ("execute",)
    assert before.values["version"] == runtime.STATE_VERSION

    store.runs[(thread, run)]["state_version"] = runtime.STATE_VERSION + 1

    with pytest.raises(runtime.SessionConflict) as caught:
        service.resume(OWNER, ROLE, thread, run)
    assert str(caught.value) == "This run uses an unsupported checkpoint version."
    _assert_no_progress(runtime, store, planner, tools, memory, thread, run, before)


def test_checkpoint_version_mismatch_blocks_resume_without_side_effects(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点版本核查")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    memory = MemoryRecorder()
    service, thread, run = _start_faulted(
        runtime, store, planner, tools, task, memory_service=memory,
    )
    before = _snapshot(runtime, store, planner, tools, thread, run)
    assert before.next == ("execute",)
    assert before.values["version"] == runtime.STATE_VERSION
    assert store.runs[(thread, run)]["state_version"] == runtime.STATE_VERSION

    _set_checkpoint_version(
        store.saver, _config(thread, run), runtime.STATE_VERSION + 1, runtime.STATE_VERSION,
    )
    corrupted = _snapshot(runtime, store, planner, tools, thread, run)
    assert corrupted.next == ("execute",)
    assert corrupted.values["version"] == runtime.STATE_VERSION + 1

    with pytest.raises(runtime.SessionConflict) as caught:
        service.resume(OWNER, ROLE, thread, run)
    assert str(caught.value) == "This run uses an unsupported checkpoint version."
    _assert_no_progress(runtime, store, planner, tools, memory, thread, run, corrupted)


def test_same_version_control_resumes_unfinished_checkpoint(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点版本核查")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    service, thread, run = _start_faulted(runtime, store, planner, tools, task)
    before = _snapshot(runtime, store, planner, tools, thread, run)
    assert before.next == ("execute",)
    assert before.values["version"] == runtime.STATE_VERSION
    assert store.runs[(thread, run)]["state_version"] == runtime.STATE_VERSION

    result = service.resume(OWNER, ROLE, thread, run)

    assert result.run_id == run
    assert result.report.status == "completed"
    assert result.report.stop_reason == "done"
    assert result.report.missing_tools == []
    assert planner.calls == 1
    assert tools.calls == [TOOL, TOOL]
    assert [entry.code for entry in result.report.audit] == ["interrupted", "ok"]
    assert store.save_calls == 1
    assert store.runs[(thread, run)]["report"] == result.report.model_dump(mode="json")
    after = _snapshot(runtime, store, planner, tools, thread, run)
    assert after.next == ()
    assert after.values["pending"] == []
    assert after.values["report"] is not None


def test_completed_report_is_returned_without_checkpoint_version_validation(runtime, clock):
    task = TaskInput(kind="sales", question="合成销售检查点版本核查")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    memory = MemoryRecorder()
    service = runtime.SessionService(store, planner, tools, retry=True, memory_service=memory)
    thread, run = uuid4(), uuid4()

    started = service.start(OWNER, ROLE, thread, run, task)
    assert started.report.status == "completed"
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert memory.record_calls == 1
    assert store.save_calls == 1
    snapshot = _snapshot(runtime, store, planner, tools, thread, run)
    assert snapshot.next == ()

    _set_checkpoint_version(
        store.saver, _config(thread, run), runtime.STATE_VERSION + 1, runtime.STATE_VERSION,
    )
    store.runs[(thread, run)]["state_version"] = runtime.STATE_VERSION + 1
    mutated = _snapshot(runtime, store, planner, tools, thread, run)
    assert mutated.values["version"] == runtime.STATE_VERSION + 1

    result = service.resume(OWNER, ROLE, thread, run)

    assert result.report == started.report
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert store.save_calls == 1
    assert len(store.attempt_rows) == 1
    assert memory.record_calls == 1
    assert memory.has_calls == 2
    assert store.runs[(thread, run)]["report"] == started.report.model_dump(mode="json")
    after = _snapshot(runtime, store, planner, tools, thread, run)
    assert after.next == mutated.next
    assert after.values == mutated.values
