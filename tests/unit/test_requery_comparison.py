"""EA-083: offline re-comparison after synthetic inventory recovery.

Reuses the EA-070F harness so the workbench runs through the real AppTest UI,
in-process FastAPI routes, bearer authentication, thread ownership, session
store, SQLite memory store and LangGraph graph. Only the model planner,
business tools, RAG boundary and Redis limiter are synthetic; sales and
inventory values are parsed read-only from the fixed demo seed files. No report
payload is preloaded, no comparison function is called directly and the third
overview is a fresh business submission rather than a resume.
"""

from __future__ import annotations

import copy

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import (
    InventoryData,
    SalesData,
    inventory_status,
)
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure, content_digest

from test_comparison_rehearsal import (
    DIFFERENCE_CAPTION,
    EARLIER_CAPTION,
    FORWARD_CAPTION,
    LATER_CAPTION,
    SOUTH_FIRST_TEXT,
    SOUTH_OVERVIEW_QUESTION,
    SOUTH_QUESTION,
    THRESHOLD_CAPTION,
    _comparison_box,
    _submit,
)
from test_demo_rehearsal import (
    DemoRAG,
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _aggregate_sales,
    _memory_api,
    _snapshot_rows,
    _work_snapshot,
)
from test_memory_report_status import (
    COMPLETED_STATUS,
    PARTIAL_INVENTORY_STATUS,
    _card,
    _click_card_locate,
    _expected_window,
    _window_requests,
)
from test_overview_failure_rehearsal import (
    OverviewFailureHarness,
    OverviewFailureTools,
)
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _auth,
    _click,
    _json_objects,
)
from test_workbench_overview_scope import C300_SCOPE_NOTICE
from test_workbench_scenarios import _block_text, _section_blocks

SKU_CAPTION_C300 = "库存查询商品：C300 · 仅表示请求范围，不代表销售归属或取数成功"
PARTIAL_STATUS = "已取得部分结果。部分工具未能提供可核查的证据。"
FAILURE_AUDIT_TEXT = "库存服务超时，未取得有效结果"
PARTIAL_CURRENT_COMPARISON = (
    "销售报告比较：不出差额（当前记录：已取得部分结果（缺少依据：库存快照））。"
)
PARTIAL_OTHER_COMPARISON = (
    "销售报告比较：不出差额（另一条记录：已取得部分结果（缺少依据：库存快照））。"
)
NO_ATTRIBUTION_DISCLAIMER = (
    "仅比较同地区日销售汇总（不按 SKU）；不推断趋势、库存变化或因果关系，不发起业务请求。"
)
BREAKDOWN_DISCLAIMER = (
    "拆分按订单（不按客户或 SKU）；固定先变笔数、再变每单金额的顺序会影响分摊结果；"
    "仅为算术拆分，不推断因果关系、趋势或库存变化。"
)


class RequeryTools(OverviewFailureTools):
    """Demo tools whose inventory endpoint can persistently time out or recover."""

    def __init__(self):
        super().__init__()
        self.inventory_timeout = False

    def execute(self, params):
        if isinstance(params, inventory_status) and self.inventory_timeout:
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            raise ToolFailure("inventory_timeout")
        return super().execute(params)


class RequeryHarness(OverviewFailureHarness):
    """EA-070F harness with a switchable persistent inventory timeout."""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.tools = RequeryTools()
        rows = _snapshot_rows()
        self.tools.sales = {
            (day, region): _aggregate_sales(rows, day, region)
            for day in ("2026-06-01", "2026-06-02")
            for region in ("华东", "华南")
        }
        self.rag = DemoRAG(self.tools)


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


def _runs(harness, thread_id: str) -> list[dict]:
    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert response.status_code == 200
    return response.json()


