"""EA-095: offline comparison source navigation in the workbench."""

from __future__ import annotations

import copy
from hashlib import sha256

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_sales_comparison import (
    _anomaly_pair,
    _assert_no_business_writes,
    _audit,
    _open_analyst,
    _sales_item,
    _sales_run,
    _seed_runs,
    _select_comparison,
    _select_current_run,
    _select_thread,
)
from test_workbench_evidence import (
    ANALYST_TOKEN,
    FakeWorkbenchAPI,
    VIEWER_TOKEN,
    _report,
    _rendered_text,
)

THREAD = "thread-demo"
EARLIER_LABEL = "查看前日销售依据"
LATER_LABEL = "查看后日销售依据"
INVALID_WARNING = workbench_ui.SALES_SOURCE_NAV_INVALID_WARNING


def _button_labels(app) -> list[str]:
    return [button.label for button in app.button]


def _click_button(app, label: str) -> None:
    next(button for button in app.button if button.label == label).click().run()


def _current_run_value(app):
    return next(box for box in app.selectbox if box.label == "会话记录").value


def _call_box_value(app):
    return next(box for box in app.selectbox if box.label == "查看单次调用依据").value


def _key_hash(run_id: str, report_id: str | None = None, thread_id: str = THREAD) -> str:
    report_id = run_id if report_id is None else report_id
    return sha256(f"{thread_id}:{run_id}|{report_id}".encode()).hexdigest()[:16]


def _positioned_sales_run(
    run_id: str, *, day: str, region: str, order_count: int, units: int,
    revenue_cents: int, filler_calls: int = 0, sales_section_index: int = 0,
) -> dict:
    sections = [
        {"title": f"前置说明 {index + 1}", "text": "合成前置章节"}
        for index in range(sales_section_index)
    ]
    sections.append({"title": "销售汇总", "text": "合成销售章节", "evidence_id": "ev-sales"})
    audit = [
        {
            "tool": "authorize_task",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "attempt": 1,
        }
        for _ in range(filler_calls)
    ]
    audit.append(_audit(evidence_id="ev-sales"))
    report = _report(
        task_id=run_id,
        sections=sections,
        evidence=[_sales_item(
            evidence_id="ev-sales",
            day=day,
            region=region,
            order_count=order_count,
            units=units,
            revenue_cents=revenue_cents,
        )],
        audit=audit,
        missing_tools=[],
    )
    return {
        "run_id": run_id,
        "task": {"kind": "overview", "day": day, "region": region, "question": "合成销售问题"},
        "report": report,
    }


def _assert_no_stale_focus(app, target_run_id: str, *, thread_id: str = THREAD) -> None:
    keys = [key for key in app.session_state.keys() if isinstance(key, str)]
    assert not [
        key for key in keys
        if key.startswith(("source-", "section-focus-", "trace-nav-", "sales-source-nav-"))
    ]
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
    assert f"trace-call-{_key_hash(target_run_id, thread_id=thread_id)}" not in app.session_state


def _queue_pending_navigation(
    app, runs: list[dict], *, identity_token: str, thread_id: str,
    current_run_id: str, target_run_id: str, side: str,
) -> None:
    by_id = {run["run_id"]: run for run in runs}
    record, reason = workbench_ui._sales_record_from_run(by_id[target_run_id])
    assert record is not None and reason is None
    app.session_state[workbench_ui.SALES_SOURCE_NAV_KEY] = {
        "identity": sha256(identity_token.encode()).hexdigest(),
        "thread": thread_id,
        "current_run_id": current_run_id,
        "target_run_id": target_run_id,
        "side": side,
        "day": record["day"],
        "region": record["region"],
        "fingerprint": workbench_ui._sales_navigation_fingerprint(record),
    }


def _assert_only_read_only_refresh(requests: list[tuple[str, str]]) -> None:
    _assert_no_business_writes(requests)
    assert all(method == "GET" for method, _ in requests)
    assert all(
        path in {"/agent/session", "/agent/threads"}
        or (path.startswith("/agent/threads/") and path.endswith("/runs"))
        for _, path in requests
    )


