"""EA-024: recovery of reserved-but-unfinished tool attempts."""

from time import time
from uuid import uuid4

import pytest

from enterprise_rag.apps.enterprise_agent.contracts import SQLEvidence, SalesData, TaskInput
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest

TOOL = "sales_summary"
CALL_ID = "job-call-a"
OTHER_CALL_ID = "job-call-b"
EVIDENCE_ID = "job-sale-a"


@pytest.fixture
def runtime():
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents import workflow
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun

    return workflow, CoordinatedRun


def _params(workflow):
    task = TaskInput(kind="sales", question="合成销售中断恢复任务")
    return workflow.authorized_arguments(
        "analyst",
        (TOOL,),
        task,
        TOOL,
        {"day": task.day, "region": task.region},
    )


def _evidence(params) -> SQLEvidence:
    data = SalesData(order_count=2, units=7, revenue_cents=12345)
    return SQLEvidence(
        evidence_id=EVIDENCE_ID,
        parameters=params,
        data=data,
        content_hash=content_digest(data),
    )


def _reserved(attempt: int, call_id: str = CALL_ID) -> dict:
    return {
        "attempt": attempt,
        "call_id": call_id,
        "tool": TOOL,
        "audit": None,
        "evidence": None,
    }


class RecordingStore:
    def __init__(self):
        self.rows: dict[str, list[dict]] = {}
        self.events = []

    def attempts(self, _conn, _thread, _run, key):
        return [dict(row) for row in self.rows.get(key, [])]

    def reserve_attempt(self, _conn, _thread, _run, key, attempt, call_id, tool):
        self.events.append(("reserve", attempt, call_id, tool))
        self.rows.setdefault(key, []).append(_reserved(attempt, call_id) | {"tool": tool})

    def finish_attempt(self, _conn, _thread, _run, key, entry, evidence):
        self.events.append((
            "finish", entry.attempt, entry.status, entry.code, entry.evidence_id, evidence is not None,
        ))
        for row in self.rows.get(key, []):
            if row["attempt"] == entry.attempt and row["audit"] is None:
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing or already finished")


class ReadOnlyToolDouble:
    def __init__(self, failures=None):
        self.failures = list(failures or [])
        self.calls = []
        self.params = []

    def execute(self, params):
        self.calls.append(type(params).__name__)
        self.params.append(params.model_dump(mode="json"))
        if self.failures:
            raise ToolFailure(self.failures.pop(0))
        return _evidence(params)


def _run(coordinated_cls, store, tools, *, retry):
    coordinated = object.__new__(coordinated_cls)
    coordinated.store = store
    coordinated.conn = object()
    coordinated.thread = uuid4()
    coordinated.run = uuid4()
    coordinated.role = "analyst"
    coordinated.started = time()
    coordinated.planner = object()
    coordinated.tools = tools
    coordinated.retry = retry
    return coordinated


def _key(coordinated, params):
    return coordinated.execution_key(TOOL, params.model_dump(mode="json"))


def _call(coordinated, params, *, call_id=CALL_ID):
    return coordinated._journaled(
        {"audit": []},
        {"id": call_id, "name": TOOL},
        params,
    )


def test_reserved_attempt_backfills_interrupted_then_reuses_committed_evidence(runtime):
    workflow, coordinated_cls = runtime
    params = _params(workflow)
    expected = _evidence(params).model_dump(mode="json")
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    coordinated = _run(coordinated_cls, store, tools, retry=True)
    key = _key(coordinated, params)
    store.rows[key] = [_reserved(1)]

    first, evidence = _call(coordinated, params)

    assert tools.calls == [TOOL]
    assert tools.params == [params.model_dump(mode="json")]
    assert store.events == [
        ("finish", 1, "failed", "interrupted", None, False),
        ("reserve", 2, CALL_ID, TOOL),
        ("finish", 2, "ok", "ok", EVIDENCE_ID, True),
    ]
    assert [
        (entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused)
        for entry in first
    ] == [
        (1, "failed", "interrupted", None, False),
        (2, "ok", "ok", EVIDENCE_ID, False),
    ]
    assert evidence == expected
    rows = store.rows[key]
    assert len(rows) == 2
    assert [row["audit"]["attempt"] for row in rows] == [1, 2]
    assert [row["audit"]["execution_key"] for row in rows] == [key, key]
    assert [
        (row["attempt"], row["audit"]["status"], row["audit"]["code"], row["evidence"])
        for row in rows
    ] == [
        (1, "failed", "interrupted", None),
        (2, "ok", "ok", expected),
    ]

    events = list(store.events)
    reused, reused_evidence = _call(coordinated, params)

    assert tools.calls == [TOOL]
    assert store.events == events
    assert [
        (entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused)
        for entry in reused
    ] == [
        (1, "failed", "interrupted", None, False),
        (2, "ok", "ok", EVIDENCE_ID, True),
    ]
    assert reused_evidence == expected


