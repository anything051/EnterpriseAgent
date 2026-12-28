"""EA-045: workbench interruption resume and duplicate-submission contracts.

Reuses EA-043's in-process FastAPI TestClient transport, real EnterpriseAgent
routes, real SessionService and the real LangGraph graph, plus the EA-042
interruption point: a successful tool result is committed to the execution
journal while the graph checkpoint has not advanced. Only external
dependencies (planner, business tools, Redis and session metadata storage)
are synthetic; resume, conflict, ownership and memory paths are production
implementations.
"""

from __future__ import annotations

from hashlib import sha256
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from test_workbench_api import (
    ANALYST_TOKEN, POLICY_TEXT, SALES_TEXT, STOCK_TEXT, VIEWER_TOKEN,
    WorkbenchHarness, _FakeRedisFactory, _all_text, _click, _select,
    _set_question,
)

OVERVIEW_QUESTION = "中断恢复：核对 2026-06-01 华东销售、A100 库存与盘点差异制度。"
REPLAY_QUESTION = (
    "重复提交：核对 2026-06-01 华东销售、A100 库存与盘点差异制度。"
    "我叫 Alice。请记住：以后回答风格是简洁。"
)
NEW_CLICK_QUESTION = "新一轮：核对 2026-06-02 华南销售、B200 库存与盘点差异制度。"
EXPECTED_SEMANTIC_FACTS = {
    "identity:name": "Alice",
    "preference:response_style": "以后回答风格是简洁",
}


class SyntheticInterruption(RuntimeError):
    """One-shot fault after a committed tool result, before checkpoint advance."""