def test_buttons_only_appear_for_valid_comparison_and_keep_difference_and_breakdown(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [runs["run-east-0601"], runs["run-east-0602"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    assert EARLIER_LABEL not in _button_labels(app)
    assert LATER_LABEL not in _button_labels(app)

    _select_comparison(app, "run-east-0602")
    assert not app.exception and not app.error
    rendered = _rendered_text(app)
    assert EARLIER_LABEL in _button_labels(app)
    assert LATER_LABEL in _button_labels(app)
    assert "差额（后日−前日）：订单笔数 -1 笔 · 件数 -8 件 · 金额 -¥850.00" in rendered
    assert (
        "笔数项 = (后日笔数 1 − 前日笔数 2) × 前日平均每单金额 = -¥725.00"
    ) in rendered
    assert (
        "每单金额项 = 后日笔数 1 × (后日平均每单金额 − 前日平均每单金额) = -¥125.00"
    ) in rendered
    _assert_only_read_only_refresh(fake.requests)


@pytest.mark.parametrize(
    ("current_id", "other_id", "label", "target_id", "same_report"),
    [
        ("run-east-0601", "run-east-0602", LATER_LABEL, "run-east-0602", False),
        ("run-east-0601", "run-east-0602", EARLIER_LABEL, "run-east-0601", True),
        ("run-east-0602", "run-east-0601", EARLIER_LABEL, "run-east-0601", False),
        ("run-east-0602", "run-east-0601", LATER_LABEL, "run-east-0602", True),
    ],
)
def test_two_way_navigation_rechecks_binding_and_keeps_exact_focus_on_redraw(
    monkeypatch, current_id, other_id, label, target_id, same_report,
):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [runs[current_id], runs[other_id]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_current_run(app, current_id)
    _select_comparison(app, other_id)
    assert "差额（后日−前日）" in _rendered_text(app)
    requests_before = len(fake.requests)

    _click_button(app, label)

    assert not app.exception and not app.error
    assert _current_run_value(app) == target_id
    key_hash = _key_hash(target_id)
    assert app.session_state.get(f"trace-call-{key_hash}") == 0
    assert app.session_state.get(f"section-focus-{key_hash}") == 0
    assert _call_box_value(app) == 0
    rendered = _rendered_text(app)
    assert "▶ 当前定位章节" in rendered
    if same_report:
        assert workbench_ui.SALES_COMPARISON_SELECTION_KEY in app.session_state
        assert "差额（后日−前日）" in rendered
        assert "比较选择保持不变，未重算或提交" in rendered
    else:
        assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
        assert "差额（后日−前日）" not in rendered
        assert "已切换到" in rendered and "原比较选择已清除，未自动重算或提交" in rendered
    _assert_only_read_only_refresh(fake.requests[requests_before:])

    app.run()
    assert not app.exception and not app.error
    assert _current_run_value(app) == target_id
    assert app.session_state.get(f"trace-call-{key_hash}") == 0
    assert app.session_state.get(f"section-focus-{key_hash}") == 0
    if same_report:
        assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) == other_id
    else:
        assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
    _assert_only_read_only_refresh(fake.requests[requests_before:])


def test_navigation_uses_strict_call_and_section_binding_not_call_number_one(monkeypatch):
    earlier = _positioned_sales_run(
        "run-early-positioned",
        day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
        filler_calls=1, sales_section_index=1,
    )
    later = _positioned_sales_run(
        "run-later-positioned",
        day="2026-06-02", region="华东",
        order_count=1, units=4, revenue_cents=60000,
        filler_calls=2, sales_section_index=0,
    )
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={THREAD: [later, earlier]})
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, earlier["run_id"])
    assert "差额（后日−前日）" in _rendered_text(app)

    _click_button(app, EARLIER_LABEL)
    assert not app.exception and not app.error
    assert _current_run_value(app) == earlier["run_id"]
    earlier_hash = _key_hash(earlier["run_id"])
    assert app.session_state.get(f"trace-call-{earlier_hash}") == 1
    assert app.session_state.get(f"section-focus-{earlier_hash}") == 1
    assert _call_box_value(app) == 1
    assert "▶ 当前定位章节" in _rendered_text(app)
    assert "销售汇总" in _rendered_text(app)
    _assert_only_read_only_refresh(fake.requests)

    _select_comparison(app, later["run_id"])
    _click_button(app, LATER_LABEL)
    assert not app.exception and not app.error
    assert _current_run_value(app) == later["run_id"]
    later_hash = _key_hash(later["run_id"])
    assert app.session_state.get(f"trace-call-{later_hash}") == 2
    assert app.session_state.get(f"section-focus-{later_hash}") == 0
    assert _call_box_value(app) == 2
    assert app.session_state.get(f"trace-call-{earlier_hash}") is None
    assert app.session_state.get(f"section-focus-{earlier_hash}") is None
    _assert_only_read_only_refresh(fake.requests)


def test_same_day_multiple_records_select_exact_target(monkeypatch):
    runs = _seed_runs()
    first = copy.deepcopy(runs["run-east-0601"])
    second = _sales_run(
        "run-east-0601-second",
        day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    later = runs["run-east-0602"]
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [later, first, second]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, second["run_id"])
    assert "差额（后日−前日）" in _rendered_text(app)

    _click_button(app, EARLIER_LABEL)
    assert not app.exception and not app.error
    assert _current_run_value(app) == second["run_id"]
    second_hash = _key_hash(second["run_id"])
    assert app.session_state.get(f"trace-call-{second_hash}") == 0
    assert app.session_state.get(f"section-focus-{second_hash}") == 0
    first_hash = _key_hash(first["run_id"])
    assert app.session_state.get(f"trace-call-{first_hash}") is None
    assert app.session_state.get(f"section-focus-{first_hash}") is None
    assert first["run_id"] not in _rendered_text(app)
    assert second["run_id"] not in _rendered_text(app)
    _assert_only_read_only_refresh(fake.requests)

    _select_comparison(app, later["run_id"])
    _click_button(app, EARLIER_LABEL)
    assert not app.exception and not app.error
    assert _current_run_value(app) == second["run_id"]
    assert app.session_state.get(f"trace-call-{second_hash}") == 0
    assert app.session_state.get(f"section-focus-{second_hash}") == 0
    assert app.session_state.get(f"trace-call-{first_hash}") is None
    _assert_only_read_only_refresh(fake.requests)


@pytest.mark.parametrize(
    "case",
    [
        "current_incomplete",
        "incomplete",
        "snapshot",
        "task_day_mismatch",
        "unbound_section",
        "ambiguous_sql",
        "ambiguous_calls",
    ],
)
def test_partial_mismatch_and_duplicate_bindings_have_no_navigation_entry(monkeypatch, case):
    current, other = _anomaly_pair(case)
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={THREAD: [current, other]})
    app = _open_analyst(monkeypatch, fake)

    _select_comparison(app, other["run_id"])
    assert not app.exception and not app.error
    rendered = _rendered_text(app)
    assert "销售报告比较：不出差额" in rendered
    assert "差额（后日−前日）" not in rendered
    assert EARLIER_LABEL not in _button_labels(app)
    assert LATER_LABEL not in _button_labels(app)
    _assert_only_read_only_refresh(fake.requests)


