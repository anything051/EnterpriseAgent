"""EA-097: read-only requery guidance for overview partial reports missing inventory."""

from __future__ import annotations

import copy

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_comparison_rehearsal import (
    SOUTH_OVERVIEW_QUESTION,
    _select_record,
    _submit,
)
from test_demo_rehearsal import _select_option, _work_snapshot
from test_memory_report_status import (
    _expected_window,
    _window_requests,
)
from test_requery_comparison import (
    RequeryHarness,
    _open_analyst,
    _runs,
)
from test_workbench_api import (
    _FakeRedisFactory,
    _all_text,
    _select,
)
from test_workbench_memory import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _enter_token,
    _open_app,
    _report,
)


def _overview_task(**overrides) -> dict:
    task = {
        "kind": "overview",
        "question": "原始问题不得回显",
        "day": "2026-06-02",
        "region": "华南",
        "sku": "C300",
    }
    task.update(overrides)
    return task


def _partial_inventory_report(task_id: str = "run-partial") -> dict:
    report = _report(task_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["inventory_status"],
        "sections": [{
            "title": "销售汇总",
            "text": "2026-06-02 华南：1 笔订单，共 6 件，销售额 ¥480.00。",
            "evidence_id": "ev-sales",
        }],
        "evidence": [{
            "source_type": "sql",
            "evidence_id": "ev-sales",
            "data": {"order_count": 1, "units": 6, "revenue_cents": 48000},
        }],
        "audit": [
            {
                "tool": "sales_summary", "status": "ok", "code": "ok",
                "attempt": 1, "evidence_id": "ev-sales", "reused": False,
                "execution_key": "exec-sales", "call_id": "call-sales",
            },
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 1, "evidence_id": None,
                "reused": False, "execution_key": "exec-inventory",
                "call_id": "call-inventory",
            },
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 2, "evidence_id": None,
                "reused": False, "execution_key": "exec-inventory",
                "call_id": "call-inventory",
            },
        ],
        "retries": 1,
        "reused_results": 0,
    })
    return report


def _expected_c300_notice() -> str:
    return workbench_ui.INVENTORY_REQUERY_NOTICE_TEMPLATE.format(
        day="2026-06-02", region="华南", sku="C300",
    )


def _captions(app) -> list[str]:
    return [str(caption.value) for caption in app.caption]


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = RequeryHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def test_inventory_requery_notice_positive_is_scoped_and_safe():
    notice = workbench_ui._inventory_requery_notice(
        _partial_inventory_report(), _overview_task(), role="analyst",
    )
    assert notice == _expected_c300_notice()
    for phrase in (
        "2026-06-02 华南", "C300", "独立商品快照", "只筛选销售汇总",
        "先核对本会话已有记录", "避免重复提交", "手动核对",
        "生成报告", "新建运行", "旧报告保留", "只读",
        "不代表当前库存服务已恢复或发生故障",
        "不代表表单已回填或已有后续成功运行",
    ):
        assert phrase in notice
    for hidden in (
        "原始问题不得回显", "run-partial", "ev-sales",
        "inventory_timeout", "sales_summary",
    ):
        assert hidden not in notice


@pytest.mark.parametrize("role", ["", "viewer", "admin", "analyst "])
def test_inventory_requery_notice_requires_analyst_role(role):
    assert workbench_ui._inventory_requery_notice(
        _partial_inventory_report(), _overview_task(), role=role,
    ) is None


@pytest.mark.parametrize("status", ["completed", "denied", "incomplete", "unknown"])
def test_inventory_requery_notice_hides_non_partial_statuses(status):
    report = _partial_inventory_report()
    report["status"] = status
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


