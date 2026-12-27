"""EA-053: explicit report status labels in sales comparison."""

from __future__ import annotations

import copy

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

from test_comparison_rehearsal import (
    ComparisonHarness,
    ComparisonTools,
    DIFFERENCE_CAPTION,
    FORWARD_CAPTION,
    SOUTH_FIRST_TEXT,
    SOUTH_OVERVIEW_QUESTION,
    SOUTH_QUESTION,
    STOCK_C300_TEXT,
    THRESHOLD_CAPTION,
    _comparison_box,
    _select_comparison,
    _select_record,
    _submit,
)
from test_demo_rehearsal import (
    DemoRAG,
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_sales_comparison import (
    _assert_no_business_writes,
    _open_analyst,
    _sales_run,
    _seed_runs,
    _select_current_run,
)
from test_workbench_api import (
    ANALYST_TOKEN as HARNESS_ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _auth,
    _click,
)
from test_workbench_evidence import (
    FakeWorkbenchAPI,
    _rendered_text,
)


def test_sales_comparison_option_label_uses_explicit_report_status():
    base = _sales_run(
        "run-status-0001", day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    cases = [
        (None, "报告尚未生成"),
        ("completed", "已完成"),
        ("partial", "已取得部分结果"),
        ("incomplete", "未取得有效结果"),
        ("denied", "当前角色无权执行"),
        ("unexpected", "状态未知"),
    ]
    for status, expected in cases:
        run = copy.deepcopy(base)
        if status is None:
            run["report"] = None
        else:
            run["report"]["status"] = status
        assert workbench_ui._sales_comparison_option_label(run) == (
            f"业务概览 · 2026-06-01 华东 · run-stat · {expected}"
        )

    assert workbench_ui._sales_comparison_option_label(None) == (
        "未知任务 · 范围未知 · 未知 · 状态未知"
    )
    assert workbench_ui._sales_comparison_option_label({
        "run_id": "run-bad-0001", "task": {}, "report": "invalid",
    }) == "未知任务 · 范围未知 · run-bad- · 状态未知"


def test_partial_status_whitelists_missing_evidence_without_leaking_raw_values():
    partial = _sales_run(
        "run-partial-0001", day="2026-06-02", region="华东",
        order_count=1, units=4, revenue_cents=60000,
    )
    partial["report"]["status"] = "partial"
    partial["report"]["missing_tools"] = [
        "inventory_status", "warehouse_policy", "do-not-leak", "inventory_status",
    ]
    complete = _sales_run(
        "run-complete-0001", day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    expected = "已取得部分结果（缺少依据：库存快照、仓库制度、未知工具）"

    assert workbench_ui._sales_comparison_option_label(partial).endswith(f" · {expected}")
    result = workbench_ui._sales_comparison(partial, complete)
    assert result == {"status": "unavailable", "reason": f"当前记录：{expected}"}
    for raw in ("inventory_status", "warehouse_policy", "do-not-leak"):
        assert raw not in result["reason"]
        assert raw not in workbench_ui._sales_comparison_option_label(partial)


@pytest.mark.parametrize(
    ("status", "missing_tools", "expected"),
    [
        (None, [], "报告尚未生成"),
        ("partial", ["inventory_status"], "已取得部分结果（缺少依据：库存快照）"),
        ("incomplete", ["sales_summary"], "未取得有效结果"),
        ("denied", ["sales_summary"], "当前角色无权执行"),
        ("unexpected", [], "状态未知"),
    ],
)
def test_status_refusal_reasons_distinguish_current_and_other_sides(
    status, missing_tools, expected,
):
    current = _sales_run(
        "run-current-0001", day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    other = _sales_run(
        "run-other-0001", day="2026-06-02", region="华东",
        order_count=1, units=4, revenue_cents=60000,
    )
    if status is None:
        current["report"] = None
    else:
        current["report"]["status"] = status
        current["report"]["missing_tools"] = missing_tools

    assert workbench_ui._sales_comparison(current, other) == {
        "status": "unavailable", "reason": f"当前记录：{expected}",
    }
    assert workbench_ui._sales_comparison(other, current) == {
        "status": "unavailable", "reason": f"另一条记录：{expected}",
    }


def test_partial_report_with_valid_sales_evidence_never_produces_difference():
    current = _sales_run(
        "run-current-0001", day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    current["report"]["status"] = "partial"
    current["report"]["missing_tools"] = []
    other = _sales_run(
        "run-other-0001", day="2026-06-02", region="华东",
        order_count=1, units=4, revenue_cents=60000,
    )

    result = workbench_ui._sales_comparison(current, other)
    assert result == {"status": "unavailable", "reason": "当前记录：已取得部分结果"}
    assert "difference" not in result


def test_completed_report_with_missing_tools_is_still_refused():
    current = _sales_run(
        "run-current-0001", day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000,
    )
    current["report"]["missing_tools"] = ["inventory_status", "do-not-leak"]
    other = _sales_run(
        "run-other-0001", day="2026-06-02", region="华东",
        order_count=1, units=4, revenue_cents=60000,
    )

    result = workbench_ui._sales_comparison(current, other)
    assert result == {
        "status": "unavailable",
        "reason": "当前记录：已完成但缺少依据：库存快照、未知工具",
    }
    assert "do-not-leak" not in result["reason"]


def test_unknown_and_malformed_reports_use_unknown_state_without_crashing():
    task = {"kind": "sales", "day": "2026-06-01", "region": "华东", "question": "合成"}
    cases = [
        {"run_id": "run-unknown-0001", "task": task, "report": "invalid"},
        {
            "run_id": "run-unknown-0001", "task": task,
            "report": {"task_id": "run-unknown-0001", "status": ["invalid"]},
        },
        {
            "run_id": "run-unknown-0001", "task": task,
            "report": {"task_id": "run-unknown-0001", "status": "mystery"},
        },
    ]
    for run in cases:
        assert workbench_ui._sales_record_from_run(run) == (None, "状态未知")
        assert workbench_ui._sales_comparison_option_label(run).endswith(" · 状态未知")


def _status_pair(status: str, *, side: str) -> tuple[dict, dict]:
    runs = _seed_runs()
    complete = copy.deepcopy(runs["run-east-0601"])
    changed = copy.deepcopy(runs["run-east-0602"])
    if status == "missing_report":
        changed["report"] = None
    else:
        changed["report"]["status"] = status
        changed["report"]["missing_tools"] = (
            ["inventory_status"] if status == "partial" else ["sales_summary"]
        )
        changed["report"]["stop_reason"] = (
            "permission_denied" if status == "denied" else "missing_evidence"
        )
        if status in {"incomplete", "denied"}:
            changed["report"]["sections"] = []
            changed["report"]["evidence"] = []
            changed["report"]["audit"] = []
    if side == "current":
        return changed, complete
    return complete, changed


@pytest.mark.parametrize(
    ("status", "side", "expected"),
    [
        ("partial", "current", "已取得部分结果（缺少依据：库存快照）"),
        ("partial", "other", "已取得部分结果（缺少依据：库存快照）"),
        ("incomplete", "current", "未取得有效结果"),
        ("incomplete", "other", "未取得有效结果"),
        ("denied", "current", "当前角色无权执行"),
        ("denied", "other", "当前角色无权执行"),
        ("missing_report", "other", "报告尚未生成"),
    ],
)
def test_apptest_comparison_refusals_distinguish_statuses(
    monkeypatch, status, side, expected,
):
    current, other = _status_pair(status, side=side)
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [current, other]},
    )
    app = _open_analyst(monkeypatch, fake)
    _select_current_run(app, current["run_id"])
    assert not app.exception and not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)

    _select_comparison(app, other["run_id"])
    assert not app.exception and not app.error
    rendered = _rendered_text(app)
    prefix = "当前记录" if side == "current" else "另一条记录"
    assert f"销售报告比较：不出差额（{prefix}：{expected}）。" in rendered
    assert "差额（后日−前日）" not in rendered
    assert "继续任务" not in rendered
    assert "继续执行" not in rendered
    _assert_no_business_writes(fake.requests)


class ToggleInventoryTools(ComparisonTools):
    def __init__(self):
        super().__init__()
        self.fail_inventory = False

    def execute(self, params):
        if self.fail_inventory and isinstance(params, inventory_status):
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            raise ToolFailure("inventory_invalid")
        return super().execute(params)


class StatusComparisonHarness(ComparisonHarness):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        sales = self.tools.sales
        self.tools = ToggleInventoryTools()
        self.tools.sales = sales
        self.rag = DemoRAG(self.tools)


@pytest.fixture
def status_harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    harness = StatusComparisonHarness(monkeypatch)
    app = harness.build_app()
    with TestClient(app) as client:
        harness.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
        try:
            yield harness
        finally:
            harness.memory_store.close()


def test_apptest_partial_inventory_failure_preserves_evidence_and_refuses_both_ways(
    status_harness,
):
    harness = status_harness
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(HARNESS_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=SOUTH_OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    overview_ok = harness.requests("PUT")[0]["path"].split("/")[5]
    completed_overview_text = _all_text(app)
    assert STOCK_C300_TEXT in completed_overview_text
    assert THRESHOLD_CAPTION in completed_overview_text

    harness.tools.fail_inventory = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=SOUTH_OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    partial_overview = harness.requests("PUT")[1]["path"].split("/")[5]
    partial_text = _all_text(app)
    assert "已取得部分结果" in partial_text
    assert "缺少依据：库存快照" in partial_text
    assert SALES_SECOND_TEXT in partial_text
    assert POLICY_PASSAGE in partial_text
    for stale in (STOCK_C300_TEXT, THRESHOLD_CAPTION, "安全库存对比", "可用量 10", "C300"):
        assert stale not in partial_text
    assert "继续任务" not in partial_text
    assert _comparison_box(app).value is None

    harness.tools.fail_inventory = False
    _submit(app, kind="sales", day="2026-06-01", region="华南", question=SOUTH_QUESTION)
    assert not app.exception and not app.error
    sales_run = harness.requests("PUT")[2]["path"].split("/")[5]
    assert SOUTH_FIRST_TEXT in _all_text(app)

    runs_response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(HARNESS_ANALYST_TOKEN),
    )
    assert runs_response.status_code == 200
    by_id = {row["run_id"]: row for row in runs_response.json()}
    partial_report = by_id[partial_overview]["report"]
    assert partial_report["status"] == "partial"
    assert partial_report["stop_reason"] == "missing_evidence"
    assert partial_report["missing_tools"] == ["inventory_status"]
    assert [item["source_type"] for item in partial_report["evidence"]] == ["sql", "document"]
    assert [section["title"] for section in partial_report["sections"]] == [
        "销售汇总", "仓库制度原文",
    ]
    assert [
        (step["tool"], step["status"], step["code"], step["attempt"])
        for step in partial_report["audit"]
    ] == [
        ("sales_summary", "ok", "ok", 1),
        ("inventory_status", "failed", "inventory_invalid", 1),
        ("warehouse_policy", "ok", "ok", 1),
    ]
    assert by_id[overview_ok]["report"]["status"] == "completed"
    assert by_id[sales_run]["report"]["status"] == "completed"

    baseline = _work_snapshot(harness)
    assert baseline["puts"] == 3
    assert baseline["thread_posts"] == 1
    assert baseline["resumes"] == 0
    assert baseline["runs"] == 3
    assert not harness.requests("POST", "/agent/tasks")
    memory_before = _memory_api(harness, thread_id)

    _select_comparison(app, partial_overview)
    assert not app.exception and not app.error
    other_text = _all_text(app)
    assert (
        "销售报告比较：不出差额（另一条记录：已取得部分结果（缺少依据：库存快照））。"
        in other_text
    )
    assert "差额（后日−前日）" not in other_text
    for stale in ("安全库存对比", "可用量 10", "C300"):
        assert stale not in other_text
    assert _comparison_box(app).value == partial_overview
    assert _work_snapshot(harness) == baseline

    _select_record(app, partial_overview)
    assert not app.exception and not app.error
    assert _comparison_box(app).value is None
    switched_text = _all_text(app)
    assert "差额（后日−前日）" not in switched_text
    for stale in ("安全库存对比", "可用量 10", "C300"):
        assert stale not in switched_text

    _select_comparison(app, sales_run)
    assert not app.exception and not app.error
    current_text = _all_text(app)
    assert (
        "销售报告比较：不出差额（当前记录：已取得部分结果（缺少依据：库存快照））。"
        in current_text
    )
    assert "差额（后日−前日）" not in current_text
    assert "安全库存对比" not in current_text
    assert _work_snapshot(harness) == baseline

    _select_record(app, overview_ok)
    assert not app.exception and not app.error
    assert _comparison_box(app).value is None
    _select_comparison(app, sales_run)
    assert not app.exception and not app.error
    forward_text = _all_text(app)
    assert FORWARD_CAPTION in forward_text
    assert DIFFERENCE_CAPTION in forward_text
    assert "已取得部分结果" not in forward_text
    assert _work_snapshot(harness) == baseline

    _select_record(app, sales_run)
    assert not app.exception and not app.error
    assert _comparison_box(app).value is None
    _select_comparison(app, overview_ok)
    assert not app.exception and not app.error
    reverse_text = _all_text(app)
    assert FORWARD_CAPTION in reverse_text
    assert DIFFERENCE_CAPTION in reverse_text
    assert "已取得部分结果" not in reverse_text
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