def _arm_interruption(monkeypatch, tool_name: str = "sales_summary") -> dict:
    """Raise once after the named tool commits evidence in the journal.

    ``CoordinatedRun.execute`` calls ``_journaled`` first, which finishes the
    attempt row with evidence. Raising before returning skips the LangGraph
    checkpoint for that node, so a resume re-enters ``execute`` while the
    committed evidence is already durable in the attempts journal.
    """
    from enterprise_rag.apps.enterprise_agent.agents import sessions

    original = sessions.CoordinatedRun.execute
    state = {"armed": True, "fired": 0, "tool": tool_name}

    def execute(self, session_state):
        update = original(self, session_state)
        evidence = update.get("evidence") or {}
        if state["armed"] and tool_name in evidence:
            state["armed"] = False
            state["fired"] += 1
            raise SyntheticInterruption(f"synthetic interruption after {tool_name} commit")
        return update

    monkeypatch.setattr(sessions.CoordinatedRun, "execute", execute)
    return state


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = WorkbenchHarness(monkeypatch)
    app = h.build_app()
    # Unhandled faults become HTTP 500 instead of escaping into AppTest, which
    # mirrors a server-side interruption observed by the workbench.
    with TestClient(app, raise_server_exceptions=False) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _api(h, method: str, path: str, *, token: str = ANALYST_TOKEN, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = h.client.request(method, path, headers=headers, **kwargs)
    h.http_log.append({
        "method": method, "path": path, "status": response.status_code,
        "json": kwargs.get("json"), "params": kwargs.get("params"),
    })
    return response


def _owner(token: str, role: str = "analyst") -> str:
    return sha256(b"enterprise-thread-v1\0" + role.encode() + b"\0" + token.encode()).hexdigest()


def _memory_snapshot(h, thread_id: str, *, token: str = ANALYST_TOKEN) -> dict:
    response = _api(
        h, "GET", "/agent/memories", token=token,
        params={"include_inactive": "true", "thread_id": thread_id},
    )
    assert response.status_code == 200
    return response.json()


def _memory_rows(h, *, token: str = ANALYST_TOKEN, role: str = "analyst") -> dict:
    owner = _owner(token, role)
    return {
        "episodic": [
            (item.memory_id, item.run_id, item.content)
            for item in h.memory_store.list_episodic(owner)
        ],
        "semantic": [
            (item.memory_id, item.fact_key, item.content, item.active, item.superseded_by)
            for item in h.memory_store.list_semantic(owner, include_inactive=True)
        ],
    }


def _run_row(h, thread_id: str, run_id: str) -> dict:
    return h.store.runs[(UUID(thread_id), UUID(run_id))]


def _graph_snapshot(h, thread_id: str, run_id: str):
    from enterprise_rag.apps.enterprise_agent.agents.sessions import CoordinatedRun

    started = _run_row(h, thread_id, run_id)["started_at"].timestamp()
    coordinated = CoordinatedRun(
        h.store, h.store.conn, UUID(thread_id), UUID(run_id), "analyst", started,
        h.planner, h.tools, True,
    )
    return coordinated.graph.get_state(
        {"configurable": {"thread_id": f"{thread_id}:{run_id}"}}
    )


def _submit_button(app):
    return next(button for button in app.button if button.label == "生成报告")


def _attempts_for(h, thread_id: str, run_id: str) -> list[dict]:
    return [
        row for row in h.store.attempt_rows
        if row["thread"] == UUID(thread_id) and row["run"] == UUID(run_id)
    ]


def _login_overview(app, question: str):
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _select(app, "任务类型", "overview")
    _set_question(app, question)
    return app


def _error_text(app) -> str:
    return "\n".join(str(element.value) for element in app.error)


def test_apptest_interrupted_after_committed_tool_resumes_same_run_without_retrying_successful_tool(
    harness, monkeypatch,
):
    interruption = _arm_interruption(monkeypatch, "sales_summary")
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)

    _click(app, "生成报告")
    assert not app.exception
    assert "HTTP 500" in _error_text(app)

    puts = harness.requests("PUT")
    assert len(puts) == 1 and puts[0]["status"] == 500
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert interruption == {"armed": False, "fired": 1, "tool": "sales_summary"}

    # The tool result is already durable, while the graph checkpoint did not
    # advance past the execute node.
    assert _run_row(harness, thread_id, run_id)["report"] is None
    attempts = _attempts_for(harness, thread_id, run_id)
    assert len(attempts) == 1
    assert attempts[0]["tool"] == "sales_summary"
    assert attempts[0]["audit"]["status"] == "ok"
    assert attempts[0]["audit"]["code"] == "ok"
    assert attempts[0]["audit"]["attempt"] == 1
    assert attempts[0]["evidence"] is not None
    snapshot = _graph_snapshot(harness, thread_id, run_id)
    assert snapshot.next == ("execute",)
    assert snapshot.values["evidence"] == {}
    assert [call["name"] for call in snapshot.values["pending"]] == [
        "sales_summary", "inventory_status",
    ]
    assert harness.planner.calls == [["sales_summary", "inventory_status"]]
    assert [name for name, _ in harness.tools.calls] == ["sales_summary"]
    assert _memory_rows(harness) == {"episodic": [], "semantic": []}

    # Redraws identify the unfinished run, disable a new submission and do not
    # replay the interrupted request.
    before_redraw = {
        "planner": len(harness.planner.calls),
        "tools": len(harness.tools.calls),
        "attempts": len(harness.store.attempt_rows),
        "puts": len(harness.requests("PUT")),
        "resumes": len(harness.requests("POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")),
        "runs": len(harness.store.runs),
    }
    app.run()
    app.run()
    assert not app.exception and not app.error
    assert _submit_button(app).proto.disabled is True
    assert [button.label for button in app.button].count("继续任务") == 1
    assert "这次任务尚未生成报告。继续时会复用已保存的工具结果。" in _all_text(app)
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert before_redraw == {
        "planner": len(harness.planner.calls),
        "tools": len(harness.tools.calls),
        "attempts": len(harness.store.attempt_rows),
        "puts": len(harness.requests("PUT")),
        "resumes": len(harness.requests("POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")),
        "runs": len(harness.store.runs),
    }

    # A real click goes through TestClient to the real resume route.
    _click(app, "继续任务")
    assert not app.exception and not app.error
    resumes = harness.requests("POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")
    assert len(resumes) == 1 and resumes[0]["status"] == 200
    assert len(harness.requests("PUT")) == 1
    assert len(harness.store.runs) == 1
    assert len(_attempts_for(harness, thread_id, run_id)) == 3

    # Same run resumed: the committed sales result is reused, inventory and
    # policy run once, and the data agent is not re-planned.
    assert harness.planner.calls == [
        ["sales_summary", "inventory_status"],
        ["warehouse_policy"],
    ]
    assert [name for name, _ in harness.tools.calls] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    report = _run_row(harness, thread_id, run_id)["report"]
    assert report["task_id"] == run_id
    assert report["status"] == "completed"
    assert report["stop_reason"] == "done"
    assert report["missing_tools"] == []
    assert report["model_calls"] == 2
    assert report["retries"] == 0
    assert report["reused_results"] == 1
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "库存快照", "仓库制度原文",
    ]
    assert [item["evidence_id"] for item in report["evidence"]] == [
        "ev-sales-e2e", "ev-stock-e2e", "ev-policy-e2e",
    ]
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"], step["reused"])
        for step in report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1, True),
        ("inventory_status", "ok", "ok", 1, False),
        ("warehouse_policy", "ok", "ok", 1, False),
    ]
    # Inventory retry is distinct from resume: no tool attempt exceeded 1.
    assert [step["attempt"] for step in report["audit"]] == [1, 1, 1]

    text = _all_text(app)
    assert SALES_TEXT in text and STOCK_TEXT in text and POLICY_TEXT in text
    assert "已完成" in text
    assert "共 3 条审计记录 · 成功 3 · 拒绝 0 · 失败 0 · 其中已确认复用 1 条" in text
    assert "已复用保存结果并纳入报告" in text
    assert "已复用 · 原记录耗时" in text
    assert "第 1 次尝试 · 状态码 正常 · 已复用保存结果 · 原记录耗时" in text
    assert "重试 0 次 · 恢复时复用结果 1 条" in text
    assert "对应报告章节：第 1 节 · 销售汇总" in text

    memory_rows = _memory_rows(harness)
    assert len(memory_rows["episodic"]) == 1
    assert memory_rows["episodic"][0][1] == run_id
    assert memory_rows["semantic"] == []

    # Another redraw after completion is still read-only.
    after_resume = {
        "planner": len(harness.planner.calls),
        "tools": len(harness.tools.calls),
        "attempts": len(harness.store.attempt_rows),
        "puts": len(harness.requests("PUT")),
        "resumes": len(harness.requests("POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")),
    }
    app.run()
    assert not app.exception and not app.error
    assert after_resume == {
        "planner": len(harness.planner.calls),
        "tools": len(harness.tools.calls),
        "attempts": len(harness.store.attempt_rows),
        "puts": len(harness.requests("PUT")),
        "resumes": len(harness.requests("POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")),
    }


