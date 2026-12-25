"""EA-025: interrupted-attempt backfill linked with budgets and the final report."""

from hashlib import sha256
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence, AgentReport, InventoryData, PolicyEvidence, SQLEvidence, SalesData, TaskInput, ToolAudit,
    inventory_status, sales_summary, warehouse_policy,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest
from enterprise_rag.core.citations import DocumentLocator, Evidence

TOOL_SALES = "sales_summary"
TOOL_STOCK = "inventory_status"
TOOL_POLICY = "warehouse_policy"
SALE_ID = "job-sale-a"
STOCK_ID = "job-stock-a"
POLICY_ID = "job-policy-a"
CALL_SALES = "job-call-s"
CALL_STOCK = "job-call-i"
CALL_POLICY = "job-call-p"
CALL_DUP = "job-call-d"


@pytest.fixture
def runtime():
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents import workflow
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun
    from enterprise_rag.apps.enterprise_agent.agents.state_store import STATE_VERSION

    return workflow, CoordinatedRun, STATE_VERSION


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def read(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    from enterprise_rag.apps.enterprise_agent.agents import sessions, workflow

    fake = Clock()
    monkeypatch.setattr(sessions, "time", fake.read)
    monkeypatch.setattr(sessions, "perf_counter", fake.read)
    monkeypatch.setattr(sessions, "sleep", fake.sleep)
    monkeypatch.setattr(workflow, "perf_counter", fake.read)
    return fake


def _sales_evidence(params, evidence_id=SALE_ID):
    data = SalesData(order_count=2, units=7, revenue_cents=12345)
    return SQLEvidence(evidence_id=evidence_id, parameters=params, data=data, content_hash=content_digest(data))


def _stock_evidence(params, evidence_id=STOCK_ID):
    data = InventoryData(sku=params.sku, snapshot="qh-2026-06-v1", on_hand=18, reserved=5, safety_stock=10)
    return APIEvidence(evidence_id=evidence_id, endpoint=f"/inventory/{params.sku}", data=data,
                       content_hash=content_digest(data))


def _policy_evidence(evidence_id=POLICY_ID):
    locator = DocumentLocator(
        version_id=uuid4(), parser_profile_id="profile-a", unit_id=uuid4(),
        paragraph_id="para-a", start=0, end=5, chunk_id=uuid4(),
    )
    document = Evidence(
        evidence_id=evidence_id, scope_id="scope-a", source_id=uuid4(), locator=locator,
        content="盘点差异须在 24 小时内登记", content_hash=sha256(b"policy-a").hexdigest(),
    )
    return PolicyEvidence(evidence_id=evidence_id, document=document)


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
        if isinstance(params, sales_summary):
            return _sales_evidence(params)
        if isinstance(params, inventory_status):
            return _stock_evidence(params)
        if isinstance(params, warehouse_policy):
            return _policy_evidence()
        raise AssertionError("unexpected tool parameters")


class PlannerDouble:
    def __init__(self, calls):
        self.calls = list(calls)
        self.seen = []

    def __call__(self, messages, tools):
        self.seen.append([tool.__name__ for tool in tools])
        return AIMessage(
            content="",
            tool_calls=self.calls.pop(0) if self.calls else [],
            usage_metadata={"input_tokens": 9, "output_tokens": 3, "total_tokens": 12},
        )


class RecordingStore:
    def __init__(self, model_calls=0):
        self.rows = {}
        self.events = []
        self.model_calls = model_calls

    def attempts(self, _conn, _thread, _run, key):
        return [dict(row) for row in self.rows.get(key, [])]

    def reserve_attempt(self, _conn, _thread, _run, key, attempt, call_id, tool):
        self.events.append(("reserve", attempt, call_id, tool))
        self.rows.setdefault(key, []).append(
            {"attempt": attempt, "call_id": call_id, "tool": tool, "audit": None, "evidence": None}
        )

    def finish_attempt(self, _conn, _thread, _run, key, entry, evidence):
        self.events.append(("finish", entry.attempt, entry.status, entry.code, entry.evidence_id, evidence is not None))
        for row in self.rows.get(key, []):
            if row["attempt"] == entry.attempt and row["audit"] is None:
                row["audit"] = entry.model_dump(mode="json")
                row["evidence"] = evidence
                return
        raise AssertionError("attempt row missing or already finished")

    def reserve_model(self, _conn, _thread, _run, limit):
        if self.model_calls >= limit:
            return False
        self.model_calls += 1
        return True

    def model_count(self, _conn, _thread, _run):
        return self.model_calls


def _row(attempt, call_id, tool, audit=None, evidence=None):
    return {"attempt": attempt, "call_id": call_id, "tool": tool, "audit": audit, "evidence": evidence}


def _params(workflow, task, name, args):
    enabled = (TOOL_SALES, TOOL_STOCK) if name in (TOOL_SALES, TOOL_STOCK) else (TOOL_POLICY,)
    return workflow.authorized_arguments("analyst", enabled, task, name, args)


def _run(coordinated_cls, store, tools, planner, clock, *, retry=True):
    coordinated = object.__new__(coordinated_cls)
    coordinated.store = store
    coordinated.conn = object()
    coordinated.thread = uuid4()
    coordinated.run = uuid4()
    coordinated.role = "analyst"
    coordinated.started = clock.read()
    coordinated.planner = planner
    coordinated.tools = tools
    coordinated.retry = retry
    return coordinated


def _state(workflow, state_version, task, *, audit=(), evidence=None, pending=()):
    return {
        "version": state_version,
        "task": task.model_dump(mode="json"),
        "memory": [],
        "memory_context": [],
        "required": list(workflow.REQUIRED[task.kind]),
        "audit": [entry.model_dump(mode="json") if isinstance(entry, ToolAudit) else entry for entry in audit],
        "evidence": dict(evidence or {}),
        "usage": [],
        "steps": [],
        "pending": list(pending),
        "specialist": "",
        "dropped": 0,
        "reason": "",
        "report": None,
    }


def _plan(coordinated, state, name, available):
    return {**state, **coordinated.plan(state, name, "合成计划", available)}


def _execute_and_report(coordinated, state):
    if state["pending"]:
        state = {**state, **coordinated.execute(state)}
    result = coordinated.report_agent(state)
    return state, AgentReport.model_validate(result["report"])


def test_last_call_slot_backfill_report(runtime, clock):
    workflow, coordinated_cls, state_version = runtime
    task = TaskInput(kind="overview", question="合成总览中断核查")
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    planner = PlannerDouble([[
        {"id": CALL_POLICY, "name": TOOL_POLICY, "args": {"topic": "discrepancy"}},
    ]])
    coordinated = _run(coordinated_cls, store, tools, planner, clock)

    sales_params = _params(workflow, task, TOOL_SALES, {"day": task.day, "region": task.region})
    stock_params = _params(workflow, task, TOOL_STOCK, {"sku": task.sku})
    policy_params = _params(workflow, task, TOOL_POLICY, {"topic": "discrepancy"})
    sales_key = coordinated.execution_key(TOOL_SALES, sales_params.model_dump(mode="json"))
    stock_key = coordinated.execution_key(TOOL_STOCK, stock_params.model_dump(mode="json"))
    policy_key = coordinated.execution_key(TOOL_POLICY, policy_params.model_dump(mode="json"))

    sales_ok = _sales_evidence(sales_params)
    stock_ok = _stock_evidence(stock_params)

    history = [
        ToolAudit(call_id=CALL_SALES, tool=TOOL_SALES, status="failed", code="sql_timeout",
                  elapsed_ms=2.5, execution_key=sales_key, attempt=1),
        ToolAudit(call_id=CALL_SALES, tool=TOOL_SALES, status="ok", code="ok",
                  elapsed_ms=3.0, evidence_id=SALE_ID, execution_key=sales_key, attempt=2),
        ToolAudit(call_id=CALL_STOCK, tool=TOOL_STOCK, status="failed", code="inventory_timeout",
                  elapsed_ms=2.0, execution_key=stock_key, attempt=1),
        ToolAudit(call_id=CALL_STOCK, tool=TOOL_STOCK, status="ok", code="ok",
                  elapsed_ms=2.5, evidence_id=STOCK_ID, execution_key=stock_key, attempt=2),
        ToolAudit(call_id=CALL_DUP, tool=TOOL_SALES, status="rejected", code="already_obtained",
                  elapsed_ms=0.5),
    ]
    store.rows[sales_key] = [
        _row(1, CALL_SALES, TOOL_SALES, history[0].model_dump(mode="json")),
        _row(2, CALL_SALES, TOOL_SALES, history[1].model_dump(mode="json"), sales_ok.model_dump(mode="json")),
    ]
    store.rows[stock_key] = [
        _row(1, CALL_STOCK, TOOL_STOCK, history[2].model_dump(mode="json")),
        _row(2, CALL_STOCK, TOOL_STOCK, history[3].model_dump(mode="json"), stock_ok.model_dump(mode="json")),
    ]
    store.rows[policy_key] = [_row(1, CALL_POLICY, TOOL_POLICY)]

    state = _state(
        workflow, state_version, task, audit=history,
        evidence={TOOL_SALES: sales_ok.model_dump(mode="json"), TOOL_STOCK: stock_ok.model_dump(mode="json")},
    )
    state = _plan(coordinated, state, "knowledge_agent", (TOOL_POLICY,))
    assert state["pending"] == [
        {"id": CALL_POLICY, "name": TOOL_POLICY, "args": {"topic": "discrepancy"}, "invalid": None},
    ]
    state, report = _execute_and_report(coordinated, state)

    assert tools.calls == []
    assert store.events == [("finish", 1, "failed", "interrupted", None, False)]
    assert sum(len(rows) for rows in store.rows.values()) == 5
    assert store.rows[policy_key][0]["audit"]["code"] == "interrupted"
    assert store.rows[policy_key][0]["evidence"] is None

    assert report.status == "partial"
    assert report.stop_reason == "call_budget"
    assert report.missing_tools == [TOOL_POLICY]
    assert [(section.title, section.evidence_id) for section in report.sections] == [
        ("销售汇总", SALE_ID), ("库存快照", STOCK_ID),
    ]
    assert "2 笔订单" in report.sections[0].text and "¥123.45" in report.sections[0].text
    assert "可用 13 件" in report.sections[1].text
    assert "盘点差异" not in "".join(section.text for section in report.sections)
    assert [section.evidence_id for section in report.sections] == [item.evidence_id for item in report.evidence]
    assert len(report.audit) == 6
    assert (report.audit[-1].call_id, report.audit[-1].tool, report.audit[-1].status,
            report.audit[-1].code, report.audit[-1].attempt, report.audit[-1].evidence_id,
            report.audit[-1].reused) == (
        CALL_POLICY, TOOL_POLICY, "failed", "interrupted", 1, None, False,
    )
    assert report.retries == 2
    assert report.reused_results == 0
    assert report.model_calls == 1
    assert report.dropped_calls == 0


def test_time_budget_exhausted_report(runtime, clock):
    workflow, coordinated_cls, state_version = runtime
    task = TaskInput(kind="overview", question="合成时间预算耗尽核查")
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    planner = PlannerDouble([[
        {"id": CALL_SALES, "name": TOOL_SALES, "args": {"day": task.day, "region": task.region}},
    ]])
    coordinated = _run(coordinated_cls, store, tools, planner, clock)
    state = _state(workflow, state_version, task)
    state = _plan(coordinated, state, "data_agent", (TOOL_SALES, TOOL_STOCK))
    assert len(state["pending"]) == 1

    clock.advance(workflow.WALL_BUDGET_SECONDS + 1)
    state, report = _execute_and_report(coordinated, state)

    assert tools.calls == []
    assert store.events == []
    assert store.rows == {}
    assert report.status == "incomplete"
    assert report.stop_reason == "time_budget"
    assert report.missing_tools == [TOOL_SALES, TOOL_STOCK, TOOL_POLICY]
    assert report.sections == []
    assert report.evidence == []
    assert report.audit == []
    assert report.retries == 0
    assert report.reused_results == 0
    assert report.model_calls == 1
    assert report.input_tokens == 9 and report.output_tokens == 3


def test_retry_then_reuse_report(runtime, clock):
    workflow, coordinated_cls, state_version = runtime
    task = TaskInput(kind="sales", question="合成重试与复用核查")
    store = RecordingStore()
    tools = ReadOnlyToolDouble()
    planner = PlannerDouble([
        [{"id": CALL_SALES, "name": TOOL_SALES, "args": {"day": task.day, "region": task.region}}],
        [{"id": CALL_SALES, "name": TOOL_SALES, "args": {"day": task.day, "region": task.region}}],
    ])
    coordinated = _run(coordinated_cls, store, tools, planner, clock)
    params = _params(workflow, task, TOOL_SALES, {"day": task.day, "region": task.region})
    key = coordinated.execution_key(TOOL_SALES, params.model_dump(mode="json"))
    store.rows[key] = [_row(1, CALL_SALES, TOOL_SALES)]
    expected = _sales_evidence(params).model_dump(mode="json")

    state = _state(workflow, state_version, task)
    state = _plan(coordinated, state, "data_agent", (TOOL_SALES, TOOL_STOCK))
    state, first = _execute_and_report(coordinated, state)

    assert tools.calls == [TOOL_SALES]
    assert store.events == [
        ("finish", 1, "failed", "interrupted", None, False),
        ("reserve", 2, CALL_SALES, TOOL_SALES),
        ("finish", 2, "ok", "ok", SALE_ID, True),
    ]
    assert len(store.rows[key]) == 2
    assert [row["audit"]["attempt"] for row in store.rows[key]] == [1, 2]
    assert store.rows[key][0]["audit"]["code"] == "interrupted"
    assert store.rows[key][1]["evidence"] == expected

    assert first.status == "completed"
    assert first.stop_reason == "done"
    assert first.missing_tools == []
    assert [(section.title, section.evidence_id) for section in first.sections] == [("销售汇总", SALE_ID)]
    assert "2 笔订单" in first.sections[0].text
    assert [section.evidence_id for section in first.sections] == [item.evidence_id for item in first.evidence]
    assert [(entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused) for entry in first.audit] == [
        (1, "failed", "interrupted", None, False),
        (2, "ok", "ok", SALE_ID, False),
    ]
    assert first.retries == 1
    assert first.reused_results == 0
    assert first.model_calls == 1
    assert first.dropped_calls == 0
    assert first.input_tokens == 9 and first.output_tokens == 3

    events = list(store.events)
    replay_tools = ReadOnlyToolDouble()
    replay = _run(coordinated_cls, store, replay_tools, planner, clock)
    replay.thread, replay.run = coordinated.thread, coordinated.run
    replay_state = _state(workflow, state_version, task)
    replay_state = _plan(replay, replay_state, "data_agent", (TOOL_SALES, TOOL_STOCK))
    replay_state, second = _execute_and_report(replay, replay_state)

    assert replay_tools.calls == []
    assert store.events == events
    assert len(store.rows[key]) == 2
    assert second.status == "completed"
    assert second.stop_reason == "done"
    assert second.missing_tools == []
    assert [(section.title, section.evidence_id) for section in second.sections] == [("销售汇总", SALE_ID)]
    assert [section.evidence_id for section in second.sections] == [item.evidence_id for item in second.evidence]
    assert [(entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused) for entry in second.audit] == [
        (1, "failed", "interrupted", None, False),
        (2, "ok", "ok", SALE_ID, True),
    ]
    assert second.retries == 1
    assert second.reused_results == 1
    assert second.model_calls == 2


def test_permanent_failure_missing_evidence(runtime, clock):
    workflow, coordinated_cls, state_version = runtime
    task = TaskInput(kind="sales", question="合成永久失败缺证核查")
    store = RecordingStore()
    tools = ReadOnlyToolDouble(["sql_unavailable"])
    planner = PlannerDouble([[
        {"id": CALL_SALES, "name": TOOL_SALES, "args": {"day": task.day, "region": task.region}},
    ]])
    coordinated = _run(coordinated_cls, store, tools, planner, clock, retry=False)
    state = _state(workflow, state_version, task)
    state = _plan(coordinated, state, "data_agent", (TOOL_SALES, TOOL_STOCK))
    state, report = _execute_and_report(coordinated, state)

    assert tools.calls == [TOOL_SALES]
    assert store.events == [
        ("reserve", 1, CALL_SALES, TOOL_SALES),
        ("finish", 1, "failed", "sql_unavailable", None, False),
    ]
    assert report.status == "incomplete"
    assert report.stop_reason == "missing_evidence"
    assert report.missing_tools == [TOOL_SALES]
    assert report.sections == []
    assert report.evidence == []
    assert [(entry.attempt, entry.status, entry.code, entry.evidence_id, entry.reused) for entry in report.audit] == [
        (1, "failed", "sql_unavailable", None, False),
    ]
    assert report.retries == 0
    assert report.reused_results == 0
    assert report.model_calls == 1


def test_model_budget_report(runtime, clock):
    workflow, coordinated_cls, state_version = runtime
    task = TaskInput(kind="sales", question="合成模型预算耗尽核查")
    store = RecordingStore(model_calls=workflow.MAX_MODEL_CALLS)
    tools = ReadOnlyToolDouble()
    planner = PlannerDouble([])
    coordinated = _run(coordinated_cls, store, tools, planner, clock)
    state = _state(workflow, state_version, task)
    state = _plan(coordinated, state, "data_agent", (TOOL_SALES, TOOL_STOCK))
    state, report = _execute_and_report(coordinated, state)

    assert planner.seen == []
    assert state["pending"] == []
    assert state["reason"] == "model_budget"
    assert tools.calls == []
    assert store.events == []
    assert report.status == "incomplete"
    assert report.stop_reason == "model_budget"
    assert report.missing_tools == [TOOL_SALES]
    assert report.sections == []
    assert report.evidence == []
    assert report.audit == []
    assert report.model_calls == 3
    assert report.retries == 0
    assert report.reused_results == 0
