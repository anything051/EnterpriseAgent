"""EA-046: workbench read-only reconciliation when a PUT outcome is unknown.

Reuses the EA-043/EA-045 in-process FastAPI TestClient harness, real
EnterpriseAgent routes, real SessionService and the real LangGraph graph.
Faults are injected only at the httpx client boundary: a PUT can be dropped
before reaching the server, dropped after the server committed, or the
follow-up run-list read can fail. The workbench itself only performs
read-only GET reconciliation and never automatically re-submits or resumes.
"""

from __future__ import annotations

from copy import deepcopy

from fastapi.testclient import TestClient
import httpx
import json
import pytest

from test_workbench_api import (
    ANALYST_TOKEN, POLICY_TEXT, SALES_TEXT, STOCK_TEXT, VIEWER_TOKEN,
    WorkbenchHarness, _FakeRedisFactory, _all_text, _click, _json_objects,
    _select, _set_question,
)
from test_workbench_resume import (
    NEW_CLICK_QUESTION, _arm_interruption, _attempts_for, _error_text,
    _login_overview, _memory_rows, _run_row, _submit_button,
)

ENDPOINT = "http://workbench-e2e.test"
FIRST_SALES_TEXT = "2026-06-02 华南：4 笔订单，共 11 件，销售额 ¥2,380.00。"
B200_STOCK_TEXT = "B200 在库 24 件，预留 7 件，可用 17 件，安全库存 10 件。"
OVERVIEW_QUESTION = "结果不明：核对 2026-06-01 华东销售、A100 库存与盘点差异制度。"
OLD_ROUND_QUESTION = "历史轮：核对 2026-06-01 华东销售、A100 库存与盘点差异制度。"


class _FaultInjector:
    """Client-boundary faults for PUT responses and run-list reads."""

    def __init__(self, harness: WorkbenchHarness):
        self.harness = harness
        self.put_mode = "pass"
        self.put_error = httpx.ReadTimeout("synthetic lost PUT response")
        self.put_corrupt_body: bytes | None = None
        self.get_runs_error: Exception | None = None
        self.get_runs_override: httpx.Response | None = None
        self.put_attempts: list[dict] = []
        self.resume_attempts: list[dict] = []
        self.get_runs_attempts: list[dict] = []

    def install(self, monkeypatch) -> "_FaultInjector":
        previous = httpx.Client.request

        def request(client, method, url, **kwargs):
            text = str(url)
            path = text[len(ENDPOINT):] if text.startswith(ENDPOINT) else text
            if method == "PUT" and path.startswith("/agent/threads/"):
                self.put_attempts.append({"path": path, "json": kwargs.get("json")})
                if self.put_mode == "commit_then_raise":
                    previous(client, method, url, **kwargs)
                    raise self.put_error
                if self.put_mode == "commit_then_corrupt":
                    previous(client, method, url, **kwargs)
                    return httpx.Response(
                        200,
                        content=self.put_corrupt_body or b"",
                        headers={"content-type": "application/json"},
                    )
                if self.put_mode == "raise":
                    self.harness.http_log.append({
                        "method": method, "path": path, "status": None,
                        "json": kwargs.get("json"), "params": None,
                    })
                    raise self.put_error
                return previous(client, method, url, **kwargs)
            if method == "POST" and path.endswith("/resume"):
                self.resume_attempts.append({"path": path})
                return previous(client, method, url, **kwargs)
            if method == "GET" and path.startswith("/agent/threads/") and path.endswith("/runs"):
                self.get_runs_attempts.append({"path": path})
                if self.get_runs_override is not None:
                    return self.get_runs_override
                if self.get_runs_error is not None:
                    self.harness.http_log.append({
                        "method": method, "path": path, "status": None,
                        "json": None, "params": kwargs.get("params"),
                    })
                    raise self.get_runs_error
                return previous(client, method, url, **kwargs)
            return previous(client, method, url, **kwargs)

        monkeypatch.setattr(httpx.Client, "request", request)
        return self


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = WorkbenchHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _snapshot(harness: WorkbenchHarness, injector: _FaultInjector) -> dict:
    return {
        "planner": [list(call) for call in harness.planner.calls],
        "tools": [list(call) for call in harness.tools.calls],
        "attempts": len(harness.store.attempt_rows),
        "runs": len(harness.store.runs),
        "memory": _memory_rows(harness),
        "puts": len(injector.put_attempts),
        "resumes": len(injector.resume_attempts),
    }


def _labels(app) -> list[str]:
    return [button.label for button in app.button]