def _open_analyst(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    return app


def _evidence_bindings(report: dict) -> tuple[set[str], set[str]]:
    evidence_ids = {
        item["evidence_id"] for item in report["evidence"]
        if isinstance(item.get("evidence_id"), str)
    }
    execution_keys = {
        step["execution_key"] for step in report["audit"]
        if isinstance(step.get("execution_key"), str)
    }
    return evidence_ids, execution_keys


def test_apptest_recover_inventory_requery_and_recompare(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    # Round 1: 2026-06-01 South China sales summary (1 order, 3 units, ¥300).
    _submit(
        app, kind="sales", day="2026-06-01", region="华南",
        question=SOUTH_QUESTION,
    )
    assert not app.exception and not app.error
    first_run = harness.requests("PUT")[0]["path"].split("/")[5]
    assert SOUTH_FIRST_TEXT in _all_text(app)
    assert "当前会话没有另一条已加载记录可供比较。" in _all_text(app)

    # Round 2: same overview scope, persistent inventory timeout -> partial.
    harness.tools.inventory_timeout = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    partial_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert partial_run != first_run
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run
    partial_text = _all_text(app)
    assert PARTIAL_STATUS in partial_text
    assert SALES_SECOND_TEXT in partial_text
    assert POLICY_PASSAGE in partial_text
    assert FAILURE_AUDIT_TEXT in partial_text
    assert "缺少依据：库存快照" in partial_text
    assert STOCK_C300_TEXT not in partial_text
    assert THRESHOLD_CAPTION not in partial_text
    assert C300_SCOPE_NOTICE not in [caption.value for caption in app.caption]
    partial_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(partial_sections) == 2
    assert SALES_SECOND_TEXT in partial_sections[0]
    assert POLICY_PASSAGE in partial_sections[1]
    assert STOCK_C300_TEXT not in "\n".join(partial_sections)
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)

    # The partial report cannot be compared with the first round.
    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    assert PARTIAL_CURRENT_COMPARISON in _all_text(app)
    assert "差额（后日−前日）" not in _all_text(app)

    # Snapshot the first two reports before round 3 so later checks can prove
    # neither report was rewritten in place.
    runs_before_third = _runs(harness, thread_id)
    before_by_id = {row["run_id"]: row for row in runs_before_third}
    assert set(before_by_id) == {first_run, partial_run}
    saved_first_report = copy.deepcopy(before_by_id[first_run]["report"])
    saved_partial_report = copy.deepcopy(before_by_id[partial_run]["report"])

    # Round 3: restore the synthetic inventory and submit the same business
    # parameters again; this must create a fresh run, not a resume.
    harness.tools.inventory_timeout = False
    assert next(box for box in app.selectbox if box.label == "任务类型").value == "overview"
    assert next(box for box in app.selectbox if box.label == "销售日期").value == "2026-06-02"
    assert next(box for box in app.selectbox if box.label == "区域").value == "华南"
    assert next(box for box in app.selectbox if box.label == "商品").value == "C300"
    assert next(area for area in app.text_area if area.label == "问题").value == (
        SOUTH_OVERVIEW_QUESTION
    )
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    third_run = harness.requests("PUT")[2]["path"].split("/")[5]
    assert len({first_run, partial_run, third_run}) == 3
    assert next(box for box in app.selectbox if box.label == "会话记录").value == third_run
    third_text = _all_text(app)
    assert SALES_SECOND_TEXT in third_text
    assert STOCK_C300_TEXT in third_text
    assert POLICY_PASSAGE in third_text
    assert THRESHOLD_CAPTION in third_text
    assert C300_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert "缺少依据：" not in third_text
    third_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(third_sections) == 3
    assert SALES_SECOND_TEXT in third_sections[0]
    assert STOCK_C300_TEXT in third_sections[1]
    assert POLICY_PASSAGE in third_sections[2]
    assert _comparison_box(app).value is None

    runs_after_third = _runs(harness, thread_id)
    by_id = {row["run_id"]: row for row in runs_after_third}
    assert set(by_id) == {first_run, partial_run, third_run}
    first_report = by_id[first_run]["report"]
    partial_report = by_id[partial_run]["report"]
    third_report = by_id[third_run]["report"]
    assert first_report["status"] == "completed"
    assert partial_report["status"] == "partial"
    assert partial_report["missing_tools"] == ["inventory_status"]
    assert third_report["status"] == "completed"
    assert third_report["missing_tools"] == []
    assert third_report["reused_results"] == 0
    assert first_report == saved_first_report
    assert partial_report == saved_partial_report
    saved_third_report = copy.deepcopy(third_report)

    # Round 2 must have exactly two failed inventory attempts and no successful
    # inventory evidence; an empty audit list must not pass vacuously.
    inventory_audits = [
        step for step in partial_report["audit"]
        if step["tool"] == "inventory_status"
    ]
    assert len(inventory_audits) == 2
    assert [
        (step["attempt"], step["status"], step["code"])
        for step in inventory_audits
    ] == [
        (1, "failed", "inventory_timeout"),
        (2, "failed", "inventory_timeout"),
    ]
    assert not [
        item for item in partial_report["evidence"]
        if item["source_type"] == "api"
    ]
    assert not any(
        item.get("endpoint") == "/inventory/C300"
        for item in partial_report["evidence"]
    )

    first_ids, first_keys = _evidence_bindings(first_report)
    partial_ids, partial_keys = _evidence_bindings(partial_report)
    third_ids, third_keys = _evidence_bindings(third_report)
    assert first_ids.isdisjoint(partial_ids)
    assert first_ids.isdisjoint(third_ids)
    assert partial_ids.isdisjoint(third_ids)
    assert first_keys.isdisjoint(partial_keys)
    assert first_keys.isdisjoint(third_keys)
    assert partial_keys.isdisjoint(third_keys)

    stock_items = [
        item for item in third_report["evidence"] if item["source_type"] == "api"
    ]
    assert len(stock_items) == 1
    assert stock_items[0]["endpoint"] == "/inventory/C300"
    assert stock_items[0]["data"] == {
        "sku": "C300", "snapshot": SNAPSHOT,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    assert stock_items[0]["content_hash"] == content_digest(
        InventoryData.model_validate(stock_items[0]["data"])
    )
    sql_items = [
        item for item in third_report["evidence"] if item["source_type"] == "sql"
    ]
    assert len(sql_items) == 1
    assert sql_items[0]["parameters"] == {"day": "2026-06-02", "region": "华南"}
    assert sql_items[0]["data"] == {
        "order_count": 1, "units": 6, "revenue_cents": 48000,
    }
    assert sql_items[0]["content_hash"] == content_digest(
        SalesData.model_validate(sql_items[0]["data"])
    )

    # Third round is comparable with the first: 0 orders, +3 units, +¥180.
    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    recovered_text = _all_text(app)
    assert FORWARD_CAPTION in recovered_text
    assert EARLIER_CAPTION in recovered_text
    assert LATER_CAPTION in recovered_text
    assert DIFFERENCE_CAPTION in recovered_text
    assert NO_ATTRIBUTION_DISCLAIMER in recovered_text
    assert BREAKDOWN_DISCLAIMER in recovered_text
    assert "不按 SKU" in recovered_text
    for caption in (FORWARD_CAPTION, EARLIER_CAPTION, LATER_CAPTION, DIFFERENCE_CAPTION):
        assert "C300" not in caption
    assert _comparison_box(app).value == first_run

    # The original partial report is still not comparable from the third run.
    _comparison_box(app).select(partial_run).run()
    assert not app.exception and not app.error
    assert PARTIAL_OTHER_COMPARISON in _all_text(app)
    assert "差额（后日−前日）" not in _all_text(app)

    # Re-select the first round to restore a valid comparison before loading
    # memory; loading memory must not clear it.
    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    assert _comparison_box(app).value == first_run
    restored_text = _all_text(app)
    assert DIFFERENCE_CAPTION in restored_text
    assert "订单笔数 0 笔" in restored_text
    assert "件数 +3 件" in restored_text
    assert "金额 ¥180.00" in restored_text

    # Only business submissions may produce execution increments.
    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 3, "thread_posts": 1, "resumes": 0,
        "planner": 5, "tools": 8, "attempts": 8, "runs": 3,
    }
    memory_before = _memory_api(harness, thread_id)

    # Load memory once; this is read-only and must not change execution state.
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
    assert _runs(harness, thread_id) == runs_after_third

    # Loading memory must leave the comparison selection and difference intact
    # until the user explicitly navigates away.
    assert _comparison_box(app).value == first_run
    loaded_text = _all_text(app)
    assert DIFFERENCE_CAPTION in loaded_text
    assert "订单笔数 0 笔" in loaded_text
    assert "件数 +3 件" in loaded_text
    assert "金额 ¥180.00" in loaded_text

    # The history panel keeps every run, including the completed overview.
    completed_card = _card(
        app, tier_label="情景记忆", status_caption=COMPLETED_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    partial_card = _card(
        app, tier_label="情景记忆", status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    assert "已加载窗口第 1 条 · 当前选中" in _block_text(completed_card)
    assert "已加载窗口第 2 条 · 其他运行" in _block_text(partial_card)

    # Navigate to round 2 by visible SKU + partial status.
    before_http = len(harness.http_log)
    _click_card_locate(app, partial_card)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _work_snapshot(harness) == baseline

    returned_text = _all_text(app)
    returned_sections = [_block_text(section) for section in _section_blocks(app)]
    assert PARTIAL_STATUS in returned_text
    assert FAILURE_AUDIT_TEXT in returned_text
    assert "缺少依据：库存快照" in returned_text
    assert SALES_SECOND_TEXT in returned_text
    assert POLICY_PASSAGE in returned_text
    assert STOCK_C300_TEXT in returned_text
    assert STOCK_C300_TEXT not in "\n".join(returned_sections)
    assert THRESHOLD_CAPTION not in returned_text
    assert "安全库存对比" not in returned_text
    assert "库存依据缺失" in returned_text
    assert not any(
        payload.get("接口") == "/inventory/C300"
        for payload in _json_objects(app)
    )
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)
    assert len(returned_sections) == 2
    assert SALES_SECOND_TEXT in returned_sections[0]
    assert POLICY_PASSAGE in returned_sections[1]
    assert _comparison_box(app).value is None
    for stale in (
        FORWARD_CAPTION, EARLIER_CAPTION, LATER_CAPTION, DIFFERENCE_CAPTION,
        "差额（后日−前日）", "订单笔数 0 笔", "件数 +3 件", "金额 ¥180.00",
    ):
        assert stale not in returned_text
    # Historical memory cards remain visible while current evidence is partial.
    assert COMPLETED_STATUS in returned_text
    assert "已加载窗口第 1 条 · 其他运行" in returned_text
    assert "已加载窗口第 2 条 · 当前选中" in returned_text
    assert _runs(harness, thread_id) == runs_after_third

    # Navigate back to round 3, then re-select round 1 to confirm the difference.
    completed_card = _card(
        app, tier_label="情景记忆", status_caption=COMPLETED_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    before_http = len(harness.http_log)
    _click_card_locate(app, completed_card)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == third_run
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _work_snapshot(harness) == baseline
    assert STOCK_C300_TEXT in _all_text(app)
    assert THRESHOLD_CAPTION in _all_text(app)
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in _all_text(app)

    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    assert DIFFERENCE_CAPTION in _all_text(app)
    assert FORWARD_CAPTION in _all_text(app)
    assert _comparison_box(app).value == first_run
    assert _work_snapshot(harness) == baseline
    runs_after_revisit = _runs(harness, thread_id)
    assert runs_after_revisit == runs_after_third
    revisit_by_id = {row["run_id"]: row for row in runs_after_revisit}
    assert revisit_by_id[first_run]["report"] == saved_first_report
    assert revisit_by_id[partial_run]["report"] == saved_partial_report
    assert revisit_by_id[third_run]["report"] == saved_third_report
    assert _memory_api(harness, thread_id) == memory_before
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("POST", "/agent/tasks")
    assert not [
        entry for entry in harness.requests("POST")
        if entry["path"].endswith("/resume")
    ]
    assert not any(
        entry["method"] in {"POST", "PUT", "PATCH", "DELETE"}
        and entry["path"].startswith("/agent/memories")
        for entry in harness.http_log
    )
