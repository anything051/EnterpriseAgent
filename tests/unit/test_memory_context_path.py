"""EA-044: real memory-context path from stored memories to planner payloads.

Reuses EA-043's in-process FastAPI TestClient transport, real EnterpriseAgent
routes, real MemoryService over a temporary SQLite store, real SessionService
and the real LangGraph graph. Only external dependencies (planner, business
tools, Redis and the session metadata store) are synthetic; memory selection is
never precomputed or replaced.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import HumanMessage
import pytest

from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.memory.service import MIN_RELEVANCE, MemoryService

from test_workbench_api import (
    ANALYST_TOKEN, SALES_TEXT, VIEWER_TOKEN, SyntheticPlanner, WorkbenchHarness,
    _FakeRedisFactory, _all_text, _click, _select, _set_question,
)

QUERY = "请核对仓库盘点差异登记时限、值班负责人、A100 安全库存与回答风格偏好。"
PRIOR_QUESTION = "上一轮：核对仓库盘点差异登记时限、A100 安全库存和值班负责人。"
TASK = {"day": "2026-06-01", "region": "华东", "sku": "A100"}


class RecordingPlanner(SyntheticPlanner):
    """Record every planner HumanMessage payload, including memory_context."""

    def __init__(self):
        super().__init__()
        self.payloads: list[dict] = []

    def __call__(self, messages, tools):
        payload: dict = {}
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                try:
                    payload = json.loads(message.content)
                except ValueError:
                    payload = {}
                break
        self.payloads.append(payload)
        return super().__call__(messages, tools)

    def reset(self):
        self.calls.clear()
        self.histories.clear()
        self.payloads.clear()


@pytest.fixture
def harness(monkeypatch, tmp_path):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = WorkbenchHarness(monkeypatch)
    h.memory_store.close()
    h.memory_store = SQLiteMemoryStore(tmp_path / "ea044_memory.sqlite3")
    h.planner = RecordingPlanner()
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _flatten(payload: dict) -> list[dict]:
    return [
        item for tier in ("working", "episodic", "semantic")
        for item in payload.get(tier, [])
    ]


def _create_thread(client: TestClient, token: str) -> str:
    response = client.post("/agent/threads", headers=_auth(token))
    assert response.status_code == 201, response.text
    return response.json()["thread_id"]


def _seed(client, token, *, thread_id, run_id, messages, occurred_at=None, facts=None):
    body = {"thread_id": thread_id, "run_id": run_id, "messages": messages}
    if occurred_at is not None:
        body["occurred_at"] = occurred_at
    if facts is not None:
        body["facts"] = facts
    response = client.post("/agent/memories/sessions", headers=_auth(token), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _submit(client, token, thread_id, run_id, kind, question):
    response = client.put(
        f"/agent/threads/{thread_id}/runs/{run_id}",
        headers=_auth(token),
        json={"kind": kind, "question": question, **TASK},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _snapshot(client, token, thread_id):
    response = client.get(
        "/agent/memories", headers=_auth(token),
        params={"include_inactive": "true", "thread_id": thread_id, "limit": 200},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _spy_memory_selection(monkeypatch):
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    captured_contexts: list[dict] = []
    captured_selected: list[dict] = []
    original_context = MemoryService.context
    original_memory_context = SessionService._memory_context

    def context_spy(self, owner_id, query, **kwargs):
        result = original_context(self, owner_id, query, **kwargs)
        captured_contexts.append({
            "owner_id": owner_id,
            "query": query,
            "kwargs": dict(kwargs),
            "items": [item.model_dump(mode="json") for item in result.items],
        })
        return result

    def memory_context_spy(self, owner, thread, task, conn):
        result = original_memory_context(self, owner, thread, task, conn)
        captured_selected.append({
            "owner": owner,
            "thread": thread,
            "task": task,
            "items": [dict(item) for item in result],
        })
        return result

    monkeypatch.setattr(MemoryService, "context", context_spy)
    monkeypatch.setattr(SessionService, "_memory_context", memory_context_spy)
    return captured_contexts, captured_selected


def test_followup_memory_context_matches_snapshot_and_every_planner_call(harness):
    client = harness.client
    thread_id = _create_thread(client, ANALYST_TOKEN)
    prior_run_id = str(uuid4())
    prior = _submit(client, ANALYST_TOKEN, thread_id, prior_run_id, "overview", PRIOR_QUESTION)
    assert prior["report"]["status"] == "completed"

    other_ep = _seed(
        client, ANALYST_TOKEN,
        thread_id="other_episodic_thread", run_id="other_episodic_run",
        messages=[{"role": "user", "content": "仓库盘点差异登记时限是 24 小时，A100 安全库存为 10 件。"}],
        occurred_at="2026-06-01T09:00:00+00:00",
    )["episodic"]["memory_id"]
    stock_sem = _seed(
        client, ANALYST_TOKEN,
        thread_id="semantic_stock_thread", run_id="semantic_stock_run",
        messages=[{"role": "user", "content": "保存设置。"}],
        occurred_at="2026-06-02T09:00:00+00:00",
        facts=[{"kind": "fact", "fact_key": "fact:safety_stock",
                "content": "A100 安全库存为 10 件", "confidence": 0.9}],
    )["semantic"][0]["memory_id"]
    style_sem = _seed(
        client, ANALYST_TOKEN,
        thread_id="semantic_style_thread", run_id="semantic_style_run",
        messages=[{"role": "user", "content": "保存设置。"}],
        occurred_at="2026-06-03T09:00:00+00:00",
        facts=[{"kind": "preference", "fact_key": "preference:response_style",
                "content": "回答风格偏好简洁", "confidence": 0.95}],
    )["semantic"][0]["memory_id"]
    expired = _seed(
        client, ANALYST_TOKEN,
        thread_id="expired_thread", run_id="expired_run",
        messages=[{"role": "user", "content": "仓库盘点差异登记时限是 12 小时。"}],
        occurred_at="2026-05-01T09:00:00+00:00",
        facts=[{"kind": "fact", "fact_key": "fact:warehouse_discrepancy",
                "content": "仓库盘点差异登记时限是 12 小时", "confidence": 0.9,
                "valid_until": "2026-06-01T23:59:59+00:00"}],
    )
    expired_ep = expired["episodic"]["memory_id"]
    expired_sem = expired["semantic"][0]["memory_id"]
    sup1 = _seed(
        client, ANALYST_TOKEN,
        thread_id="superseded_thread", run_id="superseded_run_1",
        messages=[{"role": "user", "content": "仓库值班负责人是张敏。"}],
        occurred_at="2026-06-04T09:00:00+00:00",
        facts=[{"kind": "fact", "fact_key": "fact:duty_owner",
                "content": "仓库值班负责人是张敏", "confidence": 0.9}],
    )
    sup1_ep = sup1["episodic"]["memory_id"]
    sup1_sem = sup1["semantic"][0]["memory_id"]
    sup2 = _seed(
        client, ANALYST_TOKEN,
        thread_id="superseded_thread", run_id="superseded_run_2",
        messages=[{"role": "user", "content": "仓库值班负责人是李雷。"}],
        occurred_at="2026-06-05T09:00:00+00:00",
        facts=[{"kind": "fact", "fact_key": "fact:duty_owner",
                "content": "仓库值班负责人是李雷", "confidence": 0.9}],
    )
    sup2_ep = sup2["episodic"]["memory_id"]
    sup2_sem = sup2["semantic"][0]["memory_id"]
    assert sup2["superseded"][0]["memory_id"] == sup1_sem
    unrelated_ep = _seed(
        client, ANALYST_TOKEN,
        thread_id="unrelated_thread", run_id="unrelated_run",
        messages=[{"role": "user", "content": "周末计划去徒步旅行并拍摄风景。"}],
        occurred_at="2026-06-06T09:00:00+00:00",
    )["episodic"]["memory_id"]
    viewer_seed = _seed(
        client, VIEWER_TOKEN,
        thread_id="viewer_thread", run_id="viewer_run",
        messages=[{"role": "user", "content": "仓库值班负责人是王五。"}],
        occurred_at="2026-06-07T09:00:00+00:00",
        facts=[{"kind": "fact", "fact_key": "fact:duty_owner",
                "content": "仓库值班负责人是王五", "confidence": 0.9}],
    )
    viewer_ep = viewer_seed["episodic"]["memory_id"]
    viewer_sem = viewer_seed["semantic"][0]["memory_id"]

    snapshot = _snapshot(client, ANALYST_TOKEN, thread_id)
    snapshot_items = _flatten(snapshot)
    snapshot_by_id = {item["memory_id"]: item for item in snapshot_items}
    working_id = f"working:{thread_id}:{prior_run_id}"
    assert [item["memory_id"] for item in snapshot["working"]] == [working_id]
    assert len(snapshot["working"]) == 1
    assert len(snapshot["episodic"]) == 8
    assert len(snapshot["semantic"]) == 5
    assert sum(1 for item in snapshot["semantic"] if not item["active"]) == 2
    current_episodic = [item for item in snapshot["episodic"] if item["thread_id"] == thread_id]
    assert len(current_episodic) == 1
    current_ep = current_episodic[0]["memory_id"]
    assert snapshot_by_id[expired_sem]["active"] is False
    assert snapshot_by_id[expired_sem]["invalidation_reason"] == "expired"
    assert snapshot_by_id[sup1_sem]["active"] is False
    assert snapshot_by_id[sup1_sem]["invalidation_reason"] == "superseded"
    assert snapshot_by_id[sup2_sem]["active"] is True
    assert snapshot_by_id[sup2_sem]["supersedes"] == sup1_sem
    assert viewer_ep not in snapshot_by_id
    assert viewer_sem not in snapshot_by_id
    viewer_snapshot = _snapshot(client, VIEWER_TOKEN, "viewer_thread")
    viewer_ids = {item["memory_id"] for item in _flatten(viewer_snapshot)}
    assert {viewer_ep, viewer_sem} <= viewer_ids
    assert {
        working_id, other_ep, stock_sem, style_sem, expired_sem, sup1_sem, sup2_sem,
        unrelated_ep,
    }.isdisjoint(viewer_ids)

    captured_contexts, captured_selected = _spy_memory_selection(harness.monkeypatch)
    harness.planner.reset()
    followup_run_id = str(uuid4())
    followup = _submit(client, ANALYST_TOKEN, thread_id, followup_run_id, "overview", QUERY)
    assert followup["report"]["status"] == "completed"

    assert len(captured_contexts) == 1
    assert len(captured_selected) == 1
    expected_owner = sha256(
        b"enterprise-thread-v1\0analyst\0" + ANALYST_TOKEN.encode()
    ).hexdigest()
    context_call = captured_contexts[0]
    assert context_call["owner_id"] == expected_owner
    assert context_call["query"] == QUERY
    assert context_call["kwargs"]["thread_id"] == thread_id
    assert context_call["kwargs"]["limit"] == 8
    selected = captured_selected[0]["items"]
    assert captured_selected[0]["owner"] == expected_owner
    assert captured_selected[0]["thread"] == UUID(thread_id)
    assert captured_selected[0]["task"].question == QUERY
    assert selected == context_call["items"]
    assert len(selected) == 6
    assert len(selected) <= 8
    assert [item["memory_id"] for item in selected] == [
        working_id, other_ep, stock_sem, style_sem, sup2_sem, sup2_ep,
    ]
    assert [item["tier"] for item in selected] == [
        "working", "episodic", "semantic", "semantic", "semantic", "episodic",
    ]
    assert selected[0]["source"] == f"thread:{thread_id}/run:{prior_run_id}/working"
    assert selected[1]["source"].startswith(
        "thread:other_episodic_thread/run:other_episodic_run/episodic:"
    )
    assert selected[2]["source"].startswith(
        "thread:semantic_stock_thread/run:semantic_stock_run/semantic:"
    )
    assert selected[3]["source"].startswith(
        "thread:semantic_style_thread/run:semantic_style_run/semantic:"
    )
    assert selected[4]["source"].startswith(
        "thread:superseded_thread/run:superseded_run_2/semantic:"
    )
    assert selected[5]["source"].startswith(
        "thread:superseded_thread/run:superseded_run_2/episodic:"
    )
    scores = [item["score"] for item in selected]
    assert scores == [0.8313, 0.6459, 0.3722, 0.3402, 0.3043, 0.2901]
    assert scores == sorted(scores, reverse=True)
    for item in selected:
        source = snapshot_by_id[item["memory_id"]]
        for key in ("tier", "content", "source", "source_session", "thread_id", "run_id",
                    "fact_key", "kind", "active", "supersedes", "superseded_by",
                    "invalidation_reason"):
            assert item[key] == source[key], key
        assert item["score"] is not None and item["score"] >= MIN_RELEVANCE
    selected_ids = {item["memory_id"] for item in selected}
    assert expired_ep not in selected_ids, "expired semantic source summary must be excluded"
    assert expired_sem not in selected_ids, "expired semantic must be excluded"
    assert sup1_ep not in selected_ids, "superseded semantic source summary must be excluded"
    assert sup1_sem not in selected_ids, "superseded semantic must be excluded"
    assert unrelated_ep not in selected_ids, "unrelated memory must be excluded"
    assert current_ep not in selected_ids, "current-thread episodic must be excluded"
    assert viewer_ep not in selected_ids and viewer_sem not in selected_ids

    payloads = harness.planner.payloads
    assert len(payloads) == 2
    working_snapshot = context_call["kwargs"]["working"]
    assert [row["run_id"] for row in working_snapshot] == [prior_run_id]
    for payload in payloads:
        assert payload["question"] == QUERY
        assert payload["memory_context"] == selected
        assert payload["thread_history"] == working_snapshot
        assert len(payload["thread_history"]) == 1
        assert len(payload["memory_context"]) == 6

    post_snapshot = _snapshot(client, ANALYST_TOKEN, thread_id)
    post_items = _flatten(post_snapshot)
    post_ids = {item["memory_id"] for item in post_items}
    new_ids = post_ids - set(snapshot_by_id)
    assert new_ids
    assert new_ids.isdisjoint(selected_ids)
    assert any(
        item["run_id"] == followup_run_id and item["tier"] == "episodic"
        for item in post_items
    )


def test_over_limit_selection_caps_at_eight_newest_matches(harness):
    client = harness.client
    thread_id = _create_thread(client, ANALYST_TOKEN)
    base = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
    seeded = []
    for index in range(12):
        response = _seed(
            client, ANALYST_TOKEN,
            thread_id=f"over_limit_thread_{index}",
            run_id=f"over_limit_run_{index}",
            messages=[{"role": "user", "content": "仓库盘点差异登记时限是 24 小时。"}],
            occurred_at=(base + timedelta(days=index)).isoformat(),
        )
        seeded.append(response["episodic"])

    captured_contexts, captured_selected = _spy_memory_selection(harness.monkeypatch)
    harness.planner.reset()
    report = _submit(
        client, ANALYST_TOKEN, thread_id, str(uuid4()), "sales", "仓库盘点差异登记时限",
    )
    assert report["report"]["status"] == "completed"

    assert len(captured_contexts) == 1
    assert captured_contexts[0]["kwargs"]["limit"] == 8
    selected = captured_selected[0]["items"]
    assert len(selected) == 8
    expected = [item["memory_id"] for item in reversed(seeded[-8:])]
    assert [item["memory_id"] for item in selected] == expected
    assert [item["score"] for item in selected] == [0.8018] * 8
    assert all(item["tier"] == "episodic" for item in selected)
    assert len(harness.planner.payloads) == 1
    assert harness.planner.payloads[0]["memory_context"] == selected


def test_no_hit_query_passes_empty_memory_context_but_keeps_thread_history(harness):
    client = harness.client
    thread_id = _create_thread(client, ANALYST_TOKEN)
    prior_run_id = str(uuid4())
    prior = _submit(
        client, ANALYST_TOKEN, thread_id, prior_run_id, "sales", "上一轮：核对华东销售汇总。",
    )
    assert prior["report"]["status"] == "completed"
    _seed(
        client, ANALYST_TOKEN,
        thread_id="unrelated_no_hit_thread", run_id="unrelated_no_hit_run",
        messages=[{"role": "user", "content": "周末计划去徒步旅行并拍摄风景。"}],
        occurred_at="2026-06-06T09:00:00+00:00",
    )

    captured_contexts, captured_selected = _spy_memory_selection(harness.monkeypatch)
    harness.planner.reset()
    report = _submit(
        client, ANALYST_TOKEN, thread_id, str(uuid4()), "overview", "请说明季度预算安排。",
    )
    assert report["report"]["status"] == "completed"

    assert len(captured_contexts) == 1
    assert captured_contexts[0]["items"] == []
    assert captured_selected[0]["items"] == []
    assert len(harness.planner.payloads) == 2
    for payload in harness.planner.payloads:
        assert payload["memory_context"] == []
        assert [row["run_id"] for row in payload["thread_history"]] == [prior_run_id]


def test_workbench_redraw_and_history_view_do_not_replan(harness):
    client = harness.client
    seeded = _seed(
        client, ANALYST_TOKEN,
        thread_id="ui_other_thread", run_id="ui_other_run",
        messages=[{"role": "user", "content": "仓库盘点差异登记时限是 24 小时。"}],
        occurred_at="2026-06-01T09:00:00+00:00",
    )
    seeded_ep = seeded["episodic"]["memory_id"]

    app = harness.open_app()
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    _select(app, "任务类型", "sales")
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-01")
    next(box for box in app.selectbox if box.label == "区域").select("华东")
    _set_question(app, "首轮：查询华东销售汇总。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(harness.planner.payloads) == 1
    assert harness.planner.payloads[0]["memory_context"] == []

    _select(app, "任务类型", "overview")
    followup_question = "请核对华东销售汇总、仓库盘点差异登记时限与 A100 安全库存。"
    _set_question(app, followup_question)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(harness.planner.payloads) == 3
    followup_payloads = harness.planner.payloads[1:]
    assert all(payload["question"] == followup_question for payload in followup_payloads)
    assert followup_payloads[0]["memory_context"] == followup_payloads[1]["memory_context"]
    context_ids = {item["memory_id"] for item in followup_payloads[0]["memory_context"]}
    assert seeded_ep in context_ids
    assert any(item["tier"] == "working" for item in followup_payloads[0]["memory_context"])
    assert followup_payloads[0]["thread_history"]
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]
    assert all(
        row["run_id"] == first_run for row in followup_payloads[0]["thread_history"]
    )

    planner_calls = len(harness.planner.payloads)
    put_calls = len(harness.requests("PUT"))
    run_count = len(harness.store.runs)
    for _ in range(2):
        app.run()
        assert not app.exception and not app.error
    assert len(harness.planner.payloads) == planner_calls
    assert len(harness.requests("PUT")) == put_calls
    assert len(harness.store.runs) == run_count

    second_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert first_run != second_run
    _select(app, "会话记录", first_run)
    assert not app.exception and not app.error
    assert SALES_TEXT in _all_text(app)
    assert len(harness.planner.payloads) == planner_calls
    assert len(harness.requests("PUT")) == put_calls
    _select(app, "会话记录", second_run)
    assert not app.exception and not app.error
    assert len(harness.planner.payloads) == planner_calls
    assert len(harness.requests("PUT")) == put_calls
    assert len(harness.store.runs) == run_count