def test_inventory_requery_notice_hides_missing_report():
    assert workbench_ui._inventory_requery_notice(
        None, _overview_task(), role="analyst",
    ) is None
    assert workbench_ui._inventory_requery_notice(
        "not-a-report", _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize("missing_tools", [
    [],
    ["sales_summary"],
    ["inventory_status", "sales_summary"],
    ["inventory_status", "inventory_status"],
    ["secret-tool"],
    "inventory_status",
    None,
])
def test_inventory_requery_notice_requires_inventory_as_only_missing_tool(missing_tools):
    report = _partial_inventory_report()
    report["missing_tools"] = missing_tools
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize("task", [
    None,
    "not-a-task",
    _overview_task(kind="sales"),
    _overview_task(kind="inventory"),
    _overview_task(kind="unknown"),
    _overview_task(day="2026-06-03"),
    _overview_task(region="华北"),
    _overview_task(sku="D400"),
    _overview_task(question=""),
    {key: value for key, value in _overview_task().items() if key != "day"},
    {key: value for key, value in _overview_task().items() if key != "region"},
    {key: value for key, value in _overview_task().items() if key != "sku"},
    _overview_task(extra_field="未知字段"),
])
def test_inventory_requery_notice_rejects_unknown_or_incomplete_task(task):
    assert workbench_ui._inventory_requery_notice(
        _partial_inventory_report(), task, role="analyst",
    ) is None


@pytest.mark.parametrize("audit", [
    [],
    [{"tool": "sales_summary", "status": "ok", "code": "ok"}],
    [{"tool": "inventory_status", "status": "ok", "code": "ok", "evidence_id": "ev-stock"}],
    [{"tool": "inventory_status", "status": "rejected", "code": "permission_denied"}],
    [{"tool": "inventory_status", "status": "failed", "code": "inventory_unavailable"}],
    [{"tool": "inventory_status", "status": "failed", "code": "unknown"}],
    [{"tool": "inventory_status", "status": "failed", "code": "inventory_timeout", "evidence_id": "ev-stock"}],
    [{"tool": "inventory_status", "status": "unknown", "code": "inventory_timeout"}],
    [{"tool": "inventory_status", "status": "failed"}],
    [{"tool": "secret-tool", "status": "ok", "code": "ok"}],
    ["not-a-step"],
    [
        {"tool": "inventory_status", "status": "failed", "code": "inventory_timeout"},
        {"tool": "inventory_status", "status": "ok", "code": "ok", "evidence_id": "ev-stock"},
    ],
])
def test_inventory_requery_notice_hides_ambiguous_audit(audit):
    report = _partial_inventory_report()
    report["audit"] = audit
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


def _inventory_step(attempt, **overrides) -> dict:
    step = {
        "tool": "inventory_status", "status": "failed",
        "code": "inventory_timeout", "attempt": attempt,
        "evidence_id": None, "reused": False,
        "execution_key": "exec-inventory", "call_id": "call-inventory",
    }
    step.update(overrides)
    return step


def _sales_step() -> dict:
    return {
        "tool": "sales_summary", "status": "ok", "code": "ok",
        "attempt": 1, "evidence_id": "ev-sales", "reused": False,
        "execution_key": "exec-sales", "call_id": "call-sales",
    }


@pytest.mark.parametrize(("audit", "retries"), [
    ([_sales_step(), _inventory_step(1)], 0),
    ([_sales_step(), _inventory_step(1), _inventory_step(2), _inventory_step(3)], 2),
    ([_sales_step(), _inventory_step(1), _inventory_step(1)], 1),
    ([_sales_step(), _inventory_step(2), _inventory_step(1)], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(3)], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2, execution_key="other-key")], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2, call_id="other-call")], 1),
    ([_sales_step(), _inventory_step(1, execution_key=""), _inventory_step(2, execution_key="")], 1),
    ([_sales_step(), _inventory_step(1, call_id="   "), _inventory_step(2, call_id="   ")], 1),
    ([_sales_step(), _inventory_step(1, execution_key=None), _inventory_step(2, execution_key=None)], 1),
    ([_sales_step(), _inventory_step(1, call_id=None), _inventory_step(2, call_id=None)], 1),
    ([_sales_step(), _inventory_step(1, reused=True), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2, reused=True)], 1),
    ([_sales_step(), _inventory_step(1, reused="false"), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2, reused=None)], 1),
    ([_sales_step(), _inventory_step(True), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step("1"), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step(0), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step(None), _inventory_step(2)], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2), _inventory_step(3, status="ok", code="ok")], 1),
    ([_sales_step(), _inventory_step(1), _inventory_step(2, evidence_id="ev-stock")], 1),
    ([_sales_step(), _inventory_step(1), "not-a-step"], 1),
])
def test_inventory_requery_notice_rejects_untrusted_inventory_retry_shape(audit, retries):
    report = _partial_inventory_report()
    report["audit"] = audit
    report["retries"] = retries
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize(("field", "value"), [
    ("status", ["failed"]),
    ("status", {"value": "failed"}),
    ("tool", ["inventory_status"]),
    ("tool", {"value": "inventory_status"}),
    ("code", ["inventory_timeout"]),
    ("code", {"value": "inventory_timeout"}),
])
def test_inventory_requery_notice_rejects_non_string_audit_fields(field, value):
    report = _partial_inventory_report()
    bad = _inventory_step(2)
    bad[field] = value
    report["audit"] = [_sales_step(), _inventory_step(1), bad]
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None

    sales_report = _partial_inventory_report()
    bad_sales = _sales_step()
    bad_sales[field] = value
    sales_report["audit"] = [bad_sales, _inventory_step(1), _inventory_step(2)]
    assert workbench_ui._inventory_requery_notice(
        sales_report, _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize("stop_reason", [
    "permission_denied", "done", "time_budget", "call_budget",
    "no_tool_calls", "", None, 123, ["missing_evidence"],
])
def test_inventory_requery_notice_rejects_conflicting_stop_reason(stop_reason):
    report = _partial_inventory_report()
    report["stop_reason"] = stop_reason
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize(("field", "value"), [
    ("retries", 0), ("retries", 2), ("retries", True), ("retries", "1"),
    ("retries", None), ("retries", 1.0),
    ("reused_results", 1), ("reused_results", True), ("reused_results", "0"),
    ("reused_results", None),
])
def test_inventory_requery_notice_rejects_conflicting_retry_counts(field, value):
    report = _partial_inventory_report()
    report[field] = value
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


@pytest.mark.parametrize("sections", [
    None,
    "not-sections",
    ["not-a-section"],
    [{"title": "库存快照", "text": "C300 在库 11 件。", "evidence_id": "ev-sales"}],
    [{"title": "销售汇总", "text": "安全库存 9 件。", "evidence_id": "ev-sales"}],
    [{"title": "销售汇总", "text": "C300 在库 11 件。", "evidence_id": "ev-sales"}],
    [{"title": "销售汇总", "text": "销售额 ¥480.00。", "evidence_id": "ev-missing"}],
    [{"title": "销售汇总", "text": "销售额 ¥480.00。"}],
    [{"title": "销售汇总", "text": "销售额 ¥480.00。", "evidence_id": "ev-sales"},
     {"title": "库存快照", "text": "C300 在库 11 件。", "evidence_id": "ev-sales"}],
])
def test_inventory_requery_notice_rejects_inventory_section_conflict(sections):
    report = _partial_inventory_report()
    report["sections"] = sections
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


def test_inventory_requery_notice_accepts_policy_section_and_step():
    report = _partial_inventory_report()
    report["sections"].append({
        "title": "仓库制度原文",
        "text": "盘点差异须在 24 小时内登记。",
        "evidence_id": "ev-policy",
    })
    report["evidence"].append({
        "source_type": "document",
        "evidence_id": "ev-policy",
        "data": {"document": {"content": "盘点差异须在 24 小时内登记。"}},
    })
    report["audit"].insert(1, {
        "tool": "warehouse_policy", "status": "ok", "code": "ok",
        "attempt": 1, "evidence_id": "ev-policy", "reused": False,
        "execution_key": "exec-policy", "call_id": "call-policy",
    })
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) == _expected_c300_notice()


