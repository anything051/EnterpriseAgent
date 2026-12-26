"""EA-027: recover the report and memory write gap after the agent graph finishes."""

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import (
    AgentReport, SQLEvidence, SalesData, TaskInput, sales_summary,
)
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.tools import content_digest

OWNER = "owner-a"
ROLE = "analyst"
TOOL = "sales_summary"
CALL_ID = "job-call-s"
EVIDENCE_ID = "job-sale-a"
START = 1700000000.0
QUESTION = "我叫 Alice。请记住：以后回答风格是简洁。"
EXPECTED_FACTS = {
    "identity:name": "Alice",
    "preference:response_style": "以后回答风格是简洁",
}
SECTION_TEXT = "2026-06-01 华东：2 笔订单，共 7 件，销售额 ¥123.45。"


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


class SaveReportFault(RuntimeError):
    pass


class RecordingStore:
    def __init__(self, saver, state_version):
        self.saver = saver
        self.state_version = state_version
        self.conn = object()
        self.runs = {}
        self.attempt_rows = []
        self.save_calls = 0
        self.save_writes = 0
        self.save_fault = None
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
        for row in self.attempt_rows:
            if row["execution_key"] == key and row["attempt"] == entry.attempt:
                assert row["audit"] is None
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing")

    def save_report(self, conn, thread, run, report):
        self.save_calls += 1
        if self.save_fault == "before_write":
            self.save_fault = None
            self.faults += 1
            raise SaveReportFault("synthetic before-write fault")
        row = self.runs[(thread, run)]
        assert row["report"] is None
        row["report"] = report.model_dump(mode="json")
        self.save_writes += 1
        if self.save_fault == "after_write":
            self.save_fault = None
            self.faults += 1
            raise SaveReportFault("synthetic after-write fault")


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


def _start_faulted(runtime, store, planner, tools, task, mode, *, memory_service=None):
    service = runtime.SessionService(
        store, planner, tools, retry=True, memory_service=memory_service,
    )
    thread, run = uuid4(), uuid4()
    store.save_fault = mode
    with pytest.raises(SaveReportFault):
        service.start(OWNER, ROLE, thread, run, task)
    assert store.faults == 1
    assert store.save_fault is None
    return thread, run


def _assert_terminal(runtime, store, planner, tools, thread, run, mode):
    snapshot = _snapshot(runtime, store, planner, tools, thread, run)
    assert snapshot.next == ()
    assert snapshot.values["pending"] == []
    original = AgentReport.model_validate(snapshot.values["report"])
    assert original.status == "completed"
    assert original.stop_reason == "done"
    assert original.missing_tools == []
    assert [step.name for step in original.agent_steps] == ["supervisor", "data_agent", "report_agent"]
    assert [item.evidence_id for item in original.evidence] == [EVIDENCE_ID]
    assert [section.evidence_id for section in original.sections] == [EVIDENCE_ID]
    assert [(entry.attempt, entry.status, entry.code) for entry in original.audit] == [(1, "ok", "ok")]
    assert original.model_calls == 1
    assert original.input_tokens == 7
    assert original.output_tokens == 3
    assert original.retries == 0
    assert original.reused_results == 0

    row = store.runs[(thread, run)]
    if mode == "before_write":
        assert row["report"] is None
        assert store.save_calls == 1
        assert store.save_writes == 0
    else:
        assert row["report"] == snapshot.values["report"]
        assert store.save_calls == 1
        assert store.save_writes == 1

    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert len(store.attempt_rows) == 1
    return snapshot, original


