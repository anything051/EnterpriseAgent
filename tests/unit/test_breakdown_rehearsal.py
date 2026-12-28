"""EA-065: offline same-thread sales breakdown rehearsal for East China.

Reuses EA-048/EA-052's DemoHarness so the workbench runs through the real
AppTest UI, in-process FastAPI routes, bearer authentication, thread ownership,
session store and LangGraph graph. Only the model planner, business tools, RAG
boundary and Redis limiter are synthetic; the East China two-day sales values
are parsed read-only from the fixed 005 demo seed. No report payload is
preloaded and no breakdown function is called directly to replace the UI flow.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import SalesData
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
)
from test_demo_rehearsal import (
    SNAPSHOT,
    _aggregate_sales,
    _memory_api,
    _snapshot_rows,
    _work_snapshot,
)
from test_comparison_rehearsal import (
    ComparisonHarness,
    DIGEST_DISCLAIMER,
    SOUTH_FIRST_TEXT,
    _comparison_box,
    _select_comparison,
    _select_record,
    _submit,
)

EAST_QUESTION_0601 = "汇总 2026-06-01 华东销售。"
EAST_QUESTION_0602 = "汇总 2026-06-02 华东销售。"
SOUTH_QUESTION_0601 = "汇总 2026-06-01 华南销售。"
EAST_FIRST_TEXT = "2026-06-01 华东：2 笔订单，共 12 件，销售额 ¥1,450.00。"
EAST_SECOND_TEXT = "2026-06-02 华东：1 笔订单，共 4 件，销售额 ¥600.00。"
FORWARD_CAPTION = "比较口径：同地区 华东 · 2026-06-01 → 2026-06-02（后日减前日）。"
EARLIER_CAPTION = (
    "前日 2026-06-01 华东：2 笔订单，12 件，销售额 ¥1,450.00 · "
    "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
)
LATER_CAPTION = (
    "后日 2026-06-02 华东：1 笔订单，4 件，销售额 ¥600.00 · "
    "对应第 1 节「销售汇总」 / 第 1 条调用（sales_summary）"
)
DIFFERENCE_CAPTION = "差额（后日−前日）：订单笔数 -1 笔 · 件数 -8 件 · 金额 -¥850.00"
BREAKDOWN_SOURCE_CAPTION = (
    "拆分来源沿用上方两日销售证据：前日第 1 节「销售汇总」 / 第 1 条调用（sales_summary）；"
    "后日第 1 节「销售汇总」 / 第 1 条调用（sales_summary）。"
)
AVERAGE_CAPTION = (
    "平均每单金额（按订单，不按客户或 SKU）：前日 2026-06-01 = ¥1,450.00 ÷ 2 笔 = ¥725.00；"
    "后日 2026-06-02 = ¥600.00 ÷ 1 笔 = ¥600.00。"
    "分项按精确分数计算，未先舍入平均每单金额；展示值仅用于阅读。"
)
BREAKDOWN_CAPTION = (
    "销售额变化算术拆分（固定先变笔数、再变每单金额）："
    "笔数项 = (后日笔数 1 − 前日笔数 2) × 前日平均每单金额 = -¥725.00；"
    "每单金额项 = 后日笔数 1 × (后日平均每单金额 − 前日平均每单金额) = -¥125.00。"
)
CHECK_CAPTION = (
    "分项核对：-¥725.00 + (-¥125.00) = -¥850.00（精确等于原金额差额）。"
    "笔数项按半分远离零四舍五入到分，无尾差；每单金额项 = 原金额差额 − 已展示笔数项。"
)
BOUNDARY_CAPTION = (
    "拆分按订单（不按客户或 SKU）；固定先变笔数、再变每单金额的顺序会影响分摊结果；"
    "仅为算术拆分，不推断因果关系、趋势或库存变化。"
)
COMPARISON_BOUNDARY_CAPTION = (
    "仅比较同地区日销售汇总（不按 SKU）；不推断趋势、库存变化或因果关系，不发起业务请求。"
)
CROSS_REGION_CAPTION = (
    "销售报告比较：不出差额（地区不同（华南 / 华东），只能比较同地区）。"
)
CROSS_REGION_REVERSE_CAPTION = (
    "销售报告比较：不出差额（地区不同（华东 / 华南），只能比较同地区）。"
)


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


def _east_seed_aggregates() -> tuple[dict, dict]:
    rows = _snapshot_rows()
    earlier = _aggregate_sales(rows, "2026-06-01", "华东")
    later = _aggregate_sales(rows, "2026-06-02", "华东")
    assert earlier == {
        "order_count": 2, "units": 12, "revenue_cents": 145000,
        "skus": ["A100", "B200"],
    }
    assert later == {
        "order_count": 1, "units": 4, "revenue_cents": 60000,
        "skus": ["B200"],
    }
    assert later["order_count"] - earlier["order_count"] == -1
    assert later["units"] - earlier["units"] == -8
    assert later["revenue_cents"] - earlier["revenue_cents"] == -85000
    return earlier, later


def _assert_east_breakdown_text(app) -> str:
    rendered = _all_text(app)
    assert FORWARD_CAPTION in rendered
    assert EARLIER_CAPTION in rendered
    assert LATER_CAPTION in rendered
    assert DIFFERENCE_CAPTION in rendered
    assert BREAKDOWN_SOURCE_CAPTION in rendered
    assert AVERAGE_CAPTION in rendered
    assert BREAKDOWN_CAPTION in rendered
    assert CHECK_CAPTION in rendered
    assert BOUNDARY_CAPTION in rendered
    assert COMPARISON_BOUNDARY_CAPTION in rendered
    assert DIGEST_DISCLAIMER in rendered
    return rendered


def _assert_east_reports(harness, thread_id: str, east_0601: str, east_0602: str) -> None:
    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    )
    assert response.status_code == 200
    runs = response.json()
    by_id = {row["run_id"]: row for row in runs}
    assert set(by_id) == {east_0601, east_0602}
    expected = {
        east_0601: (
            "2026-06-01", EAST_FIRST_TEXT,
            {"order_count": 2, "units": 12, "revenue_cents": 145000},
        ),
        east_0602: (
            "2026-06-02", EAST_SECOND_TEXT,
            {"order_count": 1, "units": 4, "revenue_cents": 60000},
        ),
    }
    for run_id, (day, section_text, aggregate) in expected.items():
        report = by_id[run_id]["report"]
        assert report["status"] == "completed"
        assert by_id[run_id]["task"]["day"] == day
        assert by_id[run_id]["task"]["region"] == "华东"
        assert report["task_id"] == run_id
        sql_items = [
            item for item in report["evidence"] if item["source_type"] == "sql"
        ]
        assert len(sql_items) == 1
        item = sql_items[0]
        assert item["snapshot"] == SNAPSHOT
        assert item["query_id"] == "daily_sales_v1"
        assert item["parameters"] == {"day": day, "region": "华东"}
        assert item["data"] == aggregate
        assert item["content_hash"] == content_digest(
            SalesData.model_validate(item["data"])
        )
        sales_steps = [
            step for step in report["audit"] if step["tool"] == "sales_summary"
        ]
        assert len(sales_steps) == 1
        assert sales_steps[0]["status"] == "ok"
        assert sales_steps[0]["evidence_id"] == item["evidence_id"]
        assert report["sections"] == [{
            "title": "销售汇总",
            "text": section_text,
            "evidence_id": item["evidence_id"],
        }]
        assert report["missing_tools"] == []


def test_apptest_same_thread_east_breakdown_rehearsal_reverse_and_read_only(harness):
    earlier_seed, later_seed = _east_seed_aggregates()
    assert earlier_seed["revenue_cents"] // earlier_seed["order_count"] == 72500
    assert later_seed["revenue_cents"] // later_seed["order_count"] == 60000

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

    _submit(
        app, kind="sales", day="2026-06-01", region="华东",
        question=EAST_QUESTION_0601,
    )
    assert not app.exception and not app.error
    east_0601 = harness.requests("PUT")[0]["path"].split("/")[5]
    assert EAST_FIRST_TEXT in _all_text(app)
    assert not [
        box for box in app.selectbox if box.label == "选择另一条历史记录"
    ]
    assert "差额（后日−前日）" not in _all_text(app)

    _submit(
        app, kind="sales", day="2026-06-02", region="华东",
        question=EAST_QUESTION_0602,
    )
    assert not app.exception and not app.error
    east_0602 = harness.requests("PUT")[1]["path"].split("/")[5]
    after_two = _all_text(app)
    assert EAST_SECOND_TEXT in after_two
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in after_two
    assert "笔数项 = " not in after_two

    _assert_east_reports(harness, thread_id, east_0601, east_0602)

    baseline_two = _work_snapshot(harness)
    assert baseline_two == {
        "puts": 2, "thread_posts": 1, "resumes": 0,
        "planner": 2, "tools": 2, "attempts": 2, "runs": 2,
    }
    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {thread_id}
    assert not harness.requests("POST", "/agent/tasks")

    _submit(
        app, kind="sales", day="2026-06-01", region="华南",
        question=SOUTH_QUESTION_0601,
    )
    assert not app.exception and not app.error
    south_0601 = harness.requests("PUT")[2]["path"].split("/")[5]
    south_text = _all_text(app)
    assert SOUTH_FIRST_TEXT in south_text
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in south_text
    assert "笔数项 = " not in south_text

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 3, "thread_posts": 1, "resumes": 0,
        "planner": 3, "tools": 3, "attempts": 3, "runs": 3,
    }
    assert not harness.requests("POST", "/agent/tasks")
    assert not [entry for entry in harness.requests("POST") if entry["path"].endswith("/resume")]
    assert not harness.requests("GET", "/agent/memories")
    memory_before = _memory_api(harness, thread_id)

    _select_comparison(app, east_0602)
    assert not app.exception and not app.error
    cross_region_text = _all_text(app)
    assert CROSS_REGION_CAPTION in cross_region_text
    assert "差额（后日−前日）" not in cross_region_text
    assert "笔数项 = " not in cross_region_text
    assert _work_snapshot(harness) == baseline

    _select_record(app, east_0602)
    assert not app.exception and not app.error
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in _all_text(app)
    _select_comparison(app, south_0601)
    assert not app.exception and not app.error
    reverse_cross_text = _all_text(app)
    assert CROSS_REGION_REVERSE_CAPTION in reverse_cross_text
    assert "差额（后日−前日）" not in reverse_cross_text
    assert _work_snapshot(harness) == baseline

    _select_record(app, east_0602)
    assert not app.exception and not app.error
    _select_comparison(app, east_0601)
    assert not app.exception and not app.error
    forward_text = _assert_east_breakdown_text(app)
    assert _comparison_box(app).value == east_0601
    assert _work_snapshot(harness) == baseline
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-02", "区域": "华东"}
        and payload.get("业务数据", {}).get("订单数") == 1
        and payload.get("业务数据", {}).get("销售件数") == 4
        and payload.get("业务数据", {}).get("销售额（元）") == "¥600.00"
        for payload in _json_objects(app)
    )
    assert "固定先变笔数、再变每单金额" in forward_text
    assert "不推断因果关系" in forward_text
    assert "模型自行归因" not in forward_text

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    located_text = _all_text(app)
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert BREAKDOWN_CAPTION in located_text
    assert _comparison_box(app).value == east_0601
    assert _work_snapshot(harness) == baseline

    _click(app, "定位对应调用", index=0)
    assert not app.exception and not app.error
    assert next(
        box for box in app.selectbox if box.label == "查看单次调用依据"
    ).value == 0
    call_text = _all_text(app)
    assert "对应报告章节：第 1 节 · 销售汇总" in call_text
    assert "对应依据：PostgreSQL 销售汇总" in call_text
    assert BREAKDOWN_CAPTION in call_text
    assert _comparison_box(app).value == east_0601
    assert _work_snapshot(harness) == baseline

    _select_record(app, east_0601)
    assert not app.exception and not app.error
    switched_text = _all_text(app)
    assert EAST_FIRST_TEXT in switched_text
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in switched_text
    assert "平均每单金额（按订单" not in switched_text
    assert "笔数项 = " not in switched_text
    assert "每单金额项 = " not in switched_text
    assert _work_snapshot(harness) == baseline

    _select_comparison(app, east_0602)
    assert not app.exception and not app.error
    reverse_text = _assert_east_breakdown_text(app)
    assert _comparison_box(app).value == east_0602
    assert "固定先变笔数、再变每单金额" in reverse_text
    assert "模型自行归因" not in reverse_text
    assert any(
        payload.get("查询参数") == {"销售日期": "2026-06-01", "区域": "华东"}
        and payload.get("业务数据", {}).get("订单数") == 2
        and payload.get("业务数据", {}).get("销售件数") == 12
        and payload.get("业务数据", {}).get("销售额（元）") == "¥1,450.00"
        for payload in _json_objects(app)
    )
    assert _work_snapshot(harness) == baseline

    runs = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(ANALYST_TOKEN),
    ).json()
    by_id = {row["run_id"]: row for row in runs}
    assert set(by_id) == {east_0601, east_0602, south_0601}
    assert by_id[east_0601]["report"]["evidence"][0]["data"] == {
        "order_count": earlier_seed["order_count"],
        "units": earlier_seed["units"],
        "revenue_cents": earlier_seed["revenue_cents"],
    }
    assert by_id[east_0602]["report"]["evidence"][0]["data"] == {
        "order_count": later_seed["order_count"],
        "units": later_seed["units"],
        "revenue_cents": later_seed["revenue_cents"],
    }
    assert _memory_api(harness, thread_id) == memory_before

    hidden = [
        ANALYST_TOKEN, VIEWER_TOKEN, thread_id,
        str(harness.tools.source_id), str(harness.tools.version_id),
        str(harness.tools.unit_id),
        *_evidence_hidden(runs), *_memory_values(memory_before),
    ]
    _assert_no_leak(app, hidden)
    for payload in _json_objects(app):
        assert set(payload) <= {"查询", "查询参数", "业务数据", "接口"}

    switch_start = len(harness.http_log)
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert "销售报告只读比较" not in viewer_text
    assert not [box for box in app.selectbox if box.label == "选择另一条历史记录"]
    assert "当前会话" not in [box.label for box in app.selectbox]
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert EAST_FIRST_TEXT not in viewer_text
    assert EAST_SECOND_TEXT not in viewer_text
    assert SOUTH_FIRST_TEXT not in viewer_text
    assert not any(
        thread_id in entry["path"] for entry in harness.http_log[switch_start:]
    )
    assert harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(VIEWER_TOKEN),
    ).status_code == 404
    assert harness.client.get("/agent/threads", headers=_auth(VIEWER_TOKEN)).json() == []

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    restored_text = _all_text(app)
    assert "分析员" in restored_text
    assert SOUTH_FIRST_TEXT in restored_text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == south_0601
    assert _comparison_box(app).value is None
    assert "差额（后日−前日）" not in restored_text
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