def _real_runs(harness: WorkbenchHarness, thread_id: str) -> list[dict]:
    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs",
        headers={"Authorization": f"Bearer {ANALYST_TOKEN}"},
    )
    assert response.status_code == 200
    return response.json()


def _mutate_missing_report(runs: list[dict]) -> None:
    runs[0].pop("report")


def _mutate_empty_task(runs: list[dict]) -> None:
    runs[0]["task"] = {}


def _mutate_unknown_task_kind(runs: list[dict]) -> None:
    runs[0]["task"]["kind"] = "unknown"


def _mutate_empty_report(runs: list[dict]) -> None:
    runs[0]["report"] = {}


def _mutate_wrong_owner_report(runs: list[dict]) -> None:
    task_id = runs[0]["report"]["task_id"]
    runs[0]["report"]["task_id"] = task_id[:-1] + ("0" if task_id[-1] != "0" else "1")


def _mutate_duplicate_run_id(runs: list[dict]) -> None:
    runs.append(deepcopy(runs[0]))


def test_put_unknown_not_committed_stays_uncertain_refresh_and_safe_exit(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "raise"

    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 1
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    text = _all_text(app)
    assert "本次提交核对" in text
    assert "提交结果未确认" in text
    assert "刷新核对" in _labels(app)
    assert "放弃本次提交" in _labels(app)
    assert len(harness.requests("POST", "/agent/threads")) == 1
    assert _snapshot(harness, injector) == {
        "planner": [], "tools": [], "attempts": 0, "runs": 0,
        "memory": {"episodic": [], "semantic": []}, "puts": 1, "resumes": 0,
    }

    app.run()
    assert not app.exception and not app.error
    assert "尚未在服务端找到本次提交记录，结果仍不确定" in _all_text(app)
    assert _submit_button(app).proto.disabled is True
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0

    gets_before = len(injector.get_runs_attempts)
    _click(app, "刷新核对")
    assert not app.exception and not app.error
    _click(app, "刷新核对")
    assert not app.exception and not app.error
    assert len(injector.get_runs_attempts) >= gets_before + 2
    assert _snapshot(harness, injector) == {
        "planner": [], "tools": [], "attempts": 0, "runs": 0,
        "memory": {"episodic": [], "semantic": []}, "puts": 1, "resumes": 0,
    }
    assert "尚未在服务端找到本次提交记录" in _all_text(app)

    _click(app, "放弃本次提交")
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert _submit_button(app).proto.disabled is False
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 0

    injector.put_mode = "pass"
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 2
    assert len(harness.store.runs) == 1
    assert len(_memory_rows(harness)["episodic"]) == 1
    assert SALES_TEXT in _all_text(app)


def test_put_unknown_committed_incomplete_blocks_new_submit_until_user_resumes(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    interruption = _arm_interruption(monkeypatch, "sales_summary")
    injector.put_mode = "commit_then_raise"

    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    assert interruption["fired"] == 1
    assert len(injector.put_attempts) == 1
    thread_id = injector.put_attempts[0]["path"].split("/")[3]
    run_id = injector.put_attempts[0]["path"].split("/")[5]
    assert _run_row(harness, thread_id, run_id)["report"] is None
    assert len(_attempts_for(harness, thread_id, run_id)) == 1
    baseline = _snapshot(harness, injector)
    assert baseline["puts"] == 1 and baseline["resumes"] == 0
    assert baseline["runs"] == 1 and baseline["attempts"] == 1
    assert len(baseline["planner"]) == 1 and len(baseline["tools"]) == 1
    assert baseline["memory"] == {"episodic": [], "semantic": []}

    app.run()
    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "本次提交已在服务端创建但尚未完成" in text
    assert "已禁止新提交" in text
    assert _submit_button(app).proto.disabled is True
    assert _labels(app).count("继续任务") == 1
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert _snapshot(harness, injector) == baseline

    _click(app, "继续任务")
    assert not app.exception and not app.error
    assert len(injector.resume_attempts) == 1
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1
    report = _run_row(harness, thread_id, run_id)["report"]
    assert report["status"] == "completed"
    assert report["reused_results"] == 1
    assert harness.planner.calls == [
        ["sales_summary", "inventory_status"],
        ["warehouse_policy"],
    ]
    assert [name for name, _ in harness.tools.calls] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert len(_attempts_for(harness, thread_id, run_id)) == 3
    assert len(_memory_rows(harness)["episodic"]) == 1
    assert SALES_TEXT in _all_text(app) and STOCK_TEXT in _all_text(app)


def test_put_unknown_committed_completed_locates_original_report_without_new_run(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    app = harness.open_app()
    _login_overview(app, OLD_ROUND_QUESTION)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(harness.store.runs) == 1
    thread_id = injector.put_attempts[0]["path"].split("/")[3]
    old_run_id = injector.put_attempts[0]["path"].split("/")[5]
    assert SALES_TEXT in _all_text(app) and STOCK_TEXT in _all_text(app)

    injector.put_mode = "commit_then_raise"
    _set_question(app, NEW_CLICK_QUESTION)
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-02")
    next(box for box in app.selectbox if box.label == "区域").select("华南")
    next(box for box in app.selectbox if box.label == "商品").select("B200")
    _click(app, "生成报告")
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    assert len(injector.put_attempts) == 2
    new_run_id = injector.put_attempts[-1]["path"].split("/")[5]
    assert new_run_id != old_run_id
    assert len(harness.store.runs) == 2
    assert _run_row(harness, thread_id, new_run_id)["report"]["status"] == "completed"
    baseline = _snapshot(harness, injector)
    assert len(baseline["planner"]) == 4 and len(baseline["tools"]) == 6
    assert baseline["attempts"] == 6 and baseline["runs"] == 2
    assert len(baseline["memory"]["episodic"]) == 2

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == new_run_id
    assert FIRST_SALES_TEXT in text
    assert B200_STOCK_TEXT in text
    assert POLICY_TEXT in text
    assert SALES_TEXT not in text
    assert STOCK_TEXT not in text
    assert _snapshot(harness, injector) == baseline

    app.run()
    assert not app.exception and not app.error
    assert _snapshot(harness, injector) == baseline

    injector.put_mode = "pass"
    _set_question(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 3
    assert len(harness.store.runs) == 3
    assert len(_memory_rows(harness)["episodic"]) == 3


def test_reconcile_failure_stays_uncertain_with_safe_exit_and_new_thread_path(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 0

    injector.get_runs_error = httpx.ReadTimeout("synthetic runs read timeout")
    app.run()
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    text = _all_text(app)
    assert "读取服务端运行记录失败，提交结果仍不确定" in text
    assert "刷新核对" in _labels(app)
    assert "放弃本次提交" in _labels(app)
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 0

    gets_before = len(injector.get_runs_attempts)
    _click(app, "刷新核对")
    assert not app.exception
    assert len(injector.get_runs_attempts) >= gets_before + 1
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 0
    assert "读取服务端运行记录失败" in _all_text(app)

    injector.get_runs_error = None
    _click(app, "刷新核对")
    assert not app.exception and not app.error
    assert "尚未在服务端找到本次提交记录" in _all_text(app)
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 0

    _click(app, "新建会话")
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert _submit_button(app).proto.disabled is False
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 0
    assert len(harness.store.threads) == 2


def test_put_unknown_never_shows_old_report_as_current_round(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    app = harness.open_app()
    _login_overview(app, OLD_ROUND_QUESTION)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert SALES_TEXT in _all_text(app) and STOCK_TEXT in _all_text(app)
    assert len(harness.store.runs) == 1

    injector.put_mode = "raise"
    _set_question(app, NEW_CLICK_QUESTION)
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-02")
    next(box for box in app.selectbox if box.label == "区域").select("华南")
    next(box for box in app.selectbox if box.label == "商品").select("B200")
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 2

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "尚未在服务端找到本次提交记录" in text
    assert SALES_TEXT not in text
    assert STOCK_TEXT not in text
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert _submit_button(app).proto.disabled is True
    assert len(injector.put_attempts) == 2
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1

    _click(app, "放弃本次提交")
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert SALES_TEXT in _all_text(app)
    assert len(injector.put_attempts) == 2
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1


def test_put_unknown_pending_state_cleared_on_identity_and_thread_switch_without_leak(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    app = harness.open_app()
    _login_overview(app, OLD_ROUND_QUESTION)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    thread_a = injector.put_attempts[0]["path"].split("/")[3]
    assert len(harness.store.runs) == 1
    assert SALES_TEXT in _all_text(app)

    _click(app, "新建会话")
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "当前会话").value != thread_a
    thread_b = next(box for box in app.selectbox if box.label == "当前会话").value

    injector.put_mode = "raise"
    _set_question(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 2
    app.run()
    assert not app.exception and not app.error
    pending_run = injector.put_attempts[-1]["path"].split("/")[5]
    short_run = pending_run[:8]
    assert "尚未在服务端找到本次提交记录" in _all_text(app)
    assert short_run in _all_text(app)

    next(box for box in app.selectbox if box.label == "当前会话").select(thread_a).run()
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert short_run not in _all_text(app)
    assert SALES_TEXT in _all_text(app)
    assert len(injector.put_attempts) == 2
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1

    next(box for box in app.selectbox if box.label == "当前会话").select(thread_b).run()
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert short_run not in _all_text(app)
    assert _submit_button(app).proto.disabled is False
    assert len(injector.put_attempts) == 2
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1

    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 3
    app.run()
    assert not app.exception and not app.error
    pending_run_two = injector.put_attempts[-1]["path"].split("/")[5]
    short_run_two = pending_run_two[:8]
    assert short_run_two in _all_text(app)
    assert "尚未在服务端找到本次提交记录" in _all_text(app)

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "本次提交核对" not in viewer_text
    assert short_run_two not in viewer_text
    assert SALES_TEXT not in viewer_text
    assert STOCK_TEXT not in viewer_text
    assert len(injector.put_attempts) == 3
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored = _all_text(app)
    assert "本次提交核对" not in restored
    assert short_run_two not in restored
    assert _submit_button(app).proto.disabled is False
    assert len(injector.put_attempts) == 3
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1


def test_error_page_direct_reclick_does_not_consume_stale_submit(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 0
    assert _submit_button(app).proto.disabled is False

    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 0
    text = _all_text(app)
    assert "尚未在服务端找到本次提交记录" in text
    assert "放弃本次提交仅停止本地核对" in text
    assert "不能取消服务端" in text
    assert "可能产生重复" in text
    assert _submit_button(app).proto.disabled is True

    injector.put_mode = "pass"
    _click(app, "放弃本次提交")
    assert not app.exception and not app.error
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 2
    assert len(harness.store.runs) == 1
    assert SALES_TEXT in _all_text(app)


def test_error_page_direct_reclick_after_completed_reconcile_waits_for_explicit_resubmit(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "commit_then_raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1
    run_id = injector.put_attempts[0]["path"].split("/")[5]

    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1
    text = _all_text(app)
    assert "已忽略核对前触发的旧提交事件" in text
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert SALES_TEXT in text and STOCK_TEXT in text

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "本次提交核对" not in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1

    injector.put_mode = "pass"
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert len(injector.put_attempts) == 2
    assert len(harness.store.runs) == 2
    assert len(_memory_rows(harness)["episodic"]) == 2


def test_completed_pending_locates_once_without_overriding_memory_source(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    app = harness.open_app()
    _login_overview(app, OLD_ROUND_QUESTION)
    _click(app, "生成报告")
    assert not app.exception and not app.error
    thread_id = injector.put_attempts[0]["path"].split("/")[3]
    run_a = injector.put_attempts[0]["path"].split("/")[5]
    assert SALES_TEXT in _all_text(app) and STOCK_TEXT in _all_text(app)

    injector.put_mode = "commit_then_raise"
    _set_question(app, NEW_CLICK_QUESTION)
    next(box for box in app.selectbox if box.label == "销售日期").select("2026-06-02")
    next(box for box in app.selectbox if box.label == "区域").select("华南")
    next(box for box in app.selectbox if box.label == "商品").select("B200")
    _click(app, "生成报告")
    assert not app.exception
    assert "暂时无法连接 EnterpriseAgent API。" in _error_text(app)
    run_b = injector.put_attempts[-1]["path"].split("/")[5]
    assert run_b != run_a

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_b
    assert FIRST_SALES_TEXT in text and B200_STOCK_TEXT in text
    assert SALES_TEXT not in text and STOCK_TEXT not in text

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    episodic_run_ids = [row[1] for row in _memory_rows(harness)["episodic"]]
    assert set(episodic_run_ids) == {run_a, run_b}
    response = harness.client.get(
        "/agent/memories",
        params={"include_inactive": "true", "thread_id": thread_id},
        headers={"Authorization": f"Bearer {ANALYST_TOKEN}"},
    )
    assert response.status_code == 200
    memory_payload = response.json()
    ordered_runs = [
        item.get("run_id")
        for tier in ("working", "episodic", "semantic")
        for item in memory_payload.get(tier, [])
        if item.get("run_id") in {run_a, run_b}
    ]
    assert set(ordered_runs) == {run_a, run_b}
    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) == len(ordered_runs)
    locate_buttons[ordered_runs.index(run_a)].click().run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_a
    assert SALES_TEXT in text and STOCK_TEXT in text
    report_json = "\n".join(json.dumps(obj, ensure_ascii=False) for obj in _json_objects(app))
    assert "2026-06-01" in report_json and "A100" in report_json
    assert "2026-06-02" not in report_json and "B200" not in report_json

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_a
    assert SALES_TEXT in text and STOCK_TEXT in text
    report_json = "\n".join(json.dumps(obj, ensure_ascii=False) for obj in _json_objects(app))
    assert "2026-06-01" in report_json and "A100" in report_json
    assert "2026-06-02" not in report_json and "B200" not in report_json
    assert len(injector.put_attempts) == 2
    assert len(harness.store.runs) == 2
    assert len(injector.resume_attempts) == 0


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"", "空响应"),
        (b'{"run_id": ', "无法解析"),
    ],
)
def test_put_real_route_completed_with_corrupted_response_reconciles(
    harness, monkeypatch, body, expected,
):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "commit_then_corrupt"
    injector.put_corrupt_body = body
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert expected in _error_text(app)
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1
    assert len(harness.store.attempt_rows) == 3
    assert len(harness.planner.calls) == 2
    assert len(harness.tools.calls) == 3
    assert len(_memory_rows(harness)["episodic"]) == 1
    run_id = injector.put_attempts[0]["path"].split("/")[5]
    text = _all_text(app)
    assert "提交结果未确认" in text
    assert "刷新核对" in _labels(app)
    assert "放弃本次提交" in _labels(app)
    assert SALES_TEXT not in text and STOCK_TEXT not in text

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert SALES_TEXT in text and STOCK_TEXT in text
    assert len(injector.put_attempts) == 1
    assert len(injector.resume_attempts) == 0
    assert len(harness.store.runs) == 1
    assert len(harness.store.attempt_rows) == 3
    assert len(harness.planner.calls) == 2
    assert len(harness.tools.calls) == 3
    assert len(_memory_rows(harness)["episodic"]) == 1


def test_reconcile_invalid_read_stays_uncertain_and_recovers(harness, monkeypatch):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "commit_then_raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1
    run_id = injector.put_attempts[0]["path"].split("/")[5]
    payload = injector.put_attempts[0]["json"]
    baseline = _snapshot(harness, injector)

    injector.get_runs_override = httpx.Response(
        200, content=b"", headers={"content-type": "application/json"},
    )
    app.run()
    assert not app.exception
    assert "空响应" in _error_text(app)
    text = _all_text(app)
    assert "读取服务端运行记录失败，提交结果仍不确定" in text
    assert "刷新核对" in _labels(app)
    assert "放弃本次提交" in _labels(app)
    assert SALES_TEXT not in text and STOCK_TEXT not in text
    assert _snapshot(harness, injector) == baseline

    injector.get_runs_override = httpx.Response(200, json={"runs": []})
    _click(app, "刷新核对")
    assert not app.exception
    assert "服务端运行记录格式无法确认" in _error_text(app)
    text = _all_text(app)
    assert "读取服务端运行记录失败，提交结果仍不确定" in text
    assert SALES_TEXT not in text and STOCK_TEXT not in text
    assert _snapshot(harness, injector) == baseline

    injector.get_runs_override = httpx.Response(200, json=[{
        "run_id": run_id,
        "task": payload,
        "started_at": "2026-06-01T00:00:00+00:00",
        "report": "corrupted-report",
    }])
    _click(app, "刷新核对")
    assert not app.exception
    assert "服务端运行记录格式无法确认" in _error_text(app)
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告" not in text
    assert SALES_TEXT not in text and STOCK_TEXT not in text
    assert _snapshot(harness, injector) == baseline

    injector.get_runs_override = None
    _click(app, "刷新核对")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert SALES_TEXT in text and STOCK_TEXT in text
    assert _snapshot(harness, injector) == baseline


def test_valid_run_rows_distinguishes_missing_report_from_explicit_null():
    pytest.importorskip("streamlit")
    from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

    row = {
        "run_id": "run-explicit-null",
        "task": {"kind": "overview"},
        "report": None,
    }
    assert workbench_ui._valid_run_rows([row]) == [row]

    missing = dict(row)
    missing.pop("report")
    assert workbench_ui._valid_run_rows([missing]) is None

    completed = {
        **row,
        "report": {
            "task_id": row["run_id"],
            "status": "completed",
            "stop_reason": "done",
            "sections": [],
            "evidence": [],
            "missing_tools": [],
            "audit": [],
            "model_calls": 0,
            "dropped_calls": 0,
            "elapsed_ms": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "agent_steps": [],
            "retries": 0,
            "reused_results": 0,
        },
    }
    assert workbench_ui._valid_run_rows([completed]) == [completed]

    bad_day = deepcopy(completed)
    bad_day["task"]["day"] = []
    assert workbench_ui._valid_run_rows([bad_day]) is None

    bad_status = deepcopy(completed)
    bad_status["report"]["status"] = []
    assert workbench_ui._valid_run_rows([bad_status]) is None


@pytest.mark.parametrize(
    "mutate",
    [
        _mutate_missing_report,
        _mutate_empty_task,
        _mutate_unknown_task_kind,
        _mutate_empty_report,
        _mutate_wrong_owner_report,
        _mutate_duplicate_run_id,
    ],
    ids=[
        "missing-report",
        "empty-task",
        "unknown-task-kind",
        "empty-report",
        "wrong-owner-report",
        "duplicate-run-id",
    ],
)
def test_reconcile_rejects_mutated_real_read_and_recovers_once(
    harness, monkeypatch, mutate,
):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "commit_then_raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert len(injector.put_attempts) == 1
    assert len(harness.store.runs) == 1
    thread_id = injector.put_attempts[0]["path"].split("/")[3]
    run_id = injector.put_attempts[0]["path"].split("/")[5]
    baseline = _snapshot(harness, injector)
    baseline_thread_posts = len(harness.requests("POST", "/agent/threads"))
    baseline_memory_gets = len(harness.requests("GET", "/agent/memories"))

    runs = _real_runs(harness, thread_id)
    assert len(runs) == 1 and runs[0]["run_id"] == run_id
    mutate(runs)
    injector.get_runs_override = httpx.Response(200, json=runs)

    for _ in range(2):
        app.run() if _ == 0 else _click(app, "刷新核对")
        assert not app.exception
        assert "服务端运行记录格式无法确认" in _error_text(app)
        text = _all_text(app)
        assert "读取服务端运行记录失败，提交结果仍不确定" in text
        assert "刷新核对" in _labels(app)
        assert "放弃本次提交" in _labels(app)
        assert "继续任务" not in _labels(app)
        assert "生成报告" not in _labels(app)
        assert SALES_TEXT not in text and STOCK_TEXT not in text
        assert _snapshot(harness, injector) == baseline
        assert len(harness.requests("POST", "/agent/threads")) == baseline_thread_posts
        assert len(harness.requests("GET", "/agent/memories")) == baseline_memory_gets

    injector.get_runs_override = None
    _click(app, "刷新核对")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已核对到本次提交在服务端生成的报告，未新建运行。" in text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert SALES_TEXT in text and STOCK_TEXT in text
    assert _snapshot(harness, injector) == baseline
    assert len(harness.requests("POST", "/agent/threads")) == baseline_thread_posts
    assert len(harness.requests("GET", "/agent/memories")) == baseline_memory_gets

    app.run()
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert SALES_TEXT in _all_text(app) and STOCK_TEXT in _all_text(app)
    assert _snapshot(harness, injector) == baseline


@pytest.mark.parametrize(
    ("status", "stop_reason", "expected"),
    [
        ("partial", "missing_evidence", "已取得部分结果"),
        ("denied", "permission_denied", "当前角色无权执行"),
    ],
)
def test_reconcile_displays_actual_terminal_report_status(
    harness, monkeypatch, status, stop_reason, expected,
):
    injector = _FaultInjector(harness).install(monkeypatch)
    injector.put_mode = "commit_then_raise"
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    thread_id = injector.put_attempts[0]["path"].split("/")[3]
    run_id = injector.put_attempts[0]["path"].split("/")[5]
    baseline = _snapshot(harness, injector)

    runs = _real_runs(harness, thread_id)
    runs[0]["report"]["status"] = status
    runs[0]["report"]["stop_reason"] = stop_reason
    injector.get_runs_override = httpx.Response(200, json=runs)

    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert f"实际状态：{expected}" in text
    assert expected in text
    assert "已完成" not in text
    assert "刷新核对" not in _labels(app)
    assert "继续任务" not in _labels(app)
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert _snapshot(harness, injector) == baseline

    app.run()
    assert not app.exception and not app.error
    assert "本次提交核对" not in _all_text(app)
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert _snapshot(harness, injector) == baseline