def test_report_binding_mismatch_is_excluded_and_has_no_navigation_entry(monkeypatch):
    current, other = _anomaly_pair("report_task_mismatch")
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={THREAD: [current, other]})
    app = _open_analyst(monkeypatch, fake)

    assert not [box for box in app.selectbox if box.label == "选择另一条历史记录"]
    rendered = _rendered_text(app)
    assert "当前会话没有另一条已加载记录可供比较" in rendered
    assert "差额（后日−前日）" not in rendered
    assert EARLIER_LABEL not in _button_labels(app)
    assert LATER_LABEL not in _button_labels(app)
    _assert_only_read_only_refresh(fake.requests)


def test_source_eviction_before_click_invalidates_without_jumping_to_neighbor(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [runs["run-east-0601"], runs["run-east-0602"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _click_button(app, "定位对应章节")
    assert any(key.startswith("section-focus-") for key in app.session_state)
    _select_comparison(app, "run-east-0602")
    requests_before = len(fake.requests)
    assert LATER_LABEL in _button_labels(app)
    _queue_pending_navigation(
        app, [runs["run-east-0601"], runs["run-east-0602"]],
        identity_token=ANALYST_TOKEN, thread_id=THREAD,
        current_run_id="run-east-0601", target_run_id="run-east-0602", side="later",
    )
    fake.runs[THREAD] = [runs["run-east-0601"]]
    app.run()

    assert not app.exception and not app.error
    rendered = _rendered_text(app)
    assert INVALID_WARNING in rendered
    assert _current_run_value(app) == "run-east-0601"
    assert "差额（后日−前日）" not in rendered
    _assert_no_stale_focus(app, "run-east-0602")
    _assert_only_read_only_refresh(fake.requests[requests_before:])


def test_current_record_eviction_before_click_does_not_select_neighbor(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [runs["run-east-0602"], runs["run-east-0601"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-east-0601")
    assert LATER_LABEL in _button_labels(app)
    _queue_pending_navigation(
        app, [runs["run-east-0602"], runs["run-east-0601"]],
        identity_token=ANALYST_TOKEN, thread_id=THREAD,
        current_run_id="run-east-0602", target_run_id="run-east-0602", side="later",
    )
    fake.runs[THREAD] = [runs["run-east-0601"]]
    app.run()

    assert not app.exception and not app.error
    assert INVALID_WARNING in _rendered_text(app)
    assert _current_run_value(app) is None
    _assert_no_stale_focus(app, "run-east-0602")
    _assert_only_read_only_refresh(fake.requests)


def test_identity_change_before_click_invalidates_and_clears_old_focus(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: [runs["run-east-0601"], runs["run-east-0602"]]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, "run-east-0602")
    assert LATER_LABEL in _button_labels(app)
    _queue_pending_navigation(
        app, [runs["run-east-0601"], runs["run-east-0602"]],
        identity_token=ANALYST_TOKEN, thread_id=THREAD,
        current_run_id="run-east-0601", target_run_id="run-east-0602", side="later",
    )
    app.text_input[0].input(VIEWER_TOKEN)
    app.run()

    assert not app.exception and not app.error
    assert INVALID_WARNING in _rendered_text(app)
    _assert_no_stale_focus(app, "run-east-0602")
    assert "销售报告只读比较" not in _rendered_text(app)
    _assert_only_read_only_refresh(fake.requests)


def test_thread_change_before_click_invalidates_and_clears_old_focus(monkeypatch):
    runs = _seed_runs()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            "thread-a": [runs["run-east-0601"], runs["run-east-0602"]],
            "thread-b": [runs["run-south-0601"], runs["run-south-0602"]],
        },
    )
    app = _open_analyst(monkeypatch, fake)
    _select_thread(app, "thread-a")
    _select_comparison(app, "run-east-0602")
    assert LATER_LABEL in _button_labels(app)
    _queue_pending_navigation(
        app, fake.runs["thread-a"],
        identity_token=ANALYST_TOKEN, thread_id="thread-a",
        current_run_id="run-east-0601", target_run_id="run-east-0602", side="later",
    )
    _select_thread(app, "thread-b")

    assert not app.exception and not app.error
    rendered = _rendered_text(app)
    assert INVALID_WARNING in rendered
    _assert_no_stale_focus(app, "run-east-0602", thread_id="thread-a")
    assert "差额（后日−前日）" not in rendered
    _assert_only_read_only_refresh(fake.requests)