@pytest.mark.parametrize("evidence", [
    [{"source_type": "api", "evidence_id": "ev-stock", "data": {"sku": "C300"}}],
    [{"source_type": "sql", "evidence_id": "ev-stock", "endpoint": "/inventory/C300"}],
    [{"source_type": "sql", "evidence_id": "ev-stock", "data": {"sku": "C300"}}],
    [{"source_type": "sql", "evidence_id": "ev-stock", "data": {"on_hand": 11}}],
    [{"source_type": "sql", "data": {"order_count": 1}}],
    ["not-an-item"],
    None,
])
def test_inventory_requery_notice_hides_conflicting_inventory_evidence(evidence):
    report = _partial_inventory_report()
    report["evidence"] = evidence
    assert workbench_ui._inventory_requery_notice(
        report, _overview_task(), role="analyst",
    ) is None


def test_apptest_partial_inventory_shows_scoped_readonly_guidance(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    _submit(
        app, kind="sales", day="2026-06-01", region="华南",
        question="汇总 2026-06-01 华南销售。",
    )
    assert not app.exception and not app.error
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]

    harness.tools.inventory_timeout = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    partial_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert partial_run != first_run
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run

    notice = _expected_c300_notice()
    assert notice in _captions(app)
    partial_text = _all_text(app)
    assert notice in partial_text
    assert "缺少依据：库存快照" in partial_text
    assert SOUTH_OVERVIEW_QUESTION not in notice
    assert partial_run not in notice

    saved_partial = copy.deepcopy(
        {row["run_id"]: row for row in _runs(harness, thread_id)}[partial_run]["report"]
    )
    baseline = _work_snapshot(harness)

    # Changing the form or task type must not change the guidance scope; it is
    # bound to the selected partial run's original task only.
    _select_option(app, "销售日期", "2026-06-01")
    _select_option(app, "区域", "华东")
    _select_option(app, "商品", "B200")
    _select(app, "任务类型", "sales")
    assert not app.exception and not app.error
    assert _captions(app).count(notice) == 1
    assert "2026-06-01 华东" not in notice and "B200" not in notice
    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _captions(app).count(notice) == 1
    assert _work_snapshot(harness) == baseline

    # Re-selecting the same partial record is read-only and keeps the hint.
    before_http = len(harness.http_log)
    _select_record(app, partial_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _work_snapshot(harness) == baseline
    assert _captions(app).count(notice) == 1

    # Restoring inventory and submitting a fresh run produces a completed
    # report; the guidance disappears because it is no longer a partial report.
    harness.tools.inventory_timeout = False
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    third_run = harness.requests("PUT")[2]["path"].split("/")[5]
    assert len({first_run, partial_run, third_run}) == 3
    assert next(box for box in app.selectbox if box.label == "会话记录").value == third_run
    assert notice not in _captions(app)
    assert "库存缺项只读重查提示" not in _all_text(app)
    completed_runs = {row["run_id"]: row for row in _runs(harness, thread_id)}
    saved_third = copy.deepcopy(completed_runs[third_run]["report"])

    # Switching back to the partial report explains only that run again.
    before_http = len(harness.http_log)
    baseline = _work_snapshot(harness)
    _select_record(app, partial_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _work_snapshot(harness) == baseline
    assert _captions(app).count(notice) == 1
    returned_text = _all_text(app)
    assert notice in returned_text
    assert "已取得部分结果" in returned_text
    after_runs = {row["run_id"]: row for row in _runs(harness, thread_id)}
    assert after_runs[partial_run]["report"] == saved_partial
    assert after_runs[third_run]["report"] == saved_third


def _open_fake_app(monkeypatch, *, token: str, runs: dict):
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    _enter_token(app, token)
    assert not app.exception and not app.error
    return app, fake


def test_apptest_guidance_hidden_for_viewer_and_mismatched_binding(monkeypatch):
    partial = _partial_inventory_report("run-a1")
    run = {
        "run_id": "run-a1",
        "task": _overview_task(),
        "report": partial,
    }
    viewer_app, _ = _open_fake_app(
        monkeypatch, token=VIEWER_TOKEN, runs={"thread-a": [run]},
    )
    _select(viewer_app, "会话记录", "run-a1")
    assert not viewer_app.exception and not viewer_app.error
    viewer_text = _all_text(viewer_app)
    assert "已取得部分结果" in viewer_text
    assert "缺少依据：库存快照" in viewer_text
    assert "库存缺项只读重查提示" not in viewer_text
    assert _expected_c300_notice() not in viewer_text

    mismatched = copy.deepcopy(partial)
    mismatched["task_id"] = "other-run"
    mismatch_app, _ = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN,
        runs={"thread-a": [{**run, "report": mismatched}]},
    )
    _select(mismatch_app, "会话记录", "run-a1")
    assert not mismatch_app.exception and not mismatch_app.error
    mismatch_text = _all_text(mismatch_app)
    assert "库存缺项只读重查提示" not in mismatch_text
    assert "报告归属无法核实" in mismatch_text

    pending_app, _ = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN,
        runs={"thread-a": [{**run, "report": None}]},
    )
    _select(pending_app, "会话记录", "run-a1")
    assert not pending_app.exception and not pending_app.error
    pending_text = _all_text(pending_app)
    assert "库存缺项只读重查提示" not in pending_text
    assert "尚未生成报告" in pending_text


def test_apptest_guidance_hidden_for_completed_report(monkeypatch):
    completed = _report("run-a1")
    completed.update({
        "status": "completed",
        "missing_tools": [],
        "evidence": [{
            "source_type": "api", "evidence_id": "ev-stock",
            "endpoint": "/inventory/C300",
            "data": {"sku": "C300", "snapshot": "qh-2026-06-v1",
                     "on_hand": 11, "reserved": 1, "safety_stock": 9},
        }],
        "audit": [{"tool": "inventory_status", "status": "ok", "code": "ok"}],
    })
    app, _ = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN,
        runs={"thread-a": [{
            "run_id": "run-a1", "task": _overview_task(), "report": completed,
        }]},
    )
    _select(app, "会话记录", "run-a1")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "已完成" in text
    assert "库存缺项只读重查提示" not in text
    assert _expected_c300_notice() not in text
