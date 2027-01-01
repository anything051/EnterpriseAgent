"""EA-098: read-only same-scope history hint beside the inventory requery guidance."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import InventoryData, SalesData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_comparison_rehearsal import (
    SOUTH_OVERVIEW_QUESTION,
    _select_record,
    _submit,
)
from test_demo_rehearsal import _work_snapshot
from test_inventory_requery_guidance import (
    _overview_task,
    _partial_inventory_report,
)
from test_memory_report_status import _expected_window, _window_requests
from test_requery_comparison import RequeryHarness, _open_analyst, _runs
from test_workbench_api import _FakeRedisFactory, _all_text, _select
from test_workbench_memory import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _enter_token,
    _open_app,
    _report,
)


CURRENT_STARTED = "2026-06-02T01:00:00+00:00"
LATER_STARTED = "2026-06-02T02:00:00+00:00"


def _notice(count: int, positions=()) -> str:
    notice = workbench_ui.SAME_SCOPE_HISTORY_NOTICE_TEMPLATE.format(count=count)
    if positions:
        listed = "、".join(str(position) for position in positions)
        notice += workbench_ui.SAME_SCOPE_HISTORY_POSITION_TEMPLATE.format(
            positions=listed,
        )
    return notice


def _ok_step(tool: str, evidence_id: str, call_id: str, execution_key: str) -> dict:
    return {
        "tool": tool, "status": "ok", "code": "ok", "attempt": 1,
        "evidence_id": evidence_id, "reused": False,
        "execution_key": execution_key, "call_id": call_id,
    }


def _sales_evidence(
    evidence_id: str = "ev-sales", *, day: str = "2026-06-02",
    region: str = "华南", data=None, snapshot: str = "qh-2026-06-v1",
    query_id: str = "daily_sales_v1",
) -> dict:
    values = {"order_count": 1, "units": 6, "revenue_cents": 48000}
    if data is not None:
        values = data
    try:
        digest = content_digest(SalesData.model_validate(values))
    except Exception:
        digest = "0" * 64
    return {
        "source_type": "sql",
        "evidence_id": evidence_id,
        "snapshot": snapshot,
        "query_id": query_id,
        "parameters": {"day": day, "region": region},
        "data": values,
        "content_hash": digest,
    }


def _inventory_evidence(
    evidence_id: str = "ev-stock", *, sku: str = "C300", data=None,
    snapshot: str = "qh-2026-06-v1", endpoint: str | None = None,
) -> dict:
    values = {
        "sku": sku, "snapshot": "qh-2026-06-v1",
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    if data is not None:
        values = data
    try:
        digest = content_digest(InventoryData.model_validate(values))
    except Exception:
        digest = "0" * 64
    if endpoint is None:
        sku_value = values.get("sku") if isinstance(values, dict) else sku
        endpoint = f"/inventory/{sku_value}"
    return {
        "source_type": "api",
        "evidence_id": evidence_id,
        "snapshot": snapshot,
        "endpoint": endpoint,
        "data": values,
        "content_hash": digest,
    }


def _completed_overview_report(
    run_id: str, *, day: str = "2026-06-02", region: str = "华南",
    sku: str = "C300", sales=None, inventory=None, extra_evidence=None,
    sections=None, audit=None, missing_tools=None, status: str = "completed",
) -> dict:
    report = _report(run_id)
    report.update({
        "status": status,
        "stop_reason": "done",
        "missing_tools": [] if missing_tools is None else missing_tools,
        "sections": sections if sections is not None else [
            {"title": "销售汇总", "text": "销售汇总正文", "evidence_id": "ev-sales"},
            {"title": "库存快照", "text": "库存快照正文", "evidence_id": "ev-stock"},
        ],
        "evidence": [
            sales if sales is not None else _sales_evidence(day=day, region=region),
            inventory if inventory is not None else _inventory_evidence(sku=sku),
        ] + list(extra_evidence or []),
        "audit": audit if audit is not None else [
            _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
            _ok_step("inventory_status", "ev-stock", "call-stock", "exec-stock"),
        ],
    })
    return report


def _current_partial_run(
    run_id: str = "run-current", started_at: str = CURRENT_STARTED,
    task: dict | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "started_at": started_at,
        "task": task if task is not None else _overview_task(question="当前问题不得回显"),
        "report": _partial_inventory_report(run_id),
    }


def _completed_run(
    run_id: str, started_at: str = LATER_STARTED, *,
    day: str = "2026-06-02", region: str = "华南", sku: str = "C300",
    question: str = "另一问题不得回显", report: dict | None = None,
    task: dict | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "started_at": started_at,
        "task": task if task is not None else {
            "kind": "overview", "question": question,
            "day": day, "region": region, "sku": sku,
        },
        "report": report if report is not None else _completed_overview_report(
            run_id, day=day, region=region, sku=sku,
        ),
    }


def _window(*runs: dict) -> list[dict]:
    return list(runs)


def test_hint_counts_later_completed_same_scope_and_hides_internals():
    current = _current_partial_run()
    later_one = _completed_run("run-later-1", "2026-06-02T02:00:00+00:00")
    later_two = _completed_run(
        "run-later-2", "2026-06-02T03:00:00+00:00",
        question="另一个不同的问题", report=_completed_overview_report(
            "run-later-2", extra_evidence=[{
                "source_type": "document", "evidence_id": "ev-policy",
                "title": "制度", "text": "制度正文",
            }],
        ),
    )
    runs = _window(later_one, later_two, current)
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 2
    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(2, (1, 2))
    for phrase in (
        "2 条", "同业务概览、同销售日期、同区域、同商品",
        "开始时间严格晚于当前记录", "仅表示范围相同",
        "不证明问题相同、存在重试关系、旧报告已补齐或服务已恢复",
        "不推断窗口外", "会话记录", "只读", "不自动跳转", "不发起请求",
        "不修改任何记录",
    ):
        assert phrase in notice
    for hidden in (
        "run-current", "run-later-1", "run-later-2", "ev-sales", "ev-stock",
        "当前问题不得回显", "另一问题不得回显", "另一个不同的问题",
        "48000", "C300", "2026-06-02", "华南",
    ):
        assert hidden not in notice


def test_hint_zero_count_is_not_appended():
    current = _current_partial_run()
    earlier = _completed_run("run-earlier", "2026-06-02T00:00:00+00:00")
    runs = _window(current, earlier)
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    ) is None
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=[current],
        current_run_id="run-current", role="analyst",
    ) is None


@pytest.mark.parametrize("candidate_started", [
    CURRENT_STARTED,
    "2026-06-02T01:30:00+08:00",
    "2026-06-02T00:59:59+00:00",
    "2026-06-01T23:59:59+00:00",
    None,
    "",
    "   ",
    "2026-06-02T02:00:00",
    "2026-06-02 02:00:00",
    "not-a-time",
    1760000000,
    True,
])
def test_hint_requires_strictly_later_timezone_aware_start(candidate_started):
    current = _current_partial_run()
    candidate = _completed_run("run-later", candidate_started)
    runs = _window(current, candidate)
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0


@pytest.mark.parametrize("current_started", [
    None, "", "2026-06-02T01:00:00", "not-a-time", 1760000000,
])
def test_hint_hidden_when_current_start_is_missing_or_naive(current_started):
    current = _current_partial_run(started_at=current_started)
    candidate = _completed_run("run-later", LATER_STARTED)
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0


@pytest.mark.parametrize(("current_started", "candidate_started", "expected"), [
    ("2026-06-02T01:30:00+00:00", "2026-06-02T10:00:00+08:00", 1),
    ("2026-06-02T01:30:00+00:00", "2026-06-02T09:30:00+08:00", 0),
    ("2026-06-02T01:30:00+00:00", "2026-06-02T09:29:59+08:00", 0),
    ("2026-06-02T09:30:00+08:00", "2026-06-02T01:30:01+00:00", 1),
    ("2026-06-02T09:30:00+08:00", "2026-06-02T02:00:00Z", 1),
    ("2026-06-02T09:30:00+08:00", "2026-06-02T01:30:00Z", 0),
    ("2026-06-02T09:30:00+08:00", "2026-06-02T01:29:59Z", 0),
    ("2026-06-02T02:00:00+00:00", "2026-06-02T10:00:00+08:00", 0),
    ("2026-06-01T20:00:00-05:00", "2026-06-02T02:00:00+00:00", 1),
])
def test_hint_timezone_conversion(current_started, candidate_started, expected):
    current = _current_partial_run(started_at=current_started)
    candidate = _completed_run("run-later", candidate_started)
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == expected


@pytest.mark.parametrize("current_started", [
    "0001-01-01T00:00:00+01:00",
    "9999-12-31T23:59:59-01:00",
])
def test_hint_hidden_when_current_start_overflows_utc(current_started):
    current = _current_partial_run(started_at=current_started)
    candidate = _completed_run("run-later", LATER_STARTED)
    runs = _window(current, candidate)
    assert workbench_ui._strict_tz_datetime(current_started) is None
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    ) is None


@pytest.mark.parametrize("candidate_started", [
    "0001-01-01T00:00:00+01:00",
    "9999-12-31T23:59:59-01:00",
])
def test_hint_excludes_only_overflowing_candidate(candidate_started):
    current = _current_partial_run()
    overflow = _completed_run("run-overflow", candidate_started)
    normal = _completed_run("run-later", LATER_STARTED)
    runs = _window(current, overflow, normal)
    assert workbench_ui._strict_tz_datetime(candidate_started) is None
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 1
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    ) == _notice(1, (3,))


@pytest.mark.parametrize("task_overrides", [
    {"day": "2026-06-01"},
    {"region": "华东"},
    {"sku": "B200"},
    {"kind": "sales"},
    {"kind": "inventory"},
    {"kind": "policy"},
    {"kind": "unknown"},
    {"extra_field": "x"},
    {"question": ""},
])
def test_hint_excludes_cross_scope_or_malformed_candidate_task(task_overrides):
    current = _current_partial_run()
    candidate_task = {
        "kind": "overview", "question": "另一问题不得回显",
        "day": "2026-06-02", "region": "华南", "sku": "C300",
    }
    candidate_task.update(task_overrides)
    candidate = _completed_run("run-later", LATER_STARTED, task=candidate_task)
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0


@pytest.mark.parametrize("task", [
    None, "not-a-task", _overview_task(kind="sales"),
    _overview_task(kind="inventory"), _overview_task(day="2026-06-03"),
    _overview_task(region="华北"), _overview_task(sku="D400"),
    _overview_task(extra_field="x"),
])
def test_hint_requires_valid_overview_task(task):
    current = _current_partial_run()
    candidate = _completed_run("run-later", LATER_STARTED)
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="run-current",
        task=task, role="analyst",
    ) == 0


def test_hint_requires_unique_current_and_candidate_binding():
    current = _current_partial_run()
    candidate = _completed_run("run-later", LATER_STARTED)

    assert workbench_ui._same_scope_history_count(
        _window(current), current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="missing-run",
        task=current["task"], role="analyst",
    ) == 0
    assert workbench_ui._same_scope_history_count(
        _window(current, copy.deepcopy(current), candidate),
        current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate, copy.deepcopy(candidate)),
        current_run_id="run-current", task=current["task"], role="analyst",
    ) == 0

    mismatched_report = _completed_overview_report("other-run")
    mismatched = _completed_run("run-later", LATER_STARTED, report=mismatched_report)
    assert workbench_ui._same_scope_history_count(
        _window(current, mismatched), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0

    pending = _completed_run("run-later", LATER_STARTED)
    pending["report"] = None
    assert workbench_ui._same_scope_history_count(
        _window(current, pending), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0

    blank_id = _completed_run("", LATER_STARTED)
    assert workbench_ui._same_scope_history_count(
        _window(current, blank_id), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0


def _mutate_sales_hash(report):
    report["evidence"][0]["content_hash"] = "0" * 64


def _mutate_stock_hash(report):
    report["evidence"][1]["content_hash"] = "0" * 64


def _mutate_sales_params_day(report):
    report["evidence"][0]["parameters"]["day"] = "2026-06-01"


def _mutate_sales_params_region(report):
    report["evidence"][0]["parameters"]["region"] = "华东"


def _mutate_stock_sku(report):
    report["evidence"][1] = _inventory_evidence(sku="B200")


def _mutate_stock_endpoint(report):
    report["evidence"][1]["endpoint"] = "/inventory/B200"


def _mutate_duplicate_evidence_id(report):
    report["evidence"][1]["evidence_id"] = "ev-sales"
    report["sections"][1]["evidence_id"] = "ev-sales"
    report["audit"][1]["evidence_id"] = "ev-sales"


def _mutate_two_sql(report):
    report["evidence"].append(_sales_evidence("ev-sales-2"))


def _mutate_two_api(report):
    report["evidence"].append(_inventory_evidence("ev-stock-2"))


def _mutate_ambiguous_sales_call(report):
    report["audit"].append(
        _ok_step("sales_summary", "ev-sales", "call-sales-2", "exec-sales-2"),
    )


def _mutate_missing_stock_section(report):
    report["sections"] = [report["sections"][0]]


def _mutate_unknown_source_type(report):
    report["evidence"][1]["source_type"] = "unknown"


def _mutate_non_dict_evidence(report):
    report["evidence"].append("not-an-item")


def _mutate_dangling_section(report):
    report["sections"][0]["evidence_id"] = "ev-missing"


def _mutate_sales_snapshot(report):
    report["evidence"][0]["snapshot"] = "other-snapshot"


def _mutate_stock_snapshot(report):
    report["evidence"][1]["snapshot"] = "other-snapshot"


def _mutate_sales_query_id(report):
    report["evidence"][0]["query_id"] = "daily_sales_v2"


def _mutate_sales_bool_data(report):
    report["evidence"][0]["data"] = {
        "order_count": True, "units": 6, "revenue_cents": 48000,
    }


def _mutate_stock_missing_field(report):
    report["evidence"][1]["data"].pop("safety_stock")


def _mutate_status_partial(report):
    report["status"] = "partial"


def _mutate_status_denied(report):
    report["status"] = "denied"


def _mutate_missing_tools(report):
    report["missing_tools"] = ["inventory_status"]


def _mutate_invalid_shape(report):
    report["retries"] = True


@pytest.mark.parametrize("mutate", [
    _mutate_sales_hash,
    _mutate_stock_hash,
    _mutate_sales_params_day,
    _mutate_sales_params_region,
    _mutate_stock_sku,
    _mutate_stock_endpoint,
    _mutate_duplicate_evidence_id,
    _mutate_two_sql,
    _mutate_two_api,
    _mutate_ambiguous_sales_call,
    _mutate_missing_stock_section,
    _mutate_unknown_source_type,
    _mutate_non_dict_evidence,
    _mutate_dangling_section,
    _mutate_sales_snapshot,
    _mutate_stock_snapshot,
    _mutate_sales_query_id,
    _mutate_sales_bool_data,
    _mutate_stock_missing_field,
    _mutate_status_partial,
    _mutate_status_denied,
    _mutate_missing_tools,
    _mutate_invalid_shape,
])
def test_hint_excludes_conflicting_or_untrusted_candidate_reports(mutate):
    current = _current_partial_run()
    report = _completed_overview_report("run-later")
    mutate(report)
    candidate = _completed_run("run-later", LATER_STARTED, report=report)
    assert workbench_ui._same_scope_history_count(
        _window(current, candidate), current_run_id="run-current",
        task=current["task"], role="analyst",
    ) == 0


@pytest.mark.parametrize("role", ["", "viewer", "admin", "analyst ", "ANALYST"])
def test_hint_requires_analyst_role(role):
    current = _current_partial_run()
    candidate = _completed_run("run-later", LATER_STARTED)
    runs = _window(current, candidate)
    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role=role,
    ) == 0
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role=role,
    ) is None


def test_hint_only_appears_beside_visible_requery_notice():
    current = _current_partial_run()
    candidate = _completed_run("run-later", LATER_STARTED)
    runs = _window(current, candidate)

    completed = _completed_overview_report("run-current")
    assert workbench_ui._same_scope_history_notice(
        completed, current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    ) is None

    other_missing = _partial_inventory_report("run-current")
    other_missing["missing_tools"] = ["sales_summary"]
    assert workbench_ui._same_scope_history_notice(
        other_missing, current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    ) is None

    assert workbench_ui._same_scope_history_notice(
        current["report"], _overview_task(kind="sales"), runs=runs,
        current_run_id="run-current", role="analyst",
    ) is None


def _open_fake_app(monkeypatch, *, token: str, runs: dict):
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    _enter_token(app, token)
    assert not app.exception and not app.error
    return app, fake


def _captions(app) -> list[str]:
    return [str(caption.value) for caption in app.caption]


def _window_after(fake: FakeWorkbenchAPI, before: int, thread_id: str) -> None:
    new = fake.requests[before:]
    assert [entry for entry in new if entry[0] != "GET"] == []
    assert all(
        path in {
            "/agent/session", "/agent/threads",
            f"/agent/threads/{thread_id}/runs",
        }
        for _, path in new
    )


def test_apptest_hint_counts_only_verifiable_records_and_stays_read_only(monkeypatch):
    current = _current_partial_run()
    earlier = _completed_run("run-earlier", "2026-06-02T00:00:00+00:00")
    later = _completed_run("run-later", LATER_STARTED)
    cross_scope = _completed_run(
        "run-cross", "2026-06-02T03:00:00+00:00", sku="B200",
    )
    mismatched_report = _completed_overview_report("other-run")
    mismatched = _completed_run(
        "run-mismatch", "2026-06-02T04:00:00+00:00", report=mismatched_report,
    )
    conflict_report = _completed_overview_report("run-conflict")
    _mutate_stock_hash(conflict_report)
    conflict = _completed_run(
        "run-conflict", "2026-06-02T05:00:00+00:00", report=conflict_report,
    )
    partial_later = _completed_run(
        "run-partial-later", "2026-06-02T06:00:00+00:00",
    )
    partial_later["report"] = _partial_inventory_report("run-partial-later")
    runs = [partial_later, conflict, mismatched, cross_scope, later, earlier, current]
    app, fake = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN, runs={"thread-a": runs},
    )
    _select(app, "会话记录", "run-current")
    assert not app.exception and not app.error

    notice = _notice(1, (5,))
    assert _captions(app).count(notice) == 1
    text = _all_text(app)
    assert notice in text
    assert "库存缺项只读重查提示" in text
    assert "run-later" not in notice and "ev-stock" not in notice
    assert "另一问题不得回显" not in notice

    before = len(fake.requests)
    _select(app, "会话记录", "run-later")
    assert not app.exception and not app.error
    assert notice not in _captions(app)
    assert "同范围记录提示" not in _all_text(app)
    _window_after(fake, before, "thread-a")

    before = len(fake.requests)
    _select_record(app, "run-current")
    assert not app.exception and not app.error
    assert _captions(app).count(notice) == 1
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_hint_hidden_for_restricted_role_and_binding_mismatch(monkeypatch):
    current = _current_partial_run()
    later = _completed_run("run-later", LATER_STARTED)
    viewer_app, _ = _open_fake_app(
        monkeypatch, token=VIEWER_TOKEN,
        runs={"thread-a": [later, current]},
    )
    _select(viewer_app, "会话记录", "run-current")
    assert not viewer_app.exception and not viewer_app.error
    viewer_text = _all_text(viewer_app)
    assert "已取得部分结果" in viewer_text
    assert "缺少依据：库存快照" in viewer_text
    assert "库存缺项只读重查提示" not in viewer_text
    assert "同范围记录提示" not in viewer_text

    mismatched = copy.deepcopy(current)
    mismatched["report"]["task_id"] = "other-run"
    mismatch_app, _ = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN,
        runs={"thread-a": [later, mismatched]},
    )
    _select(mismatch_app, "会话记录", "run-current")
    assert not mismatch_app.exception and not mismatch_app.error
    mismatch_text = _all_text(mismatch_app)
    assert "报告归属无法核实" in mismatch_text
    assert "同范围记录提示" not in mismatch_text


def test_apptest_hint_is_scoped_to_current_thread_and_loaded_window(monkeypatch):
    current_a = _current_partial_run("run-a-partial")
    later_a = _completed_run("run-a-later", LATER_STARTED)
    current_b = _current_partial_run("run-b-partial")
    runs = {
        "thread-a": [later_a, current_a],
        "thread-b": [current_b],
    }
    app, fake = _open_fake_app(monkeypatch, token=ANALYST_TOKEN, runs=runs)
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-a-partial")
    assert not app.exception and not app.error
    assert _captions(app).count(_notice(1, (1,))) == 1

    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    assert not app.exception and not app.error
    assert "同范围记录提示" not in _all_text(app)
    _window_after(fake, before, "thread-b")

    before = len(fake.requests)
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-a-partial")
    assert not app.exception and not app.error
    assert _captions(app).count(_notice(1, (1,))) == 1
    _window_after(fake, before, "thread-a")

    # Evicting the later completed record from the loaded window removes the
    # hint; the UI neither infers outside the window nor issues extra requests.
    fake.runs["thread-a"] = [current_a]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert "同范围记录提示" not in _all_text(app)
    assert _captions(app).count(_notice(1, (1,))) == 0
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)

    # Evicting the selected partial record itself clears the selection and
    # drops the hint without switching to another record.
    fake.runs["thread-a"] = [later_a]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert "同范围记录提示" not in _all_text(app)
    assert "原当前记录已移出最近 25 条加载窗口" in _all_text(app)
    _window_after(fake, before, "thread-a")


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


def test_apptest_three_round_replay_shows_one_then_none(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    # Round 1: completed overview with the target scope.
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]
    assert "同范围记录提示" not in _all_text(app)

    # Round 2: same scope with a persistent inventory timeout -> partial report.
    harness.tools.inventory_timeout = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    partial_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert len({first_run, partial_run}) == 2
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run
    partial_text = _all_text(app)
    assert "库存缺项只读重查提示" in partial_text
    # Only an earlier completed run exists so far: zero verifiable later
    # records, so no extra hint is appended.
    assert "同范围记录提示" not in partial_text

    # Round 3: inventory recovers; the same scope completes in a fresh run.
    harness.tools.inventory_timeout = False
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    third_run = harness.requests("PUT")[2]["path"].split("/")[5]
    assert len({first_run, partial_run, third_run}) == 3
    assert next(box for box in app.selectbox if box.label == "会话记录").value == third_run
    third_text = _all_text(app)
    assert "库存缺项只读重查提示" not in third_text
    assert "同范围记录提示" not in third_text

    window = _runs(harness, thread_id)
    rows = {row["run_id"]: row for row in window}
    saved_reports = {
        row["run_id"]: copy.deepcopy(row["report"])
        for row in rows.values()
    }
    baseline = _work_snapshot(harness)
    assert rows[third_run]["started_at"] > rows[partial_run]["started_at"]
    assert rows[first_run]["started_at"] < rows[partial_run]["started_at"]
    for run_id in (first_run, third_run):
        assert rows[run_id]["task"]["day"] == "2026-06-02"
        assert rows[run_id]["task"]["region"] == "华南"
        assert rows[run_id]["task"]["sku"] == "C300"
        assert rows[run_id]["report"]["status"] == "completed"

    # Looking back at round 2 now shows exactly one verifiable later record.
    before_http = len(harness.http_log)
    _select_record(app, partial_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _work_snapshot(harness) == baseline
    box = next(box for box in app.selectbox if box.label == "会话记录")
    assert box.options == [
        workbench_ui._thread_run_label(row, window) for row in window
    ]
    third_position = box.options.index(
        workbench_ui._thread_run_label(rows[third_run], window),
    ) + 1
    assert third_position == 1
    partial_captions = _captions(app)
    assert partial_captions.count(_notice(1, (third_position,))) == 1
    returned_text = _all_text(app)
    assert "库存缺项只读重查提示" in returned_text
    assert _notice(1, (1,)) in returned_text
    assert third_run not in _notice(1, (1,)) and first_run not in _notice(1, (1,))
    assert SOUTH_OVERVIEW_QUESTION not in _notice(1, (1,))

    # Selecting round 3 again (completed) shows no hint at all.
    before_http = len(harness.http_log)
    _select_record(app, third_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _work_snapshot(harness) == baseline
    assert "同范围记录提示" not in _all_text(app)

    # Re-selecting round 2 is read-only and leaves stored reports untouched.
    before_http = len(harness.http_log)
    _select_record(app, partial_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _work_snapshot(harness) == baseline
    assert _captions(app).count(_notice(1, (1,))) == 1
    after_reports = {
        row["run_id"]: row["report"]
        for row in _runs(harness, thread_id)
    }
    for run_id, report in saved_reports.items():
        assert after_reports[run_id] == report


def _later_started(minutes: int) -> str:
    base = datetime(2026, 6, 2, 2, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=minutes)).isoformat()


def _counting_evidence_links(monkeypatch):
    calls: list[int] = []
    real = workbench_ui.evidence_links

    def counting(audit, evidence, sections):
        calls.append(1)
        return real(audit, evidence, sections)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    return calls


def _contrast_two_independent_verifications(reports: list[dict]) -> int:
    # Contrast path only: reproduces the pre-EA-099 two separate
    # _verified_report_evidence calls per qualified candidate. It is not a run
    # of the original version.
    verified = 0
    for report in reports:
        sales = workbench_ui._verified_report_evidence(
            report, "sales_summary", "sql",
        )
        inventory = workbench_ui._verified_report_evidence(
            report, "inventory_status", "api",
        )
        if sales is not None and inventory is not None:
            verified += 1
    return verified


def test_hint_small_window_parses_each_qualified_candidate_once(monkeypatch):
    current = _current_partial_run()
    candidates = [
        _completed_run(f"run-later-{index}", _later_started(index))
        for index in range(2)
    ]
    runs = _window(current, *candidates)
    calls = _counting_evidence_links(monkeypatch)

    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(2, (2, 3))
    # Fixed expectation: one evidence_links call per qualified candidate.
    assert len(calls) == 2

    calls.clear()
    reports = [row["report"] for row in candidates]
    assert _contrast_two_independent_verifications(reports) == 2
    assert len(calls) == 4


def test_hint_full_window_parses_each_qualified_candidate_once(monkeypatch):
    current = _current_partial_run()
    candidates = [
        _completed_run(f"run-later-{index}", _later_started(index))
        for index in range(24)
    ]
    runs = _window(current, *candidates)
    calls = _counting_evidence_links(monkeypatch)

    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(24, tuple(range(2, 26)))
    assert len(calls) == 24

    calls.clear()
    reports = [row["report"] for row in candidates]
    assert _contrast_two_independent_verifications(reports) == 24
    assert len(calls) == 48


def test_hint_skips_parsing_candidates_eliminated_by_scope_or_time(monkeypatch):
    current = _current_partial_run()
    valid = _completed_run("run-valid", _later_started(1))
    earlier = _completed_run("run-earlier", "2026-06-02T00:30:00+00:00")
    same_instant = _completed_run("run-same", CURRENT_STARTED)
    other_sku = _completed_run("run-sku", _later_started(2), sku="B200")
    other_day = _completed_run("run-day", _later_started(3), day="2026-06-01")
    other_region = _completed_run("run-region", _later_started(4), region="华东")
    other_kind = _completed_run("run-kind", _later_started(5), task={
        "kind": "sales", "question": "q", "day": "2026-06-02",
        "region": "华南", "sku": "C300",
    })
    runs = _window(
        current, earlier, same_instant, other_sku, other_day, other_region,
        other_kind, valid,
    )
    calls = _counting_evidence_links(monkeypatch)

    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(1, (8,))
    assert len(calls) == 1


def test_hint_mixed_window_excludes_untrusted_candidates(monkeypatch):
    current = _current_partial_run()
    valid = _completed_run("run-valid", _later_started(1))
    misbound_report = _completed_overview_report("other-run")
    misbound = _completed_run("run-misbound", _later_started(2), report=misbound_report)
    duplicate_report = _completed_overview_report("run-dup")
    _mutate_duplicate_evidence_id(duplicate_report)
    duplicate = _completed_run("run-dup", _later_started(3), report=duplicate_report)
    conflict_report = _completed_overview_report("run-conflict")
    _mutate_stock_hash(conflict_report)
    conflict = _completed_run("run-conflict", _later_started(4), report=conflict_report)
    same_instant = _completed_run("run-same", CURRENT_STARTED)
    cross_scope = _completed_run("run-cross", _later_started(5), region="华东")
    runs = _window(
        current, valid, misbound, duplicate, conflict, same_instant, cross_scope,
    )
    calls = _counting_evidence_links(monkeypatch)

    assert workbench_ui._same_scope_history_count(
        runs, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 1
    # Only the valid candidate and the digest-conflict candidate reach
    # evidence_links; misbinding, duplicate IDs, same instant and cross-scope
    # candidates are eliminated before parsing.
    assert len(calls) == 2


def test_hint_immediately_invalidates_when_candidate_evidence_turns_bad(monkeypatch):
    current = _current_partial_run()
    candidate = _completed_run("run-later", _later_started(1))
    runs = _window(current, candidate)
    calls = _counting_evidence_links(monkeypatch)
    kwargs = {"runs": runs, "current_run_id": "run-current", "role": "analyst"}

    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], **kwargs,
    ) == _notice(1, (2,))
    assert len(calls) == 1

    _mutate_stock_hash(candidate["report"])
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], **kwargs,
    ) is None
    assert len(calls) == 2

    candidate["report"] = _completed_overview_report("run-later")
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], **kwargs,
    ) == _notice(1, (2,))
    assert len(calls) == 3


def test_verified_report_evidence_standalone_callers_stay_compatible():
    report = _completed_overview_report("run-later")
    sales = workbench_ui._verified_report_evidence(report, "sales_summary", "sql")
    inventory = workbench_ui._verified_report_evidence(
        report, "inventory_status", "api",
    )
    assert sales is report["evidence"][0]
    assert inventory is report["evidence"][1]
    assert workbench_ui._verified_report_evidence(report, "sales_summary", "api") is None
    assert workbench_ui._verified_report_evidence(
        {"audit": "not-a-list", "evidence": [], "sections": []},
        "sales_summary", "sql",
    ) is None


def test_hint_position_guidance_lists_non_contiguous_positions_without_ids(monkeypatch):
    current = _current_partial_run()
    later_one = _completed_run("run-pos-1", _later_started(1))
    earlier = _completed_run("run-pos-2", "2026-06-02T00:30:00+00:00")
    same_instant = _completed_run("run-pos-3", CURRENT_STARTED)
    cross_scope = _completed_run("run-pos-4", _later_started(2), region="华东")
    misbound = _completed_run(
        "run-pos-5", _later_started(3),
        report=_completed_overview_report("other-run"),
    )
    later_two = _completed_run("run-pos-6", _later_started(4))
    conflict_report = _completed_overview_report("run-pos-7")
    _mutate_stock_hash(conflict_report)
    conflict = _completed_run(
        "run-pos-7", _later_started(5), report=conflict_report,
    )
    later_three = _completed_run("run-pos-8", _later_started(6))
    runs = _window(
        current, later_one, earlier, same_instant, cross_scope, misbound,
        later_two, conflict, later_three,
    )
    calls = _counting_evidence_links(monkeypatch)

    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(3, (2, 7, 9))
    # Qualified candidates plus the digest-conflict candidate reach
    # evidence_links once each; earlier/same-instant/cross-scope/misbound are
    # eliminated before parsing.
    assert len(calls) == 4
    for phrase in (
        "位置指引", "自上而下", "第 2、7、9 条", "从 1 起",
        "当前未筛选列表的实际选项顺序", "包含当前记录与不合格选项占位",
        "不按时间重排", "刷新、重排或窗口变动后可能改变",
        "请打开对应记录核对", "不代表问题相同或服务已恢复",
    ):
        assert phrase in notice
    for hidden in (
        "run-current", "run-pos-1", "run-pos-2", "run-pos-6", "run-pos-8",
        "ev-sales", "ev-stock", "当前问题不得回显", "另一问题不得回显",
        "48000", "C300", "2026-06-02", "华南", "华东",
    ):
        assert hidden not in notice


def test_hint_positions_hidden_when_option_mapping_unverifiable():
    current = _current_partial_run()
    candidate = _completed_run("run-later", LATER_STARTED)

    malformed = _window(current, "not-a-row", candidate)
    assert workbench_ui._same_scope_history_count(
        malformed, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 1
    assert workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=malformed,
        current_run_id="run-current", role="analyst",
    ) == _notice(1)

    duplicate = _completed_run("run-dup", "2026-06-02T03:00:00+00:00")
    duplicated = _window(current, copy.deepcopy(duplicate), duplicate, candidate)
    assert workbench_ui._same_scope_history_count(
        duplicated, current_run_id="run-current", task=current["task"], role="analyst",
    ) == 1
    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=duplicated,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(1)
    assert "位置指引" not in notice


def test_hint_full_window_positions_and_single_parse_per_candidate(monkeypatch):
    current = _current_partial_run()
    distractors = [
        _completed_run("run-d1", "2026-06-02T00:30:00+00:00"),
        _completed_run("run-d2", CURRENT_STARTED),
        _completed_run("run-d3", _later_started(1), sku="B200"),
        _completed_run("run-d4", _later_started(2), day="2026-06-01"),
        _completed_run("run-d5", _later_started(3), region="华东"),
        _completed_run(
            "run-d6", _later_started(4),
            report=_completed_overview_report("other-run"),
        ),
    ]
    qualified = [
        _completed_run(f"run-q{index}", _later_started(10 + index))
        for index in range(18)
    ]
    runs = _window(current, *distractors, *qualified)
    assert len(runs) == 25
    calls = _counting_evidence_links(monkeypatch)

    notice = workbench_ui._same_scope_history_notice(
        current["report"], current["task"], runs=runs,
        current_run_id="run-current", role="analyst",
    )
    assert notice == _notice(18, tuple(range(8, 26)))
    assert len(calls) == 18


def _dropdown_positions(app, runs: list[dict], qualified_ids: set[str]) -> tuple[int, ...]:
    box = next(box for box in app.selectbox if box.label == "会话记录")
    assert box.options == [
        workbench_ui._thread_run_label(row, runs) for row in runs
    ]
    return tuple(
        box.options.index(workbench_ui._thread_run_label(row, runs)) + 1
        for row in runs if row["run_id"] in qualified_ids
    )


def _mixed_position_runs() -> tuple[list[dict], set[str]]:
    current = _current_partial_run()
    later_one = _completed_run("run-pos-1", _later_started(1))
    earlier = _completed_run("run-pos-2", "2026-06-02T00:30:00+00:00")
    same_instant = _completed_run("run-pos-3", CURRENT_STARTED)
    cross_scope = _completed_run("run-pos-4", _later_started(2), region="华东")
    misbound = _completed_run(
        "run-pos-5", _later_started(3),
        report=_completed_overview_report("other-run"),
    )
    later_two = _completed_run("run-pos-6", _later_started(4))
    conflict_report = _completed_overview_report("run-pos-7")
    _mutate_stock_hash(conflict_report)
    conflict = _completed_run(
        "run-pos-7", _later_started(5), report=conflict_report,
    )
    later_three = _completed_run("run-pos-8", _later_started(6))
    partial_later = _completed_run("run-pos-9", _later_started(7))
    partial_later["report"] = _partial_inventory_report("run-pos-9")
    runs = [
        current, later_one, earlier, same_instant, cross_scope, misbound,
        later_two, conflict, partial_later, later_three,
    ]
    return runs, {"run-pos-1", "run-pos-6", "run-pos-8"}


def test_apptest_position_guidance_matches_dropdown_and_stays_read_only(monkeypatch):
    runs, qualified = _mixed_position_runs()
    app, fake = _open_fake_app(
        monkeypatch, token=ANALYST_TOKEN, runs={"thread-a": runs},
    )
    _select(app, "会话记录", "run-current")
    assert not app.exception and not app.error

    positions = _dropdown_positions(app, runs, qualified)
    assert positions == (2, 7, 10)
    notice = _notice(3, positions)
    assert _captions(app).count(notice) == 1
    assert notice in _all_text(app)
    assert "位置指引" in _all_text(app)
    for hidden in ("run-pos-1", "run-pos-6", "run-pos-8", "另一问题不得回显"):
        assert hidden not in notice
    assert all(method == "GET" for method, _ in fake.requests)

    snapshot = copy.deepcopy(fake.runs)
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _captions(app).count(notice) == 1
    assert fake.runs == snapshot
    assert all(method == "GET" for method, _ in fake.requests[before:])
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-current"

    # Refreshing with a reordered loaded window moves the positions; the
    # selection and stored records are untouched and no new request kind appears.
    reordered = list(reversed(runs))
    fake.runs["thread-a"] = reordered
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    positions = _dropdown_positions(app, reordered, qualified)
    assert positions == (1, 4, 9)
    reordered_notice = _notice(3, positions)
    assert _captions(app).count(reordered_notice) == 1
    assert _captions(app).count(notice) == 0
    assert all(method == "GET" for method, _ in fake.requests[before:])
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-current"

    # Evicting one qualified record updates count and remaining positions.
    evicted = [row for row in reordered if row["run_id"] != "run-pos-6"]
    fake.runs["thread-a"] = evicted
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    positions = _dropdown_positions(app, evicted, qualified)
    assert positions == (1, 8)
    assert _captions(app).count(_notice(2, positions)) == 1
    assert _captions(app).count(reordered_notice) == 0
    assert all(method == "GET" for method, _ in fake.requests[before:])

    # Evicting every qualified record hides both the hint and position guidance.
    fake.runs["thread-a"] = [row for row in evicted if row["run_id"] == "run-current"]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "同范围记录提示" not in text
    assert "位置指引" not in text
    assert all(method == "GET" for method, _ in fake.requests[before:])


def test_apptest_position_guidance_scoped_to_thread_role_and_zero(monkeypatch):
    current_a = _current_partial_run("run-a-partial")
    later_a = _completed_run("run-a-later", LATER_STARTED)
    current_b = _current_partial_run("run-b-partial")
    later_b = _completed_run("run-b-later", "2026-06-02T04:00:00+00:00")
    current_c = _current_partial_run("run-c-partial")
    earlier_c = _completed_run("run-c-earlier", "2026-06-02T00:30:00+00:00")
    runs = {
        "thread-a": [later_a, current_a],
        "thread-b": [current_b, later_b],
        "thread-c": [current_c, earlier_c],
    }
    app, fake = _open_fake_app(monkeypatch, token=ANALYST_TOKEN, runs=runs)
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-a-partial")
    assert not app.exception and not app.error
    assert _captions(app).count(_notice(1, (1,))) == 1
    assert _dropdown_positions(app, runs["thread-a"], {"run-a-later"}) == (1,)

    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    _select(app, "会话记录", "run-b-partial")
    assert not app.exception and not app.error
    assert _captions(app).count(_notice(1, (2,))) == 1
    assert _captions(app).count(_notice(1, (1,))) == 0
    assert _dropdown_positions(app, runs["thread-b"], {"run-b-later"}) == (2,)
    assert all(method == "GET" for method, _ in fake.requests[before:])

    before = len(fake.requests)
    _select(app, "当前会话", "thread-c")
    _select(app, "会话记录", "run-c-partial")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "同范围记录提示" not in text
    assert "位置指引" not in text
    assert all(method == "GET" for method, _ in fake.requests[before:])

    viewer_app, _ = _open_fake_app(
        monkeypatch, token=VIEWER_TOKEN, runs={"thread-a": [later_a, current_a]},
    )
    _select(viewer_app, "会话记录", "run-a-partial")
    assert not viewer_app.exception and not viewer_app.error
    viewer_text = _all_text(viewer_app)
    assert "同范围记录提示" not in viewer_text
    assert "位置指引" not in viewer_text
