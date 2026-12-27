"""EA-052: offline same-thread sales comparison encore rehearsal.

Reuses EA-048's DemoHarness so the workbench runs through the real AppTest UI,
in-process FastAPI routes, bearer authentication, thread ownership, session
store and LangGraph graph. Only the model planner, business tools, RAG boundary
and Redis limiter are synthetic; the sales/inventory/policy values are parsed
read-only from the fixed demo seed files. No report payload is preloaded and no
comparison function is called directly.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import (
    APIEvidence,
    InventoryData,
    SalesData,
    inventory_status,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_workbench_api import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _auth,
    _click,
    _evidence_hidden,
    _json_objects,
    _memory_values,
    _select,
    _set_question,
)
from test_demo_rehearsal import (
    DemoHarness,
    DemoRAG,
    DemoTools,
    HIDDEN_QUERY_TOKEN,
    POLICY_PASSAGE,
    SALES_FIRST_TEXT,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _aggregate_sales,
    _inventory_items,
    _memory_api,
    _select_option,
    _snapshot_rows,
    _work_snapshot,
)

SOUTH_FIRST_TEXT = "2026-06-01 华南：1 笔订单，共 3 件，销售额 ¥300.00。"
SOUTH_OVERVIEW_QUESTION = "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。"
EAST_QUESTION = "汇总 2026-06-01 华东销售。"
SOUTH_QUESTION = "汇总 2026-06-01 华南销售。"
THRESHOLD_CAPTION = (
    "安全库存对比：C300 · 可用量 10 · 安全库存 9 · 高于安全库存 1 · 固定快照 qh-2026-06-v1"
)
DIGEST_DISCLAIMER = (
    "摘要校验仅核对业务数据与原始摘要的一致性；不能证明来源真实，"
    "不覆盖查询参数，也不替代严格契约与唯一绑定。"
)
DIFFERENCE_KEY = "安全库存差额（可用量−安全库存）"
FORWARD_CAPTION = "比较口径：同地区 华南 · 2026-06-01 → 2026-06-02（后日减前日）。"
EARLIER_CAPTION = (
    "前日 2026-06-01 华南：1 笔订单，3 件，销售额 ¥300.00 · "
    "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
)
LATER_CAPTION = (
    "后日 2026-06-02 华南：1 笔订单，6 件，销售额 ¥480.00 · "
    "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
)
DIFFERENCE_CAPTION = "差额（后日−前日）：订单笔数 0 笔 · 件数 +3 件 · 金额 ¥180.00"


class ComparisonTools(DemoTools):
    """EA-048 tools with the production-shaped inventory endpoint.

    The EA-048 demo double appends ``?token=...`` to the inventory endpoint,
    while the real inventory tool emits ``/inventory/{sku}`` and EA-049F's
    strict contract requires that exact value. Keeping the test double on the
    production shape lets the rehearsal exercise the real threshold path.
    """

    def execute(self, params):
        if isinstance(params, inventory_status):
            self.calls.append(("inventory_status", params.model_dump(mode="json")))
            item = self.inventory[params.sku]
            data = InventoryData(
                sku=params.sku, snapshot=SNAPSHOT, on_hand=item["on_hand"],
                reserved=item["reserved"], safety_stock=item["safety_stock"],
            )
            return APIEvidence(
                evidence_id="ev-stock-demo",
                endpoint=f"/inventory/{params.sku}",
                data=data, content_hash=content_digest(data),
            )
        return super().execute(params)


class ComparisonHarness(DemoHarness):
    """EA-048 harness extended with all four fixed demo sales scopes."""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.tools = ComparisonTools()
        self.rag = DemoRAG(self.tools)
        rows = _snapshot_rows()
        self.tools.sales = {
            (day, region): _aggregate_sales(rows, day, region)
            for day in ("2026-06-01", "2026-06-02")
            for region in ("华东", "华南")
        }


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = ComparisonHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _comparison_box(app):
    return next(box for box in app.selectbox if box.label == "选择另一条历史记录")


def _select_comparison(app, run_id: str) -> None:
    _comparison_box(app).select(run_id).run()


def _select_record(app, run_id: str) -> None:
    _select(app, "会话记录", run_id)


def _threshold_payload(app, sku: str = "C300") -> dict | None:
    for payload in _json_objects(app):
        business = payload.get("业务数据")
        if not isinstance(business, dict):
            continue
        summary = business.get("安全库存对比")
        if isinstance(summary, dict) and summary.get("SKU") == sku:
            return summary
    return None


def _submit(app, *, kind: str, day: str, region: str, question: str, sku: str | None = None) -> None:
    _select(app, "任务类型", kind)
    _select_option(app, "销售日期", day)
    _select_option(app, "区域", region)
    if sku is not None:
        _select_option(app, "商品", sku)
    _set_question(app, question)
    _click(app, "生成报告")


def test_seed_south_june_first_and_c300_threshold_reconcile_read_only():
    rows = _snapshot_rows()
    assert {row["snapshot"] for row in rows} == {SNAPSHOT}
    assert _aggregate_sales(rows, "2026-06-01", "华南") == {
        "order_count": 1,
        "units": 3,
        "revenue_cents": 30000,
        "skus": ["A100"],
    }
    assert _aggregate_sales(rows, "2026-06-02", "华南") == {
        "order_count": 1,
        "units": 6,
        "revenue_cents": 48000,
        "skus": ["C300"],
    }
    later = _aggregate_sales(rows, "2026-06-02", "华南")
    earlier = _aggregate_sales(rows, "2026-06-01", "华南")
    assert later["order_count"] - earlier["order_count"] == 0
    assert later["units"] - earlier["units"] == 3
    assert later["revenue_cents"] - earlier["revenue_cents"] == 18000
    assert _aggregate_sales(rows, "2026-06-01", "华东")["order_count"] == 2
    assert _aggregate_sales(rows, "2026-06-01", "华东")["units"] == 12

    inventory = _inventory_items()
    c300 = inventory["C300"]
    assert c300 == {"sku": "C300", "on_hand": 11, "reserved": 1, "safety_stock": 9}
    assert c300["on_hand"] - c300["reserved"] == 10
    assert (c300["on_hand"] - c300["reserved"]) - c300["safety_stock"] == 1


def test_apptest_same_thread_cross_region_refusal_and_two_way_south_comparison(harness):
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value
    assert harness.requests("POST", "/agent/threads")[-1]["status"] == 201

    _submit(app, kind="sales", day="2026-06-01", region="华东", question=EAST_QUESTION)
    assert not app.exception and not app.error
    assert SALES_FIRST_TEXT in _all_text(app)
    east_run = harness.requests("PUT")[0]["path"].split("/")[5]

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question=SOUTH_OVERVIEW_QUESTION, sku="C300",
    )
    assert not app.exception and not app.error
    south_overview = harness.requests("PUT")[1]["path"].split("/")[5]
    overview_text = _all_text(app)
    assert SALES_SECOND_TEXT in overview_text
    assert STOCK_C300_TEXT in overview_text
    assert POLICY_PASSAGE in overview_text
    assert THRESHOLD_CAPTION in overview_text
    assert _threshold_payload(app) == {
        "SKU": "C300",
        "固定快照": SNAPSHOT,
        "可用量": 10,
        "安全库存": 9,
        DIFFERENCE_KEY: 1,
        "阈值对比": "高于",
    }
    assert "安全库存对比仅比较当前固定快照；不预测缺货、不生成采购量、不发起业务操作。" in overview_text
    assert "销售按日及地区汇总，库存按商品独立查询；低于阈值不等于账实不符，也不触发 24 小时差异登记制度。" in overview_text
    assert _comparison_box(app).value is None
    assert "请显式选择另一条历史记录" in overview_text
    assert "差额（后日−前日）" not in overview_text

    baseline_after_two = _work_snapshot(harness)
    _select_comparison(app, east_run)
    assert not app.exception and not app.error
    cross_region_text = _all_text(app)
    assert "销售报告比较：不出差额（地区不同（华南 / 华东），只能比较同地区）。" in cross_region_text
    assert "差额（后日−前日）" not in cross_region_text
    assert _work_snapshot(harness) == baseline_after_two

    _submit(app, kind="sales", day="2026-06-01", region="华南", question=SOUTH_QUESTION)
    assert not app.exception and not app.error
    south_sales = harness.requests("PUT")[2]["path"].split("/")[5]
    south_sales_text = _all_text(app)
    assert SOUTH_FIRST_TEXT in south_sales_text
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in south_sales_text

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 3, "thread_posts": 1, "resumes": 0,
        "planner": 4, "tools": 5, "attempts": 5, "runs": 3,
    }
    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {thread_id}
    assert not harness.requests("POST", "/agent/tasks")

    memory_before = _memory_api(harness, thread_id)

    runs_response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert runs_response.status_code == 200
    runs = runs_response.json()
    by_id = {row["run_id"]: row for row in runs}
    assert set(by_id) == {east_run, south_overview, south_sales}
    expected_scopes = {
        east_run: ("2026-06-01", "华东", {"order_count": 2, "units": 12, "revenue_cents": 145000}),
        south_sales: ("2026-06-01", "华南", {"order_count": 1, "units": 3, "revenue_cents": 30000}),
        south_overview: ("2026-06-02", "华南", {"order_count": 1, "units": 6, "revenue_cents": 48000}),
    }
    for run_id, (day, region, aggregate) in expected_scopes.items():
        report = by_id[run_id]["report"]
        assert report["status"] == "completed"
        sql_items = [item for item in report["evidence"] if item["source_type"] == "sql"]
        assert len(sql_items) == 1
        item = sql_items[0]
        assert item["snapshot"] == SNAPSHOT
        assert item["query_id"] == "daily_sales_v1"
        assert item["parameters"] == {"day": day, "region": region}
        assert item["data"] == aggregate
        assert item["content_hash"] == content_digest(SalesData.model_validate(item["data"]))
        sales_steps = [step for step in report["audit"] if step["tool"] == "sales_summary"]
        assert len(sales_steps) == 1 and sales_steps[0]["status"] == "ok"
        assert sales_steps[0]["evidence_id"] == item["evidence_id"]
        assert report["sections"][0] == {
            "title": "销售汇总",
            "text": {
                east_run: SALES_FIRST_TEXT,
                south_sales: SOUTH_FIRST_TEXT,
                south_overview: SALES_SECOND_TEXT,
            }[run_id],
            "evidence_id": item["evidence_id"],
        }
    stock_items = [
        item for item in by_id[south_overview]["report"]["evidence"]
        if item["source_type"] == "api"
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

    hidden = [
        ANALYST_TOKEN, VIEWER_TOKEN, HIDDEN_QUERY_TOKEN,
        str(harness.tools.source_id), str(harness.tools.version_id),
        str(harness.tools.unit_id),
        *_evidence_hidden(runs), *_memory_values(memory_before),
    ]
    _assert_no_leak(app, hidden)
    assert "?token" not in _all_text(app)
    for payload in _json_objects(app):
        assert set(payload) <= {"查询", "查询参数", "业务数据", "接口"}

    _select_comparison(app, south_overview)
    assert not app.exception and not app.error
    forward_text = _all_text(app)
    assert FORWARD_CAPTION in forward_text
    assert EARLIER_CAPTION in forward_text
    assert LATER_CAPTION in forward_text
    assert DIFFERENCE_CAPTION in forward_text
    assert "仅比较同地区日销售汇总（不按 SKU）；不推断趋势、库存变化或因果关系，不发起业务请求。" in forward_text
    assert DIGEST_DISCLAIMER in forward_text
    assert _comparison_box(app).value == south_overview
    assert _work_snapshot(harness) == baseline
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-01", "区域": "华南"}
        and payload.get("业务数据", {}).get("订单数") == 1
        and payload.get("业务数据", {}).get("销售件数") == 3
        and payload.get("业务数据", {}).get("销售额（元）") == "¥300.00"
        for payload in _json_objects(app)
    )
    _assert_no_leak(app, hidden)

    _select_record(app, south_overview)
    assert not app.exception and not app.error
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in _all_text(app)
    _select_comparison(app, south_sales)
    assert not app.exception and not app.error
    reverse_text = _all_text(app)
    assert FORWARD_CAPTION in reverse_text
    assert EARLIER_CAPTION in reverse_text
    assert LATER_CAPTION in reverse_text
    assert DIFFERENCE_CAPTION in reverse_text
    assert "仅比较同地区日销售汇总（不按 SKU）；不推断趋势、库存变化或因果关系，不发起业务请求。" in reverse_text
    assert _work_snapshot(harness) == baseline
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-02", "区域": "华南"}
        and payload.get("业务数据", {}).get("订单数") == 1
        and payload.get("业务数据", {}).get("销售件数") == 6
        and payload.get("业务数据", {}).get("销售额（元）") == "¥480.00"
        for payload in _json_objects(app)
    )
    _assert_no_leak(app, hidden)

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    located_text = _all_text(app)
    assert DIFFERENCE_CAPTION in located_text
    assert _comparison_box(app).value == south_sales
    assert _work_snapshot(harness) == baseline

    _click(app, "定位对应调用", index=0)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 0
    call_text = _all_text(app)
    assert "对应报告章节：第 1 节 · 销售汇总" in call_text
    assert "对应依据：PostgreSQL 销售汇总" in call_text
    assert DIFFERENCE_CAPTION in call_text
    assert _comparison_box(app).value == south_sales
    assert _work_snapshot(harness) == baseline

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _work_snapshot(harness) == baseline
    assert DIFFERENCE_CAPTION in _all_text(app)
    assert _comparison_box(app).value == south_sales
    memory_loaded = _memory_api(harness, thread_id)
    assert memory_loaded == memory_before
    _assert_no_leak(app, hidden)
    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) >= 1

    _click(app, "定位来源运行", index=0)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == east_run
    jumped_text = _all_text(app)
    assert SALES_FIRST_TEXT in jumped_text
    assert "差额（后日−前日）" not in jumped_text
    assert _comparison_box(app).value is None
    assert _work_snapshot(harness) == baseline
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _memory_api(harness, thread_id) == memory_before

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert "销售报告只读比较" not in viewer_text
    assert not [box for box in app.selectbox if box.label == "选择另一条历史记录"]
    assert "当前会话" not in [box.label for box in app.selectbox]
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert SALES_FIRST_TEXT not in viewer_text
    assert SALES_SECOND_TEXT not in viewer_text
    assert SOUTH_FIRST_TEXT not in viewer_text
    assert STOCK_C300_TEXT not in viewer_text
    assert not any(thread_id in entry["path"] for entry in harness.http_log[switch_start:])
    assert harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(VIEWER_TOKEN),
    ).status_code == 404
    assert harness.client.get("/agent/threads", headers=_auth(VIEWER_TOKEN)).json() == []

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored_text = _all_text(app)
    assert "分析员" in restored_text
    assert SOUTH_FIRST_TEXT in restored_text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == south_sales
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in restored_text
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