@pytest.mark.parametrize("mode", ["before_write", "after_write"])
def test_resume_fills_report_from_terminal_state_or_reuses_saved_row(runtime, clock, mode):
    task = TaskInput(kind="sales", question="合成销售终态报告恢复")
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    memory = MemoryRecorder()

    thread, run = _start_faulted(runtime, store, planner, tools, task, mode, memory_service=memory)
    snapshot, original = _assert_terminal(runtime, store, planner, tools, thread, run, mode)
    assert memory.record_calls == 0
    assert memory.has_calls == 0
    assert memory.writes == []

    service = runtime.SessionService(
        store, planner, tools, retry=True, memory_service=memory,
    )
    resumed = service.resume(OWNER, ROLE, thread, run)

    assert resumed.run_id == run
    assert resumed.report == original
    assert resumed.report.model_dump(mode="json") == snapshot.values["report"]
    assert memory.record_calls == 1
    assert memory.has_calls == 1
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert store.runs[(thread, run)]["model_calls"] == 1
    assert len(store.attempt_rows) == 1
    assert _snapshot(runtime, store, planner, tools, thread, run).values == snapshot.values

    if mode == "before_write":
        assert store.save_calls == 2
        assert store.save_writes == 1
    else:
        assert store.save_calls == 1
        assert store.save_writes == 1
    assert store.runs[(thread, run)]["report"] == snapshot.values["report"]

    again = service.resume(OWNER, ROLE, thread, run)
    assert again.report == original
    assert memory.record_calls == 1
    assert memory.has_calls == 2
    assert store.save_calls == (2 if mode == "before_write" else 1)
    assert store.save_writes == 1
    assert planner.calls == 1
    assert tools.calls == [TOOL]
    assert _snapshot(runtime, store, planner, tools, thread, run).values == snapshot.values


@pytest.mark.parametrize("mode", ["before_write", "after_write"])
def test_resume_writes_sqlite_memory_once_and_preserves_report(runtime, clock, tmp_path, mode):
    task = TaskInput(kind="sales", question=QUESTION)
    store = RecordingStore(runtime.InMemorySaver(), runtime.STATE_VERSION)
    planner = PlannerDouble(task)
    tools = ReadOnlyToolDouble()
    memory_store = SQLiteMemoryStore(tmp_path / "report-recovery.sqlite3")
    try:
        memory_service = MemoryService(memory_store)
        thread, run = _start_faulted(
            runtime, store, planner, tools, task, mode, memory_service=memory_service,
        )
        snapshot, original = _assert_terminal(runtime, store, planner, tools, thread, run, mode)
        assert memory_store.list_episodic(OWNER) == []
        assert memory_store.list_semantic(OWNER, include_inactive=True) == []

        service = runtime.SessionService(
            store, planner, tools, retry=True, memory_service=memory_service,
        )
        resumed = service.resume(OWNER, ROLE, thread, run)

        assert resumed.run_id == run
        assert resumed.report == original
        assert resumed.report.model_dump(mode="json") == snapshot.values["report"]
        assert [item.evidence_id for item in resumed.report.evidence] == [EVIDENCE_ID]
        assert [section.title for section in resumed.report.sections] == ["销售汇总"]
        assert [section.text for section in resumed.report.sections] == [SECTION_TEXT]
        assert [
            (entry.attempt, entry.status, entry.code) for entry in resumed.report.audit
        ] == [(1, "ok", "ok")]
        assert resumed.report.model_calls == 1
        assert resumed.report.retries == 0
        assert resumed.report.reused_results == 0

        episodic = memory_store.list_episodic(OWNER)
        semantic = memory_store.list_semantic(OWNER, include_inactive=True)
        assert len(episodic) == 1
        assert episodic[0].thread_id == str(thread)
        assert episodic[0].run_id == str(run)
        assert episodic[0].content.startswith("2条消息；用户：")
        assert episodic[0].content == f"2条消息；用户：{QUESTION}；助手：{SECTION_TEXT}"
        assert QUESTION in episodic[0].content
        assert "；助手：" in episodic[0].content
        assert SECTION_TEXT in episodic[0].content
        assert "123.45" in episodic[0].content
        assert {item.fact_key: item.content for item in semantic} == EXPECTED_FACTS

        assert planner.calls == 1
        assert tools.calls == [TOOL]
        assert len(store.attempt_rows) == 1
        assert _snapshot(runtime, store, planner, tools, thread, run).values == snapshot.values

        save_calls, save_writes = store.save_calls, store.save_writes
        again = service.resume(OWNER, ROLE, thread, run)
        assert again.report == original
        assert store.save_calls == save_calls
        assert store.save_writes == save_writes
        assert planner.calls == 1
        assert tools.calls == [TOOL]
        assert [item.memory_id for item in memory_store.list_episodic(OWNER)] == [
            item.memory_id for item in episodic
        ]
        assert [item.memory_id for item in memory_store.list_semantic(OWNER, include_inactive=True)] == [
            item.memory_id for item in semantic
        ]
        assert _snapshot(runtime, store, planner, tools, thread, run).values == snapshot.values
    finally:
        memory_store.close()