def test_same_id_put_and_resume_replay_existing_report_without_replanning_or_memory_write(harness):
    payload = {
        "kind": "overview", "question": REPLAY_QUESTION,
        "day": "2026-06-01", "region": "华东", "sku": "A100",
    }
    thread_response = _api(harness, "POST", "/agent/threads")
    assert thread_response.status_code == 201
    thread_id = thread_response.json()["thread_id"]
    run_id = str(uuid4())

    created = _api(harness, "PUT", f"/agent/threads/{thread_id}/runs/{run_id}", json=payload)
    assert created.status_code == 200
    report = created.json()["report"]
    assert report["status"] == "completed"
    assert report["model_calls"] == 2
    assert report["retries"] == 0
    assert report["reused_results"] == 0
    assert harness.planner.calls == [
        ["sales_summary", "inventory_status"], ["warehouse_policy"],
    ]
    assert [name for name, _ in harness.tools.calls] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert len(_attempts_for(harness, thread_id, run_id)) == 3
    assert _run_row(harness, thread_id, run_id)["model_calls"] == 2

    memory_after_create = _memory_snapshot(harness, thread_id)
    memory_rows_after_create = _memory_rows(harness)
    assert len(memory_after_create["working"]) == 1
    assert len(memory_after_create["episodic"]) == 1
    assert memory_after_create["episodic"][0]["run_id"] == run_id
    assert {
        item["fact_key"]: item["content"] for item in memory_after_create["semantic"]
    } == EXPECTED_SEMANTIC_FACTS
    assert len(memory_rows_after_create["episodic"]) == 1
    assert len(memory_rows_after_create["semantic"]) == 2

    baseline = {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "model_calls": _run_row(harness, thread_id, run_id)["model_calls"],
        "runs": len(harness.store.runs),
    }

    # Same run ID and same payload: replay the stored report only.
    replay = _api(harness, "PUT", f"/agent/threads/{thread_id}/runs/{run_id}", json=payload)
    assert replay.status_code == 200
    assert replay.json()["run_id"] == run_id
    assert replay.json()["report"] == report
    assert _memory_snapshot(harness, thread_id) == memory_after_create
    assert _memory_rows(harness) == memory_rows_after_create
    assert {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "model_calls": _run_row(harness, thread_id, run_id)["model_calls"],
        "runs": len(harness.store.runs),
    } == baseline

    # Repeated resume on a completed run returns the same report without
    # re-planning, re-executing tools or writing memory again.
    resumed = _api(harness, "POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["run_id"] == run_id
    assert resumed.json()["report"] == report
    assert _memory_snapshot(harness, thread_id) == memory_after_create
    assert _memory_rows(harness) == memory_rows_after_create
    assert {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "model_calls": _run_row(harness, thread_id, run_id)["model_calls"],
        "runs": len(harness.store.runs),
    } == baseline

    # Same run ID with a different payload is a contract conflict.
    conflict_payload = {**payload, "question": "异载荷：查询 2026-06-02 华南销售。", "sku": "B200"}
    conflict = _api(harness, "PUT", f"/agent/threads/{thread_id}/runs/{run_id}", json=conflict_payload)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "thread_conflict"
    assert conflict.json()["error"]["message"] == "This run ID already belongs to a different task."
    assert _run_row(harness, thread_id, run_id)["report"] == report
    assert _memory_snapshot(harness, thread_id) == memory_after_create
    assert _memory_rows(harness) == memory_rows_after_create
    assert {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "model_calls": _run_row(harness, thread_id, run_id)["model_calls"],
        "runs": len(harness.store.runs),
    } == baseline

    # Distinguish same-ID replay from a fresh user submission: a new run ID
    # creates a second run and executes the business path again.
    second_run_id = str(uuid4())
    second = _api(
        harness, "PUT", f"/agent/threads/{thread_id}/runs/{second_run_id}",
        json={**payload, "question": NEW_CLICK_QUESTION},
    )
    assert second.status_code == 200
    assert second.json()["run_id"] == second_run_id
    assert second.json()["report"]["task_id"] == second_run_id
    assert len(harness.store.runs) == 2
    assert harness.planner.calls[2:] == [
        ["sales_summary", "inventory_status"], ["warehouse_policy"],
    ]
    assert [name for name, _ in harness.tools.calls[3:]] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert len(_memory_rows(harness)["episodic"]) == 2


def test_unfinished_run_blocks_new_run_cross_identity_resume_rejected_and_user_click_creates_new_id(
    harness, monkeypatch,
):
    interruption = _arm_interruption(monkeypatch, "sales_summary")
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert "HTTP 500" in _error_text(app)

    first_put = harness.requests("PUT")[-1]
    assert first_put["status"] == 500
    thread_id = first_put["path"].split("/")[3]
    run_id = first_put["path"].split("/")[5]
    assert interruption["fired"] == 1
    assert _run_row(harness, thread_id, run_id)["report"] is None

    baseline = {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "runs": len(harness.store.runs),
        "memory": _memory_rows(harness),
    }
    snapshot_before = _graph_snapshot(harness, thread_id, run_id)
    assert snapshot_before.next == ("execute",)
    assert snapshot_before.values["evidence"] == {}

    # A different run ID in the same thread is blocked while the first run is
    # unfinished, and the blocked run ID is not inserted.
    new_run_id = str(uuid4())
    blocked = _api(
        harness, "PUT", f"/agent/threads/{thread_id}/runs/{new_run_id}",
        json={"kind": "overview", "question": NEW_CLICK_QUESTION},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "thread_conflict"
    assert blocked.json()["error"]["message"] == (
        "Resume the active run before starting another task in this thread."
    )
    assert (UUID(thread_id), UUID(new_run_id)) not in harness.store.runs

    # The same unfinished run ID with a different payload also conflicts.
    mismatch = _api(
        harness, "PUT", f"/agent/threads/{thread_id}/runs/{run_id}",
        json={"kind": "overview", "question": NEW_CLICK_QUESTION},
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["message"] == "This run ID already belongs to a different task."

    # Cross-identity resume is rejected and leaves the owner's run untouched.
    foreign = _api(
        harness, "POST", f"/agent/threads/{thread_id}/runs/{run_id}/resume",
        token=VIEWER_TOKEN,
    )
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"
    assert _run_row(harness, thread_id, run_id)["report"] is None
    assert _memory_rows(harness, token=VIEWER_TOKEN, role="viewer") == {
        "episodic": [], "semantic": [],
    }
    assert {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "runs": len(harness.store.runs),
        "memory": _memory_rows(harness),
    } == baseline
    snapshot_after = _graph_snapshot(harness, thread_id, run_id)
    assert snapshot_after.next == snapshot_before.next
    assert snapshot_after.values["evidence"] == snapshot_before.values["evidence"]

    # The owner can still resume the original unfinished run through the UI.
    app.run()
    assert _submit_button(app).proto.disabled is True
    _click(app, "继续任务")
    assert not app.exception and not app.error
    assert _run_row(harness, thread_id, run_id)["report"]["status"] == "completed"
    assert len(harness.store.runs) == 1
    assert len(_memory_rows(harness)["episodic"]) == 1

    # A new user click generates a fresh run ID and executes again; it is not
    # a same-ID replay.
    assert _submit_button(app).proto.disabled is False
    _set_question(app, NEW_CLICK_QUESTION)
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-02")
    next(box for box in app.selectbox if box.label == "区域").select("华南")
    next(box for box in app.selectbox if box.label == "商品").select("B200")
    _click(app, "生成报告")
    assert not app.exception and not app.error

    puts = harness.requests("PUT")
    assert [entry["status"] for entry in puts] == [500, 409, 409, 200]
    assert puts[-1]["path"].split("/")[3] == thread_id
    second_run_id = puts[-1]["path"].split("/")[5]
    assert second_run_id != run_id
    assert next(box for box in app.selectbox if box.label == "会话记录").value == second_run_id
    assert len(harness.store.runs) == 2
    assert _run_row(harness, thread_id, second_run_id)["report"]["task_id"] == second_run_id
    assert _run_row(harness, thread_id, second_run_id)["report"]["status"] == "completed"
    assert harness.planner.calls[2:] == [
        ["sales_summary", "inventory_status"], ["warehouse_policy"],
    ]
    assert [name for name, _ in harness.tools.calls[3:]] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert len(_memory_rows(harness)["episodic"]) == 2
    text = _all_text(app)
    assert "2026-06-02 华南：4 笔订单，共 11 件，销售额 ¥2,380.00。" in text
    assert "B200 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。" in text
    assert POLICY_TEXT in text