def test_retry_disabled_backfills_interrupted_without_second_attempt(runtime):
    workflow, coordinated_cls = runtime
    params = _params(workflow)
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    coordinated = _run(coordinated_cls, store, tools, retry=False)
    key = _key(coordinated, params)
    store.rows[key] = [_reserved(1)]

    entries, evidence = _call(coordinated, params)

    assert tools.calls == []
    assert store.events == [("finish", 1, "failed", "interrupted", None, False)]
    assert [
        (entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused)
        for entry in entries
    ] == [(1, "failed", "interrupted", None, False)]
    assert evidence is None
    rows = store.rows[key]
    assert len(rows) == 1
    assert rows[0]["audit"]["attempt"] == 1
    assert rows[0]["audit"]["code"] == "interrupted"
    assert rows[0]["evidence"] is None


def test_two_unfinished_attempts_exhaust_retry_budget_without_success(runtime):
    workflow, coordinated_cls = runtime
    params = _params(workflow)
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    coordinated = _run(coordinated_cls, store, tools, retry=True)
    key = _key(coordinated, params)
    store.rows[key] = [_reserved(1), _reserved(2)]

    entries, evidence = _call(coordinated, params)

    assert tools.calls == []
    assert store.events == [
        ("finish", 1, "failed", "interrupted", None, False),
        ("finish", 2, "failed", "interrupted", None, False),
    ]
    assert [
        (entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused)
        for entry in entries
    ] == [
        (1, "failed", "interrupted", None, False),
        (2, "failed", "interrupted", None, False),
    ]
    assert evidence is None
    rows = store.rows[key]
    assert len(rows) == 2
    assert [row["audit"]["attempt"] for row in rows] == [1, 2]
    assert all(row["audit"]["code"] == "interrupted" for row in rows)
    assert all(row["evidence"] is None for row in rows)


def test_second_attempt_transient_failure_is_recorded_without_third_attempt(runtime):
    workflow, coordinated_cls = runtime
    params = _params(workflow)
    store = RecordingStore()
    tools = ReadOnlyToolDouble(["sql_timeout"])
    coordinated = _run(coordinated_cls, store, tools, retry=True)
    key = _key(coordinated, params)
    store.rows[key] = [_reserved(1)]

    entries, evidence = _call(coordinated, params)

    assert tools.calls == [TOOL]
    assert store.events == [
        ("finish", 1, "failed", "interrupted", None, False),
        ("reserve", 2, CALL_ID, TOOL),
        ("finish", 2, "failed", "sql_timeout", None, False),
    ]
    assert [
        (entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused)
        for entry in entries
    ] == [
        (1, "failed", "interrupted", None, False),
        (2, "failed", "sql_timeout", None, False),
    ]
    assert evidence is None
    rows = store.rows[key]
    assert len(rows) == 2
    assert rows[1]["audit"]["attempt"] == 2
    assert rows[1]["audit"]["code"] == "sql_timeout"
    assert rows[1]["evidence"] is None


def test_same_execution_key_rejects_different_call_id_without_mutation(runtime):
    workflow, coordinated_cls = runtime
    params = _params(workflow)
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    coordinated = _run(coordinated_cls, store, tools, retry=True)
    key = _key(coordinated, params)
    store.rows[key] = [_reserved(1)]

    with pytest.raises(ToolFailure) as caught:
        _call(coordinated, params, call_id=OTHER_CALL_ID)

    assert caught.value.code == "already_attempted"
    assert tools.calls == []
    assert store.events == []
    rows = store.rows[key]
    assert len(rows) == 1
    assert rows[0]["call_id"] == CALL_ID
    assert rows[0]["audit"] is None
    assert rows[0]["evidence"] is None
